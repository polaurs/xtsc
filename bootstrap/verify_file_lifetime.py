#!/usr/bin/env python3
"""Scope cleanup, file delegation, owned buffers and static borrow errors."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

from async_tcp_test import LINK_LIBS, check_format, sanitizer_flags, toolchain
from self_host import WINDOWS, bundle_compilers

PROGRAM = '''import { bytes, fs, task } from "std";
import { OpenResult, FileStream } from "fs";

fn acquire(): OpenResult {
  const input = fs.createReadableStream("source");
  if (!input.ok) { return input; }
  return input;
}

fn checkOnly(): boolean { return acquire().ok; }

fn discard(): boolean {
  const f = fs.createWritableStream("saved");
  if (!f.ok) { return false; }
  const bytes: Array<u8, 2> = [97, 98];
  if (!fs.write(f.stream, bytes).ok) { return false; }
  const missing = fs.open("missing", "r");
  if (!missing.ok) { return true; }
  return false;
}

async fn worker(s: FileStream): Promise<boolean> {
  let buf: Array<u8, 2>;
  const part = await s.readInto(buf);
  return part.ok && part.bytesRead == 2 && buf[0] == 97;
}

async fn main(): Promise<i32> {
  if (fs.open("missing", "rw").ok || fs.open("source", "bogus").ok) { return 1; }
  for (let i: usize = 0; i < 256; i++) {
    if (!checkOnly() || !discard()) { return 2; }
    const r = acquire();
    if (!r.ok) { return 3; }
    const s = r.stream;
    {
      const alias = s;
      let buf: Array<u8, 1>;
      const part = await alias.readInto(buf);
      if (!part.ok || part.bytesRead != 1 || buf[0] != 97) { return 4; }
    }
    const more = await s.read(1);
    if (!more.ok || bytes.at(more.data, 0)! != 98) { return 5; }
    if (i == 5) { continue; }
    if (i == 255) { break; }
  }
  const f = fs.open("source", "rw");
  if (!f.ok) { return 6; }
  const file = f.file;
  const a = await file.read(2);
  if (!a.ok || a.data.length != 2 || bytes.at(a.data, 0)! != 97) { return 7; }
  const b = await file.stream.read(2);
  if (!b.ok || bytes.at(b.data, 0)! != 99) { return 8; }
  const xy: Array<u8, 2> = [88, 89];
  const w = await file.write(xy);
  if (!w.ok || w.bytesWritten != 2) { return 9; }
  const end = await file.readAll(2);
  if (!end.ok || end.data.length != 2 || bytes.at(end.data, 1)! != 104) { return 10; }
  const eof = await file.read();
  if (!eof.ok || eof.data.length != 0 || !file.close().ok) { return 11; }
  const saved = fs.createWritableStream("copy");
  if (!saved.ok) { return 12; }
  const writer = saved.stream;
  const written = await writer.writeAll(a.data);
  if (!written.ok || !writer.commit().ok) { return 13; }
  const check = fs.createReadWriteStream("source");
  if (!check.ok) { return 14; }
  const job = task.spawn(worker, check.stream);
  const ok = await job;
  if (!ok) { return 15; }
  const partial = await check.stream.readAll(5);
  if (partial.ok || partial.code != 14) { return 16; }
  const empty = await check.stream.read(0);
  if (empty.ok || empty.code != 1) { return 17; }
  const large = fs.createReadableStream("big");
  if (!large.ok) { return 18; }
  const limited = await large.stream.readAll();
  if (limited.ok || limited.code != 14) { return 19; }
  return 0;
}
'''

NEGATIVE = [
    ('async fn main(): Promise<void> { const x = fs.open("a", "r"); if (x.ok) { '
     'const b: Array<u8, 1> = [0]; await x.file.write(b); } }', 'invalid_file_access'),
    ('async fn main(): Promise<void> { const x = fs.createWritableStream("a"); '
     'if (x.ok) { const r = await x.stream.read(); } }', 'invalid_file_access'),
    ('fn main(): void { const x = fs.open("a", "rw"); if (x.ok) { x.file.commit(); } }',
     'invalid_file_access'),
    ('fn main(): void { const x = fs.open("a", "rw"); if (x.ok) { '
     'const view = x.file.stream; view.close(); } }', 'borrowed_file_resource'),
    ('fn f(s: FileStream): FileStream { return s; }', 'borrowed_file_resource'),
    ('fn f(s: FileStream): void { fs.close(s); }', 'borrowed_file_resource'),
    ('fn f(s: FileStream): void { s.read(); }', 'async_call_requires_await'),
    ('fn f(): void { let s = fs.createReadableStream("a"); s = fs.createReadableStream("b"); }',
     'escaping_file_resource'),
    ('type Box = { s: FileStream; };', 'escaping_file_resource'),
    ('async fn work(s: FileStream): Promise<void> {} async fn main(): Promise<void> { '
     'const x = fs.createReadableStream("a"); if (x.ok) { task.spawn(work, x.stream); } }',
     'unjoined_file_task'),
    ('async fn work(s: FileStream): Promise<void> {} async fn main(): Promise<void> { '
     'const x = fs.createReadableStream("a"); if (x.ok) { const j = task.spawn(work, x.stream); '
     'if (true) { return; } await j; } }', 'unjoined_file_task'),
]


def verify(compiler, bundle, root, sanitize):
    def run(*args, status=0, **kwargs):
        result = subprocess.run(args, cwd=root, capture_output=True, timeout=60, **kwargs)
        assert result.returncode == status, (args, result.returncode, result.stdout[:600], result.stderr[:1200])
        return result.stdout

    example = bundle / "sources/examples/file.xts"
    check_format(compiler, example, root)
    src, exe = root / "probe.xts", root / "test.exe"
    for code, expected in NEGATIVE:
        src.write_text('import { fs, task } from "std"; import { FileStream } from "fs"; ' + code)
        report = json.loads(run(compiler, src, "--check", "--json", status=1))
        assert report["diagnostics"][0]["code"] == expected, (code, report)

    src.write_text(PROGRAM)
    data = bytes(range(256)) * 65537 + b"tail"
    (root / "big").write_bytes(data)
    (root / "saved").write_bytes(b"previous")

    def probe():
        (root / "source").write_bytes(b"abcdefgh")
        options = {}
        if not WINDOWS:
            import resource
            def limit():
                resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
            options["preexec_fn"] = limit
        run(exe, **options)
        assert not (root / "missing").exists()
        assert (root / "source").read_bytes() == b"abcdXYgh"
        assert (root / "copy").read_bytes() == b"ab"
        assert (root / "saved").read_bytes() == b"previous"
        assert not list(root.glob(".xts-*"))

    for flags in ([], ["--incremental"]):
        run(compiler, src, *flags, "--no-cache", "-o", exe)
        probe()
        run(compiler, example, *flags, "--no-cache", "-o", exe)
        for payload in (b"", data[:65536], data):
            (root / "input").write_bytes(payload)
            run(exe, "input", "output")
            assert (root / "output").read_bytes() == payload

    if sanitize:
        native = bundle / "sources/src"
        generated = root / "probe.c"
        run(compiler, src, "--emit=c", "-o", generated)
        run(toolchain(bundle), *sanitizer_flags(), "-I", native, "-I", native / "runtime",
            generated, *LINK_LIBS, "-o", exe)
        probe()
    print(f"{compiler.parent.name}: 256 scopes, alias, task join, rw, rollback, read limits and {len(NEGATIVE)} diagnostics passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("requires Python assertions enabled")
    bundle = args.bundle.resolve(strict=True)
    for compiler in bundle_compilers(bundle):
        with tempfile.TemporaryDirectory(prefix="xts lifetime ") as directory:
            verify(compiler, bundle, Path(directory).resolve(), args.sanitize)
