#!/usr/bin/env python3
"""Check the reachable no-GC contract, emitted runtime and ordinary/checked cache separation."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from async_tcp_test import LINK_LIBS, check_format, sanitizer_flags, toolchain
from self_host import bundle_compilers

HELPER = '''export fn score(n: i32): usize {
  const value = "item-" + n;
  return value.length;
}
'''
CHANGED = HELPER.replace("return value.length;", "const keep = () => value.length; return keep();")
CALLER = '''import { score } from "./helper";
fn forward(n: i32): usize { return score(n); }
fn main(): void { std.println(forward(10)); }
'''
NATIVE = '''declare fn opaque(n: i32): i32;
fn dangerous(n: i32): i32 { unsafe(() => { return opaque(n); }); }
'''
SAFE = NATIVE + '''fn recurse(i: i32): i32 {
  if (i == 0) { return 42; }
  return recurse(i - 1);
}
fn main(): void { std.println(recurse(3)); }
'''
LONG = '''fn make(s: string): string { return "" + s; }
fn measure(s: string): usize { return s.length; }
fn main(): void {
  const value = make("LONG");
  std.println(measure(value));
}
'''.replace("LONG", "a" * 65)
OWNED_TEXT_OUTPUT = b"0123456789abcdef" * 4 + b"!\n" + b"0123456789abcdef" * 4 + b"?\n"
# Each distinct result is 65 UTF-16 units. Forwarding a result should not
# make another copy, and the final iteration must not retain a heap block.
OWNED_TEXT_LOOP = '''import * as strings from "strings";
import * as bytes from "bytes";
fn left(s: string): string { return strings.trimStart(s); }
fn right(s: string): string {
  const result = strings.trimEnd(s);
  return result;
}
fn take(s: string, end: i32): string { return strings.substring(s, 1, end); }
fn forward(s: string): string { return take(s, 66); }
fn main(): void {
  const b = bytes.fromUtf8("LONG");
  if (!b.ok) { return; }
  let total: usize = 0;
  for (let i: i32 = 0; i < 1000; i++) {
    const a = left(" LONG");
    const c = right("LONG ");
    const d = forward("!LONG?");
    const utf = bytes.toUtf8(b.value);
    if (!utf.ok) { return; }
    total = total + a.length + c.length + d.length + utf.text.length;
  }
  std.println(total);
}
'''.replace("LONG", "a" * 63 + "🌲")
ESCAPING_TEXT = '''import * as strings from "strings";
fn trim(s: string): string { return strings.trim(s); }
fn main(): void {
  let outer = "";
  if (true) {
    const inner = trim(" LONG ");
    outer = inner;
  }
  std.println(outer.length);
}
'''.replace("LONG", "x" * 65)
ESCAPING_DECODE = '''import * as bytes from "bytes";
fn main(): void {
  let outer = "";
  if (true) {
    const b = bytes.fromUtf8("LONG");
    if (!b.ok) { return; }
    const decoded = bytes.toUtf8(b.value);
    if (decoded.ok) { outer = decoded.text; }
  }
  std.println(outer.length);
}
'''.replace("LONG", "x" * 65)
GENERIC = '''fn pass<T>(value: T, n: i32): i32 { return dangerous(n); }
fn main(): i32 { return pass<boolean>(true, 1); }
'''
CLASS = '''class Box {
  n: i32 = 0;
  constructor(i: i32) { this.n = dangerous(i); }
}
fn main(): i32 { const b = new Box(2); return b.n; }
'''
ASYNC = '''async fn child(): Promise<void> { std.println("item-" + 42); }
async fn main(): Promise<void> { await child(); }
'''
COLLECTOR = (b"#define XTS_GC_COLLECTOR", b'runtime/gc.c', b"xts_gc_begin(", b"xts_gc_end(")


def verify(cc, bundle, work, sanitize):
    examples = bundle / "sources/examples"
    good = examples / "no-gc.xts"
    src = work / "entry.xts"
    helper = work / "helper.xts"
    out = work / "program.exe"
    emitted = work / "main.c"
    cache = work / "cache"

    def run(*args, code=0, env=None):
        result = subprocess.run(args, cwd=work, capture_output=True, timeout=90, env=env)
        assert result.returncode == code, (args, result.returncode, result.stdout[:720], result.stderr[:800])
        return result

    def query(path, ok, *extra, error="no_gc_violation", code=1):
        env = dict(os.environ, XTSC_CC=str(work / "missing clang"), XTSC_CACHE_DIR=str(work / "unused"))
        result = run(cc, path, "--no-gc", "--check", "--json", *extra, code=0 if ok else code, env=env)
        assert not result.stderr and not (work / "unused").exists(), result
        data = json.loads(result.stdout)
        assert data["version"] == 1 and data["success"] == ok
        if ok:
            assert not data["diagnostics"]
            return data
        issue, = data["diagnostics"]
        assert issue["code"] == error, issue
        if error == "no_gc_violation":
            assert issue["message"].startswith("--no-gc: ")
            for location in [issue, *issue["callChain"]]:
                contents = Path(location["path"]).read_bytes()
                assert 0 <= location["start"] < location["end"] <= len(contents)
                assert location["line"] == contents[:location["start"]].count(b"\n") + 1
        return issue

    def execute(program, expected, allocated=None):
        result = run(program)
        assert result.stdout == expected, result.stdout
        stats = json.loads(result.stderr)
        assert not any(stats["gc"].values()) and not any(stats["resources"].values()), stats
        assert stats["memory"]["heapUsed"] == 0, stats
        if allocated is not None:
            assert stats["memory"]["allocatedBytes"] == allocated, stats
            assert stats["memory"]["heapCapacity"] == 0, stats

    def compile_checked(path, expected, allocated=None):
        run(cc, path, "--no-gc", "--metrics", "--emit=c", "--no-cache", "-o", emitted)
        code = emitted.read_bytes()
        assert not any(token in code for token in COLLECTOR)
        for flags in ((), ("--incremental",)):
            run(cc, path, "--no-gc", "--release", "--metrics", "--no-cache", *flags, "-o", out)
            execute(out, expected, allocated)
        if sanitize:
            runtime = bundle / "sources/src"
            run(toolchain(bundle), *sanitizer_flags(), "-I", runtime, "-I", runtime / "runtime",
                emitted, *LINK_LIBS, "-o", out)
            execute(out, expected, allocated)

    check_format(cc, good, work)
    assert b"--no-gc" in run(cc, "--help").stdout
    ordinary = json.loads(run(cc, good, "--check", "--json").stdout)
    assert query(good, True) == ordinary
    assert json.loads(run(cc, good, "--no-gc", "--check").stdout) == ordinary
    assert not list(work.iterdir())
    run(cc, good, "--metrics", "--emit=c", "--no-cache", "-o", emitted)
    assert all(token in emitted.read_bytes() for token in COLLECTOR)
    compile_checked(good, b"7890\n", 0)
    assert run(cc, "run", good, "--no-gc", "--release", "--no-cache").stdout == b"7890\n"
    for name in ("string-borrow", "record-return", "buffer-return", "last-use", "scoped-collections"):
        query(examples / (name + ".xts"), True)
    compile_checked(examples / "async-lifetime.xts", b"42\n")
    src.write_text(LONG)
    compile_checked(src, b"65\n", 130)
    owned = examples / "owned-text.xts"
    if owned.is_file():
        check_format(cc, owned, work)
        src.write_text(OWNED_TEXT_LOOP, encoding="utf8")
        for path, expected, allocated in (
            (owned, OWNED_TEXT_OUTPUT, 260),
            (src, b"260000\n", 1000 * 4 * 65 * 2),
        ):
            query(path, True)
            query(path, False, "--no-alloc", error="no_alloc_violation")
            compile_checked(path, expected, allocated)
            run(cc, path, "--release", "--metrics", "--no-cache", "-o", out)
            execute(out, expected, allocated)
        for escaping in (ESCAPING_TEXT, ESCAPING_DECODE):
            src.write_text(escaping)
            query(src, False)
            assert run(cc, "run", src, "--release", "--no-cache").stdout == b"65\n"
    src.write_text(SAFE)
    query(src, True)
    inferred = (examples / "nogc-inference.xts").is_file()
    alias = 'fn main(): void { const f = () => 42; std.println(f()); }'
    if inferred:
        src.write_text(alias)
        compile_checked(src, b"42\n")
    for program, reason, depth in [
        (NATIVE + "fn main(): i32 { return dangerous(3); }", "native", 1),
        (NATIVE + GENERIC, "native", 2),
        (NATIVE + CLASS, "native", 2),
        (ASYNC, "managed", 1),
        ('fn main(): void { std.println(std.json.stringify(42)); }', "managed", 0),
        (alias.replace("const f =", "const f: () => number =") if inferred else alias, "indirect", 0),
    ]:
        src.write_text(program)
        issue = query(src, False)
        assert reason in issue["message"] and len(issue["callChain"]) == depth, issue
    query(examples / "explain-alloc.xts", False)
    query(examples / "bounds.xts", False, error="invalid_index")
    src.write_text("export fn unused(): void {}")
    query(src, False, error="invalid_entry")
    for flag in ("--source=ts", "--emit=obj", "--emit=header", "--emit=decl", "--explain-alloc"):
        query(good, False, flag, error="invalid_arguments", code=2)

    helper.write_text(HELPER)
    src.write_text(CALLER)
    for split in ((), ("--incremental",)):
        def build(checked, code=0):
            flags = ("--no-gc",) if checked else ()
            return run(cc, src, "--cache-dir", cache, "--verbose", *split, *flags, "-o", out, code=code)

        def warm(checked):
            build(checked)
            log = build(checked).stderr
            assert b"C/ABI cache hit" in log, log
            if split:
                assert b"0 compiled" in log, log
            assert run(out).stdout == b"7\n"

        warm(True)
        helper.write_text(CHANGED)
        warm(False)
        query_issue = query(src, False)
        assert Path(query_issue["path"]).name == helper.name
        assert [loc["line"] for loc in query_issue["callChain"]] == [3, 2], query_issue
        before = out.read_bytes()
        rejected = build(True, 1)
        assert json.loads(rejected.stdout)["diagnostics"][0] == query_issue
        assert out.read_bytes() == before and run(out).stdout == b"7\n"
        run(cc, "run", src, "--no-gc", *split, "--cache-dir", cache, code=1)
        helper.write_text(HELPER)
        warm(True)
    print(f"{cc.parent.name}: no-GC reachability, storage, runtime, diagnostics and cache separation passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("requires Python assertions enabled")
    bundle = args.bundle.resolve(strict=True)
    for compiler in bundle_compilers(bundle):
        with tempfile.TemporaryDirectory(prefix="xts no gc ") as directory:
            verify(compiler, bundle, Path(directory).resolve(), args.sanitize)
