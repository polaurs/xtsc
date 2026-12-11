#!/usr/bin/env python3
"""Compile and exercise the private async scheduler with hand-lowered frames."""

import argparse
from pathlib import Path
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="clang")
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    bootstrap = Path(__file__).resolve().parent
    runtime = bootstrap.parent / "src" / "runtime"
    command = [args.cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic", "-O2"]
    if args.sanitize:
        command.extend([
            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
            "-fno-omit-frame-pointer", "-g",
        ])
    with tempfile.TemporaryDirectory(prefix="xts-async-loop-") as temporary:
        work = Path(temporary)
        executable = work / "async-loop"
        command.extend(["-I", runtime])
        subprocess.run(
            [*command, bootstrap / "async_loop_probe.c",
             runtime / "async_loop.c", "-o", executable],
            check=True, timeout=30,
        )
        subprocess.run([executable], check=True, timeout=15)
        mock_runtime = work / "mock-runtime.o"
        subprocess.run(
            [*command, "-Dclock_gettime=xts_test_clock_gettime",
             "-Dnanosleep=xts_test_nanosleep", "-Drealloc=xts_test_realloc",
             "-Dcalloc=xts_test_calloc", "-Dfree=xts_test_free", "-Dpoll=xts_test_poll",
             "-c", runtime / "async_loop.c", "-o", mock_runtime],
            check=True, timeout=30,
        )
        fault_executable = work / "async-loop-faults"
        subprocess.run(
            [*command, bootstrap / "async_loop_fault_probe.c", mock_runtime,
             "-o", fault_executable],
            check=True, timeout=30,
        )
        subprocess.run([fault_executable], check=True, timeout=15)


if __name__ == "__main__":
    main()
