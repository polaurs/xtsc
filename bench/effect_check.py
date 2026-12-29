#!/usr/bin/env python3
"""Compare two frozen check servers while editing a scalar dependency of a nogc root."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import tempfile
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bootstrap"))
from benchmark import summary
from bootstrap import atomic_write, file_digest
from self_host import bundle_compilers
from verify_check_server import require, session


def measure(compilers, work, count, rounds):
    entry = work / "main.xts"
    entry.write_text('import { apply } from "./arith";\n'
                     'nogc fn call(value: i32): i32 { return apply(value); }\n'
                     'fn main(): i32 { return call(1); }\n', encoding="utf-8")
    dep = work / "arith.xts"
    helpers = "".join(f"fn f{i}(x: i32): i32 {{ return f{i-1}(x) + 1; }}\n" for i in range(1, count))
    helpers += f"export fn apply(n: i32): i32 {{ return f{count-1}(n); }}\n"
    samples = {name: [] for name in compilers}
    with ExitStack() as stack:
        send = {name: stack.enter_context(session(cc, work)) for name, cc in compilers.items()}
        for i in range(rounds + 4):
            dep.write_text(f"fn f0(x: i32): i32 {{ return x + {i % 2}; }}\n" + helpers, encoding="utf-8")
            first = None
            for name in (send if i % 2 else reversed(send)):
                start = perf_counter_ns()
                reply, _ = send[name]("check", entry, i + 1)
                elapsed = (perf_counter_ns() - start) / 1_000_000
                require(json.loads(reply)["success"], f"{name} round {i} failed: {reply[:200]!r}")
                require(first is None or first == reply, f"round {i} has differing diagnostics or hints")
                first = reply
                if i >= 4:
                    samples[name].append(elapsed)
    return {"helpers": count, **{name: summary(times) for name, times in samples.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=41)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("--rounds must be positive")
    os.environ.pop("XTSC_EFFECT_DEBUG", None)
    compilers = {name: bundle_compilers(path.resolve())[0]
                 for name, path in (("previous", args.previous), ("candidate", args.candidate))}
    with tempfile.TemporaryDirectory(prefix="xts effect check ") as temp:
        report = {
            "scope": "Stage2 check-server round trip, two modules, explicit nogc root and N scalar helpers. "
                     "Alternate a digit in the leaf body and reverse version order each round. "
                     "Exclude file writes and four warmups. All response pairs byte-identical.",
            "compilers": {name: file_digest(cc) for name, cc in compilers.items()},
            "measurements": [measure(compilers, Path(temp), count, args.rounds) for count in (8, 500)],
        }
    atomic_write(args.output, (json.dumps(report, indent=2) + "\n").encode())
    for case in report["measurements"]:
        print(case["helpers"], "helpers, median ms", case["previous"]["p50Ms"], "->", case["candidate"]["p50Ms"])


if __name__ == "__main__":
    main()
