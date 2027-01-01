#!/usr/bin/env python3
"""Verify named function types and callables stored in native records."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from async_tcp_test import check_format
from bootstrap import ROOT
from self_host import bundle_compilers


LIBRARY = '''export type Load = (offset: i32) => i32;
export type Save = (value: i32) => void;
export type Store = { readonly load: Load; readonly save: Save; };
export type Services = { readonly store: Store; };

export fn read(services: Services, offset: i32): i32 { return services.store.load(offset); }

export fn makeStore(seed: i32): Store {
  let stored = seed;
  const load: Load = (offset) => stored + offset;
  const save: Save = (value) => { stored = value; };
  return { load, save };
}
'''

PROGRAM = '''import { Load, Store, Services, makeStore, read } from "./store";

type Reader = Load;
type Make = () => Store;

fn call(load: Reader, offset: i32): i32 { return load(offset); }

fn order(): i32 {
  let trace: i32 = 0;
  const make: Make = () => {
    trace = trace * 10 + 1;
    return { load: (offset) => { trace = trace * 10 + 3; return offset; }, save: (value) => {} };
  };
  const argument = (): i32 => { trace = trace * 10 + 2; return 7; };
  const result = make().load(argument());
  if (result != 7) { return 0; }
  return trace;
}

fn main(): i32 {
  const store = makeStore(7);
  const copied = store;
  const other = makeStore(9);
  copied.save(40);
  if (other.load(0) != 9 || read({ store }, 2) != 42) { return 1; }
  const services: Services = { store };
  const inline: (amount: i32) => i32 = services.store.load;
  if (call(inline, 3) != 43 || services.store.load(4) != 44) { return 2; }
  if (order() != 123) { return 3; }
  return 0;
}
'''

CALLBACKS = '''type Load = (key: i32) => i32;
type Callbacks = { readonly load: Load; };
fn identity(key: i32): i32 { return key; }
'''

INVALID = {
    "non-function alias": ("invalid_function_type_alias", "type Value = i32;\n"),
    "cyclic alias": ("function_type_alias_cycle", "type First = Second;\ntype Second = First;\n"),
    "equivalent overload": ("duplicate_overload", '''type Load = (key: i32) => i32;
fn read(load: Load): i32 { return 1; }
fn read(load: (index: i32) => i32): i32 { return 2; }
'''),
    "equivalent interface method overload": ("duplicate_method_overload", '''type Load = (key: i32) => i32;
interface Store { id: i32; bind(load: Load): i32; bind(load: (index: i32) => i32): i32; }
'''),
    "mutable callable field": ("invalid_callable_field", CALLBACKS.replace("readonly load", "load")),
    "field reassignment": ("readonly_field_assignment", CALLBACKS + '''
fn main(): void { let cb: Callbacks = { load: identity }; cb.load = identity; }
'''),
    "incorrect callback argument": ("argument_type", CALLBACKS + '''
fn main(): void { const cb: Callbacks = { load: identity }; cb.load(true); }
'''),
    "native parameter": ("unsupported_native_function_value", CALLBACKS + '''
declare fn installCallbacks(cb: Callbacks): void;
'''),
    "JSON encoding": ("unsupported_json_type", 'import * as json from "json";\n' + CALLBACKS + '''
fn main(): void { const cb: Callbacks = { load: identity }; json.stringify(cb); }
'''),
}


def verify(compiler, sources, work):
    options = ("--std", sources / "stdlib/std.xts", "--runtime-dir", sources / "src",
               "--cc", os.environ.get("XTSC_CC", "clang"))

    def run(*arguments, expected=0):
        result = subprocess.run([compiler, *arguments], cwd=work, capture_output=True, text=True, timeout=40)
        assert result.returncode == expected, (arguments, result.stdout, result.stderr, result.returncode)
        return result

    example = sources / "examples/callable-records.xts"
    check_format(compiler, example, work)
    assert run("run", example, "--release", "--no-cache", *options).stdout == "42\n"

    entry, library = work / "main.xts", work / "store.xts"
    entry.write_text(PROGRAM)
    library.write_text(LIBRARY)
    run("run", entry, "--release", "--no-cache", *options)
    split = ("run", entry, "--release", "--incremental", "--cache-dir", work / "cache", "--verbose", *options)
    assert "module objects: 0 hit, 2 compiled" in run(*split).stderr
    assert "module objects: 2 hit, 0 compiled" in run(*split).stderr

    entry.write_text('''type Read = (store: Store) => i32;
type Store = { value: i32; readonly read: Read; };

fn read(store: Store): i32 { return store.value; }

fn main(): i32 {
  const store: Store = { value: 0, read };
  return store.read(store);
}
''')
    run("run", entry, "--release", "--no-cache", *options)

    output = work / "store.d.xts"
    result = run(library, "--emit=decl", "-o", output, *options, expected=1)
    diagnostic, = json.loads(result.stdout)["diagnostics"]
    assert diagnostic["code"] == "unsupported_c_function_export", diagnostic
    assert not output.exists()

    for name, (code, source) in INVALID.items():
        entry.write_text(source)
        diagnostic, = json.loads(run(entry, "--check", "--json", *options, expected=1).stdout)["diagnostics"]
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
        with tempfile.TemporaryDirectory(prefix="xts-callable-records-") as directory:
            verify(compiler, bundle / "sources" if bundle else ROOT, Path(directory).resolve())
        print(f"{compiler.parent.name}: function aliases, readonly callback fields, closure copies and call order passed")


if __name__ == "__main__":
    main()
