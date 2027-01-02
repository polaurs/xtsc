#!/usr/bin/env python3
"""Validate synchronous host views copied into XTS string storage."""
import json
import subprocess
import sys

from async_tcp_test import LINK_LIBS, cache_transitions, check_format, sanitizer_flags, toolchain
from native_stage_test import require, verify_stages
from verify_check_server import session, single
from verify_native_borrow import memory, sites


API = '''export declare fn get(n: i32, tag: i32): copy string from "host_text";
export declare fn echo(borrow text: string): copy string from "host_echo";
export declare fn valid(borrow text: string, n: i32, tag: i32): boolean from "host_valid";
export declare fn next(): copy string from "host_next";
export declare fn calls(): i32 from "host_calls";

export fn label(n: i32, tag: i32): string {
  unsafe(() => { return get(n, tag); });
}
export fn fallback(n: i32): string {
  const text = label(n, 65);
  if (text.length == 0) { return label(1, 66); }
  return text;
}
'''

HOST = r'''#ifdef __cplusplus
#define XTSC_IMPORT_NOEXCEPT
#define NX noexcept
#else
#define NX
#endif
#include "host.h"
static uint16_t scratch[4097];
static int32_t count;

xts_string host_text(int32_t n, int32_t tag) NX {
    xts_string value = {scratch, (size_t)n};
    if (n == 0) { value.data = NULL; return value; }
    if (n < 0) {
        value.len = 1;
        if (n == -1) value.data = NULL;
        if (n == -2) value.len = SIZE_MAX;
        if (n == -3) value.data = (const uint16_t *)((uintptr_t)scratch + 1);
        if (n == -4) value.data = (const uint16_t *)(UINTPTR_MAX - 1);
        return value;
    }
    for (int32_t i = 0; i < n; ++i) scratch[i] = (uint16_t)tag;
    if (n == 4) {
        scratch[1] = 0;
        scratch[2] = 0xd83c;
        scratch[3] = 0xdf32;
    }
    return value;
}

xts_string host_echo(xts_string text) NX { return text; }
xts_string host_next(void) NX { return host_text(1, 65 + count++); }
int32_t host_calls(void) NX { return count; }
bool host_valid(xts_string text, int32_t n, int32_t tag) NX {
    if (text.len != (size_t)n) return false;
    for (int32_t i = 0; i < n; ++i) if (text.data[i] != tag) return false;
    return true;
}
'''

SHORT = r'''import * as api from "./api";
fn pair(a: string, b: string): boolean { return a == "A" && b == "B"; }
fn main(): i32 {
  unsafe(() => {
    if (!pair(api.next(), api.next()) || api.calls() != 2) { return 1; }
    if (api.get(4, 65) != "A\0🌲" || api.get(0, 65) != "") { return 2; }
    const first = api.get(4, 65);
    const second = api.get(4, 66);
    if (first != "A\0🌲" || second != "B\0🌲") { return 3; }
    if (api.echo("id-" + 42) != "id-42") { return 4; }
    const saved = api.label(1, 65);
    let caption = saved;
    if (saved.length > 0) { caption = "C"; }
    if (caption != "C" || saved != "A") { return 5; }
    let a = api.label(1, 65);
    let b = api.label(1, 66);
    b = ((a));
    a = api.label(1, 67);
    if (b != "A" || a != "C") { return 6; }
    a = api.echo(a);
    if (a != "C") { return 7; }
    if (api.fallback(0) != "B" || api.fallback(1) != "A") { return 8; }
    if ((false ? api.next() : api.get(1, 68)) != "D" || api.calls() != 2) { return 9; }
    api.next();
    if (api.calls() != 3) { return 10; }
    for (let i: i32 = 0; i < 10000; i++) {
      if (!api.valid(api.get(64, 65 + i % 20), 64, 65 + i % 20)) { return 11; }
    }
    return 0;
  });
}
'''

LONG = '''import * as api from "./api";
fn early(n: i32): i32 {
  unsafe(() => {
    let a = api.get(n, 65);
    let b = api.get(0, 66);
    b = a;
    a = api.get(1, 67);
    if (a == "C" && api.valid(b, n, 65)) { return 0; }
    return 1;
  });
}
fn main(): i32 {
  unsafe(() => {
    if (early(4097) != 0) { return 1; }
    for (let i: i32 = 0; i < 10000; i++) {
      const s = api.label(65, 65);
      if (!api.valid(s, 65, 65)) { return 2; }
      if (i % 2 == 0) { continue; }
      api.get(65, 66);
    }
    return 0;
  });
}
'''

ESCAPE = '''import * as api from "./api";
fn capture(): () => string {
  const saved = api.label(65, 65);
  return () => saved;
}
fn keep(): string {
  let a = api.label(65, 65);
  let b = api.label(1, 66);
  b = a;
  a = api.label(1, 67);
  return b;
}
fn held(): string {
  const value = api.label(65, 65);
  let alias = value;
  if (alias.length == 0) { alias = "empty"; }
  return alias;
}
fn keepGuard(): string {
  const first = api.label(65, 65);
  if (first.length > 0) { return first + "B"; }
  return first;
}
type Held = { value: string; };
fn make(n: i32): Held { return { value: api.label(65, n) }; }
fn churn(): usize {
  let held = make(65);
  let total: usize = 0;
  for (let i: i32 = 0; i < 200000; i++) {
    total += held.value.length;
    held = make(66 + i % 20);
  }
  return total;
}
async fn main(): Promise<i32> {
  const saved = capture();
  for (let i: i32 = 0; i < 2000; i++) {
    if (api.label(65, 67).length != 65) { return 1; }
  }
  await std.os.sleep(1);
  if (churn() != 13000000) { return 4; }
  await std.os.sleep(1);
  if (saved() != "S65" || keep() != "S65" || held() != "S65") { return 2; }
  if (keepGuard() != "S65B") { return 3; }
  return 0;
}
'''.replace("S65", "A" * 65)


def declarations(t, main):
    for source, code in [
        ("declare fn f(): string;", "unsupported_c_extern"),
        ("fn f(): copy string { return \"\"; }", "parse_error"),
        ("declare fn f(): copy i32;", "invalid_native_copy"),
        ("declare fn f(): copy Ptr<string>;", "invalid_native_copy"),
        ("declare fn f(): copy string | null;", "invalid_native_copy"),
        ("type T = { x: i32; }; declare fn f(): copy T;", "invalid_native_copy"),
        ("declare fn f(): copy string; fn main(): void { f(); }", "unsafe_required"),
        ('declare fn f(): copy string; declare fn g(): i32 from "f";', "conflicting_c_extern"),
        ("declare fn f(): copy string; fn main(): void { unsafe(() => { const g = f; g(); }); }",
         "invalid_function_value_signature"),
    ]:
        path = t.write("invalid.xts", source)
        issue = t.check(path, status=1)["diagnostics"][0]
        require(issue["code"] == code, (source, issue))
        if code == "unsupported_c_extern":
            require("copy string" in issue["message"], issue)
        for flag in ("--emit=c", "--emit=import-header", "--release"):
            result = t.run(path, flag, "--no-cache", status=1)
            require(json.loads(result.stdout or result.stderr)["diagnostics"][0] == issue, result)
    t.check(t.write("shadow.xts", '''type copy = { id: i32; };
declare fn get(): copy from "host_get";
fn plain(copy: i32): i32 { return copy; }
'''))
    for flag, code in [("--no-alloc", "no_alloc_violation"), ("--no-gc", "no_gc_violation")]:
        issue = t.check(main, flag, status=1)["diagnostics"][0]
        require(issue["code"] == code and "native call" in issue["message"], issue)
    item, = t.query(main, "--complete", "api.ec")["items"]
    require(item["signatures"] == ["echo(borrow text: string): copy string"], item)
    raw = API.replace("copy string", "copy    string").encode()
    require(t.run("fmt", "--stdin", data=raw).stdout == API.encode(), "copy formatting")


def invalid_views(t, host):
    for n, error in [(-1, "invalid native string data"), (-2, "native string length overflow"),
                     (-3, "invalid native string data"), (-4, "native string length overflow")]:
        file = t.write("invalid-view.xts", f'''import * as api from "./api";
fn main(): void {{
  unsafe(() => {{ std.println(api.get({n}, 65).length); }});
}}
''')
        binary = t.work / "invalid.exe"
        t.run(file, "--release", "--no-cache", "--link", host, "-o", binary)
        proc = subprocess.run([binary], cwd=t.work, capture_output=True, timeout=15)
        require(proc.returncode and error.encode() in proc.stderr and b"line 3" in proc.stderr, proc)


def edits(t, api, host):
    caller = t.write("consumer.xts", '''import * as api from "./api";
fn main(): void { std.println(api.label(1, 65)); }
''')
    # Keep the signature and offsets stable. Swapping a literal for a
    # producer changes the private destination ABI used by the caller.
    literal = API.replace("get(n, tag);", '"Z";'.ljust(len("get(n, tag);")))
    with session(t.compiler, t.work, debug=True) as send:
        for seq, (text, cache) in enumerate(cache_transitions(API, literal), 1):
            api.write_bytes(text.encode())
            payload, trace = send("check", caller, seq)
            require(payload == single(t.compiler, t.work, "check", caller), trace[0])
            log = t.output(caller, "A\n" if text == API else "Z\n", "--metrics", "--link", host,
                           "--release", "--incremental", "--cache-dir", t.work / "edits", "--verbose")
            require(f"C/ABI cache {cache}".encode() in log, log)
            memory(log, 0)
        for seq, text in enumerate([API.replace("copy string", "     string"), API], 8):
            api.write_bytes(text.encode())
            result, _ = send("check", caller, seq)
            require(json.loads(result) == t.check(caller, status=int(text != API)), result[:600])


def verify(t):
    example = t.sources / "examples/native-return"
    demo = t.write("demo.xts", (example / "main.xts").read_text("utf-8"))
    check_format(t.compiler, demo, t.work)
    memory(t.output(demo, "Tab 1\nTab 2\n", "--release", "--metrics", "--link", example / "host.c"), 0)
    api = t.write("api.xts", API)
    short = t.write("short.xts", SHORT)
    long = t.write("long.xts", LONG)
    escape = t.write("escape.xts", ESCAPE)
    declarations(t, short)
    report = sites(t, short)
    copies = [s for s in report if s["kind"] == "native-string-copy"]
    require({s["storage"] for s in copies} == {"local", "caller"}, copies)
    require(all(s["allocation"] == "conditional" for s in copies), copies)
    native = [s for s in report if s["kind"] == "native-call"]
    require(len(native) >= len(copies) and all(s["allocation"] == "unknown" for s in native), report)
    require([s["storage"] for s in report if s["kind"] == "string-snapshot"] == ["local"], report)
    require(not any(s["kind"] == "string-snapshot" for s in sites(t, escape)), "escaped destination")

    t.run(short, "--emit=import-header", "-o", "host.h")
    header = (t.work / "host.h").read_text()
    require("xts_string host_echo(/* borrow */ xts_string p_text)" in header
            and header.count("Host owns the result") == 3, header)
    cc = toolchain(t.sources.parent)
    host = t.write("host.c", HOST)
    for language, standard in [("c", "c11"), ("c++", "c++20")]:
        obj = t.work / (standard + ".o")
        t.native(cc, "-x", language, "-std=" + standard, "-pedantic-errors", "-Werror", "-O2",
                 "-c", host, "-o", obj)
        for path, amount in [(short, 0), (long, 2 * 4097 * 2 + 15000 * 65 * 2), (escape, None)]:
            t.check(path)
            flags = ["--release", "--metrics", "--link", obj]
            if language == "c++" and sys.platform != "linux":
                flags.append("--incremental")
            stderr = t.output(path, "", *flags)
            if amount is not None:
                memory(stderr, amount)
            else:
                stats = json.loads(stderr)
                require(stats["gc"]["cycles"] > 0 and stats["gc"]["reclaimedBytes"] > 0, stats)
                require(65 * 2 <= stats["memory"]["heapUsed"] < stats["memory"]["allocatedBytes"], stats)
            if not t.sanitize or language != "c":
                continue
            generated = t.work / "checked.c"
            binary = t.work / "checked.exe"
            t.run(path, "--metrics", "--emit=c", "--no-cache", "-o", generated)
            code = generated.read_text("utf-8")
            require("xts_copy_native_string(xts_native_host_text(" in code, path)
            runtime = t.sources / "src"
            libs = ("-lm", "-lpthread") if sys.platform == "linux" else LINK_LIBS
            t.native(cc, *sanitizer_flags(), "-I", runtime, "-I", runtime / "runtime",
                     generated, host, *libs, "-o", binary)
            stats = t.native(binary)
            if amount is not None:
                memory(stats.stderr, amount)
    invalid_views(t, host)
    if sys.platform != "linux":
        edits(t, api, host)


if __name__ == "__main__":
    verify_stages(verify, "managed native string results, UTF-16, lifetime, C/C++ and cache edits",
                  sanitizers=True)
