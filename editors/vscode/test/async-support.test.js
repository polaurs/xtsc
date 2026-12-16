"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { test } = require("node:test");
const { buildCompletionArguments, parseCompletionItems } = require("../completions");

test("the grammar and snippet expose the XTS async entry point", () => {
  const grammar = require("../syntaxes/static-ts.tmLanguage.json");
  const snippets = JSON.parse(fs.readFileSync(path.join(__dirname, "../snippets/static-ts.code-snippets"), "utf8"));
  const keywords = grammar.repository.keywords.patterns;
  const asyncKeyword = new RegExp(keywords.find(pattern => pattern.name === "storage.modifier.async.static-ts").match);
  const awaitKeyword = new RegExp(keywords.find(pattern => pattern.name === "keyword.control.await.static-ts").match);
  const promiseType = new RegExp(grammar.patterns.find(pattern => pattern.name === "support.type.promise.static-ts").match);
  assert.match("async fn main(): Promise<void>", asyncKeyword);
  assert.doesNotMatch("const async = 1", asyncKeyword);
  assert.match("  await os.sleep(10);", awaitKeyword);
  assert.match("  const accepted = await net.acceptAsync(listener);", awaitKeyword);
  assert.match("  const client = await net.connectAsync(endpoint, 5000);", awaitKeyword);
  assert.match("const value = await task(10);", awaitKeyword);
  assert.match("return await(task(10));", awaitKeyword);
  assert.doesNotMatch("os.await (10);", awaitKeyword);
  assert.match("Promise<void>", promiseType);
  assert.doesNotMatch("const Promise = 1", promiseType);
  assert.equal(snippets["XTS async main"].prefix, "async-main");
  assert.equal(snippets["XTS async function"].prefix, "async-fn");
  assert.equal(snippets["XTS async workers"].prefix, "async-workers");
  const connect = snippets["XTS async TCP connect"];
  assert.equal(connect.prefix, "net-connect-async");
  assert.match(connect.body[0], /await net\.connectAsync\(/);
  assert.ok(connect.body.includes("\tnet.close(${4});"));
  assert.equal(snippets["XTS task import"].prefix, "import-task");
  assert.equal(snippets["XTS spawn task"].prefix, "task-spawn");
  const stream = snippets["XTS read file stream"];
  assert.equal(stream.prefix, "fs-read-stream");
  assert.match(stream.body.join("\n"), /std\.fs\.createReadableStream\([\s\S]*await \$1\.stream\.readInto\(\$3\)[\s\S]*bytesRead == 0/);
  assert.doesNotMatch(stream.body.join("\n"), /\.close\(/);
  assert.deepEqual(snippets["XTS async main"].body, [
    'import * as os from "os";', "",
    "async fn main(): Promise<void> {", "\tawait os.sleep(${1:10});", "\t$0", "}",
  ]);
});

const bundle = process.env.XTSC_TEST_BUNDLE;
const hasAsyncModule = bundle && fs.existsSync(path.resolve(bundle, "sources/stdlib/os.xts"));
const hasTaskModule = bundle && fs.existsSync(path.resolve(bundle, "sources/stdlib/task.xts"));
const hasTaskTimers = bundle && fs.existsSync(path.resolve(bundle, "sources/examples/task-async.xts"));

if (bundle && fs.existsSync(path.resolve(bundle, "sources/examples/task-io.xts"))) {
  test("stream snippets and I/O workers check with the shipped compiler", t => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-stream-"));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    const snippets = JSON.parse(fs.readFileSync(path.join(__dirname, "../snippets/static-ts.code-snippets"), "utf8"));
    const defaults = {};
    const body = snippets["XTS read file stream"].body.join("\n")
      .replace(/\$\{(\d+):([^}]+)\}/g, (_, index, text) => (defaults[index] = text))
      .replace(/\$(\d+)/g, (_, index) => defaults[index]);
    const file = path.join(dir, "main.xts");
    for (const stage of ["stage2", "stage3"]) {
      const compiler = path.resolve(bundle, stage, "xtsc");
      function check(source) {
        fs.writeFileSync(file, source);
        const check = spawnSync(compiler, [file, "--check", "--json"],
          { cwd: dir, encoding: "utf8", timeout: 10000 });
        assert.ifError(check.error);
        return JSON.parse(check.stdout);
      }
      const source = "async fn main(): Promise<void> {\n" + body + "\n}";
      const valid = check(source);
      assert.equal(valid.success, true, JSON.stringify(valid.diagnostics));
      assert.equal(check(source.replace("await ", "")).diagnostics[0].code, "async_call_requires_await");
      for (const name of ["file", "fs-stream", "task-io", "task-tcp"]) {
        const output = check(fs.readFileSync(path.resolve(bundle, "sources/examples", name + ".xts"), "utf8"));
        assert.equal(output.success, true, JSON.stringify(output.diagnostics));
      }
    }
  });
}

if (hasTaskModule) {
  test("task spawn describes the API and infers the handle and result types", t => {
    const work = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-task-")));
    t.after(() => fs.rmSync(work, { recursive: true, force: true }));
    const input = path.join(work, "main.xts");
    const importLine = 'import * as jobs from "task";\n';
    const source = importLine + "async fn main(): Promise<void> {\n  jobs.sp";
    fs.writeFileSync(input, importLine + [
      "fn double(value: i32): i32 { return value * 2; }",
      "async fn main(): Promise<void> {",
      "  const handle = jobs.spawn(double, 21);",
      "  const result = await handle;",
      "}",
    ].join("\n") + "\n");
    for (const stage of ["stage2", "stage3"]) {
      const compiler = path.resolve(bundle, stage, "xtsc");
      const result = spawnSync(compiler, buildCompletionArguments(input, Buffer.byteLength(source)),
        { cwd: work, input: source, encoding: "utf8", timeout: 10000 });
      assert.ifError(result.error);
      assert.equal(result.status, 0, result.stderr || result.stdout);
      const [spawn, ...other] = parseCompletionItems(result.stdout);
      assert.deepEqual(other, []);
      assert.equal(spawn?.name, "spawn");
      assert.deepEqual(spawn.signatures, ["spawn(worker, ...args): Task<T>"]);
      assert.match(spawn.documentation, hasTaskTimers ? /Async workers may await os\.sleep/ : /Use await on the returned handle/);
      const check = spawnSync(compiler, [input, "--check", "--json"],
        { cwd: work, encoding: "utf8", timeout: 10000 });
      assert.ifError(check.error);
      assert.equal(check.status, 0, check.stderr || check.stdout);
      assert.deepEqual(JSON.parse(check.stdout).hints.map(hint => hint.label), [": Task<i32>", ": i32"]);
    }
  });
}
if (hasTaskTimers) {
  test("spawned async timer workers infer Task and diagnose other awaits", t => {
    const work = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-task-timer-")));
    t.after(() => fs.rmSync(work, { recursive: true, force: true }));
    const file = path.join(work, "main.xts");
    const program = [
      'import * as task from "task";',
      'import { sleep } from "os";',
      "async fn helper(): Promise<void> {}",
      "async fn worker(value: i32): Promise<i32> {",
      "  await sleep(1);",
      "  return value * 2;",
      "}",
      "async fn main(): Promise<void> {",
      "  const pending = task.spawn(worker, 21);",
      "  const answer = await pending;",
      "}",
      "",
    ].join("\n");
    for (const stage of ["stage2", "stage3"]) {
      const compiler = path.resolve(bundle, stage, "xtsc");
      fs.writeFileSync(file, program);
      const check = spawnSync(compiler, [file, "--check", "--json"],
        { cwd: work, encoding: "utf8", timeout: 10000 });
      assert.ifError(check.error);
      assert.equal(check.status, 0, check.stderr || check.stdout);
      const hints = JSON.parse(check.stdout).hints.filter(hint => hint.path === file);
      assert.deepEqual(hints.map(hint => hint.label), [": Task<i32>", ": i32"]);
      fs.writeFileSync(file, program.replace("await sleep(1);", "await helper();"));
      const error = spawnSync(compiler, [file, "--check", "--json"],
        { cwd: work, encoding: "utf8", timeout: 10000 });
      assert.ifError(error.error);
      assert.equal(error.status, 1, error.stderr || error.stdout);
      const [diagnostic] = JSON.parse(error.stdout).diagnostics;
      assert.equal(diagnostic.code, "invalid_task_worker_body");
      assert.equal(diagnostic.line, 9);
    }
  });
}
// Older bundles still run the editor suite against their own frozen feature set.
if (hasAsyncModule || process.env.XTSC_TEST_ASYNC === "1") {
  test("the async entry point checks, formats and completes against the candidate", t => {
    assert.ok(bundle, "XTSC_TEST_ASYNC requires XTSC_TEST_BUNDLE");
    const work = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-async-")));
    t.after(() => fs.rmSync(work, { recursive: true, force: true }));
    const entry = path.join(work, "entry.xts");
    const importLine = 'import * as timer from "os";\n';
    const formatted = importLine + [
      "async fn main(): Promise<void> {",
      "  await timer.sleep(10);",
      "}",
      "",
    ].join("\n");
    const input = importLine + "async   fn main():Promise<void>{\nawait   timer.sleep(10);\n}\n";
    const prefix = importLine + "async fn main(): Promise<void> {\n  await timer.";
    const named = 'import { sleep } from "os";\nasync fn main(): Promise<void> {\n  await sleep(10);\n}\n';
    fs.writeFileSync(path.join(work, "user-os.xts"),
      "export declare fn sleep(milliseconds: u32): void;\n");
    for (const stage of ["stage2", "stage3"]) {
      const compiler = path.resolve(bundle, stage, "xtsc");
      const run = (args, input) => {
        const result = spawnSync(compiler, args, { input, cwd: work, encoding: "utf8", timeout: 10000 });
        assert.ifError(result.error);
        return result;
      };
      fs.writeFileSync(entry, formatted);
      const checked = run([entry, "--check", "--json"]);
      assert.equal(checked.status, 0, checked.stderr || checked.stdout);
      assert.deepEqual(JSON.parse(checked.stdout).diagnostics, []);
      fs.writeFileSync(entry, named);
      const namedCheck = run([entry, "--check", "--json"]);
      assert.equal(namedCheck.status, 0, namedCheck.stderr || namedCheck.stdout);
      assert.deepEqual(JSON.parse(namedCheck.stdout).diagnostics, []);
      fs.writeFileSync(entry, formatted.replace("sleep(10)", 'sleep("soon")'));
      const invalid = run([entry, "--check", "--json"]);
      assert.equal(invalid.status, 1, invalid.stderr || invalid.stdout);
      const rejected = JSON.parse(invalid.stdout);
      assert.equal(rejected.success, false);
      assert.deepEqual(rejected.diagnostics.map(({ code, expected, actual }) => [code, expected, actual]),
        [["argument_type", "u32", "string"]]);
      const format = run(["fmt", "--stdin"], input);
      assert.equal(format.status, 0, format.stderr || format.stdout);
      assert.equal(format.stdout, formatted);
      const complete = run(buildCompletionArguments(entry, Buffer.byteLength(prefix)), prefix + "\n}\n");
      assert.equal(complete.status, 0, complete.stderr || complete.stdout);
      const timerCompletions = [
        { name: "sleep", signatures: ["sleep(milliseconds: u32): Promise<void>"] },
      ];
      if (fs.existsSync(path.resolve(bundle, "sources/examples/net-async-loopback.xts"))) {
        timerCompletions.unshift({ name: "join", signatures: ["join(first: Promise<void>, second: Promise<void>): Promise<void>"] });
      }
      if (fs.existsSync(path.resolve(bundle, "sources/examples/net-async-server.xts"))) {
        timerCompletions.push({ name: "workers", signatures: ["workers(count: u32, task: Promise<void>): Promise<void>"] });
      }
      const asyncItems = parseCompletionItems(complete.stdout)
        .filter(({ signatures }) => signatures.some(signature => signature.endsWith(": Promise<void>")));
      assert.deepEqual(asyncItems, timerCompletions);
      const userPrefix = 'import * as timer from "./user-os";\nfn main(): void {\n  timer.';
      const userCompletion = run(buildCompletionArguments(entry, Buffer.byteLength(userPrefix)), userPrefix + "\n}\n");
      assert.equal(userCompletion.status, 0, userCompletion.stderr || userCompletion.stdout);
      assert.deepEqual(parseCompletionItems(userCompletion.stdout), [
        { name: "sleep", signatures: ["sleep(milliseconds: u32): void"] },
      ]);
      if (fs.existsSync(path.resolve(bundle, "sources/examples/async-functions.xts"))) {
        const declaration = "export async fn answer(value: u32): Promise<u32> { return value; }\n";
        fs.writeFileSync(path.join(work, "tasks.xts"), declaration);
        const taskImport = 'import * as tasks from "./tasks";\n';
        const taskPrefix = taskImport + "async fn main(): Promise<void> {\n  const result = await tasks.";
        const taskCompletion = run(buildCompletionArguments(entry, Buffer.byteLength(taskPrefix)), taskPrefix + "\n}\n");
        assert.equal(taskCompletion.status, 0, taskCompletion.stderr || taskCompletion.stdout);
        assert.deepEqual(parseCompletionItems(taskCompletion.stdout), [
          { name: "answer", signatures: ["answer(value: u32): Promise<u32>"] },
        ]);
        const valid = taskPrefix + "answer(42);\n}\n";
        fs.writeFileSync(entry, valid);
        const checkedTask = run([entry, "--check", "--json"]);
        assert.equal(checkedTask.status, 0, checkedTask.stderr || checkedTask.stdout);
        assert.deepEqual(JSON.parse(checkedTask.stdout).diagnostics, []);
        const formattedTask = run(["fmt", "--stdin"], valid.replace("await tasks", "await   tasks"));
        assert.equal(formattedTask.status, 0, formattedTask.stderr || formattedTask.stdout);
        assert.equal(formattedTask.stdout, valid);
      }
    }
  });
}
