"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { test } = require("node:test");

test("the grammar and snippets expose native dynamic objects", () => {
  const { repository } = require("../syntaxes/static-ts.tmLanguage.json");
  const types = new RegExp(repository.types.match);
  assert.ok(types.test("v_object") && types.test("v_value"));
  const literal = repository.constants.patterns.find(pattern =>
    pattern.name === "constant.language.undefined.static-ts"
  );
  assert.ok(new RegExp(literal.match).test("undefined"));
  const snippets = JSON.parse(fs.readFileSync(path.join(__dirname, "../snippets/static-ts.code-snippets"), "utf8"));
  assert.equal(snippets["XTS dynamic object"].prefix, "v-object");
});

const bundle = process.env.XTSC_TEST_BUNDLE;
test("native dynamic property reads report v_value and require a checked cast", { skip: !bundle }, t => {
  const work = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-v-object-")));
  t.after(() => fs.rmSync(work, { recursive: true, force: true }));
  const entry = path.join(work, "entry.xts");
  const source = "fn main(): void { const object: v_object = { count: 1 }; const value = object.count; }\n";
  for (const stage of ["stage2", "stage3"]) {
    const compiler = path.resolve(bundle, stage, "xtsc");
    const check = () => spawnSync(compiler, [entry, "--check", "--json"], {
      cwd: work, encoding: "utf8", timeout: 10000,
    });
    fs.writeFileSync(entry, source);
    const accepted = check();
    assert.equal(accepted.status, 0, accepted.stderr || accepted.stdout);
    const report = JSON.parse(accepted.stdout);
    assert.ok(report.hints.some(hint => hint.label === ": v_value"), accepted.stdout);
    fs.writeFileSync(entry, source.replace("const value =", "const value: number ="));
    const rejected = check();
    assert.equal(rejected.status, 1, rejected.stderr || rejected.stdout);
    assert.ok(JSON.parse(rejected.stdout).diagnostics.length > 0, rejected.stdout);
  }
});
