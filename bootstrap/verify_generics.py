#!/usr/bin/env python3
"""Verify native generic records, discriminated unions and HTTP request types."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from bootstrap import ROOT
from self_host import bundle_compilers


LIBRARY = '''import { Option, Result } from "result";

export fn reading(fail: boolean): Envelope<i32, string> {
  if (fail) { return { outcome: { ok: false, error: "invalid reading" } }; }
  return { outcome: { ok: true, value: { value: 42 } } };
}

export fn label(): Result<Box<string>, i32> {
  return { ok: true, value: { value: "reading" } };
}

export fn lookup(index: i32): Option<i32 | null> {
  if (index == 0) { return { kind: "some", value: 0 }; }
  if (index == 1) { return { kind: "some", value: null }; }
  return { kind: "none" };
}

export type Envelope<T, E> = { readonly outcome: Result<Box<T>, E>; };
export type Box<T> = { readonly value: T; };
export type Marker<T> = { readonly code: i32; };

export fn tagged(marker: Marker<i32>): i32 { return marker.code; }
export fn tagged(marker: Marker<string>): i32 { return marker.code + 1; }
'''

PROGRAM = '''import { Option, Result } from "result";
import { println } from "std";
import { Envelope, Box, Marker, reading, label, lookup, tagged } from "./library";

type Body<T> = { readonly body: T; };

class Reader {
  readonly config: Box<i32>;
  constructor(value: i32) { this.config = { value }; }
}

fn length(req: Body<Slice<u8>>): usize { return req.body.length; }

fn describe(result: Result<Box<i32>, string>): string {
  if result.ok {
    return result.value.value.toString();
  } else {
    return result.error;
  }
}

fn describeLookup(option: Option<i32 | null>): string {
  if (option.kind == "none") { return "missing"; }
  const value = option.value;
  if (value == null) { return "present null"; }
  return value.toString();
}

fn main(): i32 {
  const passed: Envelope<i32, string> = reading(false);
  const failed: Envelope<i32, string> = reading(true);
  println(describe(passed.outcome));
  println(describe(failed.outcome));
  const text: Result<Box<string>, i32> = label();
  if !text.ok { return 1; }
  println(text.value.value);
  println(describeLookup(lookup(0)));
  println(describeLookup(lookup(1)));
  println(describeLookup(lookup(2)));
  const one: Marker<i32> = { code: 40 };
  const two: Marker<string> = { code: 40 };
  if (tagged(one) != 40 || tagged(two) != 41) { return 2; }
  const body: Array<u8, 2> = [1, 2];
  if (length({ body }) != 2) { return 3; }
  const reader = new Reader(42);
  if (reader.config.value != 42) { return 4; }
  return 0;
}
'''

OUTCOME = 'import { Option, Result } from "result";\n'
BOX = 'type Box<T> = { readonly value: T; };\n'
BORROWED = 'type Body<T> = { readonly body: T; };\n'

INVALID = {
    "duplicate type parameter": ("duplicate_type_parameter", 'type Box<T, T> = { value: T; };\n'),
    "missing type arguments": ("invalid_type_arguments", BOX + '''
fn read(box: Box): i32 { return box.value; }
'''),
    "extra type argument": ("invalid_type_arguments", BOX + '''
fn read(box: Box<i32, string>): i32 { return box.value; }
'''),
    "numeric type argument": ("invalid_type_arguments", BOX + '''
fn read(box: Box<9>): i32 { return box.value; }
'''),
    "wrong instance": ("type_mismatch", BOX + '''
fn wrong(input: Box<string>): Box<i32> { return input; }
'''),
    "wrong phantom instance": ("type_mismatch", '''type Marker<T> = { readonly code: i32; };
fn wrong(input: Marker<string>): Marker<i32> { return input; }
'''),
    "missing variant payload": ("invalid_record_literal", OUTCOME + '''
fn wrong(): Option<i32> { return { kind: "some" }; }
'''),
    "wrong variant payload": ("type_mismatch", OUTCOME + '''
fn wrong(): Result<i32, string> { return { ok: false, error: 4 }; }
'''),
    "legacy result tag": ("invalid_union_discriminant", OUTCOME + '''
fn wrong(): Result<i32, string> { return { kind: "ok", value: 4 }; }
'''),
    "wrong result arm": ("invalid_union_field", OUTCOME + '''
fn wrong(input: Result<i32, string>): string {
  if input.ok { return input.error; }
  return input.error;
}
'''),
    "unproved variant": ("union_narrowing", OUTCOME + '''
fn wrong(input: Option<i32>): i32 { return input.value; }
'''),
    "incomplete switch": ("non_exhaustive_switch", OUTCOME + '''
fn wrong(input: Option<i32>): i32 {
  switch (input.kind) { case "some": { return input.value; } }
}
'''),
    "recursive layout": ("recursive_layout", '''type Link<T> = { readonly next: Link<T>; };
fn wrong(link: Link<i32>): void {}
'''),
    "ever-expanding layout": ("generic_instantiation_depth", '''type Box<T> = { readonly value: T; };
type Link<T> = { readonly next: Link<Box<T>>; };
fn wrong(link: Link<i32>): void {}
'''),
    "mutating instantiated field": ("readonly_field_assignment", BOX + '''
fn wrong(): void { let box: Box<i32> = { value: 1 }; box.value = 2; }
'''),
    "borrowed local": ("invalid_borrowed_record", BORROWED + '''
fn wrong(req: Body<Slice<u8>>): usize { const saved = req; return saved.body.length; }
'''),
    "nested borrow escape": ("invalid_borrowed_record", BORROWED + '''
type Wrap<T> = { readonly item: T; };
fn wrong(req: Wrap<Body<Slice<u8>>>): void {}
'''),
}


def verify(compiler, sources, work):
    options = ("--std", sources / "stdlib/std.xts", "--runtime-dir", sources / "src",
               "--cc", os.environ.get("XTSC_CC", "clang"))

    def run(*arguments, expected=0):
        result = subprocess.run([compiler, *arguments], cwd=work, capture_output=True, text=True, timeout=40)
        assert result.returncode == expected, (arguments, result.stdout, result.stderr, result.returncode)
        return result

    example = sources / "examples/generic-results.xts"
    run("fmt", "--check", example)
    assert run("run", example, "--release", "--no-cache", *options).stdout == "42\nnegative reading\n0\nmissing reading\n"

    entry, library = work / "main.xts", work / "library.xts"
    entry.write_text(PROGRAM)
    library.write_text(LIBRARY)
    expected = "42\ninvalid reading\nreading\n0\npresent null\nmissing\n"
    assert run("run", entry, "--release", "--no-cache", *options).stdout == expected
    split = ("run", entry, "--release", "--incremental", "--cache-dir", work / "cache", "--verbose", *options)
    cold = run(*split)
    assert cold.stdout == expected, cold.stdout
    compiled = re.search(r"^xtsc: module objects: 0 hit, ([1-9][0-9]*) compiled$", cold.stderr, re.M)
    assert compiled and int(compiled[1]) >= 2, cold.stderr
    warm = run(*split)
    assert warm.stdout == expected, warm.stdout
    assert f"xtsc: module objects: {compiled[1]} hit, 0 compiled" in warm.stderr, warm.stderr
    entry.write_text(PROGRAM + "\ntype Unrelated = { flag: boolean; };\n")
    changed = run(*split).stderr
    assert f"xtsc: module objects: {int(compiled[1]) - 1} hit, 1 compiled" in changed, changed

    http = work / "http-types.xts"
    http.write_text('''import { Request } from "http";
type Body = { readonly total: i32; };
fn typed(req: Request<Body>): i32 { return req.body.total; }
fn raw(req: Request<Slice<u8>>): usize { return req.body.length; }
''')
    run(http, "--check", "--json", *options)
    http.write_text(http.read_text() + '''
fn escape(req: Request<Body>): Request<Body> { return req; }
''')
    result = run(http, "--check", "--json", *options, expected=1)
    assert json.loads(result.stdout)["diagnostics"][0]["code"] == "invalid_borrowed_record", result.stdout

    abi = work / "abi.xts"
    abi.write_text(BOX + '''export fn readBox(box: Box<i32>): i32 { return box.value; }
export fn readScalar(input: i32): i32 { return input; }
''')
    result = run(abi, "--emit=decl", *options, expected=1)
    diagnostic, = json.loads(result.stdout)["diagnostics"]
    assert diagnostic["code"] == "unsupported_c_generic_export", diagnostic
    header = work / "abi.h"
    run(abi, "--emit=header", "-o", header, *options)
    public_abi = header.read_text()
    assert "readScalar" in public_abi and "readBox" not in public_abi, public_abi
    abi.write_text(BOX + 'declare fn readBox(box: Box<i32>): void;\n')
    result = run(abi, "--emit=c", "-o", work / "abi.c", *options, expected=1)
    diagnostic, = json.loads(result.stdout)["diagnostics"]
    assert diagnostic["code"] == "unsupported_c_generic_extern", diagnostic

    for name, (code, source) in INVALID.items():
        entry.write_text(source)
        result = run(entry, "--check", "--json", *options, expected=1)
        diagnostic, = json.loads(result.stdout)["diagnostics"]
        assert (diagnostic["code"], diagnostic["path"]) == (code, str(entry)), (name, diagnostic)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--bundle", type=Path)
    mode.add_argument("--compiler", type=Path)
    args = parser.parse_args()
    bundle = args.bundle.resolve() if args.bundle else None
    compilers = bundle_compilers(bundle) if bundle else (args.compiler.resolve(),)
    for compiler in compilers:
        with tempfile.TemporaryDirectory(prefix="xts-generics-") as directory:
            verify(compiler, bundle / "sources" if bundle else ROOT, Path(directory).resolve())
        print(f"{compiler.parent.name}: concrete layouts, Option/Result, HTTP requests, and incremental reuse passed")


if __name__ == "__main__":
    main()
