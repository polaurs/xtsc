"""Compare native if chains and switch on scene IDs and action keys."""
import argparse
import json
from pathlib import Path
import re
import sys
import tempfile

from native_variants import measure_variants

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bootstrap"))
from self_host import bundle_compilers


def inputs(src):
    if not src:
        return [f"Scene {i}" for i in range(29)], [f"action{i}" for i in range(51)]
    scenes = (src / "scenes.xts").read_text(encoding="utf8")
    table = re.search(r'const names: Array<string> = \[(.*?)\];', scenes, re.S)
    if table:
        names = json.loads("[" + table[1].rstrip().removesuffix(",") + "]")
    else:
        body = scenes.split("export fn name(", 1)[1].split("\n}", 1)[0]
        rows = re.findall(r'if \(id == (\d+)\) \{ return ("[^"]*"); \}', body)
        if [int(i) for i, _ in rows] != list(range(len(rows))):
            raise ValueError("review scene IDs in the application")
        names = [json.loads(name) for _, name in rows]
    actions = (src / "actions.xts").read_text(encoding="utf8").split("fn dispatch(", 1)[1].split("\n}", 1)[0]
    keys = re.findall(r'case "([^"]+)":', actions)
    if not keys:
        keys = list(dict.fromkeys(re.findall(r'same\(key, "([^"]+)"\)', actions)))
    if not names or not keys or len(set(keys)) != len(keys):
        raise ValueError("review scene IDs and action dispatch in the application")
    return names, keys


def dispatch(values, kind, text):
    function = "fn pick(k: string): i32" if text else "fn pick(k: i32): string"
    lines = []
    if kind == "helper":
        lines.extend(['import { strings } from "std";', "fn same(a: string, b: string): boolean {",
                      "  return a.length == b.length && strings.startsWith(a, b);", "}"])
    lines.append("export " + function + " {")
    if kind == "switch":
        lines.append("  switch (k) {")
    for i, name in enumerate(values):
        key, value = str(i), json.dumps(name, ensure_ascii=False)
        if text:
            key, value = value, key
        if kind == "switch":
            lines.append(f"    case {key}: {{ return {value}; }}")
        else:
            test = f"same(k, {key})" if kind == "helper" else f"k == {key}"
            lines.append(f"  if ({test}) {{ return {value}; }}")
    if kind == "switch":
        lines.append("  }")
    lines.extend(["  return -1;" if text else '  return "";', "}"])
    return "\n".join(lines) + "\n"


def main_source(module, values, text, cycles):
    # Test each output before timing. Every rotation includes both misses.
    count = len(values) + 2
    expected = sum(range(len(values))) + count - 2 if text else sum(len(v.encode("utf-16-le")) // 2 for v in values)
    if text:
        inputs = [*values, "missing", ""]
        if len(set(inputs)) != count:
            raise ValueError("expected distinct keys and misses")
        checks = [f"  if (d.pick(keys[{i}]) != {i if i < len(values) else -1}) {{ return 2; }}" for i in range(count)]
        read = "(d.pick(keys[slot]) + 1) as usize"
    else:
        inputs = [*values, "", ""]
        checks = [f"  if (d.pick({i - 1}) != keys[{(i - 1) % count}]) {{ return 2; }}" for i in range(count)]
        read = "d.pick((slot as i32) - 1).length"
    keys = ", ".join(json.dumps(v, ensure_ascii=False) for v in inputs)
    verify = "\n".join(checks)
    return f'''import * as d from "./{module}";
import {{ time }} from "std";
const keys: Array<string> = [{keys}];
fn main(): i32 {{
{verify}
  const offset = time.monotonicNanos() % {count};
  let sum: usize = 0;
  const start = time.monotonicNanos();
  for (let i: usize = 0; i < {count * cycles}; i++) {{
    const slot = (i + offset) % {count};
    sum = sum + ({read});
  }}
  const elapsed = time.monotonicNanos() - start;
  if (sum != {expected * cycles}) {{ return 1; }}
  std.println(elapsed);
  return 0;
}}
'''


def measure(compiler, work, runs, values, text):
    cycles = 20000 if text else 40000
    variants = {}
    sources = {}
    for kind in (("helper", "if", "switch") if text else ("if", "switch")):
        module = "dispatch_" + kind
        sources[kind] = dispatch(values, kind, text).encode()
        (work / (module + ".xts")).write_bytes(sources[kind])
        variants[kind] = work / (kind + ".xts")
        variants[kind].write_bytes(main_source(module, values, text, cycles).encode())
    data = measure_variants(compiler, work, runs, variants, no_alloc=set(variants))
    for name, row in data["results"].items():
        row["exeBytes"] = (work / (name + ".exe")).stat().st_size
        row["dispatchSourceBytes"] = len(sources[name.split("-")[0]])
    return dict(labels=len(values), missesPerCycle=2, calls=(len(values) + 2) * cycles, **data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--src", type=Path, help="read scene names and action keys from an XMediaBar src directory")
    parser.add_argument("--runs", type=int, default=31)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    names, keys = inputs(args.src)
    with tempfile.TemporaryDirectory(prefix="xts switch ") as tmp:
        exe = bundle_compilers(args.bundle.resolve())[0]
        work = Path(tmp).resolve()
        print(json.dumps(dict(scene=measure(exe, work, args.runs, names, False),
                              action=measure(exe, work, args.runs, keys, True)), indent=2))
