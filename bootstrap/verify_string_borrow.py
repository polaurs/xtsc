#!/usr/bin/env python3
"""Prove argument lifetimes with source sites, running binaries and split cache edits."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from async_tcp_test import LINK_LIBS, cache_transitions, check_format, sanitizer_flags, toolchain
from self_host import bundle_compilers

CHAIN = '''type Label = { readonly text: string; };
fn label(i: i32): string { return "item-" + i; }
fn pack(i: i32): Label { return { text: "item-" + i }; }
fn forward<T>(t: T, x: string): usize { const a = (((x))); const b = a; return measure(((b))); }
fn measure(s: string): usize { return (((s))).length; }
fn measure(i: i32): usize { return 3; }
fn main(): void {
  const t = label(10);
  const a = (((t)));
  const b = a;
  std.println(forward<i32>(9, (((b)))));
  std.println(measure(label(11)));
  std.println(measure("abc" + 123));
  std.println(measure((123).toString()));
  std.println(measure(pack(123).text));
}
'''

ESCAPE = '''class Box { text: string = ""; }
fn label(i: i32): string { return "item-" + i; }
fn measure(text: string): usize { return text.length; }
fn keep(read: string, kept: string): string {
  if (measure(read) == 0) { return ""; }
  const alias = (((kept)));
  if (alias.length == 0) { return ""; }
  return ((alias));
}
fn save(text: string, box: Box): usize {
  const alias = text;
  box.text = (((alias)));
  return text.length;
}
fn closeOver(text: string): () => usize { return () => text.length; }
fn mutable(text: string): usize { let tmp = text; return tmp.length; }
fn recursive(text: string, n: i32): usize {
  if (n == 0) { return text.length; }
  return recursive(text, n - 1);
}
fn escaped(): string {
  const left = label(1);
  const right = label(2);
  return keep(left, right);
}
fn mixed(): string {
  const text = label(3);
  const alias = ((text));
  if (measure(alias) == 0) { return ""; }
  return alias;
}
fn main(): void {
  std.println(escaped());
  std.println(mixed());
  const box = new Box();
  const saved = label(4);
  std.println(save(saved, box));
  std.println(box.text);
  const captured = label(5);
  const callback = closeOver(captured);
  std.println(callback());
  const changed = label(6);
  std.println(mutable(changed));
  const indirect: (s: string) => usize = measure;
  const value = label(7);
  std.println(indirect(value));
  const again = label(8);
  std.println(recursive(again, 1));
}
'''

EDGES = '''fn measure(text: string): usize { return text.length; }
fn wrap(text: string): string { return "" + text; }
fn main(): void {
  std.println(measure(wrap("S64")));
  for (let n: i32 = 0; n < 200; n++) {
    const text = wrap("S65");
    if (measure(text) != 65) { return; }
  }
  std.println(measure(wrap("S65")));
}
'''.replace("S64", "🌲" * 32).replace("S65", "🌲" * 32 + "x")

MODULE = '''export fn size(s: string): usize {
  const a = ((s));
  return a.length;
}
'''
CALLER = '''import { size } from "./helper";
fn label(i: i32): string { return "item-" + i; }
fn main(): void {
  const text = label(20);
  std.println(size(text));
}
'''


def verify(compiler, bundle, root, sanitize):
    env = dict(os.environ, ASAN_OPTIONS="detect_stack_use_after_return=1")

    def run(*args):
        result = subprocess.run(args, cwd=root, capture_output=True, env=env, timeout=90)
        assert not result.returncode, (args, result.stdout[:800], result.stderr[:1400])
        return result

    src = root / "main.xts"
    exe = root / "main.exe"
    c_file = root / "main.c"
    sample = bundle / "sources/examples/string-borrow.xts"
    check_format(compiler, sample, root)

    def plan(text):
        src.write_text(text, encoding="utf-8")
        sites = json.loads(run(compiler, src, "--explain-alloc", "--json").stdout)["sites"]
        for row in sites:
            if row["kind"] == "string-borrow":
                assert (row["storage"], row["allocation"], row["release"]) == ("borrowed", "none", "caller")
        return sites

    def execute(expected, allocated):
        result = run(exe)
        assert result.stdout == expected.encode(), (expected, result.stdout)
        metrics = json.loads(result.stderr)
        memory = metrics["memory"]
        if allocated is not None:
            assert memory["allocatedBytes"] == allocated, metrics
            assert memory["heapUsed"] == memory["objectAllocations"] == metrics["gc"]["cycles"] == 0, metrics
        return memory

    def test(expected, allocated):
        for flags in ((), ("--incremental",)):
            run(compiler, src, "--metrics", "--release", "--no-cache", *flags, "-o", exe)
            execute(expected, allocated)
        if sanitize:
            runtime = bundle / "sources/src"
            run(compiler, src, "--metrics", "--emit=c", "-o", c_file)
            run(toolchain(bundle), *sanitizer_flags(), "-I", runtime, "-I", runtime / "runtime",
                c_file, *LINK_LIBS, "-o", exe)
            execute(expected, allocated)

    sample_text = sample.read_text(encoding="utf-8")
    sites = plan(sample_text)
    result, = [r for r in sites if r["kind"] == "string-result"]
    borrow, = [r for r in sites if r["kind"] == "string-borrow"]
    assert result["storage"] == "local" and "unprovenUse" not in result
    assert src.read_bytes()[borrow["start"]:borrow["end"]] == b"text"
    test("488890\n", 0)

    sites = plan(CHAIN)
    assert any(r["kind"] == "record-result" and r["storage"] == "local-fields" for r in sites)
    assert any(r["kind"] == "number-text" and r["storage"] == "stack" for r in sites)
    assert sum(r["kind"] == "string-borrow" for r in sites) == 6
    test("7\n7\n6\n3\n8\n", 0)
    plan(EDGES)
    test("64\n65\n", 201 * 65 * 2)

    sites = plan(ESCAPE)
    # Allocation spans index UTF-8 bytes on disk, including Windows CRLFs.
    data = src.read_bytes()
    actual = {data[s["start"]:s["end"]].decode("utf-8"): s["storage"]
              for s in sites if s["kind"] == "string-result"}
    for i in range(1, 9):
        assert actual[f"label({i})"] == ("local" if i == 1 else "managed"), actual
    test("item-2\nitem-3\n6\nitem-4\n6\n6\n6\n6\n", None)

    # Even a same-named parameter or a same-signature native declaration
    # cannot grant a borrow to an unproven call.
    for body in ('declare fn size(s: string): usize;',
                 'fn size(s: string): usize { const t = s.toString(); return t.length; }',
                 'fn size(s: string): usize { if (true) { const s = "abc"; return s.length; } return 0; }'):
        program = body + CALLER.split(";", 1)[1]
        if body.startswith("declare"):
            program = program.replace("std.println(size(text));", "unsafe(() => { std.println(size(text)); });")
        sites = plan(program)
        assert not any(s["kind"] == "string-borrow" for s in sites), sites
        assert any(s["kind"] == "string-result" and s["storage"] == "managed" for s in sites)

    # Keep the signature identical. A body change must invalidate both the
    # summary and the caller's generated code, in both directions.
    helper = root / "helper.xts"
    changed = MODULE.replace("const a", "let a")
    for text, cache in cache_transitions(MODULE, changed):
        state = "local" if text == MODULE else "managed"
        helper.write_text(text)
        sites = plan(CALLER)
        result, = [s for s in sites if s["kind"] == "string-result"]
        assert result["storage"] == state, sites
        log = run(compiler, src, "--metrics", "--release", "--incremental", "--verbose",
                  "--cache-dir", root / "cache", "-o", exe).stderr
        assert f"C/ABI cache {cache}".encode() in log, log
        if cache == "hit":
            assert b"0 compiled" in log, log
        memory = execute("7\n", None)
        assert memory["allocatedBytes"] == (0 if state == "local" else 14), memory
    print(f"{compiler.parent.name}: string borrows, per-argument escape, aliases, UTF-16 and split cache passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("requires Python assertions enabled")
    bundle = args.bundle.resolve(strict=True)
    for compiler in bundle_compilers(bundle):
        with tempfile.TemporaryDirectory(prefix="xts string borrow ") as folder:
            verify(compiler, bundle, Path(folder).resolve(), args.sanitize)
