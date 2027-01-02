#!/usr/bin/env python3
"""Build and verify an XTS compiler bundle on macOS arm64 or Windows x64."""

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path

from bootstrap import ROOT, atomic_write, checked_path, digest, file_digest, goldens, verify


WINDOWS = os.name == "nt"
if WINDOWS:
    import windows_seed

LLVM_MINGW = "llvm-mingw-20261202-ucrt-x86_64"
LLVM_MINGW_SHA256 = "89853ceeae5863c9e69b13576d0da910b586aff5b250a3a4c2951cd71b497158"
EXE = "xtsc.exe" if WINDOWS else "xtsc"
DEFAULT_SEED = windows_seed.NAME if WINDOWS else "seed-v3-switch"
WORKSPACE_SEED = "workspace-rust"
ENTRY = "compiler/driver.xts"
RESOURCE_MARKER = "sources/.xtsc-bundle-resources-v1"
REQUIRED_ARTIFACTS = (EXE, "driver.c", "check.json", "invalid.check.json")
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
    if WINDOWS:
        for key in ("SystemRoot", "TEMP", "TMP", "PATHEXT"):
            if key in os.environ:
                env[key] = os.environ[key]
    return env


def native_toolchain(env, compiler=None):
    if (platform.system(), platform.machine()) not in (("Darwin", "arm64"), ("Windows", "AMD64")):
        raise ValueError("self-hosting supports macOS arm64 and Windows x64")
    cc = shutil.which(str(compiler or os.environ.get("XTSC_CC", "clang")), path=env["PATH"])
    if cc is None:
        raise ValueError("cannot locate Clang; set XTSC_CC to its path")
    cc = Path(cc).absolute()

    def probe(*command):
        result = subprocess.run(command, env=env, encoding="utf-8", capture_output=True, timeout=30)
        if result.returncode:
            raise ValueError(f"{command[0]} toolchain probe failed: {result.stderr.strip()}")
        return result.stdout.strip()

    if WINDOWS:
        target = probe(cc, "-print-target-triple")
        if not re.fullmatch(r"x86_64-.*-windows-gnu", target):
            raise ValueError(f"Windows requires LLVM-MinGW x64 (UCRT), got {target}; set XTSC_CC to clang.exe")
        linker = cc.with_name("ld.lld.exe")
        # Clang can print the on-disk spelling even when Python opened a path
        # with different case. Strip only this installation's bin directory.
        version = re.sub(re.escape(cc.parent.as_posix()), "<bin>", probe(cc, "--version"), flags=re.IGNORECASE)
        major = re.search(r"clang version (\d+)", version)
        real_clang = cc.with_name(f"clang-{major[1]}.exe") if major else cc
        return cc, {
            "os": "Windows", "architecture": "x86_64", "target": target,
            "clang": version, "clangSha256": file_digest(cc),
            "clangDriverSha256": file_digest(real_clang) if real_clang.is_file() else file_digest(cc),
            "linkerVersion": probe(linker, "--version"), "linkerSha256": file_digest(linker),
        }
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
    # Keep the example's relative dependency graph intact in portable bundles.
    for name in ("xts.json", "xts.lock"):
        paths.extend(path for path in (root / "examples/packages").rglob(name) if path.is_file())
    for host in ("examples/native-borrow/reader.c", "examples/native-return/host.c"):
        if (root / host).is_file():
            paths.append(root / host)
    return sorted({path.relative_to(root).as_posix() for path in paths})


def source_manifest(root, destination=None):
    files = {}
    for name in source_paths(root):
        path = root / name
        # Stage the host bindings as normal modules. A bundle already contains
        # the chosen sources and can be rebuilt without the workspace overlays.
        if WINDOWS and name.startswith(("compiler/", "stdlib/")):
            override = root / "bootstrap/windows" / (path.name if name.startswith("compiler/") else name)
            if override.is_file():
                path = override
        data = path.read_bytes()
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
    if not os.access(stage / EXE, os.X_OK):
        raise ValueError(f"{stage.name}/{EXE} is missing or not executable")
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


def bundled_clang(bundle):
    if WINDOWS and bundle:
        compiler = bundle / "toolchain/bin/clang.exe"
        if compiler.is_file():
            return compiler.absolute()
    return None


def bundle_compilers(bundle):
    _, identity = native_toolchain(build_environment(), bundled_clang(bundle))
    verify_bundle(bundle, identity)
    return bundle / "stage2" / EXE, bundle / "stage3" / EXE


def previous_stage(bundle, identity):
    report, report_sha = verify_bundle(bundle, identity)
    binary = (bundle / "stage2" / EXE).read_bytes()
    sha = digest(binary)
    if sha != report["artifacts"]["stage2"][EXE]:
        raise ValueError("previous stage2 compiler changed while being copied")
    return binary, {"kind": "stage2", "sha256": sha, "reportSha256": report_sha}, report["seed"], report.get("functionKeyword", "function")


def workspace_seed():
    # Explicit development path. Never fall back to Cargo on a failed lock.
    command = ["cargo", "build", "--locked", "--offline", "--bin", "xtsc", "--message-format=json"]
    result = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE, check=True, timeout=240)
    artifacts = [json.loads(line) for line in result.stdout.splitlines()]
    compiler = next(Path(item["executable"]) for item in artifacts if item.get("executable"))
    binary = compiler.read_bytes()
    inputs = [ROOT / "Cargo.toml", ROOT / "Cargo.lock"]
    for folder in ("src", "stdlib"):
        inputs.extend(path for path in (ROOT / folder).rglob("*") if path.is_file())
    files = {path.relative_to(ROOT).as_posix(): file_digest(path) for path in inputs}
    seed = {"name": WORKSPACE_SEED, "sha256": digest(binary), "sourceSha256": digest(json_bytes(files))}
    return binary, {"kind": "workspace-rust", "sha256": seed["sha256"]}, seed


def locked_seed(name, identity, *, entry=None):
    if entry is None:
        entry = verify(name, check_tools=False)
    locked = entry["toolchain"]
    if WINDOWS:
        if locked["os"] != "Windows" or identity != entry["llvmMingw"]["native"]:
            raise ValueError(f"{name} native toolchain differs from its lock")
    # A host upgrade can replay the unchanged seed with an explicitly
    # pinned native toolchain. The seed build identity remains unchanged.
    elif (any(identity[key] != locked[key] for key in ("os", "architecture", "clang"))
          and identity not in entry.get("additionalNativeToolchains", ())):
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
        "args": [str(arg).replace(str(scratch) + os.sep, "") for arg in command],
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


def unpack_llvm_mingw(archive, bundle):
    if not WINDOWS:
        raise ValueError("--llvm-mingw is only supported on Windows x64")
    if file_digest(archive) != LLVM_MINGW_SHA256:
        raise ValueError(f"expected the official {LLVM_MINGW}.zip with SHA-256 {LLVM_MINGW_SHA256}")
    with zipfile.ZipFile(archive) as package:
        package.extractall(bundle)
    (bundle / LLVM_MINGW).rename(bundle / "toolchain")
    compiler = bundled_clang(bundle)
    if compiler is None:
        raise ValueError("LLVM-MinGW archive is missing bin/clang.exe")
    return compiler


def build_bundle(output, name, previous, *, source_root=ROOT, llvm_mingw=None):
    if output.exists() or output.is_symlink():
        raise ValueError(f"output directory already exists: {output}")
    env = build_environment()
    pinned = None
    if WINDOWS and not previous and name != WORKSPACE_SEED:
        pinned = verify(name, check_tools=False)
        if (pinned["toolchain"]["os"] != "Windows"
                or pinned["llvmMingw"]["archiveSha256"] != LLVM_MINGW_SHA256
                or pinned["llvmMingw"]["archive"] != LLVM_MINGW + ".zip"):
            raise ValueError(f"{name} does not pin the required Windows x64 toolchain")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".xts-self-host-", dir=output.parent) as temporary:
        scratch = Path(temporary).resolve()
        env["TMPDIR"] = str(scratch)
        bundle = scratch / "bundle"
        if llvm_mingw:
            compiler = unpack_llvm_mingw(llvm_mingw, bundle)
        elif pinned:
            compiler = windows_seed.installed_clang(pinned, env)
        else:
            compiler = bundled_clang(previous)
        cc, identity = native_toolchain(env, compiler)
        if previous:
            initial, origin, seed, keyword = previous_stage(previous, identity)
        elif WINDOWS and name == WORKSPACE_SEED:
            initial, origin, seed = workspace_seed()
            keyword = "fn"
        else:
            initial, origin, seed = locked_seed(name, identity, entry=pinned)
            keyword = "fn" if WINDOWS else "function"
        source = bundle / "sources"
        files = source_manifest(source_root, source)
        function_keyword = "fn" if INVALID_SOURCE in files else "function"
        invalid_source = INVALID_SOURCE if function_keyword == "fn" else LEGACY_INVALID_SOURCE
        if keyword == "fn" and function_keyword == "function":
            raise ValueError("to replay a pre-fn source snapshot, use the locked seed or a pre-fn stage2")
        (bundle / RESOURCE_MARKER).touch(exist_ok=False)
        bootstrap = scratch / "input" / EXE
        atomic_write(bootstrap, initial, 0o755)
        if pinned:
            goldens(name, entry=pinned, executable=bootstrap)
        entry = source / ENTRY
        steps = []

        def run(step, *command, expected=0, work=source):
            return invoke(command, step=step, source=work, scratch=scratch, env=env, steps=steps, expected=expected)

        # An older emitter can produce a working candidate with different C.
        # Start the parity comparison once both builds run the candidate's emitter.
        stage1 = bundle / "stage1" / EXE
        stage1.parent.mkdir()
        producer = "previous stage2" if previous else "seed"
        stage1_input = source
        if keyword != function_keyword:
            stage1_input = stage1_legacy_sources(source, scratch / "stage1-input")
        host = source / "src/runtime/windows_host.c"
        links = ("--link", host) if WINDOWS else ()
        if WINDOWS and not previous:
            # The Rust bootstrap CLI emits self-contained C but lacks --link.
            first_c = scratch / "stage1.c"
            run("seed emits stage1 C", bootstrap, entry, "--emit=c", "--no-cache", "-o", first_c)
            run("link stage1", cc, "-std=c11", "-D_WIN32_WINNT=0x0A00", "-O1", "-ffp-contract=off", "-Wno-parentheses-equality",
                first_c, host, "-static", "-lbcrypt", "-Wl,--no-insert-timestamp,--stack,16777216", "-o", stage1)
        else:
            run(f"{producer} builds stage1", bootstrap, stage1_input / ENTRY, "--cc", cc, "--release",
                "--no-cache", *links, "-o", stage1, work=stage1_input)
        compiler = stage1

        raw_checks = []
        for stage in ("stage2", "stage3"):
            folder = bundle / stage
            folder.mkdir()
            binary = folder / EXE
            run(f"build {stage}", compiler, entry, "--cc", cc, "--release", "--no-cache", *links, "-o", binary)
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
        if pinned:
            report["recovery"] = {
                "sourceTreeSha256": pinned["sourceTreeSha256"],
                "goldens": pinned["goldens"],
                "llvmMingwSha256": pinned["llvmMingw"]["archiveSha256"],
                "toolchainTreeSha256": pinned["llvmMingw"]["treeSha256"],
                "toolchainInput": "archive" if llvm_mingw else "directory",
            }
        (bundle / "report.json").write_bytes(json_bytes(report))
        if output.exists() or output.is_symlink():
            raise ValueError(f"output directory already exists: {output}")
        bundle.rename(output)
    print(f"Verified stage2/stage3 {stage_artifacts['stage2'][EXE]}: {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--seed", default=DEFAULT_SEED, help="Rust seed (default: %(default)s)")
    source.add_argument("--from-stage", type=Path, help="verified bundle whose stage2 rebuilds the compiler")
    parser.add_argument("--source-root", type=Path, default=ROOT, help="source snapshot to build (default: workspace)")
    parser.add_argument("--llvm-mingw", type=Path, help=f"include the verified {LLVM_MINGW}.zip in a portable Windows bundle")
    parser.add_argument("--output", type=Path, required=True, help="fresh directory for the verified bundle")
    args = parser.parse_args()
    try:
        build_bundle(args.output.absolute(), args.seed, args.from_stage, source_root=args.source_root.resolve(strict=True),
                     llvm_mingw=args.llvm_mingw)
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f"self-host: {error}\n")


if __name__ == "__main__":
    main()
