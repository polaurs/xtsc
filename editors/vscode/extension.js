"use strict";

const os = require("node:os");
const path = require("node:path");
const { spawn } = require("node:child_process");
const { readFile } = require("node:fs/promises");
const vscode = require("vscode");
const { CheckClient, CheckServerUnavailable } = require("./check-client");
const { queryOptions, standardLibraryArguments, buildCompletionArguments, buildEditorQueryArguments, memberRange, parseCompletionItems, standardImportEdit } = require("./completions");
const { definitionRange, parseDefinitionTargets } = require("./definitions");

const {
  CheckJsonError,
  buildBuildArguments,
  buildCheckArguments,
  buildFormatArguments,
  buildLintArguments,
  formatCommand,
  inactiveOffsets,
  parseCheckOutput,
  pathsEqual,
  resolveCheckPath,
  resolveCompilerPath,
  selectHintsForDocument,
} = require("./diagnostics");

const LANGUAGE_ID = "static-ts";
const OUTPUT_CHANNEL_NAME = "XTS";

let diagnosticCollection;
let lintDiagnosticCollection;
let outputChannel;
let inlayHintsChanged;
let inactiveDecoration;
let checkClient;
let nextCheckId = 0;
let nextLintId = 0;
const checksByDocument = new Map();
const lintStatesByDocument = new Map();
const activeProcesses = new Set();

function activate(context) {
  diagnosticCollection =
    vscode.languages.createDiagnosticCollection("xtsc");
  lintDiagnosticCollection =
    vscode.languages.createDiagnosticCollection("xtsc-lint");
  outputChannel =
    vscode.window.createOutputChannel(OUTPUT_CHANNEL_NAME);
  inlayHintsChanged = new vscode.EventEmitter();
  checkClient = new CheckClient();
  inactiveDecoration = vscode.window.createTextEditorDecorationType({ opacity: "0.55" });

  context.subscriptions.push(
    inactiveDecoration,
    vscode.window.onDidChangeVisibleTextEditors((editors) => {
      for (const editor of editors) refreshInactive(editor);
    }),
    vscode.workspace.onDidChangeTextDocument(({ document }) => {
      if (isStaticTsDocument(document)) refreshDocumentInactive(document);
    }),
    diagnosticCollection,
    lintDiagnosticCollection,
    outputChannel,
    inlayHintsChanged,
    vscode.languages.registerInlayHintsProvider(
      { language: LANGUAGE_ID },
      {
        onDidChangeInlayHints: inlayHintsChanged.event,
        provideInlayHints: provideInlayHints,
      },
    ),
    vscode.languages.registerCompletionItemProvider(
      { language: LANGUAGE_ID, scheme: "file" },
      { provideCompletionItems },
      ".",
    ),
    vscode.languages.registerDefinitionProvider(
      { language: LANGUAGE_ID, scheme: "file" },
      { provideDefinition },
    ),
    vscode.languages.registerDocumentFormattingEditProvider(
      { language: LANGUAGE_ID },
      { provideDocumentFormattingEdits: provideDocumentFormattingEdits },
    ),
    vscode.commands.registerCommand("staticTs.checkFile", () => checkActiveFile("command")),
    vscode.commands.registerCommand("staticTs.checkNoGc", () => checkActiveFile("no-gc")),
    vscode.commands.registerCommand("staticTs.checkNoAlloc", () => checkActiveFile("no-alloc")),
    vscode.commands.registerCommand("staticTs.formatFile", formatActiveFile),
    vscode.commands.registerCommand("staticTs.lintFile", lintActiveFile),
    vscode.commands.registerCommand("staticTs.explainAllocations", explainAllocations),
    vscode.commands.registerCommand("staticTs.buildFile", buildActiveFile),
    vscode.commands.registerCommand("staticTs.runFile", runActiveFile),
    vscode.workspace.onDidOpenTextDocument((document) => {
      if (
        isStaticTsDocument(document) &&
        !checksByDocument.has(document.uri.toString())
      ) {
        void checkDocument(document, "open");
      }
    }),
    vscode.workspace.onDidSaveTextDocument((document) => {
      if (!isStaticTsDocument(document)) {
        return;
      }
      if (getConfiguration(document).checkOnSave) {
        void checkDocument(document, "save");
      }
      if (getConfiguration(document).lintOnSave) {
        void lintDocument(document, "save");
      }
    }),
    vscode.workspace.onDidCloseTextDocument((document) => {
      if (isStaticTsDocument(document)) {
        forgetDocument(document);
      }
    }),
    vscode.workspace.onDidChangeConfiguration((event) => {
      if (["staticTs.features", "staticTs.extraArgs", "staticTs.compilerPath"].some((key) => event.affectsConfiguration(key))) {
        checkClient.dispose();
        checkClient = new CheckClient();
        for (const document of vscode.workspace.textDocuments) {
          if (isStaticTsDocument(document) && !document.isDirty) void checkDocument(document, "configuration");
        }
      }
      if (event.affectsConfiguration("staticTs.inlayHints")) {
        inlayHintsChanged.fire();
      }
    }),
  );

  for (const document of vscode.workspace.textDocuments) {
    if (isStaticTsDocument(document)) {
      void checkDocument(document, "open");
    }
  }
}

function deactivate() {
  for (const child of activeProcesses) {
    child.kill();
  }
  activeProcesses.clear();
  checksByDocument.clear();
  lintStatesByDocument.clear();
  checkClient?.dispose();
}

async function checkActiveFile(trigger) {
  const document = activeStaticTsDocument();
  if (!document) {
    return;
  }
  if (document.isDirty) {
    void vscode.window.showWarningMessage(
      "Save the XTS file before checking it.",
    );
    return;
  }

  return checkDocument(document, trigger, true);
}

async function formatActiveFile() {
  const document = activeStaticTsDocument();
  if (!document) {
    return;
  }
  await vscode.commands.executeCommand("editor.action.formatDocument");
}

async function lintActiveFile() {
  const document = activeStaticTsDocument();
  if (!document) {
    return;
  }
  if (document.isDirty) {
    void vscode.window.showWarningMessage(
      "Save the XTS file before linting it.",
    );
    return;
  }
  await lintDocument(document, "command", true);
}

async function explainAllocations() {
  const document = activeStaticTsDocument();
  if (!document) return;
  if (document.isDirty || document.uri.scheme !== "file") {
    void vscode.window.showWarningMessage("Save the XTS file before explaining allocations.");
    return;
  }

  const config = getConfiguration(document);
  const workspace = workspaceForDocument(document);
  const compiler = resolveCompilerPath(config.compilerPath, workspace.folderPath);
  const args = ["--explain-alloc", document.uri.fsPath, ...standardLibraryArguments(config.extraArgs)
    .filter((flag) => flag !== "--no-gc" && flag !== "--no-alloc")];
  outputChannel.show(true);
  outputChannel.appendLine(`[alloc] ${formatCommand(compiler.command, args)}`);
  try {
    const result = await runCompiler(compiler.command, args, workspace.cwd);
    appendCompilerOutput("alloc", result);
    if (result.code === 0) return result.stdout;
    void vscode.window.showErrorMessage("XTS allocation analysis failed. See XTS Output for details.");
  } catch (error) {
    outputChannel.appendLine(`[alloc] ${error.message}`);
    void vscode.window.showErrorMessage(`Unable to run XTS allocation analysis: ${error.message}`);
  }
}

async function buildActiveFile() {
  const document = activeStaticTsDocument();
  if (!document) {
    return;
  }
  if (document.isDirty) {
    void vscode.window.showWarningMessage(
      "Save the XTS file before building it.",
    );
    return;
  }
  if (document.uri.scheme !== "file") {
    void vscode.window.showErrorMessage(
      "XTS can only build files stored on disk.",
    );
    return;
  }

  const configuration = getConfiguration(document);
  const workspace = workspaceForDocument(document);
  const compiler = resolveCompilerPath(
    configuration.compilerPath,
    workspace.folderPath,
  );
  const argumentsList = buildBuildArguments(
    document.uri.fsPath,
    configuration.extraArgs,
  );
  const commandLine = formatCommand(compiler.command, argumentsList);

  outputChannel.show(true);
  outputChannel.appendLine(`[build] ${commandLine}`);
  outputChannel.appendLine(`[build] cwd: ${workspace.cwd}`);
  outputChannel.appendLine(`[build] compiler: ${compiler.source}`);

  try {
    const result = await runCompiler(
      compiler.command,
      argumentsList,
      workspace.cwd,
    );
    appendCompilerOutput("build", result);
    if (result.code === 0) {
      outputChannel.appendLine("[build] completed successfully");
    } else {
      outputChannel.appendLine(
        `[build] failed with exit code ${formatExit(result)}`,
      );
    }
  } catch (error) {
    const message = `Unable to start xtsc at ${compiler.command}: ${error.message}`;
    outputChannel.appendLine(`[build] ${message}`);
    void vscode.window.showErrorMessage(message);
  }
}

async function provideDocumentFormattingEdits(document, _options, token) {
  if (!isStaticTsDocument(document)) {
    return [];
  }

  const version = document.version;
  const source = document.getText();
  const configuration = getConfiguration(document);
  const workspace = workspaceForDocument(document);
  const compiler = resolveCompilerPath(
    configuration.compilerPath,
    workspace.folderPath,
  );

  let result;
  try {
    result = await runCompiler(
      compiler.command,
      [...buildFormatArguments(), ...configuration.conditions],
      workspace.cwd,
      { input: source, token },
    );
  } catch (error) {
    throw new Error(`Unable to start xtsc at ${compiler.command}: ${error.message}`);
  }

  if (token.isCancellationRequested || document.version !== version) {
    return [];
  }
  appendCompilerOutput("format", result);
  if (result.code !== 0) {
    throw new Error(
      result.stderr.trim() || `xtsc fmt exited with ${formatExit(result)}`,
    );
  }
  if (result.stdout === source) {
    return [];
  }

  const end = document.positionAt(source.length);
  return [new vscode.TextEdit(new vscode.Range(new vscode.Position(0, 0), end), result.stdout)];
}

async function runActiveFile() {
  const document = activeStaticTsDocument();
  if (!document) {
    return undefined;
  }
  if (document.uri.scheme !== "file") {
    void vscode.window.showErrorMessage("Save the XTS file to disk before running it.");
    return undefined;
  }

  try {
    if (document.isDirty && !await document.save()) {
      void vscode.window.showErrorMessage("Unable to save the XTS file before running it.");
      return undefined;
    }
    const configuration = getConfiguration(document);
    const workspace = workspaceForDocument(document);
    const folder = vscode.workspace.getWorkspaceFolder(document.uri);
    const compiler = resolveCompilerPath(configuration.compilerPath, workspace.folderPath);
    const args = ["run", ...buildBuildArguments(document.uri.fsPath, configuration.extraArgs)];
    const cwd = folder ? workspace.cwd : os.homedir();
    const task = new vscode.Task(
      { type: "xts", file: document.uri.fsPath },
      folder ?? vscode.TaskScope.Global,
      `Run ${path.basename(document.uri.fsPath)}`,
      OUTPUT_CHANNEL_NAME,
      new vscode.ProcessExecution(compiler.command, args, { cwd }),
    );
    task.presentationOptions = {
      reveal: vscode.TaskRevealKind.Always,
      focus: true,
      panel: vscode.TaskPanelKind.Dedicated,
      clear: true,
    };
    return await vscode.tasks.executeTask(task);
  } catch (error) {
    const message = `Unable to run the XTS file: ${error.message}`;
    outputChannel.appendLine(`[run] ${message}`);
    void vscode.window.showErrorMessage(message);
    return undefined;
  }
}

async function checkDocument(document, trigger, revealOutputOnError = false) {
  if (!isStaticTsDocument(document)) {
    return;
  }

  const documentKey = document.uri.toString();
  const previousState = checksByDocument.get(documentKey);
  clearPreviousDiagnostics(previousState);

  const checkId = ++nextCheckId;
  const checkedVersion = document.version;
  const state = {
    checkId,
    checkedVersion,
    hints: [],
    diagnosticUris: new Set(),
  };
  checksByDocument.set(documentKey, state);
  refreshDocumentInactive(document);
  inlayHintsChanged.fire();

  if (document.uri.scheme !== "file") {
    const message =
      "XTS can only check documents stored on disk. Save this file first.";
    showCheckFailure(document, state, message);
    return;
  }

  const configuration = getConfiguration(document);
  const workspace = workspaceForDocument(document);
  const compiler = resolveCompilerPath(
    configuration.compilerPath,
    workspace.folderPath,
  );
  const noGc = trigger === "no-gc";
  const noAlloc = trigger === "no-alloc";
  const restricted = noGc || noAlloc;
  const restrictedFlags = noAlloc ? ["--no-alloc"] : noGc ? ["--no-gc"] : [];
  const argumentsList = buildCheckArguments(
    document.uri.fsPath,
    restricted
      ? [...restrictedFlags, ...standardLibraryArguments(configuration.extraArgs)]
      : configuration.extraArgs,
  );
  const commandLine = formatCommand(compiler.command, argumentsList);

  outputChannel.appendLine(`[check:${trigger}] ${commandLine}`);
  outputChannel.appendLine(
    `[check:${trigger}] cwd: ${workspace.cwd}; compiler: ${compiler.source}`,
  );

  const startedAt = performance.now();
  let result;
  let transport = "one-shot";
  if (!restricted && configuration.checkServer && configuration.extraArgs.length === configuration.conditions.length) {
    try {
      result = await checkClient.check({
        command: compiler.command,
        cwd: workspace.cwd,
        filePath: document.uri.fsPath,
        conditions: configuration.conditions,
      });
      transport = "server";
    } catch (error) {
      if (
        error instanceof CheckServerUnavailable &&
        error.attempted
      ) {
        outputChannel.appendLine(
          `[check:${trigger}] check server unavailable: ${error.message}; using one-shot`,
        );
      }
    }
  }
  if (!result) {
    try {
      result = await runCompiler(
        compiler.command,
        argumentsList,
        workspace.cwd,
      );
    } catch (error) {
      if (!isCurrentCheck(document, checkId, checkedVersion)) {
        return;
      }
      const message = `Unable to start xtsc at ${compiler.command}: ${error.message}`;
      outputChannel.appendLine(`[check:${trigger}] ${message}`);
      showCheckFailure(document, state, message);
      if (revealOutputOnError) {
        outputChannel.show(true);
      }
      return;
    }
  }

  if (!isCurrentCheck(document, checkId, checkedVersion)) {
    outputChannel.appendLine(
      `[check:${trigger}] ignored stale result for ${document.uri.fsPath}`,
    );
    return;
  }

  const elapsedMs = Math.max(
    0,
    Math.round(performance.now() - startedAt),
  );
  outputChannel.appendLine(
    `[check:${trigger}] transport: ${transport}`,
  );

  let parsed;
  try {
    parsed = parseCheckOutput(result.stdout);
  } catch (error) {
    const detail =
      error instanceof CheckJsonError ? error.message : String(error);
    const message = `Unable to read xtsc check output: ${detail}. See the "${OUTPUT_CHANNEL_NAME}" output channel.`;
    outputChannel.appendLine(`[check:${trigger}] ${message}`);
    appendOutputBlock("stdout", result.stdout);
    appendOutputBlock("stderr", result.stderr);
    showCheckFailure(document, state, message);
    if (revealOutputOnError) {
      outputChannel.show(true);
    }
    return;
  }

  if (!isCurrentCheck(document, checkId, checkedVersion)) {
    return;
  }
  if (parsed.success && result.code !== 0) {
    appendCompilerOutput("check", result);
    const message = `xtsc reported success but exited with code ${formatExit(result)}. See the "${OUTPUT_CHANNEL_NAME}" output channel.`;
    outputChannel.appendLine(`[check:${trigger}] ${message}`);
    showCheckFailure(document, state, message);
    return;
  }

  state.checkedVersion = checkedVersion;
  state.hints = parsed.hints;
  if (!document.isDirty && parsed.inactive?.length) {
    state.inactive = inactiveOffsets(document.getText(), parsed.inactive).map(({ start, end }) =>
      new vscode.Range(document.positionAt(start), document.positionAt(end)));
  }
  refreshDocumentInactive(document);
  state.diagnosticUris = applyDiagnostics(
    parsed.diagnostics,
    workspace.cwd,
  );
  inlayHintsChanged.fire();

  appendOutputBlock("stderr", result.stderr);
  outputChannel.appendLine(
    `[check:${trigger}] ${elapsedMs} ms; ${parsed.diagnostics.length} diagnostic(s), ${parsed.hints.length} hint(s); compiler: ${compiler.source}`,
  );
  if (restricted) {
    const label = noAlloc ? "No Alloc" : "No GC";
    const message = parsed.success
      ? `XTS: ${label} check passed`
      : `XTS: ${label} check failed. See Problems.`;
    vscode.window.setStatusBarMessage(message, 5000);
    return parsed.success;
  }
}

async function lintDocument(document, trigger, revealOutputOnError = false) {
  if (!isStaticTsDocument(document)) {
    return;
  }

  const documentKey = document.uri.toString();
  clearPreviousLintDiagnostics(documentKey);
  if (document.uri.scheme !== "file") {
    return;
  }

  const lintId = ++nextLintId;
  const checkedVersion = document.version;
  const state = {
    lintId,
    checkedVersion,
    diagnosticUris: new Set(),
  };
  lintStatesByDocument.set(documentKey, state);

  const configuration = getConfiguration(document);
  const workspace = workspaceForDocument(document);
  const compiler = resolveCompilerPath(
    configuration.compilerPath,
    workspace.folderPath,
  );
  const argumentsList = [...buildLintArguments(document.uri.fsPath), ...configuration.conditions];
  outputChannel.appendLine(
    `[lint:${trigger}] ${formatCommand(compiler.command, argumentsList)}`,
  );

  const startedAt = performance.now();
  let result;
  let transport = "one-shot";
  if (configuration.checkServer) {
    try {
      result = await checkClient.lint({
        command: compiler.command,
        cwd: workspace.cwd,
        filePath: document.uri.fsPath,
        conditions: configuration.conditions,
      });
      transport = "server";
    } catch (error) {
      if (
        error instanceof CheckServerUnavailable &&
        error.attempted
      ) {
        outputChannel.appendLine(
          `[lint:${trigger}] check server unavailable: ${error.message}; using one-shot`,
        );
      }
    }
  }
  if (!result) {
    try {
      result = await runCompiler(compiler.command, argumentsList, workspace.cwd);
    } catch (error) {
      if (!isCurrentLint(document, lintId, checkedVersion)) {
        return;
      }
      const message = `Unable to start xtsc at ${compiler.command}: ${error.message}`;
      outputChannel.appendLine(`[lint:${trigger}] ${message}`);
      showLintFailure(document, state, message);
      if (revealOutputOnError) {
        outputChannel.show(true);
      }
      return;
    }
  }

  if (!isCurrentLint(document, lintId, checkedVersion)) {
    outputChannel.appendLine(
      `[lint:${trigger}] ignored stale result for ${document.uri.fsPath}`,
    );
    return;
  }
  const elapsedMs = Math.max(
    0,
    Math.round(performance.now() - startedAt),
  );
  outputChannel.appendLine(
    `[lint:${trigger}] transport: ${transport}`,
  );

  let parsed;
  try {
    parsed = parseCheckOutput(result.stdout);
  } catch (error) {
    const detail =
      error instanceof CheckJsonError ? error.message : String(error);
    const message = `Unable to read xtsc lint output: ${detail}`;
    outputChannel.appendLine(`[lint:${trigger}] ${message}`);
    appendOutputBlock("stdout", result.stdout);
    appendOutputBlock("stderr", result.stderr);
    showLintFailure(document, state, message);
    if (revealOutputOnError) {
      outputChannel.show(true);
    }
    return;
  }
  if (!isCurrentLint(document, lintId, checkedVersion)) {
    return;
  }
  if (parsed.success && result.code !== 0) {
    const message = `xtsc lint reported success but exited with code ${formatExit(result)}`;
    outputChannel.appendLine(`[lint:${trigger}] ${message}`);
    showLintFailure(document, state, message);
    if (revealOutputOnError) {
      outputChannel.show(true);
    }
    return;
  }

  state.diagnosticUris = applyDiagnostics(
    parsed.diagnostics,
    workspace.cwd,
    lintDiagnosticCollection,
  );
  appendOutputBlock("stderr", result.stderr);
  outputChannel.appendLine(
    `[lint:${trigger}] ${elapsedMs} ms; ${parsed.diagnostics.length} issue(s); compiler: ${compiler.source}`,
  );
}

function clearPreviousLintDiagnostics(documentKey) {
  const state = lintStatesByDocument.get(documentKey);
  if (!state) {
    return;
  }
  for (const uri of state.diagnosticUris) {
    lintDiagnosticCollection.delete(uri);
  }
  lintStatesByDocument.delete(documentKey);
}

function isCurrentLint(document, lintId, checkedVersion) {
  const state = lintStatesByDocument.get(document.uri.toString());
  return Boolean(
    state &&
      state.lintId === lintId &&
      document.version === checkedVersion,
  );
}

function provideInlayHints(document, range) {
  if (!isStaticTsDocument(document)) {
    return [];
  }

  const state = checksByDocument.get(document.uri.toString());
  const configuration = getConfiguration(document);
  const workspace = workspaceForDocument(document);
  const hints = selectHintsForDocument({
    hints: state ? state.hints : [],
    documentPath: document.uri.fsPath,
    workspaceFolder: workspace.folderPath,
    documentVersion: document.version,
    checkedVersion: state ? state.checkedVersion : undefined,
    inlayHintsEnabled: configuration.inlayHints,
    range,
  });

  return hints.map(
    (hint) =>
      new vscode.InlayHint(
        new vscode.Position(hint.position.line, hint.position.character),
        hint.label,
        vscode.InlayHintKind.Type,
      ),
  );
}

async function provideCompletionItems(document, position, token) {
  const edit = memberRange(document.lineAt(position.line).text, position.character);
  if (!edit || token.isCancellationRequested) {
    return undefined;
  }

  const version = document.version;
  const source = document.getText();
  const cursor = Buffer.byteLength(source.slice(0, document.offsetAt(position)), "utf8");
  const workspace = workspaceForDocument(document);
  const configuration = getConfiguration(document);
  const compiler = resolveCompilerPath(
    configuration.compilerPath,
    workspace.folderPath,
  );

  async function complete(input, byteOffset) {
    const result = await runCompiler(
      compiler.command,
      buildCompletionArguments(document.uri.fsPath, byteOffset, configuration.extraArgs),
      workspace.cwd,
      { input, token },
    );
    if (token.isCancellationRequested || document.version !== version) return [];
    if (result.code !== 0) {
      throw new Error(result.stderr.trim() || `xtsc exited with ${formatExit(result)}`);
    }
    return parseCompletionItems(result.stdout);
  }

  try {
    let items = await complete(source, cursor);
    if (token.isCancellationRequested || document.version !== version) return undefined;
    const addition = !items.length && standardImportEdit(source, document.offsetAt(position));
    if (addition) {
      const { offset, text } = addition;
      items = await complete(source.slice(0, offset) + text + source.slice(offset), cursor + Buffer.byteLength(text));
      if (token.isCancellationRequested || document.version !== version) return undefined;
    }

    const start = new vscode.Position(position.line, edit.start);
    const end = new vscode.Position(position.line, edit.end);
    return items.map(({ name, signatures, kind, documentation }) => {
      const itemKind = kind === "module" ? vscode.CompletionItemKind.Module :
        kind === "constant" ? vscode.CompletionItemKind.Constant :
        kind === "class" ? vscode.CompletionItemKind.Class :
        kind === "interface" ? vscode.CompletionItemKind.Interface :
        kind === "type" ? vscode.CompletionItemKind.Struct :
        kind === "field" ? vscode.CompletionItemKind.Field :
        kind === "method" ? vscode.CompletionItemKind.Method : vscode.CompletionItemKind.Function;
      const item = new vscode.CompletionItem(name, itemKind);
      item.range = {
        inserting: new vscode.Range(start, position),
        replacing: new vscode.Range(start, end),
      };
      const [first, ...overloads] = signatures;
      item.detail = overloads.length ? `${first} (+${overloads.length} ${overloads.length === 1 ? "overload" : "overloads"})` : first;
      if (addition) {
        item.additionalTextEdits = [vscode.TextEdit.insert(document.positionAt(addition.offset), addition.text)];
        item.detail += "  (import " + addition.name + " from std)";
      }
      item.documentation = new vscode.MarkdownString().appendCodeblock(signatures.join("\n"), LANGUAGE_ID);
      if (documentation) {
        item.documentation.appendMarkdown("\n\n").appendText(documentation);
      }
      return item;
    });
  } catch (error) {
    if (!token.isCancellationRequested && document.version === version) {
      outputChannel.appendLine(`[completion] ${error.message}`);
    }
    return undefined;
  }
}

async function provideDefinition(document, position, token) {
  if (token.isCancellationRequested) return undefined;

  const version = document.version;
  const source = document.getText();
  const cursor = Buffer.byteLength(source.slice(0, document.offsetAt(position)), "utf8");
  const workspace = workspaceForDocument(document);
  const configuration = getConfiguration(document);
  const compiler = resolveCompilerPath(configuration.compilerPath, workspace.folderPath);
  const query = buildEditorQueryArguments("--definition", document.uri.fsPath, cursor, configuration.extraArgs);

  try {
    const result = await runCompiler(compiler.command, query, workspace.cwd, { input: source, token });
    if (result.code !== 0 || token.isCancellationRequested || document.version !== version || document.isClosed) {
      return undefined;
    }

    const sourcePath = resolveCheckPath(document.uri.fsPath, workspace.cwd);
    const locations = await Promise.all(parseDefinitionTargets(result.stdout).map(async (target) => {
      const filePath = resolveCheckPath(target.path, workspace.cwd);
      let uri = document.uri;
      let targetSource = source;
      if (!pathsEqual(filePath, sourcePath)) {
        targetSource = await readFile(filePath, "utf8");
        const openDocument = vscode.workspace.textDocuments.find((candidate) =>
          candidate.uri.scheme === "file" &&
          pathsEqual(resolveCheckPath(candidate.uri.fsPath, workspace.cwd), filePath),
        );
        // VS Code can normalize mixed line endings when opening the dependency.
        if (openDocument && openDocument.getText().replace(/\r\n?/g, "\n") !== targetSource.replace(/\r\n?/g, "\n")) {
          return undefined;
        }
        uri = openDocument?.uri ?? vscode.Uri.file(filePath);
      }
      const range = definitionRange(targetSource, target);
      if (!range) return undefined;
      return new vscode.Location(uri, new vscode.Range(
        range.start.line, range.start.character, range.end.line, range.end.character,
      ));
    }));
    if (token.isCancellationRequested || document.version !== version || document.isClosed) return undefined;
    return locations.filter(Boolean);
  } catch {
    // Older compilers and targets that disappeared have no usable location.
    return undefined;
  }
}

// The parser reports the same error through check and lint. Check has a
// more specific code and may highlight a wider range. Keep that version
// regardless of which request finishes first, without hiding lint warnings.
function uniqueLint(lint, checks) {
  if (!checks?.length) return lint;
  return lint.filter(issue => issue.code !== "parse" || !checks.some(check =>
    (check.code === "lex_error" || check.code === "parse_error") &&
    check.severity === issue.severity && check.message === issue.message &&
    check.range.start.isEqual(issue.range.start)));
}

function applyDiagnostics(
  diagnostics,
  workspaceFolder,
  collection = diagnosticCollection,
) {
  const diagnosticsByUri = new Map();

  for (const diagnostic of diagnostics) {
    const filePath = resolveCheckPath(diagnostic.path, workspaceFolder);
    const openDocument = vscode.workspace.textDocuments.find(
      (document) =>
        document.uri.scheme === "file" &&
        pathsEqual(
          resolveCheckPath(document.uri.fsPath, workspaceFolder),
          filePath,
        ),
    );
    const uri = openDocument ? openDocument.uri : vscode.Uri.file(filePath);
    const vsDiagnostic = new vscode.Diagnostic(
      new vscode.Range(
        diagnostic.start.line,
        diagnostic.start.character,
        diagnostic.end.line,
        diagnostic.end.character,
      ),
      diagnostic.message,
      diagnostic.severity === "warning"
        ? vscode.DiagnosticSeverity.Warning
        : vscode.DiagnosticSeverity.Error,
    );
    vsDiagnostic.source = "xtsc";
    vsDiagnostic.code = diagnostic.code;
    if (diagnostic.callChain?.length || diagnostic.previous) {
      const related = (step, message) => {
        const uri = vscode.Uri.file(resolveCheckPath(step.path, workspaceFolder));
        const range = new vscode.Range(step.start.line, step.start.character, step.end.line, step.end.character);
        return new vscode.DiagnosticRelatedInformation(new vscode.Location(uri, range), message);
      };
      vsDiagnostic.relatedInformation = (diagnostic.callChain || []).map((step, index) =>
        related(step, `Call ${index + 1} from main`));
      if (diagnostic.previous) {
        vsDiagnostic.relatedInformation.push(related(diagnostic.previous,
          `First declaration of native symbol ${diagnostic.symbol}`));
      }
    }

    const uriKey = uri.toString();
    const group = diagnosticsByUri.get(uriKey) || {
      uri,
      diagnostics: [],
    };
    group.diagnostics.push(vsDiagnostic);
    diagnosticsByUri.set(uriKey, group);
  }

  for (const group of diagnosticsByUri.values()) {
    const { uri, diagnostics } = group;
    if (collection === lintDiagnosticCollection) {
      collection.set(uri, uniqueLint(diagnostics, diagnosticCollection.get(uri)));
    } else {
      const lint = lintDiagnosticCollection.get(uri);
      if (lint?.length) {
        const remaining = uniqueLint(lint, diagnostics);
        if (remaining.length !== lint.length) lintDiagnosticCollection.set(uri, remaining);
      }
      collection.set(uri, diagnostics);
    }
  }

  return new Set(
    [...diagnosticsByUri.values()].map((group) => group.uri),
  );
}

function showCheckFailure(document, state, message) {
  state.checkedVersion = undefined;
  state.hints = [];
  inlayHintsChanged.fire();

  const range = document.lineAt(0).range;
  const diagnostic = new vscode.Diagnostic(
    range,
    message,
    vscode.DiagnosticSeverity.Error,
  );
  diagnostic.source = "xtsc";

  diagnosticCollection.set(document.uri, [diagnostic]);
  state.diagnosticUris = new Set([document.uri]);
}

function showLintFailure(document, state, message) {
  const range = document.lineAt(0).range;
  const diagnostic = new vscode.Diagnostic(
    range,
    message,
    vscode.DiagnosticSeverity.Error,
  );
  diagnostic.source = "xtsc";

  lintDiagnosticCollection.set(document.uri, [diagnostic]);
  state.diagnosticUris = new Set([document.uri]);
}

function clearPreviousDiagnostics(state) {
  if (!state) {
    return;
  }

  for (const uri of state.diagnosticUris) {
    diagnosticCollection.delete(uri);
  }
}

function refreshInactive(editor) {
  const { document } = editor;
  if (!isStaticTsDocument(document)) return;
  const state = checksByDocument.get(document.uri.toString());
  const ranges = state?.checkedVersion === document.version && !document.isDirty ? state.inactive : [];
  editor.setDecorations(inactiveDecoration, ranges || []);
}

function refreshDocumentInactive(document) {
  for (const editor of vscode.window.visibleTextEditors) {
    if (editor.document === document) refreshInactive(editor);
  }
}

function forgetDocument(document) {
  const documentKey = document.uri.toString();
  const state = checksByDocument.get(documentKey);
  clearPreviousDiagnostics(state);
  clearPreviousLintDiagnostics(documentKey);
  checksByDocument.delete(documentKey);
  inlayHintsChanged.fire();
}

function isCurrentCheck(document, checkId, checkedVersion) {
  const state = checksByDocument.get(document.uri.toString());
  return Boolean(
    state &&
      state.checkId === checkId &&
      document.version === checkedVersion,
  );
}

function getConfiguration(document) {
  const configuration = vscode.workspace.getConfiguration(
    "staticTs",
    document.uri,
  );

  const features = configuration.get("features", []);
  const extraArgs = [
    ...(Array.isArray(features) ? features.flatMap((name) => ["--feature", name]) : []),
    ...configuration.get("extraArgs", []),
  ];
  return {
    compilerPath: configuration.get("compilerPath", "xtsc"),
    checkOnSave: configuration.get("checkOnSave", true),
    lintOnSave: configuration.get("lintOnSave", true),
    // Allocation checks require the one-shot driver's whole-program analysis.
    checkServer: configuration.get("checkServer", true)
      && !extraArgs.some((arg) => arg === "--no-gc" || arg === "--no-alloc"),
    inlayHints: configuration.get("inlayHints", true),
    extraArgs,
    conditions: queryOptions(extraArgs).conditions,
  };
}

function workspaceForDocument(document) {
  const workspaceFolder = vscode.workspace.getWorkspaceFolder(
    document.uri,
  );
  if (workspaceFolder) {
    return {
      folderPath: workspaceFolder.uri.fsPath,
      cwd: workspaceFolder.uri.fsPath,
    };
  }

  const cwd = path.dirname(document.uri.fsPath);
  return {
    folderPath: cwd,
    cwd,
  };
}

function isStaticTsDocument(document) {
  return Boolean(document && document.languageId === LANGUAGE_ID);
}

function activeStaticTsDocument() {
  const editor = vscode.window.activeTextEditor;
  if (!editor || !isStaticTsDocument(editor.document)) {
    void vscode.window.showWarningMessage(
      "Open an XTS source file (.xts) first.",
    );
    return undefined;
  }
  return editor.document;
}

function runCompiler(command, argumentsList, cwd, { input, token } = {}) {
  return new Promise((resolve, reject) => {
    const child = spawn(command, argumentsList, {
      cwd,
      env: process.env,
      shell: false,
      windowsHide: true,
      stdio: [input === undefined ? "ignore" : "pipe", "pipe", "pipe"],
    });
    activeProcesses.add(child);
    const cancellation = token?.onCancellationRequested(() => child.kill());

    let stdout = "";
    let stderr = "";

    child.stdout.setEncoding("utf8");
    child.stderr.setEncoding("utf8");
    child.stdout.on("data", (chunk) => {
      stdout += chunk;
    });
    child.stderr.on("data", (chunk) => {
      stderr += chunk;
    });
    child.once("error", (error) => {
      activeProcesses.delete(child);
      cancellation?.dispose();
      reject(error);
    });
    child.once("close", (code, signal) => {
      activeProcesses.delete(child);
      cancellation?.dispose();
      resolve({
        code,
        signal,
        stdout,
        stderr,
      });
    });
    if (input !== undefined) {
      child.stdin.on("error", () => {}); // The process may exit before reading stdin.
      child.stdin.end(input, "utf8");
    }
  });
}

function appendCompilerOutput(operation, result) {
  outputChannel.appendLine(
    `[${operation}] exit: ${formatExit(result)}`,
  );
  appendOutputBlock("stdout", result.stdout);
  appendOutputBlock("stderr", result.stderr);
}

function appendOutputBlock(name, text) {
  const trimmed = text.trimEnd();
  if (trimmed.length > 0) {
    outputChannel.appendLine(`[${name}]`);
    outputChannel.appendLine(trimmed);
  }
}

function formatExit(result) {
  if (result.signal) {
    return `signal ${result.signal}`;
  }
  return String(result.code);
}

module.exports = {
  activate,
  deactivate,
};
