"use strict";

// Run with VS Code's --extensionTestsPath and a disposable workspace.
// The fixture and result live in a fresh subdirectory for each run.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { performance } = require("node:perf_hooks");
const vscode = require("vscode");

function fullRange(document) {
  return new vscode.Range(document.positionAt(0), document.positionAt(document.getText().length));
}

async function waitForHint(document) {
  const deadline = performance.now() + 10000;
  do {
    const hints = await vscode.commands.executeCommand(
      "vscode.executeInlayHintProvider", document.uri, fullRange(document),
    );
    if (hints?.some(hint => hint.label === ": number" && hint.position.line === 1 &&
      hint.position.character === 9) && !vscode.languages.getDiagnostics(document.uri).length) {
      return;
    }
    await new Promise(resolve => setTimeout(resolve, 20));
  } while (performance.now() < deadline);
  throw new Error("Missing inferred number or stale diagnostics on the saved document");
}

async function replace(editor, text) {
  assert.ok(await editor.edit(edit => edit.replace(fullRange(editor.document), text)));
}

async function measureSave(document, line) {
  // Alternate the error line so an event for the previous save cannot pass.
  let listener;
  let savedAt;
  const saveListener = vscode.workspace.onDidSaveTextDocument(saved => {
    if (saved === document) savedAt = performance.now();
  });
  let timeout;
  try {
    const published = new Promise((resolve, reject) => {
      listener = vscode.languages.onDidChangeDiagnostics(() => {
        const results = vscode.languages.getDiagnostics(document.uri);
        const matches = (code, column, severity) => results.some(d =>
          d.source === "xtsc" && d.code === code && d.severity === severity &&
          d.range.start.line === line && d.range.start.character === column);
        if (matches("type_mismatch", 7, vscode.DiagnosticSeverity.Error) &&
            matches("lint/indentation", 0, vscode.DiagnosticSeverity.Warning)) {
          resolve(performance.now());
        }
      });
      timeout = setTimeout(() => reject(new Error("Missing check or lint after saving")), 10000);
    });
    const start = performance.now();
    const [saved, end] = await Promise.all([document.save(), published]);
    assert.ok(saved);
    assert.ok(start <= savedAt && savedAt <= end);
    return { totalMs: end - start, beforeSaveEventMs: savedAt - start, afterSaveEventMs: end - savedAt };
  } finally {
    clearTimeout(timeout);
    listener?.dispose();
    saveListener.dispose();
  }
}

exports.run = async function () {
  const folder = vscode.workspace.workspaceFolders[0].uri.fsPath;
  const root = fs.mkdtempSync(path.join(folder, "xts-host-"));
  const result = { vscode: vscode.version, warmup: 6, samples: [] };
  try {
    const extension = vscode.extensions.getExtension("static-ts.static-ts-vscode");
    assert.ok(extension);
    result.extension = extension.packageJSON.version;
    await extension.activate();
    const input = path.join(root, "编辑 sample.xts");
    const valid = "fn main(): i32 {\n  const n = 42;\n  return n as i32;\n}\n";
    fs.writeFileSync(input, valid);
    const document = await vscode.workspace.openTextDocument(input);
    const editor = await vscode.window.showTextDocument(document);
    assert.equal(document.languageId, "static-ts");
    const config = vscode.workspace.getConfiguration("staticTs", document.uri);
    result.compiler = config.get("compilerPath");
    result.checkServer = config.get("checkServer");
    await waitForHint(document);
    for (let i = 0; i < result.warmup + 21; i++) {
      const prefix = i % 2 ? "// edit\n" : "";
      await replace(editor, prefix + "fn main(): i32 {\n  const n = 42;\nreturn false;\n}\n");
      const sample = await measureSave(document, 2 + i % 2);
      if (i >= result.warmup) result.samples.push(sample);
    }
    await replace(editor, valid);
    assert.ok(await document.save());
    await waitForHint(document);
    for (const key of Object.keys(result.samples[0])) {
      const sorted = result.samples.map(sample => sample[key]).sort((a, b) => a - b);
      result[key] = { p50: sorted[10], p95: sorted[19] };
    }
    result.recovered = true;
  } catch (error) {
    result.error = error.stack || String(error);
    throw error;
  } finally {
    fs.writeFileSync(path.join(root, "result.json"), JSON.stringify(result, null, 2) + "\n");
  }
};
