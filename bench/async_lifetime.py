#!/usr/bin/env python3
"""Compare two macOS bundles on worker lifetimes, independent of the managed heap."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from ownership import compare, digest, measured
from verify_async_lifetime import probe, workload


def measure_case(bundles, source, root, batch, count, rounds):
    entry = root / "main.xts"
    entry.write_text(workload(source, count, batch))
    binaries = {}
    samples = {}
    for label, bundle in bundles.items():
        cc = bundle / "stage2/xtsc"
        binary = root / label
        subprocess.run([cc, entry, "--release", "--no-cache", "-o", binary],
                       cwd=root, capture_output=True, check=True, timeout=120)
        binaries[label] = binary
        # Use an independent process and a private copy of the matching runtime
        # for allocation counts. The timed binaries contain no instrumentation.
        scratch = root / (label + "-probe")
        scratch.mkdir()
        samples[label] = dict(binaryBytes=binary.stat().st_size,
                              probe=probe(cc, bundle, scratch, source, count, batch))

    def run(label):
        values, output, err = measured([binaries[label]], root)
        if err or output != f"{count * 82}\n".encode():
            raise AssertionError((label, output, err))
        return values

    for label, results in compare(list(bundles), rounds, run).items():
        samples[label].update(results)
    return dict(sourceSha256=digest(entry), **samples)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--count", type=int, default=96)
    parser.add_argument("--rounds", type=int, default=9)
    args = parser.parse_args()
    if os.uname().sysname != "Darwin" or args.rounds < 1 or args.count < 1 or not __debug__:
        parser.error("requires macOS wait4, assertions enabled, positive count and rounds")
    os.environ["XTS_TASK_WORKERS"] = "1"
    bundles = {"previous": args.previous.resolve(), "candidate": args.candidate.resolve()}
    source = (args.candidate / "sources/examples/async-lifetime.xts").read_text()
    report = dict(tasks=args.count, rounds=args.rounds, workers=1, awaitsPerHandle=2,
                  compilers={name: digest(bundle / "stage2/xtsc") for name, bundle in bundles.items()})
    for batch in [False, True]:
        name = "batch" if batch else "serial"
        with tempfile.TemporaryDirectory(prefix="xts async lifetime ") as work:
            result = measure_case(bundles, source, Path(work).resolve(), batch, args.count, args.rounds)
            report[name] = result
            for label in bundles:
                print(name, label, result[label]["median"], result[label]["probe"], flush=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
