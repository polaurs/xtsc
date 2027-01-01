#!/usr/bin/env python3
"""Native integer and UTF-16 switch dispatch, lifetimes and dependency edits."""
import json
from pathlib import Path
import sys

from async_tcp_test import LINK_LIBS, cache_transitions, check_format, sanitizer_flags, toolchain
from native_stage_test import Stage, require, verify_stages
from verify_check_server import session, single
from verify_packages import manifest, write


HELPERS = r'''export const First: i32 = -2147483648;
export const Max: u32 = 4294967295;
export const Open = "打开😀\0!";
export const Keys: Array<string, 2> = ["a", "b"];
export fn key(n: i32): string { return "key-" + n; }
export type Row = { label: string; };
export fn row(n: i32): Row { return { label: "key-" + n }; }
export fn classify(key: string): i32 {
  switch (key) {
    case "key-0": { return 1; }
    case "key-1": { return 2; }
    default: { return 0; }
  }
}
'''

VALUES = r'''import * as cfg from "./keys";
import { Open, Max } from "./keys";
const Label = Open;
const Last: i32 = 2147483647;

fn i32Key(n: i32): i32 {
  const zero: i32 = 0;
  switch ((n)) {
    case cfg.First: { return 1; }
    case -1: { return 2; }
    case (zero): { return 3; }
    case Last: { return 4; }
  }
  return 5;
}

fn bytes(n: u8): boolean {
  switch (n) { case 255: { return true; } }
  return false;
}

fn index(n: usize): i32 {
  switch (n) {
    case cfg.Keys.length: { return 1; }
    case Label.length: { return 2; }
    case 4294967296: { return 3; }
    default: { return 4; }
  }
}

fn pick(s: string | null): i32 {
  if (s == null) { return -1; }
  const alias = Label;
  switch (s) {
    case "": { return 0; }
    case alias: { return 1; }
    case "打开😀\0?": { return 2; }
    case "Aa": { return 3; }
    case "B@": { return 4; }
    default: { return 5; }
  }
}

fn step(p: Ptr<i32>): i32 {
  unsafe(() => { ptrWrite(p, ptrRead(p) + 1); return ptrRead(p); });
}

fn test<T>(n: T): i32 {
  switch (n) { case 3: { return 0; } default: { return 1; } }
}

type State = { kind: "ok"; value: i32; } | { kind: "stop"; };

fn loops(s: State): i32 {
  let n: i32 = 0;
  while (n < 9) {
    n++;
    switch (s.kind) {
      case "ok": {
        switch (n) {
          case 1: { continue; }
          case 2: { n = n + s.value; }
          default: { break; }
        }
      }
      case "stop": { break; }
    }
    if (n == 1) { return -1; }
  }
  return n;
}

fn main(): i32 {
  if (i32Key(-2147483648) != 1 || i32Key(-1) != 2 || i32Key(0) != 3 || i32Key(2147483647) != 4 || i32Key(1) != 5) { return 1; }
  if (!bytes(255) || bytes(0) || index(2) != 1 || index(6) != 2 || index(4294967296) != 3) { return 2; }
  const big: u32 = 4294967295;
  switch (big) { case Max: {} default: { return 3; } }
  if (pick(null) != -1 || pick("") != 0 || pick(Open) != 1 || pick("打开😀\0?") != 2 || pick("打开😀") != 5) { return 4; }
  if (pick("Aa") != 3 || pick("B@") != 4 || pick("aa") != 5) { return 5; }
  let count: i32 = 0;
  unsafe(() => {
    switch (step(addressOf(count))) {
      case 0: { return 6; }
      case 1: { const value = 1; if (value != 1) { return 7; } }
      default: { const value = 2; return 8; }
    }
    switch (step(addressOf(count))) {}
    switch (step(addressOf(count))) { default: {} }
  });
  const small: u8 = 3;
  if (count != 3 || test(count) != 0 || test(small) != 0) { return 9; }
  if (loops({ kind: "ok", value: 2 }) != 5 || loops({ kind: "stop" }) != 1) { return 10; }
  const Last: i32 = -7;
  switch (-7) { case Last: { return 0; } default: { return 11; } }
}
'''

LOOP = r'''import * as cfg from "./keys";
fn main(): i32 {
  let total: i32 = 0;
  for (let i: i32 = 0; i < 10000; i++) {
    const n = i % 3;
    const name = "key-" + n;
    total = total + cfg.classify(name);
    switch (cfg.key(n)) {
      case "key-0": { total++; }
      case "key-1": { total = total + 2; }
    }
    switch ((n.toString())) {
      case "1": { total = total + 3; }
    }
  }
  if (total != 29999) { return 1; }
  return 0;
}
'''

FIELDS = r'''import * as cfg from "./keys";
fn main(): i32 {
  for (let i: i32 = 0; i < 10000; i++) {
    const row = cfg.row(i);
    switch (row.label) { case "key-0": { if (i != 0) { return 1; } } }
    switch (cfg.row(i).label) { case "key-1": { if (i != 1) { return 2; } } }
  }
  return 0;
}
'''

ASYNC = r'''import { os } from "std";

fn key(n: i32): string {
  std.println(n);
  return "key-" + n;
}

async fn next(n: i32): Promise<i32> {
  await os.sleep(1);
  return n + 1;
}

async fn read(i: i32): Promise<i32> {
  switch (i) {
    case 2: { await os.sleep(0); return i; }
    default: { return 99; }
  }
}

async fn main(): Promise<i32> {
  let total: i32 = 0;
  for (let i: i32 = 0; i < 8; i++) {
    switch (key(i)) {
      case "key-0": { await os.sleep(0); continue; }
      case "key-1": {
        const n = i + 1;
        const v = await next(n);
        total = total + v + n;
      }
      case "key-3": { await os.sleep(0); break; }
      default: {
        switch (i) {
          case 2: {
            const v = await read(i);
            total = total + v;
          }
          default: { return 7; }
        }
      }
    }
  }
  if (total != 7) { return 8; }
  return await next(-1);
}
'''


def diagnostics(t):
    cases = {
        "invalid_switch_selector": [
            f"fn f(i: {ty}): void {{ switch (i) {{}} }}"
            for ty in ("number", "f32", "boolean", "string | null", "i32 | null")
        ] + ["fn f(): void { switch (1.5) {} }"],
        "invalid_switch_case": [
            f"fn f(i: {ty}): void {{ switch (i) {{ case {label}: {{}} }} }}"
            for ty, label in (("i32", "2147483648"), ("i32", "-2147483649"), ("i32", "1.25"),
                              ("u8", "256"), ("u32", "4294967296"), ("usize", "-1"), ("u8", "-1"),
                              ("i32", '"1"'), ("string", "0"), ("string", "i"), ("string", '"a" + "b"'))
        ] + [
            "fn f(n: i32): void { let x: i32 = 1; switch (n) { case x: {} } }",
            "fn f(n: i32): void { const x: u8 = 1; switch (n) { case x: {} } }",
            "fn f(n: i32): void { const x: number = 1; switch (n) { case x: {} } }",
            "fn val(): i32 {return 1;} fn f(n: i32): void {switch (n) {case val(): {}}}",
            "fn f(n: i32): void { const x = n; switch (n) { case x: {} } }",
            "fn f(n: i32): void { switch (n) { case 1: { const x: i32 = 2; } case x: {} } }",
        ],
        "duplicate_switch_case": [
            "fn f(n: i32): void { switch (n) { case -0: {} case 0: {} } }",
            "fn f(n: i32): void { switch (n) { case 1: {} case (1.0): {} } }",
            'fn f(n: string): void { switch (n) { case "\\t": {} case "\t": {} } }',
            'import * as k from "./keys"; fn f(n: string): void { switch (n) { case k.Open: {} case "打开😀\\0!": {} } }',
        ],
        "invalid_switch_default": [
            "fn f(n: i32): void { switch (n) { default: {} default: {} } }",
            'fn f(n: string): void { switch (n) { default: {} case "a": {} } }',
        ],
        "invalid_return": [
            'type Row = { kind: string; }; fn f(r: Row): i32 { switch (r.kind) { case "ok": { return 1; } } }',
            "fn f(i: i32): i32 { switch (i) { case 1: {} default: { return 2; } } }",
        ],
        "parse_error": [
            "fn f(n: i32): void { switch (n) { case 1: return; } }",
            "fn f(n: i32): void { switch (n) { default: { break; } } }",
            "fn f(n: i32): void { switch (n) { case 1: { continue; } } }",
        ],
        "unsupported_await": [
            'import { os } from "std"; fn f(n: i32): void { switch (n) { case 1: { await os.sleep(1); } } }',
        ],
    }
    for code, entries in cases.items():
        for text in entries:
            result = t.check(t.write("bad.xts", text + "\n"), status=1)
            issue = result["diagnostics"][0]
            require(issue["code"] == code, (text, code, issue))


def package_edits(t):
    app, ui = t.work / "app", t.work / "ui"
    manifest(app, dependencies={"ui": {"path": "../ui", "version": "1.0.0"}})
    manifest(ui, name="ui", version="1.0.0", exports={"./keys": "./keys.xts"})
    original = 'export const Key = "one";\n'
    edited = original.replace("one", "two")
    keys = write(ui / "keys.xts", original)
    write(app / "alias.xts", 'import { Key } from "ui/keys"; export const Label = Key;\n')
    main = write(app / "main.xts", '''import * as cfg from "./alias";
fn main(): void {
  switch ("one") {
    case cfg.Label: { std.println(1); }
    case "bad": { std.println(2); }
    default: { std.println(3); }
  }
}
''')
    client = Stage(t.compiler, t.sources, app, t.sanitize)
    client.run("lock")
    client.run("lock", "--check")
    target, = client.query(main, "--definition", "case cfg.Lab")["definitions"]
    require(Path(target["path"]).resolve() == (app / "alias.xts").resolve(), target)
    items = {item["name"] for item in client.query(main, "--complete", "case cfg.L")["items"]}
    require("Label" in items, items)
    # Same-size edits must invalidate both diagnostics and folded labels.
    with session(t.compiler, app) as send:
        for seq, (text, cache) in enumerate(cache_transitions(original, edited), 1):
            keys.write_bytes(text.encode())
            payload, _ = send("check", main, seq)
            require(payload == single(t.compiler, app, "check", main) and json.loads(payload)["success"], payload)
            expected = "1\n" if text == original else "3\n"
            client.output(main, expected, "--release", "--locked", "--no-alloc", "--cache-dir", "whole")
            if sys.platform == "linux":
                continue
            flags = ("--release", "--incremental", "--locked")
            log = client.run(main, *flags, "--verbose", "--cache-dir", "split", "-o", "app.exe").stderr
            require(f"C/ABI cache {cache}".encode() in log, log)
            if cache == "hit":
                require(b"0 compiled" in log, log)
            require(client.native(app / "app.exe").stdout.replace(b"\r\n", b"\n") == expected.encode(), log)
            if sys.platform == "win32":
                client.run(main, *flags, "--no-cache", "-o", "clean.exe")
                require((app / "app.exe").read_bytes() == (app / "clean.exe").read_bytes(), seq)
        for seq, key in enumerate(("bad", "one"), 6):
            keys.write_bytes(original.replace("one", key).encode())
            payload, _ = send("check", main, seq)
            require(payload == single(t.compiler, app, "check", main), payload)
            result = json.loads(payload)
            require(result["success"] == (key == "one"), result)
            if key == "bad":
                require(result["diagnostics"][0]["code"] == "duplicate_switch_case", result)


def verify(t):
    example = t.sources / "examples/value-switch.xts"
    check_format(t.compiler, example, t.work)
    compact = b'fn f(i:i32):void { switch(i){ case-1:{} default:{} } }\n'
    formatted = t.run("fmt", "--stdin", data=compact).stdout.replace(b"\r\n", b"\n")
    require(formatted == b'fn f(i: i32): void { switch (i) { case -1: {} default: {} } }\n', formatted)
    t.write("keys.xts", HELPERS)
    diagnostics(t)
    values = t.write("values.xts", VALUES)
    loop = t.write("loop.xts", LOOP)
    fields = t.write("fields.xts", FIELDS)
    asynchronous = t.write("async.xts", ASYNC)
    bare = t.write("bare.xts", 'fn main(): i32 { switch ("a") { case "a": { return 0; } default: { return 1; } } }\n')
    # Lengths 1 and 10 land in the same bucket with four arms. Both
    # equal-length collisions and an unmatched key must still compare exactly.
    grouped = t.write("groups.xts", '''fn find(key: string): i32 {
  switch (key) {
    case "x": { return 1; }
    case "0123456789": { return 2; }
    case "0123456780": { return 3; }
    default: { return 0; }
  }
}
fn main(): i32 {
  if (find("x") != 1 || find("0123456789") != 2 || find("0123456780") != 3) { return 1; }
  if (find("y") != 0 || find("0123456781") != 0 || find("") != 0) { return 2; }
  return 0;
}
''')
    t.run(grouped, "--emit=c", "-o", "groups.c")
    generated = (t.work / "groups.c").read_text(encoding="utf8")
    require(".len) {" in generated and generated.count("case 10:") == 1, "expected one group per length")
    escape = t.write("retain.xts", '''import * as cfg from "./keys";
fn label(n: i32): string {
  const row = cfg.row(n);
  switch (row.label) { case "special": { return ""; } }
  return row.label;
}
fn main(): void { std.println(label(3)); }
''')
    for file, storage in ((fields, "local-fields"), (escape, "managed")):
        plan = json.loads(t.run(file, "--explain-alloc", "--json").stdout)
        require(any(s["kind"] == "record-result" and s["storage"] == storage for s in plan["sites"]), plan)
    modes = [()] if sys.platform == "linux" else [(), ("--incremental",)]
    for flags in modes:
        t.output(example, "歌词\n媒体\n主页\n", "--no-alloc", "--release", *flags)
        t.output(bare, "", "--no-alloc", *flags)
        t.output(grouped, "", "--no-alloc", *flags)
        t.output(escape, "key-3\n", "--release", *flags)
        for opt in ("-O0", "--release"):
            t.output(values, "", *flags, opt, "--no-cache")
            for entry, output in ((loop, ""), (fields, ""), (asynchronous, "0\n1\n2\n3\n")):
                strict = ("--no-alloc",) if entry == loop and opt == "--release" else ()
                stats = json.loads(t.output(entry, output, *flags, opt, "--metrics", "--no-cache", *strict))
                require(stats["memory"]["allocatedBytes"] == stats["memory"]["heapUsed"] == 0, (entry, stats))
    # Temporary owners are released on both taken and unmatched paths.
    for length in (64, 65):
        prefix = "a" * (length - 1)
        boundary = t.write("boundary.xts", f'''fn main(): i32 {{
  let hits: i32 = 0;
  for (let i: i32 = 0; i < 1000; i++) {{
    switch ("{prefix}" + (i % 10)) {{
      case "{prefix}0": {{ hits++; }}
    }}
  }}
  if (hits != 100) {{ return 1; }}
  return 0;
}}
''')
        mem = json.loads(t.output(boundary, "", "--release", "--metrics", *modes[-1]))["memory"]
        require(mem["heapUsed"] == 0 and mem["allocatedBytes"] == (0 if length == 64 else 130000), mem)
        if length == 65:
            require(t.check(boundary, "--no-alloc", status=1)["diagnostics"][0]["code"] == "no_alloc_violation", length)
    package_edits(t)

    if t.sanitize:
        cc, runtime = toolchain(t.sources.parent), t.sources / "src"
        libs = ("-lm", "-lpthread") if sys.platform == "linux" else LINK_LIBS
        exe = t.work / "test.exe"
        for entry in (values, loop, fields, asynchronous, boundary, grouped, escape):
            t.run(entry, "--emit=c", "--no-cache", "-o", "test.c")
            t.native(cc, *sanitizer_flags(), "-I", runtime, "-I", runtime / "runtime",
                     "test.c", *libs, "-o", exe)
            result = t.native(exe)
            require(not result.stderr, result)


if __name__ == "__main__":
    verify_stages(verify, "integer and UTF-16 switch dispatch, lifetimes and package edits", sanitizers=True)
