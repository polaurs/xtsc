#!/usr/bin/env python3
"""String value comparison across type checking, split builds and storage planning."""
import json
import sys

from async_tcp_test import LINK_LIBS, sanitizer_flags, toolchain
from native_stage_test import require, verify_stages


HELPERS = '''export fn same(left: string, right: string): boolean {
  const alias = (left);
  return ((alias)) == right;
}
export fn match(value: string | null): boolean {
  if (value == null) { return false; }
  return value === "ok";
}
export fn value(n: i32): string { return "key-" + n; }
export type Row = { label: string; };
export fn row(n: i32): Row { return { label: "key-" + n }; }
'''

VALUES = r'''import * as cmp from "./compare";
type Event = { kind: "key"; text: string; } | { kind: "none"; };

fn check(e: Event): boolean {
  if (e.kind == "key") { return e.text != "no" && "ok" === e.text; }
  return false;
}

fn eq<T>(x: T, y: T): boolean { return x == y; }

fn escape(n: i32): string {
  const result = cmp.row(n);
  if (result.label == "missing") { return ""; }
  return result.label;
}

fn step(p: Ptr<i32>, digit: i32): string {
  unsafe(() => { ptrWrite(p, ptrRead(p) * 10 + digit); });
  return "x";
}

fn main(): i32 {
  if ("" != "" || "" === "0" || "a" == "ab" || "ab" == "ac") { return 1; }
  if ("A" == "a" || "é" === "é" || "甲😀" !== "甲😀" || "甲😀" == "甲😁") { return 2; }
  if ("a\0b" == "a\0c" || "a\0b" != "a\0b" || "a\0" === "a") { return 3; }
  if (cmp.match(null) || !cmp.match("ok") || cmp.match("OK")) { return 4; }
  if (!check({ kind: "key", text: "ok" }) || check({ kind: "none" })) { return 5; }
  let trace: i32 = 0;
  unsafe(() => {
    if (step(addressOf(trace), 1) != step(addressOf(trace), 2)) { return 6; }
    if (false && (step(addressOf(trace), 3) == "x")) { return 7; }
  });
  if (trace != 12) { return 8; }
  if (!eq<string>("x", "x") || eq<i32>(1, 2)) { return 9; }
  const a = escape(1);
  const b = escape(2);
  if (a != "key-1" || b != "key-2") { return 10; }
  return 0;
}
'''

LOOP = '''import * as cmp from "./compare";
fn main(): i32 {
  for (let i: i32 = 0; i < 10000; i++) {
    const s = "key-" + i;
    const t = cmp.value(i);
    if (!cmp.same(s, t) || (s !== t) || ((s) != ("key-" + i))) { return 1; }
    if (!((i.toString() + "%") === (i.toString() + "%"))) { return 2; }
    if (cmp.value(i) == cmp.value(i + 1)) { return 3; }
  }
  return 0;
}
'''

FIELDS = '''import * as cmp from "./compare";
fn main(): i32 {
  for (let i: i32 = 0; i < 10000; i++) {
    const row = cmp.row(i);
    if (row.label != ("key-" + i)) { return 1; }
  }
  return 0;
}
'''

ASYNC = '''import { os } from "std";
import * as cmp from "./compare";
async fn main(): Promise<i32> {
  for (let i: i32 = 0; i < 3; i++) {
    if (("key-" + i) !== cmp.value(i)) { return 1; }
    await os.sleep(1);
    if (("key-" + i) != ("key-" + i)) { return 2; }
  }
  for (let j: i32 = 0; j < 100; j++) {
    const key = "key-" + j;
    if (key === "missing") { return 3; }
  }
  return 0;
}
'''


def verify(t):
    t.write("compare.xts", HELPERS)
    values = t.write("values.xts", VALUES)
    loop = t.write("loop.xts", LOOP)
    fields = t.write("fields.xts", FIELDS)
    asynchronous = t.write("async.xts", ASYNC)
    t.check(values)
    t.check(loop, "--no-alloc")
    # The existing static proof does not bound every record field. Check the
    # chosen destination and actual allocations without relaxing --no-alloc.
    plan = json.loads(t.run(fields, "--explain-alloc", "--json").stdout)
    require(any(s["kind"] == "record-result" and s["storage"] == "local-fields" for s in plan["sites"]), plan)
    escape = json.loads(t.run(values, "--explain-alloc", "--json").stdout)
    require(any(s["kind"] == "record-result" and s["storage"] == "managed" for s in escape["sites"]), escape)
    modes = [()] if sys.platform == "linux" else [(), ("--incremental",)]
    for flags in modes:
        for program in (asynchronous, fields):
            stats = json.loads(t.output(program, "", *flags, "--release", "--metrics"))
            require(stats["memory"]["allocatedBytes"] == 0, (program, stats))
        for opt in ("-O0", "--release"):
            t.output(values, "", *flags, opt, "--no-cache")
            strict = ("--no-alloc",) if opt == "--release" else ()
            stats = json.loads(t.output(loop, "", *flags, opt, "--no-cache", "--metrics", *strict))
            require(stats["memory"]["allocatedBytes"] == 0, stats)

    # No std imports, formatting, or allocation runtime to supply memcmp.
    plain = t.write("bare.xts", 'fn main(): i32 { if ("a" === "b") { return 1; } return 0; }\n')
    t.output(plain, "", "--no-alloc", *modes[-1])
    for expr in ('"a" < "b"', '"a" >= "b"', '"a" == 1', 'false !== "a"', '"1" == null',
                 's == "a"', '"a" != s'):
        invalid = t.write("bad.xts", f"fn test(s: string | null): boolean {{ return {expr}; }}\n")
        issue = t.check(invalid, status=1)["diagnostics"][0]
        require(issue["code"] == "invalid_operator", (expr, issue))

    # Both operands need independent destinations. Longer strings may
    # allocate, but their storage must be released at the end of the loop.
    for length in (64, 65):
        prefix = "a" * (length - 1)
        boundary = t.write("boundary.xts", f'''fn main(): i32 {{
  for (let i: i32 = 0; i < 1000; i++) {{
    if (("{prefix}" + (i % 10)) != ("{prefix}" + (i % 10))) {{ return 1; }}
  }}
  return 0;
}}
''')
        memory = json.loads(t.output(boundary, "", "--release", "--metrics", *modes[-1]))["memory"]
        require(memory["heapUsed"] == 0 and memory["allocatedBytes"] == (0 if length == 64 else 260000), memory)
        if length == 65:
            issue = t.check(boundary, "--no-alloc", status=1)["diagnostics"][0]
            require(issue["code"] == "no_alloc_violation", issue)

    if t.sanitize:
        runtime = t.sources / "src"
        cc = toolchain(t.sources.parent)
        libs = ("-lm", "-lpthread") if sys.platform == "linux" else LINK_LIBS
        exe = t.work / "test.exe"
        for entry in (values, loop, fields, asynchronous, boundary):
            t.run(entry, "--emit=c", "--no-cache", "-o", "test.c")
            t.native(cc, *sanitizer_flags(), "-I", runtime, "-I", runtime / "runtime",
                     "test.c", *libs, "-o", exe)
            result = t.native(exe)
            require(not result.stdout and not result.stderr, result)


if __name__ == "__main__":
    verify_stages(verify, "UTF-16 comparison, narrowing, evaluation order and local storage", sanitizers=True)
