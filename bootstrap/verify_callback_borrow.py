#!/usr/bin/env python3
"""Verify per-parameter callback borrowing and statement-level Buffer lifetimes."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from async_tcp_test import LINK_LIBS, check_format, sanitizer_flags, toolchain
from self_host import bundle_compilers

CALLS = """fn invoke<T>(f: () => T): T {
  const alias = ((f));
  return alias();
}
fn forward(next: () => i32): i32 {
  const copy = next;
  return invoke(copy);
}
fn main(): void {
  let n: i32 = 40;
  const inc = (): i32 => { n++; return n; };
  std.println(forward(inc));
  std.println(forward(((inc))));
  std.println(n);
}
"""

# Only the second callback escapes. Return it via a grouped immutable alias.
MIXED = """fn choose(read: () => i32, keep: () => i32): () => i32 {
  std.println(read());
  const later = (((keep)));
  return (later);
}
fn make(a: i32, b: i32): () => i32 {
  return choose(() => a, () => b);
}
fn main(): void {
  const a = make(1, 2);
  const b = make(3, 4);
  std.println(a());
  std.println(b());
}
"""

CAPTURE = """fn save(cb: () => i32): () => i32 { return () => cb(); }
fn make(n: i32): () => i32 { return save(() => n); }
fn main(): void {
  const first = make(17);
  const second = make(18);
  std.println(first());
  std.println(second());
}
"""

INDIRECT = """fn invoke(f: () => i32): i32 { return f(); }
fn main(): void {
  const dispatch = invoke;
  const n: i32 = 99;
  std.println(dispatch(() => n));
}
"""

CONTROL = """import { bytes, prof } from "std";
fn count(n: i32): usize {
  let a: Array<u8, 256>;
  a[2] = 7;
  const first = ((bytes.from(a)));
  const later = bytes.from(a);
  const view = ((first));
  let sum: usize = 0;
  for (let i: i32 = 0; i < n; i++) {
    if (prof.memory().heapUsed != 512) { return 1; }
    if (i == 1) { continue; }
    if (i == 4) { break; }
    sum = sum + (bytes.at(view, 2)! as usize);
  }
  if (prof.memory().heapUsed != 256) { return 2; }
  if (n == 0) { sum = later.length; }
  else { sum = sum + later.length; }
  if (prof.memory().heapUsed != 0) { return 3; }
  return sum;
}
fn main(): void {
  std.println(count(0));
  std.println(count(6));
  let raw: Array<u8, 256>;
  const a = bytes.from(raw);
  const b = bytes.from(raw);
  std.println(a.length + b.length);
  std.println(prof.memory().heapUsed);
}
"""

SUSPEND = """import { bytes, fs, os, prof } from "std";
async fn main(): Promise<i32> {
  const src = fs.createReadableStream("input");
  const dst = fs.createWritableStream("output");
  if (!src.ok || !dst.ok) { return 1; }
  const reader = src.stream;
  const writer = dst.stream;
  const start = prof.memory().heapUsed;
  const chunk = await reader.readAll();
  if (!chunk.ok) { return 2; }
  const view = chunk.data;
  const dup = bytes.concat(view, view);
  await os.sleep(1);
  if (prof.memory().heapUsed != start + 772) { return 3; }
  const one = await writer.writeAll(view);
  if (!one.ok || prof.memory().heapUsed != start + 514) { return 4; }
  const two = await writer.writeAll(dup);
  if (!two.ok || prof.memory().heapUsed != start) { return 5; }
  if (!writer.commit().ok) { return 6; }
  return 0;
}
"""

LIB = """export fn invoke(cb: () => i32): i32 {
  const alias = cb;
  return alias();
}
"""
MAIN = """import { invoke } from "./lib";
fn main(): void {
  const n: i32 = 42;
  std.println(invoke(() => n));
}
"""


def verify(compiler, bundle, root, sanitize):
    env = dict(os.environ, ASAN_OPTIONS="detect_stack_use_after_return=1")

    def run(*args):
        r = subprocess.run(args, cwd=root, env=env, timeout=90, capture_output=True)
        assert r.returncode == 0, (args, r.returncode, r.stdout[:480], r.stderr[:1050])
        return r

    def check(name, expected, objects):
        r = run(exe)
        stats = json.loads(r.stderr)
        assert r.stdout == expected, (name, r.stdout, expected)
        assert stats["memory"]["objectAllocations"] == objects, (name, stats)
        assert not any(stats["resources"].values()) and not stats["gc"]["cycles"], (name, stats)
        if not objects:
            assert not stats["memory"]["heapUsed"], (name, stats)
        if name == "suspend":
            output = root / "output"
            assert output.read_bytes() == data * 3
            output.unlink()

    examples = bundle / "sources/examples"
    callback = examples / "borrowed-callback.xts"
    last = examples / "last-use.xts"
    for example in (callback, last):
        check_format(compiler, example, root)
    src, lib = root / "main.xts", root / "lib.xts"
    exe, emitted = root / "test.exe", root / "test.c"
    data = bytes(range(256)) + b"!"
    (root / "input").write_bytes(data)
    for name, code, expected, objects in [
        ("loop", callback.read_text(), b"249999500000\n", 0),
        ("last", last.read_text(), b"4096\n4096\n0\n", 0),
        ("generic", CALLS, b"41\n42\n42\n", 0),
        ("mixed", MIXED, b"1\n3\n2\n4\n", 4),
        ("capture", CAPTURE, b"17\n18\n", 8),
        ("indirect", INDIRECT, b"99\n", 2),
        ("control", CONTROL, b"256\n277\n512\n0\n", 0),
        ("suspend", SUSPEND, b"", 0),
    ]:
        src.write_text(code)
        for flags in ([], ["--incremental"]):
            run(compiler, src, "--metrics", "--release", "--no-cache", *flags, "-o", exe)
            check(name, expected, objects)
        if sanitize:
            native = bundle / "sources/src"
            run(compiler, src, "--metrics", "--emit=c", "-o", emitted)
            run(toolchain(bundle), *sanitizer_flags(), "-I", native, "-I", native / "runtime",
                emitted, *LINK_LIBS, "-o", exe)
            check(name, expected, objects)

    # An unchanged caller must be rebuilt when the callee starts retaining cb.
    retained = "fn keep(f: () => i32): () => i32 { return f; }\n" + LIB.replace("= cb;", "= keep(cb);")
    src.write_text(MAIN)
    for source, cache in [(LIB, "miss"), (LIB, "hit"), (retained, "miss"), (retained, "hit"), (LIB, "miss")]:
        lib.write_text(source)
        result = run(compiler, src, "--incremental", "--metrics", "--verbose", "--cache-dir", root / "cache", "-o", exe)
        assert f"C/ABI cache {cache}".encode() in result.stderr, result.stderr
        check(cache, b"42\n", 0 if source == LIB else 2)
    print(f"{compiler.parent.name}: callback borrows, escapes, last uses, async writes and split cache passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("requires Python assertions enabled")
    bundle = args.bundle.resolve(strict=True)
    for compiler in bundle_compilers(bundle):
        with tempfile.TemporaryDirectory(prefix="xts callback borrow ") as work:
            verify(compiler, bundle, Path(work).resolve(), args.sanitize)
