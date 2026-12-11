"use strict";

const path = require("node:path");

function parseDefinitionTargets(output) {
  const response = JSON.parse(output);
  if (
    response?.version !== 1 ||
    !Array.isArray(response.definitions) ||
    !response.definitions.every((target) =>
      target &&
      typeof target.path === "string" &&
      path.isAbsolute(target.path) &&
      Number.isSafeInteger(target.start) &&
      Number.isSafeInteger(target.end) &&
      target.start >= 0 &&
      target.end > target.start
    )
  ) {
    throw new Error("Invalid xtsc definition response");
  }
  return response.definitions;
}

function definitionRange(source, { start, end }) {
  const bytes = Buffer.from(source, "utf8");
  if (end > bytes.length || (bytes[start] & 0xc0) === 0x80 || (bytes[end] & 0xc0) === 0x80) {
    return undefined;
  }

  function positionAt(offset) {
    const lines = bytes.toString("utf8", 0, offset).split(/\r\n|\r|\n/);
    return { line: lines.length - 1, character: lines.at(-1).length };
  }

  return { start: positionAt(start), end: positionAt(end) };
}

module.exports = { definitionRange, parseDefinitionTargets };
