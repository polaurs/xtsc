#!/usr/bin/env python3
"""Check lexical path operations in whole-program and incremental builds."""

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

from self_host import bundle_compilers


# Input, normalized, directory, basename, extension, absolute. The component
# operations inspect the original spelling, even for a mixed-separator path.
COMMON = [
    ("", ".", ".", "", "", False),
    (".", ".", ".", ".", "", False),
    ("..", "..", ".", "..", "", False),
    ("foo.", "foo.", ".", "foo.", ".", False),
    (".env", ".env", ".", ".env", "", False),
    (".env.local", ".env.local", ".", ".env.local", ".local", False),
    ("archive.tar.gz", "archive.tar.gz", ".", "archive.tar.gz", ".gz", False),
    ("foo/..", ".", "foo", "..", "", False),
    ("临时 目录/../日志🗂.txt", "日志🗂.txt", "临时 目录/..", "日志🗂.txt", ".txt", False),
]

WINDOWS = [
    ("/", "\\", "/", "", "", True),
    ("C:", "C:.", "C:", "", "", False),
    ("D:/", "D:\\", "D:/", "", "", True),
    ("C:foo.txt", "C:foo.txt", "C:", "foo.txt", ".txt", False),
    (r"C:..\test", r"C:..\test", "C:..", "test", "", False),
    (r"C:\a/b/../c.txt", r"C:\a\c.txt", r"C:\a/b/..", "c.txt", ".txt", True),
    (r"c:\..\..\file", r"c:\file", r"c:\..\..", "file", "", True),
    ("a///b/./c/", "a\\b\\c\\", "a///b/.", "c", "", False),
    (r"..\a\..\..\b", r"..\..\b", r"..\a\..\..", "b", "", False),
    ("a/../C:/x", r".\C:\x", "a/../C:", "x", "", False),
    ("//host/share", "\\\\host\\share\\", "//host/share", "share", "", True),
    (r"\\host\share\x", r"\\host\share\x", "\\\\host\\share\\", "x", "", True),
    ("//host//share/../配置.json", r"\\host\share\配置.json", "//host//share/..", "配置.json", ".json", True),
    (r"\\?\C:\项目\..\a", r"\\?\C:\a", r"\\?\C:\项目\..", "a", "", True),
    (r"\\?\UNC\host\share\..\a", r"\\?\UNC\host\share\a", r"\\?\UNC\host\share\..", "a", "", True),
    (r"\\.\COM1", r"\\.\COM1", r"\\.\COM1", "COM1", "", True),
]

POSIX = [
    ("/", "/", "/", "", "", True),
    ("//leaf", "/leaf", "//", "leaf", "", True),
    ("/../../a/", "/a/", "/../..", "a", "", True),
    ("a///b/./c/", "a/b/c/", "a///b/.", "c", "", False),
    ("../../a/../../b", "../../../b", "../../a/../..", "b", "", False),
    (r"C:\配置.json", r"C:\配置.json", ".", r"C:\配置.json", ".json", False),
]


def cases():
    methods = ("normalize", "dirname", "basename", "extname", "isAbsolute")
    for value, *answers in COMMON + (WINDOWS if os.name == "nt" else POSIX):
        for method, answer in zip(methods, answers):
            yield method, (value,), answer
    yield "join", ("", ""), "."
    yield "join", ("", ".", ""), "."
    yield "join", ("中文 目录", "配置.json"), "中文 目录" + os.sep + "配置.json"
    yield "join", ("/", "app", "data"), os.sep + "app" + os.sep + "data"
    yield "join", ("one", "..", "two"), "two"
    yield "join", ("a", "", "../"), "." + os.sep
    yield "join", ("a", "/b", "c"), os.sep.join(["a", "b", "c"])
    yield "normalize", ("dir/../" * 512 + "last",), "last"
    yield "normalize", ("🗂" * 300 + "/file",), "🗂" * 300 + os.sep + "file"
    if os.name == "nt":
        yield "join", ("C:", "目录", "文件"), r"C:\目录\文件"
        yield "join", ("//host", "share", "../file"), r"\\host\share\file"
        yield "join", ("", r"\\host\share", "sub/path"), r"\\host\share\sub\path"


def program():
    lines = ['import { path } from "std";', 'import * as direct from "path";',
             'import * as lib from "std";', 'fn main(): void {']
    checks = []
    for i, (method, args, expected) in enumerate(cases()):
        namespace = ("path", "std.path", "direct", "lib.path")[i % 4]
        arguments = ", ".join(json.dumps(x, ensure_ascii=False) for x in args)
        call = f"{namespace}.{method}({arguments})"
        lines.append(f"  std.println({call});")
        checks.append((call, json.dumps(expected) if isinstance(expected, bool) else expected))
    return "\n".join(lines + ["}", ""]), checks


def verify(compiler, directory, runtime):
    source, checks = program()
    entry = directory / "路径.xts"
    binary = directory / ("path.exe" if os.name == "nt" else "path")
    options = ["--runtime-dir", runtime] if runtime else []

    def build_and_run(flags):
        subprocess.run([compiler, entry, *options, *flags, "--no-cache", "-o", binary],
                       cwd=directory, check=True, timeout=60)
        return subprocess.check_output([binary], cwd=directory, timeout=20)

    entry.write_bytes(source.encode())
    for flags in ([], ["--incremental"]):
        output = build_and_run(flags).decode().splitlines()
        assert len(output) == len(checks), (flags, len(output), len(checks))
        for actual, (call, expected) in zip(output, checks):
            assert actual == expected, (flags, call, actual, expected)
    # The predicate alone should compile even if all string-producing calls are pruned.
    entry.write_bytes(b'fn main(): void { std.println(std.path.isAbsolute("/")); }\n')
    emitted = directory / "predicate.c"
    subprocess.run([compiler, entry, *options, "--emit=c", "--no-cache", "-o", emitted],
                   cwd=directory, check=True, timeout=60)
    code = emitted.read_bytes()
    assert b'#include "runtime/path.c"' in code and b'#include "runtime/strings.c"' not in code
    for flags in ([], ["--incremental"]):
        output = build_and_run(flags)
        assert output == b"true\n", output
    print(f"{compiler.parent.name}: {len(checks)} path cases, both build modes and isAbsolute alone passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--compiler", type=Path)
    source.add_argument("--bundle", type=Path)
    parser.add_argument("--runtime-dir", type=Path, help="override the directory containing runtime/")
    args = parser.parse_args()
    compilers = bundle_compilers(args.bundle.resolve()) if args.bundle else (args.compiler.resolve(),)
    for compiler in compilers:
        with tempfile.TemporaryDirectory(prefix="xts path 路径 ") as temp:
            verify(compiler, Path(temp).resolve(), args.runtime_dir.resolve() if args.runtime_dir else None)


if __name__ == "__main__":
    main()
