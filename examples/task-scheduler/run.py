#!/usr/bin/env python3
"""Build and run the experimental XTS task scheduler example."""

import argparse
import os
import re
import subprocess
import tempfile
from pathlib import Path


EXAMPLE = Path(__file__).resolve().parent
RUNTIME = EXAMPLE.parents[1] / "src" / "runtime"


def run(*command):
    subprocess.run(command, check=True, timeout=60)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", default="xtsc")
    parser.add_argument("--cc", default=os.environ.get("XTSC_CC", "clang"))
    parser.add_argument("--runtime-dir", type=Path, default=RUNTIME,
                        help="directory containing task_scheduler.c and task_scheduler.h")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="xts-task-scheduler-demo-") as temporary:
        build = Path(temporary)
        source = EXAMPLE / "main.xts"
        header = build / "scheduler-entry.h"
        run(args.compiler, source, "--emit=header", "-o", header)
        symbols = re.findall(r"^uint32_t (xts_api_computePhase_[0-9a-f]+)\(",
                             header.read_text(), re.M)
        if len(symbols) != 1:
            parser.exit(1, "could not resolve the exported XTS phase symbol\n")

        flags = ("-std=c11", "-O2", "-pthread", "-I", args.runtime_dir)
        bridge = build / "bridge.o"
        scheduler = build / "scheduler.o"
        run(args.cc, *flags, "-I", build, f"-DXTS_DEMO_PHASE={symbols[0]}",
            "-c", EXAMPLE / "bridge.c", "-o", bridge)
        run(args.cc, *flags, "-c", args.runtime_dir / "task_scheduler.c", "-o", scheduler)
        binary = build / "task-scheduler"
        run(args.compiler, source, "--release", "--no-cache", "--cc", args.cc,
            "--link", bridge, "--link", scheduler, "-o", binary)
        run(binary)


if __name__ == "__main__":
    main()
