#!/usr/bin/env python3
"""Compile and run the bundled strings text API checks."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from bootstrap import ROOT
from self_host import WINDOWS, bundle_compilers, bundled_clang


if not __debug__:
    raise SystemExit("verify_strings.py requires assertions; do not run Python with -O")

EXE = ".exe" if WINDOWS else ""


PROGRAM = '''import * as std from "std";
import * as strings from "strings";

fn main(): i32 {
  const text = "Hello, 世界!";
  std.println(`index=${strings.indexOf(text, "世界")}`);
  std.println(`missing=${strings.indexOf(text, "xyz")}`);
  std.println(`empty=${strings.indexOf("", "")}`);
  std.println(`empty-part=${strings.indexOf("abc", "")}`);
  std.println(`prefix=${strings.startsWith(text, "Hello")}`);
  std.println(`prefix-empty=${strings.startsWith("", "")}`);
  std.println(`prefix-long=${strings.startsWith("abc", "abcd")}`);
  std.println(`suffix=${strings.endsWith(text, "世界!")}`);
  std.println(`contains=${strings.includes(text, "llo")}`);
  std.println(`contains-missing=${strings.includes(text, "xyz")}`);
  std.println(`slice=${strings.substring(text, 7, 9)}`);
  std.println(`clamp=${strings.substring(text, -5, 2)}`);
  std.println(`swap=${strings.substring(text, 8, 3)}`);
  std.println(`outside=[${strings.substring(text, 100, 200)}]`);
  std.println(`cjk=${strings.substring("你好世界", 1, 3)}`);
  std.println(`trim=[${strings.trim("  hi  ")}]`);
  std.println(`trim-cjk=[${strings.trim("　你好　")}]`);
  std.println(`trim-start=[${strings.trimStart("  hi  ")}]`);
  std.println(`trim-end=[${strings.trimEnd("  hi  ")}]`);
  std.println(`trim-empty=[${strings.trim(" \\t\\n")}]`);

  const parsed = strings.parseInt("42");
  if !parsed.ok { return 1; }
  std.println(`parse=${parsed.value}`);

  const negative = strings.parseInt("-2147483648");
  if !negative.ok { return 1; }
  if (negative.value != -2147483648) { return 1; }
  std.println("parse-min=true");

  const plus = strings.parseInt("+7");
  if !plus.ok { return 1; }
  if (plus.value != 7) { return 1; }
  std.println("parse-plus=true");

  const empty = strings.parseInt("");
  if empty.ok { return 1; }
  if (empty.error != 1) { return 1; }
  std.println(`parse-empty=${empty.error}`);

  const invalid = strings.parseInt("12x");
  if invalid.ok { return 1; }
  if (invalid.error != 2) { return 1; }
  std.println(`parse-invalid=${invalid.error}`);

  const overflow = strings.parseInt("2147483648");
  if overflow.ok { return 1; }
  if (overflow.error != 3) { return 1; }
  std.println(`parse-overflow=${overflow.error}`);
  return 0;
}
'''

EXPECTED = ('''index=7
missing=-1
empty=0
empty-part=0
prefix=true
prefix-empty=true
prefix-long=false
suffix=true
contains=true
contains-missing=false
slice=世界
clamp=He
swap=lo, 世
outside=[]
cjk=好世
trim=[hi]
trim-cjk=[你好]
trim-start=[hi  ]
trim-end=[  hi]
trim-empty=[]
parse=42
parse-min=true
parse-plus=true
parse-empty=1
parse-invalid=2
parse-overflow=3
''').encode()

COMPLETIONS = {
    "indexOf": ["indexOf(text: string, part: string): i32"],
    "startsWith": ["startsWith(text: string, part: string): boolean"],
    "endsWith": ["endsWith(text: string, part: string): boolean"],
    "includes": ["includes(text: string, part: string): boolean"],
    "substring": ["substring(text: string, start: i32, end: i32): string"],
    "trim": ["trim(text: string): string"],
    "trimStart": ["trimStart(text: string): string"],
    "trimEnd": ["trimEnd(text: string): string"],
    "parseInt": ["parseInt(text: string): Result<i32, u8>"],
}

UTF8_COMPLETION = [
    "decodeUtf8(data: Slice<u8>): DecodeUtf8Result",
    "decodeUtf8(data: Slice<u8>, start: usize, end: usize): DecodeUtf8Result",
]

UTF8_ENCODE_COMPLETION = [
    "encodeUtf8Into(text: string, destination: Ptr<u8>, capacity: usize, offset: usize): EncodeUtf8Result",
]

UTF8_PROGRAM = """import * as std from "std";
import { decodeUtf8 } from "strings";

fn main(): i32 {
  let bytes: Array<u8, 10> = [65, 228, 184, 173, 240, 159, 152, 128, 0, 90];
  const all = decodeUtf8(bytes);
  if (!all.ok) { return 1; }
  const part = decodeUtf8(bytes, 1, 8);
  if (!part.ok) { return 2; }
  const empty = decodeUtf8(bytes, bytes.length, bytes.length);
  if (!empty.ok) { return 3; }
  if (empty.text.length != 0 || all.text.length != 6 || part.text.length != 3) { return 4; }
  if (decodeUtf8(bytes, 0, 11).ok || decodeUtf8(bytes, 8, 1).ok || decodeUtf8(bytes, 2, 8).ok) { return 5; }
  const truncated: Array<u8, 2> = [240, 159];
  const overlong: Array<u8, 2> = [192, 128];
  const surrogate: Array<u8, 3> = [237, 160, 128];
  if (decodeUtf8(truncated).ok || decodeUtf8(overlong).ok || decodeUtf8(surrogate).ok) { return 6; }
  bytes[0] = 66;
  std.println(all.text);
  std.println(part.text);
  return 0;
}
"""

UTF8_AND_FETCH = """import * as http from "http";
import { decodeUtf8 } from "strings";

fn decode(): boolean {
  const bytes: Array<u8, 3> = [228, 184, 173];
  const decoded = decodeUtf8(bytes);
  return decoded.ok && decoded.text.length == 1;
}

async fn main(): Promise<i32> {
  const fetched = await http.fetch("");
  if (fetched.ok) { return 1; }
  if (!decode()) { return 2; }
  return 0;
}
"""

UTF8_ENCODE = r"""import * as strings from "strings";

fn main(): i32 {
  unsafe(() => {
    let destination: Array<u8, 12> = [255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255];
    const expected: Array<u8, 12> = [255, 65, 194, 162, 228, 184, 173, 240, 159, 152, 128, 0];
    const output = addressOf(destination[0]);
    const capacity = destination.length;
    const encoded = strings.encodeUtf8Into("A¢中😀\0", output, capacity, 1);
    if (!encoded.ok || encoded.bytesWritten != 11) { return 1; }
    const empty = strings.encodeUtf8Into("", output, capacity, capacity);
    if (!empty.ok || empty.bytesWritten != 0) { return 2; }
    if (!strings.encodeUtf8Into("", nullPtr(), 0, 0).ok) { return 3; }
    if (strings.encodeUtf8Into("", nullPtr(), capacity, 0).ok) { return 4; }
    if (strings.encodeUtf8Into("", output, capacity, capacity + 1).ok) { return 5; }
    if (strings.encodeUtf8Into("abc", output, capacity, 10).ok) { return 6; }
    for (let index: usize = 0; index < capacity; index++) {
      if (destination[index] != expected[index]) { return 7; }
    }
    return 0;
  });
}
"""

UTF8_ENCODE_LONE_SURROGATES = """import * as strings from "strings";

fn main(): i32 {
  unsafe(() => {
    let destination: Array<u8, 4> = [255, 255, 255, 255];
    const output = addressOf(destination[0]);
    const capacity = destination.length;
    if (strings.encodeUtf8Into(strings.substring("x😀", 0, 2), output, capacity, 0).ok) { return 1; }
    if (strings.encodeUtf8Into(strings.substring("😀", 1, 2), output, capacity, 0).ok) { return 2; }
    for (let index: usize = 0; index < capacity; index++) {
      if (destination[index] != 255) { return 3; }
    }
    return 0;
  });
}
"""

CONTROL = """fn main(): i32 {
  return 0;
}
"""

SEARCH = """import { indexOf } from "strings";

fn main(): i32 {
  if (indexOf("😀界", "界") == 2) { return 0; }
  return 1;
}
"""

LIBRARY = """import * as strings from "strings";

export fn normalizedLength(value: string): usize {
  return strings.trim(value).length;
}
"""

CLIENT = """import * as strings from "strings";
import { normalizedLength } from "./library.d.xts";

fn main(): i32 {
  const text = strings.trim("  test  ");
  unsafe(() => {
    if (normalizedLength("  😀  ") == 2 && strings.startsWith(text, "test") && text.length == 4) { return 0; }
  });
  return 1;
}
"""


def run(command, env, stdin=None, *, cwd=ROOT):
    return subprocess.run(
        command,
        input=stdin,
        cwd=cwd,
        env=env,
        capture_output=True,
        timeout=60,
    )


def build(compiler, source, binary, env, stdlib, runtime_dir, *flags, modules=None):
    command = [
        compiler,
        source,
        "--std",
        stdlib,
        "--runtime-dir",
        runtime_dir,
        "--cc",
        env.get("XTSC_CC", "clang"),
        *flags,
    ]
    if modules is None:
        command.append("--no-cache")
    else:
        command.extend(["--incremental", "--verbose", "--cache-dir", binary.with_suffix(".cache")])
    command.extend(["-o", binary])
    built = run(command, env)
    assert built.returncode == 0 and not built.stdout, built
    if modules is None:
        assert not built.stderr, built
    else:
        hits, compiled = modules
        assert f"xtsc: module objects: {hits} hit, {compiled} compiled".encode() in built.stderr.splitlines(), built


def emit_c(compiler, source, output, env, stdlib, runtime_dir):
    emitted = run(
        [
            compiler,
            source,
            "--emit=c",
            "--std",
            stdlib,
            "--runtime-dir",
            runtime_dir,
            "--cc",
            env.get("XTSC_CC", "clang"),
            "--no-cache",
            "-o",
            output,
        ],
        env,
    )
    assert emitted.returncode == 0 and emitted.stderr == b"", emitted
    return Path(output).read_bytes()


def coff_names(artifact, section, env):
    reader = Path(env["XTSC_CC"]).with_name("llvm-readobj.exe")
    symbols = run([reader, f"--coff-{section}", artifact], env)
    assert symbols.returncode == 0 and not symbols.stderr, symbols
    return [line.split(b":", 1)[1].strip() for line in symbols.stdout.splitlines()
            if line.strip().startswith(b"Name:")]


def verify_windows_exports(artifact, env):
    if artifact.suffix == ".obj":
        nm = Path(env["XTSC_CC"]).with_name("llvm-nm.exe")
        symbols = run([nm, "--extern-only", "--defined-only", artifact], env)
        assert symbols.returncode == 0 and not symbols.stderr, symbols
        names = [line.split()[-1] for line in symbols.stdout.splitlines() if line.strip()]
    else:
        names = coff_names(artifact, "exports", env)
    assert len(names) == 1 and names[0].startswith(b"xts_api_normalizedLength_"), names
    if artifact.suffix == ".dll":
        # A separate process releases the DLL before temporary directory cleanup.
        probe = """import ctypes as c, sys
class String(c.Structure):
    _fields_ = [("data", c.POINTER(c.c_uint16)), ("len", c.c_size_t)]
units = (c.c_uint16 * 6)(32, 32, 0xd83d, 0xde00, 32, 32)
length = getattr(c.WinDLL(sys.argv[1]), sys.argv[2])
length.argtypes = [String]
length.restype = c.c_size_t
sys.exit(0 if length(String(units, len(units))) == 2 else 1)
"""
        executed = run([sys.executable, "-c", probe, artifact, names[0].decode("ascii")], env)
        assert executed.returncode == 0 and not executed.stderr and not executed.stdout, executed
    return names[0]


def verify_linkage(compiler, directory, env, stdlib, runtime_dir):
    directory.mkdir()
    library = directory / "library.xts"
    library.write_bytes(LIBRARY.encode())
    client = directory / "client.xts"
    client.write_bytes(CLIENT.encode())
    build(compiler, library, directory / "library.d.xts", env, stdlib, runtime_dir, "--emit=decl")
    object_file = directory / ("library.obj" if WINDOWS else "library.o")
    build(compiler, library, object_file, env, stdlib, runtime_dir, "--emit=obj", "--release")
    kind = "dll" if WINDOWS else "dylib"
    dylib = directory / f"library.{kind}"
    build(compiler, library, dylib, env, stdlib, runtime_dir, f"--emit={kind}", "--release")
    split_dylib = directory / f"library-split.{kind}"
    build(compiler, library, split_dylib, env, stdlib, runtime_dir, f"--emit={kind}", "--release", modules=(0, 3))
    artifacts = (object_file, dylib, split_dylib)
    if WINDOWS:
        exported = [verify_windows_exports(artifact, env) for artifact in artifacts]
        assert len(set(exported)) == 1, exported
    else:
        for artifact in artifacts:
            symbols = run(["nm", "-gU", artifact], env)
            assert symbols.returncode == 0 and not symbols.stderr, symbols
            names = [line.split()[-1] for line in symbols.stdout.splitlines() if line.strip()]
            assert len(names) == 1 and names[0].startswith(b"_xts_api_normalizedLength_"), names
    binary = directory / f"client{EXE}"
    build(compiler, client, binary, env, stdlib, runtime_dir, "--link", object_file)
    executed = run([binary], env)
    assert executed.returncode == 0 and not executed.stderr and not executed.stdout, executed
    binary = directory / f"client-split{EXE}"
    build(compiler, client, binary, env, stdlib, runtime_dir, "--link", object_file, modules=(0, 4))
    executed = run([binary], env)
    assert executed.returncode == 0 and not executed.stderr and not executed.stdout, executed
    if WINDOWS:
        for artifact in (dylib, split_dylib):
            binary = directory / f"client-{artifact.stem}.exe"
            build(compiler, client, binary, env, stdlib, runtime_dir, "--link", artifact)
            # The loader needs the published basename, even when the DLL was staged.
            imports = coff_names(binary, "imports", env)
            assert artifact.name.encode() in imports and b"program.dll" not in imports, imports
            executed = run([binary], env, cwd=directory)
            assert executed.returncode == 0 and not executed.stderr and not executed.stdout, executed
    else:
        binary = directory / "client-dylib"
        build(compiler, client, binary, env, stdlib, runtime_dir, "--link", split_dylib)
        executed = run([binary], dict(env, DYLD_LIBRARY_PATH=str(directory)))
        assert executed.returncode == 0 and not executed.stderr and not executed.stdout, executed


def verify(compiler, directory, name, env, stdlib, runtime_dir):
    supports_utf8 = (runtime_dir / "runtime/utf8.h").is_file()
    strings_source = stdlib.with_name("strings.xts").read_text(encoding="utf-8")
    supports_utf8_encode = "export fn encodeUtf8Into(" in strings_source
    supports_ascii_match = "export fn matchesAscii(" in strings_source
    source = directory / f"{name}.xts"
    source.write_bytes(PROGRAM.encode())

    checked = run([compiler, source, "--check", "--json", "--std", stdlib], env)
    assert checked.returncode == 0 and checked.stderr == b"", checked
    report = json.loads(checked.stdout)
    assert report["success"] is True and report["diagnostics"] == [], report

    completion_path = directory / f"{name}-completion.xts"
    completion = b'import * as api from "strings"; api.'
    completed = run(
        [compiler, "--complete", str(len(completion)), "--json", completion_path, "--std", stdlib],
        env,
        completion,
    )
    assert completed.returncode == 0 and completed.stderr == b"", completed
    items = {item["name"]: item["signatures"] for item in json.loads(completed.stdout)["items"]}
    expected_items = dict(COMPLETIONS)
    if supports_utf8:
        expected_items["decodeUtf8"] = UTF8_COMPLETION
    if supports_utf8_encode:
        expected_items["encodeUtf8Into"] = UTF8_ENCODE_COMPLETION
    if supports_ascii_match:
        expected_items["matchesAscii"] = ["matchesAscii(text: string, data: Slice<u8>, start: usize, end: usize): boolean"]
    assert items == expected_items, items

    binary = directory / f"{name}{EXE}"
    build(compiler, source, binary, env, stdlib, runtime_dir)
    executed = run([binary], env)
    assert executed.returncode == 0 and executed.stderr == b"", executed
    assert executed.stdout == EXPECTED, executed.stdout

    incremental = directory / f"{name}-incremental{EXE}"
    build(compiler, source, incremental, env, stdlib, runtime_dir, modules=(0, 4))
    build(compiler, source, incremental, env, stdlib, runtime_dir, modules=(4, 0))
    split_executed = run([incremental], env)
    assert split_executed.returncode == 0 and split_executed.stderr == b"", split_executed
    assert split_executed.stdout == EXPECTED, split_executed.stdout

    generated = emit_c(compiler, source, directory / f"{name}.c", env, stdlib, runtime_dir)
    assert generated.count(b'#include "runtime/text.c"') == 1, generated[:200]
    assert b"xts_text_index_of" in generated

    control_source = directory / f"{name}-control.xts"
    control_source.write_bytes(('import * as strings from "strings";\n\n' + CONTROL).encode())
    control = emit_c(compiler, control_source, directory / f"{name}-control.c", env, stdlib, runtime_dir)
    assert b"runtime/text.c" not in control and b"xts_text_" not in control, control
    assert b"runtime/strings.c" not in control, control

    search_source = directory / f"{name}-search.xts"
    search_source.write_bytes(SEARCH.encode())
    search = emit_c(compiler, search_source, directory / f"{name}-search.c", env, stdlib, runtime_dir)
    assert b"runtime/text.c" in search and b"runtime/strings.c" not in search, search
    # Search-only builds still use memcmp without the allocation or stdout runtime.
    for mode, modules in (("whole", None), ("split", (0, 3))):
        search_binary = directory / f"{name}-search-{mode}{EXE}"
        build(compiler, search_source, search_binary, env, stdlib, runtime_dir, modules=modules)
        executed = run([search_binary], env)
        assert executed.returncode == 0 and not executed.stderr and not executed.stdout, executed

    if supports_ascii_match:
        ascii_source = directory / f"{name}-ascii.xts"
        ascii_source.write_bytes('''import { matchesAscii } from "strings";

fn main(): i32 {
  const data: Array<u8, 4> = [47, 88, 0, 233];
  if (!matchesAscii("/X", data, 0, 2) || !matchesAscii("X", data, 1, 2)) { return 1; }
  if (!matchesAscii("", data, data.length, data.length)) { return 2; }
  if (matchesAscii("/x", data, 0, 2) || matchesAscii("é", data, 3, 4)) { return 3; }
  if (matchesAscii("", data, 3, 2) || matchesAscii("", data, 5, 5)) { return 4; }
  return 0;
}
'''.encode())
        ascii_binary = directory / f"{name}-ascii{EXE}"
        build(compiler, ascii_source, ascii_binary, env, stdlib, runtime_dir)
        executed = run([ascii_binary], env)
        assert executed.returncode == 0 and not executed.stderr and not executed.stdout, executed

    verify_linkage(compiler, directory / f"{name}-linkage", env, stdlib, runtime_dir)
    if supports_utf8:
        utf8_source = directory / f"{name}-utf8.xts"
        utf8_source.write_bytes(UTF8_PROGRAM.encode())
        for mode, modules in (("whole", None), ("split", (0, 4))):
            utf8_binary = directory / f"{name}-utf8-{mode}{EXE}"
            build(compiler, utf8_source, utf8_binary, env, stdlib, runtime_dir, modules=modules)
            executed = run([utf8_binary], env)
            assert executed.returncode == 0 and not executed.stderr, executed
            assert executed.stdout == "A中😀\x00Z\n中😀\n".encode(), executed
        combined = directory / f"{name}-utf8-and-fetch.xts"
        combined.write_bytes(UTF8_AND_FETCH.encode())
        combined_binary = directory / f"{name}-utf8-and-fetch{EXE}"
        build(compiler, combined, combined_binary, env, stdlib, runtime_dir, modules=(0, 7))
        executed = run([combined_binary], env)
        assert executed.returncode == 0 and not executed.stderr and not executed.stdout, executed
    if supports_utf8_encode:
        encode_source = directory / f"{name}-utf8-encode.xts"
        encode_source.write_bytes(UTF8_ENCODE.encode())
        for mode, modules in (("whole", None), ("split", (0, 3))):
            encode_binary = directory / f"{name}-utf8-encode-{mode}{EXE}"
            build(compiler, encode_source, encode_binary, env, stdlib, runtime_dir, modules=modules)
            executed = run([encode_binary], env)
            assert executed.returncode == 0 and not executed.stderr and not executed.stdout, executed
        surrogate_source = directory / f"{name}-utf8-encode-surrogates.xts"
        surrogate_source.write_bytes(UTF8_ENCODE_LONE_SURROGATES.encode())
        surrogate_binary = directory / f"{name}-utf8-encode-surrogates{EXE}"
        build(compiler, surrogate_source, surrogate_binary, env, stdlib, runtime_dir)
        executed = run([surrogate_binary], env)
        assert executed.returncode == 0 and not executed.stderr and not executed.stdout, executed
    print(f"Verified strings text API with {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--compiler", type=Path)
    source.add_argument(
        "--bundle",
        type=Path,
        help="verify stage2 and stage3 from a bootstrap bundle",
    )
    parser.add_argument(
        "--stdlib",
        type=Path,
        help="override the standard library used by both compilers",
    )
    parser.add_argument(
        "--runtime-dir",
        type=Path,
        help="override the C runtime used by both compilers",
    )
    args = parser.parse_args()
    if args.compiler is None and args.bundle is None:
        parser.error("one of --compiler or --bundle is required")

    env = dict(os.environ)
    env.pop("XTSC_CACHE_DIR", None)
    env.pop("XTSC_BUILD_TIMINGS", None)
    if WINDOWS:
        bundle = args.bundle or args.compiler.resolve().parent.parent
        cc = bundled_clang(bundle) or shutil.which(env.get("XTSC_CC", "clang"))
        if not cc:
            parser.error("cannot locate LLVM-MinGW, set XTSC_CC to clang.exe")
        env["XTSC_CC"] = str(Path(cc).absolute())
    with tempfile.TemporaryDirectory(prefix="xts-strings-verify-") as temporary:
        directory = Path(temporary)
        env["TMPDIR"] = temporary
        if args.bundle:
            bundle = args.bundle.resolve()
            stage2, stage3 = bundle_compilers(bundle)
            sources = bundle / "sources"
            stdlib = (args.stdlib or sources / "stdlib/std.xts").resolve()
            runtime_dir = (args.runtime_dir or sources / "src").resolve()
            verify(stage2, directory, "stage2", env, stdlib, runtime_dir)
            verify(stage3, directory, "stage3", env, stdlib, runtime_dir)
        else:
            compiler = args.compiler.resolve()
            stdlib = (args.stdlib or ROOT / "stdlib/std.xts").resolve()
            runtime_dir = (args.runtime_dir or ROOT / "src").resolve()
            verify(compiler, directory, "compiler", env, stdlib, runtime_dir)


if __name__ == "__main__":
    main()
