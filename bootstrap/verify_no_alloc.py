#!/usr/bin/env python3
"""Check strict no-allocation reachability, runtime contracts and cache separation."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from async_tcp_test import LINK_LIBS, check_format, sanitizer_flags, toolchain
from self_host import bundle_compilers

GOOD = "xts\n10\n9\n3\n9\ntrue\n1\ntrue\ntrue\ntrue\ntrue\n0\n"
HELPER = '''export fn score(n: i32, text: string): i32 { return n + 1; }
'''
CHANGED = '''export fn score(n: i32, text: string): i32 {
  const joined = "item-" + text;
  return joined.length as i32;
}
'''
CALLER = '''import { score } from "./helper";
fn forward(n: i32): i32 { return score(n, "x"); }
fn main(): void { std.println(forward(4)); }
'''
JOIN = '''import * as std from "std";
fn label(n: i32): string { return "item-" + n.toString(); }
fn main(): void { std.println(label(2)); }
'''
JOIN_UNBOUNDED = '''import * as std from "std";
fn label(text: string): string { return "item-" + text; }
fn main(): void { std.println(label("x")); }
'''
JSON = '''import * as std from "std";
fn main(): void { std.println(std.json.stringify(42)); }
'''
MAP = '''import * as std from "std";
import { Map } from "collect";
fn main(): void { const m = new Map<i32, i32>(); m.set(1, 2); std.println(m.size); }
'''
TIMER = '''import * as std from "std";
import * as os from "os";
async fn main(): Promise<void> { await os.sleep(1); std.println(1); }
'''
TASK = '''import * as std from "std";
import * as task from "task";
fn work(n: i32): i32 { return n + 1; }
async fn main(): Promise<void> { const t = task.spawn(work, 2); const result = await t; std.println(result); }
'''
INDIRECT = '''import * as std from "std";
fn value(n: i32): i32 { return n; }
fn main(): void { const f = value; std.println(f(2)); }
'''
NATIVE = '''import * as std from "std";
declare fn opaque(n: i32): i32 from "opaque";
fn main(): void { unsafe(() => { std.println(opaque(2)); }); }
'''
BYTES = '''import * as std from "std";
import * as bytes from "bytes";
fn main(): void {
  const input: Array<u8, 3> = [97, 98, 99];
  const value = bytes.from(input);
  std.println(value.length);
}
'''
BYTES_UNBOUNDED = '''import * as std from "std";
import * as bytes from "bytes";
fn read(input: Slice<u8>): bytes.Buffer { return bytes.from(input); }
fn main(): void {
  const input: Array<u8, 3> = [97, 98, 99];
  const value = read(input);
  std.println(value.length);
}
'''
SUBSTRING = '''import * as std from "std";
import * as strings from "strings";
fn main(): void { std.println(strings.substring("abc", 0, 1)); }
'''
TEXT_IMPORTS = '''import * as std from "std";
import * as strings from "strings";
import * as bytes from "bytes";
'''
# Keep several results live at once. An astral character occupies two UTF-16
# units but four bytes, so the two limits must be checked independently.
TEXT_TARGETS = TEXT_IMPORTS + '''fn main(): void {
  const source = "BOUNDARY";
  const entire = strings.substring(source, 99, -1);
  const emoji = strings.substring(source, 62, 64);
  const empty = strings.substring(source, 2, 2);
  const both = strings.trim("　中🌲 ");
  const left = strings.trimStart("  X ");
  const right = strings.trimEnd(" X  ");
  const blank = strings.trim("  ");
  const encoded = bytes.fromUtf8("ASCII");
  if (!encoded.ok) { return; }
  const decoded = bytes.toUtf8(encoded.value);
  if (!decoded.ok) { return; }
  const data: Array<u8, 7> = [228, 184, 173, 240, 159, 140, 178];
  const buffer = bytes.from(data);
  const utf = bytes.toUtf8(buffer);
  if (!utf.ok) { return; }
  const truncated = bytes.slice(buffer, 0, 6);
  const invalid = bytes.toUtf8(truncated);
  const zero = bytes.slice(buffer, 0, 0);
  const none = bytes.toUtf8(zero);
  if (!none.ok) { return; }
  std.println(entire.length);
  std.println(emoji);
  std.println(empty.length);
  std.println(both);
  std.println(left);
  std.println(right);
  std.println(blank.length);
  std.println(decoded.text.length);
  std.println(utf.text);
  std.println(invalid.ok);
  std.println(none.text.length);
}
'''.replace("BOUNDARY", "a" * 62 + "🌲").replace("ASCII", "x" * 64)
TEXT_OUTPUT = "64\n🌲\n0\n中🌲\nX \n X\n0\n64\n中🌲\nfalse\n0\n".encode()


def rejected_text_targets():
    # Even when the result happens to be short, the input bound must be proven.
    for name in ("substring", "trim", "trimStart", "trimEnd"):
        extra = ", 0, 1" if name == "substring" else ""
        body = f'const s = strings.{name}(input{extra}); std.println(s);'
        yield TEXT_IMPORTS + 'fn main(): void { const input = "' + "a" * 63 + '🌲"; ' + body + ' }'
        yield TEXT_IMPORTS + 'fn use(input: string): void { ' + body + ' }\nfn main(): void { use("x"); }'
    yield TEXT_IMPORTS + 'fn main(): void { let s = strings.trim(" a "); std.println(s); }'
    yield TEXT_IMPORTS + 'fn main(): void { let input = " a "; const s = strings.trim(input); std.println(s); }'
    yield TEXT_IMPORTS + '''fn main(): void {
  let escaped = "";
  if (true) { const s = strings.trim(" a "); escaped = s; }
  std.println(escaped);
}'''
    yield TEXT_IMPORTS + '''fn main(): void {
  const encoded = bytes.fromUtf8("TOO_LONG");
  if (!encoded.ok) { return; }
  const result = bytes.toUtf8(encoded.value);
  std.println(result.ok);
}'''.replace("TOO_LONG", "x" * 61 + "🌲")
    yield TEXT_IMPORTS + '''fn decode(input: bytes.Buffer): void {
  const result = bytes.toUtf8(input);
  std.println(result.ok);
}
fn main(): void {
  const a: Array<u8, 1> = [97];
  const b = bytes.from(a);
  decode(b);
}'''
    yield TEXT_IMPORTS + '''fn main(): void {
  let escaped = "";
  if (true) {
    const a: Array<u8, 1> = [97];
    const b = bytes.from(a);
    const result = bytes.toUtf8(b);
    if (result.ok) { escaped = result.text; }
  }
  std.println(escaped);
}'''


UTF8 = '''import * as std from "std";
import * as strings from "strings";
fn main(): i32 {
  unsafe(() => {
    let destination: Array<u8, 12> = [255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255];
    const output = addressOf(destination[0]);
    const encoded = strings.encodeUtf8Into("A¢中😀", output, destination.length, 0);
    if (!encoded.ok) { return 1; }
    std.println(encoded.bytesWritten);
    return 0;
  });
}
'''
ASYNC_OK = '''import * as std from "std";
async fn main(): Promise<void> { std.println(1); }
'''
COLLECTOR = (b"#define XTS_GC_COLLECTOR", b"runtime/gc.c", b"xts_gc_begin(", b"xts_gc_end(")


def verify_replaced_writers(bundle, work, src, query):
    # The proof depends on the actual writer and its input, not the API name.
    library = work / "stdlib"
    shutil.copytree(bundle / "sources/stdlib", library)
    trim_call = "unsafe(() => { nativeTrim(text, addressOf(result)); });"
    variants = [
        ("strings.xts", 'const s = strings.trim(" x "); std.println(s);',
         'let result: string = "";\n  ' + trim_call,
         'let result: string = "' + "x" * 65 + '";\n  if (false) { ' + trim_call + ' }'),
        ("bytes.xts", 'const e = bytes.fromUtf8("x"); std.println(e.ok);',
         "nativeFromUtf8(text,", 'nativeFromUtf8("' + "x" * 130 + '",'),
    ]
    for filename, body, before, after in variants:
        api = library / filename
        original = api.read_text(encoding="utf8")
        assert original.count(before) == 1, filename
        src.write_text(TEXT_IMPORTS + "fn main(): void { " + body + " }\n", encoding="utf8")
        for text, accepted in ((original, True), (original.replace(before, after), False), (original, True)):
            api.write_text(text, encoding="utf8")
            query(src, accepted, "--std", library / "std.xts")


def verify(cc, bundle, work, sanitize):
    examples = bundle / "sources/examples"
    good = examples / "no-alloc.xts"
    src = work / "entry.xts"
    helper = work / "helper.xts"
    caller = work / "caller.xts"
    out = work / "program.exe"
    emitted = work / "main.c"
    cache = work / "cache"

    def run(*args, code=0, env=None):
        result = subprocess.run(args, cwd=work, capture_output=True, timeout=90, env=env)
        assert result.returncode == code, (args, result.returncode, result.stdout[:720], result.stderr[:800])
        return result

    def query(path, ok, *extra, error="no_alloc_violation", code=1):
        env = dict(os.environ, XTSC_CC=str(work / "missing clang"), XTSC_CACHE_DIR=str(work / "unused"))
        result = run(cc, path, "--no-alloc", "--check", "--json", *extra, code=0 if ok else code, env=env)
        assert not result.stderr and not (work / "unused").exists(), result
        data = json.loads(result.stdout)
        assert data["version"] == 1 and data["success"] == ok
        if ok:
            assert not data["diagnostics"]
            return data
        issue, = data["diagnostics"]
        assert issue["code"] == error, issue
        if error == "no_alloc_violation":
            assert issue["message"].startswith("--no-alloc: "), issue
            for location in [issue, *issue["callChain"]]:
                contents = Path(location["path"]).read_bytes()
                assert 0 <= location["start"] < location["end"] <= len(contents)
                assert location["line"] == contents[:location["start"]].count(b"\n") + 1
        return issue

    def execute(program, expected):
        result = run(program)
        assert result.stdout == expected, result.stdout
        stats = json.loads(result.stderr)
        assert not any(stats["gc"].values()) and not any(stats["resources"].values()), stats
        assert stats["memory"]["heapUsed"] == 0 and stats["memory"]["allocatedBytes"] == 0, stats
        assert stats["memory"]["objectAllocations"] == 0, stats

    def compile_checked(path, expected, sanitize_runtime=True):
        run(cc, path, "--no-alloc", "--metrics", "--emit=c", "--no-cache", "-o", emitted)
        code = emitted.read_bytes()
        assert not any(token in code for token in COLLECTOR)
        for flags in ((), ("--incremental",)):
            run(cc, path, "--no-alloc", "--release", "--metrics", "--no-cache", *flags, "-o", out)
            execute(out, expected)
        if sanitize and sanitize_runtime:
            runtime = bundle / "sources/src"
            run(toolchain(bundle), *sanitizer_flags(), "-I", runtime, "-I", runtime / "runtime",
                emitted, *LINK_LIBS, "-o", out)
            execute(out, expected)

    check_format(cc, good, work)
    assert b"--no-alloc" in run(cc, "--help").stdout
    ordinary = json.loads(run(cc, good, "--check", "--json").stdout)
    assert query(good, True) == ordinary
    assert json.loads(run(cc, good, "--no-alloc", "--check").stdout) == ordinary
    assert json.loads(run(cc, good, "--no-alloc", "--no-gc", "--check", "--json").stdout) == ordinary
    assert not list(work.iterdir())
    compile_checked(good, GOOD.encode(), sanitize)
    assert run(cc, "run", good, "--no-alloc", "--release", "--no-cache").stdout == GOOD.encode()
    compile_checked(examples / "bitwise.xts", b"8\n6\n14\n240\n16\n-2\n", False)
    compile_checked(examples / "nullable.xts", b"(missing)\n(missing)\n\npresent\n0\n7\n", False)
    bounded_example = examples / "no-alloc-bounded.xts"
    bounded = bounded_example.is_file()
    text_targets = bounded and "bytes.toUtf8(" in bounded_example.read_text(encoding="utf8")
    if bounded:
        check_format(cc, bounded_example, work)
        compile_checked(bounded_example, b"xitem-7\n2\n5\n4\n", sanitize)
        if text_targets:
            src.write_text(SUBSTRING)
            compile_checked(src, b"a\n")
            src.write_text(TEXT_TARGETS, encoding="utf8")
            query(src, True)
            compile_checked(src, TEXT_OUTPUT)
            for program in rejected_text_targets():
                src.write_text(program, encoding="utf8")
                query(src, False)
            verify_replaced_writers(bundle, work, src, query)
        query(examples / "string-borrow.xts", True)
        query(examples / "local-storage.xts", True)
        src.write_text('''import * as std from "std";
fn main(): void { const s = "a" + "b"; std.println(s); }
''')
        compile_checked(src, b"ab\n", sanitize)
        src.write_text('''import * as std from "std";
import * as bytes from "bytes";
fn main(): void { const e = bytes.fromUtf8("abcdef"); if (!e.ok) { return; } const b = bytes.concat(e.value, e.value); std.println(b.length); }
''')
        compile_checked(src, b"12\n", sanitize)
    src.write_text(ASYNC_OK)
    compile_checked(src, b"1\n", sanitize)
    src.write_text(UTF8)
    compile_checked(src, b"10\n", sanitize)
    rejected = ["record-return", "buffer-return", "last-use", "scoped-collections", "no-gc"]
    if not bounded:
        rejected.append("string-borrow")
    for name in rejected:
        query(examples / (name + ".xts"), False)

    cases = [
        (JOIN_UNBOUNDED if bounded else JOIN, "dynamic", 0),
        (JSON, "dynamic", 0),
        (MAP, "dynamic", 0),
        (TIMER, "dynamic", 0),
        (TASK, "dynamic", 0),
        (INDIRECT, "indirect", 0),
        (NATIVE, "native", 0),
        (BYTES_UNBOUNDED if bounded else BYTES, "dynamic", 0),
    ]
    if not text_targets:
        cases.append((SUBSTRING, "native", 1))
    if bounded:
        cases.extend([
            ('import * as std from "std";\nfn main(): void { const s = "' + "a" * 65 + '" + "b"; std.println(s.length); }\n', "dynamic", 0),
            ('import * as std from "std";\nimport * as bytes from "bytes";\nfn main(): void { const e = bytes.fromUtf8("' + "a" * 129 + '"); std.println(e.ok); }\n', "dynamic", 0),
        ])
    for program, reason, depth in cases:
        src.write_text(program)
        issue = query(src, False)
        assert reason in issue["message"], issue
        assert len(issue["callChain"]) == depth, issue
    query(examples / "explain-alloc.xts", False)
    query(examples / "bounds.xts", False, error="invalid_index")
    src.write_text("export fn unused(): void {}")
    query(src, False, error="invalid_entry")
    for flag in ("--source=ts", "--emit=obj", "--emit=header", "--emit=decl", "--explain-alloc"):
        query(good, False, flag, error="invalid_arguments", code=2)

    helper.write_text(HELPER)
    caller.write_text(CALLER)
    for split in ((), ("--incremental",)):
        def build_flags(flags, code=0, target=out):
            return run(cc, caller, "--cache-dir", cache, "--verbose", *split, *flags, "-o", target, code=code)

        def build(checked, code=0, target=out):
            return build_flags(("--no-alloc",) if checked else (), code, target)

        def warm(checked, expected=b"5\n"):
            build(checked)
            log = build(checked).stderr
            assert b"C/ABI cache hit" in log, log
            if split:
                assert b"0 compiled" in log, log
            assert run(out).stdout == expected

        warm(True)
        normal_same = work / "normal-same.exe"
        first = build_flags((), target=normal_same)
        assert b"C/ABI cache miss" in first.stderr, first.stderr
        second = build_flags((), target=normal_same)
        assert b"C/ABI cache hit" in second.stderr, second.stderr
        assert run(normal_same).stdout == b"5\n"
        no_gc_same = work / "no-gc-same.exe"
        first = build_flags(("--no-gc",), target=no_gc_same)
        assert b"C/ABI cache miss" in first.stderr, first.stderr
        second = build_flags(("--no-gc",), target=no_gc_same)
        assert b"C/ABI cache hit" in second.stderr, second.stderr
        assert run(no_gc_same).stdout == b"5\n"
        protected = work / "protected.exe"
        assert run(cc, caller, "--no-alloc", "--release", "--no-cache", "-o", protected).returncode == 0
        before = protected.read_bytes()
        helper.write_text(CHANGED)
        warm(False, b"6\n")
        query_issue = query(caller, False)
        assert Path(query_issue["path"]).name == helper.name
        assert any(Path(location["path"]).name == caller.name for location in query_issue["callChain"]), query_issue
        rejected = build(True, 1, protected)
        assert json.loads(rejected.stdout)["diagnostics"][0] == query_issue
        assert protected.read_bytes() == before and run(protected).stdout == b"5\n"
        run(cc, "run", caller, "--no-alloc", *split, "--cache-dir", cache, code=1)
        normal_out = work / "normal.exe"
        assert run(cc, caller, "--cache-dir", cache, "--verbose", *split, "-o", normal_out).returncode == 0
        assert run(normal_out).stdout == b"6\n"
        no_gc_out = work / "no-gc.exe"
        assert run(cc, caller, "--no-gc", "--cache-dir", cache, "--verbose", *split, "-o", no_gc_out).returncode == 0
        assert run(no_gc_out).stdout == b"6\n"
        helper.write_text(HELPER)
        warm(True)
    print(f"{cc.parent.name}: no-allocation reachability, runtime contracts, diagnostics and cache separation passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("requires Python assertions enabled")
    bundle = args.bundle.resolve(strict=True)
    for compiler in bundle_compilers(bundle):
        with tempfile.TemporaryDirectory(prefix="xts no alloc ") as directory:
            verify(compiler, bundle, Path(directory).resolve(), args.sanitize)
