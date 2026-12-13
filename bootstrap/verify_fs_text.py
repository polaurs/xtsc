#!/usr/bin/env python3
"""Exercise Windows UTF-8 file I/O and its shared byte-buffer paths."""
import argparse
from pathlib import Path
import subprocess
import tempfile

from self_host import WINDOWS, bundle_compilers


PROGRAM = r'''import { fs } from "std";
import { readText, writeText, TextReadResult, FileWriteResult } from "fs";

fn readCode(result: TextReadResult): u8 {
  if (result.ok) { return 0; }
  return result.code;
}

fn writeCode(result: FileWriteResult): u8 {
  if (result.ok) { return 0; }
  return result.code;
}

fn main(): i32 {
  const original = fs.readText("输入 🌈.txt");
  if (!original.ok) { return 1; }
  const copy = writeText("副本.txt", original.text);
  if (!copy.ok) { return 2; }
  std.println(copy.bytesWritten);
  const written = std.fs.writeText("内容 🌈.txt", "行\r\n尾\0🌈");
  if (!written.ok) { return 3; }
  std.println(written.bytesWritten);
  const empty = fs.writeText("empty", "");
  if (!empty.ok || empty.bytesWritten != 0) { return 4; }
  const zero = readText("empty", 0);
  if (!zero.ok || zero.text.length != 0) { return 5; }
  if (readCode(readText("emoji", 0)) != 14 || readCode(readText("emoji", 3)) != 14) { return 6; }
  const exact = readText("emoji", 4);
  if (!exact.ok || exact.text.length != 2) { return 7; }
  if (readCode(readText("emoji", 4294967296)) != 0) { return 8; }
  if (readCode(readText("oversize")) != 14) { return 9; }
  if (readCode(readText("truncated")) != 13 || readCode(readText("surrogate")) != 13
      || readCode(readText("overlong")) != 13) { return 10; }
  if (readCode(readText("")) != 1 || readCode(readText("keep\0bad")) != 1) { return 11; }
  if (readCode(readText("missing")) != 2 || readCode(readText(".")) != 4) { return 12; }
  if (writeCode(writeText("keep\0bad", "changed")) != 1) { return 13; }
  const high = std.strings.substring("🌈", 0, 1);
  const low = std.strings.substring("🌈", 1, 2);
  if (writeCode(writeText("keep", high)) != 13 || writeCode(writeText("keep", low)) != 13) { return 14; }
  if (readCode(readText(high)) != 1 || writeCode(writeText(low, "changed")) != 1) { return 15; }
  if (writeCode(writeText("folder", "changed")) != 4) { return 16; }
  return 0;
}
'''

RAW = '''fn main(): i32 {
  const path: Array<u8, 3> = [114, 97, 119];
  const data: Array<u8, 3> = [65, 0, 255];
  const written = std.fs.writeFile(path, data);
  if (!written.ok || written.bytesWritten != 3) { return 1; }
  unsafe(() => {
    let buffer: Array<u8, 3> = [0, 0, 0];
    const short = std.fs.readFileInto(path, addressOf(buffer[0]), 2);
    if (!short.ok || short.bytesRead != 2 || !short.truncated) { return 2; }
    const full = std.fs.readFileInto(path, addressOf(buffer[0]), 3);
    if (!full.ok || full.truncated || buffer[0] != 65 || buffer[1] != 0 || buffer[2] != 255) { return 3; }
    return 0;
  });
}
'''


def verify(compiler, root, options=()):
    source, binary = root / "test.xts", root / "test.exe"

    def build(*flags):
        subprocess.run([compiler, source, *options, "--no-cache", *flags, "-o", binary],
                       cwd=root, check=True, timeout=60)
        return subprocess.check_output([binary], cwd=root, timeout=30)

    # Include a UTF-8 sequence split across the 1 MiB native read boundary.
    original = b"\xef\xbb\xbf" + b"x" * (2**20 - 4) + "🌈\0中文\r\n".encode()
    content = "行\r\n尾\0🌈".encode()
    (root / "输入 🌈.txt").write_bytes(original)
    (root / "emoji").write_bytes("🌈".encode())
    (root / "truncated").write_bytes(b"\xf0\x9f")
    (root / "surrogate").write_bytes(b"\xed\xa0\x80")
    (root / "overlong").write_bytes(b"\xc0\x80")
    (root / "folder").mkdir()
    with (root / "oversize").open("wb") as out:
        out.truncate(16 * 1024**2 + 1)
    source.write_bytes(PROGRAM.encode())
    for flags in ([], ["--incremental"]):
        (root / "keep").write_bytes(b"unchanged")
        (root / "副本.txt").write_bytes(b"old")
        (root / "empty").write_bytes(b"old")
        output = build(*flags)
        assert output.splitlines() == [str(len(original)).encode(), str(len(content)).encode()]
        assert (root / "副本.txt").read_bytes() == original
        assert (root / "内容 🌈.txt").read_bytes() == content
        assert (root / "empty").read_bytes() == b""
        assert (root / "keep").read_bytes() == b"unchanged"
        assert not list(root.glob(".xts-*"))

    # Neither text primitive should need an explicit strings import.
    for call in ('readText("emoji")', 'writeText("alone", "🌈")'):
        source.write_bytes(f"fn main(): void {{ std.println(std.fs.{call}.ok); }}\n".encode())
        output = build("--incremental")
        assert output == b"true\n", (call, output)
    source.write_bytes(RAW.encode())
    build()
    emitted = source.with_suffix(".c")
    subprocess.run([compiler, source, *options, "--emit=c", "--no-cache", "-o", emitted],
                   cwd=root, check=True, timeout=60)
    code = emitted.read_bytes()
    assert b"#define XTS_FS_TEXT" not in code and b'#include "runtime/strings.c"' not in code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--bundle", type=Path)
    source.add_argument("--compiler", type=Path)
    parser.add_argument("--std", type=Path)
    parser.add_argument("--runtime-dir", type=Path)
    args = parser.parse_args()
    if not WINDOWS or not __debug__:
        parser.error("requires Windows and Python assertions enabled")
    compilers = bundle_compilers(args.bundle.resolve(strict=True)) if args.bundle else (args.compiler.resolve(strict=True),)
    options = []
    if args.std:
        options.extend(["--std", args.std.resolve(strict=True)])
    if args.runtime_dir:
        options.extend(["--runtime-dir", args.runtime_dir.resolve(strict=True)])
    for compiler in compilers:
        with tempfile.TemporaryDirectory(prefix="xts fs 文本 ") as folder:
            verify(compiler, Path(folder).resolve(), options)
        print(f"{compiler.parent.name}: Windows UTF-8 file I/O and byte-buffer regression passed")


if __name__ == "__main__":
    main()
