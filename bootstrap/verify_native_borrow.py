#!/usr/bin/env python3
"""Verify synchronous native string lifetimes across C, XTS modules and compiled interfaces."""
import json
import shutil
import sys

from async_tcp_test import LINK_LIBS, cache_transitions, check_format, sanitizer_flags, toolchain
from native_stage_test import require, verify_stages
from verify_check_server import session, single


def sites(t, file):
    return json.loads(t.run(file, "--release", "--explain-alloc", "--json").stdout)["sites"]


def memory(stderr, allocated, used=0):
    stats = json.loads(stderr.splitlines()[-1])
    m = stats["memory"]
    require((m["allocatedBytes"], m["heapUsed"]) == (allocated, used), stats)
    require(m["objectAllocations"] == stats["gc"]["cycles"] == 0, stats)
    if not used:
        require(m["heapCapacity"] == 0, stats)


def declarations(t, main):
    for param in ["n: usize", "s?: string", "s: string | null", "s: Ptr<string>", "s: Slice<u8>"]:
        file = t.write("bad.xts", f"declare fn read(borrow {param}): usize;\n")
        issue, = t.check(file, status=1)["diagnostics"]
        require(issue["code"] == "invalid_native_borrow" and issue["start"] == 16, issue)
    for src, code in [
        ("fn f(borrow x: string): void {}", "parse_error"),
        ("fn main(): void { const f = (borrow x: string) => x.length; }", "parse_error"),
        ('declare fn f(borrow x: string): usize from "a"; declare fn f(y: string): usize from "b";',
         "duplicate_overload"),
        ("declare fn f(borrow s: string): string;", "unsupported_c_extern"),
        ('declare fn f(borrow s: string): void; fn main(): void { f("a"); }', "unsafe_required"),
    ]:
        issue = t.check(t.write("bad.xts", src), status=1)["diagnostics"][0]
        require(issue["code"] == code, (src, issue))
    for flag, code in [("--no-alloc", "no_alloc_violation"), ("--no-gc", "no_gc_violation")]:
        issue = t.check(main, flag, status=1)["diagnostics"][0]
        require(issue["code"] == code and "native call" in issue["message"], issue)

    shadow = t.write("shadow.xts", '''fn borrow(borrow: string): usize { return borrow.length; }
declare fn plain(borrow: string): usize;
declare fn marked(borrow borrow: string): usize;
fn main(): void { std.println(borrow("ok")); }
''')
    t.check(shadow)
    api = t.write("native.xts", 'export declare fn size(borrow text: string): usize from "read_len";\n')
    caller = t.write("editor.xts", '''import * as api from "./native";
fn main(): void { unsafe(() => { api.size("x"); }); }
''')
    item, = t.query(caller, "--complete", "api.")["items"]
    require(item["signatures"] == ["size(borrow text: string): usize"], item)
    target, = t.query(caller, "--definition", "api.si")["definitions"]
    require(api.read_bytes()[target["start"]:target["end"]] == b"size", target)
    raw = api.read_bytes().replace(b"borrow text: ", b"borrow   text:")
    require(t.run("fmt", "--stdin", data=raw).stdout == api.read_bytes(), "borrow formatting")


def compiled(t, main, labels, reader, marked, plain):
    consumer = t.write("consumer.xts", main.read_text().replace("./labels", "./labels.d.xts")
                       .replace("total = total + label(text);", "unsafe(() => { total = total + label(text); });"))
    obj, decl = t.work / "labels.o", t.work / "labels.d.xts"
    results = []
    for source in [plain, marked]:
        labels.write_bytes(source.encode())
        t.run(labels, "--emit=decl", "-o", decl)
        t.run(labels, "-c", "-o", obj)
        results.append((obj.with_suffix(".h").read_bytes(), decl.read_text()))
        stats = t.output(consumer, "48890\n", "--metrics", "--release", "--link", obj, "--link", reader)
        amount = 0 if source == marked else 97780
        memory(stats, amount, amount)
    (header, old), (other, new) = results
    require(header == other and "label(borrow text: string)" in new and new.replace("borrow ", "") == old,
            (old, new))


def edits(t, main, labels, reader, marked, plain):
    # Keep all byte offsets stable. Changing only the contract must change the caller's storage.
    with session(t.compiler, t.work, debug=True) as send:
        previous = None
        for seq, (text, cache) in enumerate(cache_transitions(marked, plain), 1):
            labels.write_bytes(text.encode())
            payload, trace = send("check", main, seq)
            require(payload == single(t.compiler, t.work, "check", main), trace[0])
            require((trace[5] == b"hit") == (previous == text), trace[0])
            previous = text
            log = t.output(main, "48890\n", "--metrics", "--release", "--link", reader,
                           "--incremental", "--verbose", "--cache-dir", t.work / "cache")
            require(f"C/ABI cache {cache}".encode() in log, log)
            if cache == "hit":
                require(b"0 compiled" in log, log)
            amount = 0 if text == marked else 97780
            memory(log, amount, amount)


RECORD = '''type Label = { readonly text: string; };
declare fn readLen(borrow value: string): usize from "read_len";
fn make(n: i32): Label { return { text: "title-" + n }; }
fn main(): void {
  unsafe(() => { std.println(readLen(make(32).text)); });
}
'''

# Check the complete input stream independently of the length-only benchmark.
# Each process starts with "0%" and the native reader sees consecutive values.
CHECK_DIGITS = '''#include <stdint.h>
#include <stddef.h>
typedef struct { const uint16_t *data; size_t len; } Text;
size_t read_len(Text text) {
    static size_t next;
    size_t n = next++, i = text.len;
    if (i < 2 || text.data[--i] != '%') return 0;
    do {
        if (!i || text.data[--i] != '0' + n % 10) return 0;
        n /= 10;
    } while (n);
    return i == 0 ? text.len : 0;
}
'''

BOUNDARY = r'''declare fn pair(borrow a: string, borrow b: string, n: i32): i32 from "check_pair";
fn forward(a: string, b: string, n: i32): i32 {
  const x = ((a));
  unsafe(() => {
    const y = b;
    return pair(x, y, n);
  });
}
fn main(): i32 {
  for (let n: i32 = 0; n < 2000; n++) {
    const a = "S63" + (n % 10);
    const b = "S64" + ((n + 1) % 10);
    if (forward(a, b, n) != 1) { return 1; }
  }
  return 0;
}
'''.replace("S63", "\U0001f332" * 31 + r"\0").replace("S64", "\U0001f332" * 32)

CHECK_PAIR = '''#include <stdint.h>
#include "prof.h"
typedef struct { const uint16_t *data; size_t len; } Text;
int32_t check_pair(Text a, Text b, int32_t n) {
  // Observe every call, not just the final heap after the loop has ended.
  if (xts_prof.used != 130 || xts_prof.capacity != 2048) return 0;
  if (a.len != 64 || b.len != 65 || a.data[62] != 0) return 0;
  for (size_t i = 0; i < 64; i += 2) {
    if (b.data[i] != 0xd83c || b.data[i + 1] != 0xdf32) return 0;
    if (i < 62 && (a.data[i] != b.data[i] || a.data[i + 1] != b.data[i + 1])) return 0;
  }
  return a.data[63] == '0' + n % 10 && b.data[64] == '0' + (n + 1) % 10;
}
'''

MIXED = '''declare fn both(borrow read: string, kept: string): usize from "mix";
declare fn size(borrow value: string): usize from "read_len";
declare fn save(value: string): usize from "read_len";
fn relay(a: string, b: string): usize {
  unsafe(() => { return both(a, b); });
}
fn noProof(value: string): usize {
  unsafe(() => { size(value); return save(value); });
}
fn main(): i32 {
  const same = "same" + 1;
  const together = relay("read" + 2, "keep" + 3);
  const bothWays = relay(same, same);
  const refused = noProof("other" + 4);
  const other = "also" + 5;
  unsafe(() => {
    if (size(other) != save(other)) { return 1; }
    if (size("temp" + 6) != 5) { return 2; }
  });
  if (together != 10 || bothWays != 10 || refused != 6) { return 3; }
  return 0;
}
'''


ESCAPES = '''declare fn readLen(borrow text: string): usize from "read_len";
declare fn inspect(borrow text: string, flag: Ptr<i32>): usize;
class Box { value: string = ""; }
fn store(value: string, box: Box): usize {
  box.value = value;
  unsafe(() => { return readLen(value); });
}
fn capture(value: string): usize {
  const f = () => value.length;
  if (f() == 0) { return 0; }
  unsafe(() => { return readLen(value); });
}
fn pointer(value: string): usize {
  let flag: i32 = 0;
  unsafe(() => { return inspect(value, addressOf(flag)); });
}
fn nested(value: string): usize {
  unsafe(() => { return readLen(value) + 1; });
}
fn relay(value: string): usize {
  unsafe(() => { return readLen(value); });
}
fn main(): void {
  const box = new Box();
  std.println(store("item" + 1, box));
  std.println(capture("item" + 2));
  std.println(pointer("item" + 3));
  std.println(nested("item" + 4));
  const indirect: (x: string) => usize = relay;
  std.println(indirect("item" + 5));
  std.println(relay("item" + 6));
}
'''

ASYNC = '''import { os } from "std";
declare fn size(borrow text: string): usize from "read_len";
async fn main(): Promise<void> {
  const value = "later" + 1;
  await os.sleep(0);
  unsafe(() => { std.println(size(value)); });
}
'''


def variants(t, src, helper, allocated, used):
    for flags in ([()] if sys.platform == "linux" else [(), ("--incremental",)]):
        memory(t.output(src, "", "--release", "--metrics", "--link", helper, *flags), allocated, used)
    if t.sanitize:
        runtime = t.sources / "src"
        libs = ("-lm", "-lpthread") if sys.platform == "linux" else LINK_LIBS
        t.run(src, "--metrics", "--emit=c", "--no-cache", "-o", "test.c")
        exe = t.work / "test.exe"
        t.native(toolchain(t.sources.parent), *sanitizer_flags(), "-I", runtime, "-I", runtime / "runtime",
                 "test.c", helper, *libs, "-o", exe)
        memory(t.native(exe).stderr, allocated, used)


def verify(t):
    examples = t.sources / "examples/native-borrow"
    main, labels, reader = (t.work / name for name in ("main.xts", "labels.xts", "reader.c"))
    for path in (main, labels, reader):
        shutil.copyfile(examples / path.name, path)
        if path.suffix == ".xts":
            check_format(t.compiler, path, t.work)
    marked = labels.read_text()
    plain = marked.replace("borrow ", "       ")
    declarations(t, main)
    compiled(t, main, labels, reader, marked, plain)
    escape = t.write("escape.xts", ESCAPES)
    joins = [s["storage"] for s in sites(t, escape) if s["kind"] == "string-join"]
    require(joins == ["managed"] * 5 + ["local"], joins)
    issue = t.check(t.write("async.xts", ASYNC), status=1)["diagnostics"][0]
    require(issue["code"] == "unsupported_async_local", issue)
    if sys.platform != "linux":
        edits(t, main, labels, reader, marked, plain)

    digits = t.write("digits.c", CHECK_DIGITS)
    for source, storage in [(plain, "managed"), (marked, "local")]:
        record = t.write("record.xts", RECORD if source == marked else RECORD.replace("borrow ", ""))
        fields = [s["storage"] for s in sites(t, record) if s["kind"] == "record-result"]
        require(fields == ["local-fields" if source == marked else "managed"], fields)
        amount = 0 if source == marked else 16
        memory(t.output(record, "8\n", "--release", "--metrics", "--link", reader), amount, amount)
        labels.write_bytes(source.encode())
        report = sites(t, main)
        require([s["storage"] for s in report if s["kind"] == "string-join"] == [storage], report)
        native, = [s for s in report if s["kind"] == "native-call"]
        require(native["allocation"] == native["storage"] == "unknown", native)
        args = [(s["storage"], s["allocation"], s["release"]) for s in report if s["kind"] == "string-borrow"]
        require(args == [("borrowed", "none", "caller")] * (2 if source == marked else 0), report)
        for count, total, allocated in [(10000, 48890, 97780), (1000000, 6888890, 13777780)]:
            file = t.write("loop.xts", main.read_text().replace("10000", str(count)))
            amount = 0 if source == marked else allocated
            for native in (reader, digits):
                stats = t.output(file, f"{total}\n", "--release", "--metrics", "--link", native)
                memory(stats, amount, amount)
        literal = t.write("static.xts", main.read_text().replace('i.toString() + "%"', '"abc%"'))
        # A literal-only program needs no string allocator. Its contract still
        # travels through the wrapper and should be visible at both call sites.
        reads = [s for s in sites(t, literal) if s["kind"] == "string-borrow"]
        require(len(reads) == (2 if source == marked else 0), reads)
        memory(t.output(literal, "40000\n", "--release", "--metrics", "--link", reader), 0)

    shutil.copyfile(t.sources / "src/runtime/prof.h", t.work / "prof.h")
    variants(t, t.write("boundary.xts", BOUNDARY), t.write("pair.c", CHECK_PAIR), 260000, 0)
    mixed = t.write("mixed.xts", MIXED)
    placements = {mixed.read_bytes()[s["start"]:s["end"]].decode(): s["storage"]
                  for s in sites(t, mixed) if s["kind"] == "string-join"}
    require(placements == {
        '"same" + 1': "managed", '"read" + 2': "local", '"keep" + 3': "managed",
        '"other" + 4': "managed", '"also" + 5': "managed", '"temp" + 6': "local",
    }, placements)
    helper = t.write("mix.c", reader.read_text() + "\nsize_t mix(Text a, Text b) { return a.len + b.len; }\n")
    variants(t, mixed, helper, 42, 42)


if __name__ == "__main__":
    verify_stages(verify, "native string borrows, UTF-16 contents, ABI, storage and cache edits", sanitizers=True)
