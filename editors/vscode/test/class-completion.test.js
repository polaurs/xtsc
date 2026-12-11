"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const path = require("node:path");
const { test } = require("node:test");
const { buildCompletionArguments, parseCompletionItems } = require("../completions");

const bundle = process.env.XTSC_TEST_BUNDLE;

test("native class completion uses the enclosing instance in an unsaved method", { skip: !bundle }, () => {
  const input = path.resolve(bundle, "unsaved-counter.xts");
  function complete(document) {
    const marker = document.indexOf("§");
    assert.notEqual(marker, -1);
    const args = buildCompletionArguments(input, Buffer.byteLength(document.slice(0, marker)));
    const source = document.replace("§", "");
    const outputs = ["stage2", "stage3"].map((stage) => {
      const run = spawnSync(path.resolve(bundle, stage, "xtsc"), args, {
        input: source, encoding: "utf8", timeout: 10000,
      });
      assert.ifError(run.error);
      assert.equal(run.status, 0, run.stderr || run.stdout);
      return parseCompletionItems(run.stdout);
    });
    assert.deepEqual(outputs[0], outputs[1]);
    return outputs[0];
  }

  const fields = { name: "value", kind: "field", signatures: ["value: number"] };
  const method = { name: "tick", kind: "method", signatures: ["tick(by: number): number"] };
  const source = `class Unrelated { ignored: number; }
    class Counter {
      value: number;
      constructor(start: number) { this.value = start; }
      tick(by: number): number { /* 中😀 */ this.§; return by; }
    }`;
  assert.deepEqual(complete(source), [method, fields]);
  assert.deepEqual(complete(source.replace("this.§;", "this.va§lue;")), [fields]);
  assert.deepEqual(complete(source.replace("this.value = start;", "this.§").replace("this.§;", "this.value;")), [method, fields]);
  assert.deepEqual(complete("class Counter { value: number; tick(by: number): number { this.§"), [method, fields]);
  assert.deepEqual(complete("class Empty {} fn outside(): void { this.§; }"), []);
  assert.deepEqual(complete('class C { x: number; f(): void { const s = "this.§"; } }'), []);
  assert.deepEqual(complete("class C { x: number; f(): void { other.this.§; } }"), []);
  assert.deepEqual(complete("class Player { name: string; rename(s: string): void { this.na§me = s; } }"),
    [{ name: "name", kind: "field", signatures: ["name: string"] }]);
});
