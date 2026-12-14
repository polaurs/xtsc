#!/usr/bin/env python3
"""Verify the process context API against both self-hosted compilers."""
import argparse
from pathlib import Path
import subprocess
import tempfile

from self_host import WINDOWS, bundle_compilers


PROGRAM = r'''import { os } from "std";
import { arg, env } from "os";

fn main(): void {
  std.println(os.platform());
  std.println(os.cwd());
  std.println(os.argCount());
  for (let i: usize = 0; i < os.argCount(); i++) {
    std.println(arg(i));
  }
  std.println(os.arg(os.argCount()));
  std.println(std.os.arg(999999));
  std.println(env("XTS_OS_TEST_参数"));
  std.println(env("xts_os_test_参数"));
  std.println(os.env("XTS_OS_TEST_EMPTY"));
  std.println(os.env("XTS_OS_TEST_UNKNOWN"));
  std.println(os.env(""));
  std.println(os.env("XTS_OS_TEST_参数=bad"));
  std.println(os.env("XTS_OS_TEST_参数\0ignored"));
  std.println(os.env("XTS_OS_TEST_LONG"));
}
'''


def verify(compiler, root):
    source = root / "context.xts"
    program = root / "参数 测试.exe"
    arguments = ["", "含 空格 🌈", 'a"b', "ends in \\", "--flag", "长" * 2048]
    # Use a private environment for the child, including a present empty value.
    env = {"XTS_OS_TEST_参数": "配置 🌈=42", "XTS_OS_TEST_EMPTY": "", "XTS_OS_TEST_LONG": "长" * 8192}

    def run(*args, **options):
        result = subprocess.run(args, cwd=root, capture_output=True, timeout=60, **options)
        if result.returncode or result.stderr:
            raise ValueError(f"{args[0]} exited {result.returncode}: "
                             f"{result.stdout[:500]!r}, stderr={result.stderr[:500]!r}")
        return result.stdout

    def check(output, lines):
        expected = ("\n".join(lines) + "\n").encode()
        if output != expected:
            raise ValueError(f"{compiler}: expected {expected[:450]!r}, got {output[:450]!r}")

    source.write_bytes(PROGRAM.encode())
    for flags in ([], ["--incremental"]):
        run(compiler, source, "--no-cache", *flags, "-o", program)
        for items in ([], arguments):
            check(run(program, *items, env=env),
                  ["windows" if WINDOWS else "darwin", str(root), str(1 + len(items)), str(program), *items,
                   "null", "null", env["XTS_OS_TEST_参数"],
                   env["XTS_OS_TEST_参数"] if WINDOWS else "null", "", *["null"] * 4, env["XTS_OS_TEST_LONG"]])

    # No other string primitive should be needed to enable the string arena.
    for expression, expected in [("std.os.arg(1)", arguments[1]),
                                 ('std.os.env("XTS_OS_TEST_参数")', env["XTS_OS_TEST_参数"]),
                                 ("std.os.cwd()", str(root))]:
        source.write_bytes(f"fn main(): void {{ std.println({expression}); }}\n".encode())
        run(compiler, source, "--no-cache", "--incremental", "-o", program)
        check(run(program, arguments[1], env=env), [expected])

    source.write_bytes(b"fn main(): void { std.println(std.os.arg(1)); std.println(std.os.arg(2)); }\n")
    check(run(compiler, "run", source, "--no-cache", "--", *arguments[:2]), arguments[:2])

    source.write_bytes(b"fn main(): void { std.println(std.os.argCount()); std.println(std.os.platform()); }\n")
    emitted = source.with_suffix(".c")
    run(compiler, source, "--emit=c", "-o", emitted)
    if b'#include "runtime/strings.c"' in emitted.read_bytes():
        raise ValueError("argCount() and platform() should not require a string arena")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    args = parser.parse_args()
    for compiler in bundle_compilers(args.bundle.resolve(strict=True)):
        with tempfile.TemporaryDirectory(prefix="xts os 配置 ") as folder:
            verify(compiler, Path(folder).resolve())
        print(f"{compiler.parent.name}: argv, environment, cwd and platform passed")


if __name__ == "__main__":
    main()
