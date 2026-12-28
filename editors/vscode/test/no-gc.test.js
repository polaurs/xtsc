"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const manifest = require("../package.json");
const { buildCheckArguments, parseCheckOutput, CheckJsonError } = require("../diagnostics");

test("the no-GC command is opt-in and rejects invalid call-chain ranges", () => {
  assert.ok(manifest.activationEvents.includes("onCommand:staticTs.checkNoGc"));
  assert.ok(manifest.contributes.commands.some(item => item.command === "staticTs.checkNoGc"));
  assert.deepEqual(buildCheckArguments("main.xts"), ["--check", "--json", "main.xts"]);
  const loc = { path: "main.xts", line: 1, column: 3, endLine: 1, endColumn: 6 };
  for (const callChain of [true, [null], [{ ...loc, endColumn: 1 }]]) {
    const payload = { version: 1, success: false, hints: [], diagnostics: [{ ...loc, message: "gc", callChain }] };
    assert.throws(() => parseCheckOutput(JSON.stringify(payload)), CheckJsonError);
  }
});

const bundle = process.env.XTSC_TEST_BUNDLE;
const examples = bundle && path.resolve(bundle, "sources/examples");
test("checked builds preserve type hints and report the call path from main", {
  skip: !examples || !fs.existsSync(path.join(examples, "no-gc.xts")),
}, () => {
  const compiler = path.resolve(bundle, "stage2", process.platform === "win32" ? "xtsc.exe" : "xtsc");
  function check(name, status) {
    const args = buildCheckArguments(path.join(examples, name), ["--no-gc"]);
    const result = spawnSync(compiler, args, { encoding: "utf8", timeout: 30000 });
    assert.equal(result.status, status, result.stderr || result.stdout);
    return parseCheckOutput(result.stdout);
  }
  assert.ok(check("no-gc.xts", 0).hints.length > 0);
  const [issue] = check("borrowed-callback.xts", 1).diagnostics;
  assert.equal(issue.code, "no_gc_violation");
  assert.match(issue.message, /indirect/);
  assert.equal(issue.callChain.length, 3);
  assert.ok(issue.callChain[0].start.line > issue.callChain[2].start.line);
});
