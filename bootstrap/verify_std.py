#!/usr/bin/env python3
"""Compile and run the bundled math API and nullable println overloads."""

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

from bootstrap import ROOT
from self_host import bundle_compilers


PROGRAM = '''import * as std from "std";
import { fmod, sqrt } from "std";

fn main(): i32 {
  std.println(sqrt(81));
  std.println(fmod(7.5, 2));
  std.println(std.abs(-4.5));
  std.println(1 / std.abs(-0));
  std.println(std.abs(-2147483647 as i32));
  std.println(std.floor(-1.5));
  std.println(std.ceil(-1.5));
  std.println(std.round(2.5));
  std.println(std.trunc(-1.9));
  std.println(std.min(3, -2));
  std.println(std.max(3, -2));
  std.println(std.pow(2, 10));
  std.println(std.exp(0));
  std.println(std.log(1));
  std.println(std.log2(8));
  std.println(std.log10(1000));
  std.println(std.sin(0));
  std.println(std.cos(0));
  std.println(std.tan(0));
  std.println(std.asin(1));
  std.println(std.acos(1));
  std.println(std.atan(1));
  std.println(std.atan2(1, 1));
  std.println(std.hypot(3, 4));
  std.println(std.cbrt(27));
  std.println(std.sqrt(-1));
  std.println(std.log(0));
  std.println(std.fmod(1, 0));
  std.println(std.round(-2.5));
  std.println(1 / std.round(-0.4));
  std.println(std.min(std.sqrt(-1), 3));
  std.println(std.max(std.sqrt(-1), 3));
  return 0;
}
'''

EXPECTED = b'''9
1.5
4.5
Infinity
2147483647
-2
-1
3
-1
-2
3
1024
1
0
3
3
0
1
0
1.5707963267948966
0
0.7853981633974483
0.7853981633974483
5
3
NaN
-Infinity
NaN
-3
-Infinity
3
3
'''

ABS_MINIMUM = '''import * as std from "std";
fn main(): i32 {
  return std.abs(-2147483648 as i32);
}
'''


def run(command, env):
    return subprocess.run(command, cwd=ROOT, env=env, capture_output=True, timeout=60)


def verify_nullable_println(compiler, directory, env, stdlib, runtime_dir):
    directory.mkdir()
    source = directory / "print.xts"
    alternate = directory / "std.xts"
    def execute(text, expected, std=stdlib):
        source.write_text(text)
        for flags in ([], ["--release", "--incremental", "--cache-dir", directory / "cache"]):
            result = run([compiler, "run", source, "--std", std, "--runtime-dir", runtime_dir,
                          "--cc", env.get("XTSC_CC", "clang"), *flags], env)
            assert (result.returncode, result.stdout, result.stderr) == (0, expected, b""), result

    imports = 'import * as std from "std";\nimport { println } from "std";\n'
    scalars = [
        ("string", '""', ""), ("boolean", "false", "false"), ("number", "0.25", "0.25"),
        ("i32", "-2", "-2"), ("u32", "4000000000", "4000000000"), ("u8", "0", "0"), ("usize", "17", "17"),
    ]
    definitions = ['fn test' + kind + '(v?: ' + kind + '): void { println(v); }'
                   for kind, _, _ in scalars]
    calls = ['test' + kind + '(); test' + kind + '(' + value + ');' for kind, value, _ in scalars]
    actual = imports + "\n".join(definitions) + """
class Counter {
  calls: i32 = 0;
  read(value?: i32): i32 | null { this.calls++; return value; }
}
fn main(): void {
  std.println();
  std.println(null);
""" + "\n".join(calls) + """
  const counter = new Counter();
  std.println(counter.read(0));
  std.println(counter.read());
  std.println(counter.calls);
}
"""
    expected = "\nnull\n" + "".join("null\n" + out + "\n" for _, _, out in scalars) + "0\nnull\n2\n"
    execute(actual, expected.encode())

    # Both lifted branches run the selected module's actual exported implementation.
    custom = """export fn println(text: string): void { writeStdout("text=", false); writeStdout(text, true); }
export fn println(n: i32): void { writeStdout("int=", false); writeStdout(n, true); }
"""
    alternate.write_text(custom)
    program = imports + """fn pick(v?: i32): i32 | null { return v; }
fn main(): void { println(null); std.println(pick(0)); std.println(pick()); }"""
    execute(program, b"text=null\nint=0\ntext=null\n", alternate)
    alternate.write_text(custom + 'export fn println(n: i32 | null): void { writeStdout("exact", true); }')
    execute(program, b"exact\nexact\nexact\n", alternate)

    for module, text, error in [
        (custom + 'export fn println(n: i32 | null): void {}\nexport fn println(n: string | null): void {}',
         imports + 'fn main(): void { println(null); }', "ambiguous_overload"),
        ('export declare fn println(value: string): void;',
         imports + 'fn main(): void { println(null); }', "unsafe_required"),
        ('export fn println(n: i32): void {}',
         imports + 'fn main(): void { println(null); }', "argument_type"),
        ('export fn println(n: i32): void {}\nexport declare fn println(value: string): void;',
         imports + 'fn main(): void { println(null); }', "no_overload"),
        (custom, 'fn println(n: string): void {} fn main(): void { println(null); }', "argument_type"),
        (custom, imports + 'fn f(x?: number): void { println(x); }', "no_overload"),
        (custom, imports + 'type R = { x: i32; }; fn f(x?: R): void { println(x); }', "no_overload"),
        # Preserve the innermost failure. Retrying that same subtree at each
        # outer println would make checking this small program exponential.
        (custom, imports + 'type R = { x: i32; }; fn f(r: R): void { '
         + "println(" * 32 + "r" + ")" * 32 + "; }", "no_overload"),
    ]:
        alternate.write_text(module)
        source.write_text(text)
        result = run([compiler, "--check", "--json", source, "--std", alternate], env)
        assert result.returncode == 1 and json.loads(result.stdout)["diagnostics"][0]["code"] == error, result
    print("Verified direct, nullable and overridden println overloads in whole and split builds")


def verify(compiler, directory, name, env, stdlib, runtime_dir):
    source = directory / f"{name}.xts"
    source.write_text(PROGRAM)
    checked = run([compiler, source, "--check", "--json", "--std", stdlib], env=env)
    assert checked.returncode == 0 and checked.stderr == b"", checked
    assert b'"success":true' in checked.stdout, checked.stdout

    binary = directory / name
    built = run([
        compiler, source, "--std", stdlib, "--runtime-dir", runtime_dir,
        "--cc", os.environ.get("XTSC_CC", "clang"), "--no-cache", "-o", binary,
    ], env)
    assert built.returncode == 0 and built.stderr == b"", built
    executed = run([binary], env)
    assert executed.returncode == 0 and executed.stdout == EXPECTED and executed.stderr == b"", executed

    minimum = directory / f"{name}-abs-minimum.xts"
    minimum.write_text(ABS_MINIMUM)
    binary = directory / f"{name}-abs-minimum"
    built = run([
        compiler, minimum, "--std", stdlib, "--runtime-dir", runtime_dir,
        "--cc", os.environ.get("XTSC_CC", "clang"), "--no-cache", "-o", binary,
    ], env)
    assert built.returncode == 0 and built.stderr == b"", built
    trapped = run([binary], env)
    assert trapped.returncode != 0 and b"integer overflow" in trapped.stderr and not trapped.stdout, trapped
    print(f"Verified math API with {name}")
    verify_nullable_println(compiler, directory / f"{name}-println", env, stdlib, runtime_dir)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--compiler", type=Path)
    source.add_argument("--bundle", type=Path, help="verify stage2 and stage3 from a bootstrap bundle")
    args = parser.parse_args()
    if args.compiler is None and args.bundle is None:
        parser.error("one of --compiler or --bundle is required")
    env = dict(os.environ)
    env.pop("XTSC_CACHE_DIR", None)
    with tempfile.TemporaryDirectory(prefix="xts-stdlib-verify-") as temporary:
        directory = Path(temporary)
        env["TMPDIR"] = temporary
        if args.bundle:
            bundle = args.bundle.resolve()
            stage2, stage3 = bundle_compilers(bundle)
            sources = bundle / "sources"
            stdlib = sources / "stdlib/std.xts"
            runtime_dir = sources / "src"
            verify(stage2, directory, "stage2", env, stdlib, runtime_dir)
            verify(stage3, directory, "stage3", env, stdlib, runtime_dir)
        else:
            verify(
                args.compiler.resolve(),
                directory,
                "compiler",
                env,
                ROOT / "stdlib/std.xts",
                ROOT / "src",
            )


if __name__ == "__main__":
    main()
