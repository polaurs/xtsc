"use strict";

const assert = require("node:assert/strict");
const { test } = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const { parseCompletionItems } = require("../completions");
const grammar = require("../syntaxes/static-ts.tmLanguage.json");
const { spawnSync } = require("node:child_process");
const os = require("node:os");
const bundle = process.env.XTSC_TEST_BUNDLE;

function recordSnippets() {
  const snippets = JSON.parse(fs.readFileSync(path.join(__dirname, "../snippets/static-ts.code-snippets"), "utf8"));
  return ["record-table", "record-slice", "array-slots"].map(prefix => {
    const snippet = Object.values(snippets).find(s => s.prefix === prefix);
    const defaults = { 0: "" };
    return snippet.body.join("\n").replace(/\$\{(\d+):([^}]+)\}/g, (_, n, value) => defaults[n] = value)
      .replace(/\$(\d+)/g, (_, n) => defaults[n]);
  });
}

test("record table, slice and optional slot snippets keep type highlighting", () => {
  const [table, slice, slots] = recordSnippets();
  assert.match(table, /const rows: Array<Entry> = \[/);
  assert.match(slice, /visit\(rows: Slice<Entry>\)/);
  assert.match(slice, /const row = rows\[i\]/);
  assert.match(slots, /let slots: Array<Slot \| null, 9>;/);
  const types = new RegExp(grammar.repository.types.match, "g");
  assert.deepEqual((table + slice + slots).match(types), ["string", "i32", "Array", "Slice", "void", "usize", "Array"]);
});

test("both stages run the expanded record snippets", {
  skip: !bundle || !fs.existsSync(path.resolve(bundle, "sources/examples/record-arrays.xts")),
}, () => {
  const [table, slice, slots] = recordSnippets();
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "xts-table-"));
  try {
    const file = path.join(folder, "table.xts");
    fs.writeFileSync(file, [table, slice, "type Slot = { id: usize; };", "fn main(): void {",
      slots, "visit(rows); std.println(rows[0].title); std.println(slots[0] == null);", "}"].join("\n"));
    for (const stage of ["stage2", "stage3"]) {
      const compiler = path.resolve(bundle, stage, "xtsc");
      const run = spawnSync(compiler, ["run", file, "--no-cache", "--release", "--no-alloc"],
        { cwd: folder, encoding: "utf8", timeout: 30000 });
      assert.equal(run.status, 0, run.stderr + run.stdout);
      assert.equal(run.stdout.replace(/\r\n/g, "\n"), "Settings\ntrue\n");
    }
  } finally {
    fs.rmSync(folder, { force: true, recursive: true });
  }
});

test("export const preserves the modifier, binding and constant name scopes", () => {
  const rule = grammar.repository["exported-constant"];
  const includes = grammar.patterns.map(pattern => pattern.include);
  assert.ok(includes.indexOf("#exported-constant") > includes.indexOf("#strings"));
  assert.ok(includes.indexOf("#exported-constant") < includes.indexOf("#keywords"));
  const expression = new RegExp(rule.match);
  for (const suffix of [": usize = 9;", " = true;"]) {
    assert.deepEqual(expression.exec("export const ViewCount" + suffix).slice(1),
      ["export", "const", "ViewCount"]);
  }
  assert.equal(rule.captures["3"].name, "variable.other.constant.static-ts");
  assert.equal(expression.test("export fn count(): usize { return 3; }"), false);
  assert.equal(expression.test("const n = 1;"), false);
});

test("module and array snippets use matching bounds and preserve completion metadata", () => {
  const snippets = JSON.parse(fs.readFileSync(path.join(__dirname, "../snippets/static-ts.code-snippets"), "utf8"));
  function expand(prefix) {
    const snippet = Object.values(snippets).find(value => value.prefix === prefix);
    return snippet.body[0].replace(/\$\{\d+:([^}]+)\}/g, "$1");
  }
  assert.equal(expand("export-const"), "export const ViewCount: usize = 9;");
  assert.equal(expand("array-const"), "let windows: Array<i32, ViewCount>;");
  const item = { name: "ViewCount", kind: "constant", signatures: ["const ViewCount: usize"] };
  assert.deepEqual(parseCompletionItems(JSON.stringify({ version: 1, items: [item] })), [item]);
});
