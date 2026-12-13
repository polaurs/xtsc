"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { spawnSync } = require("node:child_process");
const { test } = require("node:test");
const { buildCompletionArguments, parseCompletionItems } = require("../completions");

const bundle = process.env.XTSC_TEST_BUNDLE;

test("optional signature, nullable hint, guarded use, formatting and diagnostics agree", { skip: !bundle }, t => {
  const dir = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), "xts-nullable-editor-")));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  fs.writeFileSync(path.join(dir, "api.xts"), "export fn pick(value?: i32): i32 | null { return value; }");
  const main = path.join(dir, "main.xts");
  const head = 'import * as api from "./api";\nfn main(): void { /* 😀 */ ';
  for (const stage of ["stage2", "stage3"]) {
    const compiler = path.resolve(bundle, stage, "xtsc");
    function run(args, input, status = 0) {
      const result = spawnSync(compiler, args, { cwd: dir, input, encoding: "utf8", timeout: 10000 });
      assert.ifError(result.error);
      assert.equal(result.status, status, result.stderr || result.stdout);
      return result.stdout;
    }
    const draft = head + "api.pi";
    const args = buildCompletionArguments(main, Buffer.byteLength(draft));
    assert.deepEqual(parseCompletionItems(run(args, draft))[0].signatures, ["pick(value?: i32): i32 | null"]);
    fs.writeFileSync(main, head + "const v = api.pick(); if (v != null) { const n: i32 = v; } }");
    const output = JSON.parse(run(["--check", "--json", main]));
    assert.ok(output.hints.some(h => h.path === main && h.label === ": i32 | null"));
    fs.writeFileSync(main, head + "const n: i32 = api.pick(); }");
    assert.equal(JSON.parse(run(["--check", "--json", main], undefined, 1)).diagnostics[0].path, main);
    fs.writeFileSync(main, head + "const n = api.pick()!; }");
    const asserted = JSON.parse(run(["--check", "--json", main]));
    assert.ok(asserted.success && asserted.hints.some(h => h.path === main && h.label === ": i32"));
    const receiver = "class Entry { id: i32 = 0; } fn f(x?: Entry): void { ";
    for (const [statement, expected] of [["x!.", ["id"]], ["const v = x!; v.", ["id"]], ["x.", []]]) {
      const buffer = receiver + statement;
      const query = buildCompletionArguments(main, Buffer.byteLength(buffer));
      assert.deepEqual(parseCompletionItems(run(query, buffer)).map(m => m.name), expected);
    }
    const messy = "fn pick(x ? :i32):i32|null{\nreturn x;\n}\n";
    const formatted = run(["fmt", "--stdin"], messy);
    assert.equal(formatted, "fn pick(x?: i32): i32 | null {\n  return x;\n}\n");
  }
});

test("native null and optional parameters have grammar scopes and a guard snippet", () => {
  const grammar = require("../syntaxes/static-ts.tmLanguage.json").repository;
  const scope = grammar.constants.patterns.find(p => p.name === "constant.language.null.static-ts");
  assert.ok(new RegExp(scope.match).test("null"));
  assert.equal(new RegExp(scope.match).test("nullPtr"), false);
  const optional = grammar.keywords.patterns.find(p => p.name === "storage.modifier.optional.static-ts");
  assert.ok(new RegExp(optional.match).test("value?: T"));
  const snippets = JSON.parse(fs.readFileSync(path.join(__dirname, "../snippets/static-ts.code-snippets")));
  assert.equal(snippets["XTS non-null assertion"].body[0], "${1:value}!$0");
  assert.deepEqual("v! != !flag".match(new RegExp(grammar.operators.match, "g")), ["!", "!=", "!"]);
  assert.match(snippets["XTS nullable guard"].body[0], /!= null/);
});
