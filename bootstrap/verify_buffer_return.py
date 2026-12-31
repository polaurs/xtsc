#!/usr/bin/env python3
"""Exercise explicit result storage, short borrows and conservative fallbacks."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from async_tcp_test import LINK_LIBS, cache_transitions, check_format, sanitizer_flags, toolchain
from self_host import bundle_compilers

COPIES = '''import { bytes, prof } from "std";
fn view(b: bytes.Buffer): usize { return b.length; }
fn again(b: bytes.Buffer): usize { const a = (b); return view(a); }
fn encoded(text: string): bytes.EncodeResult { return bytes.fromUtf8(text); }
fn run(): i32 {
  const small = encoded("a🌲");
  if (!small.ok) { return 1; }
  const buf = small.value;
  if (again(buf) != 5 || bytes.at(buf, 1)! != 240) { return 2; }
  if (view(bytes.slice(buf, 0, 0)) != 0 || bytes.concat(buf, buf).length != 10) { return 3; }
  let raw: Array<u8, 129>;
  raw[128] = 17;
  const local = bytes.from(raw);
  raw[128] = 33;
  const head = bytes.slice(local, 0, 128);
  if (prof.memory().heapUsed != 130 || head.length != 128 || bytes.at(local, 128)! != 17) { return 4; }
  const joined = bytes.concat(head, local);
  if (joined.length != 257 || bytes.at(joined, 256)! != 17) { return 5; }
  if (prof.memory().heapUsed != 388) { return 6; }
  return 0;
}
fn main(): i32 { return run(); }
'''

ESCAPE = '''import { bytes, os } from "std";
fn make(x: u8): bytes.Buffer {
  const a: Array<u8, 3> = [x, 2, 3];
  return bytes.from(a);
}
fn identity(x: bytes.Buffer): bytes.Buffer { const a = x; return (a); }
fn retained(x: bytes.Buffer): () => u8 { return () => bytes.at(x, 0)!; }
fn choose(x: bytes.Buffer, y: bytes.Buffer): bytes.Buffer {
  if (x.length == 3) { return y; }
  return make(8);
}
fn indirect(f: (x: u8) => bytes.Buffer): bytes.Buffer { return f(9); }
fn overlap(flag: boolean): bytes.Buffer {
  const a = make(11);
  const b = make(12);
  if (flag) { return a; }
  return b;
}
async fn main(): Promise<i32> {
  let outer = make(0);
  let saved = retained(outer);
  {
    const a = make(4);
    const b = ((a));
    outer = ((b));
    saved = retained(make(5));
  }
  const same = identity(make(6));
  const mixed = choose(make(7), make(8));
  const other = indirect(make);
  await os.sleep(1);
  if (bytes.at(outer, 0)! != 4 || saved() != 5 || bytes.at(same, 0)! != 6) { return 1; }
  if (bytes.at(mixed, 0)! != 8 || bytes.at(other, 0)! != 9) { return 2; }
  if (bytes.at(overlap(true), 0)! != 11 || bytes.at(overlap(false), 0)! != 12) { return 3; }
  return 0;
}
'''

FRAMES = '''import { bytes, fs, os, prof } from "std";
fn make(): bytes.Buffer {
  let a: Array<u8, 131>;
  a[130] = 255;
  return bytes.from(a);
}
fn last(input: bytes.Buffer): u8 { return bytes.at(input, input.length - 1)!; }
async fn send(): Promise<i32> {
  const output = fs.createWritableStream("output");
  if (!output.ok) { return 1; }
  const writer = output.stream;
  for (let i: usize = 0; i < 4; i++) {
    const data = make();
    const view = data;
    const copy = bytes.concat(view, data);
    await os.sleep(1);
    if (prof.memory().heapUsed != 394 || last(view) != 255) { return 2; }
    const sent = await writer.writeAll(copy);
    if (!sent.ok || sent.bytesWritten != 262 || last(copy) != 255) { return 3; }
    if (i == 2) { break; }
    continue;
  }
  if (!writer.commit().ok) { return 4; }
  return 0;
}
async fn main(): Promise<i32> {
  const status = await send();
  if (status != 0) { return status; }
  const f = fs.createReadableStream("output");
  if (!f.ok) { return 5; }
  const chunk = await f.stream.readAll();
  if (!chunk.ok || chunk.data.length != 786 || last(chunk.data) != 255) { return 6; }
  return 0;
}
'''

MODULE = '''import { bytes } from "std";
export fn create(): bytes.Buffer {
  const a: Array<u8, 3> = [17, 18, 19];
  const value = bytes.from(a);
  const alias = ((value));
  return alias;
}
export fn choose(short: bytes.Buffer, stored: bytes.Buffer): bytes.Buffer {
  if (short.length == 0) { return create(); }
  return ((stored));
}
'''
CALLER = '''import { bytes } from "std";
import { create, choose } from "./lib";
fn main(): i32 {
  const result = choose(create(), create());
  if (bytes.at(result, 2)! != 19) { return 1; }
  return 0;
}
'''


def verify(compiler, bundle, directory, sanitize):
    env = dict(os.environ, ASAN_OPTIONS="detect_stack_use_after_return=1")

    def run(*args, status=0):
        result = subprocess.run(args, cwd=directory, capture_output=True, env=env, timeout=90)
        assert result.returncode == status, (args, result.returncode, result.stdout[:200], result.stderr[:1500])
        return result

    entry = directory / "main.xts"
    exe = directory / "test.exe"
    c_file = directory / "main.c"
    example = bundle / "sources/examples/buffer-return.xts"
    check_format(compiler, example, directory)
    short = example.read_text(encoding="utf8")
    output = directory / "output"

    def check(source, allocated):
        result = run(exe)
        assert result.stdout == (b"6500000\n" if source == short else b""), result.stdout
        stats = json.loads(result.stderr)
        m = stats["memory"]
        assert not any(stats["resources"].values()) and stats["gc"]["cycles"] == 0, stats
        if allocated is not None:
            assert m["allocatedBytes"] == allocated and m["heapUsed"] == m["heapCapacity"] == 0, stats
        else:
            assert m["heapUsed"] > 0, stats
        if source == FRAMES:
            assert output.read_bytes() == (bytes(130) + b"\xff") * 6

    def native(src):
        run(toolchain(bundle), *sanitizer_flags(), "-I", src, "-I", src / "runtime", c_file,
            *LINK_LIBS, "-o", exe)

    copies = COPIES
    if example.with_name("last-use.xts").exists():
        # local is dropped after concat. joined remains live through its final check.
        copies = copies.replace("if (joined.length", "if (prof.memory().heapUsed != 258 || joined.length")
        copies = copies.replace("heapUsed != 388", "heapUsed != 0")
    for source, allocated in [(short, 0), (copies, 388), (ESCAPE, None), (FRAMES, 1182 + 786)]:
        entry.write_text(source, encoding="utf8")
        for options in [(), ("--incremental",)]:
            run(compiler, entry, "--release", "--metrics", "--no-cache", *options, "-o", exe)
            check(source, allocated)
        if sanitize:
            run(compiler, entry, "--metrics", "--emit=c", "-o", c_file)
            native(bundle / "sources/src")
            check(source, allocated)

    # Only the second parameter escapes. A body-only edit switches the first
    # parameter to escaping too. Verify both transitions with an unchanged caller.
    entry.write_text(CALLER)
    lib = directory / "lib.xts"
    lib.write_text(MODULE)
    for mode in ("--emit=header", "--emit=decl", "--emit=obj"):
        output_name = "native.d.xts" if mode == "--emit=decl" else "native"
        denied = run(compiler, lib, mode, "-o", output_name, status=1)
        assert json.loads(denied.stdout)["diagnostics"][0]["code"] == "unsupported_c_export", denied.stdout
    run(compiler, entry, "--metrics", "--no-cache", "-o", exe)
    assert json.loads(run(exe).stderr)["memory"]["heapUsed"] == 4
    changed = MODULE.replace("return create();", "return short;")
    for text, cache in cache_transitions(MODULE, changed):
        expected = 4 if text == MODULE else 8
        lib.write_text(text)
        log = run(compiler, entry, "--release", "--metrics", "--incremental", "--verbose",
                  "--cache-dir", "cache", "-o", exe).stderr
        assert f"C/ABI cache {cache}".encode() in log, log
        stats = json.loads(run(exe).stderr)
        assert stats["memory"]["heapUsed"] == expected, (text, stats)

    # A replacement bytes implementation can expose the writer's output.
    # Its extra use must prevent retargeting that allocation to a local slot.
    library = directory / "stdlib"
    shutil.copytree(bundle / "sources/stdlib", library)
    api = library / "bytes.xts"
    original = api.read_text()
    entry.write_text(short.replace("500000", "1"))
    for extra, expected in [(False, 0), (True, 4), (False, 0)]:
        api.write_text(original.replace("return { storage: storage, length: data.length };",
                                        "const seen = storage; return { storage: storage, length: data.length };")
                       if extra else original)
        run(compiler, entry, "--std", library / "std.xts", "--metrics", "--incremental",
            "--cache-dir", "custom", "-o", exe)
        result = run(exe)
        assert result.stdout == b"13\n" and json.loads(result.stderr)["memory"]["heapUsed"] == expected, result

    if sanitize:
        runtime = directory / "src/runtime"
        shutil.copytree(bundle / "sources/src/runtime", runtime)
        bridge = runtime / "parallel_io.c"
        point = "scope->transfers = req;"
        assert bridge.read_text().count(point) == 1
        bridge.write_text(bridge.read_text().replace(point, point + '\n  if (writing) loop->failure = "forced suspension failure";'))
        output.write_bytes(b"old")
        entry.write_text(FRAMES)
        run(compiler, entry, "--metrics", "--emit=c", "-o", c_file)
        native(runtime.parent)
        failed = run(exe, status=70)
        assert b"forced suspension failure" in failed.stderr, failed.stderr
        assert json.loads(failed.stderr.splitlines()[-1])["memory"]["heapUsed"] == 0, failed.stderr
        assert output.read_bytes() == b"old" and not list(directory.glob(".xts-*"))
    print(f"{compiler.parent.name}: Buffer result, aliases, escapes, frames and split cache passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("requires Python assertions enabled")
    bundle = args.bundle.resolve(strict=True)
    for compiler in bundle_compilers(bundle):
        with tempfile.TemporaryDirectory(prefix="xts buffer return ") as work:
            verify(compiler, bundle, Path(work).resolve(), args.sanitize)
