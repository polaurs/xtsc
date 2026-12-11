#!/usr/bin/env python3
"""Verify the M:N scheduler with native frames and measure CPU and timer loads."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import tempfile


def run_probe(executable, *arguments):
    result = subprocess.run(
        [executable, *map(str, arguments)], capture_output=True, text=True, timeout=20,
    )
    if result.returncode != 0:
        raise RuntimeError(f"{arguments} exited {result.returncode}\n{result.stderr}")
    return json.loads(result.stdout)


def compile_probes(cc, source, runtime, work, sanitizers):
    flags = [cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic", "-O2",
             "-pthread", "-I", runtime]
    if sanitizers:
        flags += ["-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                  "-fno-omit-frame-pointer", "-g"]
    implementation = runtime / "task_scheduler.c"
    probe = work / "task-scheduler"
    faults = work / "task-scheduler-faults"
    mock = work / "task-scheduler-mock.o"
    subprocess.run([*flags, source, implementation, "-o", probe], check=True, timeout=30)
    subprocess.run(
        [*flags, "-Dpthread_create=xts_test_pthread_create", "-Dpthread_join=xts_test_pthread_join",
         "-c", implementation, "-o", mock],
        check=True, timeout=30,
    )
    subprocess.run(
        [*flags, "-DXTS_TEST_CREATION_FAULT", source, mock, "-o", faults], check=True, timeout=30,
    )
    return probe, faults


def measure_cpu(probe, samples):
    widths = (1, 2, 4)
    results = {width: [] for width in widths}
    for index in range(samples):
        # Rotate widths so slower runs do not always precede or follow the fastest run.
        offset = index % len(widths)
        for width in widths[offset:] + widths[:offset]:
            results[width].append(run_probe(probe, "cpu", width))
    serial_checksum = results[1][0]["checksum"]
    for width, runs in results.items():
        for run in runs:
            if (run["checksum"] != serial_checksum or run["workers"] != width
                    or run["resumes"] != 512 or run["iterations"] != 67_108_864):
                raise ValueError(f"CPU load mismatch at {width} workers: {run!r}")
    return {
        str(width): {
            "p50WallNanos": statistics.median(run["wallNanos"] for run in runs),
            "p50CpuNanos": statistics.median(run["cpuNanos"] for run in runs),
            "maxPeakRssBytes": max(run["peakRssBytes"] for run in runs),
            "maxConcurrentCallbacks": max(run["maxConcurrentCallbacks"] for run in runs),
            "samples": runs,
        }
        for width, runs in results.items()
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default=os.environ.get("XTSC_CC", "clang"))
    parser.add_argument("--bundle", type=Path, help="use the bundle's frozen runtime sources")
    parser.add_argument("--sanitize", action="store_true")
    parser.add_argument("--samples", type=int, default=3)
    parser.add_argument("--output", type=Path, help="save measurements as JSON")
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("--samples must be positive")
    bootstrap = Path(__file__).resolve().parent
    root = args.bundle.resolve(strict=True) / "sources" if args.bundle else bootstrap.parent
    runtime = root / "src" / "runtime"
    source = bootstrap / "task_scheduler_probe.c"
    with tempfile.TemporaryDirectory(prefix="xts-task-scheduler-") as temporary:
        probe, faults = compile_probes(args.cc, source, runtime, Path(temporary), args.sanitize)
        checks = run_probe(probe, "checks")
        checks.update(run_probe(faults, "create-failure"))
        density = run_probe(probe, "density")
        cpu = measure_cpu(probe, args.samples)
    report = {
        "version": 1,
        "host": platform.platform(),
        "compiler": subprocess.check_output([args.cc, "--version"], text=True, timeout=10).splitlines()[0],
        "sources": {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in (source, runtime / "task_scheduler.c", runtime / "task_scheduler.h")
        },
        "sanitizers": args.sanitize,
        "checks": checks,
        "cpu": cpu,
        "density": density,
    }
    print("Verified distinct pthreads, cross-thread timer resumption, frame reuse and creation rollback")
    for width, metrics in cpu.items():
        print(f"{width} workers: {metrics['p50WallNanos'] / 1e6:.2f} ms wall, "
              f"{metrics['p50CpuNanos'] / 1e6:.2f} ms CPU, "
              f"{metrics['maxConcurrentCallbacks']} overlapping callback(s)")
    print(f"{density['tasks']} sleeping frames: {density['peakRssBytes'] / (1024 * 1024):.2f} MiB peak RSS, "
          f"{density['wakeP99Nanos'] / 1e6:.3f} ms p99 wake lateness")
    if args.output:
        args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
