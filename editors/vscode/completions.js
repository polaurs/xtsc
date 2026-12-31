"use strict";

function buildCompletionArguments(filePath, byteOffset, extraArgs = []) {
  return buildEditorQueryArguments("--complete", filePath, byteOffset, extraArgs);
}

function buildEditorQueryArguments(query, filePath, byteOffset, extraArgs) {
  return [query, String(byteOffset), "--json", filePath, ...standardLibraryArguments(extraArgs)];
}

// Match the driver operand boundaries. Link inputs, output names and
// program arguments must never become editor predicates.
function queryOptions(extraArgs = []) {
  const conditions = [];
  let standard;
  const operands = new Set(["-o", "--output", "--cc", "--runtime-dir", "--link", "--cache-dir",
    "--complete", "--definition", "-p", "--project", "--out-dir"]);
  for (let i = 0; Array.isArray(extraArgs) && i < extraArgs.length; i++) {
    const flag = extraArgs[i];
    if (flag === "--") break;
    if (flag === "--std") standard = extraArgs[++i];
    else if (flag === "--feature") {
      if (typeof extraArgs[i + 1] === "string") conditions.push(flag, extraArgs[++i]);
    } else if (["--release", "-O2", "-O0", "--no-gc", "--no-alloc"].includes(flag)) conditions.push(flag);
    else if (operands.has(flag)) i++;
  }
  return { standard, conditions };
}

function standardLibraryArguments(extraArgs) {
  const { standard, conditions } = queryOptions(extraArgs);
  return typeof standard === "string" ? ["--std", standard, ...conditions] : conditions;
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

// Try an import in the unsaved buffer only after ordinary completion found
// no members. The compiler still decides whether this is a namespace access.
function standardImportEdit(source, offset) {
  const root = /(?:^|[^\w$.])(bytes|collect|fs|http|json|jwt|math|net|os|path|prof|res|strings|task|time|window)[ \t]*\.[ \t]*(?:[A-Za-z_$][\w$]*)?$/
    .exec(source.slice(0, offset));
  if (!root) return undefined;
  const name = root[1];
  const receiver = root.index + root[0].indexOf(name);
  if (/\.\s*$/.test(source.slice(0, receiver))) return undefined;
  // Be conservative around explicit imports, including aliases and multiline lists.
  for (const match of source.matchAll(/\bimport\s+(\*[\s\S]*?|\{[^}]*\})\s*from\s*["']/g)) {
    if (match[1].split(/[^\w$]+/).includes(name)) return undefined;
  }
  if (new RegExp("\\b(?:fn|class|const|let|type|interface)\\s+" + name + "\\b").test(source)) return undefined;
  // Merge into a simple leading group. Leave comments and multiline lists intact.
  const group = /^\uFEFF?[ \t]*import[ \t]*\{[ \t]*([\w$]+(?:[ \t]*,[ \t]*[\w$]+)*)[ \t]*\}[ \t]*from[ \t]*["']std["']/.exec(source);
  if (group) {
    return { offset: group[0].search(/[ \t]*\}/), text: ", " + name, name };
  }
  const newline = source.includes("\r\n") ? "\r\n" : "\n";
  return { offset: source.startsWith("\uFEFF") ? 1 : 0, text: 'import { ' + name + ' } from "std";' + newline, name };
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

module.exports = { queryOptions, standardLibraryArguments, buildCompletionArguments, buildEditorQueryArguments, memberRange, parseCompletionItems, standardImportEdit };
