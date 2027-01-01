#!/usr/bin/env python3
"""Exercise nullable values, optional calls and narrowing through native compiler entry points."""
import argparse
import json
import os
import signal
from pathlib import Path
import subprocess
import tempfile

from async_tcp_test import check_format
from self_host import bundle_compilers


LIB = """export fn fallback(value: i32 | null, other?: i32): i32 {
  if (value != null) { return value; }
  if (other != null) { return other; }
  return -1;
}

export fn maybe(flag: boolean): boolean | null {
  if (flag) { return false; }
  return null;
}

export class Counter {
  value: i32 = 0;
  constructor(start?: i32) { if (start != null) { this.value = start; } }
  read(extra?: i32): i32 {
    if (extra == null) { return this.value; }
    return this.value + extra;
  }
}

export fn alias(value?: Counter): Counter | null { return value; }
"""

PROGRAM = """import { fallback, maybe, Counter, alias } from "./lib";
fn main(): i32 {
  if (fallback(0) != 0 || fallback(null) != -1 || fallback(null, 42) != 42) { return 1; }
  if (fallback(null, null) != -1) { return 2; }
  const no = maybe(true);
  if (no == null) { return 3; }
  if (no) { return 4; }
  if (maybe(false) != null) { return 5; }
  const counter = new Counter();
  const same = alias(counter);
  if (same == null) { return 6; }
  same.value = 12;
  if (counter.read() != 12 || counter.read(null) != 12 || counter.read(3) != 15) { return 7; }
  if (alias() != null || new Counter(8).read() != 8) { return 8; }
  return 0;
}
"""


ASSERT_LIB = """export class Probe {
  count: i32 = 0;
  next(): i32 | null { this.count++; return 0; }
}
export fn same(probe?: Probe): Probe { return probe!; }
export fn requireCount(value?: i32): i32 {
  return value
    !;
}
"""
ASSERT_MAIN = """import { Probe, same } from "./assert-lib";
import * as std from "std";
import { println } from "std";
fn printFlag(value?: boolean): void { println(value); }
fn printText(value?: string): void { std.println(value); }
fn main(): i32 {
  const probe = new Probe();
  if (probe.next()! != 0 || probe.count != 1) { return 1; }
  const alias = same(probe);
  alias.count++;
  if (probe.count != 2) { return 2; }
  const skip: i32 | null = null;
  if (false && skip! == 0) { return 3; }
  if (!(true || skip! == 0)) { return 4; }
  println(probe.next());
  if (probe.count != 3) { return 5; }
  printFlag(false);
  printFlag();
  printText("");
  printText();
  std.println(null);
  std.println();
  return 0;
}
"""


def verify(compiler, sources, directory):
    def run(*args, expect=0):
        result = subprocess.run([compiler, *args], cwd=directory, capture_output=True, text=True, timeout=60)
        assert result.returncode == expect, (args, result.stdout, result.stderr)
        return result.stdout

    options = ["--std", sources / "stdlib/std.xts", "--runtime-dir", sources / "src",
               "--cc", os.environ.get("XTSC_CC", "clang")]
    example = sources / "examples/nullable.xts"
    assert run("run", example, *options) == "(missing)\n(missing)\n\npresent\n0\n7\n"
    check_format(compiler, example, directory)
    (directory / "lib.xts").write_text(LIB)
    main = directory / "main.xts"
    main.write_text(PROGRAM)
    split = ["--release", "--incremental", "--cache-dir", directory / "cache"]
    for flags in ([], ["--release"], split, split):
        assert run("run", main, *options, *flags) == ""
    example = sources / "examples/non-null.xts"
    assert run("run", example, *options) == "1\nnull\nnull\n"
    check_format(compiler, example, directory)
    (directory / "assert-lib.xts").write_text(ASSERT_LIB)
    main.write_text(ASSERT_MAIN)
    for flags in ([], ["--release"], split, split):
        assert run("run", main, *options, *flags) == "0\nfalse\nnull\n\nnull\nnull\n\n"
    main.write_text('import { requireCount } from "./assert-lib"; fn main(): i32 { return requireCount(); }')
    line = ASSERT_LIB.splitlines().index("    !;") + 1
    for flags in ([], ["--release"], split):
        result = subprocess.run([compiler, "run", main, *options, *flags], cwd=directory,
                                capture_output=True, text=True, timeout=60)
        # Windows propagates the native abort code. Unix reports a signal.
        expected_exit = 0xC0000409 if os.name == "nt" else 128 + signal.SIGABRT
        assert result.returncode == expected_exit, (result.returncode, result.stderr)
        assert f"assert-lib.xts line {line}: non-null assertion failed" in result.stderr, result.stderr
        assert not result.stdout, result.stdout
    for operand in ("null", "nothing()"):
        main.write_text(f"fn nothing(): void {{}} fn main(): void {{ {operand}!; }}")
        data = json.loads(run("--check", "--json", main, "--std", options[1], expect=1))
        diagnostic, = data["diagnostics"]
        assert diagnostic["code"] == "invalid_non_null_assertion", diagnostic
        assert main.read_text()[diagnostic["start"]:diagnostic["end"]] == "!", diagnostic
    for source in (
        "fn f(x: string | null): string { return x; }",
        "fn f(x: i32): void {} fn main(): void { f(null); }",
        "fn f(x: i32 | null): void {} fn main(): void { f(); }",
        "fn f(x?: string, y: i32): void {}",
        "fn f(x?: i32): void {} fn main(): void { f(1, 2); }",
        "fn f(x?: i32): i32 { if (x == null) { return x; } return x; }",
        "fn f(x?: i32): void {} fn main(): void { f(undefined); }",
    ):
        main.write_text(source)
        doc = json.loads(run("--check", "--json", main, "--std", options[1], expect=1))
        assert not doc["success"] and doc["diagnostics"][0]["path"] == str(main), doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    bundle = parser.parse_args().bundle.resolve(strict=True)
    for compiler in bundle_compilers(bundle):
        with tempfile.TemporaryDirectory(prefix="xts-nullable-") as tmp:
            verify(compiler, bundle / "sources", Path(tmp).resolve())
        print(f"{compiler.parent.name}: nullable values, optional arity, aliasing, guards and split calls passed")


if __name__ == "__main__":
    main()
