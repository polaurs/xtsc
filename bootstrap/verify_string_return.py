#!/usr/bin/env python3
"""Validate caller-owned synchronous string results and their escape paths."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from async_tcp_test import LINK_LIBS, check_format, sanitizer_flags, toolchain
from self_host import bundle_compilers

SHORT = '''fn digits(i: i32): string { return i.toString(); }
fn choose(i?: i32): string {
  if (i == null) { return "n" + digits(0); }
  const result = `item-${i}`;
  return (result);
}
fn choose(s: string): string { return `item-${s}`; }
fn echo<T>(unused: T, i: i32): string { return choose(i); }
fn forward(n: i32): string { return echo<string>("", n); }
fn main(): void {
  const a = (forward(42));
  const b = choose("你好");
  const line = `${a}:${b}:${choose()}:${digits(-23)}`;
  std.println(line);
  std.println(choose(101));
  std.println((digits(-123)).length);
}
'''

EDGES = '''fn wrap(s: string): string { return `${s}`; }
fn main(): void {
  std.println(wrap("").length);
  std.println(wrap("S64").length);
  for (let i: i32 = 0; i < 2000; i++) {
    const value = wrap("S65");
    if (value.length != 65) { return; }
    if (i == 1) { std.println(value); }
    if (i % 2 == 0) { continue; }
  }
  std.println(wrap("LONG").length);
}
'''.replace("S64", "🌲" * 32).replace("S65", "🌲" * 32 + "x").replace("LONG", "a" * 4097)

ESCAPES = '''import { Map } from "collect";
class Box {
  count: i32 = 0;
  text: string = "";
  next(): i32 { this.count++; return this.count; }
}
fn render(i: i32): string { return `value-${i}`; }
fn save(b: Box): string {
  b.text = `saved-${b.next()}`;
  return `result-${b.next()}`;
}
fn capture(i: i32): () => string {
  const value = render(i);
  return () => value;
}
fn via(callback: (n: i32) => string): string { return callback(8); }
fn mixed(b: Box, early: boolean): string {
  if (early) { return b.text; }
  return render(b.next());
}
fn recurse(n: i32): string {
  if (n == 0) { return render(n); }
  return recurse(n - 1);
}
fn run(): void {
  const box = new Box();
  std.println(save(box).length);
  std.println(`${render(box.next())}-${render(box.next())}`);
  std.println(mixed(box, true));
  std.println(mixed(box, false));
  const cb = capture(7);
  const table = new Map<string, string>();
  {
    const local = render(6);
    table.set(render(9), local);
  }
  std.println(recurse(8));
  std.println(table.get("value-9")!);
  std.println(cb());
  std.println(via(render));
  std.println(box.count);
}
async fn main(): Promise<void> {
  const saved = capture(11);
  const captured = capture(12);
  run();
  for (let i: i32 = 0; i < 2; i++) {
    std.println(render(i).length);
    await std.os.sleep(1);
  }
  std.println(saved());
  std.println(captured());
}
'''
SAVED = "8\nvalue-3-value-4\nsaved-1\nvalue-5\nvalue-0\nvalue-6\nvalue-7\nvalue-8\n5\n7\n7\nvalue-11\nvalue-12\n"


def verify(compiler, bundle, directory, sanitize):
    env = dict(os.environ, ASAN_OPTIONS="detect_stack_use_after_return=1")

    def run(*args, status=0):
        result = subprocess.run(args, cwd=directory, capture_output=True, env=env, timeout=90)
        assert result.returncode == status, (args, result.returncode, result.stdout[:800], result.stderr[:1400])
        return result

    entry = directory / "main.xts"
    helper = directory / "helper.xts"
    binary = directory / "main.exe"
    generated = directory / "main.c"
    example = bundle / "sources/examples/string-return.xts"
    check_format(compiler, example, directory)
    source = example.read_text(encoding="utf-8")

    def execute(expected, *, allocations=None, peak=False):
        result = run(binary)
        assert result.stdout == expected.encode(), (expected, result.stdout)
        metrics = json.loads(result.stderr)
        memory = metrics["memory"]
        if allocations is not None:
            assert memory["allocatedBytes"] == allocations and memory["heapUsed"] == 0, metrics
            assert memory["heapCapacity"] == 0 and metrics["gc"]["cycles"] == 0, metrics
        if peak and sys.platform == "darwin":
            assert memory["peakRss"] < 3 * 1024 * 1024, metrics
        return memory

    def build(*options):
        return run(compiler, entry, "--release", "--metrics", "-o", binary, *options)

    for async_entry in (False, True):
        entry.write_text(source.replace("fn main(): i32", "async fn main(): Promise<i32>") if async_entry else source)
        build("--no-cache")
        memory = execute("22888890\n", allocations=0, peak=True)
        print(f"{compiler.parent.name}: async={async_entry} peak={memory['peakRss']} allocated=0 GC=0", flush=True)

    # The helper can gain or lose the hidden entry point without changing its
    # XTS signature. Check that callers never link against a stale declaration.
    function, rest = source.split("fn work")
    helper.write_text("export " + function)
    entry.write_text('import { render } from "./helper";\nfn work' + rest)
    build("--no-cache")
    execute("22888890\n", allocations=0)
    for mode in ("--emit=header", "--emit=decl", "--emit=obj"):
        output = "native.d.xts" if mode == "--emit=decl" else "native"
        rejected = run(compiler, helper, mode, "-o", directory / output, status=1)
        assert json.loads(rejected.stdout)["diagnostics"][0]["code"] == "unsupported_c_export", rejected.stdout
    constant = 'export fn render(i: i32): string { return "fixed"; }\n'
    for text, state, expected in (("export " + function, "miss", "22888890"),
                                  ("export " + function, "hit", "22888890"),
                                  (constant, "miss", "2500000"),
                                  ("export " + function.replace("request-", "req-"), "miss", "20888890")):
        helper.write_text(text)
        trace = build("--incremental", "--verbose", "--cache-dir", directory / "split").stderr
        assert f"C/ABI cache {state}".encode() in trace, trace
        if state == "hit":
            assert b"0 compiled" in trace, trace
        execute(expected + "\n", allocations=0)

    for text, expected, allocated in (
        (SHORT, "item-42:item-你好:n0:-23\nitem-101\n4\n", 0),
        (EDGES, "0\n64\n" + "🌲" * 32 + "x\n4097\n", (2000 * 65 + 4097) * 2),
        (ESCAPES, SAVED, None),
    ):
        entry.write_text(text, encoding="utf-8")
        for flags in ((), ("--incremental",)):
            build("--no-cache", *flags)
            execute(expected, allocations=allocated)
        if sanitize:
            runtime = bundle / "sources/src"
            run(compiler, entry, "--metrics", "--emit=c", "-o", generated)
            run(toolchain(bundle), *sanitizer_flags(), "-I", runtime, "-I", runtime / "runtime",
                generated, *LINK_LIBS, "-o", binary)
            execute(expected, allocations=allocated)
    print(f"{compiler.parent.name}: cross-module cache, ABI, UTF-16, ordering, captures and suspension passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("requires Python assertions enabled")
    bundle = args.bundle.resolve(strict=True)
    for compiler in bundle_compilers(bundle):
        with tempfile.TemporaryDirectory(prefix="xts string results ") as root:
            verify(compiler, bundle, Path(root).resolve(), args.sanitize)
