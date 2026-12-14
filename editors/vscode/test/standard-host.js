"use strict";

// Run the installed VSIX with --extensionTestsPath in a disposable workspace.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vscode = require("vscode");

exports.run = async function () {
  const folder = vscode.workspace.workspaceFolders[0].uri.fsPath;
  const root = fs.mkdtempSync(path.join(folder, "xts-std-"));
  const result = { vscode: vscode.version };
  try {
    const extension = vscode.extensions.getExtension("static-ts.static-ts-vscode");
    await extension.activate();
    result.extension = extension.packageJSON.version;
    const file = path.join(root, "标准库.xts");
    const source = [
      'import { json, println } from "std";',
      "fn main(): void {",
      '  std.json.parse("{}");',
      '  json.parse("{}");',
      '  const ip = std.net.ipv6("::1", 80);',
      "  println(ip.port);",
      '  strings.trim(" x ");',
      '  const result: res.Result<i32, u8> = strings.parseInt("12");',
      '  const m = new std.collect.Map<string, i32>();',
      '  if (result.ok) { m.set("key", result.value); }',
      '  m.get("key");',
      '  const file = path.join(std.os.cwd(), "配置.json");',
      '  const fallback = std.path.join("配置", "默认", "app.json");',
      '  const config = std.os.env("XTS_CONFIG");',
      '  const encoded = bytes.fromUtf8("配置");',
      "  if (encoded.ok) {",
      "    const buffer: bytes.Buffer = encoded.value;",
      "    std.bytes.toUtf8(buffer);",
      "  }",
      "}",
      "fn copyText(src: string, dest: string): void {",
      "  const read: std.fs.TextReadResult = fs.readText(src, 4096);",
      "  if (read.ok) {",
      "    std.fs.writeText(dest, read.text);",
      "  }",
      "  const raw = fs.readBytes(src);",
      "  const limited = std.fs.readBytes(src, 128);",
      "  if (raw.ok) {",
      "    fs.writeBytes(dest, raw.data);",
      "  }",
      "}",
      "fn paths(src: string, dest: string, legacy: Slice<u8>): void {",
      "  fs.fileSize(src);",
      "  std.fs.fileSize(legacy);",
      "  fs.renamePath(src, dest);",
      "  std.fs.makeDirectory(dest);",
      "  fs.removeFile(src);",
      "  fs.removeDirectory(dest);",
      "  const listing = fs.listDirectory(src);",
      "  const bounded = std.fs.listDirectory(src, 10);",
      "  const meta = fs.stat(src);",
      "  const input = fs.openRead(src);",
      "  if (input.ok) { fs.close(input.stream); }",
      "}",
      "async fn copyOne(src: fs.FileStream, dst: fs.FileStream): Promise<void> {",
      "  let buffer: Array<u8, 4096>;",
      "  const chunk = await fs.readAsync(src, buffer);",
      "  if (chunk.ok) {",
      "    const saved = await fs.writeAsync(dst, buffer, chunk.bytesRead);",
      "  }",
      "}",
    ].join("\n");
    fs.writeFileSync(file, source);
    const doc = await vscode.workspace.openTextDocument(file);
    await vscode.window.showTextDocument(doc);
    result.compiler = vscode.workspace.getConfiguration("staticTs", doc.uri).get("compilerPath");
    async function member(line, prefix, label) {
      assert.ok(doc.lineAt(line).text.startsWith(prefix + label), prefix + label);
      const pos = new vscode.Position(line, prefix.length);
      const list = await vscode.commands.executeCommand("vscode.executeCompletionItemProvider", doc.uri, pos, ".");
      const item = list.items.find(i => i.label === label && i.detail);
      assert.ok(item, prefix + label);
      return item;
    }
    async function applyImport(item, name) {
      assert.equal(item.additionalTextEdits.length, 1);
      const text = item.additionalTextEdits[0].newText;
      assert.equal(text, ", " + name);
      const expected = doc.lineAt(0).text.replace(" }", text + " }");
      const edit = new vscode.WorkspaceEdit();
      edit.set(doc.uri, item.additionalTextEdits);
      assert.ok(await vscode.workspace.applyEdit(edit));
      assert.equal(doc.lineAt(0).text, expected);
      return text;
    }
    assert.equal((await member(2, "  std.", "json")).kind, vscode.CompletionItemKind.Module);
    result.nested = (await member(2, "  std.json.", "parse")).detail;
    result.grouped = (await member(3, "  json.", "parse")).detail;
    assert.equal(result.grouped, result.nested);
    result.net = (await member(4, "  const ip = std.net.", "ipv6")).detail;
    assert.match(result.net, /Ipv6Endpoint/);
    result.importEdit = await applyImport(await member(6, "  strings.", "trim"), "strings");
    const outcome = await member(7, "  const result: res.", "Result");
    assert.equal(outcome.kind, vscode.CompletionItemKind.Struct);
    await applyImport(outcome, "res");
    result.pathImport = await applyImport(await member(11, "  const file = path.", "join"), "path");
    const buffer = await member(16, "    const buffer: bytes.", "Buffer");
    assert.equal(buffer.kind, vscode.CompletionItemKind.Struct);
    result.bytesImport = await applyImport(buffer, "bytes");
    const readPrefix = "  const read: std.fs.TextReadResult = fs.";
    result.fsImport = await applyImport(await member(21, readPrefix, "readText"), "fs");
    assert.equal(doc.lineAt(0).text, 'import { json, println, strings, res, path, bytes, fs } from "std";');
    assert.ok(await doc.save());
    result.outcome = (await member(7, "  const result: res.", "Result")).detail;
    assert.equal(result.outcome, "Result<T, E>");
    const map = await member(8, "  const m = new std.collect.", "Map");
    assert.equal(map.kind, vscode.CompletionItemKind.Class);
    result.map = map.detail;
    assert.equal(result.map, "Map<K, V>");
    result.method = (await member(10, "  m.", "get")).detail;
    assert.equal(result.method, "get(key: string): i32 | null");
    assert.equal((await member(12, "  const fallback = std.", "path")).kind, vscode.CompletionItemKind.Module);
    result.pathJoin = (await member(11, "  const file = path.", "join")).detail;
    assert.equal(result.pathJoin, "join(left: string, right: string): string (+1 overload)");
    assert.equal((await member(12, "  const fallback = std.path.", "join")).detail, result.pathJoin);
    result.env = (await member(13, "  const config = std.os.", "env")).detail;
    assert.equal(result.env, "env(name: string): string | null");
    assert.equal((await member(17, "    std.", "bytes")).kind, vscode.CompletionItemKind.Module);
    result.fromUtf8 = (await member(14, "  const encoded = bytes.", "fromUtf8")).detail;
    assert.equal(result.fromUtf8, "fromUtf8(text: string): EncodeResult");
    assert.equal((await member(17, "    std.bytes.", "toUtf8")).detail, "toUtf8(buffer: Buffer): DecodeResult");
    assert.equal((await member(21, "  const read: std.fs.", "TextReadResult")).kind, vscode.CompletionItemKind.Struct);
    result.readText = (await member(21, readPrefix, "readText")).detail;
    assert.equal(result.readText, "readText(path: string): TextReadResult (+1 overload)");
    result.writeText = (await member(23, "    std.fs.", "writeText")).detail;
    assert.equal(result.writeText, "writeText(path: string, text: string): FileWriteResult");
    result.readBytes = (await member(25, "  const raw = fs.", "readBytes")).detail;
    assert.equal(result.readBytes, "readBytes(path: string): BytesReadResult (+1 overload)");
    result.writeBytes = (await member(28, "    fs.", "writeBytes")).detail;
    assert.equal(result.writeBytes, "writeBytes(path: string, data: Buffer): FileWriteResult");
    result.fileSize = (await member(32, "  fs.", "fileSize")).detail;
    assert.equal(result.fileSize, "fileSize(path: Slice<u8>): FileSizeResult (+1 overload)");
    result.listDirectory = (await member(38, "  const listing = fs.", "listDirectory")).detail;
    assert.equal(result.listDirectory, "listDirectory(path: string): DirectoryResult (+3 overloads)");
    result.stat = (await member(40, "  const meta = fs.", "stat")).detail;
    assert.equal(result.stat, "stat(path: string): StatResult");
    result.openRead = (await member(41, "  const input = fs.", "openRead")).detail;
    assert.equal(result.openRead, "openRead(path: string): OpenResult");
    assert.equal((await member(44, "async fn copyOne(src: fs.", "FileStream")).kind, vscode.CompletionItemKind.Struct);
    result.readAsync = (await member(46, "  const chunk = await fs.", "readAsync")).detail;
    assert.equal(result.readAsync, "readAsync(stream: FileStream, destination: Array<u8, N>): Promise<ChunkResult>");
    result.writeAsync = (await member(48, "    const saved = await fs.", "writeAsync")).detail;
    assert.match(result.writeAsync, /Promise<FileWriteResult> \(\+1 overload\)/);
    for (const [line, prefix, filename, name] of [
      [7, "  const result: res.", "res.xts", "Result"],
      [8, "  const m = new std.collect.", "collect.xts", "Map"],
      [11, "  const file = path.", "path.xts", "join"],
      [12, "  const fallback = std.path.", "path.xts", "join"],
      [13, "  const config = std.os.", "os.xts", "env"],
      [14, "  const encoded = bytes.", "bytes.xts", "fromUtf8"],
      [16, "    const buffer: bytes.", "bytes.xts", "Buffer"],
      [17, "    std.bytes.", "bytes.xts", "toUtf8"],
      [21, "  const read: std.fs.", "fs.xts", "TextReadResult"],
      [21, readPrefix, "fs.xts", "readText"],
      [23, "    std.fs.", "fs.xts", "writeText"],
      [25, "  const raw = fs.", "fs.xts", "readBytes"],
      [26, "  const limited = std.fs.", "fs.xts", "readBytes"],
      [28, "    fs.", "fs.xts", "writeBytes"],
      [32, "  fs.", "fs.xts", "fileSize"],
      [33, "  std.fs.", "fs.xts", "fileSize"],
      [34, "  fs.", "fs.xts", "renamePath"],
      [35, "  std.fs.", "fs.xts", "makeDirectory"],
      [36, "  fs.", "fs.xts", "removeFile"],
      [37, "  fs.", "fs.xts", "removeDirectory"],
      [38, "  const listing = fs.", "fs.xts", "listDirectory"],
      [39, "  const bounded = std.fs.", "fs.xts", "listDirectory"],
      [40, "  const meta = fs.", "fs.xts", "stat"],
      [41, "  const input = fs.", "fs.xts", "openRead"],
      [44, "async fn copyOne(src: fs.", "fs.xts", "FileStream"],
      [46, "  const chunk = await fs.", "fs.xts", "readAsync"],
      [48, "    const saved = await fs.", "fs.xts", "writeAsync"],
    ]) {
      const [target] = await vscode.commands.executeCommand("vscode.executeDefinitionProvider", doc.uri,
        new vscode.Position(line, prefix.length + 1));
      const uri = target.targetUri || target.uri;
      assert.equal(path.basename(uri.fsPath), filename);
      const declaration = await vscode.workspace.openTextDocument(uri);
      const range = target.targetSelectionRange || target.range;
      assert.equal(declaration.getText(range), name);
      if (name === "join") {
        assert.equal(declaration.lineAt(range.start.line).text.includes("middle: string"), line === 12);
      } else if (name === "readBytes") {
        assert.equal(declaration.lineAt(range.start.line).text.includes("maxBytes: usize"), line === 26);
      } else if (name === "listDirectory") {
        const signature = declaration.lineAt(range.start.line).text;
        assert.match(signature, /\): DirectoryResult/);
        assert.equal(signature.includes("maxEntries: usize"), line === 39);
      } else if (name === "writeAsync") {
        assert.match(declaration.lineAt(range.start.line).text, /length: usize/);
      } else if (line >= 32 && line <= 41) {
        assert.equal(declaration.lineAt(range.start.line).text.includes(": string"), line !== 33);
      } else if (name === "readText") {
        assert.match(declaration.lineAt(range.start.line).text, /maxBytes: usize/);
      }
    }
    for (const [line, prefix] of [[2, "  std.json."], [3, "  json."]]) {
      const [target] = await vscode.commands.executeCommand("vscode.executeDefinitionProvider", doc.uri,
        new vscode.Position(line, prefix.length + 1));
      const location = (target.targetUri || target.uri).fsPath;
      assert.equal(path.basename(location), "json.xts");
      if (result.definition) assert.equal(location, result.definition);
      result.definition = location;
    }
  } catch (error) {
    result.error = error.stack || String(error);
    throw error;
  } finally {
    fs.writeFileSync(path.join(root, "result.json"), JSON.stringify(result, null, 2) + "\n");
  }
};
