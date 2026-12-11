#!/usr/bin/env python3
"""Build and verify a local macOS arm64 XTS compiler bundle without Cargo."""

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from bootstrap import ROOT, atomic_write, checked_path, digest, file_digest, verify


DEFAULT_SEED = "seed-v3-switch"
ENTRY = "compiler/driver.xts"
RESOURCE_MARKER = "sources/.xtsc-bundle-resources-v1"
REQUIRED_ARTIFACTS = ("xtsc", "driver.c", "check.json", "invalid.check.json")
HEADERS = ("xtsc.h", "driver.h")
FIXTURES = ("examples/main.xts", "examples/core.xts", "examples/codegen.xts")
INVALID_SOURCE = "bootstrap/self-host-corpus/invalid-type.xts"
LEGACY_INVALID_SOURCE = "bootstrap/corpus/invalid-type.xts"

# Only the checked-in compiler and stdlib need to be read by the old seed.
# Leave comments and literal text untouched when preparing its source view.
STAGE1_TOKENS = re.compile(
    rb"//[^\r\n]*|/\*[\s\S]*?\*/|"
    rb""" "(?:\\[\s\S]|[^"\\])*" | '(?:\\[\s\S]|[^'\\])*' | [\x60](?:\\[\s\S]|[^\x60\\])*[\x60] |"""
    rb"(?P<declaration>^[ \t]*(?:(?:export|declare)[ \t]+)*)(?P<keyword>fn)(?=[ \t]+[A-Za-z_$][A-Za-z0-9_$]*[ \t]*\()",
    re.MULTILINE | re.VERBOSE,
)


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()


def build_environment():
    env = {"PATH": os.environ.get("PATH", os.defpath), "LC_ALL": "C", "TZ": "UTC", "TMPDIR": tempfile.gettempdir()}
    if "DEVELOPER_DIR" in os.environ:
        env["DEVELOPER_DIR"] = os.environ["DEVELOPER_DIR"]
    return env


def native_toolchain(env, compiler=None):
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise ValueError("self-hosting supports macOS arm64")
    cc = shutil.which(compiler or os.environ.get("XTSC_CC", "clang"), path=env["PATH"])
    if cc is None:
        raise ValueError("cannot locate Clang; set XTSC_CC to its path")
    cc = Path(cc).absolute()

    def probe(*command):
        result = subprocess.run(command, env=env, text=True, capture_output=True, timeout=30)
        if result.returncode:
            raise ValueError(f"{command[0]} toolchain probe failed: {result.stderr.strip()}")
        return result.stdout.strip()

    linker = probe(cc, "-print-prog-name=ld")
    return cc, {
        "os": "Darwin",
        "architecture": "arm64",
        "clang": probe(cc, "--version"),
        "clangSha256": file_digest(cc),
        "target": probe(cc, "-print-target-triple"),
        "linkerVersion": json.loads(probe(linker, "-version_details"))["version"],
        "sdkBuild": probe("/usr/bin/xcrun", "--sdk", "macosx", "--show-sdk-build-version"),
        "developerDir": env.get("DEVELOPER_DIR"),
    }


def source_paths(root):
    invalid = INVALID_SOURCE if (root / INVALID_SOURCE).is_file() else LEGACY_INVALID_SOURCE
    paths = [root / file for file in (*FIXTURES, invalid, ENTRY, "stdlib/std.xts")]
    for directory, suffixes in [("compiler", {".xts"}), ("stdlib", {".xts"}), ("examples", {".xts"}), ("src/runtime", {".c", ".h"})]:
        paths.extend(path for path in (root / directory).rglob("*") if path.is_file() and path.suffix in suffixes)
    return sorted({path.relative_to(root).as_posix() for path in paths})


def source_manifest(root, destination=None):
    files = {}
    for name in source_paths(root):
        data = (root / name).read_bytes()
        files[name] = digest(data)
        if destination is not None:
            path = destination / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    return files


def runtime_digest(files):
    return digest(json_bytes({name: sha for name, sha in files.items() if name.startswith(("src/runtime/", "stdlib/"))}))


def stage1_legacy_sources(source, destination):
    def keyword(match):
        if match.group("keyword") is None:
            return match.group()
        return match.group("declaration") + b"function"

    for folder in ("compiler", "stdlib", "src/runtime"):
        shutil.copytree(source / folder, destination / folder)
    for folder in ("compiler", "stdlib"):
        for file in (destination / folder).rglob("*.xts"):
            original = file.read_bytes()
            translated = STAGE1_TOKENS.sub(keyword, original)
            if translated != original:
                file.write_bytes(translated)
    return destination


def artifacts(stage):
    names = [*REQUIRED_ARTIFACTS, *(name for name in HEADERS if (stage / name).is_file())]
    if not os.access(stage / "xtsc", os.X_OK):
        raise ValueError(f"{stage.name}/xtsc is missing or not executable")
    return {name: file_digest(stage / name) for name in names}


def verify_pair(directory):
    stage2 = artifacts(directory / "stage2")
    stage3 = artifacts(directory / "stage3")
    if stage2 != stage3:
        different = sorted(name for name in stage2.keys() | stage3.keys() if stage2.get(name) != stage3.get(name))
        raise ValueError(f"stage2/stage3 mismatch in {', '.join(different)}")
    return {"stage2": stage2, "stage3": stage3}


def verify_bundle(bundle, identity):
    data = (bundle / "report.json").read_bytes()
    report = json.loads(data)
    if not isinstance(report, dict) or report.get("version") != 1 or report.get("toolchain") != identity:
        raise ValueError("previous bundle uses a different bootstrap report version or native toolchain")
    if report.get("functionKeyword", "function") not in ("function", "fn"):
        raise ValueError("previous bundle declares an unsupported function keyword")
    if "resourceLayout" in report and (report["resourceLayout"] != 1 or not (bundle / RESOURCE_MARKER).is_file()):
        raise ValueError("previous bundle resource layout marker is missing or unsupported")
    if verify_pair(bundle) != report["artifacts"]:
        raise ValueError("previous bundle artifact digest mismatch")
    files = source_manifest(bundle / "sources")
    if files != report["sourceFiles"] or digest(json_bytes(files)) != report["sourceTreeSha256"]:
        raise ValueError("previous bundle compiler or runtime digest mismatch")
    if runtime_digest(files) != report["runtimeSha256"]:
        raise ValueError("previous bundle runtime digest mismatch")
    return report, digest(data)


def bundle_compilers(bundle):
    _, identity = native_toolchain(build_environment())
    verify_bundle(bundle, identity)
    return bundle / "stage2/xtsc", bundle / "stage3/xtsc"


def previous_stage(bundle, identity):
    report, report_sha = verify_bundle(bundle, identity)
    binary = (bundle / "stage2/xtsc").read_bytes()
    sha = digest(binary)
    if sha != report["artifacts"]["stage2"]["xtsc"]:
        raise ValueError("previous stage2 compiler changed while being copied")
    return binary, {"kind": "stage2", "sha256": sha, "reportSha256": report_sha}, report["seed"], report.get("functionKeyword", "function")


def locked_seed(name, identity):
    entry = verify(name, check_tools=False)
    locked = entry["toolchain"]
    if any(identity[key] != locked[key] for key in ("os", "architecture", "clang")):
        raise ValueError(f"{name} native toolchain differs from its lock")
    binary = checked_path(entry["binary"]).read_bytes()
    if digest(binary) != entry["binarySha256"]:
        raise ValueError(f"{name} compiler changed while being copied")
    seed = {"name": name, "sha256": entry["binarySha256"], "sourceSha256": entry["sourceSha256"]}
    return binary, {"kind": "seed", "sha256": seed["sha256"]}, seed


def invoke(command, *, step, source, scratch, env, steps, expected=0):
    start = time.monotonic()
    result = subprocess.run(command, cwd=source, env=env, capture_output=True, timeout=240)
    elapsed = round(time.monotonic() - start, 6)
    steps.append({
        "step": step,
        "args": [str(arg).replace(str(scratch) + "/", "") for arg in command],
        "elapsedSeconds": elapsed,
        "exitCode": result.returncode,
        "stdoutSha256": digest(result.stdout),
        "stderrSha256": digest(result.stderr),
    })
    if result.returncode != expected or result.stderr:
        details = (result.stderr or result.stdout)[-3500:].decode(errors="replace")
        raise ValueError(f"{step} returned {result.returncode}: {details.strip()}")
    print(f"{step}: {elapsed:.3f}s", flush=True)
    return result.stdout


def check_output(output, source, success):
    report = json.loads(output)
    if report.get("version") != 1 or report.get("success") is not success:
        raise ValueError("unexpected compiler self-check result")
    for group in ("diagnostics", "hints", "calls"):
        for item in report.get(group, []):
            for key in ("path", "targetPath"):
                if key in item:
                    item[key] = "<sources>/" + Path(item[key]).relative_to(source).as_posix()
    return json_bytes(report)


def build_bundle(output, name, previous, *, source_root=ROOT):
    if output.exists() or output.is_symlink():
        raise ValueError(f"output directory already exists: {output}")
    env = build_environment()
    cc, identity = native_toolchain(env)
    if previous:
        initial, origin, seed, keyword = previous_stage(previous, identity)
    else:
        initial, origin, seed = locked_seed(name, identity)
        keyword = "function"
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".xts-self-host-", dir=output.parent) as temporary:
        scratch = Path(temporary).resolve()
        env["TMPDIR"] = str(scratch)
        bundle = scratch / "bundle"
        source = bundle / "sources"
        files = source_manifest(source_root, source)
        function_keyword = "fn" if INVALID_SOURCE in files else "function"
        invalid_source = INVALID_SOURCE if function_keyword == "fn" else LEGACY_INVALID_SOURCE
        if keyword == "fn" and function_keyword == "function":
            raise ValueError("to replay a pre-fn source snapshot, use the locked seed or a pre-fn stage2")
        (bundle / RESOURCE_MARKER).touch(exist_ok=False)
        bootstrap = scratch / "input/xtsc"
        atomic_write(bootstrap, initial, 0o755)
        entry = source / ENTRY
        steps = []

        def run(step, *command, expected=0, work=source):
            return invoke(command, step=step, source=work, scratch=scratch, env=env, steps=steps, expected=expected)

        # An older emitter can produce a working candidate with different C.
        # Start the parity comparison once both builds run the candidate's emitter.
        stage1 = bundle / "stage1/xtsc"
        stage1.parent.mkdir()
        producer = "previous stage2" if previous else "seed"
        stage1_input = source
        if keyword != function_keyword:
            stage1_input = stage1_legacy_sources(source, scratch / "stage1-input")
        run(f"{producer} builds stage1", bootstrap, stage1_input / ENTRY, "--cc", cc, "--release", "--no-cache", "-o", stage1,
            work=stage1_input)
        compiler = stage1

        raw_checks = []
        for stage in ("stage2", "stage3"):
            folder = bundle / stage
            folder.mkdir()
            binary = folder / "xtsc"
            run(f"build {stage}", compiler, entry, "--cc", cc, "--release", "--no-cache", "-o", binary)
            run(f"emit {stage} C", compiler, entry, "--emit=c", "--no-cache", "-o", folder / "driver.c")
            checked = run(f"check with {stage}", binary, entry, "--check", "--json")
            invalid = run(f"reject invalid source with {stage}", binary, invalid_source, "--check", "--json", expected=1)
            if json.loads(invalid)["diagnostics"][0]["code"] != "type_mismatch":
                raise ValueError(f"{stage} reported an unexpected diagnostic")
            raw_checks.append((checked, invalid))
            (folder / "check.json").write_bytes(check_output(checked, source, True))
            (folder / "invalid.check.json").write_bytes(check_output(invalid, source, False))
            printed = run(f"run std example with {stage}", binary, "run", "examples/main.xts", "--cc", cc, "--no-cache")
            if printed != b"sum=15\n":
                raise ValueError(f"{stage} printed an unexpected result: {printed!r}")
            if run(f"run slice example with {stage}", binary, "run", "examples/codegen.xts", "--cc", cc, "--no-cache", expected=42):
                raise ValueError(f"{stage} wrote unexpected output from the slice example")
            if run(f"run record composition example with {stage}", binary, "run", "examples/composition.xts", "--cc", cc, "--no-cache") != b"3\n":
                raise ValueError(f"{stage} wrote an unexpected result from the record composition example")
            compiler = binary

        if raw_checks[0] != raw_checks[1]:
            raise ValueError("stage2/stage3 raw check JSON differs")
        stage_artifacts = verify_pair(bundle)
        if files != source_manifest(source):
            raise ValueError("compiler sources or runtime changed during bootstrap")
        report = {
            "version": 1,
            "resourceLayout": 1,
            "functionKeyword": function_keyword,
            "input": origin,
            "seed": seed,
            "toolchain": identity,
            "sourceFiles": files,
            "sourceTreeSha256": digest(json_bytes(files)),
            "runtimeSha256": runtime_digest(files),
            "stage1Sha256": file_digest(stage1),
            "artifacts": stage_artifacts,
            "steps": steps,
        }
        (bundle / "report.json").write_bytes(json_bytes(report))
        if output.exists() or output.is_symlink():
            raise ValueError(f"output directory already exists: {output}")
        bundle.rename(output)
    print(f"Verified stage2/stage3 {stage_artifacts['stage2']['xtsc']}: {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--seed", default=DEFAULT_SEED, help="pinned Rust seed (default: %(default)s)")
    source.add_argument("--from-stage", type=Path, help="verified bundle whose stage2 rebuilds the compiler")
    parser.add_argument("--source-root", type=Path, default=ROOT, help="source snapshot to build (default: workspace)")
    parser.add_argument("--output", type=Path, required=True, help="fresh directory for the verified bundle")
    args = parser.parse_args()
    try:
        build_bundle(args.output.absolute(), args.seed, args.from_stage, source_root=args.source_root.resolve(strict=True))
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f"self-host: {error}\n")


if __name__ == "__main__":
    main()
