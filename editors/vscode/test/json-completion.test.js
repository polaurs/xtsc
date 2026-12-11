"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { test } = require("node:test");
const { buildCompletionArguments, parseCompletionItems } = require("../completions");

const bundle = process.env.XTSC_TEST_BUNDLE;

test("JSON namespace completion resolves aliases and keeps local signatures", { skip: !bundle }, (t) => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "xts-json-completion-"));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const file = path.join(directory, "app.xts");
  fs.writeFileSync(path.join(directory, "json.xts"),
    "export fn stringify(custom: boolean): boolean { return custom; }\n");
  const localStd = path.join(directory, "std.xts");
  fs.writeFileSync(localStd, "");
  for (const stage of ["stage2", "stage3"]) {
    const compiler = path.resolve(bundle, stage, "xtsc");
    function items(specifier, prefix, extraArgs) {
      const source = `import * as codec from "${specifier}";\nfn main(): void { /* 😀 */ codec.${prefix}`;
      const args = buildCompletionArguments(file, Buffer.byteLength(source), extraArgs);
      const result = spawnSync(compiler, args, { input: source, encoding: "utf8", timeout: 10000 });
      assert.ifError(result.error);
      assert.equal(result.status, 0, result.stderr);
      return parseCompletionItems(result.stdout);
    }
    assert.deepEqual(items("json", "").map((item) => item.name), ["at", "get", "keyAt", "parse", "stringify"]);
    assert.deepEqual(items("json", "str")[0].signatures, ["stringify(value): string"]);
    assert.deepEqual(items("json", "pa")[0].signatures, ["parse(text: string): ParseResult"]);
    assert.deepEqual(items("./json", "str")[0].signatures, ["stringify(custom: boolean): boolean"]);
    assert.deepEqual(items("json", "str", ["--std", localStd])[0].signatures,
      ["stringify(custom: boolean): boolean"]);
  }
});
