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
      "  const input = fs.createReadableStream(src);",
      "  if (input.ok) { fs.close(input.stream); }",
      "}",
      "async fn copyOne(src: fs.FileStream, dst: fs.FileStream): Promise<void> {",
      "  let buffer: Array<u8, 4096>;",
      "  const chunk = await fs.readAsync(src, buffer);",
      "  if (chunk.ok) {",
      "    const saved = await fs.writeAsync(dst, buffer, chunk.bytesRead);",
      "  }",
      "}",
      "async fn readPiece(reader: fs.FileStream): Promise<void> {",
      "  const part = await reader.read(4);",
      "  const memory = prof.memory();",
      "  const cycles = std.prof.gc();",
      "  const handles = prof.resources();",
      "}",
      "fn takeBuffer(input: bytes.Buffer): bytes.Buffer { return bytes.slice(input, 0, 3); }",
      "fn bufferSize(input: bytes.Buffer): usize {",
      "  const copied = takeBuffer(input);",
      "  return copied.length;",
      "}",
      "type Label = { readonly text: string; };",
      "fn makeLabel(i: i32): Label { return { text: `item-${i}` }; }",
      "fn labelSize(i: i32): usize {",
      "  const row = makeLabel(i);",
      "  return row.text.length;",
      "}",
      "fn localRead(value: usize): usize {",
      "  const readValue = () => value;",
      "  return readValue();",
      "}",
      "fn useReader(): usize { return localRead(42); }",
      "fn readTwice(read: () => usize): usize { return read() + read(); }",
      "fn withBytes(input: bytes.Buffer): usize {",
      "  const view = bytes.slice(input, 0, 2);",
      "  return view.length;",
      "}",
      "fn sendCallback(value: usize): usize {",
      "  const callback = () => value;",
      "  return readTwice(callback);",
      "}",
      "type Wrapped = { body: string; };",
      "fn wrapResult(read: (i: i32) => string): Wrapped { return { body: read(1) }; }",
      "fn readBody(): usize {",
      "  const reply = wrapResult(render);",
      "  return reply.body.length;",
      "}",
      "async fn stageByte(n: u8): Promise<u8> { await std.os.sleep(0); return n; }",
      "async fn waitTwice(): Promise<u8> {",
      "  const pendingByte = std.task.spawn(stageByte, 42);",
      "  const once = await pendingByte;",
      "  const twice = await pendingByte;",
      "  return twice;",
      "}",
      "fn tables(): void {",
      "  const scores = new std.collect.Map<i32, i32>();",
      "  const alias = scores;",
      "  alias.get(1);",
      "}",
      'fn render(i: i32): string { return `value-${i}`; }',
      "fn width(i: i32): usize { return render(i).length; }",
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
    result.profImport = await applyImport(await member(53, "  const memory = prof.", "memory"), "prof");
    assert.ok(await doc.save());
    result.memory = (await member(53, "  const memory = prof.", "memory")).detail;
    result.gc = (await member(54, "  const cycles = std.prof.", "gc")).detail;
    result.resources = (await member(55, "  const handles = prof.", "resources")).detail;
    assert.equal(result.memory, "memory(): MemoryStats");
    assert.equal(result.gc, "gc(): GcStats");
    assert.equal(result.resources, "resources(): ResourceStats");
    const arrowLine = source.split("\n").findIndex(line => line.includes("const readValue ="));
    const useLine = arrowLine + 3;
    const [localTarget] = await vscode.commands.executeCommand("vscode.executeDefinitionProvider", doc.uri,
      new vscode.Position(useLine, doc.lineAt(useLine).text.indexOf("localRead(") + 1));
    assert.equal((localTarget.targetUri || localTarget.uri).fsPath, doc.uri.fsPath);
    result.closureFunction = doc.getText(localTarget.targetSelectionRange || localTarget.range);
    assert.equal(result.closureFunction, "localRead");
    const hints = await vscode.commands.executeCommand("vscode.executeInlayHintProvider",
      doc.uri, doc.lineAt(arrowLine).range);
    result.closureHint = hints.find(h => h.position.line === arrowLine)?.label;
    assert.equal(result.closureHint, ": () => usize");
    const lines = source.split("\n");
    const pendingLine = lines.findIndex(line => line.includes("const pendingByte ="));
    const inferred = await vscode.commands.executeCommand("vscode.executeInlayHintProvider", doc.uri,
      new vscode.Range(doc.lineAt(pendingLine).range.start, doc.lineAt(pendingLine + 2).range.end));
    result.taskHints = inferred.filter(hint => hint.position.line >= pendingLine && hint.position.line <= pendingLine + 2)
      .sort((a, b) => a.position.line - b.position.line).map(hint => hint.label);
    assert.deepEqual(result.taskHints, [": Task<u8>", ": u8", ": u8"]);
    const wrapperLine = lines.findIndex(line => line.includes("const reply = wrapResult("));
    const [wrapped] = await vscode.commands.executeCommand("vscode.executeDefinitionProvider", doc.uri,
      new vscode.Position(wrapperLine, doc.lineAt(wrapperLine).text.indexOf("wrapResult(") + 1));
    assert.equal((wrapped.targetUri || wrapped.uri).fsPath, doc.uri.fsPath);
    result.callbackReturn = doc.getText(wrapped.targetSelectionRange || wrapped.range);
    assert.equal(result.callbackReturn, "wrapResult");
    result.callbackField = (await member(wrapperLine + 1, "  return reply.", "body")).detail;
    assert.equal(result.callbackField, "body: string");
    const borrowLine = lines.findIndex(line => line.includes("return readTwice(callback)"));
    const [borrowTarget] = await vscode.commands.executeCommand("vscode.executeDefinitionProvider", doc.uri,
      new vscode.Position(borrowLine, doc.lineAt(borrowLine).text.indexOf("readTwice(") + 1));
    assert.equal((borrowTarget.targetUri || borrowTarget.uri).fsPath, doc.uri.fsPath);
    result.borrowTarget = doc.getText(borrowTarget.targetSelectionRange || borrowTarget.range);
    assert.equal(result.borrowTarget, "readTwice");
    const lastUse = lines.findIndex(line => line.includes("return view.length;"));
    result.lastUse = (await member(lastUse, "  return view.", "length")).detail;
    assert.equal(result.lastUse, "length: usize");
    const callLine = doc.lineCount - 1;
    const row = source.split("\n").findIndex(line => line.includes("const row = makeLabel("));
    const [labelTarget] = await vscode.commands.executeCommand("vscode.executeDefinitionProvider", doc.uri,
      new vscode.Position(row, doc.lineAt(row).text.indexOf("makeLabel(") + 1));
    assert.equal((labelTarget.targetUri || labelTarget.uri).fsPath, doc.uri.fsPath);
    result.recordReturn = doc.getText(labelTarget.targetSelectionRange || labelTarget.range);
    assert.equal(result.recordReturn, "makeLabel");
    result.recordField = (await member(row + 1, "  return row.", "text")).detail;
    assert.equal(result.recordField, "text: string");
    const bufferCall = source.split("\n").findIndex(line => line.includes("const copied = takeBuffer("));
    const [bufferTarget] = await vscode.commands.executeCommand("vscode.executeDefinitionProvider", doc.uri,
      new vscode.Position(bufferCall, doc.lineAt(bufferCall).text.indexOf("takeBuffer(") + 1));
    assert.equal((bufferTarget.targetUri || bufferTarget.uri).fsPath, doc.uri.fsPath);
    result.bufferReturn = doc.getText(bufferTarget.targetSelectionRange || bufferTarget.range);
    assert.equal(result.bufferReturn, "takeBuffer");
    result.bufferLength = (await member(bufferCall + 1, "  return copied.", "length")).detail;
    assert.equal(result.bufferLength, "length: usize");
    assert.equal((bufferTarget.targetSelectionRange || bufferTarget.range).start.line, bufferCall - 2);
    result.alias = (await member(callLine - 3, "  alias.", "get")).detail;
    assert.equal(result.alias, "get(key: i32): i32 | null");
    const [render] = await vscode.commands.executeCommand("vscode.executeDefinitionProvider", doc.uri,
      new vscode.Position(callLine, doc.lineAt(callLine).text.indexOf("render(") + 1));
    assert.equal((render.targetUri || render.uri).fsPath, doc.uri.fsPath);
    result.stringReturn = doc.getText(render.targetSelectionRange || render.range);
    assert.equal(result.stringReturn, "render");
    assert.equal((render.targetSelectionRange || render.range).start.line, callLine - 1);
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
    result.createReadableStream = (await member(41, "  const input = fs.", "createReadableStream")).detail;
    assert.equal(result.createReadableStream, "createReadableStream(path: string): OpenResult");
    assert.equal((await member(44, "async fn copyOne(src: fs.", "FileStream")).kind, vscode.CompletionItemKind.Struct);
    result.readPiece = (await member(52, "  const part = await reader.", "read")).detail;
    assert.equal(result.readPiece, "read(maxBytes?: usize): Promise<BytesReadResult>");
    result.readAsync = (await member(46, "  const chunk = await fs.", "readAsync")).detail;
    assert.equal(result.readAsync, "readAsync(stream: FileStream, destination: Array<u8, N>): Promise<ChunkResult>");
    result.writeAsync = (await member(48, "    const saved = await fs.", "writeAsync")).detail;
    assert.match(result.writeAsync, /Promise<FileWriteResult> \(\+1 overload\)/);
    for (const [line, prefix, filename, name] of [
      [53, "  const memory = prof.", "prof.xts", "memory"],
      [54, "  const cycles = std.prof.", "prof.xts", "gc"],
      [55, "  const handles = prof.", "prof.xts", "resources"],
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
      [41, "  const input = fs.", "fs.xts", "createReadableStream"],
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
    const allocPath = path.join(root, "内存 分析.xts");
    fs.writeFileSync(allocPath, [
      "fn render(id: i32): string { return `item-${id}`; }",
      "fn measure(text: string): usize { return text.length; }",
      "fn main(): void { const text = render(7); std.println(measure(text)); }",
      "",
    ].join("\n"));
    const allocDoc = await vscode.workspace.openTextDocument(allocPath);
    await vscode.window.showTextDocument(allocDoc);
    const report = await vscode.commands.executeCommand("staticTs.explainAllocations");
    assert.match(report, /string-join -> caller/);
    assert.match(report, /string-result -> local/);
    result.allocationCommand = "string-result -> local";
    assert.match(report, /string-borrow -> borrowed \(none, release=caller\)/);
    result.stringBorrow = "string-borrow -> borrowed";
    assert.equal(await vscode.commands.executeCommand("staticTs.checkNoGc"), true);
    const noAllocPath = path.join(root, "无分配.xts");
    fs.writeFileSync(noAllocPath, "import * as std from \"std\";\nfn main(): void { std.println(42); }\n");
    const noAllocDoc = await vscode.workspace.openTextDocument(noAllocPath);
    await vscode.window.showTextDocument(noAllocDoc);
    assert.equal(await vscode.commands.executeCommand("staticTs.checkNoAlloc"), true);
    const rejectedPath = path.join(root, "保留.xts");
    fs.writeFileSync(rejectedPath, [
      'fn retain(n: i32): void { std.println("value-" + n); }',
      "fn main(): void { retain(3); }", "",
    ].join("\n"));
    const rejected = await vscode.workspace.openTextDocument(rejectedPath);
    await vscode.window.showTextDocument(rejected);
    assert.equal(await vscode.commands.executeCommand("staticTs.checkNoGc"), false);
    const issue = vscode.languages.getDiagnostics(rejected.uri).find(d => d.code === "no_gc_violation");
    assert.ok(issue);
    assert.equal(issue.range.start.line, 0);
    assert.equal(issue.relatedInformation[0].location.range.start.line, 1);
    result.noGc = issue.code;
    assert.equal(await vscode.commands.executeCommand("staticTs.checkNoAlloc"), false);
    const noAllocIssue = vscode.languages.getDiagnostics(rejected.uri).find(d => d.code === "no_alloc_violation");
    assert.ok(noAllocIssue);
    assert.equal(noAllocIssue.range.start.line, 0);
    assert.equal(noAllocIssue.relatedInformation[0].location.range.start.line, 1);
    result.noAlloc = noAllocIssue.code;
    await vscode.commands.executeCommand("staticTs.checkFile");
    assert.ok(!vscode.languages.getDiagnostics(rejected.uri).some(d => d.code === "no_gc_violation"));
    assert.ok(!vscode.languages.getDiagnostics(rejected.uri).some(d => d.code === "no_alloc_violation"));
  } catch (error) {
    result.error = error.stack || String(error);
    throw error;
  } finally {
    fs.writeFileSync(path.join(root, "result.json"), JSON.stringify(result, null, 2) + "\n");
  }
};
