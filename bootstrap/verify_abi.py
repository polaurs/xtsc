#!/usr/bin/env python3
"""Exercise the C and XTS consumers of artifacts from the self-hosted driver."""
import argparse
import os
import re
import shutil
import subprocess
import tempfile
from functools import partial
from pathlib import Path

from bootstrap import ROOT
from self_host import bundle_compilers
from verify_driver import diagnostic, invoke, self_host, succeeds


def command(*args, cwd):
    return succeeds(subprocess.run(args, cwd=cwd, capture_output=True, timeout=40))


def exported(header, name):
    pattern = rf"^(\w+) (xts_api_{name}_[0-9a-f]+)\("
    return re.findall(pattern, header.read_text(), re.MULTILINE)


def verify(stage2, stage3, directory, *, invoke, command):
    directory.mkdir()
    clang = os.environ.get("XTSC_CC", "clang")
    shapes = directory / "shapes.xts"
    shapes.write_text('''export type Pair = {
  x: i32;
  y: i32;
};
''')
    source = directory / "api.xts"
    source.write_text('''import { Pair } from "./shapes.xts";
export fn move(value: Pair, offset: i32): Pair {
  return { x: value.x + offset, y: value.y };
}
export fn first(values: Slice<u32>): u32 { return values[0]; }
fn surround(text: string): string { return `[${text}]`; }
export fn countText(text: string): usize { return surround(text).length; }
export fn pick(value: i32): i32 { return value + 2; }
export fn pick(value: u32): u32 { return value + 3; }
fn hidden(value: i32): i32 { return value; }
''')

    obj = source.with_suffix(".o")
    header = obj.with_suffix(".h")
    declaration = directory / "api.d.xts"
    dylib = obj.with_suffix(".dylib")
    succeeds(invoke(stage3, source, "-c", "--release"))
    expected_header = header.read_bytes()
    assert b"f_x" in expected_header and b"hidden" not in expected_header, expected_header
    succeeds(invoke(stage3, source, "--emit=dylib", "--release"))
    assert header.read_bytes() == expected_header
    assert b"@rpath/api.dylib" in command("otool", "-D", dylib)
    succeeds(invoke(stage3, source, "--emit=decl"))
    expected_declaration = declaration.read_bytes()
    assert b"export type Pair" in expected_declaration and b'from "xts_api_' in expected_declaration
    assert b"hidden(" not in expected_declaration
    interface = directory / "public" / "api.xts"
    interface.parent.mkdir()
    succeeds(invoke(stage3, source, "--emit=decl", "-o", interface))
    assert interface.read_bytes() == expected_declaration
    succeeds(invoke(stage3, interface, "--check", "--json"))
    wrong_suffix = directory / "public" / "api.tsh"
    diagnostic(invoke(stage3, source, "--emit=decl", "-o", wrong_suffix), "invalid_declaration_path")
    assert not wrong_suffix.exists()
    c_source = source.with_suffix(".c")
    succeeds(invoke(stage3, source, "--emit=c"))
    assert b"int main(" not in c_source.read_bytes() and header.read_bytes() == expected_header
    diagnostic(invoke(stage3, source, "-o", directory / "no-main"), "invalid_entry")

    ((record, move),) = exported(header, "move")
    ((_, first),) = exported(header, "first")
    ((_, text),) = exported(header, "countText")
    assert len(exported(header, "pick")) == 2
    names = {name for name in (move, first, text)} | {name for _, name in exported(header, "pick")}
    actual_names = {line.decode().split()[-1].removeprefix("_") for line in command("nm", "-gU", dylib).splitlines() if line.strip()}
    assert actual_names == names, (actual_names, names)
    assert {line.decode().split()[-1].removeprefix("_") for line in command("nm", "-gU", obj).splitlines() if line.strip()} == names

    caller = directory / "caller.c"
    caller.write_text(f'''#include "api.h"
#include "api.h"
#include <string.h>
int main(int argc, char **argv) {{
    {record} pair = {{ .f_x = 19, .f_y = 7 }};
    {record} moved = {move}(pair, 23);
    uint32_t words[2] = {{42, 6}};
    uint16_t units[2] = {{0xd83d, 0xde00}};
    if (argc > 1 && strcmp(argv[1], "null") == 0) return (int){first}((xts_api_slice_u32){{NULL, 1}});
    if (argc > 1 && strcmp(argv[1], "overflow") == 0) return (int){first}((xts_api_slice_u32){{words, SIZE_MAX}});
    if (argc > 1 && strcmp(argv[1], "align") == 0) {{
      const uint32_t *misaligned = (const uint32_t *)((const char *)words + 1);
      return (int){first}((xts_api_slice_u32){{misaligned, 1}});
    }}
    if (argc > 1 && strcmp(argv[1], "text") == 0) return (int){text}((xts_string){{NULL, 1}});
    return !(moved.f_x == 42 && moved.f_y == 7 && {first}((xts_api_slice_u32){{words, 2}}) == 42
      && {text}((xts_string){{units, 2}}) == 4 && {text}((xts_string){{NULL, 0}}) == 2);
}}
''')
    caller_exe = directory / "caller"
    command(clang, "-std=c11", "-pedantic-errors", caller, obj, "-lm", "-o", caller_exe)
    succeeds(invoke(caller_exe))
    for mode, message in [("null", b"null slice"), ("overflow", b"slice length overflow"),
                          ("align", b"misaligned slice"), ("text", b"null slice")]:
        result = invoke(caller_exe, mode)
        assert result.returncode != 0 and message in result.stderr, result

    loader = directory / "loader.c"
    loader.write_text(f'''#include "api.h"
#include <dlfcn.h>
int main(int argc, char **argv) {{
    if (argc != 2) return 1;
    void *lib = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    if (!lib) return 2;
    typedef {record} (*Move)({record}, int32_t);
    Move move = (Move)dlsym(lib, "{move}");
    if (!move || dlsym(lib, "main") || dlsym(lib, "hidden")) return 3;
    {record} pair = {{ .f_x = 6, .f_y = 9 }};
    {record} result = move(pair, 36);
    return dlclose(lib) != 0 || result.f_x != 42 || result.f_y != 9;
}}
''')
    loader_exe = directory / "loader"
    command(clang, "-std=c11", loader, "-o", loader_exe)
    succeeds(invoke(loader_exe, dylib))

    program = directory / "program.xts"
    program.write_text('''export fn answer(): i32 { return 42; }
fn main(): i32 { return answer(); }
''')
    executable = program.with_suffix("")
    program_header = program.with_suffix(".h")
    succeeds(invoke(stage3, program, "--release"))
    assert invoke(executable).returncode == 42
    ((_, answer),) = exported(program_header, "answer")
    assert f"_{answer}".encode() in command("nm", "-gU", executable)
    standalone = directory / "standalone.h"
    succeeds(invoke(stage3, program, "--emit=header", "-o", standalone))
    assert standalone.read_bytes() == program_header.read_bytes()
    succeeds(invoke(stage3, program, "--emit=c"))
    assert f'XTS_ASM_LABEL("{answer}")'.encode() in program.with_suffix(".c").read_bytes()

    client = directory / "client.xts"
    client.write_text('''import { Pair, move, first, countText, pick } from "./api.d.xts";
fn main(): i32 {
  unsafe(() => {
    const pair: Pair = { x: 19, y: 7 };
    const words: Array<u32, 2> = [42, 6];
    const signed: i32 = 5;
    const unsigned: u32 = 5;
    if (move(pair, 23).x == 42 && first(words) == 42 && countText("😀") == 4
        && pick(signed) == 7 && pick(unsigned) == 8) { return 42; }
    return 1;
  });
}
''')
    linked = invoke(stage3, "run", client, "--link", obj)
    assert linked.returncode == 42 and not linked.stdout and not linked.stderr, linked
    diagnostic(invoke(stage3, client, "-o", directory / "missing-links"), "clang_failed")

    counterpart = directory / "stage2 artifacts"
    counterpart.mkdir()
    for kind, filename, expected in [("obj", "api.o", obj), ("dylib", "api.dylib", dylib),
                                      ("decl", "api.d.xts", declaration), ("header", "api.h", header)]:
        target = counterpart / filename
        succeeds(invoke(stage2, source, f"--emit={kind}", "--release", "-o", target))
        assert target.read_bytes() == expected.read_bytes(), kind
    relocated = directory / "relocated"
    relocated.mkdir()
    shutil.copy(source, relocated / source.name)
    shutil.copy(shapes, relocated / shapes.name)
    succeeds(invoke(stage3, relocated / source.name, "--emit=decl"))
    assert (relocated / declaration.name).read_bytes() == declaration.read_bytes()

    blocked = directory / "blocked.o"
    blocked.mkdir()
    old_header = blocked.with_suffix(".h")
    old_header.write_bytes(b"previous contents\n")
    diagnostic(invoke(stage3, source, "--emit=obj", "-o", blocked), "output_publish")
    assert blocked.is_dir() and old_header.read_bytes() == b"previous contents\n"
    diagnostic(invoke(stage3, source, "--emit=obj", "-o", directory / "collision.H"), "output_conflict")
    assert not (directory / "collision.H").exists()

    union = directory / "union.xts"
    union.write_text('''type Value = { kind: "a"; } | { kind: "b"; };
export fn get(): Value { return { kind: "a" }; }
fn main(): i32 { return 0; }
''')
    succeeds(invoke(stage3, union, "-c", "-o", obj))
    assert not header.exists() and not command("nm", "-gU", obj).strip()
    header.write_bytes(b"handwritten header\n")
    succeeds(invoke(stage3, union, "-c", "-o", obj))
    assert header.read_bytes() == b"handwritten header\n"
    diagnostic(invoke(stage3, union, "--emit=decl"), "unsupported_c_export")
    assert not (directory / "union.d.xts").exists()
    assert not list(directory.rglob(".xtsc-build.*")), "staging directories leaked"


def verify_declaration_conflicts(driver, directory, *, invoke, command):
    directory.mkdir()
    first = directory / "first.xts"
    first.write_text('''export type Row = { x: i32; };
export fn read(row: Row): i32 { return row.x; }
export fn count(x: i32): i32 { return x; }
''')
    second = directory / "second.xts"
    entry = directory / "package.xts"
    entry.write_text('import * as first from "./first"; import * as second from "./second";\n')
    declaration = entry.with_suffix(".d.xts")

    second.write_text("export fn count(value: u32): u32 { return value; }\n")
    succeeds(invoke(driver, entry, "--emit=decl"))
    succeeds(invoke(driver, declaration, "--check", "--json"))
    original = declaration.read_bytes()

    for other, code in [
        ("export fn count(value: i32): u32 { return 0; }", "ambiguous_abi_declaration"),
        ("export fn Row(): i32 { return 0; }", "ambiguous_abi_declaration"),
        ("export type Row = { x: i32; }; export fn read(row: Row): i32 { return row.x; }", "ambiguous_abi_record"),
    ]:
        second.write_text(other)
        succeeds(invoke(driver, entry, "-c", "--release"))
        diagnostic(invoke(driver, entry, "--emit=decl"), code)
        assert declaration.read_bytes() == original

    names = {name for _, name in exported(entry.with_suffix(".h"), "read")}
    assert len(names) == 2
    symbols = command("nm", "-gU", entry.with_suffix(".o"))
    assert all(f"_{name}".encode() in symbols for name in names)


def verify_mutable_slices(stage2, stage3, directory, *, invoke, command):
    directory.mkdir()
    (directory / "buffer.xts").write_text('''export fn bump(values: MutSlice<u32>, index: usize): u32 {
  values[index]++;
  return values[index];
}
export fn bump(values: MutSlice<i32>, index: usize): i32 {
  values[index]--;
  return values[index];
}
''')
    source = directory / "api.xts"
    source.write_text('''import { bump } from "./buffer";
fn combine(left: MutSlice<u32>, right: MutSlice<u32>, before: u32): u32 {
  left[0]++;
  right[0]++;
  return left[0] + right[0] + before;
}
export fn update(values: MutSlice<u32>, other: MutSlice<u32>, index: usize): u32 {
  if (values.length == 0) { return 0; }
  {
    const borrow = (values);
    { const borrow = borrow; bump(borrow, index); }
    borrow[index] = borrow[index] + 2;
  }
  return combine(values, other, values[index]);
}
export fn setText(values: MutSlice<string>): usize {
  unsafe(() => { values[0] = "😀"; });
  return values[0].length;
}
''')
    succeeds(invoke(stage3, source, "-c", "--release"))
    succeeds(invoke(stage3, source, "--emit=decl"))
    obj, header, decl = (source.with_suffix(ext) for ext in (".o", ".h", ".d.xts"))
    assert header.read_text().count("uint32_t *data;") == 1
    assert "const uint32_t *data;" not in header.read_text()
    assert "MutSlice<string>" in decl.read_text()
    assert len(exported(header, "bump")) == 2
    ((_, update),) = exported(header, "update")
    ((_, text),) = exported(header, "setText")

    bridge = directory / "bridge.xts"
    bridge.write_text('''import { update } from "./api.d.xts";
export fn forward(values: MutSlice<u32>, other: MutSlice<u32>): u32 {
  unsafe(() => { return update(values, other, 0); });
}
''')
    succeeds(invoke(stage3, bridge, "-c", "--release"))
    ((_, forward),) = exported(bridge.with_suffix(".h"), "forward")

    caller = directory / "caller.c"
    caller.write_text(f'''#include "api.h"
#include "bridge.h"
#include <string.h>
int main(int argc, char **argv) {{
    uint32_t words[2] = {{7, 8}}, extra[2] = {{3, 0}};
    xts_api_mut_slice_u32 left = {{words, 2}}, right = {{extra, 2}};
    const xts_api_mut_slice_u32 empty = {{NULL, 0}};
    if (argc > 1 && strcmp(argv[1], "null") == 0) left = (xts_api_mut_slice_u32){{NULL, 1}};
    if (argc > 1 && strcmp(argv[1], "overflow") == 0) left.length = SIZE_MAX;
    if (argc > 1 && strcmp(argv[1], "align") == 0) left.data = (uint32_t *)(uintptr_t)1;
    if (argc > 1 && strcmp(argv[1], "bounds") == 0) return (int){update}(left, right, 2);
    if (argc > 1) return (int){update}(left, right, 0);
    xts_string units[1] = {{{{NULL, 0}}}};
    return !({update}(empty, empty, 0) == 0
      && {update}(left, right, 1) == 23 && words[0] == 8 && words[1] == 11 && extra[0] == 4
      && {forward}(left, right) == 28 && words[0] == 12 && extra[0] == 5
      && {text}((xts_api_mut_slice_string){{units, 1}}) == 2
      && units[0].len == 2 && units[0].data[0] == 0xd83d && units[0].data[1] == 0xde00);
}}
''')
    binary = directory / "caller"
    clang = os.environ.get("XTSC_CC", "clang")
    command(clang, "-std=c11", "-pedantic-errors", caller, obj, bridge.with_suffix(".o"), "-lm", "-o", binary)
    succeeds(invoke(binary))
    for mode, message in [("null", b"null slice"), ("overflow", b"slice length overflow"),
                          ("align", b"misaligned slice"), ("bounds", b"index out of bounds")]:
        result = invoke(binary, mode)
        assert result.returncode != 0 and message in result.stderr and re.search(rb"module \d+ line \d+: ", result.stderr), result
        assert b"Sanitizer" not in result.stderr and b"runtime error:" not in result.stderr, result

    counterpart = directory / "stage2"
    counterpart.mkdir()
    succeeds(invoke(stage2, source, "-c", "--release", "-o", counterpart / obj.name))
    succeeds(invoke(stage2, source, "--emit=decl", "-o", counterpart / decl.name))
    for expected in (obj, header, decl):
        assert (counterpart / expected.name).read_bytes() == expected.read_bytes(), expected

    bad = directory / "bad.xts"
    for snippets, code in [
        ("fn f(s: Slice<u32>) { s[0] = 1; }", "invalid_assignment"),
        ("fn f(s: MutSlice<string>) { s[0] = \"text\"; }", "unsafe_required"),
        ("fn f(s: MutSlice<u32>): MutSlice<u32> { return s; }", "invalid_signature"),
        ("fn f(s: MutSlice<u32>) { let view = s; view = view; }", "invalid_assignment"),
        ("fn f(s: MutSlice<u32>) { const a = s; const b = s; }", "conflicting_mutable_borrow"),
        ("fn f(s: MutSlice<u32>) { const a = s; { const b = a; s[0] = 1; } }", "conflicting_mutable_borrow"),
        ("fn g(a: MutSlice<u32>, b: MutSlice<u32>) {} "
         "fn f(s: MutSlice<u32>) { g(s, (s)); }", "conflicting_mutable_borrow"),
        ("fn g(a: MutSlice<u32>, b: MutSlice<u32>) {} fn g(a: MutSlice<i32>, b: MutSlice<i32>) {} "
         "fn f(s: MutSlice<u32>) { g(s, (s)); }", "conflicting_mutable_borrow"),
        ("fn g(s: MutSlice<u32>) {} fn f() { let a: Array<u32, 1> = [1]; g(a); }", "argument_type"),
        ('import { update } from "./api.d.xts"; '
         "fn f(a: MutSlice<u32>, b: MutSlice<u32>) { update(a, b, 0); }", "unsafe_required"),
    ]:
        bad.write_text(snippets)
        args = (bad, "--check", "--json")
        assert diagnostic(invoke(stage2, *args), code) == diagnostic(invoke(stage3, *args), code)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    source = cli.add_mutually_exclusive_group()
    source.add_argument("--compiler", type=Path, default=ROOT / "target/release/xtsc")
    source.add_argument("--bundle", type=Path, help="exercise a verified self-host bundle")
    args = cli.parse_args()
    with tempfile.TemporaryDirectory(prefix="xts-abi-") as temporary:
        directory = Path(temporary)
        if args.bundle:
            bundle = args.bundle.resolve()
            stage2, stage3 = bundle_compilers(bundle)
            source_root = bundle / "sources"
        else:
            _, stage2, stage3 = self_host(args.compiler.resolve(), directory, False)
            source_root = ROOT
        run_program = partial(invoke, cwd=source_root)
        run_command = partial(command, cwd=source_root)
        verify(stage2, stage3, directory / "C ABI", invoke=run_program, command=run_command)
        verify_declaration_conflicts(stage3, directory / "declaration conflicts", invoke=run_program, command=run_command)
        verify_mutable_slices(stage2, stage3, directory / "mutable slices", invoke=run_program, command=run_command)
    print("Verified executable, object and dylib exports, slice borrowing and C ABI checks, XTS declarations, parity, and rollback")


if __name__ == "__main__":
    main()
