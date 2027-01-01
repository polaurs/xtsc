#!/usr/bin/env python3
"""Exercise static generic calls, incremental rebuilds, and a typed HTTP pipeline."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from bootstrap import ROOT
from async_tcp_test import WINDOWS, check_format, server_stdio, traced_server
from self_host import bundle_compilers
from verify_http_router import request


LIBRARY = """export fn identity<T>(value: T): T { return value; }
"""

FORWARD = """import { identity } from "./library";

export fn forward(value: i32): i32 { return identity(value); }
"""

PROGRAM = """import { identity } from "./library";
import { forward } from "./forward";
import * as std from "std";

fn main(): i32 {
  const value: i32 = 42;
  const inferred = identity(value);
  const explicit = identity<string>("static");
  std.println(inferred);
  std.println(forward(inferred));
  std.println(explicit);
  return 0;
}
"""

EXPECTED = "42\n42\nstatic\n"
PIPE_CALL = "pipe(req.body, decode, validate)"
BAD_PIPE = """fn wrongInput(value: string): Result<Count, InputError> {
  return { ok: true, value: { value: 1 } };
}

"""

INSTANCE_BEHAVIOR = """import * as std from "std";

type Body = { readonly bytes: Slice<u8>; };

fn apply<T>(value: T, callback: (value: T) => usize): usize { return callback(value); }
fn length(body: Body): usize { return body.bytes.length; }
fn forward(body: Body): usize { return apply(body, length); }

fn make<T>(value: T): () => T { return () => value; }

fn repeat<T>(value: T, remaining: i32): T {
  if (remaining == 0) {
    std.println(value);
    return value;
  }
  return repeat<T>(value, remaining - 1);
}

fn main(): i32 {
  const bytes: Array<u8, 1> = [42];
  if (forward({ bytes }) != 1) { return 1; }
  const number = make(42 as i32);
  const text = make("captured");
  repeat(number(), 4);
  repeat(text(), 3);
  return 0;
}
"""

INVALID_CALLS = {
    "conflicting_type_arguments": """fn same<T>(left: T, right: T): T { return left; }
fn main(): i32 { return same(42 as i32, "three"); }
""",
    "cannot_infer_type_arguments": """fn phantom<T>(): i32 { return 0; }
fn main(): i32 { return phantom(); }
""",
    "invalid_borrowed_record": """type Body = { readonly bytes: Slice<u8>; };
fn identity<T>(value: T): T { return value; }
fn escape(body: Body): usize { return identity(body).bytes.length; }
""",
    "unsupported_capture": """type Body = { readonly bytes: Slice<u8>; };
fn capture<T>(body: T, callback: (value: T) => usize): () => usize { return () => callback(body); }
fn length(body: Body): usize { return body.bytes.length; }
fn escape(body: Body): () => usize { return capture(body, length); }
""",
    "generic_instantiation_depth": """type Box<T> = { readonly content: T; };
fn grow<T>(value: T): i32 {
  const next: Box<T> = { content: value };
  return grow(next);
}
fn main(): i32 { return grow(42 as i32); }
""",
}


def verify(compiler, sources, work, *, http):
    options = ("--std", sources / "stdlib/std.xts", "--runtime-dir", sources / "src",
               "--cc", os.environ.get("XTSC_CC", "clang"))

    def run(*arguments, expected=0):
        result = subprocess.run([compiler, *arguments], cwd=work, capture_output=True,
                                text=True, timeout=40)
        assert result.returncode == expected, (arguments, result.stdout, result.stderr, result.returncode)
        return result

    entry = work / "main.xts"
    library = work / "library.xts"
    entry.write_text(PROGRAM, encoding="utf-8")
    library.write_text(LIBRARY, encoding="utf-8")
    (work / "forward.xts").write_text(FORWARD, encoding="utf-8")
    check = json.loads(run(entry, "--check", "--json", *options).stdout)
    assert check["success"] and not check["diagnostics"], check
    hints = {hint["label"] for hint in check["hints"] if hint["path"] == str(entry)}
    assert {": i32", ": string"} <= hints, check
    assert run("run", entry, "--release", "--no-cache", *options).stdout == EXPECTED

    split = ("run", entry, "--release", "--incremental", "--cache-dir", work / "cache",
             "--verbose", *options)
    cold = run(*split)
    compiled = re.search(r"^xtsc: module objects: 0 hit, ([1-9][0-9]*) compiled$", cold.stderr, re.M)
    assert cold.stdout == EXPECTED and compiled and int(compiled[1]) >= 3, cold
    warm = run(*split)
    assert warm.stdout == EXPECTED and f"module objects: {compiled[1]} hit, 0 compiled" in warm.stderr, warm

    # A change to the defining template must invalidate all affected instances.
    changed_library = LIBRARY.replace("return value;", 'std.println("changed"); return value;')
    library.write_text('import * as std from "std";\n\n' + changed_library, encoding="utf-8")
    edited = run(*split)
    assert edited.stdout == "changed\nchanged\n42\nchanged\n42\nstatic\n", edited

    behavior = work / "behavior.xts"
    behavior.write_text(INSTANCE_BEHAVIOR, encoding="utf-8")
    for flags in (("--no-cache",), ("--incremental", "--cache-dir", work / "behavior-cache")):
        result = run("run", behavior, "--release", *flags, *options)
        assert result.stdout == "42\ncaptured\n", result

    example = sources / "examples/http-typed-pipeline.xts"
    program = example.read_text(encoding="utf-8")
    assert PIPE_CALL in program
    check_format(compiler, example, work)
    server = work / ("server.exe" if WINDOWS else "server")
    links = [arg for helper in server_stdio(work) for arg in ("--link", helper)] if http else []
    run(example, "--release", "--no-cache", *options, *links, "-o", server)
    explicit = work / "explicit.xts"
    explicit_call = "pipe<Slice<u8>, i32, Count, InputError>(req.body, decode, validate)"
    explicit.write_text(program.replace(PIPE_CALL, explicit_call, 1), encoding="utf-8")
    run(explicit, "--check", "--json", *options)

    invalid = work / "invalid.xts"
    mismatch = program.replace("fn postCount(", BAD_PIPE + "fn postCount(")
    invalid.write_text(mismatch.replace(PIPE_CALL, "pipe(req.body, decode, wrongInput)", 1), encoding="utf-8")
    result = json.loads(run(invalid, "--check", "--json", *options, expected=1).stdout)
    diagnostic, = result["diagnostics"]
    assert diagnostic["path"] == str(invalid), diagnostic
    line = invalid.read_text(encoding="utf-8").splitlines()[diagnostic["line"] - 1]
    assert "pipe(req.body, decode, wrongInput)" in line, diagnostic

    for code, source in INVALID_CALLS.items():
        invalid.write_text(source, encoding="utf-8")
        report = json.loads(run(invalid, "--check", "--json", *options, expected=1).stdout)
        diagnostic, = report["diagnostics"]
        assert (diagnostic["code"], diagnostic["path"]) == (code, str(invalid)), diagnostic

    if http:
        with traced_server(server, work) as (port, _):
            request(port, "POST", "/count", 201, b"42", expected=b"accepted 42")
            request(port, "POST", "/count", 400, b"4x", expected=b"expected a decimal integer")
            request(port, "POST", "/count", 400, b"1001", expected=b"count must be between 1 and 1000")
            request(port, "POST", "/count", 400, b"\xff", expected=b"invalid UTF-8")
            request(port, "GET", "/count", 405)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--bundle", type=Path)
    source.add_argument("--compiler", type=Path)
    parser.add_argument("--no-http", action="store_true", help="compile the server without opening a loopback socket")
    args = parser.parse_args()
    bundle = args.bundle.resolve(strict=True) if args.bundle else None
    compilers = bundle_compilers(bundle) if bundle else (args.compiler.resolve(strict=True),)
    sources = bundle / "sources" if bundle else ROOT
    for compiler in compilers:
        with tempfile.TemporaryDirectory(prefix="xts-generic-functions-") as directory:
            verify(compiler, sources, Path(directory).resolve(), http=not args.no_http)
        http_result = "HTTP pipeline" if not args.no_http else "HTTP pipeline compilation"
        print(f"{compiler.parent.name}: static generic calls, cache invalidation, and {http_result} passed")


if __name__ == "__main__":
    main()
