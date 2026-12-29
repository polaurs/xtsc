#!/usr/bin/env python3
"""Exercise demand-driven nogc proof across calls, aliases, imports and recompiles."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from threading import Timer

from async_tcp_test import LINK_LIBS, check_format, sanitizer_flags, toolchain
from self_host import bundle_compilers
from verify_check_server import GREETING, single
from verify_nogc_contract import CALL, DANGER, ENTRY, GENERIC, ORDINARY, SAFE


RECURSIVE = CALL + """fn first(n: i32): i32 {
  if (n == 0) { return 42; }
  return second(n - 1);
}
fn second(n: i32): i32 {
  if (n == 0) { return 42; }
  return first(n - 1);
}
fn main(): void {
  const a = (first);
  const b = a;
  std.println(apply(b, 5));
}
"""
ARROW = CALL + """fn main(): void {
  const f = (n: i32) => n + 1;
  const g = f;
  std.println(apply(g, 41));
}
"""
DIRECT = ORDINARY + """nogc fn compute(): i32 {
  const f = step;
  const g = f;
  const bump = (n: i32) => n + 1;
  return bump(g(40));
}
fn main(): void { std.println(compute()); }
"""
OVERLOAD = ORDINARY + SAFE.replace("step", "checked") + """fn pick(f: (n: i32) => i32): i32 { return 1; }
fn pick(f: nogc (n: i32) => i32): i32 { return 2; }
fn main(): void {
  const a = step;
  const b = checked;
  std.println(pick(step));
  std.println(pick(a));
  std.println(pick(checked));
  std.println(pick(b));
}
"""
# Only a private call target changes. Both revisions have the same signatures,
# byte length and AST positions, and the caller's source never changes.
CLEAN = """fn plus(x: i32): i32 { return x + 1; }
fn leak(x: i32): i32 {
  const s = std.json.stringify(x);
  return s.length as i32;
}
fn privateStep(n: i32): i32 { return plus(n); }
export fn step(n: i32): i32 { return privateStep(n); }
"""
BAD = CLEAN.replace("return plus(n);", "return leak(n);")


def verify_summary_reuse(cc, work, entry, lib):
    env = dict(os.environ, XTSC_EFFECT_DEBUG="1", XTSC_CC=str(work / "missing-clang"))
    env.pop("XTSC_CHECK_DEBUG", None)
    # Use the separate effect trace without altering the standard editor protocol.
    # Drain stderr only at EOF so a result-cache hit can omit its summary entirely.
    with subprocess.Popen([cc, "check-server"], cwd=work, env=env, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        timer = Timer(90, child.kill)
        timer.start()
        try:
            assert child.stdout.readline(96) == GREETING
            stamp = lib.stat().st_mtime_ns
            revisions = (CLEAN, CLEAN.replace("x + 1", "x + 2"), BAD, BAD, CLEAN)
            for seq, text in enumerate(revisions, 1):
                lib.write_text(text)
                os.utime(lib, ns=(stamp, stamp))
                child.stdin.write(f"check {seq} {str(entry).encode().hex()}\n".encode())
                child.stdin.flush()
                request, size = map(int, child.stdout.readline(96).split())
                assert request == seq and 0 < size < 1024 * 1024
                payload = child.stdout.read(size)
                assert child.stdout.read(1) == b"\n" and payload == single(cc, work, "check", entry)
                data = json.loads(payload)
                assert data["success"] == (text != BAD), data
                if text == BAD:
                    issue, = data["diagnostics"]
                    assert issue["code"] == "no_gc_violation" and Path(issue["path"]).name == lib.name, issue
            child.stdin.close()
            log = child.stderr.read()
            assert child.wait(timeout=8) == 0 and not child.stdout.read(), log
        finally:
            timer.cancel()
            if child.poll() is None:
                child.kill()
    samples = re.findall(rb"effects: reused (\d+), checked (\d+)", log)
    assert len(samples) >= 3 and int(samples[0][0]) == 0, log
    assert int(samples[1][0]) > 0 and int(samples[1][1]) > 0, log
    assert int(samples[2][1]) > 0, log


def verify(cc, sources, work, sanitize=False):
    example = sources / "examples/nogc-inference.xts"
    entry, lib = work / "main.xts", work / "lib.xts"
    exe, cache = work / "app.exe", work / "cache"

    def run(*args, code=0):
        p = subprocess.run(args, capture_output=True, timeout=90, cwd=work)
        assert p.returncode == code, (args, p.returncode, p.stdout[:640], p.stderr[:640])
        return p

    def query(error=None, *flags):
        p = run(cc, entry, "--check", "--json", *flags, code=int(bool(error)))
        data = json.loads(p.stdout)
        assert data["success"] == (not error) and not p.stderr, p
        if error:
            issue, = data["diagnostics"]
            assert issue["code"] == error and issue["end"] > issue["start"], issue
            return issue
        assert not data["diagnostics"]
        return data

    check_format(cc, example, work)
    for flags in ((), ("--no-gc",)):
        assert run(cc, "run", example, "--release", "--no-cache", *flags).stdout == b"42\n"
    for text, expected in [
        (RECURSIVE, b"42\n"),
        (ARROW, b"42\n"),
        (DIRECT, b"42\n"),
        (ORDINARY + GENERIC.replace("n => n + 1", "step"), b"42\n"),
        (ORDINARY + GENERIC.replace("n => n + 1", "n => step(n)"), b"42\n"),
        (OVERLOAD, b"1\n1\n2\n2\n"),
    ]:
        entry.write_text(text)
        query()
        flags = () if text == OVERLOAD else ("--no-gc",)
        assert run(cc, "run", entry, "--release", "--no-cache", *flags).stdout == expected
        if sanitize:
            runtime, c = sources / "src", work / "checked.c"
            run(cc, entry, "--emit=c", "--no-cache", *flags, "-o", c)
            run(toolchain(sources.parent), *sanitizer_flags(), "-I", runtime, "-I", runtime / "runtime",
                c, *LINK_LIBS, "-o", exe)
            assert run(exe).stdout == expected

    # Ordinary values with no known immutable origin must not regain a guarantee.
    for body in ("const op: Plain = step;", "let op = step;", "let source = step; const op = source;"):
        entry.write_text(ORDINARY + CALL + "fn main(): i32 { " + body + " return apply(op, 0); }")
        query("argument_type")
    entry.write_text(CALL + "fn useUnknown(op: Plain): i32 { return apply(op, 0); }")
    query("argument_type")

    for text in [
        DIRECT.replace("const f = step;", "const f: (n: i32) => i32 = step;"),
        DIRECT.replace("const f = step;", "let f = step;"),
        DANGER + RECURSIVE.replace("return first(n - 1);", "leak(n); return first(n - 1);"),
        DANGER + GENERIC.replace("n => n + 1", "leak"),
        DANGER + ARROW.replace("=> n + 1", "=> leak(n)"),
        DANGER + CALL + "fn main(): i32 { const a = leak; const b = a; return apply(b, 0); }",
        'fn render(s: string): string { return s + "!"; }\n'
        'fn main(): void { const f: nogc (s: string) => string = render; }',
        'fn render(s: string): string { return s + "!"; }\n'
        'nogc fn test(s: string): string { const f = render; return f(s); }',
    ]:
        entry.write_text(text)
        query("no_gc_violation")
    # A rejected overload trial is not a live nogc obligation.
    entry.write_text(DANGER + OVERLOAD.replace("pick(step)", "pick(leak)"))
    query()
    entry.write_text(DIRECT)
    query("no_alloc_violation", "--no-alloc")
    entry.write_text(DIRECT.replace("nogc fn compute", "fn compute"))
    query(None, "--no-gc")
    entry.write_text(ORDINARY + CALL + "fn main(): i32 { return apply(step, 0); }")
    query(None, "--no-gc")
    query("no_alloc_violation", "--no-alloc")

    if (sources / "examples/http-numbers.xts").is_file():
        # A synchronous borrow transfers only the last callback obligation,
        # independently for every call to the shared function body.
        visitor = ORDINARY + DANGER + CALL + """
fn invoke(n: i32, f: Plain): i32 { return f(n); }
fn forward(n: i32, f: Plain): i32 { return invoke(n, f); }
"""
        for body in ["const alias = step; return forward(41, alias);",
                     "return forward(41, n => n + 1);",
                     "return forward(41, step);"]:
            entry.write_text(visitor + "fn main(): i32 { " + body + " }")
            query(None, "--no-gc")
            query("no_alloc_violation", "--no-alloc")
        for action in ("alias(41)", "forward(41, alias)"):
            for binding in ("const alias = ((f));", "let alias = f;", "const alias: Plain = f;"):
                wrapper = "fn relay(f: Plain): i32 { " + binding + " return " + action + "; }"
                for target in ("step", "leak"):
                    entry.write_text(visitor + wrapper + "fn main(): i32 { return relay(" + target + "); }")
                    query()
                    safe = target == "step" and binding == "const alias = ((f));"
                    query(None if safe else "no_gc_violation", "--no-gc")
        entry.write_text(visitor + "fn skip(f: Plain): i32 { return 42; } fn main(): i32 { return skip(leak); }")
        query(None, "--no-gc")
        for body in ["forward(0, step); return forward(0, leak);",
                     "forward(0, leak); return forward(0, step);",
                     "const erased: Plain = step; return forward(0, erased);",
                     "let changed = step; return forward(0, changed);",
                     "return forward(0, n => leak(n));",
                     "const indirect = invoke; return indirect(0, step);"]:
            entry.write_text(visitor + "fn main(): i32 { " + body + " }")
            query()
            query("no_gc_violation", "--no-gc")
        entry.write_text(visitor + "nogc fn unchecked(f: Plain): i32 { return forward(0, f); }")
        query("no_gc_violation")
        entry.write_text(visitor + "fn source(): Plain { return leak; } fn main(): i32 { return invoke(0, source()); }")
        query()
        query("no_gc_violation", "--no-gc")
        entry.write_text(visitor + "fn two(a: Plain, b: Plain): i32 { return a(0) + b(0); } "
                         "fn main(): i32 { return two(leak, step); }")
        query()
        query("no_gc_violation", "--no-gc")

    entry.write_text(ENTRY)
    lib.write_text(CLEAN)
    verify_summary_reuse(cc, work, entry, lib)
    for flags in ((), ("--no-gc",)):
        args = [cc, entry, "--release", "--incremental", "--cache-dir", cache, "--verbose", *flags, "-o", exe]
        run(*args)
        assert b"0 compiled" in run(*args).stderr
        assert run(exe).stdout == b"42\n"
        before = exe.read_bytes()
        lib.write_text(BAD)
        issue = query("no_gc_violation", *flags)
        assert json.loads(run(*args, code=1).stdout)["diagnostics"] == [issue]
        assert exe.read_bytes() == before
        lib.write_text(CLEAN.replace("x + 1", "x + 2"))
        run(*args)
        assert run(exe).stdout == b"43\n"
        lib.write_text(CLEAN)
    print(f"{cc.parent.name}: nogc inference, overloads, recursion and dependency edits passed", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("requires Python assertions enabled")
    bundle = args.bundle.resolve(strict=True)
    for compiler in bundle_compilers(bundle):
        with tempfile.TemporaryDirectory(prefix="xts nogc inference ") as directory:
            verify(compiler, bundle / "sources", Path(directory).resolve(), args.sanitize)
