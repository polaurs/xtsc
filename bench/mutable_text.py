#!/usr/bin/env python3
"""Compare two compiler bundles on identical, checked UTF-16 updates."""
import argparse
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bootstrap"))
from benchmark import native_sample, summary
from bootstrap import file_digest
from self_host import build_environment, bundle_compilers

# A separately compiled synchronous consumer checks every character. Reading
# only .length can make the optimizer discard the actual string writes.
READER = '''#include <stddef.h>
#include <stdint.h>
typedef struct { const uint16_t *data; size_t len; } Text;
size_t checked_len(Text text, int32_t i, size_t prefix) {
  size_t pos = text.len;
  do {
    if (pos <= prefix || text.data[--pos] != '0' + i % 10) return 0;
    i /= 10;
  } while (i);
  if (pos != prefix) return 0;
  while (pos) if (text.data[--pos] != 'a') return 0;
  return text.len;
}
'''
PROGRAM = '''import { time } from "std";
declare fn checked(borrow text: string, i: i32, prefix: usize): usize from "checked_len";
fn main(): i32 {
  let total: usize = 0;
  SETUP
  const start = time.monotonicNanos();
  for (let i: i32 = 0; i < COUNT; i++) {
    UPDATE
    unsafe(() => { total += checked(s, i, PREFIX); });
  }
  const elapsed = time.monotonicNanos() - start;
  if (total != EXPECTED) { return 1; }
  std.println(elapsed);
  return 0;
}
'''


def measure(compilers, work, runs, count, split):
    env = build_environment()
    reader = work / "reader.c"
    reader.write_bytes(READER.encode())
    rows = {}
    for kind, setup, update, prefix in [
        ("immutable", "", 'const s = "a" + i;', 1),
        ("reassign", "", 'let s = "a"; s = s + i;', 1),
        ("append", "", 'let s = "a"; s += i;', 1),
        ("loop", 'let s = "";', 's = "a"; s += i;', 1),
        ("overflow", 'let s = "";', 's = "' + "a" * 64 + '" + i;', 64),
    ]:
        size = count if prefix == 1 else min(count, 100000)
        expected = size * prefix + sum(len(str(i)) for i in range(size))
        text = PROGRAM.replace("SETUP", setup).replace("UPDATE", update).replace("PREFIX", str(prefix))
        source = work / (kind + ".xts")
        source.write_bytes(text.replace("COUNT", str(size)).replace("EXPECTED", str(expected)).encode())
        cases = {}
        for name, compiler in compilers.items():
            exe = work / f"{kind}-{name}.exe"
            args = [compiler, source, "--release", "--no-cache", "--link", reader, "-o", exe]
            if split:
                args.append("--incremental")
            for flags in (["--metrics"], []):
                subprocess.run(args + flags, check=True, timeout=90, cwd=work, env=env, stdout=subprocess.DEVNULL)
                if flags:
                    profile = subprocess.run([exe], cwd=work, env=env, capture_output=True, check=True, timeout=60)
                    memory = json.loads(profile.stderr)["memory"]
                    if (kind == "immutable" or (name == "candidate" and prefix == 1)) and memory["allocatedBytes"]:
                        raise ValueError((kind, name, memory))
            cases[name] = dict(exe=exe, samples=[], peaks=[], memory=memory)

        # Each measurement starts a new process. The program times the loop
        # only. The Windows peak includes the whole uninstrumented process.
        for i in range(runs + 4):
            order = list(cases) if i % 2 == 0 else list(reversed(cases))
            for name in order:
                case = cases[name]
                (_, peak), result = native_sample([case["exe"]], work, env)
                nanos = int(result.stdout)
                if result.stderr or nanos <= 0:
                    raise ValueError((kind, name, result))
                if i >= 4:
                    case["samples"].append(nanos / 1e6)
                    if peak is not None:
                        case["peaks"].append(peak)
        row = dict(iterations=size, checkedUtf16Units=expected, sourceSha256=file_digest(source))
        for name, case in cases.items():
            row[name] = dict(memory=case["memory"], timing=summary(case["samples"]))
            if case["peaks"]:
                row[name]["medianPeakWorkingSetBytes"] = median(case["peaks"])
        pairs = list(zip(cases["baseline"]["samples"], cases["candidate"]["samples"]))
        row["faster"] = sum(b < a for a, b in pairs)
        row["medianChangePercent"] = round(median(100 * (b - a) / a for a, b in pairs), 2)
        rows[kind] = row
    return dict(compilerSha256={k: file_digest(v) for k, v in compilers.items()},
                mode="split" if split else "whole", runs=runs, warmups=4, results=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--runs", type=int, default=21)
    parser.add_argument("--count", type=int, choices=(10000, 1000000), default=1000000)
    parser.add_argument("--incremental", action="store_true")
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    with tempfile.TemporaryDirectory(prefix="xts mutable text ") as directory:
        compilers = {name: bundle_compilers(path.resolve())[0]
                     for name, path in [("baseline", args.baseline), ("candidate", args.bundle)]}
        print(json.dumps(measure(compilers, Path(directory).resolve(), args.runs, args.count, args.incremental),
                         indent=2))
