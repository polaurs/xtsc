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

test("the grammar highlights switch, case, and default keywords", () => {
  const grammar = readJson("syntaxes/static-ts.tmLanguage.json");
  const patterns = grammar.repository.keywords.patterns;
  const switchKeywords = patterns.find(
    (pattern) => pattern.name === "keyword.control.switch.static-ts",
  );
  const controlKeywords = patterns.find(
    (pattern) => pattern.name === "keyword.control.static-ts",
  );

  assert.ok(
    grammar.patterns.some((pattern) => pattern.include === "#keywords"),
  );
  assert.ok(switchKeywords);
  const switchMatch = new RegExp(`^(?:${switchKeywords.match})$`);
  assert.match("switch", switchMatch);
  assert.match("case", switchMatch);
  assert.match("default", switchMatch);
  assert.doesNotMatch("switches", switchMatch);
  assert.doesNotMatch("if", switchMatch);

  assert.ok(controlKeywords);
  const controlMatch = new RegExp(`^(?:${controlKeywords.match})$`);
  assert.match("if", controlMatch);
  assert.match("break", controlMatch);
  assert.doesNotMatch("switch", controlMatch);
  assert.doesNotMatch("case", controlMatch);
  assert.doesNotMatch("default", controlMatch);
});

test("the switch snippets use block arms and a final default", () => {
  const snippets = readJson("snippets/static-ts.code-snippets");
  const exhaustive = snippets["XTS exhaustive union switch"];
  const caseSnippet = snippets["XTS union switch case"];

  assert.ok(exhaustive);
  assert.equal(exhaustive.scope, "static-ts");
  assert.equal(exhaustive.prefix, "switch");
  assert.ok(
    exhaustive.body.includes("switch (${1:value}.kind) {"),
  );
  assert.ok(
    exhaustive.body.includes("\tcase \"${2:first}\": {"),
  );

  const defaultIndex = exhaustive.body.indexOf("\tdefault: {");
  assert.ok(defaultIndex > 0);
  assert.equal(defaultIndex, exhaustive.body.length - 4);
  assert.equal(exhaustive.body[defaultIndex + 1], "\t\treturn;");
  assert.equal(exhaustive.body[defaultIndex + 2], "\t}");
  assert.equal(exhaustive.body[exhaustive.body.length - 1], "}");
  assert.ok(
    !exhaustive.body.some(
      (line) => /\bbreak\b|fallthrough/.test(line),
    ),
  );

  assert.ok(caseSnippet);
  assert.equal(caseSnippet.scope, "static-ts");
  assert.equal(caseSnippet.prefix, "switch-case");
  assert.deepEqual(caseSnippet.body, [
    "case \"${1:tag}\": {",
    "\t$0",
    "}",
  ]);
});
