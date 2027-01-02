"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const Module = require("node:module");
const childProcess = require("node:child_process");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");

const UNSAVED_FORMAT = "fn fromBuffer(): i32 { return 1; }\n";

function disposable() {
  return { dispose() {} };
}

class Position {
  constructor(line, character) {
    this.line = line;
    this.character = character;
  }

  isEqual(other) {
    return this.line === other.line && this.character === other.character;
  }
}

class Range {
  constructor(start, end) {
    if (start instanceof Position) {
      this.start = start;
      this.end = end;
      return;
    }
    this.start = new Position(start, arguments[1]);
    this.end = new Position(arguments[2], arguments[3]);
  }
}

class TextEdit {
  constructor(range, newText) {
    this.range = range;
    this.newText = newText;
  }
}

class Location {
  constructor(uri, range) {
    this.uri = uri;
    this.range = range;
  }
}

class Uri {
  constructor(scheme, fsPath) {
    this.scheme = scheme;
    this.fsPath = fsPath;
  }

  static file(filePath) {
    return new Uri("file", path.resolve(filePath));
  }

  toString() {
    return `${this.scheme}://${this.fsPath}`;
  }
}

class Diagnostic {
  constructor(range, message, severity) {
    this.range = range;
    this.message = message;
    this.severity = severity;
  }
}

class DiagnosticCollection {
  constructor(name) {
    this.name = name;
    this.entries = new Map();
  }

  get(uri) {
    return this.entries.get(uri.toString())?.diagnostics;
  }

  set(uri, diagnostics) {
    this.entries.set(uri.toString(), { uri, diagnostics });
  }

  delete(uri) {
    this.entries.delete(uri.toString());
  }

  dispose() {}
}

class EventEmitter {
  constructor() {
    this.listeners = [];
    this.event = (listener) => {
      this.listeners.push(listener);
      return disposable();
    };
  }

  fire(value) {
    for (const listener of this.listeners) {
      listener(value);
    }
  }

  dispose() {
    this.listeners.length = 0;
  }
}

class Document {
  constructor(filePath, text, version) {
    this.uri = Uri.file(filePath);
    this.languageId = "static-ts";
    this.text = text;
    this.version = version;
    this.isDirty = false;
  }

  getText() {
    return this.text;
  }

  positionAt(offset) {
    const prefix = this.text.slice(0, offset);
    const lines = prefix.split("\n");
    return new Position(
      lines.length - 1,
      lines[lines.length - 1].length,
    );
  }

  offsetAt(position) {
    const lines = this.text.split("\n");
    return lines.slice(0, position.line).reduce((offset, line) => offset + line.length + 1, position.character);
  }

  lineAt(line) {
    const text = this.text.split("\n")[line] || "";
    return {
      text,
      range: new Range(line, 0, line, text.length),
    };
  }
}

function cancellationToken() {
  const emitter = new EventEmitter();
  return {
    isCancellationRequested: false,
    onCancellationRequested(listener) {
      return emitter.event(listener);
    },
  };
}

async function waitFor(predicate, timeout = 3000) {
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    if (predicate()) {
      return true;
    }
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
  return predicate();
}

test(
  "extension lifecycle discards stale results and reports protocol failures",
  async (t) => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "xtsc-vscode-lifecycle-"));
    let extension;
    t.after(async () => {
      extension?.deactivate();
      await fs.promises.rm(root, { recursive: true, force: true, maxRetries: 5 });
    });

    const fakeCompiler = path.join(root, "fake-xtsc.js");
    fs.writeFileSync(
      fakeCompiler,
      `"use strict";
const fs = require("node:fs");
const mode = process.argv[2];
const args = process.argv.slice(3);

function diagnostic(message, severity = "warning", code = "lint/probe") {
  return {
    version: 1,
    success: false,
    diagnostics: [{
      path: args[args.length - 1],
      line: 2,
      column: 1,
      endLine: 2,
      endColumn: 2,
      message,
      severity,
      code,
    }],
    hints: [],
  };
}

if (mode === "definition") {
  let input = "";
  process.stdin.setEncoding("utf8");
  process.stdin.on("data", (chunk) => { input += chunk; });
  process.stdin.on("end", () => {
    fs.writeFileSync(process.env.XTSC_STDIN_LOG, JSON.stringify({ args, input }));
    process.stdout.write(process.env.XTSC_DEFINITION_RESPONSE);
  });
} else if (mode === "format" || mode === "format-slow") {
  let input = "";
  process.stdin.setEncoding("utf8");
  process.stdin.on("data", (chunk) => { input += chunk; });
  process.stdin.on("end", () => {
    fs.writeFileSync(process.env.XTSC_STDIN_LOG, input);
    const output = "// formatted\\n" + input;
    if (mode === "format-slow") {
      setTimeout(() => process.stdout.write(output), 100);
    } else {
      process.stdout.write(output);
    }
  });
} else if (mode === "lint-slow" || mode === "check-slow") {
  setTimeout(() => {
    const message = mode === "lint-slow" ? "stale-lint" : "stale-check";
    process.stdout.write(JSON.stringify(diagnostic(message, "warning", "probe/stale")));
    process.exitCode = 1;
  }, 100);
} else if (mode === "duplicate-parse") {
  const lint = args.includes("lint");
  const out = diagnostic("expected a binary digit", "error", lint ? "parse" : "lex_error");
  if (lint) {
    out.diagnostics[0].endColumn = 1;
    out.diagnostics.push(diagnostic("other warning").diagnostics[0]);
  }
  process.stdout.write(JSON.stringify(out));
  process.exitCode = 1;
} else if (mode === "lint-invalid") {
  process.stdout.write("not-json\\n");
  process.stderr.write("bad lint output\\n");
  process.exitCode = 1;
} else if (mode === "lint-success") {
  process.stdout.write(JSON.stringify({
    version: 1,
    success: true,
    diagnostics: [],
    hints: [],
  }));
} else if (mode === "check-success") {
  process.stdout.write(JSON.stringify({
    version: 1,
    success: true,
    diagnostics: [],
    hints: [],
  }));
} else if (mode === "server") {
  process.stdout.write("XTS-CHECK-SERVER 2\\n");
  let pending = "";
  process.stdin.setEncoding("utf8");
  process.stdin.on("data", (chunk) => {
    pending += chunk;
    while (true) {
      const newline = pending.indexOf("\\n");
      if (newline < 0) break;
      const header = pending.slice(0, newline);
      pending = pending.slice(newline + 1);
      const [requestMode, id, encoded] = header.split(" ");
      if (!requestMode || !id || !encoded) continue;
      const payload = JSON.stringify({
        version: 1,
        success: true,
        diagnostics: [],
        hints: [],
      });
      process.stdout.write(id + " " + Buffer.byteLength(payload) + "\\n");
      process.stdout.write(payload + "\\n");
    }
  });
} else {
  process.stderr.write("unknown mode: " + mode + "\\n");
  process.exitCode = 2;
}
`,
    );

    const commands = new Map();
    function compiler(mode) {
      const filePath = path.join(root, `xtsc-${mode}`);
      fs.writeFileSync(filePath, mode);
      commands.set(filePath, mode);
      return filePath;
    }

    const compilers = {
      definition: compiler("definition"),
      definitionOld: compiler("definition-old"),
      format: compiler("format"),
      formatSlow: compiler("format-slow"),
      lintSlow: compiler("lint-slow"),
      lintInvalid: compiler("lint-invalid"),
      duplicateParse: compiler("duplicate-parse"),
      checkSlow: compiler("check-slow"),
      checkSuccess: compiler("check-success"),
      server: compiler("server"),
    };
    const stdinLog = path.join(root, "stdin.txt");
    process.env.XTSC_STDIN_LOG = stdinLog;

    const settings = {
      compilerPath: compilers.format,
      checkOnSave: false,
      lintOnSave: false,
      checkServer: false,
      inlayHints: true,
      extraArgs: [],
    };
    const collections = [];
    const outputLines = [];
    let formattingProvider;
    let definitionProvider;
    let saveListener;

    const outputChannel = {
      appendLine(value) {
        outputLines.push(value);
      },
      show() {},
      dispose() {},
    };
    const workspaceFolder = {
      uri: Uri.file(root),
    };
    const vscode = {
      Position,
      Range,
      TextEdit,
      Location,
      Uri,
      Diagnostic,
      DiagnosticSeverity: {
        Error: 0,
        Warning: 1,
      },
      EventEmitter,
      InlayHint: class {},
      InlayHintKind: { Type: 1 },
      CompletionItem: class {},
      CompletionItemKind: { Function: 1 },
      MarkdownString: class {
        appendCodeblock() {
          return this;
        }
      },
      Task: class {},
      TaskScope: { Global: 1 },
      TaskRevealKind: { Always: 1 },
      TaskPanelKind: { Dedicated: 1 },
      ProcessExecution: class {},
      languages: {
        createDiagnosticCollection(name) {
          const collection = new DiagnosticCollection(name);
          collections.push(collection);
          return collection;
        },
        registerInlayHintsProvider() {
          return disposable();
        },
        registerCompletionItemProvider() {
          return disposable();
        },
        registerDefinitionProvider(selector, provider) {
          assert.deepEqual(selector, { language: "static-ts", scheme: "file" });
          definitionProvider = provider;
          return disposable();
        },
        registerDocumentFormattingEditProvider(_selector, provider) {
          formattingProvider = provider;
          return disposable();
        },
      },
      commands: {
        registerCommand() {
          return disposable();
        },
        executeCommand() {},
      },
      window: {
        activeTextEditor: undefined,
        visibleTextEditors: [],
        createTextEditorDecorationType() { return disposable(); },
        onDidChangeVisibleTextEditors() { return disposable(); },
        createOutputChannel() {
          return outputChannel;
        },
        showErrorMessage() {},
        showWarningMessage() {},
      },
      workspace: {
        textDocuments: [],
        onDidChangeTextDocument() { return disposable(); },
        onDidOpenTextDocument() {
          return disposable();
        },
        onDidSaveTextDocument(listener) {
          saveListener = listener;
          return disposable();
        },
        onDidCloseTextDocument() {
          return disposable();
        },
        onDidChangeConfiguration() {
          return disposable();
        },
        getWorkspaceFolder() {
          return workspaceFolder;
        },
        getConfiguration() {
          return {
            get(name, fallback) {
              return Object.hasOwn(settings, name)
                ? settings[name]
                : fallback;
            },
          };
        },
      },
      tasks: {
        executeTask() {
          return undefined;
        },
      },
    };

    const originalLoad = Module._load;
    Module._load = function load(request, parent, isMain) {
      if (request === "vscode") {
        return vscode;
      }
      if (request === "node:child_process") {
        return {
          ...childProcess,
          spawn(command, args, options) {
            if (!commands.has(command)) return childProcess.spawn(command, args, options);
            return childProcess.spawn(process.execPath, [fakeCompiler, commands.get(command), ...args], options);
          },
        };
      }
      return originalLoad.call(this, request, parent, isMain);
    };

    try {
      extension = require("../extension");
      extension.activate({ subscriptions: [] });
    } finally {
      Module._load = originalLoad;
    }

    assert.ok(formattingProvider);
    assert.ok(saveListener);
    assert.ok(definitionProvider);

    await t.test("definition navigation uses the editor buffer and UTF-8 ranges", async (definitionTest) => {
      const source = "/* 中😀 */ fn target(): void {}\nfn main(): void { /* 中文 */ target(); }\n";
      const entry = new Document(path.join(root, "entry.xts"), source, 5);
      entry.isDirty = true;
      fs.writeFileSync(entry.uri.fsPath, "fn main(): void {}\n");
      const name = source.indexOf("target");
      const offset = source.lastIndexOf("target") + 2;
      const cursor = entry.positionAt(offset);
      const makeTarget = (filePath, prefix, symbol) => {
        const start = Buffer.byteLength(prefix);
        return { path: filePath, start, end: start + Buffer.byteLength(symbol) };
      };
      const response = (definitions) => {
        process.env.XTSC_DEFINITION_RESPONSE = JSON.stringify({ version: 1, definitions });
      };
      definitionTest.after(() => {
        delete process.env.XTSC_DEFINITION_RESPONSE;
        vscode.workspace.textDocuments = [];
        settings.compilerPath = compilers.format;
        settings.features = [];
        settings.extraArgs = [];
      });

      settings.compilerPath = compilers.definition;
      settings.features = ["trace", "gpu"];
      settings.extraArgs = ["--release", "--std", "standard library/std.xts"];
      response([makeTarget(fs.realpathSync(entry.uri.fsPath), source.slice(0, name), "target")]);
      const local = await definitionProvider.provideDefinition(entry, cursor, cancellationToken());
      assert.deepEqual(local, [new Location(entry.uri, new Range(0, name, 0, name + 6))]);
      assert.deepEqual(JSON.parse(fs.readFileSync(stdinLog, "utf8")), {
        input: source,
        args: ["--definition", String(Buffer.byteLength(source.slice(0, offset))), "--json", entry.uri.fsPath,
          "--std", "standard library/std.xts", "--feature", "trace", "--feature", "gpu", "--release"],
      });

      const targetPath = path.join(root, "dependency.xts");
      const dependencyText = "// dependency\r\n/* 😀 */ export fn target(): void {}\n";
      const dependency = new Document(targetPath, dependencyText.replace(/\r\n/g, "\n"), 4);
      fs.writeFileSync(targetPath, dependencyText);
      vscode.workspace.textDocuments = [entry, dependency];
      const prefix = dependencyText.slice(0, dependencyText.indexOf("target"));
      response([makeTarget(targetPath, prefix, "target")]);
      const imported = await definitionProvider.provideDefinition(entry, cursor, cancellationToken());
      assert.deepEqual(imported, [new Location(dependency.uri, new Range(1, 19, 1, 25))]);
      dependency.text = "\n" + dependency.getText();
      assert.deepEqual(await definitionProvider.provideDefinition(entry, cursor, cancellationToken()), []);

      response([]);
      assert.deepEqual(await definitionProvider.provideDefinition(entry, entry.positionAt(0), cancellationToken()), []);
      response([makeTarget(entry.uri.fsPath, source.slice(0, name), "target")]);
      const stale = definitionProvider.provideDefinition(entry, cursor, cancellationToken());
      entry.version++;
      assert.equal(await stale, undefined);

      settings.compilerPath = compilers.definitionOld;
      const logCount = outputLines.length;
      assert.equal(await definitionProvider.provideDefinition(entry, cursor, cancellationToken()), undefined);
      assert.equal(outputLines.length, logCount);
    });

    const formatDocument = new Document(
      path.join(root, "unsaved.xts"),
      UNSAVED_FORMAT,
      10,
    );
    const edits = await formattingProvider.provideDocumentFormattingEdits(
      formatDocument,
      {},
      cancellationToken(),
    );
    assert.equal(fs.readFileSync(stdinLog, "utf8"), UNSAVED_FORMAT);
    assert.equal(edits.length, 1);
    assert.equal(edits[0].newText, `// formatted\n${UNSAVED_FORMAT}`);

    settings.compilerPath = compilers.formatSlow;
    const formatRace = new Document(
      path.join(root, "format-race.xts"),
      UNSAVED_FORMAT,
      11,
    );
    const pendingFormat = formattingProvider.provideDocumentFormattingEdits(
      formatRace,
      {},
      cancellationToken(),
    );
    await new Promise((resolve) => setTimeout(resolve, 20));
    formatRace.text = "fn changed(): i32 { return 2; }\n";
    formatRace.version = 12;
    assert.deepEqual(await pendingFormat, []);

    const diagnostics = collections.find(
      (collection) => collection.name === "xtsc",
    );
    const lintDiagnostics = collections.find(
      (collection) => collection.name === "xtsc-lint",
    );
    assert.ok(diagnostics);
    assert.ok(lintDiagnostics);

    settings.compilerPath = compilers.duplicateParse;
    for (const first of ["lint", "check"]) {
      const doc = new Document(path.join(root, first + "-first.xts"), "fn main() {\n 0b02;\n}\n", 1);
      vscode.workspace.textDocuments = [doc];
      for (const kind of [first, first === "lint" ? "check" : "lint"]) {
        settings.checkOnSave = kind === "check";
        settings.lintOnSave = kind === "lint";
        saveListener(doc);
        const target = settings.checkOnSave ? diagnostics : lintDiagnostics;
        assert.ok(await waitFor(() => target.get(doc.uri)));
        if (kind === first && first === "lint") {
          assert.deepEqual(target.get(doc.uri).map(d => d.code), ["parse", "lint/probe"]);
        }
      }
      assert.deepEqual(diagnostics.get(doc.uri).map(d => d.code), ["lex_error"]);
      assert.deepEqual(lintDiagnostics.get(doc.uri).map(d => d.code), ["lint/probe"]);
    }
    settings.checkOnSave = false;
    settings.compilerPath = compilers.lintSlow;
    settings.lintOnSave = true;
    const staleLint = new Document(
      path.join(root, "stale-lint.xts"),
      "fn saved(): i32 { return 1; }\n",
      20,
    );
    vscode.workspace.textDocuments = [staleLint];
    saveListener(staleLint);
    await new Promise((resolve) => setTimeout(resolve, 20));
    staleLint.text = "fn edited(): i32 { return 2; }\n";
    staleLint.version = 21;
    staleLint.isDirty = true;
    await waitFor(() =>
      outputLines.some((line) => line.includes("ignored stale result")),
    );
    assert.equal(
      lintDiagnostics.entries.has(staleLint.uri.toString()),
      false,
    );

    settings.lintOnSave = false;
    settings.checkOnSave = true;
    settings.compilerPath = compilers.checkSlow;
    const staleCheck = new Document(
      path.join(root, "stale-check.xts"),
      "fn saved(): i32 { return 1; }\n",
      30,
    );
    vscode.workspace.textDocuments = [staleCheck];
    saveListener(staleCheck);
    await new Promise((resolve) => setTimeout(resolve, 20));
    staleCheck.text = "fn edited(): i32 { return 2; }\n";
    staleCheck.version = 31;
    staleCheck.isDirty = true;
    await waitFor(() =>
      outputLines.filter((line) =>
        line.includes("ignored stale result"),
      ).length >= 2,
    );
    assert.equal(
      diagnostics.entries.has(staleCheck.uri.toString()),
      false,
    );

    settings.checkOnSave = true;
    settings.lintOnSave = false;
    settings.compilerPath = compilers.checkSuccess;
    const successfulCheck = new Document(
      path.join(root, "successful-check.xts"),
      "fn saved(): i32 { return 1; }\n",
      32,
    );
    vscode.workspace.textDocuments = [successfulCheck];
    saveListener(successfulCheck);
    assert.ok(
      await waitFor(() =>
        outputLines.some((line) =>
          /^\[check:save\] \d+ ms; 0 diagnostic\(s\), 0 hint\(s\); compiler: configured$/.test(
            line,
          ),
        ),
      ),
    );
    assert.equal(
      outputLines.some((line) => line.includes('"diagnostics"')),
      false,
    );

    settings.compilerPath = compilers.server;
    settings.checkOnSave = true;
    settings.checkServer = true;
    const serverCheck = new Document(
      path.join(root, "server-check.xts"),
      "fn saved(): i32 { return 1; }\n",
      33,
    );
    vscode.workspace.textDocuments = [serverCheck];
    saveListener(serverCheck);
    assert.ok(
      await waitFor(() =>
        outputLines.some((line) =>
          line.includes("transport: server"),
        ),
      ),
    );
    assert.ok(
      await waitFor(() =>
        outputLines.some((line) =>
          /^\[check:save\] \d+ ms; 0 diagnostic\(s\), 0 hint\(s\); compiler: configured$/.test(
            line,
          ),
        ),
      ),
    );

    settings.checkOnSave = false;
    settings.lintOnSave = true;
    const serverLint = new Document(
      path.join(root, "server-lint.xts"),
      "fn saved(): i32 { return 1; }\n",
      34,
    );
    vscode.workspace.textDocuments = [serverLint];
    saveListener(serverLint);
    assert.ok(
      await waitFor(() =>
        outputLines.some((line) => line === "[lint:save] transport: server"),
      ),
    );

    settings.checkOnSave = false;
    settings.lintOnSave = true;
    settings.checkServer = false;
    settings.compilerPath = compilers.lintInvalid;
    const invalidLint = new Document(
      path.join(root, "invalid-lint.xts"),
      "fn saved(): i32 { return 1; }\n",
      40,
    );
    vscode.workspace.textDocuments = [invalidLint];
    saveListener(invalidLint);
    assert.ok(
      await waitFor(() =>
        lintDiagnostics.entries.has(invalidLint.uri.toString()),
      ),
    );
    const invalidEntry = lintDiagnostics.entries.get(
      invalidLint.uri.toString(),
    );
    assert.match(
      invalidEntry.diagnostics[0].message,
      /Unable to read xtsc lint output/,
    );

    settings.compilerPath = path.join(root, "missing-xtsc");
    const missingCompiler = new Document(
      path.join(root, "missing-compiler.xts"),
      "fn saved(): i32 { return 1; }\n",
      50,
    );
    vscode.workspace.textDocuments = [missingCompiler];
    saveListener(missingCompiler);
    assert.ok(
      await waitFor(() =>
        lintDiagnostics.entries.has(missingCompiler.uri.toString()),
      ),
    );
    const missingEntry = lintDiagnostics.entries.get(
      missingCompiler.uri.toString(),
    );
    assert.match(
      missingEntry.diagnostics[0].message,
      /Unable to start xtsc/,
    );

  },
);
