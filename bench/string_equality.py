"""Compare the length + prefix idiom with == on 10,000 formatted labels."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

from native_variants import measure_variants

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bootstrap"))
from self_host import bundle_compilers

HELPER = '''import { strings } from "std";
fn same(a: string, other: string): boolean {
  return a.length == other.length && strings.startsWith(a, other);
}
'''
MAIN = '''import { time } from "std";
fn main(): i32 {
  let matches: i32 = 0;
  const begin = time.monotonicNanos();
  for (let i: i32 = 0; i < 10000; i++) {
    const key = i.toString() + "%";
    if (TEST) {
      if (i != 9999) { return 2; }
      matches++;
    }
  }
  std.println(time.monotonicNanos() - begin);
  return matches - 1;
}
'''


def measure(compiler, work, runs):
    variants = {}
    for kind, test in (("helper", 'same(key, "9999%")'), ("operator", 'key == "9999%"')):
        source = work / (kind + ".xts")
        source.write_text((HELPER if kind == "helper" else "") + MAIN.replace("TEST", test), encoding="utf-8")
        variants[kind] = source
    return dict(labels=10000, matches=1, **measure_variants(compiler, work, runs, variants, no_alloc={"operator"}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=32)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    with tempfile.TemporaryDirectory(prefix="xts equals ") as tmp:
        stage2 = bundle_compilers(args.bundle.resolve())[0]
        print(json.dumps(measure(stage2, Path(tmp).resolve(), args.runs), indent=2))
