"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");

const {
  CheckJsonError,
  buildBuildArguments,
  buildCheckArguments,
  buildFormatArguments,
  buildLintArguments,
  expandWorkspaceFolder,
  formatCommand,
  parseCheckOutput,
  pathsEqual,
  resolveCheckPath,
  resolveCompilerPath,
  selectHintsForDocument,
} = require("../diagnostics");

const workspaceFolder = path.resolve("/tmp/static-ts-workspace");
const documentPath = path.join(workspaceFolder, "main.xts");

test("native conflicts carry a checked, zero-based location for the first declaration", () => {
  const issue = {
    code: "conflicting_c_extern", message: "conflicting prototypes", path: "other.xts",
    line: 3, column: 20, endLine: 3, endColumn: 25,
  };
  const previous = { path: "original.xts", line: 2, column: 4, endLine: 2, endColumn: 30 };
  const parse = details => parseCheckOutput(JSON.stringify({
    version: 1, success: false, hints: [], diagnostics: [{ ...issue, ...details }],
  })).diagnostics[0];
  assert.equal(parse({}).previous, undefined);
  const parsed = parse({ previous, symbol: "native_get" });
  assert.equal(parsed.symbol, "native_get");
  assert.deepEqual(parsed.previous, {
    path: "original.xts", start: { line: 1, character: 3 }, end: { line: 1, character: 29 },
  });
  for (const invalid of [null, { ...previous, path: "" }, { ...previous, endColumn: 2 }]) {
    assert.throws(() => parse({ previous: invalid, symbol: "native_get" }), CheckJsonError);
  }
  assert.throws(() => parse({ previous }), CheckJsonError);
});

test("parses check JSON and converts positions to zero-based values", () => {
  const parsed = parseCheckOutput(
    JSON.stringify({
      version: 1,
      success: false,
      diagnostics: [
        {
          path: documentPath,
          line: 2,
          column: 3,
          endLine: 2,
          endColumn: 8,
          message: "type mismatch",
        },
      ],
      hints: [
        {
          path: documentPath,
          line: 4,
          column: 12,
          label: ": u32",
        },
      ],
    }),
  );

  assert.equal(parsed.success, false);
  assert.deepEqual(parsed.diagnostics, [
    {
      path: documentPath,
      message: "type mismatch",
      severity: "error",
      code: undefined,
      start: { line: 1, character: 2 },
      end: { line: 1, character: 7 },
    },
  ]);
  assert.deepEqual(parsed.hints, [
    {
      path: documentPath,
      label: ": u32",
      position: { line: 3, character: 11 },
    },
  ]);
});

test("rejects malformed and invalid check JSON", () => {
  assert.throws(
    () => parseCheckOutput("not json"),
    (error) =>
      error instanceof CheckJsonError &&
      /Invalid JSON/.test(error.message),
  );

  assert.throws(
    () =>
      parseCheckOutput(
        JSON.stringify({
          version: 1,
          success: false,
          diagnostics: [],
          hints: [],
        }),
      ),
    /without any diagnostics/,
  );

  assert.throws(
    () =>
      parseCheckOutput(
        JSON.stringify({
          version: 1,
          success: false,
          diagnostics: [
            {
              path: documentPath,
              line: 0,
              column: 1,
              endLine: 1,
              endColumn: 2,
              message: "bad position",
            },
          ],
          hints: [],
        }),
      ),
    /line must be a positive integer/,
  );
});

test("uses the workspace compiler when xtsc is absent from PATH", () => {
  const release = path.join(
    workspaceFolder,
    "target",
    "release",
    "xtsc",
  );
  const debug = path.join(
    workspaceFolder,
    "target",
    "debug",
    "xtsc",
  );

  assert.deepEqual(
    resolveCompilerPath("xtsc", workspaceFolder, {
      platform: "linux",
      isExecutable: (candidate) => candidate === release,
    }),
    {
      command: release,
      source: "workspace-release",
    },
  );

  assert.deepEqual(
    resolveCompilerPath("xtsc", workspaceFolder, {
      platform: "linux",
      isExecutable: (candidate) => candidate === debug,
    }),
    {
      command: debug,
      source: "workspace-debug",
    },
  );

  assert.deepEqual(
    resolveCompilerPath("xtsc", workspaceFolder, {
      platform: "linux",
      isExecutable: () => false,
    }),
    {
      command: "xtsc",
      source: "path",
    },
  );
});

test("prefers the release workspace compiler regardless of build time", () => {
  const release = path.join(
    workspaceFolder,
    "target",
    "release",
    "xtsc",
  );
  const debug = path.join(
    workspaceFolder,
    "target",
    "debug",
    "xtsc",
  );
  assert.deepEqual(
    resolveCompilerPath("xtsc", workspaceFolder, {
      platform: "linux",
      isExecutable: (candidate) =>
        candidate === release || candidate === debug,
    }),
    {
      command: release,
      source: "workspace-release",
    },
  );
});

test("selects the installed command ahead of a Rust workspace build", () => {
  const bin = path.join(workspaceFolder, "installed", "bin");
  assert.deepEqual(resolveCompilerPath("xtsc", workspaceFolder, {
    searchPath: bin, isExecutable: () => true,
  }), { command: path.join(bin, process.platform === "win32" ? "xtsc.exe" : "xtsc"), source: "path" });
});

test("expands workspaceFolder in a configured compiler path", () => {
  const configured = "${workspaceFolder}/bin/xtsc";

  assert.equal(
    expandWorkspaceFolder(configured, workspaceFolder),
    path.join(workspaceFolder, "bin/xtsc"),
  );
  assert.deepEqual(
    resolveCompilerPath(configured, workspaceFolder, {
      platform: "linux",
      isExecutable: () => false,
    }),
    {
      command: path.join(workspaceFolder, "bin/xtsc"),
      source: "workspace-configured",
    },
  );
});

test("builds compiler arguments in the required order", () => {
  const extraArgs = ["--release", "--no-cache"];

  assert.deepEqual(buildCheckArguments(documentPath, extraArgs), [
    "--check",
    "--json",
    documentPath,
    "--release",
    "--no-cache",
  ]);
  assert.deepEqual(buildBuildArguments(documentPath, extraArgs), [
    documentPath,
    "--release",
    "--no-cache",
  ]);
  assert.deepEqual(buildLintArguments(documentPath), [
    "lint",
    "--json",
    documentPath,
  ]);
  assert.deepEqual(buildFormatArguments(), ["fmt", "--stdin"]);
  assert.equal(
    formatCommand("/tmp/xtsc", buildCheckArguments(documentPath, [])),
    `/tmp/xtsc --check --json ${documentPath}`,
  );
});

test("preserves lint severity and code in check JSON", () => {
  const parsed = parseCheckOutput(
    JSON.stringify({
      version: 1,
      success: false,
      diagnostics: [
        {
          path: documentPath,
          line: 1,
          column: 1,
          endLine: 1,
          endColumn: 9,
          severity: "warning",
          code: "lint/indentation",
          message: "use two spaces",
        },
      ],
      hints: [],
    }),
  );

  assert.equal(parsed.diagnostics[0].severity, "warning");
  assert.equal(parsed.diagnostics[0].code, "lint/indentation");
});

test("preserves exhaustive switch diagnostic codes", () => {
  const codes = [
    "unknown_union_tag",
    "invalid_switch_selector",
    "invalid_switch_case",
    "duplicate_switch_case",
    "non_exhaustive_switch",
    "unreachable_switch_default",
    "invalid_switch_default",
  ];
  const parsed = parseCheckOutput(
    JSON.stringify({
      version: 1,
      success: false,
      diagnostics: codes.map((code, index) => ({
        path: documentPath,
        line: index + 1,
        column: 1,
        endLine: index + 1,
        endColumn: 2,
        code,
        message: code,
      })),
      hints: [],
    }),
  );

  assert.deepEqual(
    parsed.diagnostics.map((diagnostic) => diagnostic.code),
    codes,
  );
});

test("rejects unknown diagnostic severities", () => {
  assert.throws(
    () =>
      parseCheckOutput(
        JSON.stringify({
          version: 1,
          success: false,
          diagnostics: [
            {
              path: documentPath,
              line: 1,
              column: 1,
              endLine: 1,
              endColumn: 2,
              severity: "fatal",
              message: "bad severity",
            },
          ],
          hints: [],
        }),
      ),
    /severity must be/,
  );
});

test("resolves diagnostic paths relative to the workspace", () => {
  assert.equal(
    resolveCheckPath("src/main.xts", workspaceFolder),
    path.join(workspaceFolder, "src", "main.xts"),
  );
  assert.equal(
    resolveCheckPath(documentPath, workspaceFolder),
    documentPath,
  );
  assert.equal(pathsEqual(documentPath, documentPath), true);
  assert.equal(pathsEqual(documentPath, `${documentPath}.other`), false);
});

test("canonicalizes symlinked paths for hints and diagnostics", (t) => {
  const root = fs.mkdtempSync(
    path.join(os.tmpdir(), "static-ts-symlink-test-"),
  );
  const realWorkspace = path.join(root, "real-workspace");
  const linkedWorkspace = path.join(root, "linked-workspace");
  fs.mkdirSync(realWorkspace);
  t.after(() => {
    fs.rmSync(root, { recursive: true, force: true });
  });

  try {
    fs.symlinkSync(
      realWorkspace,
      linkedWorkspace,
      process.platform === "win32" ? "junction" : "dir",
    );
  } catch (error) {
    if (["EACCES", "EPERM", "ENOTSUP"].includes(error.code)) {
      t.skip(`symlinks unavailable: ${error.code}`);
      return;
    }
    throw error;
  }

  const realFile = path.join(realWorkspace, "main.xts");
  const linkedFile = path.join(linkedWorkspace, "main.xts");
  fs.writeFileSync(realFile, "fn main(): i32 { return 0; }\n");

  const canonicalPath = fs.realpathSync.native(linkedFile);
  assert.equal(
    resolveCheckPath(linkedFile, linkedWorkspace),
    canonicalPath,
  );

  const hints = [
    {
      path: canonicalPath,
      label: ": u32",
      position: { line: 0, character: 10 },
    },
  ];
  assert.deepEqual(
    selectHintsForDocument({
      hints,
      documentPath: linkedFile,
      workspaceFolder: linkedWorkspace,
      documentVersion: 1,
      checkedVersion: 1,
      inlayHintsEnabled: true,
    }),
    hints,
  );
});

test("selects current-version inlay hints for the requested document", () => {
  const hints = [
    {
      path: documentPath,
      label: ": u32",
      position: { line: 1, character: 8 },
    },
    {
      path: "src/other.xts",
      label: ": string",
      position: { line: 1, character: 8 },
    },
  ];

  assert.deepEqual(
    selectHintsForDocument({
      hints,
      documentPath,
      workspaceFolder,
      documentVersion: 7,
      checkedVersion: 7,
      inlayHintsEnabled: true,
      range: {
        start: { line: 0, character: 0 },
        end: { line: 3, character: 0 },
      },
    }),
    [hints[0]],
  );

  assert.deepEqual(
    selectHintsForDocument({
      hints,
      documentPath,
      workspaceFolder,
      documentVersion: 8,
      checkedVersion: 7,
      inlayHintsEnabled: true,
    }),
    [],
  );
  assert.deepEqual(
    selectHintsForDocument({
      hints,
      documentPath,
      workspaceFolder,
      documentVersion: 7,
      checkedVersion: 7,
      inlayHintsEnabled: false,
    }),
    [],
  );
});
