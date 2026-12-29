#!/usr/bin/env python3
"""Verify the xtsc init project template on a compiler or bootstrap bundle."""

import argparse
import os
import subprocess
import tempfile
from pathlib import Path

from bootstrap import ROOT
from self_host import bundle_compilers


MAIN_SOURCE = (
    'import * as std from "std";\n\n'
    "fn main(): i32 {\n"
    '  std.println("Hello, XTS!");\n'
    "  return 0;\n"
    "}\n"
)
README = (
    "# XTS project\n\n"
    "Run the project with:\n\n"
    "```sh\n"
    "xtsc run main.xts\n"
    "```\n"
)
GITIGNORE = "/main\n*.o\n*.dylib\n*.so\n*.dll\n*.exe\n"
FILES = {
    "main.xts": MAIN_SOURCE,
    "README.md": README,
    ".gitignore": GITIGNORE,
}


def run(compiler, arguments, directory):
    return subprocess.run(
        [compiler, *arguments],
        cwd=directory,
        capture_output=True,
        timeout=60,
    )


def check_project(directory, stdout, target):
    assert stdout == f"Initialized XTS project in {target}\n".encode(), stdout
    for name, content in FILES.items():
        path = directory / name
        assert path.is_file(), path
        assert path.read_bytes() == content.encode(), (path, path.read_bytes())


def verify(compiler, directory, name, run_cwd):
    stage = directory / name
    stage.mkdir()

    target = stage / "hello"
    initialized = run(compiler, ["init", str(target)], stage)
    assert initialized.returncode == 0 and not initialized.stderr, initialized
    check_project(target, initialized.stdout, str(target))
    ran = run(compiler, ["run", str(target / "main.xts"), "--no-cache"], run_cwd)
    assert ran.returncode == 0 and ran.stdout == b"Hello, XTS!\n" and not ran.stderr, ran

    current = stage / "current"
    current.mkdir()
    initialized = run(compiler, ["init"], current)
    assert initialized.returncode == 0 and not initialized.stderr, initialized
    check_project(current, initialized.stdout, ".")

    occupied = stage / "occupied"
    occupied.mkdir()
    sentinel = occupied / ".keep"
    sentinel.write_text("keep\n", encoding="utf8")
    rejected = run(compiler, ["init", str(occupied)], stage)
    assert rejected.returncode == 1 and not rejected.stdout, rejected
    assert b"not empty" in rejected.stderr, rejected.stderr
    assert sentinel.read_text(encoding="utf8") == "keep\n"
    assert all(not (occupied / name).exists() for name in FILES)

    existing = stage / "existing.xts"
    existing.write_text("keep\n", encoding="utf8")
    rejected = run(compiler, ["init", str(existing)], stage)
    assert rejected.returncode == 1 and not rejected.stdout, rejected
    assert b"not a directory" in rejected.stderr, rejected.stderr
    assert existing.read_text(encoding="utf8") == "keep\n"

    for arguments in (["init", "--unknown"], ["init", "one", "two"], ["init", ""]):
        rejected = run(compiler, arguments, stage)
        assert rejected.returncode == 2 and not rejected.stdout, (arguments, rejected)
        assert rejected.stderr.startswith(b"usage: xtsc init [directory]\n"), rejected.stderr

    help_text = run(compiler, ["init", "--help"], stage)
    assert help_text.returncode == 0 and not help_text.stderr, help_text
    assert b"Usage: xtsc init [directory]" in help_text.stdout, help_text.stdout
    for arguments in (["init", "--help", "extra"], ["init", "dir", "--help"]):
        help_text = run(compiler, arguments, stage)
        assert help_text.returncode == 0 and not help_text.stderr, (arguments, help_text)
        assert b"Usage: xtsc init [directory]" in help_text.stdout, (arguments, help_text.stdout)
    print(f"Verified xtsc init with {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--compiler", type=Path)
    source.add_argument("--bundle", type=Path, help="verify stage2 and stage3 from a bootstrap bundle")
    args = parser.parse_args()
    if args.compiler is None and args.bundle is None:
        parser.error("one of --compiler or --bundle is required")
    env = dict(os.environ)
    env.pop("XTSC_CACHE_DIR", None)
    with tempfile.TemporaryDirectory(prefix="xts-init-verify-") as temporary:
        directory = Path(temporary)
        env["TMPDIR"] = temporary
        if args.bundle:
            stage2, stage3 = bundle_compilers(args.bundle.resolve())
            verify(str(stage2), directory, "stage2", directory)
            verify(str(stage3), directory, "stage3", directory)
        else:
            verify(str(args.compiler.resolve()), directory, "compiler", ROOT)


if __name__ == "__main__":
    main()
