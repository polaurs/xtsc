#!/usr/bin/env python3
"""Verify arrow functions, native function values and escaping closures in both stages."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from bootstrap import ROOT
from async_tcp_test import check_format
from self_host import bundle_compilers


LIBRARY = '''export fn pick(value: i32): i32 { return value + 1; }
export fn pick(value: u32): u32 { return value + 2; }

export fn apply(callback: (value: i32) => i32, value: i32): i32 {
  return callback(value);
}

export fn choose(increment: boolean): (input: i32) => i32 {
  if (increment) { return pick; }
  return value => value - 1;
}
'''

PROGRAM = '''import * as lib from "./lib";
import { apply, pick } from "./lib";

class Order {
  value: i32 = 0;
}

fn same(value: i32): i32 { return value; }

fn callee(order: Order): (input: i32) => i32 {
  order.value = order.value * 10 + 1;
  return same;
}

fn argument(order: Order): i32 {
  order.value = order.value * 10 + 2;
  return order.value;
}

fn main(): i32 {
  const signed: (x: i32) => i32 = pick;
  const unsigned: (x: u32) => u32 = lib.pick;
  const positive = lib.choose(true);
  const negative = lib.choose(false);
  if (signed(41) != 42 || unsigned(40) != 42 || positive(41) != 42) { return 2; }
  if (negative(43) != 42) { return 3; }
  if (apply((x) => x + 1, 41) != 42 || apply(x => x + 1, 41) != 42) { return 4; }
  const block = (value: i32): i32 => { return value + 2; };
  if (block(40) != 42) { return 5; }
  const add = (x: i32, y: i32) => x + y;
  if (add(20, 22) != 42) { return 6; }
  const order = new Order();
  if (callee(order)(argument(order)) != 12) { return 7; }
  {
    const pick = (x: i32) => x + 9;
    if ((pick)(33) != 42) { return 8; }
  }
  return 0;
}
'''

STD_VALUE = '''import * as std from "std";
fn main(): void {
  const log: (value: i32) => void = std.println;
  log(42);
}
'''

JSON_WRAPPER = '''import * as json from "json";
import * as std from "std";
fn main(): void {
  const encode = (value: number) => json.stringify(value);
  std.println(encode(std.sqrt(-1)));
}
'''

CAPTURES = '''export fn makeShared(start: i32): (change: boolean) => i32 {
  let value = start;
  const read = () => value;
  const write: () => i32 = () => {
    value++;
    return value;
  };
  value = value + 1;
  if (read() != start + 1 || write() != value) { return (change) => 0; }
  return (change) => {
    if (change) { return write(); }
    return read();
  };
}

export fn nested(start: i32): () => () => i32 {
  let value = start;
  return () => () => {
    value++;
    return value;
  };
}

export fn readParameter(input: i32): () => i32 {
  return () => input;
}
'''

CLOSURE_PROGRAM = '''import { makeShared, nested, readParameter } from "./captures";
import * as std from "std";

fn localFn(): i32 { return 99; }

fn captureText(value: number): () => string {
  let text = value.toString();
  const read = () => text;
  text = "value=" + text;
  return read;
}

fn main(): i32 {
  const first = makeShared(39);
  const second = makeShared(8);
  if (first(false) != 41 || first(true) != 42 || first(false) != 42 || second(false) != 10) { return 20; }
  const outer = nested(0);
  const a = outer();
  const b = outer();
  if (a() != 1 || b() != 2 || a() != 3 || readParameter(42)() != 42) { return 21; }
  let left: () => i32 = (): i32 => 0;
  let right: () => i32 = (): i32 => 0;
  for (let i: i32 = 0; i < 2; i++) {
    let local = i + 10;
    const next: () => i32 = () => { local++; return local; };
    if (i == 0) { left = next; }
    else { right = next; }
  }
  if (left() != 11 || right() != 12 || left() != 12) { return 22; }
  const localFn = (): i32 => 42;
  const use = () => localFn();
  if (use() != 42) { return 23; }
  const text = captureText(42);
  std.println(text());
  return 0;
}
'''

INVALID = {
    "uninitialized": ("invalid_local", 'fn main(): void { let cb: () => void; cb(); }'),
    "missing parameter type": ("missing_arrow_parameter_type", 'fn main(): void { const cb = x => x; }'),
    "overload ambiguity": ("ambiguous_function_value", '''fn pick(x: i32): i32 { return x; }
fn pick(x: u32): u32 { return x; }
fn main(): void { const cb = pick; }'''),
    "wrong signature": ("type_mismatch", '''fn pick(x: i32): i32 { return x; }
fn main(): void { const cb: (x: u32) => i32 = pick; }'''),
    "wrong argument": ("argument_type", 'fn main(): void { const cb = (x: i32) => x; cb(true); }'),
    "wrong arity": ("argument_count", 'fn main(): void { const cb = (x: i32) => x; cb(); }'),
    "native value": ("invalid_function_value_signature", '''declare fn pick(x: i32): i32;
fn main(): void { const cb = pick; }'''),
    "native signature": ("unsupported_native_function_value", '''declare fn use(cb: (x: i32) => i32): void;
fn main(): void {}'''),
    "optional parameter conversion": ("invalid_function_value_signature", '''fn choose(x?: i32): void {}
fn main(): void { const value = choose; }'''),
    "borrow parameter": ("invalid_function_value_signature", '''fn main(): void {
  const cb = (bytes: MutSlice<u8>): void => {};
}'''),
    "unsafe inheritance": ("unsafe_required", '''fn main(): void { unsafe(() => {
  const cb = () => nullPtr();
}); }'''),
    "borrow capture": ("unsupported_capture", '''fn reject(input: Slice<u8>): () => usize {
  return () => input.length;
}'''),
    "json value": ("unsupported_json_type", '''import * as json from "json";
fn main(): void { const cb = () => {}; json.stringify(cb); }'''),
    "json intrinsic": ("unsupported_intrinsic_function_value", '''import * as json from "json";
fn main(): void { const encode = json.stringify; }'''),
}


def verify_entry_arena(run, work, sources, options):
    xb = work / "entry.xts"
    xb.write_text('''fn make(seed: i32): () => i32 {
  let value = seed;
  return () => { value++; return value; };
}
export fn exercise(seed: i32): i32 {
  const first = make(seed);
  const second = make(seed);
  return first() + first() + second();
}
''')
    generated = work / "closure.c"
    run(xb, "--emit=c", "-o", generated, *options)
    export, = re.findall(r"\b(xts_api_exercise_[0-9a-f]+)\(", generated.with_suffix(".h").read_text())
    harness = work / "harness.c"
    harness.write_text(f'''#include <stdlib.h>
static size_t live;
static size_t total;
static void *tracked_malloc(size_t bytes) {{
  void *result = malloc(bytes);
  if (result) {{ ++live; ++total; }}
  return result;
}}
static void tracked_free(void *memory) {{
  if (memory) {{
    if (!live) abort();
    --live;
  }}
  free(memory);
}}
#define malloc tracked_malloc
#define free tracked_free
#include "closure.c"
#undef malloc
#undef free
extern int32_t {export}(int32_t);
int main(void) {{
  for (int32_t seed = 0; seed < 32; ++seed) {{
    if ({export}(seed) != 3 * seed + 4 || live != 0) return 1;
  }}
  return total == 0;
}}
''')
    binary = work / "harness"
    cc = os.environ.get("XTSC_CC", "clang")
    built = subprocess.run([cc, "-std=c11", "-pedantic-errors", "-O1", "-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all", "-I", sources / "src", harness, "-o", binary], cwd=work,
                           capture_output=True, text=True, timeout=40)
    assert built.returncode == 0, built
    tested = subprocess.run([binary], cwd=work, capture_output=True, text=True, timeout=40)
    assert (tested.returncode, tested.stdout, tested.stderr) == (0, "", ""), tested


def verify(compiler, sources, work):
    options = ["--std", sources / "stdlib/std.xts", "--runtime-dir", sources / "src",
               "--cc", os.environ.get("XTSC_CC", "clang")]

    def run(*args, expected=0):
        result = subprocess.run([compiler, *args], cwd=work, capture_output=True, text=True, timeout=40)
        assert result.returncode == expected, (args, result.stdout, result.stderr, result.returncode)
        return result

    example = sources / "examples/callbacks.xts"
    assert run("run", example, *options).stdout == "callback\n42\n42\n"
    check_format(compiler, example, work)
    closures = sources / "examples/closures.xts"
    assert run("run", closures, *options).stdout == "41\n42\n10\n"
    check_format(compiler, closures, work)

    source = work / "main.xts"
    library = work / "lib.xts"
    source.write_text(PROGRAM)
    library.write_text(LIBRARY)
    run("run", source, *options)
    run("run", source, "--release", *options)
    split = ("run", source, "--release", "--incremental", "--cache-dir", work / "cache", "--verbose", *options)
    assert "0 hit, 2 compiled" in run(*split).stderr
    assert "2 hit, 0 compiled" in run(*split).stderr
    library.write_text(LIBRARY.replace("value - 1", "value - 2"))
    run(*split, expected=3)
    assert "2 hit, 0 compiled" in run(*split, expected=3).stderr
    library.write_text(LIBRARY)
    run(*split)

    public = run(library, "--emit=decl", *options, expected=1)
    assert json.loads(public.stdout)["diagnostics"][0]["code"] == "unsupported_c_function_export", public

    source.write_text(STD_VALUE)
    for flags in ([], ["--release", "--incremental", "--cache-dir", work / "std-cache"]):
        assert run("run", source, *flags, *options).stdout == "42\n"

    source.write_text(JSON_WRAPPER)
    assert run("run", source, "--release", *options).stdout == "null\n"

    source.write_text(CLOSURE_PROGRAM)
    (work / "captures.xts").write_text(CAPTURES)
    assert run("run", source, *options).stdout == "value=42\n"
    split_closures = ("run", source, "--release", "--incremental", "--cache-dir", work / "closure-cache", "--verbose", *options)
    assert "0 hit, 3 compiled" in run(*split_closures).stderr
    hot = run(*split_closures)
    assert hot.stdout == "value=42\n" and "3 hit, 0 compiled" in hot.stderr, hot
    verify_entry_arena(run, work, sources, options)

    for name, (code, text) in INVALID.items():
        source.write_text(text + "\n")
        diagnostic, = json.loads(run(source, "--check", "--json", *options, expected=1).stdout)["diagnostics"]
        assert (diagnostic["code"], diagnostic["path"]) == (code, str(source)), (name, diagnostic)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--bundle", type=Path)
    mode.add_argument("--compiler", type=Path)
    args = parser.parse_args()
    bundle = args.bundle.resolve() if args.bundle else None
    compilers = bundle_compilers(bundle) if bundle else (args.compiler.resolve(),)
    for compiler in compilers:
        with tempfile.TemporaryDirectory(prefix="xts-functions-") as temporary:
            verify(compiler, bundle / "sources" if bundle else ROOT, Path(temporary).resolve())
        print(f"{compiler.parent.name}: callbacks, escaping closures, arena cleanup, split cache and ABI checks passed")


if __name__ == "__main__":
    main()
