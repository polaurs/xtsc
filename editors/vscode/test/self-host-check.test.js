"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { test } = require("node:test");
const { parseCheckOutput } = require("../diagnostics");

const bundle = process.env.XTSC_TEST_BUNDLE;

test("the unparenthesized if snippet uses a braced body", () => {
  const snippets = JSON.parse(fs.readFileSync(path.join(__dirname, "../snippets/static-ts.code-snippets"), "utf8"));
  assert.equal(snippets["XTS if block"].prefix, "if-bare");
  assert.deepEqual(snippets["XTS if block"].body, ["if ${1:condition} {", "\t$0", "}"]);
});

test("pointer qualifiers are highlighted as whole built-in type names", () => {
  const { types } = require("../syntaxes/static-ts.tmLanguage.json").repository;
  const type = new RegExp(types.match, "g");
  assert.deepEqual("ReadonlyPtr<Ptr<u8>> ReadonlyPtr<void> MyPtr ReadonlyPtrView".match(type),
    ["ReadonlyPtr", "Ptr", "u8", "ReadonlyPtr", "void"]);
});

test("the editor parser consumes both self-hosted stages' check output", { skip: !bundle }, () => {
  const compilers = ["stage2", "stage3"].map((stage) => path.resolve(bundle, stage, "xtsc"));
  const directory = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-check-")));

  function check(filename, source, expectedExit, code) {
    const input = path.join(directory, filename);
    if (source !== null) fs.writeFileSync(input, source);
    const results = compilers.map((compiler) => {
      const result = spawnSync(compiler, ["--check", "--json", input], {
        cwd: path.resolve(bundle, "sources"),
        encoding: "utf8",
        timeout: 10000,
      });
      assert.ifError(result.error);
      assert.equal(result.status, expectedExit, result.stderr || result.stdout);
      assert.equal(result.stderr, "");
      return result.stdout;
    });
    assert.equal(results[0], results[1]);
    const document = parseCheckOutput(results[0]);
    assert.equal(document.success, expectedExit === 0);
    if (expectedExit) {
      assert.equal(JSON.parse(results[0]).diagnostics[0].code, code);
      assert.deepEqual(document.hints, []);
      assert.equal(document.diagnostics.length, 1);
    }
    return document;
  }

  try {
    const passed = check("inference.xts", "fn main() {\n  const value = 1;\n}\n", 0);
    assert.deepEqual(passed.hints, [{
      path: path.join(directory, "inference.xts"),
      label: ": number",
      position: { line: 1, character: 13 },
    }]);

    const failed = check("多行.xts", `fn pick(a: i32, b: i32): boolean { return true; }
fn main(): i32 {
  return pick(
    1, /* 😀 */
    2
  );
}
`, 1, "type_mismatch");
    assert.deepEqual(failed.diagnostics[0].start, { line: 2, character: 9 });
    assert.deepEqual(failed.diagnostics[0].end, { line: 5, character: 3 });
    assert.equal(failed.diagnostics[0].path, path.join(directory, "多行.xts"));

    if (fs.existsSync(path.resolve(bundle, "sources/examples/expressions.xts"))) {
      const program = "const label = `line\nnext`;\nfn main(): void {\n" +
        "  let flags: u8 = 0x40; flags |= 0b01;\n" +
        "  const value = flags > 0 ? flags : 0;\n}\n";
      const result = check("expressions.xts", program, 0);
      assert.ok(result.hints.some((hint) => hint.label === ": u8" && hint.position.line === 4));
      const invalid = check("expressions.xts", program.replace("0b01", "0b02"), 1, "lex_error");
      assert.deepEqual(invalid.diagnostics[0].start, { line: 3, character: program.split("\n")[3].indexOf("0b01") + 3 });
      check("expressions.xts", program.replace("flags : 0", "flags : label"), 1, "type_mismatch");
    }

    if (fs.existsSync(path.resolve(bundle, "sources/examples/string-equality.xts"))) {
      const equals = check("equal.xts", 'fn main(): void {\n  const equal = "甲😀" === "甲😀";\n}\n', 0);
      assert.equal(equals.hints[0].label, ": boolean");
      check("mixed.xts", 'fn f(): boolean { return "1" == 1; }', 1, "invalid_operator");
      const prefix = "// 🍊\r\n";
      const bad = check("native.xts", prefix + "declare fn read(): string;\r\n", 1, "unsupported_c_extern");
      assert.deepEqual(bad.diagnostics[0].start, { line: 1, character: 0 });
      check("native.xts", prefix + 'declare fn f(): i32 from "bad-name";\r\n', 1, "invalid_c_extern_symbol");
      check("native.xts", prefix + "declare fn read(out: Ptr<string>): void;\r\n", 0);
      if (fs.existsSync(path.resolve(bundle, "sources/examples/native-return/host.c"))) {
        check("native.xts", prefix + "declare fn read(): copy string;\r\n", 0);
        check("native.xts", prefix + "declare fn read(): copy i32;\r\n", 1, "invalid_native_copy");
        assert.match(bad.diagnostics[0].message, /copy string/);
      }
    }

    if (fs.existsSync(path.resolve(bundle, "sources/examples/collection-order.xts"))) {
      const collections = 'import { Map, Set } from "collect";\nfn f(m: Map<string, i32>, s: Set<i32>): void {\n';
      check("visits.xts", collections + "  m.forEach((v, k) => {}); s.forEach((v) => {});\n}", 0);
      const reversed = check("reversed.xts", collections +
        "  m.forEach((key: string, value: i32) => {});\n}", 1, "argument_type");
      assert.deepEqual(reversed.diagnostics[0].start, { line: 2, character: 13 });
      assert.deepEqual(reversed.diagnostics[0].end, { line: 2, character: 24 });
      check("set-arity.xts", collections + "  s.forEach((a, b) => {});\n}", 1, "argument_type");
    }

    if (fs.existsSync(path.resolve(bundle, "sources/examples/map-json.xts"))) {
      const encode = (type) => 'import { Map, Set } from "collect";\nimport * as json from "json";\n' +
        "fn encode(value: " + type + "): string { return json.stringify(value); }";
      check("map-json.xts", encode("Map<string, i32> | null"), 0);
      for (const type of ["Map<i32, string>", "Set<string>"]) {
        const invalid = check("bad-map-json.xts", encode(type), 1, "unsupported_json_type");
        assert.equal(invalid.diagnostics[0].start.line, 2);
      }
    }

    check("unknown-type.xts", "fn main(): Missing {}", 1, "unknown_type");
    check("bad-import.xts", 'import { value } from "./unavailable";', 1, "unresolved_import");
    check("missing-brace.xts", "fn main() {", 1, "parse_error");
    check("bare-if.xts", "fn pick(ok: boolean): i32 { if !ok { return 1; } else if (ok) return 0; return 2; }", 0);
    check("grouped-if.xts", "type R = { ok: boolean; }; fn pick(r: R): i32 { if (r).ok { return 1; } else if (r.ok) && r.ok { return 2; } return 0; }", 0);
    const bareError = check("bare-if-body.xts", "fn main(): void { if true return; }", 1, "parse_error");
    assert.equal(bareError.diagnostics[0].message, "expected opening brace");
    check("class.xts", "class Counter { value: number; constructor(n: number) { this.value = n; } }\nfn main(): void { const a = new Counter(1); a.value = 2; }\n", 0);
    check("old-decorator.xts", "@value class Counter {}\n", 1, "parse_error");
    check("player.xts", 'class Player { name: string; constructor(n: string) { this.name = n; } }\n', 0);
    check("uninitialized-player.xts", "class Player { name: string; constructor() {} }\n", 1, "uninitialized_class_field");
    const point = "type Point = { x: i32; y: i32; };\n";
    check("position.xts", point + "class P { position: Point; constructor(p: Point) { this.position = p; this.position.x++; } }", 0);
    check("missing-position.xts", point + "class P { position: Point; constructor() { this.position.x = 1; } }", 1, "constructor_initialization");
    if (fs.existsSync(path.resolve(bundle, "sources/examples/borrowed-request.xts"))) {
      const request = "type Request = { readonly head: i32; readonly body: Slice<u8>; };\n";
      check("borrowed-request.xts", request + "fn item(req: Request): usize { return req.body.length; }\n" +
        "fn main(): void { const head: i32 = 200; const body: Array<u8, 1> = [1]; item({ head, body }); }\n", 0);
      check("shorthand-name.xts", point + "fn main(): void { const x: i32 = 1; const p: Point = { x, y }; }\n",
        1, "unknown_value");
    }
    if (fs.existsSync(path.resolve(bundle, "sources/examples/record-arrays.xts"))) {
      const entries = "type Entry = { title: string; page: i32; };\n" +
        'const rows: Array<Entry> = [{ title: "设置", page: 3 },];\n';
      check("record-table.xts", entries + "fn main(): void { std.println(rows[0].title); }", 0);
      check("record-write.xts", entries + "fn f(): void { rows[0].page = 4; }", 1, "invalid_assignment");
      check("record-lifetime.xts", entries + "fn f(): void { let rows: Array<Entry, 1>; }", 1, "array_text_lifetime");
    }
    if (fs.existsSync(path.resolve(bundle, "sources/examples/callable-records.xts"))) {
      const callable = "type Handler = (value: i32) => i32;\n" +
        "type Callbacks = { readonly invoke: Handler; };\n";
      check("callable-record.xts", callable +
        "fn main(): i32 { const fns: Callbacks = { invoke: (value) => value }; return fns.invoke(0); }\n", 0);
      check("callable-argument.xts", callable +
        'fn main(): i32 { const fns: Callbacks = { invoke: (value) => value }; return fns.invoke("x"); }\n',
        1, "argument_type");
    }
    if (fs.existsSync(path.resolve(bundle, "sources/examples/readonly-pointer.xts"))) {
      const view = "fn view(p: ReadonlyPtr<u8>): void { unsafe(() => { const next = ptrOffset(p, 1); ";
      const inferred = check("view.xts", view + "}); }", 0);
      assert.deepEqual(inferred.hints.map(h => h.label), [": ReadonlyPtr<u8>"]);
      check("write.xts", view + "ptrWrite(next, 0); }); }", 1, "readonly_pointer_write");
      check("cast.xts", view + "const w = next as Ptr<u8>; }); }", 1, "readonly_pointer_cast");
      check("opaque.xts", "fn f(p: ReadonlyPtr<void>): void { unsafe(() => { ptrRead(p); }); }",
        1, "opaque_pointer_access");
    }
    check("invalid-string.xts", 'fn main() { const value = "', 1, "lex_error");
    check("invalid-utf8.xts", Buffer.from([0xff]), 2, "source_read");
    check("missing.xts", null, 2, "input_path");
  } finally {
    fs.rmSync(directory, { recursive: true, force: true });
  }
});
