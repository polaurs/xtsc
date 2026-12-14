#!/usr/bin/env python3
"""Verify no-follow metadata and directory traversal in both build modes."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from self_host import WINDOWS, bundle_compilers


PROBE = r'''import { fs, os } from "std";
import { stat, StatResult } from "fs";

fn show(value: StatResult): void {
  if (value.ok) {
    let kind = "other";
    if (value.isFile) { kind = "file"; }
    if (value.isDirectory) { kind = "directory"; }
    if (value.isLink) { kind = "link"; }
    std.println(`${kind} ${value.size} ${value.modifiedMs}`);
  } else {
    std.println(`error ${value.code}`);
  }
}

fn main(): i32 {
  const name = os.arg(1);
  if (name == null) { return 1; }
  const value = stat(name);
  show(value);
  if (value.ok && ((value.isFile && value.isDirectory) || (value.isFile && value.isLink)
      || (value.isDirectory && value.isLink))) { return 5; }
  if (value.ok && value.isFile) {
    const size = std.fs.fileSize(name);
    if (!size.ok || size.size != value.size) { return 2; }
  }
  const nul = fs.stat("x\0y");
  const invalid = fs.stat(std.strings.substring("🌈", 0, 1));
  const longPath = fs.stat("LONG_PATH");
  if (nul.ok || nul.code != 1 || invalid.ok || invalid.code != 1) { return 3; }
  if (longPath.ok || longPath.code != 5) { return 4; }
  return 0;
}
'''.replace("LONG_PATH", "汉" * 342)


def verify(compiler, example, root):
    def run(*cmd):
        result = subprocess.run(cmd, cwd=root, capture_output=True, timeout=45)
        assert not result.returncode, (cmd, result.returncode, result.stdout[:600], result.stderr[:600])
        return result.stdout.decode().splitlines()

    probe = root / "probe.xts"
    program = root / ("probe.exe" if WINDOWS else "probe")
    listing = root / ("listing.exe" if WINDOWS else "listing")
    for bad, code in [
        ('fn f(): void { const e = std.fs.stat("."); std.println(e.size); }', "union_narrowing"),
        ('fn f(): void { std.fs.stat(1); }', "argument_type"),
        ('fn f(): void { const e = std.fs.stat("."); if (e.ok) { e.isFile = false; } }', "invalid_assignment"),
    ]:
        probe.write_bytes(bad.encode())
        result = subprocess.run([compiler, probe, "--check", "--json"], cwd=root, timeout=20, capture_output=True)
        assert result.returncode == 1 and json.loads(result.stdout)["diagnostics"][0]["code"] == code, result
    probe.write_bytes(b'fn main(): void { const e = std.fs.stat("."); if (e.ok) { std.println(e.isDirectory); } }')
    emitted = probe.with_suffix(".c")
    run(compiler, probe, "--no-cache", "--emit=c", "-o", emitted)
    code = emitted.read_bytes()
    assert b"#define XTS_FS_STAT 1" in code
    assert b"runtime/strings.c" not in code and b"runtime/bytes.c" not in code
    run(compiler, probe, "--no-cache", "-o", program)
    assert run(program) == ["true"]
    probe.write_bytes(PROBE.encode())
    folder = root / "目录 🌈"
    folder.mkdir()
    file = folder / "文 件.txt"
    file.write_bytes(b"\xff\x00abc")
    os.utime(file, ns=(1700000123456789000,) * 2)
    empty = folder / "空"
    empty.mkdir()
    link = folder / "alias"
    if WINDOWS:
        # Directory junctions do not require the symbolic-link privilege.
        subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", "alias", "空"],
                       cwd=folder, stdout=subprocess.DEVNULL, check=True, timeout=20)
    else:
        link.symlink_to(empty.name)
        (folder / "missing-link").symlink_to("gone")
        os.mkfifo(folder / "pipe")
        with (folder / "sparse").open("wb") as stream:
            stream.truncate(2**32 + 17)
    kinds = {file: "file", empty: "directory", link: "link"}
    if not WINDOWS:
        kinds.update({folder / "missing-link": "link", folder / "pipe": "other",
                      folder / "sparse": "file"})

    def describe(path):
        info = path.lstat()
        size = info.st_size if kinds[path] == "file" else 0
        return f"{kinds[path]} {size} {info.st_mtime_ns // 1_000_000}"

    for flags in ([], ["--incremental"]):
        run(compiler, probe, *flags, "--no-cache", "-o", program)
        run(compiler, example, *flags, "--no-cache", "-o", listing)
        for path in kinds:
            assert run(program, path) == [describe(path)], path
        assert run(program, str(link) + "/") == [describe(link)]
        assert run(program, str(empty) + "/") == [describe(empty)]
        assert run(program, str(file) + "/") == ["error 4"]
        assert run(program, "") == ["error 1"]
        assert sorted(run(listing, folder)) == sorted(f"{describe(p)} {p.name}" for p in kinds)
        moved = root / "moved"
        file.rename(moved)
        assert run(program, file) == ["error 2"]
        moved.rename(file)
        if not WINDOWS:
            # Darwin represents -0.25 ms as one second before epoch plus 999750000 ns.
            os.utime(file, ns=(-250000,) * 2)
            assert run(program, file) == ["file 5 -1"]
        if not WINDOWS and os.geteuid() != 0:
            folder.chmod(0)
            try:
                assert run(program, file) == ["error 3"]
            finally:
                folder.chmod(0o755)
    if WINDOWS:
        link.rmdir()
    print(f"{compiler.parent.name}: stat, directory entries, links, timestamps and errors passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    args = parser.parse_args()
    if not __debug__:
        parser.error("requires Python assertions enabled")
    bundle = args.bundle.resolve(strict=True)
    for stage in bundle_compilers(bundle):
        with tempfile.TemporaryDirectory(prefix="xts stat ") as directory:
            verify(stage, bundle / "sources/examples/fs-stat.xts", Path(directory).resolve())
