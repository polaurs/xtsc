"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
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
}, t => {
  const compiler = path.resolve(bundle, "stage2", process.platform === "win32" ? "xtsc.exe" : "xtsc");
  function check(name, status) {
    const args = buildCheckArguments(path.resolve(examples, name), ["--no-gc"]);
    const result = spawnSync(compiler, args, { encoding: "utf8", timeout: 30000 });
    assert.equal(result.status, status, result.stderr || result.stdout);
    return parseCheckOutput(result.stdout);
  }
  assert.ok(check("no-gc.xts", 0).hints.length > 0);
  let rejected = "borrowed-callback.xts";
  if (fs.existsSync(path.join(examples, "http-numbers.xts"))) {
    // v102 can trace the immutable callback through forward and twice.
    assert.deepEqual(check(rejected, 0).diagnostics, []);
    const work = fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-indirect-"));
    t.after(() => fs.rmSync(work, { recursive: true, force: true }));
    rejected = path.join(work, "indirect.xts");
    fs.writeFileSync(rejected, [
      "fn twice(read: () => usize): usize {",
      "  let local = read;",
      "  return local() + local();",
      "}",
      "fn forward(read: () => usize): usize { return twice(read); }",
      "fn zero(): usize { return 0; }",
      "fn work(): usize { return forward(zero); }",
      "fn main(): void { std.println(work()); }", "",
    ].join("\n"));
  }
  const [issue] = check(rejected, 1).diagnostics;
  assert.equal(issue.code, "no_gc_violation");
  assert.match(issue.message, /indirect/);
  assert.equal(issue.callChain.length, 3);
  assert.ok(issue.callChain[0].start.line > issue.callChain[2].start.line);
});

const snippets = JSON.parse(fs.readFileSync(path.join(__dirname, "../snippets/static-ts.code-snippets"), "utf8"));
const declaration = snippets["XTS nogc function"];
const callback = snippets["XTS nogc callback type"];

function expand(snippet) {
  const values = {};
  return snippet.body.join("\n")
    .replace(/\$\{(\d+):([^}]+)\}/g, (_, index, text) => (values[index] = text))
    .replace(/\$(\d+)/g, (_, index) => values[index]);
}

test("nogc highlights function and callback contracts while preserving ordinary identifiers", () => {
  const { repository } = require("../syntaxes/static-ts.tmLanguage.json");
  const pattern = repository["nogc-modifier"];
  assert.equal(pattern.name, "storage.modifier.nogc.static-ts");
  assert.ok(repository.keywords.patterns.some(item => item.include === "#nogc-modifier"));
  assert.ok(repository["type-arguments"].patterns.some(item => item.include === "#nogc-modifier"));
  const modifier = new RegExp(pattern.match);
  for (const source of ["export nogc fn inspect<T>", "cb: nogc () => void", "type Handler = nogc (x: T) => T;"]) {
    assert.match(source, modifier);
  }
  for (const source of ["const nogc = 1;", "obj.nogc()", "nogc(42)", "nogc()", "othernogc fn", "$nogc fn"]) {
    assert.doesNotMatch(source, modifier);
  }
  assert.equal(declaration.prefix, "nogc-fn");
  assert.equal(callback.prefix, "nogc-callback");
  assert.equal(expand(declaration), "nogc fn identity(value: i32): i32 {\n\treturn value;\n}");
  assert.equal(expand(callback), "nogc (value: i32) => i32");
});

if (bundle && fs.readFileSync(path.resolve(bundle, "sources/compiler/parser.xts"), "utf8").includes("noGc: boolean")) {
  test("nogc snippets check on both compiler stages and ordinary checks enforce unused declarations", t => {
    const work = fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-nogc-"));
    t.after(() => fs.rmSync(work, { recursive: true, force: true }));
    const entry = path.join(work, "contract.xts");
    for (const stage of ["stage2", "stage3"]) {
      const compiler = path.resolve(bundle, stage, process.platform === "win32" ? "xtsc.exe" : "xtsc");
      function check(source, status, flags = []) {
        fs.writeFileSync(entry, source);
        const result = spawnSync(compiler, buildCheckArguments(entry, flags), { cwd: work, encoding: "utf8", timeout: 30000 });
        assert.ifError(result.error);
        assert.equal(result.status, status, result.stderr || result.stdout);
        return parseCheckOutput(result.stdout);
      }
      const valid = [
        expand(declaration),
        `nogc fn apply(visit: ${expand(callback)}): i32 { return visit(42); }`,
        "fn main(): void { std.println(apply(identity)); }", "",
      ].join("\n");
      assert.deepEqual(check(valid, 0).diagnostics, []);
      assert.deepEqual(check(valid, 0, ["--no-gc"]).diagnostics, []);
      const invalid = "nogc fn invoke(cb: () => void): void { cb(); }\nfn main(): void {}\n";
      const [issue] = check(invalid, 1).diagnostics;
      assert.equal(issue.code, "no_gc_violation");
      assert.equal(issue.start.line, 0);
      assert.deepEqual(check(invalid.replace("nogc fn", "fn"), 0).diagnostics, []);
    }
  });
}

if (examples && fs.existsSync(path.join(examples, "nogc-inference.xts"))) {
  test("ordinary signatures survive contextual nogc checks, dependency edits and explicit erasure", t => {
    const cases = require("./nogc-inference-cases");
    const { buildCompletionArguments, parseCompletionItems } = require("../completions");
    const work = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), "xts-inference-")));
    t.after(() => fs.rmSync(work, { recursive: true, force: true }));
    const entry = path.join(work, "entry.xts");
    const library = path.join(work, "ops.xts");
    for (const stage of ["stage2", "stage3"]) {
      const compiler = path.resolve(bundle, stage, process.platform === "win32" ? "xtsc.exe" : "xtsc");
      function check(status, flags = []) {
        const run = spawnSync(compiler, buildCheckArguments(entry, flags), { cwd: work, encoding: "utf8", timeout: 30000 });
        assert.ifError(run.error);
        assert.equal(run.status, status, run.stderr || run.stdout);
        return parseCheckOutput(run.stdout);
      }
      fs.writeFileSync(entry, cases.accepted);
      fs.writeFileSync(library, cases.safe);
      const accepted = check(0);
      assert.deepEqual(accepted.diagnostics, []);
      assert.equal(accepted.hints.find(h => h.position.line === 3)?.label, ": (arg1: i32) => i32");
      assert.deepEqual(check(0, ["--no-gc"]).diagnostics, []);
      const prefix = cases.accepted.split("ops.step")[0] + "ops.";
      const completion = spawnSync(compiler, buildCompletionArguments(entry, Buffer.byteLength(prefix)),
        { input: cases.accepted, cwd: work, encoding: "utf8", timeout: 10000 });
      assert.equal(completion.status, 0, completion.stderr || completion.stdout);
      assert.deepEqual(parseCompletionItems(completion.stdout).map(item => item.signatures),
        [["step(value: i32): i32"]]);
      fs.writeFileSync(library, cases.unsafe);
      const [issue] = check(1).diagnostics;
      assert.equal(issue.code, "no_gc_violation");
      assert.equal(path.basename(issue.path), "ops.xts");
      fs.writeFileSync(library, cases.safe);
      assert.deepEqual(check(0).diagnostics, []);
      fs.writeFileSync(entry, cases.erased);
      const [erased] = check(1).diagnostics;
      assert.equal(erased.code, "argument_type");
      assert.equal(erased.start.line, 4);
    }
  });
}
