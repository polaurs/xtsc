"use strict";

function buildCompletionArguments(filePath, byteOffset, extraArgs = []) {
  return buildEditorQueryArguments("--complete", filePath, byteOffset, extraArgs);
}

function buildEditorQueryArguments(query, filePath, byteOffset, extraArgs) {
  const args = [query, String(byteOffset), "--json", filePath];
  if (Array.isArray(extraArgs)) {
    const stdIndex = extraArgs.lastIndexOf("--std");
    if (stdIndex >= 0 && typeof extraArgs[stdIndex + 1] === "string") {
      args.push("--std", extraArgs[stdIndex + 1]);
    }
  }
  return args;
}

function memberRange(line, character) {
  const before = line.slice(0, character);
  const match = /\.[ \t]*([A-Za-z_$][A-Za-z0-9_$]*)?$/.exec(before);
  if (!match) {
    return undefined;
  }
  const tail = /^[A-Za-z0-9_$]*/.exec(line.slice(character))[0];
  return {
    start: character - (match[1]?.length ?? 0),
    end: character + tail.length,
  };
}

function parseCompletionItems(output) {
  const response = JSON.parse(output);
  if (
    response?.version !== 1 ||
    !Array.isArray(response.items) ||
    !response.items.every((item) =>
      item &&
      typeof item.name === "string" &&
      (item.documentation === undefined || typeof item.documentation === "string") &&
      /^[A-Za-z_$][A-Za-z0-9_$]*$/.test(item.name) &&
      Array.isArray(item.signatures) &&
      item.signatures.length > 0 &&
      item.signatures.every((signature) => typeof signature === "string")
    )
  ) {
    throw new Error("Invalid xtsc completion response");
  }
  return response.items;
}

module.exports = { buildCompletionArguments, buildEditorQueryArguments, memberRange, parseCompletionItems };
