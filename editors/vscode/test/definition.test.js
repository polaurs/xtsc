"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { test } = require("node:test");
const { buildEditorQueryArguments } = require("../completions");
const { definitionRange, parseDefinitionTargets } = require("../definitions");

test("definition protocol validates paths and UTF-8 ranges", () => {
  const file = path.resolve("dependency.xts");
  const prefix = "// 中文\r\n/* 😀 */ fn ";
  const start = Buffer.byteLength(prefix);
  const target = { path: file, start, end: start + 4 };
  const stringify = (definitions) => JSON.stringify({ version: 1, definitions });
  assert.deepEqual(parseDefinitionTargets(stringify([target])), [target]);
  assert.deepEqual(definitionRange(prefix + "call() {}", target), {
    start: { line: 1, character: 12 },
    end: { line: 1, character: 16 },
  });
  assert.equal(definitionRange("😀call", { start: 1, end: 8 }), undefined);
  assert.equal(definitionRange("call", { start: 0, end: 5 }), undefined);
  assert.throws(() => parseDefinitionTargets(stringify([{ ...target, path: "relative.xts" }])), /Invalid/);
  assert.throws(() => parseDefinitionTargets(stringify([{ ...target, end: start }])), /Invalid/);
  assert.throws(() => parseDefinitionTargets('{"version":2,"definitions":[]}'), /Invalid/);
});

const bundle = process.env.XTSC_TEST_BUNDLE;

if (bundle && fs.existsSync(path.resolve(bundle, "sources/stdlib/path.xts"))) {
  test("system calls navigate to the selected overload across std and grouped imports", (t) => {
    const directory = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-path-")));
    t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
    const entry = path.join(directory, "路径.xts");
    fs.writeFileSync(entry, "fn main(): void {}\n");
    const fsSource = fs.readFileSync(path.resolve(bundle, "sources/stdlib/fs.xts"), "utf8");
    const textFiles = fsSource.includes("export fn readText(");
    const hasStat = fsSource.includes("export fn stat(");
    const source = [
      'import { path, fs } from "std";',
      "fn main(): void {",
      '  const file = path.join("配置", "app.json");',
      '  const fallback = std.path.join("配置", "默认", "app.json");',
      ...(textFiles ? [
        "  const first = fs.readText(file);",
        "  const next = std.fs.readText(fallback, 4096);",
      ] : []),
      ...(hasStat ? ["  const info = fs.stat(file);"] : []),
      "}",
    ].join("\n");
    const calls = [
      ["path.", "join(left: string, right: string)"],
      ["std.path.", "join(left: string, middle: string, right: string)"],
    ];
    if (textFiles) {
      calls.push(["fs.", "readText(path: string)"], ["std.fs.", "readText(path: string, maxBytes: usize)"]);
    }
    if (hasStat) calls.push(["fs.", "stat(path: string)"]);
    for (const [prefix, signature] of calls) {
      const filename = prefix.replace(/^std\./, "") + "xts";
      const target = fs.realpathSync(path.resolve(bundle, "sources/stdlib", filename));
      const start = fs.readFileSync(target).indexOf(signature);
      assert.notEqual(start, -1);
      const end = start + signature.indexOf("(");
      const call = source.indexOf(prefix + signature.slice(0, signature.indexOf("(") + 1));
      assert.notEqual(call, -1);
      const offset = Buffer.byteLength(source.slice(0, call + prefix.length + 1));
      for (const stage of ["stage2", "stage3"]) {
        const args = buildEditorQueryArguments("--definition", entry, offset);
        const result = spawnSync(path.resolve(bundle, stage, "xtsc"), args,
          { cwd: directory, input: source, encoding: "utf8", timeout: 10000 });
        assert.ifError(result.error);
        assert.equal(result.status, 0, result.stderr || result.stdout);
        assert.deepEqual(parseDefinitionTargets(result.stdout), [{ path: target, start, end }]);
      }
    }
  });
}

if (bundle && fs.existsSync(path.resolve(bundle, "sources/examples/http-kv-server.xts"))) {
  test("native definitions find the HTTP body handler API and the selected UTF-8 decoder", (t) => {
    const directory = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-http-body-")));
    t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
    const entry = path.join(directory, "server.xts");
    fs.writeFileSync(entry, "fn main(): void {}\n");
    const source = [
      'import * as web from "http";',
      'import { RequestHead, ServerResponse } from "http";',
      'import * as net from "net";',
      'import { decodeUtf8 } from "strings";',
      "fn route(data: Slice<u8>, head: RequestHead, body: Slice<u8>): ServerResponse {",
      "  /* 中😀 */ const decoded = decodeUtf8(body);",
      "  const target = decodeUtf8(data, head.targetStart, head.targetEnd);",
      '  return { status: 200, text: "", echo: false, allowPost: false };',
      "}",
      "async fn main(): Promise<void> {",
      "  const listening = net.listen(net.ipv4(127, 0, 0, 1, 0));",
      "  if (!listening.ok) { return; }",
      "  await web.createServerWithBody(listening.listener, 2, route);",
      "}",
      "",
    ].join("\n");

    const cases = [
      ["http", "createServerWithBody", "await web.", "createServerWithBody("],
      ["strings", "decodeUtf8", "decoded = ", "decodeUtf8(data: Slice<u8>):"],
      ["strings", "decodeUtf8", "target = ", "decodeUtf8(data: Slice<u8>, start:"],
    ];
    for (const stage of ["stage2", "stage3"]) {
      const compiler = path.resolve(bundle, stage, "xtsc");
      for (const [module, name, prefix, signature] of cases) {
        const target = fs.realpathSync(path.resolve(bundle, "sources/stdlib", module + ".xts"));
        const start = fs.readFileSync(target).indexOf(signature);
        assert.notEqual(start, -1);
        const cursor = source.indexOf(prefix + name);
        assert.notEqual(cursor, -1);
        const offset = Buffer.byteLength(source.slice(0, cursor + prefix.length + 2));
        const args = buildEditorQueryArguments("--definition", entry, offset);
        const result = spawnSync(compiler, args, { cwd: directory, input: source, encoding: "utf8", timeout: 10000 });
        assert.ifError(result.error);
        assert.equal(result.status, 0, result.stderr || result.stdout);
        assert.deepEqual(parseDefinitionTargets(result.stdout), [{ path: target, start, end: start + name.length }]);
      }
    }
  });
}

if (bundle && fs.existsSync(path.resolve(bundle, "sources/src/runtime/http_fetch.h"))) {
  test("awaited HTTP fetch navigates to the matching overload", (t) => {
    const directory = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-fetch-")));
    t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
    const entry = path.join(directory, "client.xts");
    const source = [
      'import * as web from "http";',
      'import { fetch } from "http";',
      'async fn main(): Promise<void> {',
      '  /* 中😀 */ const first = await web.fetch("http://localhost/");',
      '  const second = await fetch("http://localhost/", 50);',
      '}',
      '',
    ].join("\n");
    fs.writeFileSync(entry, "fn main(): void {}\n");
    const target = fs.realpathSync(path.resolve(bundle, "sources/stdlib/http.xts"));
    const contents = fs.readFileSync(target);
    for (const stage of ["stage2", "stage3"]) {
      const compiler = path.resolve(bundle, stage, "xtsc");
      for (const [use, signature] of [
        ["await web.", "fetch(url: string):"],
        ["await ", "fetch(url: string, timeoutMs:"],
      ]) {
        const cursor = source.indexOf(use + "fetch");
        assert.notEqual(cursor, -1);
        const offset = Buffer.byteLength(source.slice(0, cursor + use.length + 2));
        const start = contents.indexOf(signature);
        assert.notEqual(start, -1);
        const args = buildEditorQueryArguments("--definition", entry, offset);
        const result = spawnSync(compiler, args,
          { cwd: directory, input: source, encoding: "utf8", timeout: 10000 });
        assert.ifError(result.error);
        assert.equal(result.status, 0, result.stderr || result.stdout);
        assert.deepEqual(parseDefinitionTargets(result.stdout), [{ path: target, start, end: start + "fetch".length }]);
      }
    }
  });
}

test("native definitions select resolved function calls and values from an unsaved entry", { skip: !bundle }, (t) => {
  const directory = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-definition-")));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));

  const entry = path.join(directory, "入口.xts");
  const dependency = path.join(directory, "选项.xts");
  const source = [
    'import * as ns from "./选项";',
    'import { pick } from "./选项";',
    "/* 中😀 */ fn local(): i32 { return 41; }",
    "fn apply(callback: (value: u32) => u32, value: u32): u32 { return callback(value); }",
    "fn invoke(callback: () => i32): i32 { return callback(); }",
    "fn main(): void {",
    "  const n: i32 = local();",
    "  const u: u32 = 42;",
    "  const a = ns.pick(u);",
    "  const b = pick(n);",
    "  const c = apply((ns.pick), u);",
    "  const callback: (value: i32) => i32 = pick;",
    "  const d = invoke(local);",
    "  const ambiguous = ns.pick;",
    "}",
    "",
  ].join("\n");
  const imported = [
    "export fn pick(value: i32): i32 { return value; }",
    "/* 中😀 */ export fn pick(value: u32): u32 { return value; }",
    "",
  ].join("\n");
  fs.writeFileSync(entry, "fn main(): void {}\n");
  fs.writeFileSync(dependency, imported);

  function query(compiler, prefix) {
    const start = source.indexOf(prefix);
    assert.notEqual(start, -1);
    const offset = Buffer.byteLength(source.slice(0, start + prefix.length));
    const argv = buildEditorQueryArguments("--definition", entry, offset);
    const result = spawnSync(compiler, argv, { cwd: directory, input: source, encoding: "utf8", timeout: 10000 });
    assert.ifError(result.error);
    assert.equal(result.status, 0, result.stderr || result.stdout);
    return parseDefinitionTargets(result.stdout);
  }

  function range(filePath, text, prefix, name) {
    const start = Buffer.byteLength(text.slice(0, text.indexOf(prefix) + prefix.length));
    return { path: filePath, start, end: start + Buffer.byteLength(name) };
  }

  for (const stage of ["stage2", "stage3"]) {
    const compiler = path.resolve(bundle, stage, "xtsc");
    assert.deepEqual(query(compiler, "i32 = loc"), [range(entry, source, "*/ fn ", "local")]);
    assert.deepEqual(query(compiler, "ns.pi"), [range(dependency, imported, "*/ export fn ", "pick")]);
    assert.deepEqual(query(compiler, "const b = pi"), [range(dependency, imported, "export fn ", "pick")]);
    assert.deepEqual(query(compiler, "apply((ns.pi"), [range(dependency, imported, "*/ export fn ", "pick")]);
    assert.deepEqual(query(compiler, "=> i32 = pi"), [range(dependency, imported, "export fn ", "pick")]);
    assert.deepEqual(query(compiler, "invoke(loc"), [range(entry, source, "*/ fn ", "local")]);
    assert.deepEqual(query(compiler, "const a = n"), []);
    assert.deepEqual(query(compiler, "ns.pick("), []);
    assert.deepEqual(query(compiler, "apply((n"), []);
    assert.deepEqual(query(compiler, "ambiguous = ns.pi"), []);
  }
});

if (bundle && fs.existsSync(path.resolve(bundle, "sources/examples/string-return.xts"))) {
  test("caller-owned string results keep their XTS type, source and definition", () => {
    const entry = fs.realpathSync(path.resolve(bundle, "sources/examples/string-return.xts"));
    const source = fs.readFileSync(entry, "utf8").replaceAll("\r\n", "\n");
    const start = source.indexOf("fn render(") + 3;
    const reference = source.indexOf("render(i).length");
    assert.ok(reference > start && start >= 3);
    for (const stage of ["stage2", "stage3"]) {
      const compiler = path.resolve(bundle, stage, "xtsc");
      function invoke(args, input) {
        const run = spawnSync(compiler, args, { cwd: path.dirname(entry), input, encoding: "utf8", timeout: 10000 });
        assert.ifError(run.error);
        assert.equal(run.status, 0, run.stderr || run.stdout);
        return run.stdout;
      }
      const check = JSON.parse(invoke(["--check", "--json", entry]));
      assert.ok(check.success);
      assert.ok(check.calls.some(c => c.targetLine === 1 && c.returnType === "string"));
      const args = buildEditorQueryArguments("--definition", entry, reference + 1);
      assert.deepEqual(parseDefinitionTargets(invoke(args, source)), [{ path: entry, start, end: start + 6 }]);
      assert.equal(invoke(["fmt", "--stdin"], source), source);
    }
  });
}

if (bundle && fs.existsSync(path.resolve(bundle, "sources/examples/http-router-server.xts"))) {
  test("the HTTP route callback navigates to the handler in the entry file", () => {
    const entry = fs.realpathSync(path.resolve(bundle, "sources/examples/http-router-server.xts"));
    const source = fs.readFileSync(entry);
    const declaration = source.indexOf("fn createItem(");
    const reference = source.indexOf("createItem);");
    assert.notEqual(declaration, -1);
    assert.notEqual(reference, -1);
    const start = declaration + "fn ".length;
    const expected = [{ path: entry, start, end: start + "createItem".length }];

    for (const stage of ["stage2", "stage3"]) {
      const compiler = path.resolve(bundle, stage, "xtsc");
      const args = buildEditorQueryArguments("--definition", entry, reference + 2);
      const result = spawnSync(compiler, args, { cwd: path.dirname(entry), input: source, encoding: "utf8", timeout: 10000 });
      assert.ifError(result.error);
      assert.equal(result.status, 0, result.stderr || result.stdout);
      assert.deepEqual(parseDefinitionTargets(result.stdout), expected);
    }
  });
}

if (bundle && fs.existsSync(path.resolve(bundle, "sources/stdlib/os.xts"))) {
  test("native definitions find the standard timer declaration in awaited calls", (t) => {
    const directory = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-timer-definition-")));
    t.after(() => fs.rmSync(directory, { recursive: true, force: true }));

    const entry = path.join(directory, "main.xts");
    fs.writeFileSync(entry, "fn main(): void {}\n");
    const source = [
      'import * as timer from "os";',
      'import { sleep } from "os";',
      "async fn main(): Promise<void> {",
      "  /* 中😀 */ await timer.sleep(0);",
      "  await sleep(1);",
      "  await (timer.sleep)(2);",
      "}",
      "",
    ].join("\n");
    const declaration = fs.realpathSync(path.resolve(bundle, "sources/stdlib/os.xts"));
    const declarationSource = fs.readFileSync(declaration);
    const start = declarationSource.indexOf(Buffer.from("fn sleep(")) + "fn ".length;
    assert.ok(start >= "fn ".length);
    const expected = [{ path: declaration, start, end: start + "sleep".length }];

    for (const stage of ["stage2", "stage3"]) {
      const compiler = path.resolve(bundle, stage, "xtsc");
      for (const prefix of ["await timer.sl", "await sl", "await (timer.sl"]) {
        const index = source.indexOf(prefix);
        assert.notEqual(index, -1);
        const offset = Buffer.byteLength(source.slice(0, index + prefix.length));
        const args = buildEditorQueryArguments("--definition", entry, offset);
        const result = spawnSync(compiler, args, { cwd: directory, input: source, encoding: "utf8", timeout: 10000 });
        assert.ifError(result.error);
        assert.equal(result.status, 0, result.stderr || result.stdout);
        assert.deepEqual(parseDefinitionTargets(result.stdout), expected, `${stage}: ${prefix}`);
      }
    }
  });
}
