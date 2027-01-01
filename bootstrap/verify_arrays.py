#!/usr/bin/env python3
"""Record arrays, static tables, editor queries, ownership and cache invalidation."""
import json
from pathlib import Path
import re
import subprocess
import sys

from async_tcp_test import LINK_LIBS, check_format, sanitizer_flags, toolchain
from native_stage_test import Stage, require, verify_stages
from verify_check_server import session, single
from verify_packages import manifest, write


DATA = r'''export type Entry = { title: string; page: i32; };
const Label = "界😀\0";
export const Count = rows.length;
export const rows: Array<Entry> = [
  { page: -2, title: Label },
  { title: "two", page: 7 },
];
export const numbers: Array<i32> = [-2147483648, 2147483647];
export const flags = [true, false];
export fn item(i: usize): string { return rows[i].title; }
'''

VIEWS = '''import * as data from "./data";
export const alias = data.rows;
export fn first(rows: Slice<data.Entry>): i32 { return rows[0].page; }
'''

PROGRAM = r'''import * as data from "./data";
import { first, alias } from "./views";
type Point = { x: i32; y: i32; };
type Box<T> = { point: T; active: boolean; };
type Style = { pos: Point; title: string | null; scale: f32; page: i32 | null; };
const styles: Array<Style | null> = [
  null, { scale: -0.5, pos: { y: 1, x: 8 }, page: -7, title: "ok" },
  { scale: 1, pos: { x: 2, y: 3 }, title: null, page: null },
];
const labels: Array<string, alias.length> = ["one", "two"];
fn second<T>(values: Slice<T>): T { return values[1]; }
fn total(points: Slice<Point>): i32 {
  let sum: i32 = 0;
  for (let i: usize = 0; i < points.length; i++) { sum = sum + points[i].x; }
  return sum;
}
fn main(): i32 {
  let ids: Array<i32, data.rows.length>;
  if (ids.length != data.Count || ids.length != 2 || labels[1] != data.item(1)) { return 1; }
  if (first(alias) != -2 || first((data.rows)) != -2 || (alias)[1].page != 7) { return 2; }
  if (data.rows[0].title != "界😀\0" || alias[0].title.length != 4) { return 3; }
  if (data.numbers[0] != -2147483648 || data.numbers[1] != 2147483647 || data.flags[1]) { return 4; }
  let point: Point = { x: 4, y: 6 };
  let points: Array<Point> = ([point, { x: 3, y: 5 }]);
  point.x = 0;
  points[1] = points[0];
  points[1].x++;
  if (points[0].x != 4 || total(points) != 9 || second<Point>(points).x != 5) { return 5; }
  let boxes: Array<Box<Point>, 2>;
  boxes[1] = { point: points[1], active: true };
  boxes[1].point.x = 6;
  if (boxes[1].point.x != 6 || points[1].x != 5 || boxes[0].active) { return 6; }
  let optional: Array<i32 | null> = [null, 4];
  const n = optional[1];
  if (n == null || n != 4 || optional[0] != null) { return 7; }
  const s = styles[1];
  if (s == null || s.pos.x != 8 || s.scale != -0.5) { return 8; }
  const page = s.page;
  const label = s.title;
  if (label == null || label != "ok" || page == null || page != -7) { return 9; }
  const local: Array<data.Entry> = [{ title: "test", page: 2 }];
  if (first(local) != 2 || styles[0] != null) { return 10; }
  return 0;
}
'''

# Mock handles make failed startup, eviction and reverse shutdown deterministic.
SLOTS = '''type Window = { id: usize; };
type Canvas = { owner: usize; generation: usize; };
type Slot = { window: Window; canvas: Canvas | null; };
fn scenario(failOpen: usize, failCreate: usize): i32 {
  let slots: Array<Slot | null, 9>;
  let count: usize = 0;
  while (count < slots.length && count != failOpen) {
    if (slots[count] != null) { return 1; }
    slots[count] = { window: { id: count + 1 }, canvas: null };
    count++;
  }
  let created: usize = 0;
  let closed: usize = 0;
  for (let i: usize = 0; i < count && i != failCreate; i++) {
    const old = slots[i];
    if (old == null || old.canvas != null) { return 2; }
    slots[i] = { window: old.window, canvas: { owner: old.window.id, generation: 1 } };
    created++;
  }
  if (created > 0) {
    const saved = slots[0];
    if (saved == null) { return 3; }
    slots[0] = { window: saved.window, canvas: null };
    closed++;
    const sleeping = slots[0];
    if (sleeping == null || sleeping.canvas != null || saved.canvas == null) { return 4; }
    slots[0] = { window: sleeping.window, canvas: { owner: sleeping.window.id, generation: 2 } };
    created++;
  }
  while (count > 0) {
    count--;
    const s = slots[count];
    if (s == null || s.window.id != count + 1) { return 5; }
    const c = s.canvas;
    if (c != null) {
      if (c.owner != s.window.id || (count == 0 && c.generation != 2)) { return 6; }
      closed++;
    }
    slots[count] = null;
    if (slots[count] != null) { return 7; }
  }
  if (closed != created) { return 8; }
  return 0;
}
fn main(): i32 {
  for (let i: usize = 0; i <= 9; i++) {
    if (scenario(i, 9) != 0 || scenario(9, i) != 0) { return 1; }
  }
  return 0;
}
'''

ORDER = '''type Row = { value: i32; };
fn index(): usize { std.println("index"); return 1; }
fn rhs(): i32 { std.println("rhs"); return 7; }
fn main(): void {
  let a: Array<Row, 2>;
  a[index()].value = rhs();
  a[index()].value++;
  std.println(a[index()].value);
}
'''


def check_errors(t):
    prelude = '''type P = { x: i32; };
type Text = { s: string; };
const rows: Array<P> = [{ x: 3 }];
'''
    cases = {
        "invalid_type_arguments": [
            "fn f(x: Array<P>): void {}", "fn f(): void { let x: Array<P>; }",
            "const xs: Array<P> = [];", "const xs: Array<P> = rows;",
        ],
        "invalid_array_length": [
            "type Pad = { a: boolean; b: usize; c: u8; }; fn f(): void { let a: Array<Pad, 100000000000000000>; }",
            "const N = 288230376151711744; fn f(): void { let a: Array<P | null, N>; }",
        ],
        "invalid_array_element": [
            "type Raw = { p: Ptr<i32>; }; fn f(): void { let a: Array<Raw, 2>; }",
            "type Borrow = { readonly p: Slice<i32>; }; fn f(): void { let a: Array<Borrow, 2>; }",
            "class R { x: i32 = 0; } fn f(): void { let a: Array<R | null, 2>; }",
            "fn f(a: MutSlice<P>): void {}",
        ],
        "type_mismatch": [
            "const wrong: Array<i32, 1> = rows;", "const xs: Array<u8> = [256];",
            "const xs: Array<P> = [{ x: false }];", "fn f(i: i32): void { const x = rows[i]; }",
        ],
        "invalid_static_table": [
            "fn get(): P { return { x: 1 }; } const xs: Array<P> = [get()];",
            "const xs = [rows];", "const a: Array<i32> = [a[0]];",
            'const xs: Array<Text> = [{ s: "a" + "b" }];',
        ],
        "array_text_lifetime": [
            "fn f(): void { let a: Array<Text, 2>; }",
            "fn f(): void { let a: Array<Text | null, 2>; }",
            'const s = "ok"; fn f(s: string): void { const a: Array<Text> = [{ s }]; }',
            "fn f(s: string): void { const a: Array<Text> = [{ s: s }]; }",
        ],
        "invalid_assignment": [
            "fn f(): void { rows[0] = { x: 2 }; }", "fn f(): void { rows[0].x++; }",
            "fn f(a: Slice<P>): void { a[0].x = 2; }",
            "fn f(): void { const xs: Array<P> = [{ x: 1 }]; xs[0].x = 2; }",
        ],
        "invalid_address_target": ["fn f(): void { unsafe(() => { const p = addressOf(rows[0]); }); }"],
        "invalid_index": ["fn f(): void { const p = rows[1]; }"],
        "invalid_array": ["const xs: Array<P, 2> = [{ x: 1 }];"],
        "unsupported_c_extern": ["declare fn sink(a: Slice<P>): void;"],
    }
    for code, examples in cases.items():
        for text in examples:
            issue = t.check(t.write("bad.xts", prelude + text + "\n"), status=1)["diagnostics"][0]
            require(issue["code"] == code, (text, issue, code))
    api = t.write("api.xts", "export const xs: Array<i32> = [7]; export fn get(): i32 { return xs[0]; }\n")
    for kind, file in (("header", "api.h"), ("decl", "api.d.xts")):
        t.run(api, "--emit=" + kind, "-o", file)
        contents = (t.work / file).read_bytes()
        require(b"get" in contents and b"xts_table" not in contents and b"xs" not in contents, contents)
        rejected = t.run("views.xts", "--emit=" + kind, "-o", file, status=1)
        require(b"unsupported_c_export" in rejected.stdout + rejected.stderr, rejected)


def check_edits(t, split):
    t.write("facade.xts", 'import { rows } from "./config"; export const alias = rows;\n')
    entry = t.write("edit.xts", '''import { alias } from "./facade";
fn main(): void {
  let ids: Array<i32, alias.length>;
  std.println(ids.length);
  std.println(alias[1].label);
}
''')
    fixed = t.write("fixed.xts", '''import { alias } from "./facade";
fn main(): void { const a: Array<i32, alias.length> = [1, 2]; }
''')
    with session(t.compiler, t.work) as send:
        for seq, labels in enumerate((("a", "b"), ("a", "c"), ("a", "c", "d"), ("a", "b")), 1):
            rows = ", ".join('{ label: "' + label + '" }' for label in labels)
            t.write("config.xts", "export type Row = { label: string; };\n"
                    "export const rows: Array<Row> = [" + rows + "];\n")
            payload, _ = send("check", fixed, seq)
            require(payload == single(t.compiler, t.work, "check", fixed), (seq, payload[:420]))
            report = json.loads(payload)
            require(report["success"] == (len(labels) == 2), report)
            expected = f"{len(labels)}\n{labels[1]}\n"
            t.output(entry, expected, "--release", "--cache-dir", "whole")
            if not split:
                continue
            flags = ("--release", "--incremental", "--verbose", "--cache-dir", "split")
            for warm in (False, True):
                build = t.run(entry, *flags, "-o", "cached.exe")
                if warm:
                    require(b"0 compiled" in build.stderr or b"C/ABI cache hit" in build.stderr, build.stderr)
                out = t.native(t.work / "cached.exe").stdout.replace(b"\r\n", b"\n")
                require(out == expected.encode(), (seq, warm, out))
            t.run(entry, "--release", "--incremental", "--no-cache", "-o", "clean.exe")
            if sys.platform == "win32":
                require((t.work / "cached.exe").read_bytes() == (t.work / "clean.exe").read_bytes(), seq)


def check_tools(t, data, main):
    items = t.query(main, "--complete", "first((data.ro")["items"]
    require(items == [{"name": "rows", "kind": "constant",
                       "signatures": ["const rows: Array<Entry, 2>"]}], items)
    for anchor in ("alias[0].", "data.rows[0]."):
        items = t.query(main, "--complete", anchor)["items"]
        require([(item["name"], item["kind"]) for item in items] ==
                [("page", "field"), ("title", "field")], items)
        target, = t.query(main, "--definition", anchor + "ti")["definitions"]
        require(Path(target["path"]).resolve() == data.resolve()
                and target["start"] == data.read_bytes().index(b"title:"), target)
    unfinished = b"type Point = { x: i32; y: i32; }; fn read(a: Slice<Point>): void { const p = a[0].x"
    items = t.query(main, "--complete", "a[0].x", data=unfinished)["items"]
    require(items == [{"name": "x", "kind": "field", "signatures": ["x: i32"]}], items)
    fmt = t.run("fmt", "--stdin", data=b"const xs:Array<i32> =[1,2,];").stdout
    require(b"Array<i32>" in fmt and b"i32, 2>" not in fmt, fmt)
    require(t.run("fmt", "--stdin", data=fmt).stdout == fmt, fmt)
    t.check(t.write("formatted.xts", fmt.decode()))
    check_format(t.compiler, t.sources / "examples/record-arrays.xts", t.work)
    literal = b"fn f(): void {\nlet ids: Array<i32> = [\n1,\n2,\n];\n}\n"
    formatted = t.run("fmt", "--stdin", data=literal).stdout.replace(b"\r\n", b"\n")
    require(b"[\n    1,\n    2,\n  ];" in formatted, formatted)


def check_package(t, modes):
    app, ui = t.work / "app", t.work / "ui"
    manifest(app, dependencies={"ui": {"path": "../ui", "version": "1.0.0"}})
    manifest(ui, name="ui", version="1.0.0", exports={"./views": "./views.xts"})
    write(ui / "views.xts", '''export type Item = { page: i32; };
when (feature.wide) {
  export const items: Array<Item> = [{ page: 1 }, { page: 2 }];
} else {
  export const items: Array<Item> = [{ page: 4 }];
}
export fn first(items: Slice<Item>): i32 { return items[0].page; }
''')
    main = write(app / "main.xts", '''import * as views from "ui/views";
fn main(): void {
  let slots: Array<views.Item | null, views.items.length>;
  std.println(slots.length);
  std.println(views.first(views.items));
}
''')
    client = Stage(t.compiler, t.sources, app, t.sanitize)
    client.run("lock")
    client.run("lock", "--check")
    for flags in modes:
        for feature, expected in (((), "1\n4\n"), (("--feature", "wide"), "2\n1\n"), ((), "1\n4\n")):
            client.output(main, expected, "--release", "--locked", "--no-alloc", "--cache-dir", "pkg", *flags, *feature)


def verify(t):
    data = t.write("data.xts", DATA)
    t.write("views.xts", VIEWS)
    main = t.write("main.xts", PROGRAM)
    slots = t.write("slots.xts", SLOTS)
    order = t.write("order.xts", ORDER)
    trap = t.write("bounds.xts", '''import { rows } from "./data";
fn main(): void { let i: usize = rows.length; std.println(rows[i].page); }
''')
    t.check(main, "--release")
    t.run(main, "--release", "--emit=c", "--no-cache", "-o", "main.c")
    text = (t.work / "main.c").read_bytes()
    require(len(re.findall(rb"static const \w+ xts_table_\d+_rows = ", text)) == 1, "one backing table")
    require(b"_alias = {" not in text and b"_rows.data[xts_index" in text, "table reference")
    require(not re.search(rb"= xts_table_\d+_rows;", text), "whole table copy")
    require(b'u"\\x754c\\xd83d\\xde00\\x0000"' in text, "UTF-16 with embedded zero")
    modes = ((),) if sys.platform == "linux" else ((), ("--incremental",))
    for flags in modes:
        for program in (main, slots):
            metrics = json.loads(t.output(program, "", "--release", "--metrics", "--no-alloc", *flags))["memory"]
            require(metrics["allocatedBytes"] == metrics["heapUsed"] == 0, metrics)
        t.output(order, "index\nrhs\nindex\nindex\n8\n", "--no-cache", *flags)
        t.output(t.sources / "examples/record-arrays.xts", "3\ntrue\n", "--release", "--no-alloc", *flags)
        t.run(trap, "--release", "--no-cache", *flags, "-o", "trap.exe")
        p = subprocess.run([t.work / "trap.exe"], capture_output=True, cwd=t.work, timeout=10)
        require(p.returncode and b"index out of bounds" in p.stderr, p)
    check_errors(t)
    check_tools(t, data, main)
    check_edits(t, len(modes) > 1)
    check_package(t, modes)
    if t.sanitize:
        runtime = t.sources / "src"
        cc = toolchain(t.sources.parent)
        libs = ("-lm", "-lpthread") if sys.platform == "linux" else LINK_LIBS
        exe = t.work / "test.exe"
        for entry in (main, slots):
            t.run(entry, "--release", "--emit=c", "--no-cache", "-o", "test.c")
            t.native(cc, *sanitizer_flags(), "-I", runtime, "-I", runtime / "runtime",
                     "test.c", *libs, "-o", exe)
            result = t.native(exe)
            require(not result.stdout and not result.stderr, result)


if __name__ == "__main__":
    verify_stages(verify, "record arrays, static tables, nullable slots, editor and cache", sanitizers=True)
