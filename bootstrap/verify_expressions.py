#!/usr/bin/env python3
"""Verify radix literals, typed conditional expressions, compound writes and static template text."""
import json
import subprocess
import sys

from async_tcp_test import LINK_LIBS, check_format, sanitizer_flags, toolchain
from native_stage_test import require, verify_stages

CONFIG = r'''export const Color: u32 = 0xFF_80_40_20;
export const Mask: u8 = 0B1_001;
export const Shader = `float4 main() {
    return color;
}`;
export const Label: string = `行😀\0
\`\${value}`;
export const Size = Label.length;
export const Empty = ``;
export const LongText = `LONG_STATIC`;
export const Lines: Array<string> = [`one
two`, Empty];
export const Min: i32 = -0X8000_0000;
export const Modes: Array<u8, 0b10> = [0xFF, 0b11];
'''.replace("LONG_STATIC", "🌲" * 32 + "x")

NUMERIC = r'''import * as cfg from "./config";
import { Label, Empty, Shader } from "./config";

type Row = { flags: u8; };
type Shape = { kind: "wide"; width: i32; } | { kind: "point"; };
fn extent(s: Shape): i32 { return s.kind == "wide" ? s.width : 0; }
fn optional(n?: i32): i32 { return n == null ? 9 : n; }
fn maybe(yes: boolean): i32 | null { return yes ? 7 : null; }
fn which(n: i32): i32 { return 1; }
fn which(n: number): i32 { return 2; }
fn step<T>(n: T, v: T): T { let x: T = n; x += v; return x > n ? x : n; }
fn next(p: Ptr<i32>): usize {
  unsafe(() => { ptrWrite(p, ptrRead(p) + 1); });
  return 0;
}
fn rhs(p: Ptr<i32>): i32 {
  unsafe(() => { ptrWrite(p, 30); });
  return 5;
}
fn pick(p: Ptr<i32>): boolean {
  unsafe(() => { ptrWrite(p, ptrRead(p) + 1); });
  return false;
}
fn ratio(n: i32): i32 { return 12 / n; }
fn main(): i32 {
  if (cfg.Min != -2147483648 || cfg.Color != 4286595104 || cfg.Modes[0] != 255) { return 1; }
  const big: usize = 0x1F_FFFF_FFFF_FFFF;
  if (big != 0x1F_FFFF_FFFF_FFFE + (1 as usize)) { return 2; }
  const num: number = 0xDEAD;
  const fraction: f32 = 0xFE;
  if (num != 57005 || fraction != 254 || 0b11 != 3) { return 3; }
  if (cfg.Lines[0] != "one\ntwo" || Empty != "" || Label != "行😀\0\n`${value}" || cfg.Size != 14) { return 4; }
  if (cfg.LongText.length != 65) { return 19; }
  if (Shader != "float4 main() {\n    return color;\n}") { return 5; }
  switch (Label) { case cfg.Label: {} default: { return 6; } }
  switch (cfg.Mask) { case 0x09: {} default: { return 7; } }

  let x: u8 = 0x12;
  x *= 2; x -= 1; x /= 7; x %= 3; x += 4; x &= 3; x ^= 0b11; x <<= 4; x >>= 1; x |= cfg.Mask;
  if (x != 9) { return 8; }
  let y: f32 = 0x10;
  y -= true ? 0xC : 5;
  y *= 1.5;
  let z: number = 5.75; z %= 2.5;
  if (y != 6 || z != 0.75) { return 9; }
  let signed: i32 = -16;
  signed >>= 2;
  if (signed != -4) { return 10; }
  let total: i32 = 0;
  for (let i: i32 = 0; i < 7; i += 2) { total += i; }
  if (total != 12 || step(total, signed) != 12 || step(x, cfg.Mask) != 18) { return 11; }

  let calls: i32 = 0;
  let rows: Array<Row, 1> = [{ flags: 1 }];
  let data: Array<i32, 1> = [4];
  let value: i32 = 3;
  unsafe(() => {
    rows[next(addressOf(calls))].flags |= 0x8;
    data[next(addressOf(calls))] += calls;
    value += rhs(addressOf(value));
    const selected: i32 = pick(addressOf(calls)) ? ratio(0) : calls;
    if (selected != 3) { return 12; }
  });
  if (calls != 3 || rows[0].flags != 9 || data[0] != 6 || value != 8) { return 13; }
  const b = true;
  const a = b ? (value) : ratio(0);
  const ternary: i32 = !b || b && true ? b ? (a) : 0 : false ? 1 : 2;
  if (ternary != 8 || (b ? -1 : 3) + value != 7) { return 14; }
  const row: Row = b ? { flags: 0x1 } : { flags: 0b10 };
  if (row.flags != 1 || extent({ kind: "wide", width: 33 }) != 33 || extent({ kind: "point" }) != 0) { return 15; }
  const inferred = b ? value : null;
  const reversed = !b ? null : value;
  if (inferred! != 8 || reversed! != 8 || maybe(true)! != 7 || maybe(false) != null) { return 16; }
  if (optional() != 9 || optional(7) != 7) { return 17; }
  if (which(b ? 1 : 2) != 2 || which(b ? value : 2) != 1) { return 18; }
  return 0;
}
'''

TARGETS = '''class Box {
  value: i32;
  reads: i32;
  constructor() { this.value = 3; this.reads = 0; }
  get(): Box { this.reads += 1; return this; }
  change(): i32 { this.value = 20; return 5; }
}
fn main(): i32 {
  const box = new Box();
  box.get().value += box.change();
  if (box.reads != 1 || box.value != 8) { return 1; }
  let n: i32 = 1;
  const run: (add: i32) => i32 = (add: i32) => { n += add; return n; };
  if (run(4) != 5 || n != 5) { return 2; }
  let s = "v"; s += 2; s += true; s += "!" + "x";
  if (s != "v2true!x") { return 3; }
  const selected: i32 = n < 0 ? (n) : ((v: i32) => v)(6);
  if (selected != 6) { return 4; }
  const op: (x: i32) => i32 = n > 0 ? (x: i32) => x - n : (x: i32) => x;
  const fallback: (x: i32) => i32 = false ? (op) : y => y > 2 ? 3 : 1;
  const typed: (x: i32) => i32 = true ? (x): i32 => x : (y): i32 => y;
  if (fallback(4) != 3 || typed(6) != 6) { return 5; }
  return op(5);
}
'''

TEXT = '''fn title(i: i32): string { return i % 2 == 0 ? i.toString() + "%" : i.toString() + "x"; }
fn size(s: string): usize { return s.length; }
fn main(): i32 {
  let total: usize = 0;
  for (let i: i32 = 0; i < 10000; i++) {
    const a = i % 2 == 0 ? i.toString() + "%" : i.toString() + "x";
    const b = i < 0 ? "!" : title(i);
    if (a != b || (i < 0 ? "wrong" : title(i)) != a) { return 1; }
    total += size(i % 2 == 0 ? i.toString() + "%" : i.toString() + "x");
  }
  return total == 48890 ? 0 : 2;
}
'''

ASYNC = '''import { os } from "std";
async fn main(): Promise<i32> {
  let n: i32 = 0;
  for (let i: i32 = 0; i < 6; i += 1) {
    await os.sleep(0);
    n += i % 2 == 0 ? 1 : 2;
  }
  return n == 9 ? 0 : 1;
}
'''


def diagnostics(t):
    for expr, fragment in (
        ("0x", "hexadecimal digit"), ("0X_1", "hexadecimal digit"),
        ("0b102", "binary digit"), ("0B", "binary digit"),
        ("0xFF_", "separator"), ("0b1__0", "separator"),
        ("0x1.2", "hexadecimal digit"), ("0x20_0000_0000_0000", "exact range"),
        ("0b1" + 53 * "0", "exact range"),
        ("true ? : 1", "after '?'"), ("true ? 1", "between conditional"),
        ("false ? 1 : ", "after ':'"),
    ):
        path = t.write("invalid.xts", f"fn main(): i32 {{ return {expr}; }}")
        error = t.check(path, status=1)["diagnostics"][0]
        require(error["code"] == ("lex_error" if expr.startswith("0") else "parse_error"), error)
        require(fragment in error["message"], error)
        if expr == "0b102":
            require(error["column"] == path.read_text().index("2;") + 1, error)

    for source, code in (
        ("const x: i32 = 1; x += 2;", "invalid_assignment"),
        ("let n: i32 = 0; (n + 1) += 1;", "invalid_assignment"),
        ("let n: i32 = 0; const result = (n += 1);", "parse_error"),
        ("let data: Array<u8,1>=[0]; data[2] += 2;", "invalid_index"),
        ("let b = true; b += true;", "invalid_operator"),
        ('let s = "a"; s -= "x";', "invalid_operator"),
        ("let v: i32 = 0; v += 1.5;", "invalid_operator"),
        ("let v: u8 = 0; v |= 0x100;", "invalid_operator"),
        ("let v: f32 = 2; v |= 1;", "invalid_operator"),
        ("const n: u8 = 0x100;", "type_mismatch"),
        ("const n: u8 = true ? 1 : 0x100;", "type_mismatch"),
        ("let v: u8 = 1; v += true ? 0 : 0x100;", "invalid_operator"),
        ("const n = 1 ? 0 : 1;", "type_mismatch"),
        ('const n = true ? 1 : "x";', "type_mismatch"),
        ("const n = true ? 1 : missing;", "unknown_value"),
        ("let v: Array<i32,1> = [0]; const n = true ? v : v;", "invalid_conditional_value"),
        ("fn f(): void {} fn main(): void { true ? f() : f(); }", "invalid_conditional_value"),
        ("fn f(s: string | null): usize { return s == null ? s.length : 0; }", "invalid_member"),
        ("type A = { readonly v: i32; }; fn main(): void { let a: A = { v: 1 }; a.v |= 2; }", "readonly_field_assignment"),
        ("class A { x: i32; constructor() { this.x += 1; } }", "constructor_initialization"),
        ('const s = `a${"b"}`; fn main(): void {}', "invalid_constant"),
    ):
        if not source.startswith(("type ", "class ", "fn ", "const s =")):
            source = "fn main(): void { " + source + " }"
        if "fn main(" not in source:
            source += " fn main(): void {}"
        error = t.check(t.write("invalid.xts", source), status=1)["diagnostics"][0]
        require(error["code"] == code, (source, error))
        if code == "parse_error":
            require("compound assignment" in error["message"], error)


def formatting(t):
    compact = """type Box<T>={v:T;};
fn f(x?:i32):i32{return x==null?0:x;}
fn main():i32{
let a:Array<u8,1>=[0];
a[0]|=1;
const box:Box<Box<i32>>={v:{v:4}};
let x=box.v.v;
x>>=2;
return x>=1?f():1;
}
"""
    fmt = t.run("fmt", "--stdin", data=compact.encode()).stdout
    for expected in (b"x?: i32", b"null ? 0 : x", b"Array<u8, 1> = [0]", b"a[0] |= 1",
                     b"Box<Box<i32>> = ", b"x >>= 2", b"x >= 1 ? f() : 1"):
        require(expected in fmt, fmt)
    require(t.run("fmt", "--stdin", data=fmt).stdout == fmt, fmt)
    t.output(t.write("compact.xts", compact), "", "--release")
    t.output(t.write("formatted.xts", fmt.decode()), "", "--release")


def traps(t):
    for source, message in (
        ("let x: u8 = 255; x += 1;", b"integer overflow"),
        ("let x: u8 = 0; x -= 1;", b"integer overflow"),
        ("let x: i32 = 1; x /= 0;", b"division by zero"),
        ("let x: u8 = 2; x >>= 8;", b"shift amount out of range"),
        ("let a: Array<usize,1> = [0]; let n: usize = 1; a[n] |= 1 / (n - 1);", b"index out of bounds"),
    ):
        file = t.write("trap.xts", "fn main(): void {\n  " + source + "\n}\n")
        exe = t.work / "trap.exe"
        t.run(file, "--release", "--no-cache", "-o", exe)
        result = subprocess.run([exe], cwd=t.work, capture_output=True, timeout=15)
        require(result.returncode != 0 and message in result.stderr and b"line 2" in result.stderr, result)


def edits(t, modes):
    entry = t.write("entry.xts", '''import * as cfg from "./constants";
fn main(): void {
  let flags: u8 = 0; flags |= cfg.Mask;
  std.println(flags);
  std.println(flags > 0 ? cfg.Title : "empty");
}
''')
    for flags in modes:
        for digit, label in (("1", "alpha"), ("2", "alpha"), ("2", "bravo"), ("1", "alpha")):
            t.write("constants.xts", f"export const Mask: u8 = 0x{digit};\nexport const Title = `{label}\nline`;\n")
            t.output(entry, f"{digit}\n{label}\nline\n", "--cache-dir", "cache", "--release", *flags)


def verify(t):
    example = t.sources / "examples/expressions.xts"
    check_format(t.compiler, example, t.work)
    diagnostics(t)
    formatting(t)
    traps(t)
    t.write("config.xts", CONFIG.replace("\n", "\r\n"))
    numeric = t.write("numeric.xts", NUMERIC)
    targets = t.write("targets.xts", TARGETS)
    text = t.write("text.xts", TEXT)
    asynchronous = t.write("async.xts", ASYNC)
    modes = [()] if sys.platform == "linux" else [(), ("--incremental",)]
    edits(t, modes)
    for flags in modes:
        t.output(example, "128\n176\n0\nNow playing\nXTS\n", "--no-alloc", "--release", *flags)
        for opt in ("-O0", "--release"):
            for entry in (numeric, targets, text, asynchronous):
                strict = ("--no-alloc",) if entry in (numeric, text) and opt == "--release" else ()
                result = t.output(entry, "", opt, "--no-cache", "--metrics", *strict, *flags)
                if strict:
                    mem = json.loads(result)["memory"]
                    require(mem["heapUsed"] == mem["allocatedBytes"] == 0, (entry, mem))
    for length in (64, 65):
        # A selected temporary must outlive its branch. Half of the first
        # selections and all of the second ones produce the longer string.
        prefix = "a" * (length - 1)
        boundary = t.write("boundary.xts", f'''fn title(long: boolean): string {{ return long ? "{prefix}" + "b" : "Y"; }}
fn main(): i32 {{
  let count: usize = 0;
  for (let i: i32 = 0; i < 1000; i++) {{
    const name = title(i % 2 == 0);
    const next = i < 0 ? "x" : title(true);
    count += name.length + next.length;
  }}
  return count == {1500 * length + 500} ? 0 : 1;
}}
''')
        if length == 65:
            require(t.check(boundary, "--no-alloc", status=1)["diagnostics"][0]["code"] == "no_alloc_violation", length)
        else:
            t.check(boundary, "--no-alloc")
        for flags in modes:
            mem = json.loads(t.output(boundary, "", "--release", "--metrics", *flags))["memory"]
            require(mem["heapUsed"] == 0 and mem["allocatedBytes"] == (0 if length == 64 else 195000), mem)
    if t.sanitize:
        cc, runtime = toolchain(t.sources.parent), t.sources / "src"
        libs = ("-lm", "-lpthread") if sys.platform == "linux" else LINK_LIBS
        exe = t.work / "test.exe"
        for entry in (numeric, targets, text, asynchronous, boundary):
            t.run(entry, "--emit=c", "--no-cache", "-o", "test.c")
            t.native(cc, *sanitizer_flags(), "-I", runtime, "-I", runtime / "runtime",
                     "test.c", *libs, "-o", exe)
            result = t.native(exe)
            require(not result.stderr, result)


if __name__ == "__main__":
    verify_stages(verify, "conditional values, compound assignment, radix literals and static text", sanitizers=True)
