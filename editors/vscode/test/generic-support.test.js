"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { test } = require("node:test");
const { parseCheckOutput } = require("../diagnostics");
const { buildEditorQueryArguments, parseCompletionItems } = require("../completions");
const { parseDefinitionTargets } = require("../definitions");

const bundle = process.env.XTSC_TEST_BUNDLE;
const hasGenerics = bundle && fs.existsSync(path.resolve(bundle, "sources/examples/generic-results.xts"));
const hasGenericFunctions = bundle && fs.existsSync(path.resolve(bundle, "sources/examples/http-typed-pipeline.xts"));
const resultModule = hasGenerics && ["res", "result"].map(name => path.resolve(bundle, "sources/stdlib/" + name + ".xts"))
  .find(file => fs.existsSync(file));
const hasBooleanResult = resultModule && fs.readFileSync(resultModule, "utf8").includes("readonly ok: true");

test("generic record declarations highlight type parameters and have an insertion snippet", () => {
  const grammar = require("../syntaxes/static-ts.tmLanguage.json");
  const declaration = grammar.repository["generic-record-declaration"];
  const capture = new RegExp(declaration.begin).exec("export type Reply<Body, Error>");
  assert.equal(capture[3], "Reply");
  assert.equal(capture[5], "<");
  const parameter = grammar.repository["type-parameter-names"].patterns.find(item => item.name === "entity.name.type.parameter.static-ts");
  assert.deepEqual("Body, Error".match(new RegExp(parameter.match, "g")), ["Body", "Error"]);
  assert.ok(grammar.patterns.findIndex(p => p.include === "#generic-record-declaration") <
    grammar.patterns.findIndex(p => p.include === "#record-declaration"));
  const outcome = grammar.patterns.find(item => item.name === "support.type.outcome.static-ts");
  assert.match("Result<Option<i32>, string>", new RegExp(outcome.match));

  const snippets = JSON.parse(fs.readFileSync(path.join(__dirname, "../snippets/static-ts.code-snippets")));
  assert.equal(snippets["XTS generic record"].body[0], "type ${1:Box}<${2:T}> = {");
  assert.equal(snippets["XTS outcome types import"].body[0], 'import { Option, Result } from "res";');
  assert.equal(snippets["XTS result namespace import"].body[0], 'import { res } from "std";');
});

test("generic function declarations and calls highlight names and angle brackets", () => {
  const grammar = require("../syntaxes/static-ts.tmLanguage.json");
  const declaration = grammar.repository["generic-function-declaration"];
  const capture = new RegExp(declaration.begin).exec("export fn pipe<Input, Middle, Output>");
  assert.equal(capture[3], "pipe");
  assert.equal(capture[5], "<");
  assert.ok(grammar.patterns.findIndex(p => p.include === "#generic-function-declaration") <
    grammar.patterns.findIndex(p => p.include === "#function-declaration"));
  const call = grammar.repository["generic-function-call"];
  const callRegex = new RegExp(call.begin);
  assert.equal(callRegex.exec("lib.identity<Box<i32>>(value)")[1], "identity");
  assert.equal(callRegex.exec("identity<(x: i32) => i32>(value)")[2], "<");
  assert.doesNotMatch("a < b > (c)", callRegex);
  assert.doesNotMatch("a<<b", callRegex);
  const snippets = JSON.parse(fs.readFileSync(path.join(__dirname, "../snippets/static-ts.code-snippets")));
  assert.equal(snippets["XTS generic function"].body[0], "fn ${1:identity}<${2:T}>(${3:value}: ${2}): ${2} {");
});

test("both self-hosted stages format and check concrete generic instances", { skip: !hasGenerics }, (t) => {
  const directory = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-generics-")));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const input = path.join(directory, "generics.xts");
  const successTag = hasBooleanResult ? "ok: true" : 'kind: "ok"';
  const source = 'import { Option, Result } from "result";\n\n' +
    'type Box<T, E> = { readonly result: Result<Option<T>, E>; };\n\n' +
    `fn make(): Box<i32, string> { return { result: { ${successTag}, value: { kind: "none" } } }; }\n` +
    'fn main(): void { const box = make(); const result = box.result; }\n';
  for (const stage of ["stage2", "stage3"]) {
    const compiler = path.resolve(bundle, stage, "xtsc");
    function run(args, stdin, status = 0) {
      const command = spawnSync(compiler, args, { cwd: directory, input: stdin, encoding: "utf8", timeout: 10000 });
      assert.ifError(command.error);
      assert.equal(command.status, status, command.stderr || command.stdout);
      return command.stdout;
    }

    fs.writeFileSync(input, source);
    const document = parseCheckOutput(run(["--check", "--json", input]));
    assert.equal(document.success, true);
    assert.deepEqual(document.hints.map(hint => hint.label), [": Box<i32, string>", ": Result<Option<i32>, string>"]);

    const malformed = source.replace('kind: "none"', 'kind: "some"');
    fs.writeFileSync(input, malformed);
    assert.equal(JSON.parse(run(["--check", "--json", input], undefined, 1)).diagnostics[0].code,
      "invalid_record_literal");

    const messy = "type Box<T,E> ={\nreadonly result:Result<Option<T>,E>;\n};\n";
    assert.equal(run(["fmt", "--stdin"], messy), "type Box<T, E> = {\n  readonly result: Result<Option<T>, E>;\n};\n");
  }
});

test("self-hosted stages check and navigate inferred and explicit generic calls", { skip: !hasGenericFunctions }, (t) => {
  const directory = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-generic-functions-")));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const input = path.join(directory, "entry.xts");
  const dependency = path.join(directory, "helpers.xts");
  const declarations = "/* 中😀 */ export fn identity<T>(value: T): T { return value; }\n" +
    "export fn constant<T, U>(): i32 { return 1; }\n";
  const source = [
    'import * as helpers from "./helpers";',
    "fn main(): void {",
    "  const number: i32 = 7;",
    "  const inferred = helpers.identity(number);",
    '  const explicit = helpers.identity<string>("ok");',
    "}",
    "",
  ].join("\n");
  fs.writeFileSync(dependency, declarations);
  const start = Buffer.byteLength(declarations.slice(0, declarations.indexOf("identity")));

  for (const stage of ["stage2", "stage3"]) {
    const compiler = path.resolve(bundle, stage, "xtsc");
    function run(args, stdin, status = 0) {
      const command = spawnSync(compiler, args, { cwd: directory, input: stdin, encoding: "utf8", timeout: 10000 });
      assert.ifError(command.error);
      assert.equal(command.status, status, command.stderr || command.stdout);
      return command.stdout;
    }

    fs.writeFileSync(input, source);
    const document = parseCheckOutput(run(["--check", "--json", input]));
    assert.equal(document.success, true);
    assert.deepEqual(document.hints.map(hint => hint.label), [": i32", ": string"]);

    const completion = 'import * as helpers from "./helpers"; helpers.';
    const items = parseCompletionItems(run(buildEditorQueryArguments("--complete", input, Buffer.byteLength(completion)), completion));
    assert.deepEqual(items, [
      { name: "constant", signatures: ["constant<T, U>(): i32"] },
      { name: "identity", signatures: ["identity<T>(value: T): T"] },
    ]);

    for (const call of ["helpers.identity(", "helpers.identity<"]) {
      const caret = source.indexOf(call) + "helpers.id".length;
      const argv = buildEditorQueryArguments("--definition", input, Buffer.byteLength(source.slice(0, caret)));
      assert.deepEqual(parseDefinitionTargets(run(argv, source)), [{ path: dependency, start, end: start + "identity".length }]);
    }

    fs.writeFileSync(input, source.replace("helpers.identity(number)", "helpers.constant()"));
    assert.equal(JSON.parse(run(["--check", "--json", input], undefined, 1)).diagnostics[0].code,
      "cannot_infer_type_arguments");

    const messy = "fn identity<T>(value:T):T{\nreturn value;\n}\n" +
      "fn main():void{\nconst n:i32=42;\nconst value=identity<i32>(n);\n}\n";
    const formatted = "fn identity<T>(value: T): T {\n  return value;\n}\n" +
      "fn main(): void {\n  const n: i32 = 42;\n  const value = identity<i32>(n);\n}\n";
    assert.equal(run(["fmt", "--stdin"], messy), formatted);
    assert.equal(run(["fmt", "--stdin"], formatted), formatted);
  }
});
