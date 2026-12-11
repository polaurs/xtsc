#!/usr/bin/env python3
"""Measure native dynamic objects, static records and reference classes."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

from self_host import bundle_compilers


ROOT = Path(__file__).resolve().parent.parent
VARIANTS = ("record", "class", "v_object")
WORKLOADS = ("named-read-write", "construct-read")
MODULE_WORKLOAD = "module-read-write"
SEED = ord("S")
DEFINITIONS = {
    "record": "type Reading = { value: number; step: number; limit: number; };",
    "class": """class Reading {
  value: number;
  step: number;
  limit: number;

  constructor(value: number, step: number, limit: number) {
    this.value = value;
    this.step = step;
    this.limit = limit;
  }
}""",
    "v_object": "",
}


def construct(variant, value):
    if variant == "class":
        return f"const reading = new Reading({value}, 17, 4096);"
    if variant == "record":
        return f"let reading: Reading = {{ value: {value}, step: 17, limit: 4096 }};"
    return f"const reading: v_object = {{ value: {value}, step: 17, limit: 4096 }};"


def read(variant, field):
    value = f"reading.{field}"
    return f"({value} as number)" if variant == "v_object" else value


def work_source(variant, workload, header, setup):
    value, step, limit = (read(variant, field) for field in ("value", "step", "limit"))
    if workload == "construct-read":
        creation = construct(variant, "seed + (index as number)")
        operation = f"""{creation}
    checksum = checksum + {value} + {step} - {limit};"""
    else:
        operation = f"""let next = {value} + {step};
    if next >= {limit} {{ next = next - {limit}; }}
    reading.value = next;
    checksum = checksum + {value};"""
    return f'''{header} {{
  {setup}
  let checksum: number = 0;
  for (let index: i32 = 0; index < iterations; index++) {{
    {operation}
  }}
  return checksum;
}}

'''


def source_text(variant, workload, iterations):
    if workload == MODULE_WORKLOAD:
        declarations = 'import { make, work } from "./reading";'
        work = ""
        argument = "make(seed)"
    else:
        declarations = DEFINITIONS[variant]
        setup = construct(variant, "seed") if workload == "named-read-write" else ""
        work = work_source(variant, workload, "fn work(seed: number, iterations: i32): number", setup)
        argument = "seed"
    return f'''import * as std from "std";
import * as time from "time";

{declarations}

fn input(): number {{
  unsafe(() => {{ return ptrRead(argument(1)) as number; }});
}}

{work}fn main(): i32 {{
  if argumentCount() != 2 {{ return 1; }}
  const seed = input();
  const start = time.monotonicNanos();
  const checksum = work({argument}, {iterations});
  const elapsed = time.monotonicNanos() - start;
  std.println(checksum);
  std.println(elapsed);
  return 0;
}}
'''


def module_source(variant):
    object_type = "v_object" if variant == "v_object" else "Reading"
    work = work_source(
        variant, MODULE_WORKLOAD, f"export fn work(initial: {object_type}, iterations: i32): number",
        "let reading = initial;",
    )
    return f'''{DEFINITIONS[variant]}

export fn make(seed: number): {object_type} {{
  {construct(variant, "seed")}
  return reading;
}}

{work.rstrip()}
'''


def expected_checksum(workload, iterations):
    if workload == "construct-read":
        return iterations * (SEED + 17 - 4096) + iterations * (iterations - 1) // 2
    # Each complete 4096-step cycle visits every value once, since 17 is odd.
    cycles, tail = divmod(iterations, 4096)
    return cycles * (4095 * 4096 // 2) + sum((SEED + n * 17) % 4096 for n in range(1, tail + 1))


def run_sample(binary, checksum):
    with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        with subprocess.Popen([binary, chr(SEED)], cwd=binary.parent, stdout=stdout, stderr=stderr) as child:
            deadline = time.monotonic() + 60
            while True:
                pid, status, usage = os.wait4(child.pid, os.WNOHANG)
                if pid:
                    child.returncode = os.waitstatus_to_exitcode(status)
                    break
                if time.monotonic() >= deadline:
                    child.kill()
                    child.wait()
                    raise TimeoutError(f"{binary.name} exceeded 60 seconds")
                time.sleep(0.005)
        stdout.seek(0)
        stderr.seek(0)
        if child.returncode != 0:
            raise RuntimeError(f"{binary.name} returned {child.returncode}: {stderr.read()!r}")
        actual, nanoseconds = stdout.read().decode("utf-8").splitlines()
    if float(actual) != float(checksum):
        raise ValueError(f"{binary.name}: expected checksum {checksum}, got {actual}")
    peak_bytes = usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024)
    return {"elapsedNanos": int(nanoseconds), "peakRssBytes": peak_bytes}


def build_case(compiler, cc, sources, folder, workload, variant, iterations, incremental):
    if workload == MODULE_WORKLOAD:
        folder = folder / f"{workload}-{variant}"
        folder.mkdir()
        (folder / "reading.xts").write_text(module_source(variant), encoding="utf-8")
    path = folder / f"{workload}-{variant}.xts"
    binary = path.with_suffix("")
    path.write_text(source_text(variant, workload, iterations), encoding="utf-8")
    command = [compiler, path, "--cc", cc, "--std", sources / "stdlib/std.xts",
               "--runtime-dir", sources / "src", "--release", "-o", binary]
    if incremental:
        command.extend(("--incremental", "--verbose", "--cache-dir", folder / f"{binary.name}-cache"))
    else:
        command.append("--no-cache")
    start = time.monotonic_ns()
    result = subprocess.run(command, cwd=folder, capture_output=True, text=True, timeout=90)
    build_nanos = time.monotonic_ns() - start
    if result.returncode != 0:
        raise RuntimeError(f"{binary.name} build failed:\n{result.stdout}{result.stderr}")
    modules = 4 if workload == MODULE_WORKLOAD else 3
    if incremental and f"0 hit, {modules} compiled" not in result.stderr:
        raise ValueError(f"{folder.name} did not compile {modules} module objects: {result.stderr}")

    stripped = binary.with_suffix(".stripped")
    shutil.copy2(binary, stripped)
    subprocess.run(["strip", "-x", stripped], capture_output=True, timeout=30, check=True)
    return binary, {"buildNanos": build_nanos, "strippedBytes": stripped.stat().st_size}


def measure(versions, cc, folder, workloads, samples, incremental):
    measurements = {}
    for version in versions:
        (folder / version).mkdir()
        measurements[version] = {}
    for workload, iterations in workloads:
        expected = expected_checksum(workload, iterations)
        binaries = {}
        results = {}
        for variant in VARIANTS:
            for version, (compiler, sources) in versions.items():
                case = (version, variant)
                binaries[case], results[case] = build_case(
                    compiler, cc, sources, folder / version, workload, variant, iterations, incremental)
                results[case]["samples"] = []
                run_sample(binaries[case], expected)
        order = list(binaries)
        for index in range(samples):
            # Interleave versions and variants to reduce thermal and load bias.
            offset = index % len(order)
            for case in order[offset:] + order[:offset]:
                results[case]["samples"].append(run_sample(binaries[case], expected))
        for version in versions:
            variants = {variant: results[(version, variant)] for variant in VARIANTS}
            for variant, metrics in variants.items():
                metrics["medianElapsedNanos"] = statistics.median(sample["elapsedNanos"] for sample in metrics["samples"])
                metrics["maxPeakRssBytes"] = max(sample["peakRssBytes"] for sample in metrics["samples"])
                label = f"{version:9s} " if len(versions) > 1 else ""
                print(f"{label}{workload:17s} {variant:8s} "
                      f"{metrics['medianElapsedNanos'] / 1e6:9.3f} ms "
                      f"{metrics['maxPeakRssBytes'] / (1024 * 1024):8.2f} MiB "
                      f"{metrics['strippedBytes']:7d} bytes "
                      f"{metrics['buildNanos'] / 1e6:7.1f} ms build", flush=True)
            measurements[version][workload] = {"iterations": iterations, "checksum": expected, "variants": variants}
    return measurements


def bundle_inputs(path):
    bundle = path.resolve(strict=True)
    compiler, _ = bundle_compilers(bundle)
    return compiler, bundle / "sources"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--bundle", type=Path)
    source.add_argument("--compiler", type=Path)
    parser.add_argument("--compare-bundle", type=Path, help="interleave an older bundle on the same workloads")
    parser.add_argument("--samples", type=int, default=7)
    parser.add_argument("--hot-iterations", type=int, default=8_000_000)
    parser.add_argument("--allocation-iterations", type=int, default=200_000)
    parser.add_argument("--incremental", action="store_true")
    parser.add_argument("--cross-module", action="store_true", help="also test a receiver passed into an imported function")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    iteration_counts = (args.hot_iterations, args.allocation_iterations)
    if args.samples < 1 or any(not 0 < count <= 100_000_000 for count in iteration_counts):
        parser.error("samples must be positive and iteration counts must be between 1 and 100000000")
    if args.bundle:
        compiler, sources = bundle_inputs(args.bundle)
    else:
        compiler = args.compiler.resolve(strict=True)
        sources = ROOT
    cc = os.environ.get("XTSC_CC", "clang")
    cc_version = subprocess.check_output([cc, "--version"], text=True, timeout=10).splitlines()[0]
    versions = {"candidate": (compiler, sources)}
    if args.compare_bundle:
        versions["baseline"] = bundle_inputs(args.compare_bundle)
    workloads = list(zip(WORKLOADS, iteration_counts))
    if args.cross_module:
        workloads.append((MODULE_WORKLOAD, args.hot_iterations))
    print("Workload / type / median loop / maximum peak RSS / strip -x / cold build")
    with tempfile.TemporaryDirectory(prefix="xts-bench-v-object-") as temporary:
        measurements = measure(versions, cc, Path(temporary).resolve(), workloads, args.samples, args.incremental)
    if args.output:
        report = {
            "version": 1,
            "compiler": str(compiler),
            "compilerSha256": hashlib.sha256(compiler.read_bytes()).hexdigest(),
            "generatorSha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "clang": cc_version,
            "host": platform.platform(),
            "mode": "incremental" if args.incremental else "whole",
            "warmupRunsPerVariant": 1,
            "samplesPerVariant": args.samples,
            "measurements": measurements["candidate"],
        }
        if args.compare_bundle:
            baseline, _ = versions["baseline"]
            report["baseline"] = {
                "compiler": str(baseline),
                "compilerSha256": hashlib.sha256(baseline.read_bytes()).hexdigest(),
                "measurements": measurements["baseline"],
            }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
