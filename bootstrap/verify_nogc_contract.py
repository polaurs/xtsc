#!/usr/bin/env python3
"""Verify declared nogc effects independently of the whole-program --no-gc switch."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from async_tcp_test import LINK_LIBS, check_format, sanitizer_flags, toolchain
from self_host import bundle_compilers
from verify_check_server import session, single

SAFE = "export nogc fn step(n: i32): i32 { return n + 1; }\n"
ORDINARY = SAFE.replace("nogc ", "")
DANGER = """declare fn opaque(n: i32): i32;
fn leak(n: i32): i32 { unsafe(() => { return opaque(n); }); }
"""
# Change only a call's target, keeping lengths, node indices and signatures fixed.
CLEAN = DANGER + "fn plus(n: i32): i32 { return n + 1; }\n" + SAFE.replace("n + 1", "plus(n)")
BAD = CLEAN.replace("return plus(n);", "return leak(n);")
CALL = """type Op = nogc (n: i32) => i32;
type Plain = (n: i32) => i32;
nogc fn apply(f: Op, n: i32): i32 { return f(n); }
"""
ENTRY = 'import { step } from "./lib";\n' + CALL + """fn main(): void {
  const op = step;
  std.println(apply(op, 41));
}
"""
GENERIC = """nogc fn use<T>(value: T, f: nogc (n: T) => T): T { return f(value); }
fn main(): void { std.println(use<i32>(41, n => n + 1)); }
"""
ERASE = SAFE + CALL + """fn ordinary(f: Plain): i32 { return f(41); }
fn main(): void {
  const a: Op = step;
  const b: Plain = a;
  std.println(ordinary(b));
}
"""


OVERLOAD = SAFE + """fn read(f: (n: i32) => i32): i32 { return 1; }
fn read(f: nogc (n: i32) => i32): i32 { return 2; }
fn main(): void {
  const exact = step;
  const plain: (n: i32) => i32 = step;
  std.println(read(step));
  std.println(read(exact));
  std.println(read(plain));
}
"""
SPECIALIZE = SAFE + CALL + """fn identity<T>(x: T): T { return x; }
fn main(): void {
  const a = identity<Op>(step);
  const b = identity<Plain>(step);
  std.println(a(41));
  std.println(b(41));
}
"""
ASYNC = 'import { os } from "std";\n' + SAFE + CALL + """async fn main(): Promise<void> {
  await os.sleep(1);
  std.println(apply(step, 41));
}
"""


def verify(cc, sources, work, sanitize=False):
    example = sources / "examples/nogc-contract.xts"
    inference = (sources / "examples/nogc-inference.xts").is_file()
    entry, lib = work / "main.xts", work / "lib.xts"
    exe, cache = work / "app.exe", work / "cache"

    def run(*command, code=0, env=None):
        p = subprocess.run(command, cwd=work, env=env, capture_output=True, timeout=90)
        assert p.returncode == code, (command, p.returncode, p.stdout[:600], p.stderr[:600])
        return p

    def query(path, error=None, *flags):
        env = dict(os.environ, XTSC_CC=str(work / "nonexistent-compiler"))
        p = run(cc, path, "--check", "--json", *flags, code=int(bool(error)), env=env)
        data = json.loads(p.stdout)
        assert data["success"] == (not error) and not p.stderr, p
        if not error:
            assert not data["diagnostics"]
            return data
        issue, = data["diagnostics"]
        assert issue["code"] == error and issue["end"] > issue["start"], issue
        return issue

    check_format(cc, example, work)
    assert query(example) == query(example, None, "--no-gc")
    for flags in ((), ("--no-gc",)):
        assert run(cc, "run", example, "--release", "--no-cache", *flags).stdout == b"42\n"

    entry.write_text(SAFE + CALL + "fn main(): i32 { return apply(step, 0); }")
    query(entry, None, "--no-gc")
    assert "indirect" in query(entry, "no_alloc_violation", "--no-alloc")["message"]
    # A declaration must not implicitly impose --no-gc on the rest of the program.
    entry.write_text(SAFE + "fn main(): void { std.println(std.json.stringify(step(41))); }")
    query(entry)
    query(entry, "no_gc_violation", "--no-gc")
    assert run(cc, "run", entry, "--release", "--no-cache").stdout == b"42\n"
    entry.write_text(ERASE)
    query(entry)
    assert "indirect" in query(entry, "no_gc_violation", "--no-gc")["message"]
    for text, flags in [(ERASE, ()), (GENERIC, ("--no-gc",))]:
        entry.write_text(text)
        for mode in ((), ("--incremental",)):
            run(cc, entry, *flags, *mode, "--release", "--no-cache", "-o", exe)
            assert run(exe).stdout == b"42\n"
        if sanitize:
            runtime, c = sources / "src", work / "checked.c"
            run(cc, entry, "--emit=c", "--no-cache", *flags, "-o", c)
            run(toolchain(sources.parent), *sanitizer_flags(), "-I", runtime, "-I", runtime / "runtime",
                c, *LINK_LIBS, "-o", exe)
            assert run(exe).stdout == b"42\n"

    for src, expected in [(OVERLOAD, b"2\n2\n1\n"), (SPECIALIZE, b"42\n42\n")]:
        entry.write_text(src)
        # A mangling collision would silently fall back to a whole build.
        build = run(cc, entry, "--incremental", "--cache-dir", cache, "--verbose", "-o", exe)
        assert b"module objects:" in build.stderr, build.stderr
        assert run(exe).stdout == expected
    entry.write_text(ASYNC)
    for flags in ((), ("--no-gc",)):
        c = work / "async.c"
        run(cc, entry, "--emit=c", *flags, "-o", c)
        emitted = c.read_text()
        for marker in ("XTS_GC_COLLECTOR", "runtime/gc.c", "xts_gc_begin", "xts_gc_end"):
            assert (marker in emitted) == (not flags), marker
        assert run(cc, "run", entry, "--no-cache", *flags).stdout == b"42\n"

    # A direct caller could offer a local destination. An arbitrary callback
    # consumer may omit it, so the declaration itself must still fail.
    for src in ('nogc fn render(x: string): string { return x + "!"; }',
                'fn main(): void { const a: nogc (x: string) => string = x => x + "!"; }'):
        entry.write_text(src)
        assert "destination" in query(entry, "no_gc_violation")["message"]

    for body, error in [
        ("return apply(step, 0);", None if inference else "argument_type"),
        ("const f: Op = step; return f(1);", None if inference else "type_mismatch"),
        ("const f = step as Op; return f(1);", "invalid_cast"),
        ("const real = apply; const f: (op: Plain, n: i32) => i32 = real; return f(step, 0);", "type_mismatch"),
        ("return apply(n => leak(n), 0);", "no_gc_violation"),
        ("const f: Op = ((n) => { return leak(n); }); return 1;", "no_gc_violation"),
    ]:
        entry.write_text(DANGER + ORDINARY + CALL + "fn main(): i32 { " + body + " }")
        issue = query(entry, error)
        if error in ("argument_type", "type_mismatch"):
            assert "nogc" in issue["expected"] + issue["actual"], issue

    # Declarations are roots even when main never calls them or the file is a library.
    for text in (BAD, BAD + "fn main(): void {}",
                 DANGER + GENERIC.replace("return f(value);", "leak(0); return f(value);")):
        entry.write_text(text)
        issue = query(entry, "no_gc_violation")
        assert "native" in issue["message"] and issue["callChain"], issue

    lib.write_text(SAFE)
    entry.write_text(ENTRY)
    assert any("nogc" in hint["label"] for hint in query(entry)["hints"])
    with session(cc, work) as send:
        for seq, (text, ok) in enumerate([(CLEAN, True), (BAD, False), (CLEAN, True), (ORDINARY, inference), (SAFE, True)], 1):
            lib.write_text(text)
            payload, _ = send("check", entry, seq)
            assert payload == single(cc, work, "check", entry)
            assert json.loads(payload)["success"] == ok, payload

    # A bad body must not publish C, a binary, an ABI artifact or a stale cache hit.
    for split in ((), ("--incremental",)):
        args = [cc, entry, "--cache-dir", cache, "--verbose", *split, "-o", exe]
        run(*args)
        warm = run(*args)
        assert b"C/ABI cache hit" in warm.stderr and (not split or b"0 compiled" in warm.stderr), warm.stderr
        before = exe.read_bytes()
        lib.write_text(BAD)
        issue = query(entry, "no_gc_violation")
        assert Path(issue["path"]).name == lib.name
        assert json.loads(run(*args, code=1).stdout)["diagnostics"] == [issue]
        assert exe.read_bytes() == before and run(exe).stdout == b"42\n"
        lib.write_text(SAFE)
        run(*args)
        assert run(exe).stdout == b"42\n"

    for mode, output in (("c", "lib.c"), ("obj", "lib.o"), ("header", "lib.h"), ("decl", "lib.d.xts")):
        artifact = work / output
        args = [cc, lib, "--no-cache", "--emit=" + mode, "-o", artifact]
        run(*args)
        before = artifact.read_bytes()
        lib.write_text(BAD)
        assert json.loads(run(*args, code=1).stdout)["diagnostics"][0]["code"] == "no_gc_violation"
        assert before and artifact.read_bytes() == before
        lib.write_text(SAFE)
    print(f"{cc.parent.name}: nogc declarations, callbacks, generics, server, cache and ABI passed", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("requires Python assertions enabled")
    bundle = args.bundle.resolve(strict=True)
    for compiler in bundle_compilers(bundle):
        with tempfile.TemporaryDirectory(prefix="xts nogc contract ") as directory:
            verify(compiler, bundle / "sources", Path(directory).resolve(), args.sanitize)
