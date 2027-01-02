#!/usr/bin/env python3
"""Verify native pointer qualifiers, opaque addresses, host ABI and incremental edits."""
import json
from pathlib import Path
import re
import subprocess

from async_tcp_test import LINK_LIBS, sanitizer_flags, toolchain
from native_stage_test import require, verify_stages
from self_host import WINDOWS
from verify_check_server import session


LIB = '''export fn load<T>(p: ReadonlyPtr<T>): T { unsafe(() => { return ptrRead(p); }); }
export fn identity<T>(p: T): T { return p; }
export fn rank(p: Ptr<u8>): i32 { return 1; }
export fn rank(p: ReadonlyPtr<u8>): i32 { return 2; }
export fn rank(p: Ptr<void>): i32 { return 3; }
export fn rank(p: ReadonlyPtr<void>): i32 { return 4; }
export fn choose(p: ReadonlyPtr<u8>): i32 { return 5; }
export fn choose(p: Ptr<void>): i32 { return 6; }
export fn choose(p: ReadonlyPtr<void>): i32 { return 7; }
export fn view(p: Ptr<u8>): ReadonlyPtr<u8> { return p; }
export fn empty(p: ReadonlyPtr<void>): boolean { return ptrIsNull(p); }
'''

MAIN = '''import * as api from "./views";
type ByteView = { data: ReadonlyPtr<u8>; length: usize; };
fn main(): i32 {
  let bytes: Array<u8, 3> = [11, 22, 33];
  let text = "ok";
  unsafe(() => {
    let p = addressOf(bytes[0]);
    let q: ReadonlyPtr<u8> = p;
    let buf: ByteView = { data: p, length: 3 };
    const ref: ReadonlyPtr<ByteView> = addressOf(buf);
    const dst: Ptr<void> = p;
    const src: ReadonlyPtr<void> = ptrOffset(q, 2);
    if (api.empty(src) || !api.empty(nullPtr()) || sizeOf(src) != sizeOf(p)) { return 1; }
    if (api.rank(p) != 1 || api.rank(q) != 2 || api.rank(dst) != 3 || api.rank(src) != 4) { return 2; }
    if (api.choose(p) != 5 || api.choose(dst) != 6 || api.choose(src) != 7) { return 3; }
    if (api.load(q) != 11 || api.load(p) != 11 || ptrRead(src as ReadonlyPtr<u8>) != 33) { return 4; }
    const a = true ? p : q;
    const b = false ? q : p;
    ptrWrite(dst as Ptr<u8>, 44);
    if (ptrRead(a) != 44 || ptrReadVolatile(b) != 44) { return 5; }
    const outer: ReadonlyPtr<Ptr<u8>> = addressOf(p);
    const inner: Ptr<ReadonlyPtr<u8>> = addressOf(q);
    const both: ReadonlyPtr<ReadonlyPtr<u8>> = inner;
    ptrWrite(ptrReadVolatile(outer), 55);
    if (ptrRead(ptrRead(both)) != 55) { return 6; }
    ptrWrite(inner, ptrOffset(p, 1));
    if (ptrReadVolatile(ptrReadVolatile(both)) != 22) { return 7; }
    ptrWriteVolatile(inner, p);
    ptrWrite(api.identity(p), 66);
    if (ptrRead(api.identity(q)) != 66 || ptrRead(api.view(p)) != 66) { return 8; }
    if (api.load(ptrRead(ref).data) != 66 || ptrRead(ref).length != 3) { return 9; }
    const label: ReadonlyPtr<string> = addressOf(text);
    if (ptrRead(label) != "ok") { return 10; }
    return 0;
  });
}
'''

HOST_API = '''declare fn pixels(): ReadonlyPtr<u8> from "host_pixels";
declare fn copy(src: ReadonlyPtr<void>, dst: Ptr<void>): boolean from "host_copy";
declare fn redirect(a: Ptr<ReadonlyPtr<u8>>, b: ReadonlyPtr<Ptr<u8>>,
                    c: ReadonlyPtr<ReadonlyPtr<u8>>): void from "host_redirect";
export fn next(p: ReadonlyPtr<u8>): ReadonlyPtr<u8> {
  unsafe(() => { return ptrOffset(p, 1); });
}
fn main(): i32 {
  let byte: u8 = 0;
  unsafe(() => {
    let dst = addressOf(byte);
    let src = pixels();
    if (ptrIsNull(src) || ptrRead(src) != 12 || !copy(next(src), dst) || byte != 34) { return 1; }
    redirect(addressOf(src), addressOf(dst), addressOf(src));
    if (ptrRead(src) != 56 || byte != 78) { return 2; }
    return 0;
  });
}
'''

HOST = '''#include "host.imports.h"
#include "host.h"
static const uint8_t image[] = {12, 34, 56};
const uint8_t *host_pixels(void) { return image; }
bool host_copy(const void *src, void *dst) {
    if (src != image + 1) return false;
    *(uint8_t *)dst = *(const uint8_t *)src;
    return true;
}
void host_redirect(const uint8_t **a, uint8_t *const *b, const uint8_t *const *c) {
    if (*c == image && **b == 34) {
        *a = image + 2;
        **b = 78;
    }
}
'''


def native_cases(t, cc):
    t.write("views.xts", LIB)
    main = t.write("main.xts", MAIN)
    t.check(main)
    example = t.sources / "examples" / "readonly-pointer.xts"
    for entry, expected in ((main, ""), (example, "128\n255\n")):
        for mode in ((), ("--incremental",)):
            metrics = t.output(entry, expected, "--release", "--no-alloc", "--metrics", *mode)
            memory = json.loads(metrics)["memory"]
            require(memory["allocatedBytes"] == memory["objectAllocations"] == 0, memory)

    host = t.write("host.xts", HOST_API)
    for emit in ("import-header", "header", "decl", "c"):
        t.run(host, "--emit=" + emit, "--release")
    imports = host.with_suffix(".imports.h").read_text()
    for prototype in ("const uint8_t * host_pixels(void)", "host_copy(const void * p_src, void * p_dst)",
                      "host_redirect(const uint8_t * * p_a, uint8_t * const * p_b, const uint8_t * const * p_c)"):
        require(prototype in imports, imports)
    header = host.with_suffix(".h").read_text()
    require(re.search(r"const uint8_t \* xts_api_next_[0-9a-f]+\(const uint8_t \*\)", header), header)
    decl = host.with_suffix(".d.xts")
    require("next(p: ReadonlyPtr<u8>): ReadonlyPtr<u8>" in decl.read_text(), decl.read_text())
    t.check(decl)

    code = t.write("bridge.c", HOST)
    bad = t.write("bad.c", HOST.replace("const uint8_t *host_pixels", "uint8_t *host_pixels"))
    strict = ["-pedantic-errors", "-Wall", "-Wextra", "-Werror", "-Wcast-qual"]
    for lang, standard in (("c", "c11"), ("c++", "c++20")):
        args = [cc, "-x", lang, "-std=" + standard, *strict]
        obj = t.work / ("bridge-" + lang + (".obj" if WINDOWS else ".o"))
        t.native(*args, "-c", code, "-o", obj)
        failed = subprocess.run([*args, "-fsyntax-only", bad], cwd=t.work, capture_output=True, timeout=30)
        require(failed.returncode and b"host_pixels" in failed.stderr, failed)
        for mode in ((), ("--incremental",)):
            t.output(host, "", "--release", "--link", obj, *mode)

    if t.sanitize:
        t.run(main, "--emit=c", "--release")
        exe = t.work / ("checked.exe" if WINDOWS else "checked")
        for source, extra in ((main, ()), (host, (code,))):
            t.native(cc, *sanitizer_flags(), "-Werror=cast-qual", "-Werror=incompatible-pointer-types",
                     "-Werror=incompatible-pointer-types-discards-qualifiers", "-I", t.sources / "src",
                     source.with_suffix(".c"), *extra, *LINK_LIBS, "-lm", "-o", exe)
            t.native(exe)


def unchanged_code(t):
    # Same source and output path for both builds. Only the parameter's
    # write permission changes. Vary one pixel per scan to keep work live.
    source = '''fn alpha(p: Ptr<u8>, pixels: usize): usize {
  let total: usize = 0;
  unsafe(() => {
    for (let i: usize = 0; i < pixels; i++) {
      total += ptrRead(ptrOffset(p, i * 4 + 3)) as usize;
    }
  });
  return total;
}
fn main(): i32 {
  let data: Array<u8, 65536>;
  for (let i: usize = 0; i < 65536; i++) { data[i] = (i % 251) as u8; }
  let sum: usize = 0;
  unsafe(() => {
    for (let j: usize = 0; j < 1024; j++) {
      data[j * 4 + 3] = (j % 239) as u8;
      sum += alpha(addressOf(data[0]), 16384);
    }
  });
  std.println(sum);
  return 0;
}
'''
    total = sum((4 * i + 3) % 251 for i in range(16384))
    expected = 0
    for j in range(1024):
        total += j % 239 - (4 * j + 3) % 251
        expected += total
    exe = t.work / "scan.exe"
    for mode in ((), ("--incremental",)):
        images = []
        for pointer in ("Ptr", "ReadonlyPtr"):
            entry = t.write("scan.xts", source.replace("Ptr<u8>", pointer + "<u8>"))
            t.run(entry, "--release", "--no-cache", "--metrics", "--no-alloc", *mode, "-o", exe)
            result = t.native(exe)
            require(int(result.stdout) == expected, result)
            require(json.loads(result.stderr)["memory"]["allocatedBytes"] == 0, result)
            images.append(exe.read_bytes())
        if WINDOWS:
            require(images[0] == images[1], f"qualified pointer changed release PE: {mode}")


def boundaries(t):
    start = '''fn use(p: Ptr<u8>): void {}
fn set<T>(p: Ptr<T>, item: T): void { unsafe(() => { ptrWrite(p, item); }); }
fn test(p: ReadonlyPtr<u8>, q: Ptr<u8>, r: ReadonlyPtr<void>, w: Ptr<void>,
        slot: Ptr<ReadonlyPtr<u8>>, outer: ReadonlyPtr<Ptr<u8>>, rw: Ptr<Ptr<u8>>, n: u8): void {
  unsafe(() => {
    '''
    cases = {
        "readonly_pointer_write": [
            "ptrWrite(p, 1);", "ptrWriteVolatile(p, 2);", "ptrWrite(ptrOffset(p, 1), 3);",
            "ptrWrite(ptrRead(slot), 4);", "ptrWrite(outer, q);",
            "const v = true ? p : q; ptrWrite(v, 5);", "const v = true ? q : p; ptrWrite(v, 6);"],
        "readonly_pointer_cast": [
            "const a = p as Ptr<u8>;", "const a = p as Ptr<void>;", "const a = r as Ptr<u8>;",
            "const a = (p as ReadonlyPtr<void>) as Ptr<u32>;"],
        "readonly_pointer_indirection": [
            "const a = slot as Ptr<Ptr<u8>>;", "const a = rw as Ptr<ReadonlyPtr<u8>>;",
            "const a = slot as Ptr<void>;", "const a = p as ReadonlyPtr<Ptr<u8>>;"],
        "opaque_pointer_access": [
            f"{op}({p}{arg});" for p in ("r", "w") for op, arg in (
                ("ptrRead", ""), ("ptrReadVolatile", ""), ("ptrOffset", ", 0"),
                ("ptrWrite", ", 0"), ("ptrWriteVolatile", ", 0"))],
        "type_mismatch": [
            "const a: Ptr<u8> = p;", "const a: Ptr<void> = p;", "const a: ReadonlyPtr<u8> = r;",
            "const a: Ptr<u8> = w;", "const a: Ptr<ReadonlyPtr<u8>> = rw;",
            "const a: ReadonlyPtr<ReadonlyPtr<u8>> = rw;", "const a: ReadonlyPtr<void> = slot;",
            "ptrWrite(rw, p);", "const a: Ptr<void> = rw;"],
        "argument_type": ["use(p);", "set(p, n);"],
    }
    for code, bodies in cases.items():
        for body in bodies:
            source = start + body + "\n  });\n}\n"
            entry = t.write("bad.xts", source)
            diag, = t.check(entry, status=1)["diagnostics"]
            require(diag["code"] == code and diag["line"] == 6, (body, diag))
            require(diag["start"] < diag["end"] and diag["actual"], diag)
            if code != "opaque_pointer_access":
                require(diag["expected"] != diag["actual"], diag)
    for source, code in (
        ("fn f(p: ReadonlyPtr<u8>): u8 { return ptrRead(p); }", "unsafe_required"),
        ("fn f(p: ReadonlyPtr<u8>): void { ptrOffset(p, 1); }", "unsafe_required"),
        ("fn f(p: ReadonlyPtr<void>): void { const a = p as ReadonlyPtr<u8>; }", "unsafe_required"),
        ("fn f(p: ReadonlyPtr<u8>): Ptr<u8> { return p; }", "type_mismatch"),
        ("fn f(p: ReadonlyPtr<Slice<u8>>): void {}", "invalid_type_arguments"),
        ("fn f(p: ReadonlyPtr<u8> | null): void {}", "invalid_nullable_type"),
        ("class C { x: i32; } fn f(p: ReadonlyPtr<C>): void {}", "invalid_class_pointer"),
        ("declare fn f(): string;", "unsupported_c_extern"),
    ):
        result = t.check(t.write("bad.xts", source), status=1)
        require(result["diagnostics"][0]["code"] == code, result)
    # Never dereference the invalid address. Multiplication must trap first.
    trap = t.write("trap.xts", '''fn main(): void {
  unsafe(() => {
    const p = nullPtr() as ReadonlyPtr<u32>;
    const huge: usize = 9223372036854775808;
    std.println(ptrIsNull(ptrOffset(p, huge)));
  });
}
''')
    exe = t.work / "trap.exe"
    t.run(trap, "--release", "-o", exe)
    result = subprocess.run([exe], cwd=t.work, capture_output=True, timeout=15)
    require(result.returncode and b"pointer offset overflow" in result.stderr, result)


def edits(t, cc):
    # Changing only the qualifier changes the signature and nested record
    # identity. A restored source must hit the original header cache.
    source = '''type View = { data: Ptr<u8>; };
export fn echo(v: View): View { return v; }
export fn advance(p: Ptr<u8>): Ptr<u8> { unsafe(() => { return ptrOffset(p, 1); }); }
'''
    headers = []
    for qualifier in ("Ptr", "ReadonlyPtr", "Ptr"):
        lib = t.write("lib.xts", source.replace("Ptr", qualifier))
        result = t.run(lib, "--emit=header", "--cache-dir", t.work / "cache", "--verbose")
        require((b"cache hit" in result.stderr) == (len(headers) == 2), result)
        header = lib.with_suffix(".h").read_text()
        record, = re.findall(r"} xts_api_record_([0-9a-f]+);", header)
        digest, = re.findall(r"xts_api_echo_([0-9a-f]+)", header)
        name, = re.findall(r"xts_api_advance_[0-9a-f]+", header)
        headers.append((record, digest, name))
        if qualifier == "ReadonlyPtr" and WINDOWS:
            t.run(lib, "--release", "--emit=dll")
            caller = t.write("caller.cpp", '''#include "lib.h"
int main() {
    const uint8_t bytes[] = {3, 4};
    return ADVANCE(bytes) != bytes + 1;
}
'''.replace("ADVANCE", name))
            t.native(cc, "-std=c++20", "-Werror", "-Wcast-qual", caller, lib.with_suffix(".dll"), "-o", "caller.exe")
            t.native(t.work / "caller.exe")
    require(headers[0] == headers[2] and all(a != b for a, b in zip(*headers[:2])), headers)

    src = 'export declare fn read(p: Ptr<u8>): Ptr<u8> from "same_name";\n'
    t.write("left.xts", src)
    entry = t.write("cache.xts", '''import { read } from "./left";
import { other } from "./right";
fn main(): void {}
''')
    saved = entry.with_suffix(".imports.h")
    with session(t.compiler, t.work) as send:
        for seq, (param, ret) in enumerate((("Ptr", "Ptr"), ("ReadonlyPtr", "Ptr"),
                                           ("Ptr", "ReadonlyPtr"), ("Ptr", "Ptr")), 1):
            text = f'export declare fn other(p: {param}<u8>): {ret}<u8> from "same_name";\n'
            other = t.write("right.xts", text)
            payload, _ = send("check", entry, seq)
            status = int(seq in (2, 3))
            check = t.check(entry, status=status)
            require(json.loads(payload) == check, payload)
            t.run(entry, "--emit=import-header", status=status)
            if seq == 1:
                before = saved.read_bytes()
                require(before.count(b" same_name(") == 1, before)
            if status:
                diag, = check["diagnostics"]
                require(diag["code"] == "conflicting_c_extern" and Path(diag["path"]) == other, diag)
                for mode in (("--emit=c",), ("--incremental",)):
                    t.run(entry, *mode, "-o", saved, status=1)
            require(saved.read_bytes() == before, text)


def verify(t):
    cc = toolchain(t.sources.parent)
    native_cases(t, cc)
    unchanged_code(t)
    boundaries(t)
    edits(t, cc)


if __name__ == "__main__":
    verify_stages(verify, "read-only and opaque pointers, C/C++ contracts and cache edits", sanitizers=True)
