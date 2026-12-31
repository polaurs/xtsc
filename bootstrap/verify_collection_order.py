#!/usr/bin/env python3
"""Check ordered visits and the no-traversal layout with both self-hosted compilers."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from self_host import WINDOWS, build_environment, bundle_compilers, bundled_clang, native_toolchain
from verify_collect import COLLECTION_PROBE_TEST, HELPERS, KEYS, PROGRAM, SET_IMPORT, map_matrix, map_values, set_matrix

IMPORT = 'import { Map, Set } from "collect";\nimport * as std from "std";\n'


def matrix(values):
    lines = [IMPORT, 'fn main(): void {']
    output = []
    for key, literal in KEYS.items():
        text = 'item-界' if key == 'string' else literal
        for value, (initial, updated) in values.items():
            lines.append(f"""
  {{
    const m = new Map<{key}, {value}>();
    m.forEach((v, k) => {{ std.println("not empty"); }});
    m.set({literal}, {initial});
    m.set({literal}, {updated});
    m.forEach((v, k) => {{ std.println(k); std.println(v); }});
  }}""")
            output.extend([text, 'new-值' if value == 'string' else updated])
        lines.append(f"""
  {{
    const s = new Set<{key}>();
    s.add({literal});
    s.add({literal});
    s.forEach((v) => {{ std.println(v); }});
  }}""")
        output.append(text)
    return '\n'.join(lines + ['}']), '\n'.join(output) + '\n'


STRESS = IMPORT + """fn main(): void {
  const m = new Map<i32, i32>();
  const s = new Set<i32>();
  const wide = new Set<usize>();
  const alias = m;
  for (let i: i32 = 0; i < 4096; i++) {
    m.set(i, i);
    s.add(i);
    wide.add(i as usize);
  }
  for (let i: i32 = 0; i < 4096; i++) {
    m.set(i, 0 - i);
    if (i % 3 == 0) {
      alias.delete(i);
      s.delete(i);
      wide.delete(i as usize);
    }
  }
  for (let i: i32 = 4095; i >= 0; i = i - 3) {
    m.set(i, 0 - i);
    s.add(i);
    wide.add(i as usize);
  }
  m.forEach((v, k) => {
    if (k == 1) { alias.set(2, 42); }
    alias.delete(-1);
    std.println(k);
    std.println(v);
  });
  s.forEach((v) => { s.add(v); std.println(v); });
  wide.forEach((v) => { std.println(v); });
}
"""

STRINGS = IMPORT + r'''fn retained(): string {
  let result = "";
  {
    const names = new Map<string, string>();
    names.set("", "empty");
    names.set("短\0键", "old");
    names.set("very-long-key", "value" + "-copied");
    names.forEach((v, k) => {
      std.println(k);
      std.println(v);
      result = k;
    });
    names.delete("very-long-key");
  }
  return result;
}
fn main(): void {
  std.println(retained());
  let key = "";
  let value = "";
  {
    const local = new Map<string, string>();
    local.set("a" + "b", "previous" + "-value");
    local.forEach((v, k) => { key = k; value = v; });
    local.set("ab", "changed");
    for (let i: i32 = 0; i < 100; i++) { local.set(i.toString(), "x"); }
    local.delete("ab");
  }
  std.println(key);
  std.println(value);
  const words = new Set<string>();
  words.add("first");
  words.add("second");
  words.forEach((a) => {
    words.forEach((b) => { std.println(a + b); });
  });
}
'''


def verify_sanitizers(bundle, compiler, root):
    env = build_environment()
    cc, _ = native_toolchain(env, bundled_clang(bundle))
    env["PATH"] = str(cc.parent) + os.pathsep + env["PATH"]
    env["ASAN_OPTIONS"] = "detect_stack_use_after_return=1"
    (root / "set-helpers.xts").write_text(
        SET_IMPORT + "export fn make(): Set<i32> { return new Set<i32>(); }", encoding="utf8")
    (root / "probe.c").write_text(COLLECTION_PROBE_TEST, encoding="utf8")
    for name, body in (("set-matrix", set_matrix()), ("stress", STRESS), ("retained", STRINGS)):
        source = root / f"{name}.xts"
        source.write_text(body, encoding="utf8")
        generated = source.with_suffix(".c")
        subprocess.run([compiler, source, "--emit=c", "--no-cache", "-o", generated],
                       env=env, cwd=root, check=True, timeout=60)
        binary = root / ("sanitized.exe" if WINDOWS else "sanitized")
        flags = ["-D_WIN32_WINNT=0x0A00"] if WINDOWS else []
        if name == "set-matrix":
            flags.append("-DXTS_ORDERED_COLLECTIONS=1")
            generated = root / "probe.c"
        subprocess.run([cc, "-std=c11", "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                        "-fno-omit-frame-pointer", *flags, "-I", bundle / "sources/src", generated, "-lm", "-o", binary],
                       env=env, cwd=root, check=True, timeout=90)
        subprocess.run([binary], env=env, cwd=root, check=True, stdout=subprocess.DEVNULL, timeout=60)
    print("Verified ASan and UBSan: wraparound collisions, zero sentinel, growth and string lifetime")


def verify(bundle, sanitize):
    values = map_values(bundle / "sources")
    order = [i for i in range(4096) if i % 3] + list(range(4095, -1, -3))
    expected = [n for i in order for n in (i, 42 if i == 2 else -i)] + order + order
    with tempfile.TemporaryDirectory(prefix="xts-order-") as directory:
        root = Path(directory)
        source = root / "order.xts"
        generated = root / "order.c"
        (root / "helpers.xts").write_text(HELPERS, encoding="utf8")
        compilers = bundle_compilers(bundle)
        for index, compiler in enumerate(compilers):
            flags = ["--release"] if index else []

            def invoke(*args):
                return subprocess.run([compiler, *args], cwd=root, capture_output=True, timeout=90)

            def run(body, output):
                source.write_text(body, encoding="utf8")
                result = invoke("run", source, "--no-cache", *flags)
                if result.returncode or result.stderr or result.stdout != output.encode():
                    raise ValueError(f"{compiler} exit={result.returncode}, stderr={result.stderr[:500]!r}, "
                                     f"stdout={result.stdout[:500]!r}, expected={output[:220]!r}")

            def layout(ordered):
                result = invoke(source, "--emit=c", "-o", generated, "--no-cache")
                if result.returncode or (b"#define XTS_ORDERED_COLLECTIONS" in generated.read_bytes()) != ordered:
                    raise ValueError(f"incorrect storage for ordered={ordered}: {result.stdout[:300]!r}")

            run(PROGRAM, "")
            layout(False)
            run(*map_matrix(values))
            run(*matrix(values))
            layout(True)
            run(STRESS, "".join(f"{n}\n" for n in expected))
            run(STRINGS, "\nempty\n短\0键\nold\nvery-long-key\nvalue-copied\nvery-long-key\nab\nprevious-value\n"
                         "firstfirst\nfirstsecond\nsecondfirst\nsecondsecond\n")
            run(IMPORT + """fn visit(v: i32, k: string): void { std.println(k); std.println(v); }
fn main(): void {
  const m = new Map<string, i32>();
  m.set("one", 1);
  m.forEach(visit);
}
""", "one\n1\n")
            for typename, setup, args, mutation in [
                ("Map<i32, i32>", "m.set(1, 7);", "v, k", "alias.delete(k); alias.set(k, v);"),
                ("Set<i32>", "m.add(0);", "v", "alias.delete(v);"),
                ("Set<string>", 'm.add("a");', "v", 'alias.add("b");'),
                ("Map<i32, i32>", "for (let i: i32 = 0; i < 6; i++) { m.set(i, i); }", "v, k", "alias.set(99, 7);"),
            ]:
                source.write_text(IMPORT + f"""fn main(): void {{
  const m = new {typename}();
  const alias = m;
  {setup}
  m.forEach(({args}) => {{ {mutation} }});
}}
""", encoding="utf8")
                result = invoke("run", source, "--no-cache", *flags)
                if not result.returncode or b"module 1 line 7: collection modified during forEach" not in result.stderr:
                    raise ValueError(f"missing mutation trap: {result.stderr!r} {result.stdout[:300]!r}")
            for expr in ("m.forEach()", "m.forEach(42)", "m.forEach((k: string, v: i32) => {})",
                         "m.forEach((v, k) => v)", "s.forEach((a, b) => {})", "mapForEach(m, 1)"):
                source.write_text(IMPORT + 'fn f(m: Map<string, i32>, s: Set<i32>): void {\n  '
                                  + expr + ';\n}\n', encoding="utf8")
                result = invoke("--check", "--json", source)
                diagnostics = json.loads(result.stdout)["diagnostics"]
                if result.returncode != 1 or len(diagnostics) != 1 or diagnostics[0]["line"] != 4:
                    raise ValueError(f"wrong diagnostic for {expr}: {diagnostics}")
            print(f"Verified {compiler.parent.name}: {len(KEYS) * len(values)} maps, {len(KEYS)} sets, growth, order, scope, callbacks and diagnostics")
        if sanitize:
            verify_sanitizers(bundle, compilers[0], root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--sanitize", action="store_true", help="also run C probes under ASan and UBSan")
    args = parser.parse_args()
    verify(args.bundle.resolve(strict=True), args.sanitize)
