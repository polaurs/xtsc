"""Compare the original XMediaBar layout function with an expression-based version."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from native_variants import measure_variants

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bootstrap"))
from bootstrap import file_digest
from self_host import bundle_compilers


# 512 widths, every combination of the seven flags, four heights and four
# scaling factors. Include widths on both sides of the layout thresholds.
COUNT = 512 * 128 * 4 * 4
LOOP = f"""  for (let i: i32 = 0; i < {COUNT}; i++) {{
    const flags = i & 127;
    const width = ((i >> 7) & 511) as f32;
    const height = (24 + ((i >> 16) & 3) * 12) as f32;
    const scale = 75 + ((i >> 18) & 3) * 25;
"""
FIELDS = ("inset", "art", "text", "spectrum", "buttons", "heart", "volume", "devices")


def rewrite(before, target):
    """Reproduce the 0.1.13-beta edits in isolation. Stop if the input has drifted."""
    source = before.read_bytes().decode("utf8")
    newline = "\r\n" if "\r\n" in source else "\n"
    for old, new, count in (
        ("room = room - ", "room -= ", 6),
        ("inset = inset + room / 2;", "inset += room / 2;", 1),
        ("let reserve: f32 = 0;\n  if ((flags & 2) != 0) { reserve = 68; }",
         "const reserve: f32 = (flags & 0b10) != 0 ? 68 : 0;", 1),
        ("buttons = 78;\n    if (room >= reserve + 93 && w >= 262) { buttons = 93; }",
         "buttons = room >= reserve + 93 && w >= 262 ? 93 : 78;", 1),
        ("(flags & 127)", "(flags & 0x7F)", 1),
    ):
        old = old.replace("\n", newline)
        if source.count(old) != count:
            raise ValueError(f"review {old!r} in {before} or supply --after")
        source = source.replace(old, new)
    target.write_bytes(source.encode("utf8"))
    return target


def harness(module, checksum):
    total = " + ".join(f"(v.{field} as number)" for field in FIELDS)
    return f'''import * as layout from "./{module}";
import {{ time }} from "std";
fn main(): i32 {{
  let sum: number = 0;
  const start = time.monotonicNanos();
{LOOP}    const v = layout.arrange(width, height, scale, flags);
    sum = sum + {total};
  }}
  const elapsed = time.monotonicNanos() - start;
  if (sum != {checksum}) {{ return 1; }}
  std.println(elapsed);
  return 0;
}}
'''


def compare(compiler, work, runs, sources):
    for name, source in sources.items():
        (work / f"{name}.xts").write_bytes(source.read_bytes())
    different = " || ".join(f"a.{field} != b.{field}" for field in FIELDS)
    total = " + ".join(f"(a.{field} as number)" for field in FIELDS)
    verify = work / "compare.xts"
    verify.write_text(f'''import * as before from "./before";
import * as after from "./after";
fn main(): i32 {{
  let sum: number = 0;
{LOOP}    const a = before.arrange(width, height, scale, flags);
    const b = after.arrange(width, height, scale, flags);
    if ({different}) {{ std.println(i); return 1; }}
    sum = sum + {total};
  }}
  std.println(sum);
  return 0;
}}
''', encoding="utf8")
    checksums = []
    for flags in ((), ("--incremental",)):
        result = subprocess.run([compiler, "run", verify, "--release", "--no-alloc", "--no-cache", *flags],
                                cwd=work, capture_output=True, timeout=90)
        if result.returncode:
            raise RuntimeError((flags, result.returncode, result.stdout[:400], result.stderr[:800]))
        checksums.append(result.stdout.decode().strip())
    if checksums[0] != checksums[1] or not float(checksums[0]) > 0:
        raise ValueError(checksums)
    variants = {}
    for name in sources:
        entry = work / f"run_{name}.xts"
        entry.write_text(harness(name, checksums[0]), encoding="utf8")
        variants[name] = entry
    report = measure_variants(compiler, work, runs, variants, no_alloc=set(variants))
    return dict(inputs=COUNT, comparedFields=list(FIELDS), checksum=checksums[0],
                sources={name: dict(bytes=source.stat().st_size, sha256=file_digest(source))
                         for name, source in sources.items()}, **report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--before", required=True, type=Path, help="original bar_layout.xts")
    parser.add_argument("--after", type=Path, help="override the automatic rewrite of the 0.1.13-beta layout")
    parser.add_argument("--runs", type=int, default=31)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    with tempfile.TemporaryDirectory(prefix="xts layout ") as directory:
        compiler = bundle_compilers(args.bundle.resolve())[0]
        work = Path(directory).resolve()
        after = args.after or rewrite(args.before, work / "candidate.xts")
        print(json.dumps(compare(compiler, work, args.runs,
                                 {"before": args.before, "after": after}), indent=2))
