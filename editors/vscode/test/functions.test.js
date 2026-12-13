"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { test } = require("node:test");
const { buildCompletionArguments, parseCompletionItems } = require("../completions");

test("the grammar and snippets expose XTS arrow callbacks", () => {
  const grammar = require("../syntaxes/static-ts.tmLanguage.json");
  const snippets = JSON.parse(fs.readFileSync(path.join(__dirname, "../snippets/static-ts.code-snippets"), "utf8"));
  assert.equal(grammar.repository["function-arrow"].match, "=>");
  assert.ok(grammar.patterns.some(pattern => pattern.include === "#function-arrow"));
  assert.equal(snippets["XTS arrow callback"].prefix, "arrow-callback");
  assert.deepEqual(snippets["XTS arrow callback"].body, ["const ${1:callback} = () => {", "\t$0", "};"]);
  const declaration = new RegExp(grammar.repository["record-declaration"].match);
  assert.equal(declaration.exec("export type Handler = (value: i32) => i32;")[3], "Handler");
  assert.equal(snippets["XTS function type alias"].prefix, "function-type");
  assert.deepEqual(snippets["XTS function type alias"].body,
    ["type ${1:Handler} = (${2:value}: ${3:i32}) => ${4:i32};", "$0"]);
});

const bundle = process.env.XTSC_TEST_BUNDLE;
test("native callback types appear in completions and inferred hints", { skip: !bundle }, t => {
  const work = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-callback-")));
  t.after(() => fs.rmSync(work, { recursive: true, force: true }));
  const entry = path.join(work, "entry.xts");
  const prefix = 'import * as local from "./callback";\nfn main(): void { /* 😀 */ local.';
  const overlay = `${prefix} }`;
  const valid = 'fn main(): void { const callback = () => {}; callback(); }\n';
  fs.writeFileSync(path.join(work, "callback.xts"),
    "export fn use(cb: (value: i32) => i32): i32 { return cb(42); }\n");
  fs.writeFileSync(entry, valid);
  for (const stage of ["stage2", "stage3"]) {
    const compiler = path.resolve(bundle, stage, "xtsc");
    const complete = spawnSync(compiler, buildCompletionArguments(entry, Buffer.byteLength(prefix)),
      { input: overlay, cwd: work, encoding: "utf8", timeout: 10000 });
    assert.equal(complete.status, 0, complete.stderr || complete.stdout);
    assert.deepEqual(parseCompletionItems(complete.stdout).map(entry => entry.signatures),
      [["use(cb: (value: i32) => i32): i32"]]);
    const checked = spawnSync(compiler, [entry, "--check", "--json"],
      { cwd: work, encoding: "utf8", timeout: 10000 });
    assert.equal(checked.status, 0, checked.stderr || checked.stdout);
    assert.ok(JSON.parse(checked.stdout).hints.some(hint => hint.label === ": () => void"), checked.stdout);
    fs.writeFileSync(entry, "fn make(): () => i32 { let count: i32 = 0; return () => { count++; return count; }; }\n");
    const captured = spawnSync(compiler, [entry, "--check", "--json"],
      { cwd: work, encoding: "utf8", timeout: 10000 });
    assert.equal(captured.status, 0, captured.stderr || captured.stdout);
    assert.equal(JSON.parse(captured.stdout).success, true);
    fs.writeFileSync(entry, valid);
    const format = spawnSync(compiler, ["fmt", "--stdin"],
      { input: "fn main():void{\nconst cb=()=>{};\ncb();\n}\n", cwd: work, encoding: "utf8", timeout: 10000 });
    assert.equal(format.status, 0, format.stderr || format.stdout);
    assert.equal(format.stdout, "fn main(): void {\n  const cb = () => {};\n  cb();\n}\n");
  }
});
