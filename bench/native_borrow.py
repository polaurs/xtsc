#!/usr/bin/env python3
"""Time identical C reads behind an ordinary or explicitly borrowing XTS wrapper."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

from native_variants import measure_variants

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bootstrap"))
from self_host import bundle_compilers


MAIN = '''import { time } from "std";
import { label } from "./LABELS";
fn main(): i32 {
  let total: usize = 0;
  const start = time.monotonicNanos();
  for (let i: i32 = 0; i < COUNT; i++) {
    const value = i.toString() + "%";
    total = total + label(value);
  }
  const elapsed = time.monotonicNanos() - start;
  if (total != TOTAL) { return 1; }
  std.println(elapsed);
  return 0;
}
'''


def measure(compiler, work, runs, count):
    examples = compiler.parents[1] / "sources/examples/native-borrow"
    reader = examples / "reader.c"
    source = (examples / "labels.xts").read_text(encoding="utf8")
    total = {10000: 48890, 1000000: 6888890}[count]
    variants = {}
    for mode in ("ordinary", "borrow"):
        module = "labels_" + mode
        text = source if mode == "borrow" else source.replace("borrow text:", "text:")
        (work / (module + ".xts")).write_bytes(text.encode())
        main = MAIN.replace("LABELS", module).replace("COUNT", str(count)).replace("TOTAL", str(total))
        variants[mode] = work / (mode + ".xts")
        variants[mode].write_bytes(main.encode())
    data = measure_variants(compiler, work, runs, variants, no_alloc=set(), link=[reader])
    for key, row in data["results"].items():
        expected = 0 if key.startswith("borrow-") else 2 * total
        if (row["allocatedBytes"], row["heapUsed"]) != (expected, expected):
            raise ValueError((key, row))
    return dict(calls=count, totalUtf16Units=total, **data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=31)
    parser.add_argument("--count", type=int, choices=(10000, 1000000), default=1000000)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    with tempfile.TemporaryDirectory(prefix="xts native borrow ") as tmp:
        exe = bundle_compilers(args.bundle.resolve())[0]
        print(json.dumps(measure(exe, Path(tmp).resolve(), args.runs, args.count), indent=2))
