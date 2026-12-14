#!/usr/bin/env python3
"""Verify string and byte paths against the same files."""
import argparse
from pathlib import Path
import subprocess
import tempfile

from self_host import WINDOWS, bundle_compilers


PROGRAM = r'''import { fs } from "std";
import { fileSize, renamePath, removeDirectory, removeFile } from "fs";

fn main(): i32 {
  const legacy: Array<u8, 3> = [111, 108, 100];
  const size = fileSize("old");
  const other = fs.fileSize(legacy);
  if (!size.ok || size.size != 5) { return 1; }
  if (!other.ok || other.size != 5) { return 2; }
  const bad = fs.fileSize("old\0suffix");
  if (bad.ok || bad.code != 1) { return 3; }
  if (removeFile("old\0suffix").ok || fs.makeDirectory("").ok) { return 4; }
  const tooLong = fs.makeDirectory("LONG_PATH");
  if (tooLong.ok || tooLong.code != 5) { return 5; }
  if (!fs.makeDirectory("目录 🌈").ok) { return 6; }
  const again = std.fs.makeDirectory("目录 🌈");
  if (again.ok || again.code != 9) { return 7; }
  const folder = fileSize("目录 🌈");
  if (folder.ok || folder.code != 4) { return 8; }
  if (renamePath("old", "目录 🌈/新\0bad").ok) { return 9; }
  if (!renamePath("old", "目录 🌈/新").ok) { return 10; }
  const missing = fs.fileSize(legacy);
  if (missing.ok || missing.code != 2) { return 11; }
  const busy = removeDirectory("目录 🌈");
  if (busy.ok || busy.code != 10) { return 12; }
  unsafe(() => {
    let data: Array<u8, 3>;
    const short = fs.listDirectory("目录 🌈", addressOf(data[0]), 2);
    if (!short.ok || !short.truncated || short.bytesWritten != 0) { return 13; }
    const full = std.fs.listDirectory("目录 🌈", addressOf(data[0]), 3);
    if (!full.ok || full.truncated || full.entryCount != 1 || full.bytesWritten != 3) { return 14; }
    if (data[0] != 230 || data[1] != 150 || data[2] != 176) { return 15; }
  });
  if (!fs.renamePath("目录 🌈", "done").ok) { return 16; }
  if (!renamePath("done/新", "target").ok) { return 17; }
  if (!removeDirectory("done").ok || !fs.removeFile("delete").ok) { return 18; }
  const gone = fs.removeFile("delete");
  if (gone.ok || gone.code != 2) { return 19; }
  return 0;
}
'''.replace("LONG_PATH", "汉" * 342)


def verify(compiler, root):
    source = root / "paths.xts"
    program = root / "paths.exe"
    source.write_bytes(PROGRAM.encode())
    for flags in ([], ["--incremental"]):
        (root / "old").write_bytes(b"\xff\0abc")
        (root / "target").write_bytes(b"previous")
        (root / "delete").touch()
        subprocess.run([compiler, source, *flags, "--no-cache", "-o", program], cwd=root, check=True, timeout=60)
        subprocess.run([program], cwd=root, check=True, timeout=20)
        assert (root / "target").read_bytes() == b"\xff\0abc"
        assert all(not (root / name).exists() for name in ("old", "目录 🌈", "done", "delete"))
    emitted = source.with_suffix(".c")
    subprocess.run([compiler, source, "--emit=c", "--no-cache", "-o", emitted], cwd=root, check=True, timeout=60)
    code = emitted.read_bytes()
    assert b"#define XTS_FS_STAT" not in code
    assert b"runtime/strings.c" not in code and b"runtime/bytes.c" not in code
    # Only Darwin needs a UTF-8 encoder to pass string paths to the host.
    assert (b"runtime/text_utf8.h" not in code) == WINDOWS


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    args = parser.parse_args()
    if not __debug__:
        parser.error("requires Python assertions enabled")
    for compiler in bundle_compilers(args.bundle.resolve(strict=True)):
        with tempfile.TemporaryDirectory(prefix="xts 路径 ") as temp:
            verify(compiler, Path(temp).resolve())
        print(f"{compiler.parent.name}: string and slice paths passed in both modes")
