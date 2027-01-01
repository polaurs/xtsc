#!/usr/bin/env python3
"""Verify record shorthand and call-scoped records containing read-only slices."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from async_tcp_test import check_format
from bootstrap import ROOT
from self_host import bundle_compilers


REQUEST = '''type Head = { status: u32; };
type Request = { readonly head: Head; readonly body: Slice<u8>; };
'''

LIBRARY = REQUEST.replace("type ", "export type ") + '''
fn secondByte(body: Slice<u8>): u8 {
  if (body.length < 2) { return 0; }
  return body[1];
}

export fn item(req: Request): usize {
  if (req.head.status != 200 || secondByte(req.body) != 22) { return 0; }
  const body = req.body;
  return body.length;
}
'''

PROGRAM = '''import { Head, Request, item } from "./requests";

type Pair = { value: i32; other: i32; };

fn sum(pair: Pair): i32 { return pair.value + pair.other; }

fn forward(req: Request): usize { return item(req); }

fn main(): i32 {
  const value: i32 = 30;
  const other: i32 = 12;
  const pair: Pair = { other, value };
  if (sum(pair) != 42 || sum({ value, other: 12 }) != 42) { return 1; }
  const head: Head = { status: 200 };
  const body: Array<u8, 3> = [11, 22, 33];
  if (item({ head, body }) != 3 || forward({ body, head }) != 3) { return 2; }
  const indirect: (req: Request) => usize = item;
  if (indirect({ head, body }) != 3) { return 3; }
  return 0;
}
'''

INVALID = {
    "unknown shorthand": ("unknown_value", '''type Pair = { x: i32; y: i32; };
fn main(): void { const x: i32 = 1; const pair: Pair = { x, y }; }
'''),
    "duplicate shorthand": ("invalid_record_literal", '''type Pair = { x: i32; y: i32; };
fn main(): void { const x: i32 = 1; const pair: Pair = { x, x: 2 }; }
'''),
    "omitted required field": ("invalid_record_literal", '''type Pair = { x: i32; y: i32; };
fn main(): void { const x: i32 = 1; const pair: Pair = { x }; }
'''),
    "incorrect shorthand type": ("type_mismatch", '''type Pair = { x: i32; y: i32; };
fn main(): void { const x = true; const pair: Pair = { x, y: 1 }; }
'''),
    "mutable field": ("invalid_borrowed_record", REQUEST.replace("readonly body", "body")),
    "mutable slice field": ("invalid_borrowed_record", REQUEST.replace("Slice<u8>", "MutSlice<u8>")),
    "nested borrowed record": ("invalid_borrowed_record",
                               REQUEST + "type Wrapper = { readonly request: Request; };\n"),
    "borrowed local": ("invalid_borrowed_record", REQUEST + '''
fn use(req: Request): usize { const stored = req; return stored.body.length; }
'''),
    "borrowed return": ("invalid_borrowed_record", REQUEST + '''
fn use(req: Request): Request { return req; }
'''),
    "borrowed capture": ("unsupported_capture", REQUEST + '''
fn use(req: Request): () => usize { return () => req.body.length; }
'''),
    "async parameter": ("unsupported_async_signature", REQUEST + '''
async fn use(req: Request): Promise<usize> { return req.body.length; }
'''),
    "native parameter": ("invalid_borrowed_record", REQUEST + '''
declare fn use(req: Request): usize;
'''),
}


def verify(compiler, sources, work):
    def run(*args, expected=0):
        result = subprocess.run([compiler, *args], cwd=work, capture_output=True, text=True, timeout=40)
        assert result.returncode == expected, (args, result.stdout, result.stderr, result.returncode)
        return result

    options = ("--std", sources / "stdlib/std.xts", "--runtime-dir", sources / "src",
               "--cc", os.environ.get("XTSC_CC", "clang"))
    example = sources / "examples/borrowed-request.xts"
    check_format(compiler, example, work)
    assert run("run", example, "--release", "--no-cache", *options).stdout == "3\n"

    source = work / "main.xts"
    library = work / "requests.xts"
    source.write_text(PROGRAM)
    library.write_text(LIBRARY)
    run("run", source, "--release", "--no-cache", *options)
    split = ("run", source, "--release", "--incremental", "--cache-dir", work / "cache", "--verbose", *options)
    assert "module objects: 0 hit, 2 compiled" in run(*split).stderr
    assert "module objects: 2 hit, 0 compiled" in run(*split).stderr

    for mode in ("--emit=decl", "--emit=header"):
        result = run(library, mode, *options, expected=1)
        diagnostic, = json.loads(result.stdout)["diagnostics"]
        assert diagnostic["code"] == "unsupported_c_borrowed_record_export", (mode, diagnostic)

    for name, (code, text) in INVALID.items():
        source.write_text(text)
        result = run(source, "--check", "--json", *options, expected=1)
        diagnostic, = json.loads(result.stdout)["diagnostics"]
        assert (diagnostic["path"], diagnostic["code"]) == (str(source), code), (name, diagnostic)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--bundle", type=Path)
    mode.add_argument("--compiler", type=Path)
    args = parser.parse_args()
    bundle = args.bundle.resolve() if args.bundle else None
    compilers = bundle_compilers(bundle) if bundle else (args.compiler.resolve(),)
    for compiler in compilers:
        with tempfile.TemporaryDirectory(prefix="xts-borrowed-records-") as directory:
            verify(compiler, bundle / "sources" if bundle else ROOT, Path(directory).resolve())
        print(f"{compiler.parent.name}: shorthand, synchronous borrowed records, and lifetime diagnostics passed")


if __name__ == "__main__":
    main()
