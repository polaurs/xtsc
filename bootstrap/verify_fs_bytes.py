#!/usr/bin/env python3
"""Check owned binary file I/O with the two Windows compilers."""
import argparse
from pathlib import Path
import subprocess
import tempfile

from self_host import WINDOWS, bundle_compilers


PROGRAM = r'''import { bytes, fs } from "std";
import { readBytes, writeBytes } from "fs";

fn error(result: fs.BytesReadResult): u8 {
  if (result.ok) { return 0; }
  return result.code;
}

fn main(): i32 {
  if (error(fs.readBytes("missing")) != 2 || error(readBytes(".")) != 4) { return 1; }
  if (error(readBytes("")) != 1 || error(readBytes("old\0wrong")) != 1) { return 2; }
  if (error(readBytes("输入 🌈.bin", 0)) != 14 || error(readBytes("输入 🌈.bin", 4)) != 14) { return 3; }
  if (error(readBytes("oversize")) != 14) { return 4; }
  const input = std.fs.readBytes("输入 🌈.bin", 5);
  if (!input.ok) { return 5; }
  const original: bytes.Buffer = input.data;
  if (original.length != 5 || bytes.toUtf8(original).ok) { return 6; }
  const empty = bytes.slice(original, 2, 2);
  const cleared = writeBytes("输入 🌈.bin", empty);
  if (!cleared.ok || cleared.bytesWritten != 0) { return 7; }
  const zero = readBytes("输入 🌈.bin", 0);
  if (!zero.ok || zero.data.length != 0) { return 8; }

  // Replacing the source must not invalidate the previously returned buffer.
  const combined = bytes.concat(original, bytes.slice(original, 1, 3));
  const copy = fs.writeBytes("副本.bin", combined);
  if (!copy.ok || copy.bytesWritten != 7) { return 9; }
  const saved = readBytes("副本.bin", 4294967296);
  if (!saved.ok || saved.data.length != 7) { return 10; }
  const forged: bytes.Buffer = { storage: "", length: 5 };
  const bad = writeBytes("old", forged);
  if (bad.ok || bad.code != 1) { return 11; }
  if (writeBytes("old\0wrong", original).ok || writeBytes("folder", original).ok) { return 12; }

  const text = fs.writeText("mixed", "测\0");
  if (!text.ok) { return 13; }
  const raw = fs.readBytes("mixed");
  if (!raw.ok || raw.data.length != 4) { return 14; }
  if (!writeBytes("mixed", raw.data).ok || !fs.readText("mixed").ok) { return 15; }
  return 0;
}
'''


def verify(compiler, root):
    src, exe = root / "test.xts", root / "test.exe"
    src.write_bytes(PROGRAM.encode())
    (root / "folder").mkdir()
    with (root / "oversize").open("wb") as file:
        file.truncate(16 * 1024**2 + 1)
    data = b"\0\xff\x80\x01\xfe"
    for mode in ([], ["--incremental"]):
        (root / "输入 🌈.bin").write_bytes(data)
        (root / "old").write_bytes(b"preserved")
        subprocess.run([compiler, src, "--no-cache", *mode, "-o", exe], cwd=root, check=True, timeout=60)
        subprocess.run([exe], cwd=root, check=True, timeout=30)
        assert (root / "输入 🌈.bin").read_bytes() == b""
        assert (root / "副本.bin").read_bytes() == data + data[1:3]
        assert (root / "mixed").read_bytes() == "测\0".encode()
        assert (root / "old").read_bytes() == b"preserved"
        assert not list(root.glob(".xts-*"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    args = parser.parse_args()
    if not WINDOWS or not __debug__:
        parser.error("requires Windows and Python assertions enabled")
    for compiler in bundle_compilers(args.bundle.resolve(strict=True)):
        with tempfile.TemporaryDirectory(prefix="xts 二进制 ") as directory:
            verify(compiler, Path(directory).resolve())
        print(f"{compiler.parent.name}: owned binary files, limits, preservation and UTF-8 interop passed")
