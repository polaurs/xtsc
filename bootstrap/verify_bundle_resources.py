#!/usr/bin/env python3
"""Check executable-relative standard library and runtime lookup."""

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path


def verify(bundle: Path, clang: str) -> None:
    assert json.loads((bundle / "report.json").read_bytes())["resourceLayout"] == 1
    marker = ".xtsc-bundle-resources-v1"
    assert (bundle / "sources" / marker).is_file()
    assert (bundle / "sources/stdlib/std.xts").is_file()
    assert (bundle / "sources/stdlib/collect.xts").is_file()
    assert (bundle / "sources/stdlib/net.xts").is_file()
    assert (bundle / "sources/stdlib/os.xts").is_file()
    assert (bundle / "sources/stdlib/time.xts").is_file()
    assert (bundle / "sources/stdlib/fs.xts").is_file()
    assert (bundle / "sources/src/runtime/net.c").is_file()
    assert (bundle / "sources/src/runtime/net_scope.h").is_file()
    assert not (bundle / "sources/stdlib/collections.xts").exists()
    with tempfile.TemporaryDirectory(prefix="xts-bundle-resources-") as temporary:
        root = Path(temporary).resolve()
        outside = root / 'other cwd "中文"'
        outside.mkdir()
        shadow_std = outside / "stdlib/std.xts"
        shadow_std.parent.mkdir()
        shadow_std.write_text("export fn decoy(): i32 { return 37; }\n")
        shadow_std.with_name("time.xts").write_text("export fn decoy(): i32 { return 37; }\n")
        shadow_std.with_name("fs.xts").write_text("export fn decoy(): i32 { return 38; }\n")

        input_file = outside / "use-utc.xts"
        input_file.write_text('''import * as std from "std";
import * as time from "time";
fn main(): i32 { std.println(time.utcIso(time.utcFromUnixSeconds(0))); return 0; }
''')
        override_source = outside / "override.xts"
        override_source.write_text('''import { decoy } from "std";
fn main(): i32 { return decoy(); }
''')
        collect_source = outside / "collect.xts"
        collect_source.write_text('''import { Map } from "collect";
fn main(): i32 { const values = new Map<i32, i32>(); values.set(7, 42); return values.get(7)! - 42; }
''')
        fs_source = outside / "file-size.xts"
        fs_source.write_text('''import { fileSize, FileSizeResult } from "fs";
import { sleepMillis } from "os";
fn main(): i32 {
  const path: Array<u8, 1> = [120];
  const size: FileSizeResult = fileSize(path);
  sleepMillis(0);
  if (size.ok && size.size == 3) { return 0; }
  return 1;
}
''')
        (outside / "x").write_bytes(b"abc")
        retired_source = outside / "retired-fs.xts"
        retired_source.write_text('''import * as os from "os";
fn main(): void { os.fileSize([120]); }
''')
        alternate_runtime = root / "alternate runtime"
        shutil.copytree(bundle / "sources/src", alternate_runtime)
        stdout = alternate_runtime / "runtime/stdout.c"
        old = "bytes[used++] = '\\n';"
        text = stdout.read_text()
        assert text.count(old) == 1
        stdout.write_text(text.replace(old, "bytes[used++] = '!';"))
        shutil.copytree(alternate_runtime, outside / "src")

        def call(executable, *args, cwd=outside, stdin=None, env=None, argv0=None, status=0):
            command = [executable, *args]
            kwargs = {}
            if argv0 is not None:
                command[0] = argv0
                kwargs["executable"] = executable
            result = subprocess.run(command, cwd=cwd, env=env, input=stdin,
                                    capture_output=True, timeout=30, **kwargs)
            assert result.returncode == status, (command, result)
            return result

        for stage in ("stage2", "stage3"):
            executable = bundle / stage / "xtsc"
            build_flags = ("--cc", clang, "--no-cache")
            expected = b"1970-01-01T00:00:00Z\n"
            checked = call(executable, input_file, "--check", "--json", argv0="not-a-path")
            assert json.loads(checked.stdout)["success"] and not checked.stderr, checked
            collect_checked = call(executable, collect_source, "--check", "--json")
            assert json.loads(collect_checked.stdout)["success"] and not collect_checked.stderr, collect_checked

            completion_source = b'import * as time from "time"; time.'
            completed = call(executable, "--complete", str(len(completion_source)), "--json",
                             input_file, stdin=completion_source)
            names = {item["name"] for item in json.loads(completed.stdout)["items"]}
            assert "utcIso" in names and "decoy" not in names and not completed.stderr, completed

            for mode in ((), ("--incremental",)):
                result = call(executable, "run", fs_source, *build_flags, *mode)
                assert not result.stdout and not result.stderr, result
            retired = call(executable, retired_source, "--check", "--json", status=1)
            assert "does not export a function" in json.loads(retired.stdout)["diagnostics"][0]["message"], retired

            fs_completion = b'import * as disk from "fs"; disk.'
            completion_args = ("--complete", str(len(fs_completion)), "--json", fs_source)
            completed_fs = call(executable, *completion_args, stdin=fs_completion)
            names = {item["name"] for item in json.loads(completed_fs.stdout)["items"]}
            assert "fileSize" in names and "decoy" not in names and not completed_fs.stderr, completed_fs
            with_fs_override = call(executable, *completion_args, "--std", shadow_std, stdin=fs_completion)
            assert [item["name"] for item in json.loads(with_fs_override.stdout)["items"]] == ["decoy"], with_fs_override

            path = dict(os.environ, PATH=f"{executable.parent}{os.pathsep}{os.environ['PATH']}")
            from_path = call("xtsc", "run", input_file, *build_flags, env=path)
            assert from_path.stdout == expected and not from_path.stderr, from_path

            symlink = root / f"{stage}-renamed executable"
            symlink.symlink_to(executable)
            linked = call(symlink, "run", input_file, *build_flags)
            assert linked.stdout == expected and not linked.stderr, linked

            with_std = call(executable, "run", override_source, *build_flags, "--std", shadow_std, status=37)
            assert not with_std.stdout and not with_std.stderr, with_std
            with_runtime = call(executable, "run", input_file, *build_flags, "--runtime-dir", alternate_runtime)
            assert with_runtime.stdout == expected[:-1] + b"!" and not with_runtime.stderr, with_runtime

            cache = root / f"{stage}-cache"
            output = root / f"{stage}-program"
            flags = (input_file, "--cc", clang, "--cache-dir", cache, "--incremental", "--verbose", "-o", output)
            first = call(executable, *flags)
            second = call(executable, *flags)
            assert first.stderr.splitlines() == [b"xtsc: C/ABI cache miss", b"xtsc: module objects: 0 hit, 3 compiled"], first
            assert second.stderr.splitlines() == [b"xtsc: C/ABI cache hit", b"xtsc: module objects: 3 hit, 0 compiled"], second
            assert call(output).stdout == expected

            standalone = root / f"{stage}-standalone/xtsc"
            standalone.parent.mkdir()
            shutil.copy2(executable, standalone)
            fallback = call(standalone, "run", override_source, *build_flags, status=37)
            assert not fallback.stdout and not fallback.stderr, fallback
            no_utc = call(standalone, input_file, "--check", "--json", status=1)
            assert not json.loads(no_utc.stdout)["success"] and not no_utc.stderr, no_utc

            generic = root / f"{stage}-generic"
            lookalike = generic / "stage2/xtsc"
            lookalike.parent.mkdir(parents=True)
            shutil.copy2(executable, lookalike)
            shutil.copytree(bundle / "sources", generic / "sources", ignore=shutil.ignore_patterns(marker))
            (generic / "report.json").write_text('{"kind": "unrelated"}\n')
            fallback = call(lookalike, "run", override_source, *build_flags, status=37)
            assert not fallback.stdout and not fallback.stderr, fallback

            broken = root / f"{stage}-broken-package"
            broken_executable = broken / "stage2/xtsc"
            broken_executable.parent.mkdir(parents=True)
            shutil.copy2(executable, broken_executable)
            (broken / "sources").mkdir()
            (broken / "sources" / marker).touch()
            missing_std = call(broken_executable, override_source, "--check", "--json", status=1)
            assert json.loads(missing_std.stdout)["diagnostics"][0]["code"] == "unresolved_import", missing_std
            missing_runtime = call(broken_executable, "run", input_file, *build_flags,
                                   "--std", bundle / "sources/stdlib/std.xts", status=1)
            assert json.loads(missing_runtime.stdout)["diagnostics"][0]["code"] == "clang_failed", missing_runtime

            standalone_root = root / f"{stage}-workspace"
            shutil.copytree(bundle / "sources/stdlib", standalone_root / "stdlib")
            shutil.copytree(alternate_runtime, standalone_root / "src")
            workspace = call(standalone, "run", input_file, *build_flags, cwd=standalone_root)
            assert workspace.stdout == expected[:-1] + b"!" and not workspace.stderr, workspace
            print(f"Verified executable-relative resources and workspace fallbacks with {stage}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--cc", default="clang")
    args = parser.parse_args()
    verify(args.bundle.resolve(), args.cc)


if __name__ == "__main__":
    main()
