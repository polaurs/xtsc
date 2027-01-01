#!/usr/bin/env python3
"""Verify branch-local if bindings through the native compiler."""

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


PROGRAM = '''import { Result } from "result";
import { println } from "std";
import { parseInt } from "strings";

class Reader {
  calls: i32 = 0;

  read(text: string): Result<i32, u8> {
    this.calls++;
    return parseInt(text);
  }
}

fn show(reader: Reader, text: string): void {
  const parsed = "outer";
  if const parsed = reader.read(text); parsed.ok {
    println(parsed.value);
  } else if const retry = parseInt("7"); retry.ok {
    println(`error=${parsed.error}, retry=${retry.value}`);
  }
  println(parsed);
}

fn oldCondition(const: boolean): boolean {
  if const { return true; }
  return false;
}

fn main(): i32 {
  const reader = new Reader();
  show(reader, "42");
  show(reader, "12x");
  if (!oldCondition(true)) { return 1; }
  if (reader.calls != 2) { return 2; }
  return 0;
}
'''
EXPECTED = "42\nouter\nerror=2, retry=7\nouter\n"
ASYNC_PROGRAM = '''import * as os from "os";

async fn read(): Promise<i32> { return 42; }

async fn main(): Promise<i32> {
  if const value = await read(); value == 42 {
    await os.sleep(0);
    if (value == 42) { return 0; }
  }
  return 1;
}
'''
BAD = (
    ("if const scoped = parseInt(\"1\"); scoped.ok {} const escaped = scoped;", "unknown_value", None),
    ("if const x = parseInt(\"1\"); x.ok { const wrong = x.error; }", "invalid_union_field", None),
    ("if const x = parseInt(\"x\"); x.ok {} else { const wrong = x.value; }", "invalid_union_field", None),
    ("if const x = 5; x {}", "type_mismatch", None),
    ("if const x = 5 x == 5 {}", "parse_error", "expected semicolon"),
    ("if const x: i32; true {}", "parse_error", "expected equals sign"),
    ("if const x = 5; (x == 5) return;", "parse_error", "expected opening brace"),
)


def verify(compiler, sources, work):
    cc = os.environ.get("XTSC_CC", "clang")
    options = ("--std", sources / "stdlib/std.xts", "--runtime-dir", sources / "src", "--cc", cc)

    def run(*arguments, expected=0):
        result = subprocess.run([compiler, *arguments], cwd=work, capture_output=True, text=True, timeout=45)
        assert result.returncode == expected, (arguments, result.stdout, result.stderr, result.returncode)
        return result

    example = sources / "examples/if-initializer.xts"
    check_format(compiler, example, work)
    assert run("run", example, "--release", "--no-cache", *options).stdout == "42\nparse error 2\n"

    entry = work / "scope.xts"
    entry.write_text(PROGRAM)
    assert run("run", entry, "--release", "--no-cache", *options).stdout == EXPECTED
    split = ("run", entry, "--release", "--incremental", "--cache-dir", work / "cache", "--verbose", *options)
    cold = run(*split)
    compiled = re.search(r"^xtsc: module objects: 0 hit, ([1-9][0-9]*) compiled$", cold.stderr, re.M)
    assert cold.stdout == EXPECTED and compiled, cold
    warm = run(*split)
    assert warm.stdout == EXPECTED and f"module objects: {compiled[1]} hit, 0 compiled" in warm.stderr, warm

    async_entry = work / "suspension.xts"
    async_entry.write_text(ASYNC_PROGRAM)
    assert run("run", async_entry, "--release", "--no-cache", *options).stdout == ""

    invalid = work / "invalid.xts"
    for statement, code, message in BAD:
        invalid.write_text('import { parseInt } from "strings";\n' + f"fn main(): void {{ {statement} }}\n")
        report = json.loads(run(invalid, "--check", "--json", *options, expected=1).stdout)
        diagnostic, = report["diagnostics"]
        assert diagnostic["code"] == code, (statement, diagnostic)
        if message:
            assert message in diagnostic["message"], diagnostic


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--bundle", type=Path)
    source.add_argument("--compiler", type=Path)
    args = parser.parse_args()
    bundle = args.bundle.resolve(strict=True) if args.bundle else None
    compilers = bundle_compilers(bundle) if bundle else (args.compiler.resolve(strict=True),)
    sources = bundle / "sources" if bundle else ROOT
    for compiler in compilers:
        with tempfile.TemporaryDirectory(prefix="xts-if-initializer-") as directory:
            verify(compiler, sources, Path(directory).resolve())
        print(f"{compiler.parent.name}: if initializer scope, narrowing, async and cache passed")


if __name__ == "__main__":
    main()
