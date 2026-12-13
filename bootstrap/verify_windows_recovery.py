#!/usr/bin/env python3
"""Package and replay the Windows x64 seed and previous-stage bootstrap paths offline."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

import bootstrap as seeds
import self_host as host
import windows_seed
from verify_candidate import verify_build_history


KIT = "xtsc-windows-x64-recovery-kit.zip"
ARCHIVE = host.LLVM_MINGW + ".zip"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def pack(kit, llvm, source, entry):
    require(seeds.file_digest(llvm) == entry["llvmMingw"]["archiveSha256"] == host.LLVM_MINGW_SHA256,
            "unexpected LLVM-MinGW archive digest")
    files = host.source_manifest(host.ROOT, source)
    names = ["bootstrap.py", "windows_seed.py", "self_host.py", "verify_windows.py", "verify_windows_cache.py",
             "seed.lock", entry["source"], entry["binary"]]
    names += ["corpus/windows/" + name for name in entry["goldenInputs"]]
    names += [f"goldens/{windows_seed.NAME}/{name}" for name in entry["goldens"]]
    for name in names:
        target = source / "bootstrap" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(seeds.checked_path(name), target)
    shutil.copyfile(seeds.BOOTSTRAP / "windows/RECOVERY.md", source / "README.md")

    # Fixed timestamps and ordering keep the kit independent of checkout mtimes.
    paths = {p.relative_to(source).as_posix(): p for p in source.rglob("*") if p.is_file()}
    paths[ARCHIVE] = llvm
    with zipfile.ZipFile(kit, "x") as archive:
        for name, path in sorted(paths.items()):
            info = zipfile.ZipInfo(name)
            info.compress_type = zipfile.ZIP_STORED if name == ARCHIVE else zipfile.ZIP_DEFLATED
            with archive.open(info, "w") as out, path.open("rb") as stream:
                shutil.copyfileobj(stream, out)
    return files


def isolated_environment(scratch):
    env = host.build_environment()
    # Python's platform.machine() uses these Windows host variables.
    for key in ("PROCESSOR_ARCHITECTURE", "PROCESSOR_ARCHITEW6432"):
        if key in os.environ:
            env[key] = os.environ[key]
    env["PATH"] = str(Path(env["SystemRoot"]) / "System32")
    for key in ("TEMP", "TMP", "TMPDIR"):
        env[key] = str(scratch)
    for name in ("cargo", "rustc", "clang", "xtsc"):
        require(not shutil.which(name, path=env["PATH"]), f"{name} unexpectedly on the isolated PATH")
    return env


def compare_diagnostics(bundle, source, env, entry):
    results = {}
    corpus = source / "bootstrap/corpus/windows"
    for filename in sorted(entry["goldenInputs"]):
        expected = source / "bootstrap/goldens" / windows_seed.NAME / Path(filename).with_suffix(".check.json")
        golden = json.loads(expected.read_bytes())
        for stage in ("stage2", "stage3"):
            # Keep both fixture paths and call targets inside the one frozen
            # source tree. The regular self-host tests use the bundled stdlib.
            result = subprocess.run([bundle / stage / host.EXE, "--check", "--json",
                                     "--std", source / "stdlib/std.xts", corpus / filename],
                                    env=env, cwd=source, capture_output=True, timeout=30)
            require(result.returncode == golden["exit"] and not result.stderr, f"{stage} rejected {filename}")
            checked = host.check_output(result.stdout, source, golden["result"]["success"])
            # XTS also supplies diagnostic codes and call targets. Compare its
            # complete normalized JSON between stages and common fields to Rust.
            payload = json.loads(checked)
            for group, keys in (("diagnostics", ("line", "column", "endLine", "endColumn")),
                                ("hints", ("line", "column", "label"))):
                def common(report):
                    return [(Path(item["path"]).name, *(item[key] for key in keys)) for item in report[group]]
                require(common(payload) == common(golden["result"]), f"{filename} {group} differ from the seed")
            sha = seeds.digest(checked)
            require(results.setdefault(filename, sha) == sha, f"{filename} stage2/stage3 JSON mismatch")
    return results


def seed_imports(bundle, source, env, entry):
    tool = bundle / "toolchain/bin/llvm-objdump.exe"
    binary = source / "bootstrap" / entry["binary"]
    dump = subprocess.run([tool, "-p", binary], env=env, cwd=source, capture_output=True,
                          check=True, encoding="utf-8", timeout=30)
    imports = sorted(line.split("DLL Name:", 1)[1].strip().lower()
                     for line in dump.stdout.splitlines() if "DLL Name:" in line)
    require(imports and not any(name.startswith(("vcruntime", "msvcp")) for name in imports),
            f"expected a statically linked Windows seed, got {imports}")
    return imports


def verify_recovery(previous, llvm, output, rebuild_seed):
    if output.exists() or output.is_symlink():
        raise ValueError(f"output directory already exists: {output}")
    entry = seeds.verify(windows_seed.NAME, check_tools=False)
    identity = entry["llvmMingw"]["native"]
    previous_report, previous_sha = host.verify_bundle(previous, identity)
    require(windows_seed.tree_digest(previous / "toolchain") == entry["llvmMingw"]["treeSha256"],
            "previous portable toolchain differs from the pinned tree")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".xts-recover-", dir=output.parent) as temporary:
        scratch = Path(temporary).resolve()
        publish = scratch / "result"
        publish.mkdir()
        kit = publish / KIT
        files = pack(kit, llvm, scratch / "snapshot", entry)
        kit_sha = seeds.file_digest(kit)
        (publish / (KIT + ".sha256")).write_bytes(f"{kit_sha}  {KIT}\n".encode())
        offline = scratch / "离线 恢复"
        with zipfile.ZipFile(kit) as package:
            package.extractall(offline)
            if rebuild_seed:
                # Only the archive, scripts, lock and corpus. No prebuilt Rust
                # executable, workspace Rust tree or LLVM-MinGW installation.
                root = scratch / "rust"
                members = [p for p in package.namelist() if p.startswith("bootstrap/") and not p.endswith(".exe")]
                package.extractall(root, members)
                rebuilt = root / "bootstrap" / entry["binary"]
                require(not rebuilt.exists(), "Rust seed must be absent before source recovery")
                subprocess.run([sys.executable, "-B", "bootstrap/bootstrap.py", "rebuild", windows_seed.NAME,
                                "--output", rebuilt], cwd=root, check=True, timeout=300)
                require(seeds.file_digest(rebuilt) == entry["binarySha256"], "source rebuild digest mismatch")

        require(host.source_manifest(offline) == files, "kit source manifest changed")
        env = isolated_environment(scratch)
        results = {}
        reference = None
        recovery = publish / "bundle"
        for role, base, destination in (("recovery", None, recovery),
                                        ("upgrade", previous, scratch / "upgrade"),
                                        ("replay", recovery, scratch / "replay")):
            print(f"Building {role} with a system-only PATH", flush=True)
            args = ["--from-stage", base] if base else ["--llvm-mingw", offline / ARCHIVE]
            subprocess.run([sys.executable, "-E", "-s", "-B", "bootstrap/self_host.py", *args,
                            "--output", destination], cwd=offline, env=env, timeout=600, check=True)
            report, report_sha = host.verify_bundle(destination, identity)
            require(report["sourceFiles"] == files, f"{role} built different sources")
            require(seeds.file_digest(destination / "stage1" / host.EXE) == report["stage1Sha256"],
                    f"{role} stage1 digest mismatch")
            if base:
                parent, parent_sha = host.verify_bundle(base, identity)
                origin = {"kind": "stage2", "sha256": parent["artifacts"]["stage2"][host.EXE],
                          "reportSha256": parent_sha}
                expected_seed = parent["seed"]
                first = "previous stage2 builds stage1"
            else:
                origin = {"kind": "seed", "sha256": entry["binarySha256"]}
                expected_seed = {"name": windows_seed.NAME, "sha256": entry["binarySha256"],
                                 "sourceSha256": entry["sourceSha256"]}
                require(report["recovery"]["goldens"] == entry["goldens"], "seed golden identity mismatch")
                require(windows_seed.tree_digest(destination / "toolchain") == entry["llvmMingw"]["treeSha256"],
                        "recovered toolchain differs from the pinned tree")
                first = "seed emits stage1 C"
            require(report["input"] == origin and report["seed"] == expected_seed, f"{role} input mismatch")
            verify_build_history(report, role, first)
            shared = {key: report[key] for key in ("sourceTreeSha256", "runtimeSha256", "artifacts")}
            shared["diagnostics"] = compare_diagnostics(destination, offline, env, entry)
            if reference is None:
                reference = shared
            require(reference == shared, f"{role} artifacts or diagnostics differ from recovery")
            results[role] = {"reportSha256": report_sha, "input": origin, "seed": expected_seed,
                             "stage1Sha256": report["stage1Sha256"],
                             "stepSeconds": {step["step"]: step["elapsedSeconds"] for step in report["steps"]}}

        evidence = {"version": 1, "scope": "local Windows x64, isolated PATH", "kitSha256": kit_sha,
                    "seedImports": seed_imports(recovery, offline, env, entry),
                    "seedRebuiltFromArchive": rebuild_seed, "seedGoldens": entry["goldens"],
                    "previousReportSha256": previous_sha, "previousSeed": previous_report["seed"],
                    "llvmMingw": entry["llvmMingw"], "sourceCount": len(files), **reference, "builds": results}
        (publish / "recovery.json").write_bytes(host.json_bytes(evidence))
        publish.rename(output)
    print(f"Verified Windows offline recovery, upgrade and replay: {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous-bundle", required=True, type=Path, help="verified Windows x64 portable bundle")
    parser.add_argument("--llvm-mingw", required=True, type=Path, help=f"path to {ARCHIVE}")
    parser.add_argument("--rebuild-seed", action="store_true", help="also audit the seed using Rust and MSVC")
    parser.add_argument("--output", required=True, type=Path, help="fresh directory for kit, bundle and evidence")
    args = parser.parse_args()
    if not host.WINDOWS:
        parser.error("Windows x64 is required")
    try:
        verify_recovery(args.previous_bundle.resolve(strict=True), args.llvm_mingw.resolve(strict=True),
                        args.output.absolute(), args.rebuild_seed)
    except (ValueError, OSError, KeyError, subprocess.SubprocessError, zipfile.BadZipFile) as error:
        parser.exit(1, f"Windows recovery: {error}\n")


if __name__ == "__main__":
    main()
