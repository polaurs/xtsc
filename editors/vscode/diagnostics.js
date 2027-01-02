"use strict";

const fs = require("node:fs");
const path = require("node:path");

class CheckJsonError extends Error {
  constructor(message) {
    super(message);
    this.name = "CheckJsonError";
  }
}

function parseCheckOutput(source) {
  if (typeof source !== "string") {
    throw new CheckJsonError("xtsc check output must be a string");
  }

  let value;
  try {
    value = JSON.parse(source);
  } catch (error) {
    throw new CheckJsonError(`Invalid JSON from xtsc: ${error.message}`);
  }

  if (!isRecord(value)) {
    throw new CheckJsonError("xtsc check output must be a JSON object");
  }
  if (value.version !== 1) {
    throw new CheckJsonError(`Unsupported xtsc check JSON version: ${String(value.version)}`);
  }
  if (typeof value.success !== "boolean") {
    throw new CheckJsonError("xtsc check JSON field `success` must be a boolean");
  }
  if (!Array.isArray(value.diagnostics)) {
    throw new CheckJsonError("xtsc check JSON field `diagnostics` must be an array");
  }
  if (!Array.isArray(value.hints)) {
    throw new CheckJsonError("xtsc check JSON field `hints` must be an array");
  }

  const diagnostics = value.diagnostics.map((diagnostic, index) =>
    parseDiagnostic(diagnostic, index),
  );
  const hints = value.hints.map((hint, index) => parseHint(hint, index));

  if (!value.success && diagnostics.length === 0) {
    throw new CheckJsonError(
      "xtsc reported an unsuccessful check without any diagnostics",
    );
  }

  return {
    version: value.version,
    success: value.success,
    diagnostics,
    hints,
    ...(value.inactive === undefined ? {} : { inactive: parseInactive(value.inactive) }),
  };
}

function parseInactive(ranges) {
  if (!Array.isArray(ranges)) throw new CheckJsonError("invalid inactive ranges");
  let previous = 0;
  return ranges.map((range) => {
    if (!Number.isSafeInteger(range?.start) || !Number.isSafeInteger(range?.end) ||
        range.start < previous || range.end < range.start) {
      throw new CheckJsonError("inactive byte ranges must be ordered and disjoint");
    }
    previous = range.end;
    return { start: range.start, end: range.end };
  });
}

// Compiler offsets count UTF-8 bytes. VS Code's positionAt expects UTF-16
// code units. Decode each interval once, retaining the original CRLF pairs.
function inactiveOffsets(source, ranges) {
  if (!ranges?.length) return [];
  const bytes = Buffer.from(source);
  let byte = 0;
  let offset = 0;
  const positions = [];
  for (const { start, end } of ranges) {
    if (end > bytes.length || (bytes[start] & 0xc0) === 0x80 || (bytes[end] & 0xc0) === 0x80) return [];
    offset += bytes.toString("utf8", byte, start).length;
    const from = offset;
    offset += bytes.toString("utf8", start, end).length;
    if (from < offset) positions.push({ start: from, end: offset });
    byte = end;
  }
  return positions;
}

function parseRelatedLocation(step, label) {
  if (!isRecord(step)) throw new CheckJsonError(`${label} must be an object`);
  const path = requireNonEmptyString(step.path, `${label} path`);
  const start = toZeroBasedPosition(step.line, step.column, label);
  const end = toZeroBasedPosition(step.endLine, step.endColumn, `${label} end`);
  if (comparePositions(end, start) < 0) throw new CheckJsonError(`${label} ends before it starts`);
  return { path, start, end };
}

function parseDiagnostic(value, index) {
  if (!isRecord(value)) {
    throw new CheckJsonError(`diagnostic ${index} must be an object`);
  }

  const diagnosticPath = requireNonEmptyString(
    value.path,
    `diagnostic ${index} path`,
  );
  const message = requireString(
    value.message,
    `diagnostic ${index} message`,
  );
  const start = toZeroBasedPosition(
    value.line,
    value.column,
    `diagnostic ${index}`,
  );
  const end = toZeroBasedPosition(
    value.endLine,
    value.endColumn,
    `diagnostic ${index} end`,
  );
  const severity = value.severity === undefined ? "error" : value.severity;
  if (severity !== "error" && severity !== "warning") {
    throw new CheckJsonError(
      `diagnostic ${index} severity must be "error" or "warning"`,
    );
  }
  const code = value.code === undefined
    ? undefined
    : requireNonEmptyString(value.code, `diagnostic ${index} code`);

  if (comparePositions(end, start) < 0) {
    throw new CheckJsonError(`diagnostic ${index} ends before it starts`);
  }

  const diagnostic = {
    path: diagnosticPath,
    message,
    severity,
    code,
    start,
    end,
  };
  if (value.callChain !== undefined) {
    if (!Array.isArray(value.callChain)) {
      throw new CheckJsonError(`diagnostic ${index} callChain must be an array`);
    }
    diagnostic.callChain = value.callChain.map((step, i) =>
      parseRelatedLocation(step, `diagnostic ${index} callChain[${i}]`));
  }
  if (code === "conflicting_c_extern" && value.previous !== undefined) {
    diagnostic.symbol = requireNonEmptyString(value.symbol, `diagnostic ${index} symbol`);
    diagnostic.previous = parseRelatedLocation(value.previous, `diagnostic ${index} previous`);
  }
  return diagnostic;
}

function parseHint(value, index) {
  if (!isRecord(value)) {
    throw new CheckJsonError(`hint ${index} must be an object`);
  }

  return {
    path: requireNonEmptyString(value.path, `hint ${index} path`),
    label: requireString(value.label, `hint ${index} label`),
    position: toZeroBasedPosition(
      value.line,
      value.column,
      `hint ${index}`,
    ),
  };
}

function toZeroBasedPosition(line, column, description) {
  if (!Number.isInteger(line) || line < 1) {
    throw new CheckJsonError(`${description} line must be a positive integer`);
  }
  if (!Number.isInteger(column) || column < 1) {
    throw new CheckJsonError(
      `${description} column must be a positive integer`,
    );
  }

  return {
    line: line - 1,
    character: column - 1,
  };
}

function comparePositions(left, right) {
  if (left.line !== right.line) {
    return left.line - right.line;
  }
  return left.character - right.character;
}

function expandWorkspaceFolder(value, workspaceFolder) {
  if (typeof value !== "string") {
    return "";
  }
  const expanded = value.split("${workspaceFolder}").join(workspaceFolder || "");
  return process.platform === "win32" && expanded !== value
    ? expanded.replaceAll("/", "\\")
    : expanded;
}

function resolveCompilerPath(compilerPath, workspaceFolder, options = {}) {
  const configured =
    typeof compilerPath === "string" && compilerPath.trim() !== ""
      ? compilerPath.trim()
      : "xtsc";
  const expanded = expandWorkspaceFolder(configured, workspaceFolder);

  if (expanded !== "xtsc") {
    return {
      command: expanded,
      source:
        expanded === configured ? "configured" : "workspace-configured",
    };
  }

  if (workspaceFolder) {
    const platform = options.platform || process.platform;
    const executableNames =
      platform === "win32" ? ["xtsc.exe", "xtsc"] : ["xtsc"];
    const checkExecutable =
      options.isExecutable ||
      ((candidate) => isExecutableFile(candidate, platform));

    // Match the terminal compiler, including when this checkout has a Rust build.
    const searchPath = options.searchPath ?? process.env.PATH ?? "";
    for (const directory of searchPath.split(platform === "win32" ? ";" : ":")) {
      if (!path.isAbsolute(directory)) continue;
      for (const executableName of executableNames) {
        const candidate = path.join(directory, executableName);
        if (checkExecutable(candidate)) return { command: candidate, source: "path" };
      }
    }

    for (const profile of ["release", "debug"]) {
      for (const executableName of executableNames) {
        const candidate = path.join(
          workspaceFolder,
          "target",
          profile,
          executableName,
        );
        if (!checkExecutable(candidate)) {
          continue;
        }
        return {
          command: candidate,
          source: `workspace-${profile}`,
        };
      }
    }
  }

  return {
    command: "xtsc",
    source: "path",
  };
}

function isExecutableFile(filePath, platform) {
  try {
    fs.accessSync(
      filePath,
      platform === "win32" ? fs.constants.F_OK : fs.constants.X_OK,
    );
    return fs.statSync(filePath).isFile();
  } catch {
    return false;
  }
}

function buildCheckArguments(filePath, extraArgs = []) {
  return ["--check", "--json", filePath, ...normalizeExtraArgs(extraArgs)];
}

function buildLintArguments(filePath) {
  return ["lint", "--json", filePath];
}

function buildFormatArguments() {
  return ["fmt", "--stdin"];
}

function buildBuildArguments(filePath, extraArgs = []) {
  return [filePath, ...normalizeExtraArgs(extraArgs)];
}

function normalizeExtraArgs(extraArgs) {
  if (!Array.isArray(extraArgs)) {
    return [];
  }
  return extraArgs.filter((argument) => typeof argument === "string");
}

function resolveCheckPath(filePath, workspaceFolder, options = {}) {
  if (typeof filePath !== "string" || filePath.length === 0) {
    throw new TypeError("file path must be a non-empty string");
  }

  const absolutePath = path.normalize(
    path.isAbsolute(filePath)
      ? filePath
      : path.resolve(workspaceFolder || process.cwd(), filePath),
  );
  const realpathSync =
    options.realpathSync ||
    (fs.realpathSync.native
      ? fs.realpathSync.native.bind(fs.realpathSync)
      : fs.realpathSync);

  try {
    return path.normalize(realpathSync(absolutePath));
  } catch {
    return absolutePath;
  }
}

function pathsEqual(left, right, platform = process.platform) {
  const normalizedLeft = path.normalize(left);
  const normalizedRight = path.normalize(right);

  if (platform === "win32") {
    return normalizedLeft.toLowerCase() === normalizedRight.toLowerCase();
  }

  return normalizedLeft === normalizedRight;
}

function selectHintsForDocument(options) {
  if (!options.inlayHintsEnabled) {
    return [];
  }
  if (options.documentVersion !== options.checkedVersion) {
    return [];
  }
  if (!Array.isArray(options.hints)) {
    return [];
  }

  const documentPath = resolveCheckPath(
    options.documentPath,
    options.workspaceFolder,
  );

  return options.hints.filter((hint) => {
    const hintPath = resolveCheckPath(hint.path, options.workspaceFolder);
    if (!pathsEqual(hintPath, documentPath, options.platform)) {
      return false;
    }
    return !options.range || positionIsInRange(hint.position, options.range);
  });
}

function positionIsInRange(position, range) {
  const afterStart =
    position.line > range.start.line ||
    (position.line === range.start.line &&
      position.character >= range.start.character);
  const beforeEnd =
    position.line < range.end.line ||
    (position.line === range.end.line &&
      position.character <= range.end.character);

  return afterStart && beforeEnd;
}

function formatCommand(command, args) {
  return [command, ...args].map(formatArgument).join(" ");
}

function formatArgument(argument) {
  if (/^[A-Za-z0-9_./:=+@%,-]+$/.test(argument) ||
      (process.platform === "win32" && /^[A-Za-z0-9_.\\/:=+@%,-]+$/.test(argument))) {
    return argument;
  }
  return JSON.stringify(argument);
}

function isRecord(value) {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function requireString(value, description) {
  if (typeof value !== "string") {
    throw new CheckJsonError(`${description} must be a string`);
  }
  return value;
}

function requireNonEmptyString(value, description) {
  const text = requireString(value, description);
  if (text.length === 0) {
    throw new CheckJsonError(`${description} must not be empty`);
  }
  return text;
}

module.exports = {
  CheckJsonError,
  buildBuildArguments,
  buildCheckArguments,
  buildFormatArguments,
  buildLintArguments,
  expandWorkspaceFolder,
  formatCommand,
  inactiveOffsets,
  parseCheckOutput,
  pathsEqual,
  resolveCheckPath,
  resolveCompilerPath,
  selectHintsForDocument,
};
