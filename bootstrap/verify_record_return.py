#!/usr/bin/env python3
"""Verify independent field lifetimes in synchronous XTS record and union results."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from async_tcp_test import LINK_LIBS, cache_transitions, check_format, sanitizer_flags, toolchain
from self_host import bundle_compilers

MIXED = '''import { bytes } from "std";
import { Result } from "res";
type Mixed = { readonly name: string; readonly body: bytes.Buffer; };
fn mixed(n: i32): Mixed {
  const raw: Array<u8, 3> = [5, 0, 8];
  return { body: bytes.from(raw), name: n.toString() };
}
fn wrapped<T>(i: i32, x: T): Result<string, T> {
  if (i < 0) { return { ok: false, error: x }; }
  return { ok: true, value: `x-${i}` };
}
fn both(n: i32): Result<string, string> {
  if (n == 0) { return { ok: false, error: `error${n}` }; }
  return { ok: true, value: `ok${n}` };
}
fn work(): void {
  const m = mixed(123);
  const alias = ((m));
  const data = alias.body;
  std.println(m.name.length + data.length);
  std.println(bytes.at(data, 2)!);
  const w = wrapped(123, "hello");
  if (w.ok) { std.println(w.value.length); }
  for (let i: i32 = 0; i < 2; i++) {
    const r = both(i);
    if (r.ok) { std.println(r.value.length); } else { std.println(r.error.length); }
  }
}
async fn main(): Promise<void> { work(); }
'''

LIB = '''export type Pair = { readonly keep: string; readonly temp: string; };
export fn pair(i: i32): Pair {
  return { temp: `temp-${i}`, keep: `keep-${i}` };
}
'''

# Only keep escapes. Access order, literal order and declaration order differ.
PARTIAL = '''import { pair } from "./lib";
fn work(): usize {
  let saved = "";
  let total: usize = 0;
  for (let i: i32 = 0; i < 100; i++) {
    const p = pair(i);
    const alias = ((p));
    const copy = ((alias.keep));
    if (i == 12) { saved = ((copy)); }
    total = total + alias.temp.length;
  }
  std.println(saved);
  return total;
}
fn main(): void { std.println(work()); }
'''

ESCAPE = '''import { pair, Pair } from "./lib";
fn keep(p: Pair): () => string { return () => p.keep; }
fn pass(p: Pair): Pair { return p; }
fn indirect(make: (i: i32) => Pair): Pair { return make(15); }
fn outer(): Pair {
  const both = pair(41);
  const a = ((both));
  return ((a));
}
fn main(): void {
  let saved = pair(1);
  let get = keep(saved);
  {
    const p = pair(11);
    saved = ((p));
    get = keep(pair(12));
  }
  const q = pass(pair(13));
  const f = indirect(pair);
  std.println(saved.temp);
  std.println(get());
  std.println(q.keep);
  std.println(f.temp);
  std.println(outer().keep);
}
'''

# Interpolate a digit to test actual local ownership at 64 and 65 UTF-16 units.
LONG = '''import { prof } from "std";
type Names = { first: string; last: string; };
fn names(n: i32): Names { return { first: `S63${n}`, last: `S64${n}` }; }
fn work(): i32 {
  for (let i: i32 = 0; i < 3; i++) {
    const p = names(i);
    if (p.first.length != 64 || p.last.length != 65) { return 1; }
    if (prof.memory().heapUsed != 130) { return 2; }
    if (i == 0) { continue; }
    if (i == 1) { break; }
  }
  if (prof.memory().heapUsed != 0) { return 3; }
  const tail = names(3);
  if (tail.last.length == 65) { return 0; }
  return 4;
}
fn main(): i32 { return work(); }
'''.replace("S63", "🌲" * 31 + "x").replace("S64", "🌲" * 32)


def wide(count):
    """Reading a later field must not extend the lifetime of earlier ones."""
    fields = " ".join(f"readonly f{i}: string;" for i in range(count))
    values = ", ".join(f"f{i}: `{i}-${{i}}`" for i in reversed(range(count)))
    lengths = " + ".join(f"row.f{i}.length" for i in range(count))
    source = f"""type Wide = {{ {fields} }};
fn make(i: i32): Wide {{ return {{ {values} }}; }}
fn main(): void {{
  let total: usize = 0;
  for (let i: i32 = 0; i < 10; i++) {{
    const row = make(i);
    total = total + {lengths};
  }}
  std.println(total);
}}
"""
    sizes = [sum(len(f"{i}-{j}") for j in range(10)) for i in range(count)]
    retained = 2 * sum(sizes[8:])
    return source, f"{sum(sizes)}\n".encode(), retained, retained


def verify(compiler, bundle, root, sanitize):
    env = dict(os.environ, ASAN_OPTIONS="detect_stack_use_after_return=1")

    def run(*args, status=0):
        result = subprocess.run(args, env=env, cwd=root, timeout=90, capture_output=True)
        assert result.returncode == status, (args, result.returncode, result.stdout[:500], result.stderr[:1400])
        return result

    def check(output, allocated, used):
        result = run(exe)
        assert result.stdout == output, (result.stdout, output)
        stats = json.loads(result.stderr)
        memory = stats["memory"]
        assert stats["gc"]["cycles"] == 0 and not any(stats["resources"].values()), stats
        if allocated is None:
            # Escaping fields stay live. Closure environment layout is private.
            assert memory["allocatedBytes"] >= memory["heapUsed"] >= used, stats
        else:
            assert (memory["allocatedBytes"], memory["heapUsed"]) == (allocated, used), stats
        if not used:
            assert memory["heapCapacity"] == 0, stats

    entry, lib = root / "main.xts", root / "lib.xts"
    exe, emitted = root / "test.exe", root / "test.c"
    example = bundle / "sources/examples/record-return.xts"
    check_format(compiler, example, root)
    lib.write_text(LIB)
    for mode in ("--emit=decl", "--emit=header", "--emit=obj", "--emit=dylib"):
        out = "lib.d.xts" if mode == "--emit=decl" else "native"
        denied = run(compiler, lib, mode, "-o", out, status=1)
        assert json.loads(denied.stdout)["diagnostics"][0]["code"] == "unsupported_c_export", denied.stdout
    short = example.read_text(encoding="utf8")
    for source, stdout, allocated, used in [
        (short, b"10777780\n", 0, 0),
        (MIXED, b"6\n8\n5\n6\n3\n", 0, 0),
        (LONG, b"", 390, 0),
        wide(8), wide(9), wide(12),
        (PARTIAL, b"keep-12\n690\n", 1380, 1380),
        (ESCAPE, b"temp-11\nkeep-12\nkeep-13\ntemp-15\nkeep-41\n", None, 164),
    ]:
        entry.write_text(source, encoding="utf8")
        for flags in ([], ["--incremental"]):
            run(compiler, entry, "--metrics", "--release", "--no-cache", *flags, "-o", exe)
            check(stdout, allocated, used)
        if sanitize:
            native = bundle / "sources/src"
            run(compiler, entry, "--metrics", "--emit=c", "-o", emitted)
            run(toolchain(bundle), *sanitizer_flags(), "-I", native, "-I", native / "runtime",
                emitted, *LINK_LIBS, "-o", exe)
            check(stdout, allocated, used)

    # A body-only edit removes the hidden producer, then brings it back.
    # Keep the caller and the public record layout unchanged throughout.
    entry.write_text(PARTIAL)
    fixed = LIB.replace("`temp-${i}`", '"fixed"').replace("`keep-${i}`", '"saved"')
    for source, state in cache_transitions(LIB, fixed):
        lib.write_text(source)
        build = run(compiler, entry, "--incremental", "--cache-dir", root / "cache",
                    "--verbose", "--metrics", "-o", exe)
        assert f"C/ABI cache {state}".encode() in build.stderr, build.stderr
        if source == LIB:
            check(b"keep-12\n690\n", 1380, 1380)
        else:
            check(b"saved\n500\n", 0, 0)
    print(f"{compiler.parent.name}: field lifetimes, union arms, generic calls, escapes and cache passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("requires Python assertions enabled")
    bundle = args.bundle.resolve(strict=True)
    for compiler in bundle_compilers(bundle):
        with tempfile.TemporaryDirectory(prefix="xts record return ") as work:
            verify(compiler, bundle, Path(work).resolve(), args.sanitize)
