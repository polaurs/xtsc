#!/usr/bin/env python3
"""Scalar module constants, fixed array bounds, tools and dependency edits."""
import json
from pathlib import Path
import sys

from async_tcp_test import LINK_LIBS, sanitizer_flags, toolchain
from native_stage_test import Stage, require, verify_stages
from verify_check_server import session, single
from verify_packages import manifest, write


LIMITS = '''const count: usize = 3;
export const ViewCount: usize = count;
export const Enabled = true;
export const Label = "界😀\\0";
export const Rounded: f32 = 16777217;
export type View = { x: i32; };
'''

PROGRAM = r'''import { ViewCount, Label, Rounded } from "./limits";
import * as ui from "./ui";

const N = Forward;
const Forward = ui.Slots;
const Units = Label.length;
const Min: i32 = -2147483648;
const Max: u32 = 4294967295;
const Byte: u8 = 255;
const Wide: number = Rounded;
const Ratio: f32 = -1.25;
const Zero = -0;
const Empty = "";
const Escaped = "\\\"\n\t\0a";
when (build.release) { const Active = ui.Enabled; } else { const Active = false; }

fn read<T>(value: T): usize {
  let a: Array<u8, N>;
  return a.length;
}

fn shadow(N: usize): usize { return N; }

fn main(): i32 {
  const a: Array<i32, ViewCount> = [1, 2, 3];
  let b: Array<string, ui.Slots>;
  let c: Array<u32, a.length>;
  let d: Array<u8, ui.Text.length>;
  if (a[2] != 3 || b.length != 3 || c.length != 3 || d.length != 4) { return 1; }
  if (Units != 4 || Label != "界😀\0" || ui.Text != Label || ui.Text == "界😀") { return 2; }
  if (Min != -2147483648 || Max != 4294967295 || Byte != 255 || Ratio != -1.25) { return 3; }
  if (Wide != 16777216 || 1 / Zero >= 0 || !Active) { return 4; }
  if (Empty != "" || Escaped != "\\\"\n\t\0a" || Escaped.length != 6) { return 9; }
  if (read<i32>(7) != 3 || read<string>("str") != 3 || shadow(7) != 7) { return 5; }
  const add: (v: usize) => usize = (v: usize) => v + N;
  if (add(2) != 5) { return 6; }
  let before: Array<i32, N>;
  const N: usize = 2;
  const alias = N;
  let after: Array<u8, alias>;
  if (before.length != 3 || after.length != 2) { return 7; }
  if (true) {
    const N = 1;
    let nested: Array<boolean, N>;
    if (nested.length != 1) { return 8; }
  }
  return 0;
}
'''

LOOP = '''import * as ui from "./limits";
const Prefix = "id=";
fn main(): i32 {
  for (let i: i32 = 0; i < 10000; i++) {
    const label = Prefix + ui.Label;
    if (label != "id=界😀\\0") { return 1; }
  }
  return 0;
}
'''


def check_tools(t, limits):
    main = t.write("query.xts", '''import * as ui from "./limits";
import { ViewCount } from "./limits";
const Size = ViewCount;
fn main(): void {
  const n = Size;
  let a: Array<i32, ui.ViewCount>;
  let b: Array<u8, n>;
  const labels: Array<string, 2> = ["a", "b"];
  let flags: Array<boolean, labels.length>;
  std.println(ui.ViewCount);
}
''')
    result = t.check(main)
    require(any(h["label"] == ": usize" for h in result["hints"]), result["hints"])
    items = {x["name"]: x for x in t.query(main, "--complete", "ui.V")["items"]}
    require("count" not in items and items["ViewCount"]["kind"] == "constant", items)
    require(items["ViewCount"]["signatures"] == ["const ViewCount: usize"], items)
    all_items = {x["name"]: x for x in t.query(main, "--complete", "ui.")["items"]}
    require("count" not in all_items and all_items["Label"]["signatures"] == ["const Label: string"], all_items)
    for anchor, target, name in (("ui.Vie", limits, b"ViewCount"), ("println(ui.Vie", limits, b"ViewCount"),
                                 ("Size = Vie", limits, b"ViewCount"), ("n = Si", main, b"Size"),
                                 ("Array<u8, ", main, b"n = Size"), ("boolean, lab", main, b"labels:")):
        found = t.query(main, "--definition", anchor)["definitions"]
        require(len(found) == 1 and Path(found[0]["path"]).resolve() == target.resolve(), (anchor, found))
        require(found[0]["start"] == target.read_bytes().index(name), (anchor, found))
    formatted = t.run("fmt", "--stdin", data=b"export const Count:usize=3;\nconst Flag=true;").stdout
    require(formatted.replace(b"\r\n", b"\n") == b"export const Count: usize = 3;\nconst Flag = true;\n", formatted)
    api = t.write("api.xts", "export const ViewCount: usize = 2;\nexport fn count(): usize { return ViewCount; }\n")
    for kind, filename in (("header", "api.h"), ("decl", "api.d.xts")):
        t.run(api, "--emit=" + kind, "-o", filename)
        output = (t.work / filename).read_bytes()
        require(b"count" in output and b"ViewCount" not in output, output)


def check_errors(t):
    cases = {
        "constant_cycle": ["const A = A;", "const A = B; const B = C; const C = A;"],
        "constant_depth": ["".join(f"const a{i} = a{i+1};\n" for i in range(150)) + "const a150 = 3;"],
        "invalid_constant": [
            "const A = read(); fn read(): i32 { return 1; }", "const A = 1 + 1;",
            "const A: i32;", "const A = missing;", 'const A = "x" + "y";',
        ],
        "type_mismatch": ["const A: i32 = true;", "const A: u8 = 256;", "const A: usize = -1;",
                          "const A: i32 = -2147483649;", "const A: u32 = 4294967296;", "const A: f32 = 4e38;"],
        "parse_error": ["const true = false;", "const false = 2;"],
        "invalid_constant_type": ["type Row = { id: i32; }; const A: Row = { id: 1 };"],
        "declaration_conflict": ["const A = 2; const A = 3;", "const A = 2; fn A(): number { return 3; }"],
        "not_exported": ['import { count } from "./limits"; const N = count;'],
        "namespace_member_not_exported": ['import * as ui from "./limits"; const N = ui.count;'],
        "not_callable": ["const A = 1; fn main(): void { A(); }",
                         'import * as ui from "./limits"; fn main(): void { ui.ViewCount(); }'],
        "invalid_assignment": [
            "const A = 1; fn main(): void { A++; }", "const A = 1; fn main(): void { A = 2; }",
            'import * as ui from "./limits"; fn main(): void { ui.ViewCount = 2; }',
        ],
        "invalid_array_length": [
            "const N = 2; fn f(N: usize): void { let x: Array<i32, N>; }",
            "fn f(): void { let n = 3; const alias = n; let x: Array<i32, alias>; }",
            "fn f(): void { const n = size(); let x: Array<u8, n>; } fn size(): usize { return 2; }",
            "fn f(): void { let x: Array<i32, unknown>; }",
            "fn f(): void { let x: Array<u8, text().length>; } fn text(): string { return \"a\"; }",
            *["const N" + value + "; fn f(): void { let x: Array<u8, N>; }"
              for value in (" = 0", " = -2", " = 1.2", " = true", ' = "2"', ": f32 = 2")],
        ],
        "invalid_type_arguments": [],
        "invalid_array": ["const N = 3; fn f(): void { const x: Array<i32, N> = [1, 2]; }"],
    }
    for kind, width in (("string", 16), ("usize", 8), ("number", 8), ("u32", 4), ("f32", 4), ("u8", 1)):
        limit = (1 << 61) // width
        cases["invalid_array_length"].append(f"const n = {limit}; fn f(): void {{ let x: Array<{kind}, n>; }}")
        cases["invalid_type_arguments"].append(f"fn f(): void {{ let x: Array<{kind}, {limit}>; }}")
    for code, examples in cases.items():
        for text in examples:
            issue = t.check(t.write("bad.xts", text + "\n"), status=1)["diagnostics"][0]
            require(issue["code"] == code, (text, code, issue))
    t.write("other.xts", 'import { A } from "./cycle"; export const B = A;\n')
    cycle = t.write("cycle.xts", 'import { B } from "./other"; export const A = B;\n')
    require(t.check(cycle, status=1)["diagnostics"][0]["code"] == "module_cycle", "module cycle")


def check_edits(t):
    t.write("alias.xts", 'import { Count, Text } from "./config"; export const N = Count; export const Tag = Text;\n')
    entry = t.write("entry.xts", '''import * as cfg from "./alias";
fn main(): void {
  let a: Array<u8, cfg.N>;
  std.println(a.length);
  std.println(cfg.Tag);
}
''')
    fixed = t.write("fixed.xts", '''import { N } from "./alias";
fn main(): void { const a: Array<u8, N> = [1, 2]; }
''')
    # Same-size edits through a re-exported alias must invalidate the consumer.
    with session(t.compiler, t.work) as send:
        for seq, (count, tag) in enumerate(((2, "one"), (3, "one"), (3, "two"), (2, "one")), 1):
            t.write("config.xts", f'export const Count: usize = {count}; export const Text = "{tag}";\n')
            payload, _ = send("check", fixed, seq)
            require(payload == single(t.compiler, t.work, "check", fixed), (seq, payload[:450]))
            result = json.loads(payload)
            require(result["success"] == (count == 2), result)
            if count != 2:
                require(result["diagnostics"][0]["code"] == "invalid_array", result)
            expected = f"{count}\n{tag}\n"
            t.output(entry, expected, "--release", "--cache-dir", "whole")
            if sys.platform == "linux":
                continue
            flags = ("--release", "--incremental", "--verbose", "--cache-dir", "split")
            for warm in (False, True):
                build = t.run(entry, *flags, "-o", "entry.exe")
                if warm:
                    require(b"0 compiled" in build.stderr or b"C/ABI cache hit" in build.stderr, build.stderr)
                out = t.native(t.work / "entry.exe").stdout.replace(b"\r\n", b"\n")
                require(out == expected.encode(), (seq, warm, out))
            t.run(entry, "--release", "--incremental", "--no-cache", "-o", "clean.exe")
            if sys.platform == "win32":
                require((t.work / "entry.exe").read_bytes() == (t.work / "clean.exe").read_bytes(), seq)


def check_package(t, modes):
    app, ui = t.work / "app", t.work / "ui"
    manifest(app, dependencies={"ui": {"path": "../ui", "version": "1.0.0"}})
    manifest(ui, name="ui", version="1.0.0", exports={"./views": "./views.xts"})
    write(ui / "views.xts", '''when (feature.wide) {
  export const ViewCount: usize = 4;
} else {
  export const ViewCount: usize = 2;
}
''')
    main = write(app / "main.xts", '''import * as views from "ui/views";
fn main(): void {
  let slots: Array<usize, views.ViewCount>;
  std.println(slots.length);
}
''')
    client = Stage(t.compiler, t.sources, app, t.sanitize)
    client.run("lock")
    client.run("lock", "--check")
    for flags in modes:
        for profile, expected in (((), "2\n"), (("--feature", "wide"), "4\n"), ((), "2\n")):
            client.output(main, expected, "--release", "--locked", "--no-alloc", "--cache-dir", "cache", *flags, *profile)
    for profile in ((), ("--feature", "wide")):
        target, = client.query(main, "--definition", "views.Vie", *profile)["definitions"]
        require(Path(target["path"]).resolve() == (ui / "views.xts").resolve(), target)
        positions = (ui / "views.xts").read_bytes()
        position = positions.index(b"ViewCount") if profile else positions.rindex(b"ViewCount")
        require(target["start"] == position, (target, profile))


def verify(t):
    limits = t.write("limits.xts", LIMITS)
    t.write("ui.xts", '''import * as cfg from "./limits";
export const Slots = cfg.ViewCount;
export const Enabled = cfg.Enabled;
export const Text = cfg.Label;
''')
    program = t.write("main.xts", PROGRAM)
    loop = t.write("loop.xts", LOOP)
    t.check(program, "--release")
    # Repeated references must not create independent named arrays in C.
    t.run(program, "--release", "--emit=c", "--no-cache", "-o", "constants.c")
    text = (t.work / "constants.c").read_bytes()
    require(b'u"\\x754c\\xd83d\\xde00\\x0000"' in text, "missing escaped UTF-16 constant")
    require(text.count(b"{30028, 55357, 56832, 0, 0}") == 1, "only the ordinary reference needs an array")
    modes = ((),) if sys.platform == "linux" else ((), ("--incremental",))
    for flags in modes:
        t.output(program, "", "--release", "--no-cache", *flags)
        metrics = json.loads(t.output(loop, "", "--metrics", "--release", "--no-alloc", *flags))["memory"]
        require(metrics["allocatedBytes"] == metrics["heapUsed"] == 0, metrics)
    check_tools(t, limits)
    check_errors(t)
    check_edits(t)
    check_package(t, modes)
    if t.sanitize:
        runtime = t.sources / "src"
        cc = toolchain(t.sources.parent)
        libs = ("-lm", "-lpthread") if sys.platform == "linux" else LINK_LIBS
        exe = t.work / "test.exe"
        for entry in (program, loop):
            t.run(entry, "--release", "--emit=c", "--no-cache", "-o", "test.c")
            t.native(cc, *sanitizer_flags(), "-I", runtime, "-I", runtime / "runtime",
                     "test.c", *libs, "-o", exe)
            result = t.native(exe)
            require(not result.stdout and not result.stderr, result)


if __name__ == "__main__":
    verify_stages(verify, "module constants, array bounds, editor queries and cache invalidation", sanitizers=True)
