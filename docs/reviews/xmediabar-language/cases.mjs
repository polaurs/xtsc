// Each case gets an independent module so an earlier parser error cannot hide a later one.
const point = "type Point = { x: i32; y: i32; };";
const entry = "type Entry = { title: string; page: i32; };";
const win = "type Win = { readonly id: usize; };";
const eq = 'fn same(a: string, b: string): boolean { return a.length == b.length && strings.startsWith(a, b); }';
export const cases = [];
function test(name, prefix, body, kind = "local") {
  cases.push({ name, kind, source: prefix + "\nfn main(): i32 {\n  " + body + "\n}\n" });
}
function local(name, body) { test(name, "", body); }

for (const [name, op] of [["eq","=="],["ne","!="],["strict","==="]]) {
  test("string-" + name, 'fn eq(a: string, b: string): boolean { return a ' + op + ' b; }',
    'if (eq("ab", "' + (op === "!=" ? "cd" : "ab") + '")) { return 0; } return 1;');
}
test("string-literal", 'fn next(a: string): boolean { return a == "next"; }',
  'if (next("next")) { return 0; } return 1;');
test("string-helper", 'import { strings } from "std";\n' + eq,
  'if (same("上一首", "上一首") && !same("上", "上一首") && !same("ab", "cd") && same("", "")) { return 0; } return 1;');
test("switch-i32", 'fn pick(i: i32): i32 { switch (i) { case 3: { return 0; } default: { return 1; } } }',
  'return pick(3);');
test("switch-string", 'fn pick(s: string): i32 { switch (s) { case "ok": { return 0; } default: { return 1; } } }',
  'return pick("ok");');
test("switch-union", 'type Event = { kind: "ok"; value: i32; } | { kind: "stop"; };\nfn pick(e: Event): i32 { switch (e.kind) { case "ok": { return e.value; } case "stop": { return 1; } } }',
  'return pick({ kind: "ok", value: 0 });');
test("literal-union", 'type Action = "play" | "pause";\nfn play(action: Action): i32 { return 0; }',
  'return play("play");');
test("enum", 'enum Action { Play, Pause }', 'const x = Action.Play; return 0;');
test("const-scalar", "const count: i32 = 2;", "return count - 2;");
test("export-const", "export const count: i32 = 2;", "return count - 2;");
test("const-string-table", 'const labels: Array<string, 2> = ["first", "ok"];', "const label = labels[1]; return (label.length as i32) - 2;");
test("const-table", "const values: Array<i32, 2> = [1, 2];", "return values[1] - 2;");
local("local-array", "const a: Array<i32, 2> = [1, 2]; return (a.length as i32) - a[1];");
local("inferred-array", "const a = [1, 2]; return (a.length as i32) - (a[1] as i32);");
local("array-i32-index", "const a: Array<i32, 2> = [1, 2]; let i: i32 = 1; return a[i] - 2;");
local("array-usize-index", "const a: Array<i32, 2> = [1, 2]; let i: usize = 1; return a[i] - 2;");
local("array-const-size", "const n: usize = 2; const a: Array<i32, n> = [1, 2]; return a[1] - 2;");
local("array-string", 'const a: Array<string, 2> = ["a", "bc"]; return (a[1].length as i32) - 2;');
test("array-record", point, 'const a: Array<Point, 2> = [{ x: 1, y: 2 }, { x: 3, y: 4 }]; const p = a[0]; return p.x - 1;');
test("array-record-write", point,
  'let a: Array<Point, 2>; let p: Point = { x: 1, y: 2 }; a[0] = p; p.x = 4; const v = a[0]; return v.x - 1;');
test("array-entry", entry, 'const a: Array<Entry, 2> = [{ title: "a", page: 0 }, { title: "b", page: 1 }]; const e = a[1]; return e.page - 1;');
test("array-win", win, 'let a: Array<Win, 2>; const w: Win = { id: 1 }; a[0] = w; const v = a[0]; return (v.id as i32) - 1;');
test("array-nullable-win", win,
  'let a: Array<Win | null, 2>; const empty = a[0]; if (empty != null) { return 1; } a[0] = null; const v = a[0]; if (v == null) { return 0; } return 2;');
test("slice-record", point + "\nfn first(a: Slice<Point>): i32 { const p = a[0]; return p.x; }", "return 0;");
test("slice-i32", "fn first(a: Slice<i32>): i32 { return a[0]; }", "const a: Array<i32, 2> = [1, 2]; return first(a) - 1;");
test("array-field", "type Rows = { data: Array<i32, 2>; };", "return 0;");
test("nullable-record", win + "\nfn get(): Win | null { return { id: 7 }; }", "const w = get(); if (w == null) { return 1; } return (w.id as i32) - 7;");
test("nested-record", win + "\ntype Slot = { w: Win; active: boolean; };", "const s: Slot = { w: { id: 7 }, active: true }; return (s.w.id as i32) - 7;");
test("nullable-field", win + "\ntype Slot = { w: Win | null; };", "const s: Slot = { w: null }; const w = s.w; if (w == null) { return 0; } return 1;");

local("increment", "let x: i32 = 1; x++; return x - 2;");
local("add-assign", "let x: i32 = 1; x += 2; return x - 3;");
local("mutable-text", 'let s = "曲目"; s += 1; s = "[" + s + "/" + s + "]"; return s == "[曲目1/曲目1]" ? 0 : 1;');
local("mutable-alias", 'let s = "曲目"; s += 1; const old = s; s += 2; return old == "曲目1" && s == "曲目12" ? 0 : 1;');
local("or-assign", "let x: u32 = 1; x |= 2; return (x as i32) - 3;");
local("hex", "const x: u32 = 0xff; return (x as i32) - 255;");
local("binary", "const x: u32 = 0b11; return (x as i32) - 3;");
local("ternary", "let x: i32 = 2; const y: i32 = x < 3 ? 0 : 1; return y;");
local("mixed-f32-i32", "let n: i32 = 3; let dx: f32 = 2.5; const x = dx * n; if (x > 7) { return 0; } return 1;");
local("cast-f32", "let n: i32 = 3; let dx: f32 = 2.5; const x = dx * (n as f32); if (x > 7) { return 0; } return 1;");
test("optional", 'fn size(s?: string): i32 { if (s == null) { return 0; } return s.length as i32; }', 'return size() + size("a") - 1;');
test("default-arg", "fn size(n: i32 = 0): i32 { return n; }", "return size();");
test("overload", "fn size(): i32 { return 0; }\nfn size(n: i32): i32 { return n; }", "return size() + size(2) - 2;");
test("defer", "fn close(): void {}", "defer close(); return 0;");

test("internal-string", 'fn read(): string { return "ab"; }', "const s = read(); return (s.length as i32) - 2;");
test("ffi-string-return", 'declare fn read(): string from "sample_read";',
  'unsafe(() => { const s = read(); return (s.length as i32) - 2; });', "ffi");
test("ffi-string-copy", 'declare fn read(): copy string from "sample_read";',
  'unsafe(() => { const s = read(); return (s.length as i32) - 2; });', "ffi");
test("ffi-string-out", 'declare fn read(s: Ptr<string>): void from "sample_read";',
  'let s = ""; unsafe(() => { read(addressOf(s)); }); return (s.length as i32) - 2;', "ffi");
test("ffi-record", point + '\ndeclare fn sink(p: Point): void from "sample_point";',
  "const p: Point = { x: 1, y: 2 }; unsafe(() => { sink(p); }); return 0;", "ffi");
test("ffi-record-ptr", point + '\ndeclare fn sink(p: Ptr<Point>): void from "sample_point";',
  "let p: Point = { x: 1, y: 2 }; unsafe(() => { sink(addressOf(p)); }); return 0;", "ffi");
test("ffi-string-in", 'declare fn sink(s: string): void from "sample_sink";',
  'unsafe(() => { sink("ab"); }); return 0;', "ffi");
test("ignored-result", "fn open(): boolean { return false; }", "open(); return 0;");

// Proposed forms below are independent capability checks.
test("strict-i32", "fn eq(a: i32, b: i32): boolean { return a === b; }", "if (eq(1, 1)) { return 0; } return 1;");
test("string-strict-ne", "fn ne(a: string, b: string): boolean { return a !== b; }", 'if (ne("甲","乙")) { return 0; } return 1;');
test("string-dynamic", 'fn eq(a: string, b: string): boolean { return a == b; }',
  'const n: i32 = 12; const s = n.toString(); if (eq(s, "12") && !eq("x", "xy") && !eq("xy", "xz")) { return 0; } return 1;');
test("string-value", 'fn eq(a: string, b: string): boolean { return a == b; }',
  'const n: i32 = 12; const s = "中" + n; if (eq(s, "中12") && eq("", "") && !eq("a", "ab") && !eq("ab", "ac")'
  + ' && eq("😀", "😀") && !eq("a\\0x", "a\\0y") && !eq("A", "a")) { return 0; } return 1;');
test("array-infer-size", "", "const a: Array<i32> = [3, 4]; return (a.length as i32) - 2;");
test("array-entry-table", entry + '\nconst rows: Array<Entry> = [{ title: "a", page: 0 }, { title: "b", page: 1 }];',
  "let ids: Array<i32, rows.length>; const row = rows[1]; ids[0] = row.page; return ids[0] - 1;");
test("array-point-slice", point + "\nfn first(a: Slice<Point>): i32 { const p = a[0]; return p.x; }",
  "const a: Array<Point, 2> = [{ x: 3, y: 4 }, { x: 7, y: 8 }]; return first(a) - 3;");
test("array-optional-slot", win + "\ntype Slot = { w: Win; active: boolean; };",
  "let slots: Array<Slot | null, 2>; const s: Slot = { w: { id: 7 }, active: true }; slots[1] = s; const v = slots[1]; if (v == null) { return 1; } slots[1] = null; return (v.w.id as i32) - 7;");
test("null-coalesce", "fn get(x: i32 | null): i32 { return x ?? 7; }", "return get(null) - 7;");
test("null-check", "fn get(x: i32 | null): i32 { if (x == null) { return 7; } return x; }", "return get(null) - 7;");
local("i64", "const x: i64 = 2147483648; return (x - 2147483648) as i32;");
local("u64", "const x: u64 = 4294967296; return (x - 4294967296) as i32;");
local("for-of", "const a: Array<i32, 2> = [2, 3]; let x: i32 = 0; for (const i of a) { x = x + i; } return x - 5;");
test("ffi-borrow", 'declare fn label(borrow value: string): void from "paint";',
  'const s = "v" + 1; unsafe(() => { label(s); }); return 0;', "ffi");
test("ffi-return-record", point + '\ndeclare fn get(): Point from "sample_get";',
  'unsafe(() => { const p = get(); return p.x; });', "ffi");
local("sized-nullable-scalar", "let a: Array<i32 | null, 2>; a[0] = 2; const x = a[0]; if (x == null) { return 1; } return x - 2;");
test("switch-expression", "fn add(n: i32): i32 { return n + 1; }\nfn pick(i: i32): i32 { switch (add(i)) { case 2: { return 0; } default: { return 1; } } }", "return pick(1);");
test("ffi-slice", 'declare fn sink(s: Slice<u8>): void from "sample_bytes";',
  'const a: Array<u8, 2> = [1, 2]; unsafe(() => { sink(a); }); return 0;', "ffi");

// Keep the original 68 probes above stable. Include working controls so a
// bad fixture cannot look like a missing operator or a module restriction.
const shader = "`line one\nline two`";
const shaderCheck = 'if (text == "line one\\nline two") { return 0; } return 1;';
test("local-multiline", "", "const text: string = " + shader + "; " + shaderCheck);
test("const-multiline", "export const text: string = " + shader + ";", shaderCheck);
test("ternary-lazy", "fn divide(n: i32): i32 { return 12 / n; }",
  "let n: i32 = 0; const value: i32 = n == 0 ? 6 : divide(n); return value - 6;");
const index = "fn next(p: Ptr<i32>): usize { unsafe(() => { ptrWrite(p, ptrRead(p) + 1); }); return 0; }";
for (const [name, op] of [["assignment-index", "= 3"], ["compound-index", "+= 2"]]) {
  test(name, index, "let calls: i32 = 0; let data: Array<i32, 1> = [1]; "
    + "unsafe(() => { data[next(addressOf(calls))] " + op + "; }); "
    + "if (calls != 1) { return 1; } return data[0] - 3;");
}

// The backing byte belongs to the caller. A second view may observe it after a write.
for (const [name, ptr] of [["pointer-control", "Ptr"], ["readonly-pointer", "ReadonlyPtr"]]) {
  test(name, "fn alpha(p: " + ptr + "<u8>): u8 { unsafe(() => { return ptrRead(ptrOffset(p, 3)); }); }",
    "let data: Array<u8, 4> = [3, 4, 5, 6]; unsafe(() => { const p = addressOf(data[0]); "
    + "if (alpha(p) != 6) { return 1; } ptrWrite(ptrOffset(p, 3), 42); return (alpha(p) as i32) - 42; });");
}
test("ffi-readonly", 'declare fn picture(): ReadonlyPtr<u8> from "sample_picture";\n'
  + 'declare fn capture(p: ReadonlyPtr<void>): boolean from "sample_capture";',
  'unsafe(() => { if (capture(picture())) { return 0; } return 1; });', "ffi");
const view = "let x: u8 = 1; unsafe(() => { const p: ReadonlyPtr<u8> = addressOf(x); ";
local("readonly-write", view + "ptrWrite(ptrOffset(p, 0), 2); }); return 0;");
local("readonly-cast", view + "const w = p as Ptr<u8>; ptrWrite(w, 2); }); return 0;");
