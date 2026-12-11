#!/usr/bin/env python3
"""Measure Rust seed rebuilds or native builds with a verified XTS bundle."""
import argparse
import hashlib
import json
import math
import platform
import os
import shutil
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

from bootstrap import BOOTSTRAP, ROOT, atomic_write, checked_path, extract_source, file_digest, macho_without_link_identity, normalize_binary, run, verify
from self_host import ENTRY, build_environment, native_toolchain, verify_bundle


def summary(samples):
    values = sorted(samples)
    return {
        "samplesMs": samples,
        "count": len(values),
        "p50Ms": statistics.median(values),
        "p95Ms": values[math.ceil(len(values) * 0.95) - 1],
        "maxMs": values[-1],
    }


def timed_run(command, cwd=None, env=None):
    started = time.perf_counter_ns()
    result = run(command, cwd=cwd, env=env)
    elapsed = (time.perf_counter_ns() - started) / 1_000_000
    return elapsed, result


def measured(command, cwd=None, env=None, require_cache_hit=False):
    elapsed, result = timed_run(command, cwd=cwd, env=env)
    if require_cache_hit and "(cached)" not in result.stdout:
        raise ValueError("hot-cache workload did not hit the cache")
    return elapsed


def benchmark_cache(executable, entry, directory, samples):
    source_root = directory / "cache-source"
    extract_source(entry, source_root)
    source = source_root / "examples/main.xts"
    if not source.is_file():
        source = source.with_suffix(".tsr")
    artifact = directory / "small"
    cache = directory / "cache"
    # These inputs intentionally disable caching in the driver. The cache workload
    # has no custom link inputs, so remove only these overrides in child processes.
    environment = dict(os.environ)
    overrides = ("LIBRARY_PATH", "COMPILER_PATH", "CCC_OVERRIDE_OPTIONS")
    for name in overrides:
        environment.pop(name, None)
    cold = [str(executable), str(source), "--release", "--no-cache", "-o", str(artifact)]
    hot = [str(executable), str(source), "--release", "--cache-dir", str(cache), "-o", str(artifact)]
    measured(hot, env=environment)
    return {
        "singleFileCold": summary([measured(cold, env=environment) for _ in range(samples)]),
        "singleFileHotCache": summary([measured(hot, env=environment, require_cache_hit=True) for _ in range(samples)]),
    }


def project(directory, lines, *, use_std, keyword="function"):
    directory.mkdir()
    modules = 50
    per_module = lines // modules
    root = ['import * as std from "std";'] if use_std else []
    for index in range(modules):
        name = f"module_{index:03}"
        root.append(f'import {{ {name} }} from "./{name}.xts";')
        body = [f"export {keyword} {name}(): u32 {{", "  let total: u32 = 0;"]
        body.extend("  total = total + 1;" for _ in range(per_module - 4))
        body.extend(["  return total;", "}"])
        (directory / f"{name}.xts").write_text("\n".join(body) + "\n")
    root.append(f"{keyword} main(): i32 {{")
    print_function = "std.print" if use_std else "printU32"
    root.extend(f"  {print_function}(module_{index:03}());" for index in range(modules))
    root.extend(["  return 0;", "}"])
    entry = directory / "main.xts"
    entry.write_text("\n".join(root) + "\n")
    return entry


def benchmark(entry, samples, include_rust, report_path):
    executable = checked_path(entry["binary"])
    report = {"seedSha256": entry["binarySha256"], "toolchain": entry["toolchain"], "osVersion": platform.platform(), "generatorSha256": file_digest(Path(__file__)), "workloads": {}}
    workloads = report["workloads"]
    def checkpoint():
        atomic_write(report_path, (json.dumps(report, indent=2) + "\n").encode())
    with tempfile.TemporaryDirectory(prefix="xtsc-baseline-") as temporary:
        directory = Path(temporary)
        if include_rust:
            source = directory / "rust-source"
            source.mkdir()
            extract_source(entry, source)
            clean = []
            incremental = []
            for index in range(samples):
                target = directory / f"rust-target-{index}"
                command = entry["buildArgs"] + ["--target-dir", str(target)]
                environment = dict(os.environ, **entry.get("buildEnvironment", {}))
                clean.append(measured(command, source, environment))
                binary = target / "release/xtsc"
                normalize_binary(binary)
                if file_digest(binary) != entry["binarySha256"]:
                    raise ValueError("clean seed rebuild differs from pinned binary")
                # Change a compiler implementation file in the isolated source copy.
                path = source / "src/lexer.rs"
                original = path.read_bytes()
                path.write_bytes(original + f"\n// incremental benchmark {index}\n".encode())
                incremental.append(measured(command, source, environment))
                path.write_bytes(original)
                # Keep disk usage bounded without touching the workspace target.
                shutil.rmtree(target)
                workloads["rustCleanRelease"] = summary(clean)
                workloads["rustIncrementalRelease"] = summary(incremental)
                checkpoint()
                print(f"Rust rebuild sample {index + 1}/{samples}", flush=True)
            workloads["rustCleanRelease"] = summary(clean)
            workloads["rustIncrementalRelease"] = summary(incremental)
        use_std = "stdlib/std.xts" in entry.get("sourceFiles", {})
        for lines in (10000, 100000):
            source = project(directory / f"project-{lines}", lines, use_std=use_std)
            artifact = directory / f"program-{lines}"
            check = [str(executable), str(source), "--check"]
            build = [str(executable), str(source), "--release", "--no-cache", "-o", str(artifact)]
            measured(check)
            measured(build)
            expected_output = str(lines // 50 - 4) * 50
            if run([str(artifact)]).stdout != expected_output:
                raise ValueError("compiled workload output differs from the generator")
            checks, builds = [], []
            for index in range(samples):
                checks.append(measured(check))
                builds.append(measured(build))
                if run([str(artifact)]).stdout != expected_output:
                    raise ValueError("compiled workload output differs from the generator")
                workloads[f"check{lines}"] = summary(checks)
                workloads[f"build{lines}"] = summary(builds)
                checkpoint()
                print(f"{lines}-line sample {index + 1}/{samples}", flush=True)
            workloads[f"check{lines}"] = summary(checks)
            workloads[f"build{lines}"] = summary(builds)
            workloads[f"build{lines}"]["artifactBytes"] = artifact.stat().st_size
            workloads[f"check{lines}"]["sourceLines"] = sum(len(path.read_text().splitlines()) for path in source.parent.glob("*.xts"))
            workloads[f"check{lines}"]["sourceTreeSha256"] = hashlib.sha256(b"".join(path.read_bytes() for path in sorted(source.parent.glob("*.xts")))).hexdigest()
            checkpoint()
        workloads.update(benchmark_cache(executable, entry, directory, samples))
        report["cacheEnvironmentOverrides"] = {name: None for name in ("LIBRARY_PATH", "COMPILER_PATH", "CCC_OVERRIDE_OPTIONS")}
    return report


def native_workload(command, check, program, expected_output, directory, samples, cwd, env):
    artifact = Path(program[0])
    reference = None

    def build(mode, cache=None):
        flags = ["--no-cache"] if cache is None else ["--cache-dir", str(cache)]
        elapsed, result = timed_run([*command, *flags, "--verbose"], cwd, env)
        expected_trace = [] if cache is None else [f"xtsc: C/ABI cache {mode}", f"xtsc: object cache {mode}"]
        if result.stderr.splitlines() != expected_trace:
            raise ValueError(f"expected {mode} for {artifact}: {result.stderr.strip()}")
        if reference is not None and artifact.read_bytes() != reference:
            raise ValueError(f"{mode} build changed {artifact}")
        return elapsed

    measured(check, cwd, env)
    build("disabled")
    reference = artifact.read_bytes()
    hot = directory / "warm-cache"
    build("miss", hot)
    checks, uncached, cold, warm = [], [], [], []
    for _ in range(samples):
        checks.append(measured(check, cwd, env))
        uncached.append(build("disabled"))
        with tempfile.TemporaryDirectory(prefix="cold-cache-", dir=directory) as cache:
            cold.append(build("miss", cache))
        warm.append(build("hit", hot))
    if run(program, cwd=cwd, env=env).stdout != expected_output:
        raise ValueError(f"unexpected output from {artifact}")
    return {
        "check": summary(checks),
        "buildNoCache": summary(uncached),
        "buildColdCache": summary(cold),
        "buildWarmCache": summary(warm),
        "artifactBytes": len(reference),
        "artifactSha256": hashlib.sha256(reference).hexdigest(),
    }


def benchmark_module_cache(bundles, cc, directory, env, samples, profiles, keywords):
    sources = {keyword: project(directory / f"project-{keyword}", 10000, use_std=True, keyword=keyword)
               for keyword in set(keywords.values())}
    entry_texts = {source: source.read_text() for source in sources.values()}
    modules = {keyword: source.with_name("module_000.xts") for keyword, source in sources.items()}
    bodies = {keyword: module.read_text().replace("let total: u32 = 0;", "let total: u32 = initial();")
              for keyword, module in modules.items()}
    suffix = str(10000 // 50 - 4) * 49

    def edit(value):
        for keyword, module in modules.items():
            module.write_text(f"{keyword} initial(): u32 {{ return {value}; }}\n" + bodies[keyword])

    def change_layout(value):
        field = f"marker{value}"
        field_type = "usize" if value % 2 else "u8"
        declaration = f"export type Count = {{ {field}: {field_type}; total: u32; }};\n"
        for keyword, module in modules.items():
            function = bodies[keyword].replace("module_000(): u32", "module_000(): Count").replace(
                "return total;", f"return {{ {field}: 0, total: total }};"
            )
            module.write_text(declaration + f"{keyword} initial(): u32 {{ return {value}; }}\n" + function)

    edit(0)
    project_dir = next(iter(sources.values())).parent
    source_lines = sum(len(path.read_text().splitlines()) for path in project_dir.glob("*.xts"))
    results = {name: {} for name in bundles}
    workdirs = {name: bundle / "sources" for name, bundle in bundles.items()}
    artifacts = {}
    for name in bundles:
        workspace = directory / name
        workspace.mkdir()
        artifacts[name] = workspace / "program"
    order = list(bundles)
    for profile in profiles:
        commands = {
            name: [str(bundle / "stage2/xtsc"), str(sources[keywords[name]]), profile, "--cc", str(cc),
                   "--incremental", "--verbose", "-o", str(artifacts[name])]
            for name, bundle in bundles.items()
        }

        def build(name, hits, compiled, *, use_cache=True):
            cache = artifacts[name].parent / f"cache{profile}"
            flags = ["--cache-dir", str(cache)] if use_cache else ["--no-cache"]
            elapsed, result = timed_run([*commands[name], *flags], workdirs[name], env)
            expected = [f"xtsc: module objects: {hits} hit, {compiled} compiled"]
            if use_cache:
                expected.insert(0, "xtsc: C/ABI cache " + ("miss" if compiled else "hit"))
            if result.stdout or result.stderr.splitlines() != expected:
                raise ValueError(f"{name} expected {expected!r}, got {result.stderr.strip()!r}")
            return elapsed

        def verify_program(name, value):
            actual = run([str(artifacts[name])], cwd=workdirs[name], env=env).stdout
            if actual != str(196 + value) + suffix:
                raise ValueError(f"{name} output differs after edit {value}")

        for source, text in entry_texts.items():
            source.write_text(text)
        edit(0)
        cold = {name: build(name, 0, 52) for name in order}
        warm = {name: [] for name in order}
        changed = {name: [] for name in order}
        for value in range(1, samples + 1):
            names = order if value % 2 else order[::-1]
            for name in names:
                warm[name].append(build(name, 52, 0))
            edit(value)
            for name in names:
                changed[name].append(build(name, 51, 1))
            for name in names:
                verify_program(name, value)

        def compare_clean_build(name):
            artifact = artifacts[name]
            reference_path = artifact.with_name("cached-program")
            reference = artifact.read_bytes()
            header = artifact.with_suffix(".h")
            reference_header = header.read_bytes() if header.exists() else None
            reference_path.write_bytes(reference)
            clean = build(name, 0, 52, use_cache=False)
            clean_binary = artifact.read_bytes()
            if (header.read_bytes() if header.exists() else None) != reference_header:
                raise ValueError(f"{name} cached rebuild produced a different C header")
            parity = "exact"
            if clean_binary != reference:
                # Apple ld can change the UUID at -O0. Verify both signatures.
                if macho_without_link_identity(reference) != macho_without_link_identity(clean_binary):
                    raise ValueError("cached rebuild differs from clean module build outside Mach-O UUID and signature bytes")
                for binary in (artifact, reference_path):
                    run(["/usr/bin/codesign", "--verify", "--strict", str(binary)], cwd=workdirs[name], env=env)
                parity = "ignoring Mach-O UUID and code signature payload"
            return {
                "cleanBuildMs": clean, "artifactParity": parity,
                "artifactSha256": hashlib.sha256(reference).hexdigest(), "artifactBytes": len(reference),
            }

        private = {name: compare_clean_build(name) for name in order}
        for source, text in entry_texts.items():
            source.write_text(text.replace("std.print(module_000());", "std.print(module_000().total);"))
        change_layout(0)
        for name in order:
            build(name, 50, 2)
        layouts = {name: [] for name in order}
        for value in range(1, samples + 1):
            names = order if value % 2 else order[::-1]
            change_layout(value)
            for name in names:
                layouts[name].append(build(name, 50, 2))
            for name in names:
                verify_program(name, value)
        for name in order:
            results[name][profile] = {
                "coldBuildMs": cold[name], "unchanged": summary(warm[name]),
                "privateBodyEdit": summary(changed[name]), **private[name],
                "publicLayoutEdit": {**summary(layouts[name]), **compare_clean_build(name)},
            }
        print(f"Measured {profile} incremental builds ({samples} samples per compiler and mode)", flush=True)
    return {
        name: {"sourceLines": source_lines, "publicLayoutSourceLines": source_lines + 1,
               "compiledUnits": 52, "changedUnitCount": 1, "layoutChangedUnitCount": 2, "workloads": workloads}
        for name, workloads in results.items()
    }


def benchmark_bundle(bundle, samples, report_path, incremental=False, module_cc=None, *, baseline=None, profile=None):
    env = build_environment()
    cc, toolchain = native_toolchain(env)
    verified, bundle_sha = verify_bundle(bundle, toolchain)
    executable = bundle / "stage2/xtsc"
    cwd = bundle / "sources"
    report = {
        "bundleReportSha256": bundle_sha,
        "compilerSha256": verified["artifacts"]["stage2"]["xtsc"],
        "toolchain": toolchain,
        "osVersion": platform.mac_ver()[0],
        "generatorSha256": file_digest(Path(__file__)),
        "scope": "release executable wall time including Clang, linking and publication",
        "workloads": {},
    }
    with tempfile.TemporaryDirectory(prefix="xtsc-native-bench-") as temporary:
        directory = Path(temporary)
        if incremental:
            if module_cc:
                selected = shutil.which(module_cc, path=env["PATH"])
                if not selected:
                    raise ValueError(f"cannot locate benchmark compiler {module_cc}")
                system_clang = Path(selected).resolve() == Path("/usr/bin/clang")
                if not system_clang:
                    env["SDKROOT"] = run(["/usr/bin/xcrun", "--sdk", "macosx", "--show-sdk-path"], env=env).stdout.strip()
                cc, report["buildToolchain"] = native_toolchain(env, module_cc)
                report["buildClang"] = str(cc)
                report["sdkPath"] = env.get("SDKROOT")
                if system_clang:
                    resolved = Path(run(["/usr/bin/xcrun", "--find", "clang"], env=env).stdout.strip()).resolve(strict=True)
                    report["resolvedClang"] = {"path": str(resolved), "sha256": file_digest(resolved)}
            bundles = {"candidate": bundle}
            keywords = {"candidate": verified.get("functionKeyword", "function")}
            if baseline:
                baseline_report, baseline_sha = verify_bundle(baseline, toolchain)
                bundles["baseline"] = baseline
                keywords["baseline"] = baseline_report.get("functionKeyword", "function")
                report["baseline"] = {
                    "bundleReportSha256": baseline_sha,
                    "compilerSha256": baseline_report["artifacts"]["stage2"]["xtsc"],
                }
            report["scope"] = "module build wall time including Clang, linking and publication"
            profiles = {"debug": ("-O0",), "release": ("--release",), None: ("-O0", "--release")}
            measured = benchmark_module_cache(bundles, cc, directory, env, samples, profiles[profile], keywords)
            report["moduleCache"] = measured["candidate"]
            if baseline:
                report["baseline"]["moduleCache"] = measured["baseline"]
            return report
        for lines in (10000, 100000, None):
            name = f"project{lines}" if lines else "compiler"
            workspace = directory / name
            workspace.mkdir()
            if lines:
                source = project(workspace / "project", lines, use_std=True, keyword=verified.get("functionKeyword", "function"))
                paths = sorted(source.parent.glob("*.xts"))
                source_sha = hashlib.sha256(b"".join(path.read_bytes() for path in paths)).hexdigest()
                artifact = workspace / "program"
                expected = str(lines // 50 - 4) * 50
                program = [str(artifact)]
            else:
                source = cwd / ENTRY
                paths = sorted(cwd.joinpath("compiler").glob("*.xts"))
                source_sha = verified["sourceTreeSha256"]
                artifact = workspace / "xtsc"
                expected = run([str(executable), "--version"], cwd=cwd, env=env).stdout
                program = [str(artifact), "--version"]
            command = [str(executable), str(source), "--release", "--cc", str(cc), "-o", str(artifact)]
            check = [str(executable), str(source), "--check", "--json"]
            stats = native_workload(command, check, program, expected, workspace, samples, cwd, env)
            stats["sourceLines"] = sum(len(path.read_text().splitlines()) for path in paths)
            stats["sourceSha256"] = source_sha
            if not lines and stats["artifactSha256"] != report["compilerSha256"]:
                raise ValueError("compiler rebuild differs from the verified bundle")
            report["workloads"][name] = stats
            atomic_write(report_path, (json.dumps(report, indent=2) + "\n").encode())
            print(f"Measured {name} ({samples} samples per mode)", flush=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--seed", default="seed-v0")
    source.add_argument("--bundle", type=Path, help="benchmark the stage2 compiler from a verified bundle")
    parser.add_argument("--samples", type=int, default=21)
    parser.add_argument("--skip-rust", action="store_true")
    parser.add_argument("--incremental", action="store_true", help="measure private and public-layout edits with --bundle")
    parser.add_argument("--cc", help="override Clang for the incremental benchmark after verifying the bundle")
    parser.add_argument("--compare-bundle", type=Path, help="interleave samples with a verified baseline bundle")
    parser.add_argument("--profile", choices=("debug", "release"), help="select one incremental build profile")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("samples must be positive")
    if args.incremental and not args.bundle:
        parser.error("--incremental requires --bundle")
    if args.cc and not args.incremental:
        parser.error("--cc requires --incremental")
    if (args.compare_bundle or args.profile) and not args.incremental:
        parser.error("--compare-bundle and --profile require --incremental")
    if args.bundle:
        name = "module-benchmark.json" if args.incremental else "native-benchmark.json"
        if args.compare_bundle:
            name = "module-comparison.json"
        output = args.output or ROOT / "target/self-host" / name
        report = benchmark_bundle(args.bundle.resolve(), args.samples, output, args.incremental, args.cc,
                                  baseline=args.compare_bundle.resolve() if args.compare_bundle else None, profile=args.profile)
    else:
        output = args.output or BOOTSTRAP / "results/baseline.json"
        report = benchmark(verify(args.seed), args.samples, not args.skip_rust, output)
    atomic_write(output, (json.dumps(report, indent=2) + "\n").encode())
    print(f"Saved {output}")


if __name__ == "__main__":
    main()
