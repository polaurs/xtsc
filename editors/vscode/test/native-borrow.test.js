"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { test } = require("node:test");
const grammar = require("../syntaxes/static-ts.tmLanguage.json");
const config = require("../language-configuration.json");
const bundle = process.env.XTSC_TEST_BUNDLE;

function snippet() {
  const all = JSON.parse(fs.readFileSync(path.join(__dirname, "../snippets/static-ts.code-snippets"), "utf8"));
  const item = Object.values(all).find(s => s.prefix === "declare-borrow");
  return item.body.join("\n").replace(/\$\{\d+:([^}]+)\}/g, "$1").replace("$0", "");
}

test("borrow is a parameter modifier and remains a valid identifier", () => {
  const rule = grammar.repository["borrow-parameter"];
  const tags = grammar.patterns.map(p => p.include);
  assert.ok(tags.indexOf("#borrow-parameter") > tags.indexOf("#strings"));
  assert.ok(tags.indexOf("#borrow-parameter") < tags.indexOf("#keywords"));
  const match = new RegExp(rule.match, "g");
  assert.deepEqual(snippet().match(match), ["borrow"]);
  assert.deepEqual("fn borrow(borrow: string, borrow borrow: string)".match(match), ["borrow"]);
  assert.equal("fn borrow(borrow: string) { return table.borrow; }".match(match), null);
  assert.deepEqual("borrow text: string".match(new RegExp(config.wordPattern, "g")), ["borrow", "text", "string"]);
});

test("copy highlights the result contract and leaves identifiers alone", () => {
  const match = new RegExp(grammar.repository["copy-result"].match, "g");
  assert.deepEqual("declare fn copy(copy: string): copy string;".match(match), ["copy"]);
  assert.equal("const copy = api.copy();".match(match), null);
});

test("both compiler stages can use the native reader snippet", {
  skip: !bundle || !fs.existsSync(path.resolve(bundle, "sources/examples/native-borrow/reader.c")),
}, () => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "xts-native-reader-"));
  try {
    const file = path.join(folder, "reader.xts");
    const link = path.resolve(bundle, "sources/examples/native-borrow/reader.c");
    const src = snippet() + 'fn main(): void { unsafe(() => { std.println(readLen("item-" + 42)); }); }\n';
    fs.writeFileSync(file, src);
    for (const stage of ["stage2", "stage3"]) {
      const exe = path.resolve(bundle, stage, process.platform === "win32" ? "xtsc.exe" : "xtsc");
      const run = spawnSync(exe, ["run", file, "--release", "--metrics", "--link", link],
        { cwd: folder, encoding: "utf8", timeout: 30000 });
      assert.equal(run.status, 0, run.stderr);
      assert.equal(run.stdout.trim(), "7");
      assert.equal(JSON.parse(run.stderr).memory.allocatedBytes, 0);
    }
  } finally {
    fs.rmSync(folder, { force: true, recursive: true });
  }
});
