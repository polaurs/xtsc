#!/usr/bin/env python3
"""Check independent lifetimes of local arrow environments and shared cells."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from async_tcp_test import LINK_LIBS, check_format, sanitizer_flags, toolchain
from self_host import bundle_compilers

LOCAL = """fn readParam<T>(value: T): T {
  const read = () => value;
  const alias = (((read)));
  return ((alias))();
}
fn count(input: i32): i32 {
  let n = input;
  const read = () => n;
  const next = (): i32 => { n++; return n; };
  const one = ((next));
  const two = (one);
  two();
  n = n + 1;
  if (one() != read()) { return 0; }
  return read();
}
fn main(): void {
  std.println(count(39));
  std.println(readParam(7 as i32));
  std.println(readParam("text"));
  for (let i: i32 = 0; i < 3; i++) {
    const at = () => i;
    if (at() == 1) { continue; }
    std.println(at());
  }
}
"""

# One environment can be local even if its mutable cell must survive.
SHARED = """fn share(start: i32): () => i32 {
  let n = start;
  const local = (): i32 => { n++; return n; };
  const keep = () => n;
  const alias = (((keep)));
  local();
  return ((alias));
}
fn main(): void {
  const a = share(41);
  const b = share(7);
  std.println(a());
  std.println(b());
}
"""

NESTED = """fn factory(input: i32): () => i32 {
  const outer = () => () => input;
  return outer();
}
fn main(): void {
  const a = factory(42);
  const b = factory(8);
  std.println(a());
  std.println(b());
}
"""

CAPTURED_ALIAS = """fn factory(input: i32): () => i32 {
  const get = () => input;
  const alias = ((get));
  return () => alias();
}
fn main(): void {
  const a = factory(42);
  const b = factory(8);
  std.println(a());
  std.println(b());
}
"""

WRAPPED = """type Wrapped = { readonly f: () => i32; };
fn make(n: i32): Wrapped {
  const f = () => n;
  return { f };
}
fn main(): void {
  const a = make(41);
  const b = make(42);
  std.println(a.f());
  std.println(b.f());
}
"""

SAVED = """fn main(): void {
  let saved: () => i32 = (): i32 => 0;
  for (let i: i32 = 0; i < 4; i++) {
    const n = i + 41;
    const get = () => n;
    if (i == 1) { saved = ((get)); }
  }
  std.println(saved());
}
"""

ADDRESS = """fn main(): void {
  let n: i32 = 41;
  const get = () => n;
  unsafe(() => {
    const p = addressOf(((n)));
    ptrWrite(p, 42);
  });
  std.println(get());
}
"""

LIB = """fn invoke(cb: () => i32): i32 { return cb(); }
export fn test(n: i32): i32 {
  const get = () => n;
  return get();
}
"""


def wide(size):
    names = [f"x{i}" for i in range(size)]
    bindings = "".join(f"  const {name}: i32 = 1;\n" for name in names)
    return "fn main(): void {\n" + bindings + "  const get = () => " + " + ".join(names) + ";\n  std.println(get());\n}\n"


def verify(compiler, bundle, root, sanitize):
    env = dict(os.environ, ASAN_OPTIONS="detect_stack_use_after_return=1")

    def run(*args):
        result = subprocess.run(args, env=env, cwd=root, timeout=90, capture_output=True)
        assert result.returncode == 0, (args, result.returncode, result.stdout[:500], result.stderr[:1400])
        return result

    def check(name, output, objects):
        result = run(exe)
        assert result.stdout == output, (name, result.stdout, output)
        stats = json.loads(result.stderr)
        memory = stats["memory"]
        assert memory["objectAllocations"] == objects, (name, stats)
        if not objects:
            assert not any(memory[key] for key in ("heapUsed", "heapCapacity", "allocatedBytes")), (name, stats)
        assert stats["gc"]["cycles"] == 0 and not any(stats["resources"].values()), (name, stats)

    entry, lib = root / "main.xts", root / "lib.xts"
    exe, emitted = root / "test.exe", root / "test.c"
    example = bundle / "sources/examples/local-closure.xts"
    check_format(compiler, example, root)
    loop = example.read_text(encoding="utf8")
    for name, source, stdout, objects in [
        ("loop", loop, b"124999750000\n", 0),
        ("async entry", loop.replace("fn main(): void", "async fn main(): Promise<void>"), b"124999750000\n", 0),
        ("local", LOCAL, b"42\n7\ntext\n0\n2\n", 0),
        ("shared", SHARED, b"42\n8\n", 4),
        ("nested", NESTED, b"42\n8\n", 4),
        ("captured alias", CAPTURED_ALIAS, b"42\n8\n", 8),
        ("record shorthand", WRAPPED, b"41\n42\n", 4),
        ("saved", SAVED, b"42\n", 8),
        ("address", ADDRESS, b"42\n", 1),
        ("limit", wide(32), b"32\n", 0),
        ("over limit", wide(33), b"33\n", 34),
    ]:
        entry.write_text(source, encoding="utf8")
        for flags in ([], ["--incremental"]):
            run(compiler, entry, "--metrics", "--release", "--no-cache", *flags, "-o", exe)
            check(name, stdout, objects)
        if sanitize:
            native = bundle / "sources/src"
            run(compiler, entry, "--metrics", "--emit=c", "-o", emitted)
            run(toolchain(bundle), *sanitizer_flags(), "-I", native, "-I", native / "runtime",
                emitted, *LINK_LIBS, "-o", exe)
            check(name, stdout, objects)

    # Only the library body changes. v88 can prove an invoke-only parameter.
    entry.write_text('import { test } from "./lib";\nfn main(): void { std.println(test(42)); }\n')
    passed = LIB.replace("return get();", "return invoke(get);")
    for source, state in [(LIB, "miss"), (LIB, "hit"), (passed, "miss"), (passed, "hit"), (LIB, "miss")]:
        lib.write_text(source)
        build = run(compiler, entry, "--incremental", "--cache-dir", root / "cache",
                    "--verbose", "--metrics", "-o", exe)
        assert f"C/ABI cache {state}".encode() in build.stderr, build.stderr
        borrowed = example.with_name("borrowed-callback.xts").exists()
        check(state, b"42\n", 0 if source == LIB or borrowed else 2)
    print(f"{compiler.parent.name}: local closures, shared and escaping cells, aliases and cache passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("requires Python assertions enabled")
    bundle = args.bundle.resolve(strict=True)
    for compiler in bundle_compilers(bundle):
        with tempfile.TemporaryDirectory(prefix="xts local closure ") as work:
            verify(compiler, bundle, Path(work).resolve(), args.sanitize)
