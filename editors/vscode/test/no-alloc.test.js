"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const manifest = require("../package.json");
const { buildCheckArguments, parseCheckOutput } = require("../diagnostics");

test("the no-alloc command is opt-in and uses the strict flag", () => {
  assert.ok(manifest.activationEvents.includes("onCommand:staticTs.checkNoAlloc"));
  assert.ok(manifest.contributes.commands.some(item => item.command === "staticTs.checkNoAlloc"));
  assert.deepEqual(buildCheckArguments("main.xts", ["--no-alloc"]), ["--check", "--json", "main.xts", "--no-alloc"]);
});

const bundle = process.env.XTSC_TEST_BUNDLE;
const examples = bundle && path.resolve(bundle, "sources/examples");
test("the no-alloc check accepts proven stack-only work and rejects dynamic allocation", {
  skip: !examples || !fs.existsSync(path.join(examples, "no-alloc.xts")),
}, () => {
  const compiler = path.resolve(bundle, "stage2", process.platform === "win32" ? "xtsc.exe" : "xtsc");
  function check(name, status) {
    const args = buildCheckArguments(path.join(examples, name), ["--no-alloc"]);
    const result = spawnSync(compiler, args, { encoding: "utf8", timeout: 30000 });
    assert.equal(result.status, status, result.stderr || result.stdout);
    return parseCheckOutput(result.stdout);
  }
  const accepted = check("no-alloc.xts", 0);
  assert.ok(accepted.hints.length > 0);
  const [issue] = check("no-gc.xts", 1).diagnostics;
  assert.equal(issue.code, "no_alloc_violation");
  assert.match(issue.message, /^--no-alloc: /);
  assert.equal(issue.callChain.length, 0);
});
