"""Compare a cross-module string getter and an exported constant on the same input."""
import argparse
import json
from math import ceil
from pathlib import Path
from statistics import median
import subprocess
import sys
import tempfile
from time import perf_counter_ns

from native_variants import measure_variants

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bootstrap"))
from self_host import bundle_compilers


MAIN = '''import { time } from "std";
import * as icons from "./icons";

fn main(): i32 {
  const labels: Array<string, 4> = ["▶", "Ⅱ", "■", "◀"];
  const offset = time.monotonicNanos() % 4;
  let matches: usize = 0;
  const begin = time.monotonicNanos();
  for (let i: usize = 0; i < 2000000; i++) {
    if (labels[(i + offset) % 4] == LOOKUP) { matches++; }
  }
  const elapsed = time.monotonicNanos() - begin;
  if (matches != 500000) { return 1; }
  std.println(elapsed);
  return 0;
}
'''


def check_bounds(compiler, work, runs):
    # All three inputs contain the same declarations. Only the one-byte
    # second type argument differs. Include CLI startup and JSON emission.
    files = {}
    for name, size in (("literal", "3"), ("module", "N"), ("local", "n")):
        source = "const N: usize = 3;\n" + "".join(
            f"fn f{i}(): usize {{ const n: usize = 3; let a: Array<usize, {size}>; return a.length; }}\n"
            for i in range(1000))
        files[name] = work / (name + ".xts")
        files[name].write_bytes(source.encode())
    order = list(files)
    samples = {name: [] for name in order}
    for i in range(runs + 4):
        for name in order:
            start = perf_counter_ns()
            result = subprocess.run([compiler, files[name], "--check", "--json", "--release"],
                                    cwd=work, capture_output=True, check=True, timeout=60)
            elapsed_ms = (perf_counter_ns() - start) / 1e6
            if not json.loads(result.stdout)["success"]:
                raise ValueError(name)
            if i >= 4:
                samples[name].append(elapsed_ms)
        order = order[1:] + order[:1]
    return {name: dict(medianMs=round(median(times), 3), p95Ms=round(sorted(times)[ceil(.95 * runs) - 1], 3))
            for name, times in samples.items()}


def measure(compiler, work, runs):
    variants = {}
    for name, provider, lookup in (
        ("getter", 'export fn play(): string { return "▶"; }', "icons.play()"),
        ("constant", 'export const play: string = "▶";', "icons.play"),
    ):
        folder = work / name
        folder.mkdir()
        (folder / "icons.xts").write_bytes((provider + "\n").encode())
        main = folder / "main.xts"
        main.write_bytes(MAIN.replace("LOOKUP", lookup).encode())
        variants[name] = main
    return dict(comparisons=2000000, matches=500000, check1000Bounds=check_bounds(compiler, work, runs),
                **measure_variants(compiler, work, runs, variants, no_alloc=set(variants)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=32)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    with tempfile.TemporaryDirectory(prefix="xts constants ") as tmp:
        stage2 = bundle_compilers(args.bundle.resolve())[0]
        print(json.dumps(measure(stage2, Path(tmp).resolve(), args.runs), indent=2))
