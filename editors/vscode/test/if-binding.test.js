"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { test } = require("node:test");
const { parseCheckOutput } = require("../diagnostics");

const bundle = process.env.XTSC_TEST_BUNDLE;
const resultModule = bundle && ["res", "result"].map(name => path.resolve(bundle, "sources/stdlib/" + name + ".xts"))
  .find(file => fs.existsSync(file));
const hasIfBinding = resultModule && fs.existsSync(resultModule) && fs.readFileSync(resultModule, "utf8").includes("readonly ok: true");

test("the if-const snippet uses existing conditional and binding keyword scopes", () => {
  const grammar = require("../syntaxes/static-ts.tmLanguage.json");
  const snippets = JSON.parse(fs.readFileSync(path.join(__dirname, "../snippets/static-ts.code-snippets"), "utf8"));
  const keywords = grammar.repository.keywords.patterns;
  const condition = keywords.find(item => item.name === "keyword.control.static-ts");
  const binding = keywords.find(item => item.name === "storage.type.static-ts");
  const header = 'if const result = strings.parseInt("42"); result.ok {';
  assert.equal(new RegExp(condition.match).exec(header)[0], "if");
  assert.equal(new RegExp(binding.match).exec(header)[0], "const");
  assert.equal(snippets["XTS if binding"].prefix, "if-const");
  assert.equal(snippets["XTS if binding"].body[0], "if const ${1:result} = ${2:operation()}; ${1}.${3:ok} {");
  assert.ok(snippets["XTS if binding"].body.includes("} else {"));
});

test("self-hosted stages format and check scoped if bindings", { skip: !hasIfBinding }, (t) => {
  const directory = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-if-binding-")));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const input = path.join(directory, "entry.xts");
  const source = [
    'import * as strings from "strings";',
    "",
    "fn main(): void {",
    '  if const result = strings.parseInt("42"); result.ok {',
    "    const value = result.value;",
    "  } else {",
    "    const error = result.error;",
    "  }",
    "}",
    "",
  ].join("\n");

  for (const stage of ["stage2", "stage3"]) {
    const compiler = path.resolve(bundle, stage, "xtsc");
    function run(args, stdin, status = 0) {
      const command = spawnSync(compiler, args, { cwd: directory, input: stdin, encoding: "utf8", timeout: 10000 });
      assert.ifError(command.error);
      assert.equal(command.status, status, command.stderr || command.stdout);
      return command.stdout;
    }

    fs.writeFileSync(input, source);
    const checked = parseCheckOutput(run(["--check", "--json", input]));
    assert.equal(checked.success, true);
    assert.deepEqual(checked.hints.filter(hint => hint.path === input).map(hint => hint.label), [": Result<i32, u8>", ": i32", ": u8"]);

    const outOfScope = source.replace(/\n}\n$/, "\n  const leaked = result;\n}\n");
    fs.writeFileSync(input, outOfScope);
    const failed = JSON.parse(run(["--check", "--json", input], undefined, 1));
    assert.deepEqual(failed.diagnostics.map(diagnostic => diagnostic.code), ["unknown_value"]);

    const malformed = source.replaceAll(" = ", "=").replace("; result.ok {", ";result.ok{");
    assert.equal(run(["fmt", "--stdin"], malformed), source);
    assert.equal(run(["fmt", "--stdin"], source), source);
  }
});
