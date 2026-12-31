"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const { buildCompletionArguments, memberRange, parseCompletionItems, standardImportEdit } = require("../completions");

test("completion forwards the configured standard library as a single path argument", () => {
  const base = ["--complete", "42", "--json", "/project/main.xts"];
  assert.deepEqual(buildCompletionArguments("/project/main.xts", 42), base);
  assert.deepEqual(buildCompletionArguments("/project/main.xts", 42,
    ["--std", "old.xts", "--release", "--std", "bundle with spaces/std.xts", "--runtime-dir", "src"]),
  [...base, "--std", "bundle with spaces/std.xts", "--release"]);
});

test("replaces only the member name, preserving existing call punctuation", () => {
  assert.deepEqual(memberRange("std.", 4), { start: 4, end: 4 });
  assert.deepEqual(memberRange("std.println(42)", 7), { start: 4, end: 11 });
  assert.deepEqual(memberRange("/* 😀 */ out.  pr()", 17), { start: 15, end: 17 });
  assert.equal(memberRange("stdlib", 6), undefined);
});

test("accepts grouped overloads and rejects malformed completion output", () => {
  const items = [{ name: "println", signatures: ["println(): void", "println(value: string): void"] }];
  assert.deepEqual(parseCompletionItems(JSON.stringify({ version: 1, items })), items);
  assert.deepEqual(parseCompletionItems('{"version":1,"items":[]}'), []);
  assert.throws(() => parseCompletionItems('{"version":2,"items":[]}'));
  assert.throws(() => parseCompletionItems('{"version":1,"items":[{"name":"x","signatures":[]}]}'));
});

test("keeps plain-text completion documentation and validates its type", () => {
  const item = {
    name: "spawn", signatures: ["spawn(worker, ...args): Task<T>"], documentation: "Schedule a named function.",
  };
  assert.deepEqual(parseCompletionItems(JSON.stringify({ version: 1, items: [item] })), [item]);
  assert.throws(() => parseCompletionItems(JSON.stringify({ version: 1, items: [{ ...item, documentation: {} }] })));
});

test("standard completions propose a single case-sensitive import edit", () => {
  const withImport = source => {
    const edit = standardImportEdit(source, source.length);
    if (!edit) return source;
    return source.slice(0, edit.offset) + edit.text + source.slice(edit.offset);
  };
  const bare = "// 中文\r\nfn main(): void { json.pa";
  assert.equal(withImport(bare), 'import { json } from "std";\r\n' + bare);
  const grouped = 'import { os, collect } from "std";\nfn main(): void { fs.re';
  assert.equal(withImport(grouped), grouped.replace("os, collect", "os, collect, fs"));
  const config = 'import { os } from "std";\nfn main(): void { /* 配置 */ const file = path.jo';
  assert.equal(withImport(config), config.replace("{ os }", "{ os, path }"));
  assert.equal(withImport("path."), 'import { path } from "std";\npath.');
  assert.equal(withImport("os.en"), 'import { os } from "std";\nos.en');
  assert.equal(withImport("bytes.fr"), 'import { bytes } from "std";\nbytes.fr');
  assert.equal(withImport("prof.me"), 'import { prof } from "std";\nprof.me');
  assert.equal(withImport("std.prof.me"), "std.prof.me");
  assert.equal(withImport("const prof = 0; prof.me"), "const prof = 0; prof.me");
  const buffer = 'import { fs } from "std";\nfn read(input: bytes.Bu';
  assert.equal(withImport(buffer), buffer.replace("{ fs }", "{ fs, bytes }"));
  assert.equal(withImport("fs.readT"), 'import { fs } from "std";\nfs.readT');
  const annotation = "fn f(): res.Res";
  assert.equal(withImport(annotation), 'import { res } from "std";\n' + annotation);
  const construction = "fn main(): void { const m = new collect.Ma";
  assert.equal(withImport(construction), 'import { collect } from "std";\n' + construction);
  for (const text of ["std.path.jo", "object . path.jo", "Path.jo", "my_path.jo", "path.0", "const path = 1; path.jo",
    "std.bytes.fr", "Bytes.fr", "mybytes.fr", "bytes.42", "const bytes = 0; bytes.at",
    'import * as bytes from "./local"; bytes.fr', 'import { bytes } from "std"; bytes.Bu',
    'import { os,\n  path } from "std"; path.', 'import * as path from "./disk"; path.jo',
    "std.collect.", "std.res.R", "result.", "const res = 1; res.", "std.json.", "object . json.", "Json.", "JSON.", "myjson.", "const json = 0; json.",
    'import { json } from "std"; json.', 'import * as json from "./local"; json.']) {
    assert.equal(withImport(text), text);
  }
});

test("system snippets use lowercase namespaces and work without implicit local names", () => {
  const snippets = JSON.parse(fs.readFileSync(path.join(__dirname, "../snippets/static-ts.code-snippets"), "utf8"));
  const body = prefix => Object.values(snippets).find(item => item.prefix === prefix).body[0];
  assert.equal(body("import-prof"), 'import { prof } from "std";');
  assert.match(body("prof-memory"), /std\.prof\.memory\(\)/);
  assert.equal(body("import-bytes"), 'import { bytes } from "std";');
  assert.match(body("bytes-utf8"), /std\.bytes\.fromUtf8\(/);
  assert.match(body("fs-read-text"), /std\.fs\.readText\(/);
  assert.match(body("fs-write-text"), /std\.fs\.writeText\(/);
  assert.match(body("fs-read-bytes"), /std\.fs\.readBytes\(/);
  assert.match(body("fs-write-bytes"), /std\.fs\.writeBytes\(/);
  assert.equal(body("import-path"), 'import { path } from "std";');
  assert.equal(body("import-os-path"), 'import { os, path } from "std";');
  assert.match(body("path-join"), /std\.path\.join\(/);
  assert.match(body("os-env"), /std\.os\.env\(/);
});

test("bytes.from is a call and qualified buffer and file types highlight their namespace", () => {
  const keywords = require("../syntaxes/static-ts.tmLanguage.json").repository.keywords.patterns;
  const pattern = name => new RegExp(keywords.find(item => item.name === name + ".static-ts").match);
  const imports = pattern("keyword.control.import");
  assert.match('from "bytes"', imports);
  assert.doesNotMatch("std.bytes.from(data)", imports);
  assert.doesNotMatch("bytes . from (data)", imports);
  const namespace = pattern("support.namespace.standard");
  assert.match("bytes.Buffer", namespace);
  assert.match("fs.TextReadResult", namespace);
  assert.doesNotMatch("bytes.length", namespace);
});
