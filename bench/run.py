#!/usr/bin/env python3
import os
import re
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "target" / "release" / "xtsc"


def run(command, **kwargs):
    return subprocess.run(command, check=True, text=True, **kwargs)


def measure(executable, repetitions):
    output = run(
        [str(executable), str(repetitions)],
        stdout=subprocess.PIPE,
    ).stdout.strip()
    run([str(executable), str(repetitions)], stdout=subprocess.DEVNULL)
    samples = []
    for _ in range(5):
        started = time.perf_counter_ns()
        current = run(
            [str(executable), str(repetitions)],
            stdout=subprocess.PIPE,
        ).stdout.strip()
        samples.append((time.perf_counter_ns() - started) / 1_000_000)
        if current != output:
            raise RuntimeError("benchmark outputs differ between runs")
    return output, samples


def main():
    repetitions = int(sys.argv[1]) if len(sys.argv) > 1 else 20_000_000
    run(["cargo", "build", "--release"], cwd=ROOT)
    with tempfile.TemporaryDirectory(prefix="xtsc-bench-") as temporary:
        directory = Path(temporary)
        object_path = directory / "core.o"
        run(
            [
                str(TARGET),
                str(ROOT / "bench" / "core.xts"),
                "--emit=obj",
                "--release",
                "--no-cache",
                "-o",
                str(object_path),
            ],
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
        )
        header = (directory / "core.h").read_text()
        match = re.search(
            r"\bsize_t\s+(xts_[A-Za-z0-9_]*_sum[A-Za-z0-9_]*)\s*\(", header
        )
        if match is None:
            raise RuntimeError("could not find the native sum symbol in core.h")
        symbol = match.group(1)

        common = [
            "clang",
            "-std=c11",
            "-O2",
            "-fno-fast-math",
            "-ffp-contract=off",
            "-I",
            str(directory),
            str(ROOT / "bench" / "harness.c"),
        ]
        native = directory / "native"
        control = directory / "c-control"
        run(
            common
            + [
                str(object_path),
                f"-DBENCH_SUM={symbol}",
                "-o",
                str(native),
            ]
        )
        run(
            common
            + [
                str(ROOT / "bench" / "core.c"),
                "-DBENCH_SUM=c_sum",
                "-o",
                str(control),
            ]
        )

        native_output, native_samples = measure(native, repetitions)
        control_output, control_samples = measure(control, repetitions)
        if native_output != control_output:
            raise RuntimeError(
                f"kernel outputs differ: native={native_output}, C={control_output}"
            )

        native_median = statistics.median(native_samples)
        control_median = statistics.median(control_samples)
        operations = repetitions * 16
        print(f"kernel output: {native_output}")
        print(f"repetitions: {repetitions} ({operations:,} element additions)")
        print(
            "XTS: median "
            f"{native_median:.2f} ms, min {min(native_samples):.2f} ms"
        )
        print(
            "C control: median "
            f"{control_median:.2f} ms, min {min(control_samples):.2f} ms"
        )
        print(f"XTS / C: {native_median / control_median:.3f}x")
        print(
            "artifact bytes: "
            f"TS object {os.stat(object_path).st_size:,}, "
            f"TS executable {os.stat(native).st_size:,}"
        )


if __name__ == "__main__":
    main()
