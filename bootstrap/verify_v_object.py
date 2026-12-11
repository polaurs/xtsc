#!/usr/bin/env python3
"""Verify the native dynamic object, including the real module and GC paths."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from self_host import bundle_compilers
from verify_gc import run_with_rss


ROOT = Path(__file__).resolve().parent.parent
EXAMPLE_RESULT = "42 XTS 完成\n".encode()
EXAMPLE_JS = '''const example = {
  count: 41, details: { label: "XTS" }, pending: undefined, empty: null, ready: false
};
const alias = example;
alias.count += 1;
const property = "状态";
alias[property] = "完成";
if (example !== alias ||
    !Object.hasOwn(example, "pending") || Object.hasOwn(example, "missing") ||
    example.pending !== undefined || example.missing !== undefined ||
    example.empty !== null || example.ready) process.exit(1);
console.log(example.count, example.details.label, example[property]);
'''
SEMANTICS = '''import * as std from "std";

type StaticRecord = { value: number };

class Trace { value: i32 = 0; }

fn key(trace: Trace): string {
  trace.value = trace.value * 10 + 1;
  return "value";
}

fn right(trace: Trace): number {
  trace.value = trace.value * 10 + 2;
  return 15;
}

// These equal-length names collide under the runtime's FNV-1a hash.
fn getNamed(object: v_object): number {
  return object.pzyifawi as number;
}

fn setNamed(object: v_object, value: number): void {
  object.pzyifawi = value;
}

fn testNamedCache(): boolean {
  const first: v_object = { pzyifawi: 10, oquwrgpb: 11 };
  const second: v_object = { oquwrgpb: 20, pzyifawi: 21 };
  const key = `pzyi${"fawi"}`;
  for (let index: i32 = 0; index < 3; index++) {
    setNamed(first, 10);
    setNamed(second, 21);
    if getNamed(first) != 10 || getNamed(second) != 21 { return false; }
    if first.oquwrgpb !== 11 || second.oquwrgpb !== 20 { return false; }
  }
  for (let index: i32 = 0; index < 10; index++) {
    const extra = `extra-${index}`;
    first[extra] = "first";
    second[extra] = "second";
  }
  first[key] = 30;
  setNamed(second, 40);
  if getNamed(first) != 30 || second[key] !== 40 { return false; }
  return first.oquwrgpb === 11 && second.oquwrgpb === 20;
}

fn main(): i32 {
  let record: StaticRecord = { value: 3 };
  const copy = record;
  record.value = 4;
  if copy.value != 3 { return 1; }

  const object: v_object = { value: 0 };
  const independent: v_object = { value: 0 };
  if independent === object { return 2; }
  const expected: v_value = object.value;
  const trace = new Trace();
  object[key(trace)] = right(trace);
  if trace.value != 12 || (object.value as number) != 15 || (expected as number) != 0 { return 3; }

  const first: v_object = { label: "first" };
  object.child = first;
  first.parent = object;
  const child = object.child as v_object;
  if (child.parent as v_object) !== object || child.label !== "first" { return 4; }

  // Distinguish a key containing a NUL code unit from its prefix and force the
  // runtime to grow its property storage while earlier entries remain live.
  const prefix = "a";
  const unicode = "a\\0中";
  object[prefix] = 1;
  object[unicode] = 2;
  if (object[prefix] as number) != 1 || (object[unicode] as number) != 2 { return 5; }
  for (let index: i32 = 0; index < 64; index++) {
    const name = `key-${index}`;
    object[name] = index as number;
  }
  for (let index: i32 = 0; index < 64; index++) {
    const name = `key-${index}`;
    if !Object.hasOwn(object, name) || (object[name] as number) != (index as number) { return 6; }
  }
  if (object.child as v_object) !== first { return 7; }
  if !testNamedCache() { return 8; }
  std.println("object-ok");
  return 0;
}
'''
GC_WORK = '''fn make(index: number): v_object {
  const object: v_object = { value: index };
  const child: v_object = { label: "child" };
  object.child = child;
  child.parent = object;
  return object;
}

export fn work(): number {
  const hold: v_object = { child: make(19) };
  {
    const before = hold.child as v_object;
    const key = `keep-${before.value as number}`;
    before[key] = `proof-${before.value as number}`;
  }
  let checksum: number = 0;
  for (let index: i32 = 0; index < 400000; index++) {
    const transient = make(index as number);
    checksum = checksum + (transient.value as number);
  }
  const live = hold.child as v_object;
  const child = live.child as v_object;
  if (child.parent as v_object) !== live || child.label !== "child" { return 0; }
  if live["keep-19"] !== "proof-19" { return 0; }
  return checksum + (live.value as number);
}
'''
GC_MAIN = '''import * as std from "std";
import { work } from "./objects";

async fn main(): Promise<void> { std.println(work()); }
'''
LOCAL_OBJECTS = '''import * as std from "std";

fn main(): i32 {
  let checksum: number = 0;
  for (let index: i32 = 0; index < 200000; index++) {
    const object: v_object = { base: index, count: 3, ready: true };
    if !(object.ready as boolean) { return 1; }
    object.count = (object.count as number) + 1;
    checksum = checksum + (object.base as number) + (object.count as number);
  }
  std.println(checksum);
  return 0;
}
'''
MODULE_EXPORTS = '''export fn make(value: v_value): v_object {
  return { value: value };
}

export fn update(object: v_object, value: v_value): v_value {
  const old = object.value;
  object.value = value;
  return old;
}

export fn text(index: i32): v_value {
  const local = `0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ-${index}-动态值`;
  const object: v_object = { value: local.toString() };
  return object.value;
}
'''
MODULE_MAIN = '''import * as std from "std";
import { make, text, update } from "./dynamic-exports";

fn main(): i32 {
  const child: v_object = { label: "child" };
  const object = make(child);
  const previous = update(object, "new value");
  if (previous as v_object) !== child || object.value !== "new value" { return 1; }
  const escaped = text(11);
  for (let index: i32 = 20; index < 148; index++) {
    if (text(index) as string).length < 64 { return 2; }
  }
  if escaped !== "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ-11-动态值" { return 3; }
  std.println("module-ok");
  return 0;
}
'''


def invoke(command, **kwargs):
    return subprocess.run(command, capture_output=True, timeout=90, **kwargs)


def build(compiler, cc, stdlib, runtime, source, output, *flags):
    result = invoke([compiler, source, "--cc", cc, "--std", stdlib,
                     "--runtime-dir", runtime, "--release", "-o", output, *flags],
                    cwd=source.parent)
    assert result.returncode == 0 and not result.stdout, result
    return result


def module_build(compiler, cc, stdlib, runtime, source, binary, cache, *, warm=False):
    result = build(compiler, cc, stdlib, runtime, source, binary,
                   "--incremental", "--verbose", "--cache-dir", cache)
    match = re.search(rb"^xtsc: module objects: (\d+) hit, (\d+) compiled$", result.stderr, re.M)
    assert match, result
    hits, compiled = map(int, match.groups())
    assert (hits >= 2 and compiled == 0) if warm else (hits == 0 and compiled >= 2), result


def verify(compiler, cc, sources, folder, expected):
    folder.mkdir()
    stdlib = sources / "stdlib/std.xts"
    runtime = sources / "src"

    example = folder / "example.xts"
    shutil.copyfile(sources / "examples/v-object.xts", example)
    whole = folder / "example"
    build(compiler, cc, stdlib, runtime, example, whole, "--no-cache")
    run_with_rss(whole, expected)

    cases = folder / "semantics.xts"
    cases.write_text(SEMANTICS, encoding="utf-8")
    binary = folder / "semantics-split"
    cache = folder / "semantics-cache"
    module_build(compiler, cc, stdlib, runtime, cases, binary, cache)
    run_with_rss(binary, b"object-ok\n")
    module_build(compiler, cc, stdlib, runtime, cases, binary, cache, warm=True)

    exports = folder / "dynamic-exports.xts"
    exports.write_text(MODULE_EXPORTS, encoding="utf-8")
    module = folder / "dynamic-module.xts"
    module.write_text(MODULE_MAIN, encoding="utf-8")
    for mode in ("whole", "split"):
        binary = folder / f"dynamic-module-{mode}"
        if mode == "whole":
            build(compiler, cc, stdlib, runtime, module, binary, "--no-cache")
        else:
            module_build(compiler, cc, stdlib, runtime, module, binary, folder / "module-cache")
        run_with_rss(binary, b"module-ok\n")

    for flag, suffix in (("--emit=header", ".h"), ("--emit=decl", ".xts"), ("--emit=dylib", ".dylib")):
        artifact = folder / f"native{suffix}"
        result = invoke([compiler, exports, "--cc", cc, "--std", stdlib,
                         "--runtime-dir", runtime, flag, "-o", artifact], cwd=folder)
        report = json.loads(result.stdout)
        assert result.returncode == 1 and report["success"] is False, result
        assert any(error["code"] == "unsupported_c_dynamic_export" for error in report["diagnostics"]), result
        assert not artifact.exists(), artifact

    for label, body in (
        ("key", "const o: v_object = {}; const bad = o[true];"),
        ("convert", 'const o: v_object = { label: "XTS" }; const invalid: number = o.label;'),
        ("unsupported", "const o: v_object = {}; o.value = [1, 2];"),
    ):
        source = folder / f"reject-{label}.xts"
        source.write_text(f"fn main(): i32 {{ {body} return 0; }}\n", encoding="utf-8")
        result = invoke([compiler, source, "--check", "--json", "--std", stdlib], cwd=folder)
        report = json.loads(result.stdout)
        assert result.returncode == 1 and report["success"] is False and report["diagnostics"], result

    native = folder / "reject-native.xts"
    native.write_text('declare fn nativeObject(arg: v_object): v_value from "native_object";\n'
                      'fn main(): i32 { return 0; }\n', encoding="utf-8")
    result = invoke([compiler, native, "--check", "--json", "--std", stdlib], cwd=folder)
    report = json.loads(result.stdout)
    assert result.returncode == 1 and report["success"] is False, result
    assert any("cannot cross a native declaration" in error["message"] for error in report["diagnostics"]), result

    shadowed = folder / "reject-shadowed-object.xts"
    shadowed.write_text('fn Object(): i32 { return 0; }\n'
                        'fn main(): i32 { const o: v_object = {}; Object.hasOwn(o, "x"); return 0; }\n',
                        encoding="utf-8")
    result = invoke([compiler, shadowed, "--check", "--json", "--std", stdlib], cwd=folder)
    report = json.loads(result.stdout)
    assert result.returncode == 1 and report["success"] is False, result
    assert any(error["line"] == 2 for error in report["diagnostics"]), result

    wrong_cast = folder / "wrong-cast.xts"
    wrong_cast.write_text(
        'fn main(): i32 { const o: v_object = { value: "text" }; return (o.value as number) as i32; }\n',
        encoding="utf-8",
    )
    wrong_binary = folder / "wrong-cast"
    build(compiler, cc, stdlib, runtime, wrong_cast, wrong_binary, "--no-cache")
    trapped = invoke([wrong_binary], cwd=folder)
    assert trapped.returncode < 0 and b"trap" in trapped.stderr.lower(), trapped

    (folder / "objects.xts").write_text(GC_WORK, encoding="utf-8")
    gc_source = folder / "gc.xts"
    gc_source.write_text(GC_MAIN, encoding="utf-8")
    for mode in ("whole", "split"):
        binary = folder / f"cycle-gc-{mode}"
        if mode == "whole":
            build(compiler, cc, stdlib, runtime, gc_source, binary, "--no-cache")
        else:
            module_build(compiler, cc, stdlib, runtime, gc_source, binary, folder / "gc-cache")
        run_with_rss(binary, b"79999800019\n", limit_mib=48)

    local_source = folder / "local-objects.xts"
    local_source.write_text(LOCAL_OBJECTS, encoding="utf-8")
    for mode in ("whole", "split"):
        binary = folder / f"local-objects-{mode}"
        if mode == "whole":
            build(compiler, cc, stdlib, runtime, local_source, binary, "--no-cache")
        else:
            module_build(compiler, cc, stdlib, runtime, local_source, binary, folder / "local-cache")
        run_with_rss(binary, b"20000700000\n", limit_mib=16)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--bundle", type=Path)
    source.add_argument("--compiler", type=Path)
    parser.add_argument("--node", type=Path, help="also compare the example with Node.js")
    args = parser.parse_args()
    cc = os.environ.get("XTSC_CC", "clang")
    if args.bundle:
        bundle = args.bundle.resolve(strict=True)
        compilers = bundle_compilers(bundle)
        sources = bundle / "sources"
    else:
        compilers = (args.compiler.resolve(strict=True),)
        sources = ROOT

    expected = EXAMPLE_RESULT
    node = args.node or shutil.which("node")
    if node:
        result = invoke([node, "-e", EXAMPLE_JS])
        assert result.returncode == 0 and result.stdout == expected and not result.stderr, result
        expected = result.stdout

    with tempfile.TemporaryDirectory(prefix="xts-v-object-") as temporary:
        for index, compiler in enumerate(compilers):
            verify(compiler, cc, sources, Path(temporary).resolve() / str(index), expected)
            print(f"Verified native object with {compiler.parent.name}", flush=True)


if __name__ == "__main__":
    main()
