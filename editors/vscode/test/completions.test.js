"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { buildCompletionArguments, memberRange, parseCompletionItems } = require("../completions");

test("completion forwards the configured standard library as a single path argument", () => {
  const base = ["--complete", "42", "--json", "/project/main.xts"];
  assert.deepEqual(buildCompletionArguments("/project/main.xts", 42), base);
  assert.deepEqual(buildCompletionArguments("/project/main.xts", 42,
    ["--std", "old.xts", "--release", "--std", "bundle with spaces/std.xts", "--runtime-dir", "src"]),
  [...base, "--std", "bundle with spaces/std.xts"]);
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
