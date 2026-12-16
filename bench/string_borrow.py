#!/usr/bin/env python3
"""Compare direct length reads and checked string calls on the same macOS inputs."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from ownership import compare, digest, measured


def measure_case(bundles, root, source, expected, rounds):
    src = root / "input.xts"
    src.write_text(source, encoding="utf-8")
    samples = {}
    for label, bundle in bundles.items():
        cc = bundle / "stage2/xtsc"
        binary = root / label
        subprocess.run([cc, src, "--release", "--no-cache", "-o", binary],
                       cwd=root, check=True, capture_output=True, timeout=90)
        # Instrument a separate executable. Do not count the JSON writer in timed samples.
        probe = subprocess.run([cc, "run", src, "--release", "--no-cache", "--metrics"],
                               cwd=root, check=True, capture_output=True, timeout=90)
        assert probe.stdout == expected, (label, probe.stdout)
        metrics = json.loads(probe.stderr)
        samples[label] = dict(binaryBytes=binary.stat().st_size, allocatedBytes=metrics["memory"]["allocatedBytes"],
                              heapUsed=metrics["memory"]["heapUsed"], gcCycles=metrics["gc"]["cycles"])

    def run(label):
        values, output, err = measured([root / label], root)
        assert output == expected and not err, (label, output, err)
        return values

    for label, result in compare(list(bundles), rounds, run).items():
        samples[label].update(result)
    return {"sourceSha256": digest(src), "results": samples}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=9)
    parser.add_argument("--count", type=int, default=1000000)
    args = parser.parse_args()
    if sys.platform != "darwin" or not __debug__ or args.rounds < 1 or not 1 <= args.count <= 2147483647:
        parser.error("requires macOS, assertions, positive rounds and a positive i32 count")
    bundles = {"previous": args.previous.resolve(), "candidate": args.candidate.resolve()}
    source = (args.candidate / "sources/examples/string-borrow.xts").read_text(encoding="utf-8")
    assert source.count("50000") == source.count("measure(text)") == 1
    source = source.replace("50000", str(args.count))
    # Sum the decimal widths without allocating a separate string for every iteration.
    total = 6 * args.count + sum(max(0, args.count - 10 ** n) for n in range(1, 10))
    report = dict(iterations=args.count, rounds=args.rounds, expected=total,
                  compilerSha256={k: digest(b / "stage2/xtsc") for k, b in bundles.items()})
    with tempfile.TemporaryDirectory(prefix="xts string borrow ") as tmp:
        for name, expression in (("passed", "measure(text)"), ("direct", "text.length")):
            report[name] = measure_case(bundles, Path(tmp).resolve(), source.replace("measure(text)", expression),
                                        f"{total}\n".encode(), args.rounds)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
