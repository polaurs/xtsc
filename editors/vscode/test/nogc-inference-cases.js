"use strict";

// Keep the dependency's public signature stable across implementation edits.
exports.safe = "export fn step(value: i32): i32 { return value + 1; }\n";
exports.unsafe = 'export fn step(value: i32): i32 { std.println("value-" + value); return value + 1; }\n';

const header = [
  'import * as ops from "./ops";',
  "nogc fn apply(visit: nogc (value: i32) => i32): i32 { return visit(42); }",
  "fn main(): void {",
];
exports.accepted = [
  ...header,
  "  const alias = ops.step;",
  "  std.println(apply(ops.step));",
  "  std.println(apply(alias));",
  "}", "",
].join("\n");
exports.erased = [
  ...header,
  "  const plain: (value: i32) => i32 = ops.step;",
  "  std.println(apply(plain));",
  "}", "",
].join("\n");
