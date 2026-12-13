#!/usr/bin/env python3
"""Exercise more than 32 standard namespaces in a disposable compiler."""

import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from self_host import ENTRY, EXE, WINDOWS, bundle_compilers, bundled_clang


def verify(bundle, work):
    stage2, _ = bundle_compilers(bundle)
    sources = bundle / "sources"
    runtime = sources / "src"
    cc = bundled_clang(bundle) or os.environ.get("XTSC_CC", "clang")
    build = ["--cc", cc, "--runtime-dir", runtime]
    compiler = work / EXE
    shutil.copytree(sources / "compiler", work / "compiler")
    registry = work / "compiler/standard.xts"
    source = registry.read_text(encoding="utf-8")
    start = source.index("fn namespaceName(")
    end = source.index('  return "";', start)
    old = [int(i) for i in re.findall(r"index == (\d+)", source[start:end])]
    assert old and old == list(range(1, len(old) + 1)), old
    # Keep the fixture relative to the real registry as new modules land.
    extra = range(len(old) + 1, len(old) + 29)
    entries = "".join(f'  if (index == {i}) {{ return "z{i}"; }}\n' for i in extra)
    registry.write_bytes((source[:end] + entries + source[end:]).encode())
    links = ["--link", runtime / "runtime/windows_host.c"] if WINDOWS else []
    standard = sources / "stdlib/std.xts"
    subprocess.run([stage2, work / ENTRY, *build, "--std", standard, "--no-cache", *links, "-o", compiler],
                   cwd=work, check=True, timeout=180)

    library = work / "stdlib"
    library.mkdir()
    std = library / "std.xts"
    shutil.copyfile(standard, std)
    for i in extra:
        (library / f"z{i}.xts").write_bytes(f"export fn value(): i32 {{ return {i}; }}\n".encode())
    entry = work / "main.xts"
    # Use the alias for all output. The implicit root must bind even if its
    # only use repeats the last child already seen through the alias.
    imports = ['import * as lib from "std";', f'import {{ z{extra[0]}, z{extra[1]} }} from "std";',
               f'import {{ value }} from "z{extra[2]}";']
    calls = [f"lib.z{i}.value()" for i in extra]
    calls += [f"std.z{extra[-1]}.value()", f"z{extra[0]}.value()", f"z{extra[1]}.value()", "value()"]
    lines = imports + ["fn main(): void {"] + [f"  lib.println({expr});" for expr in calls] + ["}"]
    entry.write_bytes(("\n".join(lines) + "\n").encode())
    expected = "".join(f"{i}\n" for i in [*extra, extra[-1], *extra[:3]]).encode()

    def complete(prefix):
        text = ("\n".join(imports) + "\nfn main(): void { " + prefix).encode()
        result = subprocess.check_output([compiler, entry, "--std", std, "--complete", str(len(text)), "--json"],
                                         cwd=work, input=text, timeout=30)
        return json.loads(result)["items"]

    assert [item["name"] for item in complete("std.z")] == [f"z{i}" for i in extra]
    for prefix in (f"lib.z{extra[-1]}.", f"std.z{extra[-1]}.", f"z{extra[1]}."):
        assert complete(prefix) == [{"name": "value", "signatures": ["value(): i32"]}], prefix

    program = work / ("sample.exe" if WINDOWS else "sample")
    modes = [(["--no-cache"], None), (["--incremental", "--no-cache", "--verbose"], 0)]
    if WINDOWS:
        cached = ["--incremental", "--cache-dir", work / "cache", "--verbose"]
        modes.extend([(cached, 0), (cached, len(extra) + 2)])
    for flags, hits in modes:
        result = subprocess.run([compiler, entry, *build, "--std", std, *flags, "-o", program], cwd=work,
                                capture_output=True, timeout=180)
        assert result.returncode == 0, (result.stdout[:500], result.stderr[:500])
        if hits is not None:
            # The entry, std and each child must be compiled exactly once.
            assert f": {hits} hit, {len(extra) + 2 - hits} compiled".encode() in result.stderr, result.stderr
        output = subprocess.check_output([program], cwd=work, timeout=30)
        assert output == expected, (flags, output)
    if WINDOWS:
        # Same two source paths and same import edge. Only --std determines
        # whether the imported function is a public native export.
        entry.write_bytes((f'import {{ value }} from "./stdlib/z{extra[-1]}";\n'
                           'fn main(): i32 { return value(); }\n').encode())

        def emit(root, state):
            output = work / "sample.c"
            result = subprocess.run([compiler, entry, *build, "--std", root, "--emit=c", "--cache-dir",
                                     work / "cache", "--verbose", "-o", output], cwd=work,
                                    capture_output=True, timeout=60)
            assert result.returncode == 0, (result.stdout[:500], result.stderr[:500])
            assert f"C/ABI cache {state}".encode() in result.stderr, result.stderr
            return output.read_bytes()

        private = emit(std, "miss")
        public = emit(standard, "miss")
        assert b"xts_api_value_" in public and b"xts_api_value_" not in private
        assert emit(std, "hit") == private and emit(standard, "hit") == public
    print(f"Verified {extra[-1]} registry slots, alias then implicit std, grouped/direct imports, "
          "completion and native output in both build modes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="xts registry ") as temp:
        verify(args.bundle.resolve(), Path(temp).resolve())
