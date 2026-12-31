#!/usr/bin/env python3
"""Check nonescaping read results, immutable aliases and integer collection storage."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from async_tcp_test import LINK_LIBS, check_format, native_flags, sanitizer_flags, toolchain
from self_host import bundle_compilers

CHUNKS = '''import { fs, bytes, prof, os } from "std";

async fn first(): Promise<i32> {
  const input = fs.createReadableStream("input");
  if (!input.ok) { return 1; }
  const reader = input.stream;
  const read = await reader.read(3);
  if (!read.ok) { return 2; }
  const data = read.data;
  await os.sleep(1);
  if (bytes.at(data, 2)! != 2) { return 3; }
  return 0;
}

async fn main(): Promise<i32> {
  const input = fs.open("input", "r");
  const out = fs.createWritableStream("output");
  if (!input.ok || !out.ok) { return 1; }
  const reader = input.file;
  const writer = out.stream;
  const before = prof.memory();
  const early = await first();
  if (early != 0 || prof.memory().heapUsed != before.heapUsed) { return 2; }
  for (let i: i32 = 0; i < 16; i++) {
    const a = await reader.read(3);
    if (!a.ok) { return 3; }
    const view = (a.data);
    const alias = view;
    const b = await reader.read(1);
    if (!b.ok || b.data.length != 1) { return 4; }
    if (prof.memory().heapUsed != before.heapUsed + 6) { return 5; }
    if (alias.length != 3 || bytes.at(alias, 0)! != ((i * 4) as u8)) { return 6; }
    const written = await writer.writeAll(alias);
    if (!written.ok || written.bytesWritten != 3) { return 7; }
    const last = await writer.writeAll(b.data);
    if (!last.ok || bytes.at(view, 2)! != ((i * 4 + 2) as u8)) { return 8; }
    if (i == 15) { break; }
    continue;
  }
  if (prof.memory().heapUsed != before.heapUsed) { return 9; }
  {
    const tail = await reader.readAll(131073);
    if (!tail.ok || tail.data.length != 131073) { return 10; }
    const sent = await writer.writeAll(tail.data);
    if (!sent.ok) { return 11; }
  }
  const eof = await reader.read();
  if (!eof.ok || eof.data.length != 0 || !writer.commit().ok) { return 12; }
  if (prof.memory().heapUsed != before.heapUsed || prof.memory().heapCapacity != before.heapCapacity) { return 13; }
  return 0;
}
'''

ESCAPES = '''import { fs, bytes, os } from "std";
fn empty(): bytes.Buffer {
  const data: Array<u8, 1> = [0];
  return bytes.from(data);
}
fn keep(data: bytes.Buffer): () => u8 {
  return () => bytes.at(data, 0)!;
}
async fn main(): Promise<i32> {
  const input = fs.createReadableStream("input");
  if (!input.ok) { return 1; }
  const reader = input.stream;
  let outer = empty();
  let saved = keep(outer);
  await reader.read(1);
  {
    const read = await reader.read(5);
    if (!read.ok) { return 2; }
    const a = read.data;
    outer = a;
    const more = await reader.read(3);
    if (!more.ok) { return 3; }
    saved = keep(more.data);
  }
  await os.sleep(1);
  const rest = await reader.readAll(2);
  if (rest.ok || rest.code != 14) { return 4; }
  if (bytes.at(outer, 4)! != 5 || saved() != 6) { return 5; }
  return 0;
}
'''

TABLES = '''import { Set, Map } from "collect";
fn escaped(): Set<i32> {
  const s = new Set<i32>();
  const a = s;
  const b = (a);
  b.add(-7);
  return b;
}
fn hold(): () => usize {
  const m = new Map<i32, i32>();
  const a = m;
  const b = a;
  m.set(0, 42);
  return () => b.size;
}
fn oldValue(): string {
  const m = new Map<i32, string>();
  const a = (m);
  const b = a;
  b.set(0, (123 as i32).toString());
  const value = a.get(0)!;
  m.set(0, "replaced");
  return value;
}
fn local(): i32 {
  const narrow = new Set<u8>();
  const wide = new Set<usize>();
  const words = new Set<u32>();
  const group = (words);
  const alias = group;
  let total: usize = 0;
  for (let i: usize = 0; i < 2048; i++) {
    narrow.add((i % 256) as u8);
    wide.add(i);
    alias.add(i as u32);
  }
  if (!words.delete(0) || !group.has(2047) || narrow.size != 256 || wide.size != 2048) { return 1; }
  alias.forEach((v: u32) => { total = total + 1; });
  if (total != 2047) { return 2; }
  return 0;
}
fn main(): i32 {
  const result = local();
  const s = escaped();
  const saved = hold();
  if (!s.has(-7) || saved() != 1) { return 3; }
  std.println(oldValue());
  return result;
}
'''


def verify(compiler, bundle, root, sanitize):
    def run(*args, status=0):
        env = dict(os.environ, ASAN_OPTIONS="detect_stack_use_after_return=1")
        result = subprocess.run(args, cwd=root, capture_output=True, env=env, timeout=90)
        assert result.returncode == status, (args, result.returncode, result.stdout[:800], result.stderr[:1300])
        return result

    src, exe, generated = root / "main.xts", root / "program.exe", root / "main.c"
    data = (bytes(range(256)) * 513)[:131073 + 64]
    (root / "input").write_bytes(data)
    example = bundle / "sources/examples/scoped-collections.xts"
    check_format(compiler, example, root)
    sync = example.read_text(encoding="utf-8")
    asynchronous = sync.replace("fn main(): void", "async fn main(): Promise<void>")

    def check(source):
        (root / "output").write_bytes(b"old")
        result = run(exe)
        report = json.loads(result.stderr)
        assert not any(report["resources"].values()), report
        stats = report["memory"]
        if source in (sync, asynchronous):
            assert result.stdout == b"2048000\n"
            assert stats["allocatedBytes"] > 50000000 and stats["objectAllocations"] == 0, report
            assert stats["heapUsed"] == stats["heapCapacity"] == report["gc"]["cycles"] == 0, report
        elif source == CHUNKS:
            assert (root / "output").read_bytes() == data
            assert stats["allocatedBytes"] == 4 + 16 * 6 + 131074 and stats["heapUsed"] == 0, report
        elif source == TABLES:
            assert result.stdout == b"123\n"
        else:
            assert not result.stdout

    for source in (sync, asynchronous, CHUNKS, ESCAPES, TABLES):
        src.write_text(source, encoding="utf-8")
        for flags in ((), ("--incremental",)):
            run(compiler, src, "--release", "--no-cache", "--metrics", *flags, "-o", exe)
            check(source)
        run(compiler, src, "--emit=c", "--metrics", "-o", generated)
        emitted = generated.read_text(encoding="utf-8")
        if source == CHUNKS:
            assert emitted.count("xts_owned_chunk xts_chunk") == 5
        if source == ESCAPES:
            assert emitted.count("xts_owned_chunk xts_chunk") == 1
        if source == TABLES:
            # Four objects stay local. Only the bitmap has no external buckets,
            # even though the u32 set elsewhere in this function is ordered.
            locals_by_type = re.findall(r"struct (xts_object_\d+) (xts_scoped_object_\d+) = ", emitted)
            assert len(locals_by_type) == 4
            expected = {obj for _, obj in locals_by_type}
            if (bundle / "sources/examples/byte-set.xts").is_file():
                assert "XTS_DEFINE_SET8(xts_set_u8, uint8_t)" in emitted
                byte_type, = re.findall(r"typedef struct (xts_object_\d+) \{\s*xts_set_u8 xts_map;", emitted)
                bitmap, = [obj for ty, obj in locals_by_type if ty == byte_type]
                expected.remove(bitmap)
            cleanups = re.findall(r"cleanup\(xts_release_scoped_collection\).*?\.table = &(xts_scoped_object_\d+)\.", emitted)
            assert emitted.count("cleanup(xts_release_scoped_collection)") == len(expected)
            assert sorted(cleanups) == sorted(expected)
        if sanitize:
            runtime = bundle / "sources/src"
            run(toolchain(bundle), *sanitizer_flags(), "-I", runtime, "-I", runtime / "runtime",
                generated, *LINK_LIBS, "-o", exe)
            check(source)

    # An observer that can retain the argument invalidates the borrow.
    # Rebuild the same caller from a warm split cache to verify this transition.
    library = root / "stdlib"
    shutil.copytree(bundle / "sources/stdlib", library)
    api = library / "bytes.xts"
    src.write_text('''import { fs, bytes } from "std";
async fn main(): Promise<i32> {
  const f = fs.createReadableStream("input");
  if (!f.ok) { return 1; }
  const r = await f.stream.read(3);
  if (!r.ok || bytes.at(r.data, 1)! != 1) { return 2; }
  return 0;
}
''')
    original = api.read_text()
    variants = [("", 0)]
    if (bundle / "sources/examples/buffer-return.xts").is_file():
        variants.append(("fn observe(v: Buffer): void {}", 0))
    variants += [("fn observe(v: Buffer): Buffer { return v; }", 4), ("", 0)]
    for replacement, expected in variants:
        api.write_text(replacement + "\n" + original.replace(
            "let value: u8 = 0;", "observe(buffer); let value: u8 = 0;") if replacement else original)
        flags = ["--std", library / "std.xts", "--cache-dir", root / "cache", "--metrics"]
        run(compiler, src, *flags, "--incremental", "-o", exe)
        stats = json.loads(run(exe).stderr)["memory"]
        assert stats["heapUsed"] == expected, (replacement, stats)

    # Force event-loop exit immediately after publishing a write. Its source
    # remains live until the file lane joins, then all outstanding chunks drop.
    runtime = root / "src"
    shutil.copytree(bundle / "sources/src/runtime", runtime / "runtime")
    bridge = runtime / "runtime/parallel_io.c"
    point = "scope->transfers = req;"
    assert bridge.read_text().count(point) == 1
    bridge.write_text(bridge.read_text().replace(point, point + '\n  if (writing) loop->failure = "injected write failure";'))
    src.write_text(CHUNKS)
    (root / "output").write_bytes(b"previous")
    run(compiler, src, "--metrics", "--emit=c", "-o", generated)
    flags = sanitizer_flags() if sanitize else native_flags()
    run(toolchain(bundle), *flags, "-I", runtime, "-I", runtime / "runtime", generated, *LINK_LIBS, "-o", exe)
    failed = run(exe, status=70)
    assert b"injected write failure" in failed.stderr, failed.stderr
    assert json.loads(failed.stderr.splitlines()[-1])["memory"]["heapUsed"] == 0, failed.stderr
    assert (root / "output").read_bytes() == b"previous" and not list(root.glob(".xts-*"))
    print(f"{compiler.parent.name}: scoped collections, aliases, chunk transfer, escape and failed-loop cleanup passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("requires Python assertions enabled")
    bundle = args.bundle.resolve(strict=True)
    for compiler in bundle_compilers(bundle):
        with tempfile.TemporaryDirectory(prefix="xts scoped storage ") as root:
            verify(compiler, bundle, Path(root).resolve(), args.sanitize)
