"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { spawnSync } = require("node:child_process");
const { test } = require("node:test");
const { buildCompletionArguments, parseCompletionItems } = require("../completions");

const bundle = process.env.XTSC_TEST_BUNDLE;
const ordered = bundle && fs.existsSync(path.resolve(bundle, "sources/examples/collection-order.xts"));

function items(compiler, input, source) {
  const offset = source.indexOf("§");
  const proc = spawnSync(compiler, buildCompletionArguments(input, Buffer.byteLength(source.slice(0, offset))),
    { input: source.replace("§", ""), encoding: "utf8", timeout: 10000 });
  assert.ifError(proc.error);
  assert.equal(proc.status, 0, proc.stderr);
  return parseCompletionItems(proc.stdout);
}

test("typed Map completion resolves local declarations and concrete arguments", { skip: !bundle }, (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "xts-map-completion-"));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const input = path.join(dir, "main.xts");
  fs.writeFileSync(path.join(dir, "custom.xts"), "export class Map<i32, i32> { mine: i32 = 1; }\nexport class Map<string, boolean> { other: string = \"\"; }");
  const imported = 'import { Map } from "collect"; ';
  const body = imported + "fn f(): void { /* 😀 */ const a = new Map<i32, i32>(); const scores = a; ";
  for (const stage of ["stage2", "stage3"]) {
    const complete = items.bind(null, path.resolve(bundle, stage, "xtsc"), input);
    const all = complete(body + "scores.§");
    assert.deepEqual(all.map(x => x.name), ["delete", ...(ordered ? ["forEach"] : []), "get", "has", "set", "size"]);
    if (fs.existsSync(path.resolve(bundle, "sources/stdlib/res.xts"))) {
      for (const [imports, prefix] of [
        ["", "std.collect"], ['import { collect } from "std"; ', "collect"],
        ['import * as lib from "std"; ', "lib.collect"], ['import * as c from "collect"; ', "c"],
      ]) {
        const qualified = body.replace(imported, imports).replace("new Map", "new " + prefix + ".Map");
        assert.deepEqual(complete(qualified + "scores.§"), all);
        assert.deepEqual(complete(imports + "fn f(m: " + prefix + ".Map<i32, i32>): void { m.§ }"), all);
      }
    }
    assert.deepEqual(complete(body + "if (scores.§"), all);
    assert.deepEqual(complete(body + "use(scores.§"), all);
    assert.deepEqual(complete(body.replace("new Map<i32, i32>()", "(new Map<i32, i32>())").replace("= a;", "= (a);") + "scores.§"), all);
    const get = all.find(x => x.name === "get");
    assert.deepEqual(get, { name: "get", kind: "method", signatures: ["get(key: i32): i32 | null"] });
    assert.deepEqual(all.at(-1), { name: "size", kind: "field", signatures: ["size: usize"] });
    assert.deepEqual(complete(body + "scores.g§et(0); }"), [get]);
    assert.deepEqual(complete(imported + "fn f(arg: Map<i32, i32>): void { arg.s§; }"), all.slice(-2));
    const both = body + "const flags = new Map<string, boolean>(); ";
    assert.deepEqual(complete(both + "flags.for§"), ordered ? [
      { name: "forEach", kind: "method", signatures: ["forEach(visit: (value: boolean, key: string) => void): void"] },
    ] : []);
    assert.deepEqual(complete(both + "scores.g§"), [get]);
    assert.deepEqual(complete(both + "flags.g§"), [{ name: "get", kind: "method", signatures: ["get(key: string): boolean | null"] }]);
    assert.deepEqual(complete(both + "flags.se§"), [{ name: "set", kind: "method", signatures: ["set(key: string, value: boolean): void"] }]);
    assert.deepEqual(complete(both.replace('"collect"', '"./custom"') + "flags.§").map(x => x.name), ["other"]);
    for (const type of ["Map", "Map<boolean, i32>", "Map<i32>", "Map<string, void>"]) {
      assert.deepEqual(complete(body.replace("new Map<i32, i32>", "new " + type) + "scores.§; }"), []);
    }
    assert.deepEqual(complete(body + "if (true) { const scores = 42; scores.§; } }"), []);
    assert.deepEqual(complete(body + "if (true) { const inner = a; } inner.§; }"), []);
    assert.deepEqual(complete(body.replace("const a =", "const Map: i32 = 1; const a =") + "scores.§"), []);
    assert.deepEqual(complete('import * as scores from "std"; fn f(): void { const scores: i32 = 0; if (scores.§'), []);
    assert.deepEqual(complete(body.replace(imported, "") + "scores.§"), []);
    assert.deepEqual(complete(body.replace('"collect"', '"./custom"') + "scores.§").map(x => x.name), ["mine"]);
  }
});

test("typed Set completion resolves the key and excludes Map members", { skip: !bundle }, (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "xts-set-completion-"));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const input = path.join(dir, "main.xts");
  fs.writeFileSync(path.join(dir, "local.xts"), "export class Set<string> { local: string = \"\"; }");
  const body = 'import { Map, Set } from "collect"; fn main(): void { '
    + 'const a = new Map<string, i32>(); const words = new Set<string>(); const alias = words; ';
  for (const stage of ["stage2", "stage3"]) {
    const complete = items.bind(null, path.resolve(bundle, stage, "xtsc"), input);
    const set = complete(body + "alias.§");
    assert.deepEqual(set, [
      { name: "add", kind: "method", signatures: ["add(key: string): void"] },
      { name: "delete", kind: "method", signatures: ["delete(key: string): boolean"] },
      ...(ordered ? [{ name: "forEach", kind: "method", signatures: ["forEach(visit: (value: string) => void): void"] }] : []),
      { name: "has", kind: "method", signatures: ["has(key: string): boolean"] },
      { name: "size", kind: "field", signatures: ["size: usize"] },
    ]);
    assert.deepEqual(complete(body + "a.g§")[0].signatures, ["get(key: string): i32 | null"]);
    assert.deepEqual(complete(body.replace("Set<string>", "Set<number>") + "alias.§"), []);
    assert.deepEqual(complete('import { Set } from "./local"; fn f(x: Set<string>): void { x.§')
      .map(x => x.name), ["local"]);
  }
});

test("collection snippets and constructor highlighting use native concrete class syntax", () => {
  const read = (f) => JSON.parse(fs.readFileSync(path.join(__dirname, "..", f), "utf8"));
  const snippets = read("snippets/static-ts.code-snippets");
  assert.match(snippets["XTS integer map"].body[0], /new std\.collect\.Map<i32, i32>\(\)/);
  assert.match(snippets["XTS typed map"].body[0], /Map<\$\{2:string\}, \$\{3:i32\}>/);
  assert.equal(snippets["XTS typed set"].body[0], "const ${1:seen} = new std.collect.Set<${2:string}>();");
  assert.match(snippets["XTS map traversal"].body[0], /\.forEach\(\(value, key\) =>/);
  assert.match(snippets["XTS set traversal"].body[0], /\.forEach\(\(value\) =>/);
  const grammar = read("syntaxes/static-ts.tmLanguage.json");
  const expr = new RegExp(grammar.repository["constructed-type"].match);
  assert.equal(expr.exec("new Map<i32, i32>()")[3], "Map");
  assert.equal(expr.exec("new Set<string>()")[3], "Set");
  assert.equal(expr.exec("new collect.Map<i32, i32>()")[3], "Map");
  assert.equal(expr.exec("new std.collect.Set<string>()")[3], "Set");
  assert.equal(expr.exec("const Map = 1;"), null);
});
