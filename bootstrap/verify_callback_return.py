#!/usr/bin/env python3
"""Check synchronous callback results, direct wrappers and lifetime fallbacks."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from async_tcp_test import LINK_LIBS, cache_transitions, check_format, sanitizer_flags, toolchain
from self_host import bundle_compilers

PLAIN = '''fn label(i: i32): string { return `id-${i}`; }
fn forward<T>(read: (i: i32) => T): T { return ((read(42))); }
fn length(read: (i: i32) => string): usize { return forward(read).length; }
fn main(): void {
  const direct = label;
  const constant = (): string => "ok";
  std.println(length(direct));
  std.println(length((i: i32) => `a${i}`));
  std.println(constant());
}
'''

CAPTURE = '''type Row = { message: string; };
fn call(cb: () => Row): Row { return cb(); }
fn test(i: i32): usize {
  const wrap = (): Row => { return { message: `row-${i}` }; };
  const row = call(wrap);
  const read = (n: i32): Row => ({ message: `id-${n}` });
  const second = read(i);
  return row.message.length + second.message.length;
}
fn main(): void { std.println(test(13)); }
'''

# Both producer order and output order matter. The long original must
# remain valid when a second result is produced, even with nested forwarding.
LONG = '''import { prof } from "std";
type Initial = { count: u32; data: string; };
type Final = { body: string; code: u32; };
fn pack(data: string): Initial { return { data, count: 4 }; }
fn map(row: Initial): Final { return { code: row.count, body: ((row.data)) }; }
fn generate(): Initial { return pack((`LONG${prof.memory().heapUsed % 10}`)); }
fn call(next: () => Initial): Initial { return ((next())); }
fn convert(next: () => Initial): Final { return map((call(next))); }
fn work(): usize {
  const first = convert(generate);
  const second = convert(generate);
  std.println(prof.memory().heapUsed);
  return first.body.length + second.body.length;
}
fn main(): void {
  std.println(work());
  std.println(prof.memory().heapUsed);
}
'''.replace("LONG", "x" * 64)

# The destination must not be shared by two alternatives or by fields
# forwarded from the same argument. Side effects run once, left to right.
SHARED = '''type Two = { a: string; b: string; };
fn duplicate(t: string): Two { return { a: t, b: t }; }
fn select(x: string, y: string, first: boolean): Two {
  if (first) { return { a: x, b: y }; }
  return { a: y, b: x };
}
fn work(): string {
  let i: i32 = 0;
  const next = (): string => { i++; return `LONG${i}`; };
  let held = "none";
  {
    const pair = duplicate(next());
    std.println(pair.a.length);
    held = pair.b;
  }
  const selected = select(next(), next(), false);
  std.println(selected.a);
  std.println(selected.b);
  std.println(i);
  return held;
}
fn main(): void { std.println(work()); }
'''.replace("LONG", "y" * 65)

RETAIN = '''type Row = { text: string; };
fn fresh(n: i32): Row { return { text: `LONG${n}` }; }
fn saved(row: Row): () => string { return () => row.text; }
fn cache(read: (i: i32) => Row): () => string {
  const value = read(18);
  return saved(value);
}
fn forward(read: () => string): string { return read(); }
fn main(): void {
  const read = cache(fresh);
  std.println(forward(read).length);
  const other = cache(fresh);
  std.println(forward(other).length);
  std.println(read());
}
'''.replace("LONG", "z" * 65)

# A string behind a second captured callback may require environment objects,
# but subsequent calls should not allocate strings on the entry heap.
NESTED = '''import { prof } from "std";
type Row = { message: string; };
fn repeat(read: () => Row): usize {
  const before = prof.memory().allocatedBytes;
  for (let i: usize = 0; i < 1000; i++) {
    const row = ((read()));
    if (row.message.length != 5) { return 1; }
  }
  return prof.memory().allocatedBytes - before;
}
fn run(i: i32): usize {
  const read = () => `row-${i}`;
  const make = (): Row => { return { message: ((read())) }; };
  return repeat(make);
}
fn main(): void { std.println(run(8)); }
'''

LIB = '''export type Row = { body: string; };
export fn wrap(item: string, save: (s: string) => void): Row {
  return { body: item };
}
'''
KEEP = LIB.replace("  return", "  save(item);\n  return")
CALLER = '''import { wrap } from "./lib";
fn render(tail: string): string { return `LONG${tail}`; }
fn run(): string {
  let kept = "initial";
  const remember = (s: string): void => { kept = s; };
  {
    const row = wrap(render("k"), remember);
    std.println(row.body.length);
  }
  return kept;
}
fn main(): void { std.println(run()); }
'''.replace("LONG", "k" * 64)


def verify(compiler, bundle, work, sanitize):
    env = dict(os.environ, ASAN_OPTIONS="detect_stack_use_after_return=1")

    def run(*args):
        result = subprocess.run(args, cwd=work, env=env, capture_output=True, timeout=90)
        assert result.returncode == 0, (args, result.returncode, result.stdout[:600], result.stderr[:1400])
        return result

    entry, lib = work / "main.xts", work / "lib.xts"
    exe, emitted = work / "run.exe", work / "run.c"

    def check(output, expected):
        result = run(exe)
        assert result.stdout == output, (result.stdout, output)
        stats = json.loads(result.stderr)
        assert not stats["gc"]["cycles"] and not any(stats["resources"].values()), stats
        if expected is not None:
            memory = stats["memory"]
            assert (memory["allocatedBytes"], memory["heapUsed"]) == expected, stats

    def sanitized():
        src = bundle / "sources/src"
        run(compiler, entry, "--metrics", "--emit=c", "-o", emitted)
        run(toolchain(bundle), *sanitizer_flags(), "-I", src, "-I", src / "runtime",
            emitted, *LINK_LIBS, "-o", exe)

    example = bundle / "sources/examples/callback-return.xts"
    check_format(compiler, example, work)
    y = b"y" * 65
    for source, output, stats in [
        (example.read_text(), b"5388890\n", (0, 0)),
        (PLAIN, b"5\n3\nok\n", (0, 0)),
        (CAPTURE, b"11\n", (0, 0)),
        (NESTED, b"0\n", None),
        (LONG, b"260\n130\n0\n", (260, 0)),
        (SHARED, b"66\n" + y + b"3\n" + y + b"2\n3\n" + y + b"1\n", None),
        (RETAIN, b"67\n67\n" + b"z" * 65 + b"18\n", None),
    ]:
        entry.write_text(source)
        for flags in ([], ["--incremental"]):
            run(compiler, entry, "--release", "--metrics", "--no-cache", *flags, "-o", exe)
            check(output, stats)
        if sanitize:
            sanitized()
            check(output, stats)

    # Only the wrapper body changes. The caller must stop using a local
    # destination if the wrapper starts retaining the parameter.
    entry.write_text(CALLER)
    for source, state in cache_transitions(LIB, KEEP):
        lib.write_text(source)
        build = run(compiler, entry, "--metrics", "--incremental", "--cache-dir", work / "cache",
                    "--verbose", "-o", exe)
        assert f"C/ABI cache {state}".encode() in build.stderr, build.stderr
        output = b"65\n" + (b"initial" if source == LIB else b"k" * 65) + b"\n"
        check(output, None)
        if sanitize and state == "miss":
            sanitized()
            check(output, None)
    print(f"{compiler.parent.name}: callback results, wrappers, captured values and cache passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("requires Python assertions enabled")
    bundle = args.bundle.resolve(strict=True)
    for compiler in bundle_compilers(bundle):
        with tempfile.TemporaryDirectory(prefix="xts callback return ") as directory:
            verify(compiler, bundle, Path(directory).resolve(), args.sanitize)
