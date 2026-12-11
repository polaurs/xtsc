#!/usr/bin/env python3
"""Check the native JSON module through the installed driver's public entry points."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from bootstrap import ROOT
from self_host import bundle_compilers


MODEL = """export class Meter {
  value: number;
  constructor(value: number) { this.value = value; }
  tick(): number { this.value = this.value + 1; return this.value; }
}
export type Point = { z: i32; a: string; };
export type Sample = { point: Point; active: boolean; };
"""

PROGRAM = r'''import * as json from "json";
import { stringify } from "json";
import * as std from "std";
import { Meter, Sample } from "./model";
fn counted(m: Meter): Meter { m.tick(); return m; }
fn encode(values: Slice<u32>): string { return stringify(values); }
fn main(): i32 {
  const meter = new Meter(1);
  std.println(json.stringify(counted(meter)));
  std.println(meter.value);
  const sample: Sample = { active: true, point: { z: -2, a: "中😀\n\t\"\\\0" } };
  std.println(stringify(sample));
  const values: Array<u32, 3> = [0, 2, 42];
  std.println(stringify(values));
  std.println(encode(values));
  std.println(stringify(-0.0));
  std.println(stringify(std.sqrt(-1)));
  const result = json.parse("{\"odd\":[null,\"a\\u0000b\",true],\"x\":1,\"x\":42}");
  if (result.ok) {
    const obj = result.value;
    std.println(json.stringify(obj));
    const missing = json.get(obj, "absent");
    if (missing.kind != "missing") { return 2; }
    const last = json.get(obj, "x");
    if (last.kind == "ok") { std.println(stringify(last.value)); }
    const key = json.keyAt(obj, 0);
    if (key.kind == "ok") { std.println(stringify(key.value)); }
    const member = json.get(obj, "odd");
    if (member.kind == "ok") {
      const item = json.at(member.value, 0);
      if (item.kind == "ok") { std.println(stringify(item.value)); }
      const second = json.at(member.value, 1);
      if (second.kind == "ok") { std.println(stringify(second.value)); }
      const out = json.at(member.value, 3);
      if (out.kind != "missing") { return 3; }
    }
  }
  const invalid = json.parse("[\"😀\",]");
  if (!invalid.ok) { std.println(invalid.offset); }
  return 0;
}
'''

EXPECTED = [{"value": 2}, 2, {"point": {"z": -2, "a": '中😀\n\t"\\\0'}, "active": True},
            [0, 2, 42], [0, 2, 42], 0, None, {"odd": [None, "a\0b", True], "x": 42},
            42, "odd", None, "a\0b", 6]


def invoke(args, cwd, status=0):
    result = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=60)
    assert result.returncode == status, (args, result.returncode, result.stdout, result.stderr)
    return result.stdout


def verify(compiler, sources, directory, cc):
    standard = sources / "stdlib/std.xts"
    def xtsc(*args, std=standard, status=0):
        return invoke([compiler, *args, "--std", std, "--runtime-dir", sources / "src"], directory, status)
    def fixture(name, text):
        path = directory / name
        path.write_text(text)
        return path

    example = sources / "examples/json.xts"
    assert xtsc("run", example, "--cc", cc) == '{"value":1}\n1\n'
    invoke([compiler, "fmt", "--check", example], directory)
    fixture("model.xts", MODEL)
    main = fixture("main.xts", PROGRAM)
    for flags in ([], ["--release"], ["--release", "--incremental"]):
        lines = xtsc("run", main, "--cc", cc, *flags).splitlines()
        assert [json.loads(line) for line in lines] == EXPECTED, lines
        assert lines[2].startswith('{"point":{"z":-2,"a":'), lines[2]
        assert lines[5:7] == ["0", "null"], lines[5:7]

    plain = fixture("plain.xts", "fn main(): i32 { return 0; }\n")
    emitted = directory / "plain.c"
    xtsc(plain, "--emit=c", "-o", emitted)
    assert "xts_json_" not in emitted.read_text()
    invalid = fixture("pointer.xts", 'import * as json from "json";\n'
                      'type Handle = { ptr: Ptr<u8>; };\n'
                      'fn f(h: Handle): string { return json.stringify(h); }\n')
    check = json.loads(xtsc("--check", "--json", invalid, status=1))
    diagnostic = check["diagnostics"][0]
    assert not check["success"] and diagnostic["line"] == 3, check
    assert diagnostic["code"] == "unsupported_json_type" and diagnostic["fieldPath"] == ["ptr"], check

    # Hold the source graph and output path constant while changing only the std
    # path. The actual module identity changes the code emitted for the call.
    lib = directory / "local"
    lib.mkdir()
    shutil.copy2(standard, lib / "std.xts")
    fixture("local/json.xts", 'export fn stringify(value: number): string { return "custom"; }\n')
    shadow = fixture("shadow.xts", 'import * as json from "./local/json";\n'
                     'fn main(): i32 { return json.stringify(7).length as i32 - 1; }\n')
    xtsc("run", shadow, "--incremental", "--cc", cc, std=lib / "std.xts")
    # An ordinary module exporting a managed string result fails native ABI
    # validation. Cached C from its previous identity must not bypass that.
    cold = xtsc("run", shadow, "--incremental", "--cc", cc, std=standard, status=1)
    assert json.loads(cold)["diagnostics"][0]["code"] == "unsupported_c_export", cold
    xtsc("run", shadow, "--incremental", "--cc", cc, std=lib / "std.xts")

    forged = fixture("forged.xts", 'import { Value, stringify } from "json";\n'
                     'import * as std from "std";\n'
                     'fn main(): i32 { const v: Value = { kind: "array", raw: "[oops]", length: 1 };'
                     ' std.println(stringify(v)); return 0; }\n')
    binary = directory / "forged"
    xtsc(forged, "--cc", cc, "-o", binary)
    bad = subprocess.run([binary], cwd=directory, capture_output=True, text=True, timeout=10)
    assert bad.returncode != 0 and not bad.stdout and "invalid JSON container" in bad.stderr, bad


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--bundle", type=Path)
    group.add_argument("--compiler", type=Path)
    args = parser.parse_args()
    sources = args.bundle.resolve() / "sources" if args.bundle else ROOT
    stages = bundle_compilers(args.bundle.resolve()) if args.bundle else [args.compiler.resolve()]
    cc = os.environ.get("XTSC_CC", "clang")
    for compiler in stages:
        with tempfile.TemporaryDirectory(prefix="xts-json-") as directory:
            verify(compiler, sources, Path(directory).resolve(), cc)
    subprocess.run([sys.executable, "-B", Path(__file__).with_name("verify_json_parse.py"),
                    "--runtime-dir", sources / "src", "--cc", cc], check=True)
    print("Verified JSON native programs, malformed input, module identity and runtime pruning.")


if __name__ == "__main__":
    main()
