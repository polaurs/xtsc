"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const cases = require("./no-alloc-cases");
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

function check(file, status, flag = "--no-alloc") {
  const compiler = path.resolve(bundle, "stage2", process.platform === "win32" ? "xtsc.exe" : "xtsc");
  const args = buildCheckArguments(file, [flag]);
  const result = spawnSync(compiler, args, { encoding: "utf8", timeout: 30000 });
  assert.equal(result.status, status, result.stderr || result.stdout);
  return parseCheckOutput(result.stdout);
}

test("the no-alloc check accepts proven stack-only work and rejects dynamic allocation", {
  skip: !examples || !fs.existsSync(path.join(examples, "no-alloc.xts")),
}, () => {
  const accepted = check(path.join(examples, "no-alloc.xts"), 0);
  assert.ok(accepted.hints.length > 0);
  const [issue] = check(path.join(examples, "no-gc.xts"), 1).diagnostics;
  assert.equal(issue.code, "no_alloc_violation");
  assert.match(issue.message, /^--no-alloc: /);
  assert.equal(issue.callChain.length, 0);
});

const bounded = examples && path.join(examples, "no-alloc-bounded.xts");
test("the strict command accepts local text and decoded UTF-8 but rejects an unbounded parameter", {
  skip: !bounded || !fs.existsSync(bounded) || !fs.readFileSync(bounded, "utf8").includes("bytes.toUtf8("),
}, t => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "xts-bounded-"));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const file = path.join(dir, "短文本.xts");
  fs.writeFileSync(file, cases.bounded);
  const accepted = check(file, 0);
  assert.equal(accepted.success, true);
  assert.ok(accepted.hints.some(h => h.label === ": DecodeResult"));
  fs.writeFileSync(file, cases.unknown);
  const [issue] = check(file, 1).diagnostics;
  assert.equal(issue.code, "no_alloc_violation");
  assert.equal(issue.start.line, 2);
  assert.equal(issue.callChain[0].start.line, 5);
});

test("owned text can use a caller destination without proving an inline length", {
  skip: !examples || !fs.existsSync(path.join(examples, "owned-text.xts")),
}, t => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "xts-owned-"));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const file = path.join(dir, "动态 文本.xts");
  const compiler = path.resolve(bundle, "stage2", process.platform === "win32" ? "xtsc.exe" : "xtsc");
  for (const operation of ["trim(input)", "trimStart(input)", "trimEnd(input)", "substring(input, 2, 72)"]) {
    fs.writeFileSync(file, cases.owned(operation));
    assert.equal(check(file, 0, "--no-gc").success, true);
    const [issue] = check(file, 1).diagnostics;
    assert.equal(issue.code, "no_alloc_violation");
    const report = spawnSync(compiler, ["--explain-alloc", file], { encoding: "utf8", timeout: 30000 });
    assert.equal(report.status, 0, report.stderr || report.stdout);
    assert.match(report.stdout, /string-result -> caller/);
    assert.match(report.stdout, /string-result -> local/);
    assert.doesNotMatch(report.stdout, /string-result -> managed/);
  }
});
