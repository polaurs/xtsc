"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const manifest = require("../package.json");
const { standardLibraryArguments } = require("../completions");

test("allocation explanations are opt-in and keep only the configured standard library", () => {
  const command = "staticTs.explainAllocations";
  assert.ok(manifest.activationEvents.includes("onCommand:" + command));
  assert.ok(manifest.contributes.commands.some(item => item.command === command));
  assert.deepEqual(standardLibraryArguments(["-o", "output", "--std", "old", "--std", "new dir/std.xts", "--metrics"]),
    ["--std", "new dir/std.xts"]);
  assert.deepEqual(standardLibraryArguments(["--no-cache", "--std"]), []);
});

const bundle = process.env.XTSC_TEST_BUNDLE;
const sample = bundle && path.resolve(bundle, "sources/examples/explain-alloc.xts");
test("the configured bundle explains a retained string and a local Buffer", {
  skip: !sample || !fs.existsSync(sample),
}, () => {
  const compiler = path.resolve(bundle, "stage2", process.platform === "win32" ? "xtsc.exe" : "xtsc");
  const result = spawnSync(compiler, ["--explain-alloc", sample], { encoding: "utf8", timeout: 30000 });
  assert.equal(result.status, 0, result.stderr || result.stdout);
  assert.match(result.stdout, /string-result -> managed/);
  assert.match(result.stdout, /Use at 9:34 was not proven local/);
  assert.match(result.stdout, /buffer-result -> local/);
});

const borrowSample = bundle && path.resolve(bundle, "sources/examples/string-borrow.xts");
test("a borrowed string argument and its conditional local result are distinct sites", {
  skip: !borrowSample || !fs.existsSync(borrowSample),
}, () => {
  const compiler = path.resolve(bundle, "stage2", process.platform === "win32" ? "xtsc.exe" : "xtsc");
  const result = spawnSync(compiler, ["--explain-alloc", borrowSample], { encoding: "utf8", timeout: 30000 });
  assert.equal(result.status, 0, result.stderr || result.stdout);
  assert.match(result.stdout, /string-result -> local \(conditional,/);
  assert.match(result.stdout, /string-borrow -> borrowed \(none, release=caller\)/);
  assert.doesNotMatch(result.stdout, /string-result -> managed/);
});
