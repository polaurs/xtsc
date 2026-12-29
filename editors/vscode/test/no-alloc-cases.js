"use strict";

// Keep the command-line contract test and the extension host on the same files.
exports.bounded = `import * as strings from "strings";
import * as bytes from "bytes";
fn main(): void {
  const trimmed = strings.trim(" XTS ");
  const prefix = strings.substring("上海", 0, 1);
  const data: Array<u8, 3> = [88, 84, 83];
  const buffer = bytes.from(data);
  const decoded = bytes.toUtf8(buffer);
  std.println(trimmed.length);
  std.println(prefix.length);
  if (decoded.ok) { std.println(decoded.text.length); }
}
`;

exports.unknown = `import * as strings from "strings";
fn show(input: string): void {
  const trimmed = strings.trim(input);
  std.println(trimmed.length);
}
fn main(): void { show(" XTS "); }
`;

exports.owned = (operation = "trim(input)") => `import * as strings from "strings";
fn clean(input: string): string {
  return strings.${operation};
}
fn main(): void {
  const text = clean("  ${"a".repeat(70)}  ");
  std.println(text.length);
}
`;
