"use strict";

// Run the installed VSIX with --extensionTestsPath in a disposable workspace.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vscode = require("vscode");
const noAllocCases = require("./no-alloc-cases");
const inference = require("./nogc-inference-cases");
const stream = require("./http-stream-cases");

// Saving starts an asynchronous check. Only accept hints for this saved
// version, and fail on a wrong label instead of retrying a mismatched result.
async function hintAfterSave(doc, line) {
  const version = doc.version;
  const deadline = Date.now() + 5000;
  do {
    const hints = await vscode.commands.executeCommand("vscode.executeInlayHintProvider",
      doc.uri, doc.lineAt(line).range);
    assert.equal(doc.version, version);
    const found = hints.find(hint => hint.position.line === line);
    if (found) return found.label;
    await new Promise(resolve => setTimeout(resolve, 25));
  } while (Date.now() < deadline);
  assert.fail(`No inlay hint at line ${line + 1} after checking document version ${version}`);
}

async function graphicsProfile(root, result) {
  const file = path.join(root, "条件与图形.xts");
  const lines = [
    'import { math, window } from "std";',
    "// 模式 🎨",
    "when (feature.trace) {",
    "  fn chosen(): f32 { return 2; }",
    "} else {",
    "  fn chosen(): number { return 3; }",
    "}",
    "fn main(): void {",
    "  const selected = chosen();",
    "  const p = math.vec3(1, 2, 3);",
    "  const n = math.dot(p, p);",
    "  const keys = window.keys();",
    "  when(target.windows&&build.debug){std.println(n);}",
    "}",
  ];
  fs.writeFileSync(file, lines.join("\n") + "\n");
  const doc = await vscode.workspace.openTextDocument(file);
  await vscode.window.showTextDocument(doc);
  const settings = vscode.workspace.getConfiguration("staticTs", doc.uri);
  const initial = settings.inspect("features").workspaceValue;
  const target = vscode.ConfigurationTarget.Workspace;
  async function complete(line, word) {
    const pos = new vscode.Position(line, lines[line].indexOf(word) + word.length);
    const list = await vscode.commands.executeCommand("vscode.executeCompletionItemProvider", doc.uri, pos, ".");
    return list.items.filter(i => i.detail).map(i => i.label);
  }
  try {
    result.profiles = [];
    for (const enabled of [false, true, false]) {
      await settings.update("features", enabled ? ["trace"] : [], target);
      await vscode.commands.executeCommand("staticTs.checkFile");
      const errors = vscode.languages.getDiagnostics(doc.uri).filter(d => d.severity === vscode.DiagnosticSeverity.Error);
      assert.equal(errors.length, 0, errors.map(e => e.message).join("\n"));
      const hint = await hintAfterSave(doc, 8);
      assert.equal(hint, enabled ? ": f32" : ": number");
      const [definition] = await vscode.commands.executeCommand("vscode.executeDefinitionProvider",
        doc.uri, new vscode.Position(8, lines[8].indexOf("chosen") + 1));
      const line = (definition.targetSelectionRange || definition.range).start.line;
      assert.equal(line, enabled ? 3 : 5);
      assert.equal((await complete(2, "feature.")).includes("trace"), enabled);
      result.profiles.push({ enabled, hint, line });
    }
    assert.equal(await hintAfterSave(doc, 10), ": f32");
    assert.ok((await complete(12, "target.")).includes("windows"));
    assert.ok((await complete(12, "build.")).includes("debug"));
    assert.ok((await complete(9, "math.")).includes("vec3"));
    assert.ok((await complete(11, "window.")).includes("keys"));
    await vscode.commands.executeCommand("editor.action.formatDocument");
    assert.match(doc.getText(), /when \(target\.windows && build\.debug\) \{ std\.println\(n\); \}/);
    assert.ok(await doc.save());
    result.graphics = "f32, math, window, predicates and formatting";
  } finally {
    await settings.update("features", initial, target);
  }
}

async function readonlyPointer(root, result) {
  const file = path.join(root, "pixels.xts");
  const write = "    ptrWrite(alpha, 255);";
  fs.writeFileSync(file, [
    "fn read(p: ReadonlyPtr<u8>): void {",
    "  unsafe(() => {",
    "    const alpha = ptrOffset(p, 3);",
    write,
    "  });",
    "}", "",
  ].join("\n"));
  const doc = await vscode.workspace.openTextDocument(file);
  const editor = await vscode.window.showTextDocument(doc);
  await vscode.commands.executeCommand("staticTs.checkFile");
  const issues = () => vscode.languages.getDiagnostics(doc.uri)
    .filter(d => d.severity === vscode.DiagnosticSeverity.Error);
  assert.equal(issues().length, 1);
  const [issue] = issues();
  assert.equal(issue.code, "readonly_pointer_write");
  assert.equal(issue.range.start.line, 3);
  assert.equal(doc.getText(issue.range), "alpha");
  assert.ok(await editor.edit(edit => edit.replace(doc.lineAt(3).range, "    std.println(ptrRead(alpha));")));
  assert.ok(await doc.save());
  assert.equal(await hintAfterSave(doc, 2), ": ReadonlyPtr<u8>");
  assert.equal(issues().length, 0);
  result.readonlyPointer = "write rejected on alpha, read accepted, offset retains ReadonlyPtr<u8>";
}

async function nativeConflict(root, result) {
  const first = path.join(root, "first-native.xts");
  const other = path.join(root, "other-native.xts");
  const entry = path.join(root, "native-consumer.xts");
  fs.writeFileSync(first, '// original\nexport declare fn one(x: i32): i32 from "app_value";\n');
  const signature = 'export declare fn two(x: u32): i32 from "app_value";';
  fs.writeFileSync(other, signature + "\n");
  fs.writeFileSync(entry, 'import { one } from "./first-native";\nimport { two } from "./other-native";\nfn main(): void {}\n');
  const doc = await vscode.workspace.openTextDocument(entry);
  await vscode.window.showTextDocument(doc);
  await vscode.commands.executeCommand("staticTs.checkFile");
  const issues = () => vscode.languages.getDiagnostics(vscode.Uri.file(other))
    .filter(d => d.code === "conflicting_c_extern");
  const [issue] = issues();
  assert.equal(issues().length, 1);
  assert.equal(issue.range.start.character, signature.indexOf('"app_value"'));
  const [related] = issue.relatedInformation;
  assert.equal(related.location.uri.fsPath, first);
  assert.equal(related.location.range.start.line, 1);
  assert.match(related.message, /\bapp_value\b/);
  fs.writeFileSync(other, signature.replace("u32", "i32") + "\n");
  await vscode.commands.executeCommand("staticTs.checkFile");
  assert.equal(issues().length, 0);
  result.nativeConflict = "second link name, first declaration and repair";
}

async function layoutExpressions(root, result) {
  const config = path.join(root, "expression-config.xts");
  const file = path.join(root, "expression-view.xts");
  fs.writeFileSync(config, 'export const Title = `hello\nworld`;\nexport const Mask: u8 = 0x40;\n');
  const source = [
    'import * as cfg from "./expression-config";',
    "fn main():void {",
    " let flags:u8=0b01;",
    " flags|=cfg.Mask;",
    ' const label=flags>0?cfg.Title:"";',
    " std.println(label);",
    "}",
  ];
  fs.writeFileSync(file, source.join("\n") + "\n");
  const doc = await vscode.workspace.openTextDocument(file);
  const editor = await vscode.window.showTextDocument(doc);
  await vscode.commands.executeCommand("staticTs.checkFile");
  assert.equal(await hintAfterSave(doc, 4), ": string");
  const pos = new vscode.Position(4, source[4].indexOf("Title") + 1);
  const [target] = await vscode.commands.executeCommand("vscode.executeDefinitionProvider", doc.uri, pos);
  assert.equal((target.targetUri || target.uri).fsPath, config);
  await vscode.commands.executeCommand("editor.action.formatDocument");
  assert.match(doc.getText(), /flags \|= cfg\.Mask;/);
  assert.match(doc.getText(), /flags > 0 \? cfg\.Title : "";/);
  assert.ok(await doc.save());
  const column = doc.lineAt(2).text.indexOf("0b01") + 3;
  for (const digit of ["2", "1"]) {
    assert.ok(await editor.edit(edit => edit.replace(new vscode.Range(2, column, 2, column + 1), digit)));
    assert.ok(await doc.save());
    await vscode.commands.executeCommand("staticTs.checkFile");
    await vscode.commands.executeCommand("staticTs.lintFile");
    const errors = vscode.languages.getDiagnostics(doc.uri).filter(d => d.severity === vscode.DiagnosticSeverity.Error);
    assert.equal(errors.length, digit === "2" ? 1 : 0);
    if (errors.length) {
      assert.equal(errors[0].code, "lex_error");
      assert.ok(errors[0].range.start.isEqual(new vscode.Position(2, column)));
    }
  }
  result.expressions = "multiline constant definition, conditional hint, operator spacing and radix error recovery";
}

async function valueSwitch(root, result) {
  const keys = path.join(root, "switch-keys.xts");
  const file = path.join(root, "switch-cases.xts");
  const update = key => fs.writeFileSync(keys, 'export const Open = "' + key + '";\n');
  update("one");
  const lines = [
    'import * as actions from "./switch-keys";',
    "fn main():void {",
    ' switch("one"){',
    " case actions.Open:{std.println(1);}",
    ' case"two":{std.println(2);}',
    " default:{}",
    "}",
    "}",
  ];
  fs.writeFileSync(file, lines.join("\n") + "\n");
  const doc = await vscode.workspace.openTextDocument(file);
  await vscode.window.showTextDocument(doc);
  await vscode.commands.executeCommand("staticTs.checkFile");
  const pos = new vscode.Position(3, lines[3].indexOf("Open") + 1);
  const list = await vscode.commands.executeCommand("vscode.executeCompletionItemProvider", doc.uri, pos);
  assert.ok(list.items.some(i => i.label === "Open" && i.detail === "const Open: string"));
  const [target] = await vscode.commands.executeCommand("vscode.executeDefinitionProvider", doc.uri, pos);
  assert.equal((target.targetUri || target.uri).fsPath, keys);
  await vscode.commands.executeCommand("editor.action.formatDocument");
  assert.match(doc.getText(), /switch \("one"\) \{\r?\n    case actions\.Open: \{ std\.println\(1\); \}/);
  assert.match(doc.getText(), /case "two": \{ std\.println\(2\); \}/);
  assert.ok(await doc.save());
  for (const key of ["two", "one"]) {
    update(key);
    await vscode.commands.executeCommand("staticTs.checkFile");
    const issues = vscode.languages.getDiagnostics(doc.uri).filter(d => d.code === "duplicate_switch_case");
    assert.equal(issues.length, key === "two" ? 1 : 0);
    if (issues.length) assert.equal(issues[0].range.start.line, 4);
  }
  result.valueSwitch = "case completion and definition, formatting, same-size dependency edits and diagnostics";
}

async function nativeReturn(root, result) {
  const api = path.join(root, "host-text.xts");
  const caller = path.join(root, "host-caller.xts");
  fs.writeFileSync(api, 'export declare fn title(n: i32): copy string from "app_title";\n');
  const line = "    const label = api.title(1);";
  fs.writeFileSync(caller, ['import * as api from "./host-text";', "fn main(): void {",
    "  unsafe(() => {", line, "    std.println(label);", "  });", "}", ""].join("\n"));
  const doc = await vscode.workspace.openTextDocument(caller);
  await vscode.window.showTextDocument(doc);
  await vscode.commands.executeCommand("staticTs.checkFile");
  const pos = new vscode.Position(3, line.indexOf("title") + 2);
  const items = await vscode.commands.executeCommand("vscode.executeCompletionItemProvider", doc.uri, pos);
  const item = items.items.find(c => c.label === "title" && c.detail);
  assert.equal(item?.detail, "title(n: i32): copy string");
  assert.equal(await hintAfterSave(doc, 3), ": string");
  const report = await vscode.commands.executeCommand("staticTs.explainAllocations");
  assert.match(report, /native-string-copy -> local/);
  const source = await vscode.workspace.openTextDocument(api);
  const editor = await vscode.window.showTextDocument(source);
  await editor.edit(edit => edit.replace(source.lineAt(0).range, "export declare fn title(n: i32): copy   i32;"));
  await vscode.commands.executeCommand("editor.action.formatDocument");
  assert.match(source.getText(), /copy i32;/);
  assert.ok(await source.save());
  await vscode.commands.executeCommand("staticTs.checkFile");
  assert.ok(vscode.languages.getDiagnostics(source.uri).some(d => d.code === "invalid_native_copy"));
  result.nativeReturn = "copy string signature, inferred string, local result, formatting and diagnostics";
}

async function nativeBorrow(root, result) {
  const reader = path.join(root, "reader.xts");
  const caller = path.join(root, "native-borrow.xts");
  const writeReader = prefix => fs.writeFileSync(reader,
    'export declare fn readLen(' + prefix + 'text: string): usize from "read_len";\n');
  writeReader("borrow ");
  const line = '  unsafe(() => { std.println(api.readLen("value-" + 7)); });';
  fs.writeFileSync(caller, ['import * as api from "./reader";', "fn main(): void {", line, "}", ""].join("\n"));
  const doc = await vscode.workspace.openTextDocument(caller);
  await vscode.window.showTextDocument(doc);
  await vscode.commands.executeCommand("staticTs.checkFile");
  const pos = new vscode.Position(2, line.indexOf("readLen") + 2);
  const items = await vscode.commands.executeCommand("vscode.executeCompletionItemProvider", doc.uri, pos);
  const item = items.items.find(c => c.label === "readLen" && c.detail);
  assert.equal(item?.detail, "readLen(borrow text: string): usize");
  const [target] = await vscode.commands.executeCommand("vscode.executeDefinitionProvider", doc.uri, pos);
  assert.equal((target.targetUri || target.uri).fsPath, reader);
  for (const [prefix, storage] of [["borrow ", "local"], ["       ", "managed"]]) {
    writeReader(prefix);
    const report = await vscode.commands.executeCommand("staticTs.explainAllocations");
    assert.ok(report.includes("string-join -> " + storage), report);
    assert.match(report, /native-call -> unknown/);
  }
  writeReader("borrow ");
  const api = await vscode.workspace.openTextDocument(reader);
  const editor = await vscode.window.showTextDocument(api);
  await editor.edit(edit => edit.replace(api.lineAt(0).range, 'declare fn readLen(borrow   text:usize): usize;'));
  await vscode.commands.executeCommand("editor.action.formatDocument");
  assert.match(api.getText(), /readLen\(borrow text: usize\)/);
  assert.ok(await api.save());
  await vscode.commands.executeCommand("staticTs.checkFile");
  assert.ok(vscode.languages.getDiagnostics(api.uri).some(d => d.code === "invalid_native_borrow"));
  result.nativeBorrow = "native signature, definition, per-argument storage, formatting and diagnostics";
}

async function moduleConstants(root, result) {
  const limits = path.join(root, "views.xts");
  const file = path.join(root, "slots.xts");
  const update = count => fs.writeFileSync(limits,
    "// 视图 🎨\nconst hidden = 7;\nexport const ViewCount: usize = " + count + ";\n");
  update(2);
  const lines = [
    'import * as views from "./views";',
    "const Count = views.ViewCount;",
    "fn main(): void {",
    "  const slots: Array<i32, views.ViewCount> = [1, 2];",
    "  std.println(Count);",
    "}",
  ];
  fs.writeFileSync(file, lines.join("\n") + "\n");
  const doc = await vscode.workspace.openTextDocument(file);
  await vscode.window.showTextDocument(doc);
  await vscode.commands.executeCommand("staticTs.checkFile");
  assert.equal(await hintAfterSave(doc, 1), ": usize");
  for (const line of [1, 3]) {
    const start = lines[line].indexOf("ViewCount");
    const pos = new vscode.Position(line, start + 1);
    const list = await vscode.commands.executeCommand("vscode.executeCompletionItemProvider", doc.uri, pos);
    const item = list.items.find(i => i.label === "ViewCount" && i.detail);
    assert.ok(item, "missing exported constant at line " + (line + 1));
    assert.equal(item.kind, vscode.CompletionItemKind.Constant);
    assert.equal(item.detail, "const ViewCount: usize");
    const [target] = await vscode.commands.executeCommand("vscode.executeDefinitionProvider", doc.uri, pos);
    assert.equal((target.targetUri || target.uri).fsPath, limits);
    const range = target.targetSelectionRange || target.range;
    assert.equal(range.start.line, 2);
    assert.equal(range.start.character, 13);
  }
  for (const count of [3, 2]) {
    update(count);
    await vscode.commands.executeCommand("staticTs.checkFile");
    const issues = vscode.languages.getDiagnostics(doc.uri).filter(d => d.code === "invalid_array");
    assert.equal(issues.length, count === 3 ? 1 : 0);
  }
  result.constants = "completion, definition, inferred type and changed array bound";
}

async function recordArrays(root, result) {
  const data = path.join(root, "entries.xts");
  const entry = path.join(root, "table.xts");
  fs.writeFileSync(data, [
    "export type Entry = { title: string; page: i32; };",
    'export const rows: Array<Entry> = [{ title: "首页", page: 1 }, { title: "设置", page: 2 },];',
  ].join("\n") + "\n");
  const lines = [
    'import * as ui from "./entries";',
    "fn main(): void {",
    "  let slots: Array<i32 | null, ui.rows.length>;",
    "  const name = ui.rows[1].title;",
    "  std.println(name);",
    "}",
  ];
  fs.writeFileSync(entry, lines.join("\n") + "\n");
  const doc = await vscode.workspace.openTextDocument(entry);
  await vscode.window.showTextDocument(doc);
  await vscode.commands.executeCommand("staticTs.checkFile");
  assert.equal(await hintAfterSave(doc, 3), ": string");
  for (const [name, detail, kind, line] of [
    ["rows", "const rows: Array<Entry, 2>", vscode.CompletionItemKind.Constant, 1],
    ["title", "title: string", vscode.CompletionItemKind.Field, 0],
  ]) {
    const pos = new vscode.Position(3, lines[3].indexOf(name) + 1);
    const list = await vscode.commands.executeCommand("vscode.executeCompletionItemProvider", doc.uri, pos);
    const item = list.items.find(i => i.label === name && i.detail === detail);
    assert.ok(item, "missing completion " + detail);
    assert.equal(item.kind, kind);
    const [target] = await vscode.commands.executeCommand("vscode.executeDefinitionProvider", doc.uri, pos);
    assert.equal((target.targetUri || target.uri).fsPath, data);
    assert.equal((target.targetSelectionRange || target.range).start.line, line);
  }
  result.recordArrays = "table length, field completion and definition across imports";
}

exports.run = async function () {
  const folder = vscode.workspace.workspaceFolders[0].uri.fsPath;
  const root = fs.mkdtempSync(path.join(folder, "xts-std-"));
  const result = { vscode: vscode.version };
  try {
    const extension = vscode.extensions.getExtension("static-ts.static-ts-vscode");
    await extension.activate();
    result.extension = extension.packageJSON.version;
    const file = path.join(root, "标准库.xts");
    result.compiler = vscode.workspace.getConfiguration("staticTs", vscode.Uri.file(file)).get("compilerPath");
    // A user installation links the command to a versioned stage2 folder.
    // Detect capabilities relative to that folder, matching the driver.
    const sources = result.compiler && fs.existsSync(result.compiler)
      ? path.resolve(path.dirname(fs.realpathSync(result.compiler)), "../sources")
      : undefined;
    const hasHttpStream = sources && fs.existsSync(path.join(sources, "examples/http-stream-server.xts"));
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
      "fn visitField(value: Slice<u8>): void { std.println(value.length); }",
      "fn fields(req: std.http.Request<Slice<u8>>): void {",
      '  std.http.headerView(req, "X-Tag", visitField);',
      '  std.http.queryView(req, "q", visitField);',
      "  std.http.paramView(req, visitField);",
      '  std.http.headerInt(req, "X-Limit");',
      '  std.http.queryInt(req, "limit");',
      "  std.http.paramInt(req);",
      "}",
      ...(hasHttpStream ? stream.probe.split("\n") : []),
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
    result.closureHint = await hintAfterSave(doc, arrowLine);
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
    const namedView = "(req: Request<T>, name: string, visit: (value: Slice<u8>) => void): boolean";
    const namedInt = "(req: Request<T>, name: string): Result<i32, u8>";
    const fieldSignatures = {
      headerView: namedView,
      queryView: namedView,
      paramView: "(req: Request<T>, visit: (value: Slice<u8>) => void): boolean",
      headerInt: namedInt,
      queryInt: namedInt,
      paramInt: "(req: Request<T>): Result<i32, u8>",
    };
    async function verifyHttpMember(name, signature) {
      const line = lines.findIndex(row => row.includes("std.http." + name + "("));
      assert.ok(line >= 0, name);
      const prefix = lines[line].slice(0, lines[line].indexOf(name + "("));
      result[name] = (await member(line, prefix, name)).detail;
      assert.equal(result[name], signature);
      const [target] = await vscode.commands.executeCommand("vscode.executeDefinitionProvider", doc.uri,
        new vscode.Position(line, prefix.length + 1));
      const uri = target.targetUri || target.uri;
      assert.equal(path.basename(uri.fsPath), "http.xts");
      const declaration = await vscode.workspace.openTextDocument(uri);
      assert.equal(declaration.getText(target.targetSelectionRange || target.range), name);
    }
    for (const [name, signature] of Object.entries(fieldSignatures)) {
      await verifyHttpMember(name, `${name}<T>${signature}`);
    }
    if (hasHttpStream) {
      for (const [name, signature] of Object.entries(stream.signatures)) {
        await verifyHttpMember(name, signature);
      }
    }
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
    fs.writeFileSync(noAllocPath, noAllocCases.bounded);
    const noAllocDoc = await vscode.workspace.openTextDocument(noAllocPath);
    await vscode.window.showTextDocument(noAllocDoc);
    assert.equal(await vscode.commands.executeCommand("staticTs.checkNoAlloc"), true);
    const unknownPath = path.join(root, "未知长度.xts");
    fs.writeFileSync(unknownPath, noAllocCases.unknown);
    const unknown = await vscode.workspace.openTextDocument(unknownPath);
    await vscode.window.showTextDocument(unknown);
    assert.equal(await vscode.commands.executeCommand("staticTs.checkNoAlloc"), false);
    const unknownIssue = vscode.languages.getDiagnostics(unknown.uri).find(d => d.code === "no_alloc_violation");
    assert.ok(unknownIssue);
    assert.equal(unknownIssue.range.start.line, 2);
    assert.equal(unknownIssue.relatedInformation[0].location.range.start.line, 5);
    result.boundedText = "accepted";
    result.unboundedText = unknownIssue.code;
    await vscode.commands.executeCommand("staticTs.checkFile");
    const ownedPath = path.join(root, "动态 文本.xts");
    fs.writeFileSync(ownedPath, noAllocCases.owned());
    const owned = await vscode.workspace.openTextDocument(ownedPath);
    await vscode.window.showTextDocument(owned);
    const ownedReport = await vscode.commands.executeCommand("staticTs.explainAllocations");
    assert.match(ownedReport, /string-result -> caller/);
    assert.match(ownedReport, /string-result -> local/);
    assert.equal(await vscode.commands.executeCommand("staticTs.checkNoAlloc"), false);
    const ownedIssue = vscode.languages.getDiagnostics(owned.uri).find(d => d.code === "no_alloc_violation");
    assert.ok(ownedIssue);
    assert.equal(await vscode.commands.executeCommand("staticTs.checkNoGc"), true);
    assert.ok(!vscode.languages.getDiagnostics(owned.uri).some(d => d.code === "no_alloc_violation"));
    result.ownedText = { noGc: "accepted", noAlloc: ownedIssue.code, destinations: ["caller", "local"] };
    const contractPath = path.join(root, "回调契约.xts");
    fs.writeFileSync(contractPath, [
      "nogc fn identity(value: i32): i32 { return value; }",
      "nogc fn apply(visit: nogc (value: i32) => i32): i32 { return visit(42); }",
      "fn main(): void { std.println(apply(identity)); }", "",
    ].join("\n"));
    const contract = await vscode.workspace.openTextDocument(contractPath);
    await vscode.window.showTextDocument(contract);
    assert.equal(await vscode.commands.executeCommand("staticTs.checkNoGc"), true);
    const [identity] = await vscode.commands.executeCommand("vscode.executeDefinitionProvider", contract.uri,
      new vscode.Position(2, contract.lineAt(2).text.indexOf("identity") + 1));
    const identityRange = identity.targetSelectionRange || identity.range;
    assert.equal(identityRange.start.line, 0);
    result.nogcDefinition = contract.getText(identityRange);
    assert.equal(result.nogcDefinition, "identity");

    const opsPath = path.join(root, "ops.xts");
    const inferencePath = path.join(root, "推导契约.xts");
    fs.writeFileSync(opsPath, inference.safe);
    fs.writeFileSync(inferencePath, inference.accepted);
    const usage = await vscode.workspace.openTextDocument(inferencePath);
    await vscode.window.showTextDocument(usage);
    assert.equal(await vscode.commands.executeCommand("staticTs.checkNoGc"), true);
    const aliasHint = await hintAfterSave(usage, 3);
    assert.equal(aliasHint, ": (arg1: i32) => i32");
    const members = await vscode.commands.executeCommand("vscode.executeCompletionItemProvider", usage.uri,
      new vscode.Position(3, "  const alias = ops.".length), ".");
    const signature = members.items.find(i => i.label === "step" && i.detail)?.detail;
    assert.equal(signature, "step(value: i32): i32");

    // Recheck the unchanged caller after a dependency-only edit, then repair it.
    const opsUri = vscode.Uri.file(opsPath);
    fs.writeFileSync(opsPath, inference.unsafe);
    await vscode.commands.executeCommand("staticTs.checkFile");
    const badBody = vscode.languages.getDiagnostics(opsUri).find(d => d.code === "no_gc_violation");
    assert.ok(badBody);
    fs.writeFileSync(opsPath, inference.safe);
    await vscode.commands.executeCommand("staticTs.checkFile");
    assert.ok(!vscode.languages.getDiagnostics(opsUri).some(d => d.code === "no_gc_violation"));
    assert.equal(await hintAfterSave(usage, 3), aliasHint);

    const erasedPath = path.join(root, "显式降级.xts");
    fs.writeFileSync(erasedPath, inference.erased);
    const erased = await vscode.workspace.openTextDocument(erasedPath);
    await vscode.window.showTextDocument(erased);
    await vscode.commands.executeCommand("staticTs.checkFile");
    const badArgument = vscode.languages.getDiagnostics(erased.uri).find(d => d.code === "argument_type");
    assert.ok(badArgument);
    assert.equal(badArgument.range.start.line, 4);
    result.nogcInference = { signature, aliasHint, invalid: badBody.code, erased: badArgument.code };

    const violationPath = path.join(root, "普通检查契约.xts");
    fs.writeFileSync(violationPath, [
      "nogc fn invoke(cb: () => void): void { cb(); }",
      "fn main(): void {}", "",
    ].join("\n"));
    const violation = await vscode.workspace.openTextDocument(violationPath);
    await vscode.window.showTextDocument(violation);
    await vscode.commands.executeCommand("staticTs.checkFile");
    const indirect = vscode.languages.getDiagnostics(violation.uri).find(d => d.code === "no_gc_violation");
    assert.ok(indirect);
    assert.equal(indirect.range.start.line, 0);
    result.nogcContract = indirect.code;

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
    if (sources && fs.existsSync(path.join(sources, "stdlib/window.xts"))) {
      await graphicsProfile(root, result);
    }
    if (sources && fs.existsSync(path.join(sources, "examples/module-constants.xts"))) {
      await moduleConstants(root, result);
    }
    if (sources && fs.existsSync(path.join(sources, "examples/record-arrays.xts"))) {
      await recordArrays(root, result);
    }
    if (sources && fs.existsSync(path.join(sources, "examples/native-borrow/reader.c"))) {
      await nativeBorrow(root, result);
    }
    if (sources && fs.existsSync(path.join(sources, "examples/native-return/host.c"))) {
      await nativeReturn(root, result);
    }
    if (sources && fs.existsSync(path.join(sources, "examples/value-switch.xts"))) {
      await valueSwitch(root, result);
    }
    if (sources && fs.existsSync(path.join(sources, "examples/expressions.xts"))) {
      await layoutExpressions(root, result);
    }
    if (sources && fs.readFileSync(path.join(sources, "compiler/driver.xts"), "utf8").includes("--emit=import-header")) {
      await nativeConflict(root, result);
    }
    if (sources && fs.existsSync(path.join(sources, "examples/readonly-pointer.xts"))) {
      await readonlyPointer(root, result);
    }
  } catch (error) {
    result.error = error.stack || String(error);
    throw error;
  } finally {
    fs.writeFileSync(path.join(root, "result.json"), JSON.stringify(result, null, 2) + "\n");
  }
};
