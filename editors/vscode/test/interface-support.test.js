"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const extensionRoot = path.resolve(__dirname, "..");

function readJson(relativePath) {
  return JSON.parse(
    fs.readFileSync(path.join(extensionRoot, relativePath), "utf8"),
  );
}

test("native function declarations and snippets use fn", () => {
  const grammar = readJson("syntaxes/static-ts.tmLanguage.json");
  const declaration = new RegExp(grammar.repository["function-declaration"].match);
  assert.equal(declaration.exec("export declare fn abs(value: i32): i32;")[3], "abs");
  assert.doesNotMatch("function main(): void {}", declaration);
  const snippets = readJson("snippets/static-ts.code-snippets");
  assert.match(snippets["XTS function"].body[0], /^fn /);
  assert.match(snippets["XTS exported extern declaration"].body[0], /^export declare fn /);
});

test("radix literals and compound writes match whole tokens", () => {
  const grammar = readJson("syntaxes/static-ts.tmLanguage.json").repository;
  const numbers = new RegExp(grammar.numbers.match, "g");
  assert.deepEqual("0xFF_80 0Xfd 0b0_1 0B11 0b2 0x_F 0xF_ 0b1__1 0o7".match(numbers),
    ["0xFF_80", "0Xfd", "0b0_1", "0B11"]);
  const operators = new RegExp(grammar.operators.match, "g");
  const writes = ["+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>="];
  assert.deepEqual(writes.join(" ").match(operators), writes);
  assert.deepEqual("fn f(x?: i32) { return x != null ? x : 0; }".match(operators), ["!=", "?"]);
});

test("the grammar highlights interface declarations and the keyword", () => {
  const grammar = readJson("syntaxes/static-ts.tmLanguage.json");
  const declaration = grammar.repository["record-declaration"];
  const keyword = grammar.repository.keywords.patterns.find(
    (pattern) => pattern.name === "keyword.other.static-ts",
  );

  assert.ok(
    grammar.patterns.some((pattern) => pattern.include === "#record-declaration"),
  );
  assert.ok(
    grammar.patterns.some((pattern) => pattern.include === "#keywords"),
  );

  const declarationMatch = new RegExp(declaration.match).exec(
    "interface Counter",
  );
  assert.ok(declarationMatch);
  assert.equal(declarationMatch[1], "interface");
  assert.equal(declarationMatch[3], "Counter");
  assert.equal(
    declaration.captures["1"].name,
    "storage.type.static-ts",
  );
  assert.equal(
    declaration.captures["3"].name,
    "entity.name.type.static-ts",
  );

  assert.ok(keyword);
  const keywordMatch = new RegExp(`^(?:${keyword.match})$`);
  assert.match("interface", keywordMatch);
  assert.match("extends", keywordMatch);
  assert.doesNotMatch("interfaces", keywordMatch);
});

test("the interface snippet includes a field and read-only method signature", () => {
  const snippets = readJson("snippets/static-ts.code-snippets");
  const snippet = snippets["XTS interface"];

  assert.ok(snippet);
  assert.equal(snippet.scope, "static-ts");
  assert.equal(snippet.prefix, "interface");
  assert.ok(
    snippet.body.some((line) => line === "interface ${1:Name} {"),
  );
  assert.ok(
    snippet.body.some((line) => line === "\t${2:field}: ${3:u32};"),
  );
  assert.ok(
    snippet.body.some(
      (line) =>
        line === "\t${4:read}(): ${5:u32};",
    ),
  );
});

test("the interface extension snippets cover one and multiple bases", () => {
  const snippets = readJson("snippets/static-ts.code-snippets");
  const single = snippets["XTS interface extension"];
  const multiple = snippets["XTS interface multiple extension"];

  assert.ok(single);
  assert.equal(single.prefix, "interface-extends");
  assert.ok(
    single.body.some(
      (line) => line === "interface ${1:Name} extends ${2:Base} {",
    ),
  );

  assert.ok(multiple);
  assert.equal(multiple.prefix, "interface-extends-multiple");
  assert.ok(
    multiple.body.some(
      (line) => line === "interface ${1:Derived} extends ${2:Left}, ${3:Right} {",
    ),
  );
});

test("the extension manifest registers .xts as XTS and leaves .ts to TypeScript", () => {
  const manifest = readJson("package.json");
  const language = manifest.contributes.languages.find(
    (candidate) => candidate.id === "static-ts",
  );
  const commands = manifest.contributes.commands;
  const editorTitle = manifest.contributes.menus["editor/title"];
  const defaults = manifest.contributes.configurationDefaults["[static-ts]"];

  assert.ok(language);
  assert.deepEqual(language.extensions, [".xts"]);
  assert.equal(manifest.contributes.languages.some((entry) => entry.extensions?.includes(".ts")), false);
  assert.match(manifest.version, /^\d+\.\d+\.\d+$/);
  assert.equal(
    defaults["editor.defaultFormatter"],
    "static-ts.static-ts-vscode",
  );
  assert.ok(commands.some((command) => command.command === "staticTs.formatFile"));
  assert.ok(commands.some((command) => command.command === "staticTs.lintFile"));
  assert.ok(
    editorTitle.some((menu) => menu.command === "staticTs.formatFile"),
  );
  assert.ok(editorTitle.some((menu) => menu.command === "staticTs.lintFile"));
});

test("the grammar and snippets support readonly fields", () => {
  const grammar = readJson("syntaxes/static-ts.tmLanguage.json");
  const modifiers = grammar.repository.keywords.patterns;
  const readonly = modifiers.find(
    (pattern) => pattern.name === "storage.modifier.readonly.static-ts",
  );
  const otherModifiers = modifiers.find(
    (pattern) => pattern.name === "storage.modifier.static-ts",
  );
  const snippets = readJson("snippets/static-ts.code-snippets");

  assert.ok(readonly);
  const readonlyMatch = new RegExp(readonly.match);
  assert.match("readonly id: u32", readonlyMatch);
  assert.match("readonly readonly: u32", readonlyMatch);
  assert.doesNotMatch("readonly: u32", readonlyMatch);

  assert.ok(otherModifiers);
  assert.doesNotMatch(
    "readonly",
    new RegExp(`^(?:${otherModifiers.match})$`),
  );

  const snippet = snippets["XTS readonly field"];
  assert.ok(snippet);
  assert.equal(snippet.scope, "static-ts");
  assert.equal(snippet.prefix, "readonly-field");
  assert.deepEqual(snippet.body, ["readonly ${1:name}: ${2:u32};", "$0"]);
});
