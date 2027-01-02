#!/usr/bin/env python3
"""Check generated C11/C++20 host contracts, linking, conflicts and cache edits."""
import json
from pathlib import Path
import re
import subprocess

from async_tcp_test import LINK_LIBS, sanitizer_flags, toolchain
from native_stage_test import require, verify_stages
from self_host import WINDOWS
from verify_check_server import session


EMIT = "--emit=import-header"

SOURCE = '''import { alternate } from "./aliases";
import * as time from "time";
type Point = { tag: u8; scale: f32; };
type Frame = { point: Point; serial: usize; };
declare fn emit(borrow key: string, first: i32, last: i32, data: Slice<u32>,
                pixels: Ptr<u8>, result: Ptr<string>): boolean from "host_send";
declare fn push(value: Frame, target: Ptr<Frame>): Frame from "host_push";
declare fn pair(first: string, borrow last: string, plain: string): usize from "alias_key";
declare fn ping(): i32;
when (feature.trace && build.release) {
  declare fn extra(data: MutSlice<u8>): void from "host_trace";
} else {
  declare fn extra(): void from "host_quiet";
}
export fn identity(frame: Frame): Frame { return frame; }
export fn length(text: string): usize { return text.length; }
fn main(): i32 {
  const input: Frame = { point: { tag: 7, scale: 1.25 }, serial: 21 };
  const data: Array<u32, 2> = [11, 13];
  let pixel: u8 = 9;
  let result = "";
  let output = input;
  unsafe(() => {
    const frame = push(input, addressOf(output));
    if (frame.serial != 42 || output.point.tag != 8 || output.point.scale != 2.5) { return 1; }
    if (!emit("A😀", 17, 31, data, addressOf(pixel), addressOf(result))) { return 2; }
    if (pixel != 27 || result != "😀B") { return 3; }
    if (ping() != 7 || pair("A", "BC", "DEF") != 123 || alternate("AB", "C", "") != 210) { return 4; }
  });
  return 0;
}
'''

ALIASES = '''export declare fn alternate(borrow title: string, tail: string, other: string): usize from "alias_key";
declare fn unused(): i32 from "ping";
'''

# The same definitions are checked as both C and C++. A second TU calls the
# cross-language host to catch accidental name mangling and parameter changes.
HOST = r'''#ifdef __cplusplus
#define XTSC_IMPORT_NOEXCEPT
#define NX noexcept
#define ASSERT static_assert
#define ALIGN alignof
#else
#define NX
#define ASSERT _Static_assert
#define ALIGN _Alignof
#endif
#include "main.imports.h"
#include "main.h"
#include "main.imports.h"
#ifdef XTSC_IMPORT_API
#error "internal macro escaped"
#endif
#ifdef XTSC_IMPORT_SPEC
#error "exception spec escaped"
#endif
typedef RECORD Frame;
ASSERT(sizeof(xts_string) == 16 && ALIGN(xts_string) == 8, "string size");
ASSERT(offsetof(xts_string, data) == 0 && offsetof(xts_string, len) == 8, "string layout");
ASSERT(sizeof(xts_api_slice_u32) == 16 && offsetof(xts_api_slice_u32, length) == 8, "slice");
ASSERT(sizeof(Frame) == 16 && ALIGN(Frame) == 8 && offsetof(Frame, f_serial) == 8, "record");
ASSERT(offsetof(Frame, f_point) == 0 && offsetof(Frame, f_point.f_scale) == 4, "field");
#ifdef _WIN32
ASSERT(sizeof(wchar_t) == 2 && ALIGN(wchar_t) == ALIGN(uint16_t), "Windows UTF-16");
#endif
#ifdef __cplusplus
static_assert(noexcept(ping()));
extern "C" {
#endif
int32_t ping(void) NX { return 7; }
size_t alias_key(xts_string a, xts_string b, xts_string c) NX {
    return a.len * 100 + b.len * 10 + c.len;
}
Frame host_push(Frame input, Frame *target) NX {
    target->f_point.f_tag = (uint8_t)(input.f_point.f_tag + 1);
    target->f_point.f_scale = input.f_point.f_scale * 2.0f;
    input.f_serial *= 2;
    return input;
}
bool host_send(xts_string key, int32_t first, int32_t last, xts_api_slice_u32 data,
               uint8_t *pixel, xts_string *out) NX {
    static const uint16_t response[] = {0xd83d, 0xde00, 66};
    if (key.len != 3 || key.data[0] != 65 || key.data[1] != 0xd83d || key.data[2] != 0xde00) return false;
    if (first != 17 || last != 31 || data.length != 2 || data.data[0] != 11 || data.data[1] != 13) return false;
    if (*pixel != 9) return false;
    *pixel = 27;
    out->data = response;
    out->len = 3;
    return true;
}
#ifdef __cplusplus
}
#endif
'''
CALLER = '''#include "main.h"
#include "main.imports.h"
int main(void) {
    const uint16_t units[] = {0, 42};
    xts_string text = {units, 2};
    return ping() != 7 || alias_key(text, text, text) != 222;
}
'''

def compile_hosts(t, cc, entry, header):
    record, = re.findall(r"(xts_api_record_[0-9a-f]+) host_push\(", header)
    host = t.write("host.c", HOST.replace("RECORD", record))
    caller = t.write("caller.c", CALLER)
    flags = ["-pedantic-errors", "-Wall", "-Wextra", "-Werror", "-O2"]
    objects = []
    for lang, standard in (("c", "c11"), ("c++", "c++20")):
        compiled = []
        for source in (host, caller):
            obj = t.work / (source.stem + "-" + lang + (".obj" if WINDOWS else ".o"))
            t.native(cc, "-x", lang, "-std=" + standard, *flags, "-c", source, "-o", obj)
            compiled.append(obj)
        objects.append(compiled)
        mode = ("--incremental",) if lang == "c++" else ()
        t.output(entry, "", "--release", "--link", compiled[0], *mode)
    for index in range(2):
        test = t.work / ("client.exe" if WINDOWS else "client")
        t.native(cc, objects[index][0], objects[1-index][1], "-o", test)
        t.native(test)

    # The compiler must reject host drift at the prototype, before any linking.
    bad = t.write("bad.c", '''#include "main.imports.h"
#ifdef __cplusplus
extern "C"
#endif
int32_t ping(int32_t x) { return x; }
''')
    for lang in ("c", "c++"):
        result = subprocess.run([cc, "-x", lang, "-fsyntax-only", bad], cwd=t.work, capture_output=True, timeout=30)
        require(result.returncode != 0 and b"ping" in result.stderr, result)

    if t.sanitize:
        t.run(entry, "--emit=c", "--release")
        test = t.work / ("checked.exe" if WINDOWS else "checked")
        t.native(cc, *sanitizer_flags(), "-I", t.sources / "src", entry.with_suffix(".c"),
                 host, *LINK_LIBS, "-lm", "-o", test)
        t.native(test)


def generation(t, cc):
    entry = t.write("main.xts", SOURCE)
    alias = t.write("aliases.xts", ALIASES)
    t.check(entry)
    t.run(entry, "--emit=header")
    exports = entry.with_suffix(".h")
    original = exports.read_bytes()
    require(b"xts_api_identity_" in original and b"host_push" not in original, original)
    t.run(entry, "--emit=decl")
    decl = entry.with_suffix(".d.xts").read_bytes()
    require(b"export declare fn identity" in decl and b"host_send" not in decl, decl)
    t.run(entry, EMIT)
    imports = entry.with_suffix(".imports.h")
    header = imports.read_text()
    prototypes = [s for s in header.splitlines() if s.startswith("XTSC_IMPORT_API ")]
    require(len(prototypes) == 5 and header.count(" ping(") == header.count(" alias_key(") == 1, header)
    require("host_quiet(void)" in header and "host_trace" not in header, header)
    require("/* borrow */ xts_string p_key, int32_t p_first, int32_t p_last" in header, header)
    require("alias_key(/* borrow */ xts_string p_first, /* borrow */ xts_string p_last, xts_string p_plain)" in header, header)
    require("UTF-16" in header and "during the call" in header and "xts_api_identity_" not in header, header)
    require(exports.read_bytes() == original, "import emission overwrote the export header")
    compile_hosts(t, cc, entry, header)

    # Explicit output, cache isolation from exports, active when branches and
    # alias edits. No native toolchain is needed to write a header.
    path = t.work / "host contracts.h"
    cache = ("--cache-dir", t.work / "cache", "--verbose", "--release", "-o", path)
    t.run(entry, "--emit=header", *cache)
    require(path.read_bytes() == original, path)
    for state in ("miss", "hit"):
        result = t.run(entry, EMIT, *cache, "--cc", "not-a-compiler")
        require(path.read_text() == header and ("cache " + state).encode() in result.stderr, result)
    t.run(entry, EMIT, *cache, "--feature", "trace")
    require("host_trace(xts_api_mut_slice_u8 p_data)" in path.read_text() and "host_quiet" not in path.read_text(), path)
    for prefix, hit, names in [("host_", False, ["host_send", "host_push", "host_quiet"]),
                               ("alias_", False, ["alias_key"]), ("host_", True, ["host_send", "host_push", "host_quiet"])]:
        result = t.run(entry, EMIT, *cache, "--import-prefix", prefix)
        current = path.read_text()
        require(re.findall(r"^XTSC_IMPORT_API [^(]*? (\w+)\(", current, re.M) == names, current)
        require(("xts_api_record_" in current) == (prefix == "host_"), current)
        require((b"cache hit" in result.stderr) == hit, result)
    alias.write_bytes(ALIASES.replace("borrow ", "").encode())
    t.run(entry, EMIT, *cache)
    require("alias_key(xts_string p_first, /* borrow */ xts_string p_last" in path.read_text(), path)
    require(imports.read_text() == header, "explicit output changed the default import header")


def conflicts(t):
    first = t.write("a.xts", 'export declare fn first(x: i32): i32 from "shared_fn";\n')
    prefix = '// second declaration\nexport declare fn other'
    same = prefix + '(n: i32): i32 from "shared_fn";\n'
    second = t.write("b.xts", same)
    entry = t.write("conflict.xts", '''import { first } from "./a";
import { other } from "./b";
fn main(): void {}
''')
    path = t.work / "protected.h"
    t.run(entry, EMIT, "-o", path)
    before = path.read_bytes()
    require(before.count(b" shared_fn(") == 1, before)
    with session(t.compiler, t.work) as send:
        for seq, sig in enumerate(["(n: i32): i32", "(n: u32): i32", "(n: i32): u32", "(): i32", "(n: i32): i32"], 1):
            changed = same.replace("(n: i32): i32", sig)
            second.write_bytes(changed.encode())
            payload, _ = send("check", entry, seq)
            check = t.check(entry, status=int(changed != same))
            require(json.loads(payload) == check, payload)
            if changed == same:
                continue
            expected, = check["diagnostics"]
            require(expected["code"] == "conflicting_c_extern" and expected["symbol"] == "shared_fn", expected)
            require(expected["line"] == 2 and Path(expected["path"]) == second, expected)
            require(Path(expected["previous"]["path"]) == first and expected["previous"]["line"] == 1, expected)
            require(changed[expected["start"]:expected["end"]] == '"shared_fn"', expected)
            for flags in [(EMIT,), (EMIT, "--import-prefix", "other_"), ("--emit=c",), ("--emit=header",), ("--emit=obj",), (), ("--incremental",)]:
                result = t.run(entry, *flags, "-o", path, status=1)
                require(json.loads(result.stdout)["diagnostics"] == [expected], result)
                require(path.read_bytes() == before, flags)
    require(not list(t.work.glob(".xtsc-build.*")), "leftover staging files")


def boundaries(t, cc):
    path = t.work / "host.h"
    path.write_bytes(b"preserve")
    for text, code in (
        ("declare fn bad(): string;", "unsupported_c_extern"),
        ("declare fn bad(borrow x: i32): void;", "invalid_native_borrow"),
        ('declare fn bad(): void from "bad-name";', "invalid_c_extern_symbol"),
        ('nogc fn render(x: string): string { return x + "!"; }', "no_gc_violation"),
        ('declare fn ok(): void from "class";', "reserved_import_name"),
        ('declare fn ok(): void from "size_t";', "reserved_import_name"),
    ):
        entry = t.write("invalid.xts", text)
        if code == "reserved_import_name":
            t.check(entry)
            t.run(entry, "--emit=c")
        result = t.run(entry, EMIT, "-o", path, status=1)
        require(json.loads(result.stdout)["diagnostics"][0]["code"] == code, result)
        require(path.read_bytes() == b"preserve", result)

    mixed = t.write("mixed.xts", '''declare fn malloc(size: usize): Ptr<u8>;
declare fn label(): void from "class";
declare fn foo(): void from "app_DoIt";
''')
    t.run(mixed, EMIT, "--import-prefix", "app_", "-o", path)
    require("app_DoIt(void)" in path.read_text() and "malloc(" not in path.read_text(), path)
    t.native(cc, "-std=c++20", "-Werror", "-fsyntax-only", "-x", "c++", path)

    # Non-ABI exports and modules with no declarations must not force a main
    # or get validated as a native export library.
    entry = t.write("entry.xts", '''import * as time from "time";
export fn text(): string { return "hello"; }
''')
    before = entry.read_bytes()
    t.run(entry, EMIT, "-o", path)
    require(b"xts_string" not in path.read_bytes() and b"XTSC_IMPORT_API " not in path.read_bytes(), path)
    t.native(cc, "-std=c11", "-fsyntax-only", "-x", "c", path)
    for flags in [("--import-prefix", "api_"), (EMIT, "--import-prefix", "bad-"),
                  (EMIT, "--import-prefix", "api_", "--import-prefix", "b_")]:
        result = t.run(entry, *flags, status=2)
        require(json.loads(result.stdout)["diagnostics"][0]["code"] == "invalid_arguments", result)
    result = t.run(entry, EMIT, "-o", entry, status=1)
    require(json.loads(result.stdout)["diagnostics"][0]["code"] == "output_conflict" and entry.read_bytes() == before, result)
    for flags in [("--metrics",), ("--incremental",), ("--link", "missing.obj"), ("--check", "--json"), ("--no-alloc",)]:
        result = t.run(entry, EMIT, *flags, status=2)
        require(json.loads(result.stdout)["diagnostics"][0]["code"] == "invalid_arguments", result)


def verify(t):
    cc = toolchain(t.sources.parent)
    generation(t, cc)
    conflicts(t)
    boundaries(t, cc)


if __name__ == "__main__":
    verify_stages(verify, "C/C++ import headers, host ABI, conflicts and cache edits", sanitizers=True)
