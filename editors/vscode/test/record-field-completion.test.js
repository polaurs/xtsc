"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { test } = require("node:test");
const { buildCompletionArguments, parseCompletionItems } = require("../completions");

const bundle = process.env.XTSC_TEST_BUNDLE;

test("this record paths use the type from the declaring module in the current buffer", { skip: !bundle }, (t) => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "xts-position-"));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const library = path.join(directory, "geometry");
  fs.mkdirSync(library);
  fs.writeFileSync(path.join(library, "point.xts"), "export type Point = { readonly x: i32; y: i32; };");
  fs.writeFileSync(path.join(library, "index.xts"), 'import { Point } from "./point"; export type Pose = { position: Point; }; type Hidden = { wrong: i32; };');
  const file = path.join(directory, "unsaved.xts");
  const external = 'import { Pose } from "./geometry"; type Point = { wrong: i32; };';
  const local = "type Pose = { position: Point; }; type Point = { x: i32; y: i32; };";
  function source(defs, expression) {
    return defs + " class Player { pose: Pose; read(): void { /* 中😀 */ " + expression;
  }
  function fields(document) {
    const pos = document.indexOf("§");
    assert.notEqual(pos, -1);
    const args = buildCompletionArguments(file, Buffer.byteLength(document.slice(0, pos)));
    const results = ["stage2", "stage3"].map(stage => {
      const run = spawnSync(path.resolve(bundle, stage, "xtsc"), args, {
        input: document.replace("§", ""), encoding: "utf8", timeout: 10000,
      });
      assert.ifError(run.error);
      assert.equal(run.status, 0, run.stderr);
      return parseCompletionItems(run.stdout);
    });
    assert.deepEqual(results[0], results[1]);
    return results[0];
  }
  const field = (name, type) => ({ name, kind: "field", signatures: [name + ": " + type] });
  for (const defs of [local, external]) {
    assert.deepEqual(fields(source(defs, "this.pose.§")), [field("position", "Point")]);
    assert.deepEqual(fields(source(defs, "this.pose.position.§; } }")), [field("x","i32"), field("y","i32")]);
    assert.deepEqual(fields(source(defs, "this.pose.position.y§; } }")), [field("y","i32")]);
    for (const expr of ["this.pose.unknown.§", "this.pose.position.x.§", "object.this.pose.§", "this.pose.position./*no*/§"]) {
      assert.deepEqual(fields(source(defs, expr)), []);
    }
  }
  assert.deepEqual(fields('import { Hidden } from "./geometry"; class C { v: Hidden; f(): void { this.v.§'), []);
  assert.deepEqual(fields("class C { p: Later; f(): void { this.p.§; } } type Later = { ok: boolean; };"), [field("ok","boolean")]);
});
