#!/usr/bin/env python3
"""Verify safe directory enumeration, limits and owned Unicode names."""
import argparse
from pathlib import Path
import subprocess
import tempfile

from async_tcp_test import LINK_LIBS, sanitizer_flags, toolchain
from self_host import bundle_compilers


PROGRAM = r'''import { fs } from "std";
import { DirectoryResult, listDirectory } from "fs";
import { Set } from "collect";

fn snapshot(path: string): DirectoryResult {
  return listDirectory(path, 4);
}

fn main(): i32 {
  const invalid = fs.listDirectory("");
  if (invalid.ok || invalid.code != 1) { return 1; }
  const missing = fs.listDirectory("missing", 0);
  if (missing.ok || missing.code != 2) { return 2; }
  const file = fs.listDirectory("目录 🌈/文 件.txt");
  if (file.ok || file.code != 4) { return 3; }
  const nul = fs.listDirectory("目录 🌈\0suffix");
  if (nul.ok || nul.code != 1) { return 4; }
  const longPath = fs.listDirectory("LONG_PATH");
  if (longPath.ok || longPath.code != 5) { return 5; }
  const empty = std.fs.listDirectory("目录 🌈/空", 0);
  if (!empty.ok || empty.names.size != 0) { return 6; }
  const zero = fs.listDirectory("目录 🌈", 0);
  if (zero.ok || zero.code != 14) { return 7; }
  for (let i: usize = 0; i < 32; i++) {
    const short = fs.listDirectory("目录 🌈", 3);
    if (short.ok || short.code != 14) { return 8; }
  }
  const exact = snapshot("目录 🌈");
  if (!exact.ok) { return 9; }
  const names: Set<string> = exact.names;
  if (names.size != 4 || names.has(".") || names.has("..")) { return 10; }
  if (!names.has("文 件.txt") || !names.has("空") || !names.has(".config") || !names.has("🌐")) { return 11; }
  if (!fs.renamePath("目录 🌈/文 件.txt", "目录 🌈/新").ok) { return 12; }
  const updated = fs.listDirectory("目录 🌈/");
  if (!updated.ok || !updated.names.has("新") || updated.names.has("文 件.txt")) { return 13; }
  if (!fs.removeFile("目录 🌈/新").ok) { return 14; }
  if (!fs.removeDirectory("目录 🌈/空").ok) { return 15; }
  const many = fs.listDirectory("many", 160);
  if (!many.ok || many.names.size != 160) { return 16; }
  if (!many.names.has("000-跨块🚀.txt") || !many.names.has("159-跨块🚀.txt")) { return 17; }
  names.forEach((name) => { std.println(name); });
  return 0;
}
'''.replace("LONG_PATH", "汉" * 342)


def verify(compiler, root):
    source = root / "listing.xts"
    program = root / "listing.exe"
    source.write_bytes(PROGRAM.encode())
    many = root / "many"
    many.mkdir()
    for index in range(160):
        (many / f"{index:03d}-跨块🚀.txt").touch()
    folder = root / "目录 🌈"
    folder.mkdir()
    (folder / ".config").touch()
    (folder / "🌐").touch()
    for flags in ([], ["--incremental"]):
        (folder / "空").mkdir()
        (folder / "文 件.txt").touch()
        expected = sorted(p.name for p in folder.iterdir())
        subprocess.run([compiler, source, *flags, "--no-cache", "-o", program], cwd=root, check=True, timeout=60)
        result = subprocess.run([program], cwd=root, stdout=subprocess.PIPE, check=True, timeout=20)
        assert sorted(result.stdout.decode().splitlines()) == expected
        assert sorted(p.name for p in folder.iterdir()) == [".config", "🌐"]


def verify_handles(bundle, compiler, root):
    (root / "目录 🌈/空").mkdir(parents=True)
    (root / "目录 🌈/文 件.txt").touch()
    source = root / "handles.xts"
    generated = root / "handles.c"
    program = root / "handles.exe"
    source.write_bytes('''import { fs } from "std";
declare fn handles(): u32 from "xts_test_handles";

fn main(): i32 {
  unsafe(() => {
    if (!fs.listDirectory("目录 🌈", 2).ok) { return 1; }
    const before = handles();
    for (let i: usize = 0; i < 300; i++) {
      if (fs.listDirectory("目录 🌈", 1).ok) { return 2; }
      if (!fs.listDirectory("目录 🌈", 2).ok) { return 3; }
      if (fs.listDirectory("missing").ok) { return 4; }
      if (!fs.listDirectory("目录 🌈/空", 0).ok) { return 5; }
    }
    if (before == 0 || before != handles()) { return 6; }
  });
  return 0;
}
'''.encode())
    subprocess.run([compiler, source, "--emit=c", "--no-cache", "-o", generated], cwd=root, check=True, timeout=60)
    with generated.open("ab") as output:
        output.write(b'''
#ifndef _WIN32
#include <fcntl.h>
#include <unistd.h>
#endif
uint32_t xts_test_handles(void) {
#ifdef _WIN32
  DWORD count;
  return GetProcessHandleCount(GetCurrentProcess(), &count) ? count : 0;
#else
  uint32_t count = 0;
  int max = getdtablesize();
  for (int i = 0; i < max; ++i) if (fcntl(i, F_GETFD) >= 0) count++;
  return count;
#endif
}
''')
    src = bundle / "sources/src"
    subprocess.run([toolchain(bundle), *sanitizer_flags(), "-I", src, "-I", src / "runtime",
                    generated, *LINK_LIBS, "-o", program], cwd=root, check=True, timeout=60)
    subprocess.run([program], cwd=root, check=True, timeout=30)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--sanitize", action="store_true", help="check native handle counts under ASan and UBSan")
    args = parser.parse_args()
    if not __debug__:
        parser.error("requires Python assertions enabled")
    bundle = args.bundle.resolve(strict=True)
    for compiler in bundle_compilers(bundle):
        with tempfile.TemporaryDirectory(prefix="xts 列表 ") as temp:
            root = Path(temp).resolve()
            verify(compiler, root)
            if args.sanitize:
                verify_handles(bundle, compiler, root / "probe")
                print(f"{compiler.parent.name}: ASan/UBSan and handle counts passed for 300 cycles")
        print(f"{compiler.parent.name}: owned directory names and limits passed in both modes")
