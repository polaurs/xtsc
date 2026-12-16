#!/usr/bin/env python3
"""Bounded stream copies, explicit publication and failed-write rollback."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from self_host import WINDOWS, bundle_compilers
from async_tcp_test import check_format, sanitizer_flags, toolchain, LINK_LIBS


PROBE = '''import { fs } from "std";
fn main(): i32 {
  const missing = fs.createReadableStream("missing");
  if (missing.ok || missing.code != 2) { return 1; }
  if (fs.createWritableStream("").ok || fs.createReadableStream(".").ok) { return 2; }
  const input = fs.createReadableStream("source");
  if (!input.ok) { return 3; }
  let buf: Array<u8, 2>;
  const one = fs.readInto(input.stream, buf);
  if (!one.ok || one.bytesRead != 2 || buf[0] != 0 || buf[1] != 255) { return 4; }
  const two = fs.readInto(input.stream, buf);
  if (!two.ok || two.bytesRead != 1 || buf[0] != 42) { return 5; }
  const end = fs.readInto(input.stream, buf);
  if (!end.ok || end.bytesRead != 0 || fs.commit(input.stream).ok) { return 6; }
  if (!fs.close(input.stream).ok || fs.close(input.stream).ok) { return 7; }
  const replacement = fs.createReadableStream("source");
  if (!replacement.ok) { return 8; }
  const stale = fs.readInto(input.stream, buf);
  if (stale.ok || stale.code != 15 || !fs.close(replacement.stream).ok) { return 9; }
  const w = fs.createWritableStream("save");
  if (!w.ok || !fs.write(w.stream, buf).ok || fs.readInto(w.stream, buf).ok) { return 10; }
  const before = fs.fileSize("save");
  if (!before.ok || before.size != 8 || !fs.close(w.stream).ok) { return 11; }
  const failed = fs.createWritableStream("save");
  if (!failed.ok || !fs.write(failed.stream, buf, 1).ok) { return 12; }
  const bad = fs.write(failed.stream, buf, 3);
  if (bad.ok || bad.code != 1 || fs.commit(failed.stream).ok) { return 13; }
  const abandoned = fs.createWritableStream("save");
  if (!abandoned.ok || !fs.write(abandoned.stream, buf).ok) { return 14; }
  const out = fs.createWritableStream("published");
  if (!out.ok || !fs.write(out.stream, buf, 0).ok || !fs.write(out.stream, buf, 1).ok) { return 15; }
  if (!fs.commit(out.stream).ok || fs.commit(out.stream).ok || fs.write(out.stream, buf).ok) { return 16; }
  return 0;
}
'''


def verify(compiler, bundle, root, sanitize):
    def run(*args, status=0, **kwargs):
        result = subprocess.run(args, cwd=root, capture_output=True, timeout=60, **kwargs)
        assert result.returncode == status, (args, result.returncode, result.stdout[:400], result.stderr[:900])
        return result.stdout

    example = bundle / "sources/examples/fs-stream.xts"
    check_format(compiler, example, root)
    src = root / "probe.xts"
    for decl in ["const buf: Array<u8, 2> = [1, 2]", "let buf: Array<u32, 2>"]:
        src.write_text(f'import {{ FileStream }} from "fs"; fn f(s: FileStream): void {{ {decl}; std.fs.readInto(s, buf); }}')
        result = json.loads(run(compiler, src, "--check", "--json", status=1))
        assert result["diagnostics"][0]["code"] == "invalid_async_file_buffer", result
    src.write_bytes(PROBE.encode())
    (root / "source").write_bytes(b"\x00\xff*")
    (root / "save").write_bytes(b"previous")
    program = root / "stream.exe"
    data = bytes(range(256)) * 65537 + b"x"
    input_file = root / "源文件 🌈"
    output = root / "复制.bin"
    for mode in ([], ["--incremental"]):
        run(compiler, src, "--no-cache", *mode, "-o", program)
        run(program)
        assert (root / "save").read_bytes() == b"previous"
        assert (root / "published").read_bytes() == b"*"
        run(compiler, example, "--no-cache", *mode, "-o", program)
        for block in (b"", data[:65536], data):
            input_file.write_bytes(block)
            output.write_bytes(b"old")
            run(program, input_file, output)
            assert output.read_bytes() == block
        run(program, input_file, input_file)
        assert input_file.read_bytes() == data
        if not WINDOWS:
            import resource
            import signal
            def limit():
                signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
                resource.setrlimit(resource.RLIMIT_FSIZE, (4096, 4096))
            output.write_bytes(b"old")
            run(program, input_file, output, status=4, preexec_fn=limit)
            assert output.read_bytes() == b"old"
        assert not list(root.glob(".xts-*"))
    generated = root / "sync.c"
    run(compiler, src, "--emit=c", "-o", generated)
    assert b'parallel_task.c' not in generated.read_bytes()
    if sanitize:
        native = bundle / "sources/src"
        run(toolchain(bundle), *sanitizer_flags(), "-I", native, "-I", native / "runtime",
            generated, *LINK_LIBS, "-o", program)
        run(program)
        assert not list(root.glob(".xts-*"))
    print(f"{compiler.parent.name}: stream copy, EOF, stale handles, abort, failed publication and cleanup passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("requires Python assertions enabled")
    bundle = args.bundle.resolve(strict=True)
    for compiler in bundle_compilers(bundle):
        with tempfile.TemporaryDirectory(prefix="xts streams ") as folder:
            verify(compiler, bundle, Path(folder).resolve(), args.sanitize)
