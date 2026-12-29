#!/usr/bin/env python3
"""Verify a local self-hosted release candidate and its fixed-seed recovery bundle."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from bootstrap import ROOT, atomic_write, digest, file_digest
from self_host import (
    DEFAULT_SEED, HEADERS, REQUIRED_ARTIFACTS, RESOURCE_MARKER, build_environment,
    json_bytes, locked_seed, native_toolchain, source_manifest, verify_bundle,
)

if not __debug__:
    raise SystemExit("verify_candidate.py requires assertions; do not run Python with -O")


BUNDLE_SUITES = (
    "abi",
    "classes",
    "collect",
    "determinism",
    "driver",
    "format",
    "fs",
    "functions",
    "interface",
    "io",
    "ipv6",
    "json",
    "net",
    "nullable",
    "process",
    "std",
    "switch",
    "time",
    "udp",
    "udp_ipv6",
)
COMPILER_SUITES = ("binder", "codegen", "lexer", "loader", "parser", "typecheck")

QUICK_SUITES = frozenset({
    "bundle_resources",
    "stage2_lexer",
    "stage2_parser",
    "stage2_binder",
    "stage2_loader",
    "stage2_typecheck",
    "std",
    "editor",
})


def bundle_suites(bundle):
    suites = BUNDLE_SUITES
    if (bundle / "sources/examples/borrowed-request.xts").is_file():
        suites = (*suites, "borrowed_records")
    if (bundle / "sources/examples/callable-records.xts").is_file():
        suites = (*suites, "callable_records")
    if (bundle / "sources/examples/generic-results.xts").is_file():
        suites = (*suites, "generics")
    typed_pipeline = bundle / "sources/examples/http-typed-pipeline.xts"
    if typed_pipeline.is_file():
        suites = (*suites, "generic_functions")
        if '"/guarded-count"' in typed_pipeline.read_text(encoding="utf-8"):
            suites = (*suites, "http_request_pipeline")
    if (bundle / "sources/examples/if-initializer.xts").is_file():
        suites = (*suites, "if_initializer")
    if (bundle / "sources/compiler/init.xts").is_file():
        suites = (*suites, "init")
    if (bundle / "sources/stdlib/os.xts").is_file():
        suites = (*suites, "async")
        if (bundle / "sources/examples/net-async-loopback.xts").is_file():
            suites = (*suites, "async_tcp")
        if (bundle / "sources/examples/net-async-connect.xts").is_file():
            suites = (*suites, "async_connect")
        if (bundle / "sources/examples/net-async-server.xts").is_file():
            suites = (*suites, "async_server")
        if (bundle / "sources/examples/http-health-server.xts").is_file():
            suites = (*suites, "http_health")
        if (bundle / "sources/examples/http-kv-server.xts").is_file():
            suites = (*suites, "http_kv")
        if (bundle / "sources/examples/http-kv-snapshot.xts").is_file():
            suites = (*suites, "http_kv_snapshot")
        if (bundle / "sources/examples/http-router-server.xts").is_file():
            suites = (*suites, "http_router")
        if (bundle / "sources/examples/http-jwt-server.xts").is_file():
            suites = (*suites, "jwt")
        if (bundle / "sources/src/runtime/http_fetch.c").is_file():
            suites = (*suites, "http_fetch")
    if (bundle / "sources/stdlib/strings.xts").is_file():
        suites = (*suites, "strings")
    if (bundle / "sources/src/runtime/gc.c").is_file():
        suites = (*suites, "gc")
    if (bundle / "sources/src/runtime/task_scheduler.c").is_file():
        suites = (*suites, "task_scheduler")
    if (bundle / "sources/examples/task-spawn.xts").is_file():
        suites = (*suites, "task_spawn")
    if (bundle / "sources/examples/v-object.xts").is_file():
        suites = (*suites, "v_object")
    if (bundle / "sources/examples/http-alloc-server.xts").is_file():
        suites = (*suites, "http_soak")
    if (bundle / "sources/stdlib/bytes.xts").is_file():
        suites = (*suites, "bytes", "path", "collection_order", "check_server", "standard_registry")
    fs = bundle / "sources/stdlib/fs.xts"
    if fs.is_file() and "export type DirectoryResult" in fs.read_text(encoding="utf-8"):
        suites = (*suites, "os_context", "fs_paths", "fs_directory", "fs_text", "fs_bytes")
    if (bundle / "sources/examples/fs-stat.xts").is_file():
        suites = (*suites, "fs_stat")
    if (bundle / "sources/examples/task-io.xts").is_file():
        suites = (*suites, "fs_stream", "task_io")
    if (bundle / "sources/examples/file.xts").is_file():
        suites = (*suites, "file_lifetime")
    if (bundle / "sources/stdlib/prof.xts").is_file():
        suites = (*suites, "prof")
    if (bundle / "sources/examples/string-return.xts").is_file():
        suites = (*suites, "string_return")
    if (bundle / "sources/examples/scoped-collections.xts").is_file():
        suites = (*suites, "scoped_storage")
    if (bundle / "sources/examples/buffer-return.xts").is_file():
        suites = (*suites, "buffer_return")
    if (bundle / "sources/examples/record-return.xts").is_file():
        suites = (*suites, "record_return")
    if (bundle / "sources/examples/local-closure.xts").is_file():
        suites = (*suites, "local_closure")
    if (bundle / "sources/examples/borrowed-callback.xts").is_file():
        suites = (*suites, "callback_borrow")
    if (bundle / "sources/examples/callback-return.xts").is_file():
        suites = (*suites, "callback_return")
    if (bundle / "sources/examples/async-lifetime.xts").is_file():
        suites = (*suites, "async_lifetime")
    if (bundle / "sources/examples/explain-alloc.xts").is_file():
        suites = (*suites, "explain_alloc")
    if (bundle / "sources/examples/string-borrow.xts").is_file():
        suites = (*suites, "string_borrow")
    if (bundle / "sources/examples/no-gc.xts").is_file():
        suites = (*suites, "no_gc")
    if (bundle / "sources/examples/nogc-contract.xts").is_file():
        suites = (*suites, "nogc_contract")
    if (bundle / "sources/examples/nogc-inference.xts").is_file():
        suites = (*suites, "nogc_inference")
    if (bundle / "sources/examples/http-numbers.xts").is_file():
        suites = (*suites, "http_fields")
    if (bundle / "sources/examples/http-stream-server.xts").is_file():
        suites = (*suites, "http_stream")
    if (bundle / "sources/examples/byte-set.xts").is_file():
        suites = (*suites, "byte_set")
    if (bundle / "sources/examples/no-alloc.xts").is_file():
        suites = (*suites, "no_alloc")
    return suites


def snapshot_bundle(source, destination):
    source_manifest(source / "sources", destination / "sources")
    for name in ("report.json", RESOURCE_MARKER, "stage1/xtsc"):
        path = destination / name
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / name, path)
    for stage in ("stage2", "stage3"):
        (destination / stage).mkdir()
        for name in REQUIRED_ARTIFACTS + HEADERS:
            path = source / stage / name
            if name in REQUIRED_ARTIFACTS or path.exists():
                shutil.copy2(path, destination / stage / name)


def verify_build_history(report, role, first_step):
    expected = [(first_step, 0, "--no-cache")]
    if first_step == "seed emits stage1 C":
        expected.append(("link stage1", 0, "-static"))
    for stage in ("stage2", "stage3"):
        expected.extend([
            (f"build {stage}", 0, "--no-cache"),
            (f"emit {stage} C", 0, "--no-cache"),
            (f"check with {stage}", 0, "--json"),
            (f"reject invalid source with {stage}", 1, "--json"),
            (f"run std example with {stage}", 0, "--no-cache"),
            (f"run slice example with {stage}", 42, "--no-cache"),
            (f"run record composition example with {stage}", 0, "--no-cache"),
        ])
    history = report["steps"]
    if len(history) != len(expected):
        raise ValueError(f"{role} bootstrap history has {len(history)} steps, expected {len(expected)}")
    for step, (name, status, flag) in zip(history, expected):
        if (step["step"] != name or step["exitCode"] != status or flag not in step["args"] or
                step["stderrSha256"] != digest(b"")):
            raise ValueError(f"{role} bootstrap history has an invalid step for {name}")


def verify_lineage(bundles, identity, seed_origin, seed):
    reports = {}
    hashes = {}
    for role, bundle in bundles.items():
        report, hashes[role] = verify_bundle(bundle, identity)
        if report.get("resourceLayout") != 1 or report.get("seed") != seed:
            raise ValueError(f"{role} does not identify the current resource layout and locked seed")
        stage1 = bundle / "stage1/xtsc"
        if not os.access(stage1, os.X_OK):
            raise ValueError(f"{role} stage1 is not executable")
        if file_digest(stage1) != report["stage1Sha256"]:
            raise ValueError(f"{role} stage1 digest mismatch")
        reports[role] = report

    previous = reports["previous"]
    candidate = reports["candidate"]
    recovery = reports["recovery"]
    expected = {
        "kind": "stage2", "reportSha256": hashes["previous"],
        "sha256": previous["artifacts"]["stage2"]["xtsc"],
    }
    if candidate.get("input") != expected:
        raise ValueError("candidate does not identify the supplied previous stage2 and report")
    if recovery.get("input") != seed_origin:
        raise ValueError("recovery does not identify the locked seed as its input")
    verify_build_history(candidate, "candidate", "previous stage2 builds stage1")
    verify_build_history(recovery, "recovery", "seed builds stage1")
    for key in ("sourceFiles", "sourceTreeSha256", "runtimeSha256", "artifacts"):
        if candidate[key] != recovery[key]:
            raise ValueError(f"candidate/recovery mismatch in {key}")
    return candidate, hashes


def snapshot_suite(workspace, candidate, reference, seed_binary):
    source_manifest(candidate / "sources", workspace)
    scripts = workspace / "bootstrap"
    suites = bundle_suites(candidate)
    names = ("bootstrap", "self_host", *(f"verify_{name}" for name in suites + COMPILER_SUITES),
             "verify_bundle_resources", "verify_json_parse")
    if "check_server" in suites:
        names = (*names, "benchmark")
    if "fs_stat" in suites:
        names = (*names, "test_standard_library")
        overlays = scripts / "windows/stdlib"
        overlays.mkdir(parents=True, exist_ok=True)
        for module in ("fs.xts", "os.xts"):
            shutil.copy2(ROOT / "bootstrap/windows/stdlib" / module, overlays)
    for name in names:
        shutil.copy2(ROOT / "bootstrap" / f"{name}.py", scripts)
    if any(name in suites for name in ("async_tcp", "async_server", "async_connect")):
        shutil.copy2(ROOT / "bootstrap/async_tcp_test.py", scripts)
    if "async_tcp" in suites:
        shutil.copy2(ROOT / "bootstrap/async_tcp_backpressure_probe.c", scripts)
    if "async_connect" in suites:
        shutil.copy2(ROOT / "bootstrap/async_connect_probe.c", scripts)
    if "task_scheduler" in suites:
        shutil.copy2(ROOT / "bootstrap/task_scheduler_probe.c", scripts)
    editor = workspace / "editors/vscode"
    shutil.copytree(ROOT / "editors/vscode", editor, ignore=shutil.ignore_patterns("node_modules", ".DS_Store"))
    seed = scripts / "seeds" / DEFAULT_SEED / "xtsc"
    atomic_write(seed, seed_binary, 0o755)
    snapshot = workspace / "reference/xtsc"
    snapshot.parent.mkdir()
    shutil.copy2(reference, snapshot)
    if not os.access(snapshot, os.X_OK):
        raise ValueError("Rust reference is not executable")
    tools = (seed, *scripts.glob("*.py"), *scripts.glob("*.c"), *scripts.rglob("*.xts"),
             *(path for path in editor.rglob("*") if path.is_file()))
    hashes = {path.relative_to(workspace).as_posix(): file_digest(path) for path in sorted(tools)}
    return snapshot, hashes


def suite_commands(workspace, bundle, reference, cc, node):
    def script(name, *arguments):
        return [sys.executable, "-B", workspace / "bootstrap" / f"verify_{name}.py", *arguments]

    yield "bundle_resources", script("bundle_resources", bundle, "--cc", cc)
    for name in bundle_suites(bundle):
        arguments = ["--bundle", bundle]
        if name in ("fs", "io", "process", "switch"):
            arguments.extend(("--reference", reference))
        if name == "http_soak":
            arguments.extend(("--requests", "10000", "--work-dir", workspace.parent))
        if name == "v_object":
            arguments.extend(("--node", node))
        yield name, script(name, *arguments)
    if (workspace / "bootstrap/test_standard_library.py").is_file():
        yield "standard_library", [sys.executable, "-B", workspace / "bootstrap/test_standard_library.py"]
    for stage in ("stage2", "stage3"):
        compiler = bundle / stage / "xtsc"
        for name in COMPILER_SUITES:
            arguments = ["--compiler", compiler]
            if name == "codegen":
                arguments.extend(("--self-host", "--reference", reference))
            elif name == "lexer":
                arguments.extend(("--reference", reference, "--output", workspace.parent / f"{stage}-lexer.json"))
            elif name == "typecheck":
                arguments = ["--bootstrap", compiler, "--reference", reference]
            yield f"{stage}_{name}", script(name, *arguments)
    tests = sorted((workspace / "editors/vscode/test").glob("*.test.js"))
    required = {"self-host-check.test.js", "self-host-completion.test.js"}
    if not required.issubset(path.name for path in tests):
        raise ValueError("missing the self-hosted VS Code check or completion tests")
    yield "editor", [node, "--test", "--test-reporter=tap", *tests]


def run_suite(name, command, workspace, env):
    start = time.monotonic()
    try:
        result = subprocess.run(command, cwd=workspace, env=env, capture_output=True, timeout=360)
        exit_code, stdout, stderr = result.returncode, result.stdout, result.stderr
        error = None
    except subprocess.TimeoutExpired as timeout:
        exit_code, stdout, stderr = None, timeout.stdout or b"", timeout.stderr or b""
        error = "suite exceeded 360 seconds"
    except OSError as failure:
        exit_code, stdout, stderr = None, b"", b""
        error = str(failure)
    if name == "editor" and exit_code == 0:
        counts = dict(re.findall(rb"^# (tests|pass|fail|cancelled|skipped|todo) (\d+)\s*$", stdout, re.M))
        total = counts.get(b"tests")
        if (not total or int(total) == 0 or counts.get(b"pass") != total or
                any(counts.get(key) != b"0" for key in (b"fail", b"cancelled", b"skipped", b"todo"))):
            error = "editor test run did not report all tests passing without skips"
    seconds = round(time.monotonic() - start, 3)
    success = exit_code == 0 and error is None
    print(f"{name}: {'passed' if success else 'failed'} ({seconds:.3f}s)", flush=True)
    return {
        "name": name, "success": success, "exitCode": exit_code, "elapsedSeconds": seconds,
        "error": error, "stdout": stdout.decode(errors="replace"), "stderr": stderr.decode(errors="replace"),
    }


def select_commands(commands, quick):
    if not quick:
        return commands
    selected = [(name, command) for name, command in commands if name in QUICK_SUITES]
    missing = sorted(QUICK_SUITES - {name for name, _ in selected})
    if missing:
        raise ValueError(f"quick gate is missing suites: {', '.join(missing)}")
    return selected


def run_suites(commands, workspace, env, jobs):
    start = time.monotonic()
    if jobs == 1:
        results = [run_suite(name, command, workspace, env) for name, command in commands]
    else:
        with ThreadPoolExecutor(max_workers=jobs) as executor:
            futures = [executor.submit(run_suite, name, command, workspace, env) for name, command in commands]
            by_name = {}
            for future in futures:
                result = future.result()
                by_name[result["name"]] = result
        results = [by_name[name] for name, _ in commands]
    return results, round(time.monotonic() - start, 3)


def verify_candidate(previous, candidate, recovery, reference, quick=False, jobs=4):
    verifier = Path(__file__)
    verifier_sha = file_digest(verifier)
    env = build_environment()
    env.pop("PYTHONOPTIMIZE", None)
    node = shutil.which("node", path=env["PATH"])
    if node is None:
        raise ValueError("node is required to verify editor protocols")
    node = Path(node).absolute()
    cc, identity = native_toolchain(env)
    seed_binary, seed_origin, seed = locked_seed(DEFAULT_SEED, identity)

    # Suites only need system programs plus the explicitly selected Clang and Node.
    env.update(PATH="/usr/bin:/bin:/usr/sbin:/sbin", XTSC_CC=str(cc), PYTHONUTF8="1")
    if any(shutil.which(tool, path=env["PATH"]) for tool in ("cargo", "rustc")):
        raise ValueError("candidate validation requires a system PATH without cargo or rustc")

    with tempfile.TemporaryDirectory(prefix="xts-candidate-") as temporary:
        directory = Path(temporary).resolve()
        env["TMPDIR"] = str(directory)
        workspace = directory / "suite"
        bundles = {}
        for role, source in (("previous", previous), ("candidate", candidate), ("recovery", recovery)):
            bundles[role] = directory / role
            snapshot_bundle(source, bundles[role])
        report, hashes = verify_lineage(bundles, identity, seed_origin, seed)
        reference, suite_hashes = snapshot_suite(workspace, bundles["candidate"], reference, seed_binary)
        reference_sha = file_digest(reference)
        node_version = subprocess.run([node, "--version"], env=env, capture_output=True, check=True, timeout=10)
        env["XTSC_TEST_BUNDLE"] = str(bundles["candidate"])
        env["XTSC_TEST_CHECK_SERVER"] = str(reference)
        commands = list(suite_commands(workspace, bundles["candidate"], reference, cc, node))
        results, wall_seconds = run_suites(select_commands(commands, quick), workspace, env, jobs)
        if native_toolchain(env, str(cc))[1] != identity:
            raise ValueError("native toolchain changed during candidate validation")
        if verify_lineage(bundles, identity, seed_origin, seed)[1] != hashes:
            raise ValueError("bundle inputs changed during candidate validation")
        if source_manifest(workspace) != report["sourceFiles"]:
            raise ValueError("frozen suite source changed during candidate validation")
        if file_digest(reference) != reference_sha or any(
            file_digest(workspace / name) != sha for name, sha in suite_hashes.items()
        ):
            raise ValueError("suite files changed during candidate validation")
        if file_digest(verifier) != verifier_sha:
            raise ValueError("candidate verifier changed during validation")
    return {
        "version": 1, "scope": "local macOS arm64 candidate validation",
        "success": all(result["success"] for result in results),
        "verificationScriptSha256": verifier_sha, "bundleReportSha256": hashes,
        "sourceTreeSha256": report["sourceTreeSha256"], "runtimeSha256": report["runtimeSha256"],
        "artifacts": report["artifacts"], "toolchain": identity, "seed": seed,
        "referenceSha256": reference_sha, "suiteFileSha256": suite_hashes,
        "pythonVersion": sys.version.split()[0], "nodeVersion": node_version.stdout.decode().strip(),
        "mode": "quick" if quick else "full", "jobs": jobs, "wallSeconds": wall_seconds,
        "results": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("previous", "candidate", "recovery", "reference", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--quick", action="store_true",
                        help="run the inner gate: stage2 front end, typecheck, std smoke and editor protocol")
    parser.add_argument("--jobs", type=int, default=4, help="independent suites run in parallel (1 for serial)")
    args = parser.parse_args()
    try:
        if args.jobs < 1:
            raise ValueError("--jobs must be at least 1")
        if args.output.exists() or args.output.is_symlink():
            raise ValueError(f"output already exists: {args.output}")
        paths = (path.resolve(strict=True) for path in (args.previous, args.candidate, args.recovery, args.reference))
        result = verify_candidate(*paths, quick=args.quick, jobs=args.jobs)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".xts-candidate-report-", dir=args.output.parent) as temporary:
            report = Path(temporary) / "report.json"
            report.write_bytes(json_bytes(result))
            os.link(report, args.output)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"verify-candidate: {error}\n")
    print(f"Saved {args.output}")
    return 0 if result["success"] else 1


if __name__ == "__main__":
    sys.exit(main())
