"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { test } = require("node:test");
const { buildCompletionArguments, buildEditorQueryArguments, parseCompletionItems } = require("../completions");

const bundle = process.env.XTSC_TEST_BUNDLE;
const hasAsyncTcp = bundle && fs.existsSync(path.resolve(bundle, "sources/examples/net-async-loopback.xts"));
const hasAsyncServer = bundle && fs.existsSync(path.resolve(bundle, "sources/examples/net-async-server.xts"));
const hasHttp = bundle && fs.existsSync(path.resolve(bundle, "sources/examples/http-health-server.xts"));
const hasHttpBody = bundle && fs.existsSync(path.resolve(bundle, "sources/examples/http-kv-server.xts"));
const hasHttpRouter = bundle && fs.existsSync(path.resolve(bundle, "sources/examples/http-router-server.xts"));
const hasJwt = bundle && fs.existsSync(path.resolve(bundle, "sources/stdlib/jwt.xts"));
const httpModule = bundle && path.resolve(bundle, "sources/stdlib/http.xts");
const hasRequestLookups = hasHttpRouter && fs.readFileSync(httpModule, "utf8").includes("export fn header<T>(");
const hasHttpViews = bundle && fs.existsSync(path.resolve(bundle, "sources/examples/http-views.xts"));
const hasHttpNumbers = bundle && fs.existsSync(path.resolve(bundle, "sources/examples/http-numbers.xts"));
const hasHttpStream = bundle && fs.existsSync(path.resolve(bundle, "sources/examples/http-stream-server.xts"));
const hasBorrowedRecords = bundle && fs.existsSync(path.resolve(bundle, "sources/examples/borrowed-request.xts"));
const hasGenericRequests = bundle && fs.existsSync(path.resolve(bundle, "sources/examples/generic-results.xts"));
const hasKvSnapshot = bundle && fs.existsSync(path.resolve(bundle, "sources/examples/http-kv-snapshot.xts"));
const netModule = bundle && path.resolve(bundle, "sources/stdlib/net.xts");
const hasAsyncConnect = hasAsyncTcp && fs.readFileSync(netModule, "utf8").includes("fn connectAsync(");
const hasWriteTimeout = hasAsyncTcp && /writeAsync\([^\n]*timeoutMs: u32/.test(fs.readFileSync(netModule, "utf8"));
const hasStdRoot = bundle && fs.existsSync(path.resolve(bundle, "sources/compiler/standard.xts"));
const hasQualifiedTypes = bundle && fs.existsSync(path.resolve(bundle, "sources/stdlib/res.xts"));
const hasTime = bundle && fs.existsSync(path.resolve(bundle, "sources/stdlib/time.xts"));
const hasProf = bundle && fs.existsSync(path.resolve(bundle, "sources/stdlib/prof.xts"));
const hasPath = bundle && fs.existsSync(path.resolve(bundle, "sources/stdlib/path.xts"));
const hasBytes = bundle && fs.existsSync(path.resolve(bundle, "sources/stdlib/bytes.xts"));
const hasTextFiles = hasBytes && fs.readFileSync(path.resolve(bundle, "sources/stdlib/fs.xts"), "utf8").includes("export fn readText(");
const hasBinaryFiles = hasTextFiles &&
  fs.readFileSync(path.resolve(bundle, "sources/stdlib/fs.xts"), "utf8").includes("export fn readBytes(");
const hasFilePaths = hasBinaryFiles &&
  fs.readFileSync(path.resolve(bundle, "sources/stdlib/fs.xts"), "utf8").includes("fileSize(path: string)");
const hasDirectoryNames = hasFilePaths &&
  fs.readFileSync(path.resolve(bundle, "sources/stdlib/fs.xts"), "utf8").includes("export type DirectoryResult");
const hasStat = hasFilePaths &&
  fs.readFileSync(path.resolve(bundle, "sources/stdlib/fs.xts"), "utf8").includes("export fn stat(");
const hasStreams = hasFilePaths &&
  fs.readFileSync(path.resolve(bundle, "sources/stdlib/fs.xts"), "utf8").includes("export fn createReadableStream(");
const hasOsContext = hasPath && (process.platform === "win32" ||
  fs.readFileSync(path.resolve(bundle, "sources/stdlib/os.xts"), "utf8").includes("export fn argCount("));

// File checks report offsets into the original UTF-8 bytes. Formatting and
// completion read the LF-normalized text supplied on stdin.
function exampleSource(entry) {
  const bytes = fs.readFileSync(entry);
  return { bytes, source: bytes.toString("utf8").replaceAll("\r\n", "\n") };
}

if (bundle && fs.existsSync(path.resolve(bundle, "sources/examples/async-lifetime.xts"))) {
  test("async storage keeps task results and repeated waits typed", () => {
    const entry = fs.realpathSync(path.resolve(bundle, "sources/examples/async-lifetime.xts"));
    const { source, bytes } = exampleSource(entry);
    for (const stage of ["stage2", "stage3"]) {
      const compiler = path.resolve(bundle, stage, "xtsc");
      const run = (args, input) => {
        const proc = spawnSync(compiler, args, { input, encoding: "utf8", timeout: 10000 });
        assert.ifError(proc.error);
        assert.equal(proc.status, 0, proc.stderr || proc.stdout);
        return proc.stdout;
      };
      assert.equal(run(["fmt", "--stdin"], source), source);
      const check = JSON.parse(run(["--check", "--json", entry]));
      assert.deepEqual(check.diagnostics, []);
      assert.deepEqual(check.hints.filter(h => fs.realpathSync(h.path) === entry).map(h => h.label),
        [": u8", ": Task<u8>", ": u8", ": u8", ": Task<u8>", ": u8"]);
      const calls = check.calls.filter(c => fs.realpathSync(c.path) === entry &&
        bytes.toString("utf8", c.start, c.end).startsWith("task.spawn("));
      assert.equal(calls.length, 2);
      assert.ok(calls.every(c => fs.realpathSync(c.targetPath) === entry &&
        source.split("\n")[c.targetLine - 1].startsWith("async fn phases(") && c.returnType === "Task<u8>"));
    }
  });
}

if (bundle && fs.existsSync(path.resolve(bundle, "sources/examples/callback-return.xts"))) {
  test("indirect returns keep record fields, call targets and inferred types", () => {
    const entry = fs.realpathSync(path.resolve(bundle, "sources/examples/callback-return.xts"));
    const { source, bytes } = exampleSource(entry);
    for (const stage of ["stage2", "stage3"]) {
      const compiler = path.resolve(bundle, stage, "xtsc");
      const invoke = (args, input) => {
        const run = spawnSync(compiler, args, { input, encoding: "utf8", timeout: 10000 });
        assert.ifError(run.error);
        assert.equal(run.status, 0, run.stderr || run.stdout);
        return run.stdout;
      };
      assert.equal(invoke(["fmt", "--stdin"], source), source);
      const check = JSON.parse(invoke(["--check", "--json", entry]));
      assert.deepEqual(check.diagnostics, []);
      assert.deepEqual(check.hints.map(h => h.label), [": Reply"]);
      const offset = Buffer.byteLength(source.slice(0, source.indexOf("reply.body") + 6));
      const items = parseCompletionItems(invoke(buildCompletionArguments(entry, offset), source));
      assert.deepEqual(items.find(item => item.name === "body").signatures, ["body: string"]);
      for (const name of ["wrap", "invoke", "message"]) {
        assert.ok(check.calls.some(call => fs.realpathSync(call.path) === entry &&
          bytes.toString("utf8", call.start, call.end).startsWith(name + "(")), name);
      }
    }
  });
}

if (bundle && fs.existsSync(path.resolve(bundle, "sources/examples/borrowed-callback.xts"))) {
  test("cross-function borrowing and early release preserve XTS hints, formatting and definitions", () => {
    for (const [example, labels, calls] of [
      ["borrowed-callback", [": () => usize", ": usize", ": () => usize"], ["twice", "forward"]],
      ["last-use", [": Buffer", ": Buffer"], ["measure"]],
    ]) {
      const entry = fs.realpathSync(path.resolve(bundle, "sources/examples", example + ".xts"));
      const { source, bytes } = exampleSource(entry);
      for (const stage of ["stage2", "stage3"]) {
        const compiler = path.resolve(bundle, stage, "xtsc");
        const invoke = (args, input) => {
          const run = spawnSync(compiler, args, { input, encoding: "utf8", timeout: 10000 });
          assert.ifError(run.error);
          assert.equal(run.status, 0, run.stderr || run.stdout);
          return run.stdout;
        };
        assert.equal(invoke(["fmt", "--stdin"], source), source);
        const check = JSON.parse(invoke(["--check", "--json", entry]));
        assert.deepEqual(check.diagnostics, []);
        assert.deepEqual(check.hints.filter(h => fs.realpathSync(h.path) === entry).map(h => h.label), labels);
        if (example === "last-use") {
          for (const prefix of ["bytes", "std.bytes"]) {
            const code = source.replace("const data = bytes.from", "const data = " + prefix + ".from")
              .replace("println(measure(view));", "println(view.length);");
            const offset = Buffer.byteLength(code.slice(0, code.indexOf("view.length") + 5));
            const members = parseCompletionItems(invoke(buildCompletionArguments(entry, offset), code));
            assert.deepEqual(members.find(item => item.name === "length").signatures, ["length: usize"]);
          }
        }
        for (const name of calls) {
          const target = check.calls.find(c => fs.realpathSync(c.path) === entry && c.start === bytes.lastIndexOf(name + "("));
          assert.equal(fs.realpathSync(target.targetPath), entry);
          assert.ok(source.split("\n")[target.targetLine - 1].startsWith("fn " + name + "("));
        }
      }
    }
  });
}

if (bundle && fs.existsSync(path.resolve(bundle, "sources/examples/local-closure.xts"))) {
  test("local closures preserve inferred callable types and enclosing function targets", () => {
    const entry = fs.realpathSync(path.resolve(bundle, "sources/examples/local-closure.xts"));
    const { source, bytes } = exampleSource(entry);
    for (const stage of ["stage2", "stage3"]) {
      const compiler = path.resolve(bundle, stage, "xtsc");
      function invoke(args, input) {
        const result = spawnSync(compiler, args, { input, cwd: path.dirname(entry), encoding: "utf8", timeout: 10000 });
        assert.ifError(result.error);
        assert.equal(result.status, 0, result.stderr || result.stdout);
        return result.stdout;
      }
      assert.equal(invoke(["fmt", "--stdin"], source), source);
      const check = JSON.parse(invoke(["--check", "--json", entry]));
      assert.deepEqual(check.diagnostics, []);
      const labels = check.hints.filter(h => fs.realpathSync(h.path) === entry).map(h => h.label);
      assert.deepEqual(labels, [": usize", ": () => usize"]);
      const work = check.calls.find(c => fs.realpathSync(c.path) === entry && c.start === bytes.lastIndexOf("work()"));
      assert.equal(fs.realpathSync(work.targetPath), entry);
      assert.match(source.split("\n")[work.targetLine - 1], /^fn work\(/);
    }
  });
}

if (bundle && fs.existsSync(path.resolve(bundle, "sources/examples/record-return.xts"))) {
  test("record result storage preserves Result hints, call targets and field completions", () => {
    const entry = fs.realpathSync(path.resolve(bundle, "sources/examples/record-return.xts"));
    const { source, bytes } = exampleSource(entry);
    for (const stage of ["stage2", "stage3"]) {
      const compiler = path.resolve(bundle, stage, "xtsc");
      function invoke(args, input) {
        const result = spawnSync(compiler, args, { input, cwd: path.dirname(entry), encoding: "utf8", timeout: 10000 });
        assert.ifError(result.error);
        assert.equal(result.status, 0, result.stderr || result.stdout);
        return result.stdout;
      }
      assert.equal(invoke(["fmt", "--stdin"], source), source);
      const check = JSON.parse(invoke(["--check", "--json", entry]));
      assert.equal(check.success, true);
      assert.deepEqual(check.hints.filter(h => fs.realpathSync(h.path) === entry).map(h => h.label), [": Result<string, u8>"]);
      const call = check.calls.find(c => fs.realpathSync(c.path) === entry && c.start === bytes.indexOf("checkedLabel(i)"));
      assert.equal(fs.realpathSync(call.targetPath), entry);
      assert.match(source.split("\n")[call.targetLine - 1], /^fn checkedLabel\(/);
      const local = source.replace("const result =", "const row = label(i);\n    const result =")
        .replace("label(i).text", "row.text");
      const offset = Buffer.byteLength(local.slice(0, local.indexOf("row.text") + "row.".length));
      const items = parseCompletionItems(invoke(buildCompletionArguments(entry, offset), local));
      assert.deepEqual(items.find(item => item.name === "text").signatures, ["text: string"]);
    }
  });
}

if (bundle && fs.existsSync(path.resolve(bundle, "sources/examples/buffer-return.xts"))) {
  test("returned byte buffers preserve their inferred public type and field completions", () => {
    const entry = fs.realpathSync(path.resolve(bundle, "sources/examples/buffer-return.xts"));
    const source = fs.readFileSync(entry, "utf8").replaceAll("\r\n", "\n");
    for (const stage of ["stage2", "stage3"]) {
      const compiler = path.resolve(bundle, stage, "xtsc");
      function invoke(args, input) {
        const result = spawnSync(compiler, args, { input, cwd: path.dirname(entry), encoding: "utf8", timeout: 10000 });
        assert.ifError(result.error);
        assert.equal(result.status, 0, result.stderr || result.stdout);
        return result.stdout;
      }
      assert.equal(invoke(["fmt", "--stdin"], source), source);
      const check = JSON.parse(invoke(["--check", "--json", entry]));
      assert.ok(check.success);
      const local = check.hints.filter(h => fs.realpathSync(h.path) === entry);
      assert.deepEqual(local.map(h => h.label), Array(4).fill(": Buffer"));
      const offset = Buffer.byteLength(source.slice(0, source.indexOf("view.length") + "view.".length));
      const items = parseCompletionItems(invoke(buildCompletionArguments(entry, offset), source));
      assert.ok(items.some(item => item.name === "length"));
    }
  });
}

if (bundle && fs.existsSync(path.resolve(bundle, "sources/examples/scoped-collections.xts"))) {
  test("local collection owners and aliases preserve their specialized types and completions", () => {
    const entry = fs.realpathSync(path.resolve(bundle, "sources/examples/scoped-collections.xts"));
    const source = fs.readFileSync(entry, "utf8").replaceAll("\r\n", "\n");
    for (const stage of ["stage2", "stage3"]) {
      const compiler = path.resolve(bundle, stage, "xtsc");
      function invoke(args, input) {
        const result = spawnSync(compiler, args, { input, cwd: path.dirname(entry), encoding: "utf8", timeout: 10000 });
        assert.ifError(result.error);
        assert.equal(result.status, 0, result.stderr || result.stdout);
        return result.stdout;
      }
      assert.equal(invoke(["fmt", "--stdin"], source), source);
      const check = JSON.parse(invoke(["--check", "--json", entry]));
      assert.ok(check.success);
      assert.deepEqual(check.hints.map(h => h.label), [": Set<i32>", ": Map<i32, i32>", ": Map<i32, i32>"]);
      const offset = Buffer.byteLength(source.slice(0, source.indexOf("alias.set(") + "alias.".length));
      const items = parseCompletionItems(invoke(buildCompletionArguments(entry, offset), source));
      assert.deepEqual(items.find(item => item.name === "get").signatures, ["get(key: i32): i32 | null"]);
    }
  });
}

if (bundle && fs.existsSync(path.resolve(bundle, "sources/src/runtime/http_fetch.c"))) {
  test("native HTTP completes the server and fetch APIs for namespace aliases", (t) => {
    const directory = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-http-")));
    t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
    const input = path.join(directory, "main.xts");
    const source = 'import * as web from "http";\nfn main(): void { web.';
    const asyncFetch = fs.existsSync(path.resolve(bundle, "sources/src/runtime/http_fetch.h"));
    fs.writeFileSync(input, "fn main(): void {}\n");
    for (const stage of ["stage2", "stage3"]) {
      const compiler = path.resolve(bundle, stage, "xtsc");
      const result = spawnSync(compiler, buildCompletionArguments(input, Buffer.byteLength(source)),
        { cwd: directory, input: source, encoding: "utf8", timeout: 10000 });
      assert.ifError(result.error);
      assert.equal(result.status, 0, result.stderr || result.stdout);
      const items = new Map(parseCompletionItems(result.stdout).map(item => [item.name, item.signatures]));
      assert.deepEqual(items.get("fetch"), asyncFetch
        ? ["fetch(url: string): Promise<FetchResult>", "fetch(url: string, timeoutMs: u32): Promise<FetchResult>"]
        : ["fetch(url: string, timeoutMs?: u32): FetchResult"]);
      assert.deepEqual(items.get("createServer"), [
        "createServer(listener: TcpListener, workers: u32, handler: (data: Slice<u8>, head: RequestHead) => ServerResponse): Promise<void>",
      ]);
      if (hasHttpStream) {
        for (const [name, signature] of Object.entries(require("./http-stream-cases").signatures)) {
          assert.deepEqual(items.get(name), [signature]);
        }
      }
      const createWithBody = items.get("createServerWithBody");
      assert.deepEqual(createWithBody, hasHttpBody ? [
        "createServerWithBody(listener: TcpListener, workers: u32, handler: (data: Slice<u8>, head: RequestHead, body: Slice<u8>) => ServerResponse): Promise<void>",
      ] : undefined);
      if (hasHttpRouter) {
        assert.deepEqual(items.get("text"), ["text(body: string): Response", "text(body: string, status: u32): Response"]);
        assert.deepEqual(items.get("jsonResponse"), [
          "jsonResponse(encoded: string): Response", "jsonResponse(encoded: string, status: u32): Response",
        ]);
        assert.deepEqual(items.get("bodyText"), ["bodyText(body: Slice<u8>): DecodeUtf8Result"]);
        if (hasJwt) {
          assert.deepEqual(items.get("bearerToken"), ["bearerToken(authorization: string): string | null"]);
          assert.deepEqual(items.get("bearerUnauthorized"), ["bearerUnauthorized(invalidToken: boolean): Response"]);
          assert.deepEqual(items.get("bearerForbidden"), ["bearerForbidden(): Response"]);
        }
        if (hasRequestLookups) {
          assert.deepEqual(items.get("header"), ["header<T>(req: Request<T>, name: string): string | null"]);
          assert.deepEqual(items.get("query"), ["query<T>(req: Request<T>, name: string): string | null"]);
          if (hasHttpViews) {
            for (const name of ["headerView", "queryView"]) {
              assert.deepEqual(items.get(name), [
                `${name}<T>(req: Request<T>, name: string, visit: (value: Slice<u8>) => void): boolean`,
              ]);
            }
            if (hasHttpNumbers) {
              assert.deepEqual(items.get("paramView"), [
                "paramView<T>(req: Request<T>, visit: (value: Slice<u8>) => void): boolean",
              ]);
              for (const name of ["headerInt", "queryInt"]) {
                assert.deepEqual(items.get(name), [`${name}<T>(req: Request<T>, name: string): Result<i32, u8>`]);
              }
              assert.deepEqual(items.get("paramInt"), ["paramInt<T>(req: Request<T>): Result<i32, u8>"]);
            }
            assert.equal(items.has("httpFieldView"), false);
          }
        }
        assert.match(items.get("route")[0], /^route\(routes: .*handler: .*param: PathParam\) => Response\)/);
        if (hasBorrowedRecords) {
          assert.match(items.get("route")[1], hasGenericRequests
            ? /^route\(routes: .*handler: \(req: Request<Slice<u8>>\) => Response\)/
            : /^route\(routes: .*handler: \(req: Request\) => Response\)/);
        }
        assert.match(items.get("serveRoutes")[0], /^serveRoutes\(listener: TcpListener, workers: u32, routes: .*: Promise<boolean>$/);
      }
    }
  });
}

if (hasHttpStream) {
  test("HTTP stream snippets check and stream operations resolve to the shipped HTTP module", t => {
    const { probe, signatures } = require("./http-stream-cases");
    const { parseDefinitionTargets } = require("../definitions");
    const snippets = JSON.parse(fs.readFileSync(path.join(__dirname, "../snippets/static-ts.code-snippets"), "utf8"));
    const snippet = snippets["XTS HTTP streaming body"];
    assert.equal(snippet.prefix, "http-stream");
    const expanded = snippet.body.join("\n").replace(/\$\{\d+:([^}]+)\}/g, "$1").replace("$0", "");
    assert.match(expanded, /await std\.http\.serveStream\(listener, 2, 1048576, openBody\)/);
    const directory = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-stream-body-")));
    t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
    const file = path.join(directory, "stream.xts");
    const http = fs.realpathSync(httpModule);
    const library = fs.readFileSync(http);
    for (const stage of ["stage2", "stage3"]) {
      const compiler = path.resolve(bundle, stage, "xtsc");
      function query(args, input) {
        const run = spawnSync(compiler, args, { cwd: directory, input, encoding: "utf8", timeout: 10000 });
        assert.ifError(run.error);
        assert.equal(run.status, 0, run.stderr || run.stdout);
        return run.stdout;
      }
      for (const source of [expanded, probe]) {
        fs.writeFileSync(file, source);
        assert.deepEqual(JSON.parse(query(["--check", "--json", file])).diagnostics, []);
      }
      for (const name of Object.keys(signatures)) {
        const start = library.indexOf("fn " + name + "(");
        assert.notEqual(start, -1, name);
        const offset = Buffer.byteLength(probe.slice(0, probe.indexOf(name + "(") + 1));
        const args = buildEditorQueryArguments("--definition", file, offset);
        assert.deepEqual(parseDefinitionTargets(query(args, probe)), [
          { path: http, start: start + 3, end: start + 3 + name.length },
        ]);
      }
    }
  });
}

if (hasHttpNumbers) {
  test("HTTP numeric accessors check with the shipped decimal query snippet", t => {
    const snippets = JSON.parse(fs.readFileSync(path.join(__dirname, "../snippets/static-ts.code-snippets"), "utf8"));
    const snippet = snippets["XTS HTTP decimal query"];
    assert.equal(snippet.prefix, "http-query-int");
    const defaults = { 0: "" };
    const body = snippet.body.join("\n")
      .replace(/\$\{(\d+):([^}]+)\}/g, (_, index, value) => (defaults[index] = value))
      .replace(/\$(\d+)/g, (_, index) => defaults[index]);
    assert.ok(body.startsWith('const limit = std.http.queryInt(req, "limit");'));
    const directory = fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-http-numbers-"));
    t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
    const input = path.join(directory, "fields.xts");
    fs.writeFileSync(input, [
      "fn inspect(req: std.http.Request<i32>): void {",
      body,
      '  std.http.headerInt(req, "X-Limit");',
      "  std.http.paramInt(req);",
      "  std.http.paramView(req, visit);",
      "}",
      "fn visit(value: Slice<u8>): void { std.println(value.length); }", "",
    ].join("\n"));
    for (const stage of ["stage2", "stage3"]) {
      const compiler = path.resolve(bundle, stage, "xtsc");
      for (const source of [input, path.resolve(bundle, "sources/examples/http-numbers.xts")]) {
        const run = spawnSync(compiler, ["--check", "--json", source],
          { cwd: directory, encoding: "utf8", timeout: 10000 });
        assert.ifError(run.error);
        assert.equal(run.status, 0, run.stderr || run.stdout);
        assert.deepEqual(JSON.parse(run.stdout).diagnostics, []);
      }
    }
  });
}

if (hasJwt) {
  test("native JWT completes its HS256 verifier for namespace aliases", (t) => {
    const directory = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-jwt-")));
    t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
    const input = path.join(directory, "main.xts");
    const source = 'import * as tokens from "jwt";\nfn main(): void { tokens.';
    fs.writeFileSync(input, "fn main(): void {}\n");
    for (const stage of ["stage2", "stage3"]) {
      const compiler = path.resolve(bundle, stage, "xtsc");
      const result = spawnSync(compiler, buildCompletionArguments(input, Buffer.byteLength(source)),
        { cwd: directory, input: source, encoding: "utf8", timeout: 10000 });
      assert.ifError(result.error);
      assert.equal(result.status, 0, result.stderr || result.stdout);
      const items = new Map(parseCompletionItems(result.stdout).map(item => [item.name, item.signatures]));
      assert.deepEqual(items.get("verifyHs256"), ["verifyHs256(token: string, key: Slice<u8>, policy: VerifyPolicy): Result<VerifiedClaims, JwtError>"]);
    }
  });
}

if (hasHttpBody) {
  test("native strings completes UTF-8 APIs", (t) => {
    const directory = fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-utf8-"));
    t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
    const input = path.join(directory, "main.xts");
    const source = 'import * as text from "strings";\nfn main(): void { text.';
    for (const stage of ["stage2", "stage3"]) {
      const compiler = path.resolve(bundle, stage, "xtsc");
      const result = spawnSync(compiler, buildCompletionArguments(input, Buffer.byteLength(source)),
        { cwd: directory, input: source, encoding: "utf8", timeout: 10000 });
      assert.ifError(result.error);
      assert.equal(result.status, 0, result.stderr || result.stdout);
      const items = new Map(parseCompletionItems(result.stdout).map(({ name, signatures }) => [name, signatures]));
      assert.deepEqual(items.get("decodeUtf8"), [
        "decodeUtf8(data: Slice<u8>): DecodeUtf8Result",
        "decodeUtf8(data: Slice<u8>, start: usize, end: usize): DecodeUtf8Result",
      ]);
      assert.deepEqual(items.get("encodeUtf8Into"), hasKvSnapshot ? [
        "encodeUtf8Into(text: string, destination: Ptr<u8>, capacity: usize, offset: usize): EncodeUtf8Result",
      ] : undefined);
    }
  });
}

test("native time, OS, path, bytes and filesystem namespaces complete their public APIs", { skip: !bundle }, (t) => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-time-"));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const input = path.join(directory, "main.xts");

  for (const stage of ["stage2", "stage3"]) {
    function complete(module) {
      const source = `import * as api from "${module}";\nfn main(): void { api.`;
      const args = buildCompletionArguments(input, Buffer.byteLength(source));
      const compiler = path.resolve(bundle, stage, "xtsc");
      const result = spawnSync(compiler, args, { cwd: directory, input: source, encoding: "utf8", timeout: 10000 });
      assert.ifError(result.error);
      assert.equal(result.status, 0, result.stderr || result.stdout);
      return new Map(parseCompletionItems(result.stdout).map(({ name, signatures }) => [name, signatures]));
    }

    const time = complete("time");
    assert.deepEqual(time.get("unixMillis"), ["unixMillis(): usize"]);
    assert.deepEqual(time.get("utcIso"), ["utcIso(date: DateTime): string"]);
    assert.equal(time.has("sleepMillis"), false);
    const system = complete("os");
    assert.deepEqual(system.get("sleepMillis"), ["sleepMillis(milliseconds: usize): void"]);
    assert.ok(system.has("sleep") && system.has("runCommand") && system.has("runCommandCapture"));
    assert.equal(system.has("unixMillis"), false);
    if (hasOsContext) {
      assert.deepEqual(system.get("argCount"), ["argCount(): usize"]);
      assert.deepEqual(system.get("arg"), ["arg(index: usize): string | null"]);
      assert.deepEqual(system.get("env"), ["env(name: string): string | null"]);
      assert.deepEqual(system.get("cwd"), ["cwd(): string"]);
      assert.deepEqual(system.get("platform"), ["platform(): string"]);
    }
    if (hasPath) {
      const paths = complete("path");
      assert.deepEqual(paths.get("join"), [
        "join(left: string, right: string): string",
        "join(left: string, middle: string, right: string): string",
      ]);
      for (const name of ["normalize", "dirname", "basename", "extname"]) {
        assert.deepEqual(paths.get(name), [name + "(input: string): string"]);
      }
      assert.deepEqual(paths.get("isAbsolute"), ["isAbsolute(input: string): boolean"]);
      assert.equal(paths.has("cwd"), false);
    }
    if (hasBytes) {
      const bytes = complete("bytes");
      assert.deepEqual([...bytes.keys()], ["at", "concat", "from", "fromUtf8", "slice", "toUtf8"]);
      assert.deepEqual(bytes.get("at"), ["at(buffer: Buffer, index: usize): u8 | null"]);
      assert.deepEqual(bytes.get("concat"), ["concat(left: Buffer, right: Buffer): Buffer"]);
      assert.deepEqual(bytes.get("from"), ["from(data: Slice<u8>): Buffer"]);
      assert.deepEqual(bytes.get("fromUtf8"), ["fromUtf8(text: string): EncodeResult"]);
      assert.deepEqual(bytes.get("slice"), ["slice(buffer: Buffer, start: usize, end: usize): Buffer"]);
      assert.deepEqual(bytes.get("toUtf8"), ["toUtf8(buffer: Buffer): DecodeResult"]);
    }
    const disk = complete("fs");
    const names = ["fileSize", "listDirectory", "makeDirectory", "readFileInto",
      "removeDirectory", "removeFile", "renamePath", "writeFile"];
    if (hasTextFiles) {
      names.push("readText", "writeText");
      assert.deepEqual(disk.get("readText"), [
        "readText(path: string): TextReadResult",
        "readText(path: string, maxBytes: usize): TextReadResult",
      ]);
      assert.deepEqual(disk.get("writeText"), ["writeText(path: string, text: string): FileWriteResult"]);
    }
    if (hasBinaryFiles) {
      names.push("readBytes", "writeBytes");
      assert.deepEqual(disk.get("readBytes"), [
        "readBytes(path: string): BytesReadResult",
        "readBytes(path: string, maxBytes: usize): BytesReadResult",
      ]);
      assert.deepEqual(disk.get("writeBytes"), ["writeBytes(path: string, data: Buffer): FileWriteResult"]);
    }
    if (hasStat) {
      names.push("stat");
      assert.deepEqual(disk.get("stat"), ["stat(path: string): StatResult"]);
    }
    if (hasStreams) {
      names.push("open", "createReadWriteStream", "createReadableStream", "createWritableStream", "close", "commit", "readInto", "write", "readAsync", "writeAsync");
      assert.deepEqual(disk.get("open"), ["open(path: string, mode: string): FileOpenResult"]);
      for (const name of ["createReadableStream", "createWritableStream", "createReadWriteStream"]) {
        assert.deepEqual(disk.get(name), [name + "(path: string): OpenResult"]);
      }
      for (const name of ["commit", "close"]) {
        assert.deepEqual(disk.get(name), [name + "(stream: FileStream): FsResult"]);
      }
      assert.deepEqual(disk.get("readAsync"), [
        "readAsync(stream: FileStream, destination: Array<u8, N>): Promise<ChunkResult>",
      ]);
      assert.deepEqual(disk.get("writeAsync"), [
        "writeAsync(stream: FileStream, data: Array<u8, N>): Promise<FileWriteResult>",
        "writeAsync(stream: FileStream, data: Array<u8, N>, length: usize): Promise<FileWriteResult>",
      ]);
    }
    assert.deepEqual([...disk.keys()], names.sort());
    const paths = hasFilePaths ? ["Slice<u8>", "string"] : ["Slice<u8>"];
    assert.deepEqual(disk.get("fileSize"), paths.map(t => `fileSize(path: ${t}): FileSizeResult`));
    if (hasFilePaths) {
      for (const name of ["makeDirectory", "removeDirectory", "removeFile"]) {
        assert.deepEqual(disk.get(name), paths.map(t => `${name}(path: ${t}): FsResult`));
      }
      assert.deepEqual(disk.get("renamePath"), paths.map(t => `renamePath(source: ${t}, target: ${t}): FsResult`));
      const listings = paths.map(t =>
        `listDirectory(path: ${t}, destination: Ptr<u8>, capacity: usize): DirEntryListResult`);
      if (hasDirectoryNames) {
        listings.unshift("listDirectory(path: string): DirectoryResult",
          "listDirectory(path: string, maxEntries: usize): DirectoryResult");
      }
      assert.deepEqual(disk.get("listDirectory"), listings);
    }
    const readFile = ["readFileInto(path: Slice<u8>, destination: MutSlice<u8>): FileReadResult"];
    const writeFile = ["writeFile(path: Slice<u8>, data: Slice<u8>): FileWriteResult"];
    if (hasKvSnapshot) {
      readFile.push("readFileInto(path: Slice<u8>, destination: Ptr<u8>, capacity: usize): FileReadResult");
      writeFile.push("writeFile(path: Slice<u8>, data: Slice<u8>, length: usize): FileWriteResult");
    }
    assert.deepEqual(disk.get("readFileInto"), readFile);
    assert.deepEqual(disk.get("writeFile"), writeFile);
    assert.ok([...disk.keys()].every((name) => !system.has(name) && !time.has(name)));
    const std = complete("std");
    assert.ok(std.has("println"));
    for (const name of ["unixMillis", "utcIso", "sleepMillis", "readFileInto", "readText", "writeText",
      "fromUtf8", "toUtf8", "runCommand", "argCount", "env", "cwd", "join"]) {
      assert.equal(std.has(name), false, name);
    }
  }
});

test("native net namespace completes IPv4 and IPv6 TCP and UDP APIs", { skip: !bundle }, () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-net-"));
  try {
    const input = path.join(directory, "client.xts");
    const source = 'import * as tcp from "net";\nfn main(): void { tcp. }';
    const offset = Buffer.byteLength(source.slice(0, source.indexOf("tcp.") + 4));
    const args = buildCompletionArguments(input, offset);
    for (const stage of ["stage2", "stage3"]) {
      const compiler = path.resolve(bundle, stage, "xtsc");
      const run = spawnSync(compiler, args, { cwd: directory, input: source, encoding: "utf8", timeout: 10000 });
      assert.ifError(run.error);
      assert.equal(run.status, 0, run.stderr || run.stdout);
      const items = parseCompletionItems(run.stdout);
      if (!hasStdRoot) {
        for (const item of items) item.signatures = item.signatures.map(signature => signature.replace(/IPv([46])/g, "Ipv$1"));
      }
      const names = ["accept", "bindUdp", "close", "connect", "ipv4", "ipv6", "listen", "read", "readInto",
        "receiveFrom", "receiveFromInto", "sendTo", "write"];
      if (hasAsyncTcp) names.push("readAsync", "writeAsync");
      if (hasAsyncServer) names.push("acceptAsync");
      if (hasAsyncConnect) names.push("connectAsync");
      assert.deepEqual(items.map(({ name }) => name), names.sort());
      assert.deepEqual(items.find(({ name }) => name === "listen").signatures,
        ["listen(endpoint: Ipv4Endpoint, backlog?: i32): ListenResult",
          "listen(endpoint: Ipv6Endpoint, backlog?: i32): ListenResult"]);
      assert.deepEqual(items.find(({ name }) => name === "connect").signatures,
        ["connect(endpoint: Ipv4Endpoint): StreamResult", "connect(endpoint: Ipv6Endpoint): StreamResult"]);
      if (hasAsyncConnect) {
        assert.deepEqual(items.find(({ name }) => name === "connectAsync").signatures, [
          "connectAsync(endpoint: Ipv4Endpoint): Promise<StreamResult>",
          "connectAsync(endpoint: Ipv4Endpoint, timeoutMs: u32): Promise<StreamResult>",
          "connectAsync(endpoint: Ipv6Endpoint): Promise<StreamResult>",
          "connectAsync(endpoint: Ipv6Endpoint, timeoutMs: u32): Promise<StreamResult>",
        ]);
      }
      assert.deepEqual(items.find(({ name }) => name === "ipv6").signatures,
        ["ipv6(address: string, port: u32, scopeId?: u32): Ipv6Endpoint"]);
      assert.deepEqual(items.find(({ name }) => name === "write").signatures,
        ["write(stream: TcpStream, data: Slice<u8>, offset?: usize): WriteResult"]);
      assert.deepEqual(items.find(({ name }) => name === "bindUdp").signatures,
        ["bindUdp(endpoint: Ipv4Endpoint): UdpBindResult",
          "bindUdp(endpoint: Ipv6Endpoint): Udp6BindResult"]);
      assert.deepEqual(items.find(({ name }) => name === "sendTo").signatures,
        ["sendTo(socket: UdpSocket, data: Slice<u8>, endpoint: Ipv4Endpoint): WriteResult",
          "sendTo(socket: Udp6Socket, data: Slice<u8>, endpoint: Ipv6Endpoint): WriteResult",
          "sendTo(socket: Udp6Socket, data: Slice<u8>, endpoint: Ipv6SocketAddress): WriteResult"]);
      assert.deepEqual(items.find(({ name }) => name === "receiveFrom").signatures,
        ["receiveFrom(socket: UdpSocket, destination: Ptr<u8>, capacity: usize): DatagramReadResult",
          "receiveFrom(socket: Udp6Socket, destination: Ptr<u8>, capacity: usize): Datagram6ReadResult"]);
      assert.deepEqual(items.find(({ name }) => name === "receiveFromInto").signatures,
        ["receiveFromInto(socket: UdpSocket, destination: MutSlice<u8>): DatagramReadResult",
          "receiveFromInto(socket: Udp6Socket, destination: MutSlice<u8>): Datagram6ReadResult"]);
      assert.deepEqual(items.find(({ name }) => name === "close").signatures,
        ["close(listener: TcpListener): CloseResult", "close(stream: TcpStream): CloseResult",
          "close(socket: UdpSocket): CloseResult", "close(socket: Udp6Socket): CloseResult"]);
      if (hasAsyncTcp) {
        const reads = ["readAsync(stream: TcpStream, destination: Array<u8, N>): Promise<ReadResult>"];
        if (hasAsyncServer) reads.push("readAsync(stream: TcpStream, destination: Array<u8, N>, timeoutMs: u32): Promise<ReadResult>");
        assert.deepEqual(items.find(({ name }) => name === "readAsync").signatures, reads);
        const writes = ["writeAsync(stream: TcpStream, data: Array<u8, N>): Promise<WriteResult>"];
        if (hasHttp) writes.push("writeAsync(stream: TcpStream, data: Array<u8, N>, offset: usize): Promise<WriteResult>");
        if (hasWriteTimeout) writes.push("writeAsync(stream: TcpStream, data: Array<u8, N>, offset: usize, timeoutMs: u32): Promise<WriteResult>");
        assert.deepEqual(items.find(({ name }) => name === "writeAsync").signatures, writes);
      }
      if (hasAsyncServer) {
        assert.deepEqual(items.find(({ name }) => name === "acceptAsync").signatures,
          ["acceptAsync(listener: TcpListener): Promise<StreamResult>"]);
      }
    }
  } finally {
    fs.rmSync(directory, { recursive: true, force: true });
  }
});

test("self-hosted namespace completion preserves the Rust seed protocol", { skip: !bundle }, () => {
  const stages = ["stage2", "stage3"].map((stage) => path.resolve(bundle, stage, "xtsc"));
  const seed = process.platform === "win32"
    ? path.resolve(__dirname, "../../../target/debug/xtsc.exe")
    : path.resolve(__dirname, "../../../bootstrap/seeds/seed-v3-switch/xtsc");
  const sources = path.resolve(bundle, "sources");
  const directory = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-completion-")));
  const input = path.join(directory, "未保存.xts");
  const seedDirectory = path.join(directory, "seed");
  const forSeed = (source) => process.platform === "win32"
    ? source
    : source.replace(/\bfn(?=\s+[A-Za-z_$][\w$]*\s*\()/g, "function");

  function run(compiler, args, source, cwd = sources) {
    const result = spawnSync(compiler, args, { cwd, input: source, encoding: "utf8", timeout: 10000 });
    assert.ifError(result.error);
    return result;
  }

  function output(compiler, args, source, cwd) {
    const result = run(compiler, args, source, cwd);
    assert.equal(result.status, 0, result.stderr || result.stdout);
    assert.equal(result.stderr, "");
    return result.stdout;
  }

  function complete(document, file = input, compareSeed = true) {
    const cursor = document.indexOf("§");
    assert.notEqual(cursor, -1);
    const args = buildCompletionArguments(file, Buffer.byteLength(document.slice(0, cursor)));
    const source = document.replace("§", "");
    const results = stages.map((stage) => output(stage, args, source));
    assert.equal(results[0], results[1]);
    const items = parseCompletionItems(results[0]);
    if (!compareSeed) return items;
    const seedDocument = forSeed(document);
    const seedOffset = Buffer.byteLength(seedDocument.slice(0, seedDocument.indexOf("§")));
    const seedInput = path.join(seedDirectory, path.relative(directory, file));
    let seedItems = parseCompletionItems(output(seed, buildCompletionArguments(seedInput, seedOffset), seedDocument.replace("§", "")));
    if (hasTime && /from\s+['"]std['"]/.test(document)) {
      // The locked seed predates the split. Compare the original signatures that still belong to std.
      const moved = new Set(["formatUtc", "monotonicNanos", "sleepMillis", "unixMillis",
        "unixSecondsFromUtc", "utcFromUnixMillis", "utcFromUnixSeconds", "utcIso"]);
      seedItems = seedItems.filter(({ name }) => !moved.has(name));
    }
    const seedNames = new Set(seedItems.map(({ name }) => name));
    const shared = items.filter(({ name }) => seedNames.has(name)).map(item => {
      if (item.name === "println") {
        return { ...item, signatures: item.signatures.filter(sig => !sig.includes(" | null")) };
      }
      // The Rust seed only offers slice paths. The complete signature set
      // (including all overloads) is asserted in the native fs test above.
      if (hasFilePaths && ["fileSize", "listDirectory", "makeDirectory", "removeDirectory",
        "removeFile", "renamePath"].includes(item.name)) {
        return { ...item, signatures: item.signatures.filter(sig => !/\((path|source): string[,)]/.test(sig)) };
      }
      return item;
    });
    assert.deepEqual(shared, seedItems, document);
    return items;
  }

  try {
    const library = path.join(directory, "local library");
    fs.mkdirSync(library);
    const declarations = `
      export fn zed(): u32 { return 9; }
      export type Pair = { count: i32; };
      export fn map(items: Slice<Ptr<Array<u8, 1_024>>>): void {}
      fn hidden(): void {}
      export declare fn map(value: Ptr<u8>): i32 from "mapped";
      export fn alpha(value: i32): string { return \
\`value=\${value}\`; }
    `;
    fs.writeFileSync(path.join(library, "index.xts"), declarations);
    const seedLibrary = path.join(seedDirectory, "local library");
    fs.mkdirSync(seedLibrary, { recursive: true });
    fs.writeFileSync(path.join(seedLibrary, "index.xts"), forSeed(declarations));

    const standard = complete("import * as std from 'std'; fn main() { /* 中😀 */ std.§ }");
    const standardSource = fs.readFileSync(path.join(sources, "stdlib/std.xts"), "utf8");
    const exportedNames = [...new Set(
      [...standardSource.matchAll(/^\s*export\s+fn\s+([A-Za-z_$][A-Za-z0-9_$]*)/gm)]
        .map((match) => match[1]),
    )].sort();
    const namespaces = ["fs", "http", "json", "jwt", "net", "os", "strings", "task", "time"];
    if (fs.existsSync(path.resolve(sources, "stdlib/math.xts"))) {
      namespaces.push("math");
      const vectors = complete("fn f(v: std.math.Vec§", input, false);
      assert.deepEqual(vectors.map(item => item.name), ["Vec2", "Vec3", "Vec4"]);
      const dot = complete('import { math } from "std"; fn main(): void { math.do§ }', input, false);
      assert.deepEqual(dot.find(item => item.name === "dot").signatures, [2, 3, 4].map(
        n => `dot(a: Vec${n}, b: Vec${n}): f32`));
    }
    if (fs.existsSync(path.resolve(sources, "stdlib/window.xts"))) {
      namespaces.push("window");
      const methods = complete("std.window.key§", input, false);
      assert.deepEqual(methods.map(m => m.name), ["keyDown", "keyPressed", "keyReleased", "keys"]);
      const events = complete('import { window } from "std"; fn f(e: window.Ev§', input, false);
      assert.deepEqual(events.map(item => item.name), ["Event"]);
    }
    if (hasProf) {
      namespaces.push("prof");
      const stats = complete("std.prof.§", input, false);
      for (const [name, type] of [["memory", "MemoryStats"], ["resources", "ResourceStats"], ["gc", "GcStats"]]) {
        assert.deepEqual(stats.find(item => item.name === name).signatures, [name + "(): " + type]);
        assert.deepEqual(complete("fn f(): std.prof." + type + "§", input, false),
          [{ name: type, kind: "type", signatures: [type] }]);
      }
      assert.deepEqual(complete("fn f(prof: string) { prof.me§ }", input, false), []);
    }
    if (hasBytes) {
      namespaces.push("bytes");
      const types = ["Buffer", "EncodeResult", "DecodeResult"].map(name => ({ name, kind: "type", signatures: [name] }));
      assert.deepEqual(complete("fn read(input: std.bytes.§", input, false), types);
      assert.deepEqual(complete('import { bytes } from "std"; fn read(input: bytes.Bu§', input, false), [types[0]]);
      assert.deepEqual(complete('import * as lib from "std"; fn read(): lib.bytes.En§', input, false), [types[1]]);
      assert.deepEqual(complete("std.bytes.fr§", input, false).map(item => item.name), ["from", "fromUtf8"]);
      assert.deepEqual(complete('import { bytes } from "std"; fn f(bytes: string) { bytes.fr§ }', input, false), []);
      assert.deepEqual(complete("std.Bytes.§", input, false), []);
    }
    if (hasTextFiles) {
      assert.deepEqual(complete('import { fs } from "std"; fn read(): fs.Te§', input, false), [
        { name: "TextReadResult", kind: "type", signatures: ["TextReadResult"] },
      ]);
    }
    if (hasPath) {
      namespaces.push("path");
      const join = complete("fn main() { std.path.jo§ }", input, false);
      assert.deepEqual(join.map(item => item.name), ["join"]);
      assert.deepEqual(complete('import { path } from "std"; fn main() { path.jo§ }', input, false), join);
      assert.deepEqual(complete('import * as root from "std"; root.path.jo§', input, false), join);
      assert.deepEqual(complete('import { path } from "std"; fn f(path: string) { path.jo§ }', input, false), []);
      assert.deepEqual(complete('import { path } from "std"; fn f() { const path = 1; path.jo§ }', input, false), []);
      assert.deepEqual(complete("std.Path.§", input, false), []);
    }
    if (hasQualifiedTypes) {
      namespaces.push("collect", "res");
      const result = { name: "Result", kind: "type", signatures: ["Result<T, E>"] };
      assert.deepEqual(complete("std.res.§", input, false), [
        { name: "Option", kind: "type", signatures: ["Option<T>"] }, result,
      ]);
      assert.deepEqual(complete('import { res } from "std"; fn f(): res.R§', input, false), [result]);
      assert.deepEqual(complete('import * as lib from "std"; fn f(): lib.res.R§', input, false), [result]);
      assert.deepEqual(complete("std.result.§", input, false), []);
      assert.deepEqual(complete("new std.collect.§", input, false), [
        { name: "Map", kind: "class", signatures: ["Map<K, V>"] },
        { name: "Set", kind: "class", signatures: ["Set<K>"] },
      ]);
      assert.deepEqual(complete("fn f(ip: std.net.Ipv4E§", input, false), [
        { name: "Ipv4Endpoint", kind: "type", signatures: ["Ipv4Endpoint"] },
      ]);
    }
    assert.deepEqual(standard.filter(item => item.kind === "module").map(item => item.name), hasStdRoot ? namespaces.sort() : []);
    assert.deepEqual(standard.filter(item => item.kind !== "module").map(item => item.name), exportedNames);
    if (hasStdRoot) {
      assert.deepEqual(complete("fn main() { std.§ }"), standard);
      assert.deepEqual(complete("import { print } from 'std'; fn main() { std.§ }"), standard);
      assert.deepEqual(complete("fn main() { std.json.pa§ }"), [{ name: "parse", signatures: ["parse(text: string): ParseResult"] }]);
      assert.deepEqual(complete("import { json } from 'std'; fn main() { json.pa§ }"), complete("fn main() { std.json.pa§ }"));
      assert.deepEqual(complete("import * as root from 'std'; root.json.§"), complete("std.json.§"));
      for (const name of namespaces) {
        // The bootstrap seed predates the special await signatures in os and task.
        const direct = complete('import * as lib from "' + name + '"; lib.§', input, false);
        assert.ok(direct.length > 0, name);
        assert.deepEqual(complete("std." + name + ".§"), direct);
        assert.deepEqual(complete('import { ' + name + ' } from "std"; ' + name + '.§'), direct);
      }
      assert.deepEqual(complete("fn main() { const std = 1; std.json.§ }"), []);
      assert.deepEqual(complete("fn main() { const std = 1; std.§ }", input, false), []);
      assert.deepEqual(complete("fn main() { std.JSON.§ }"), []);
    }
    const chunkBoundary = "//" + " ".repeat(4093) + "😀\n";
    assert.deepEqual(complete(chunkBoundary + "import * as std from 'std'; std.§"), standard);
    const signatures = standard.find(({ name }) => name === "println").signatures;
    assert.equal(signatures[0], "println(): void");
    for (const type of ["string", "boolean", "number", "i32", "u32", "u8", "usize"]) {
      assert.ok(signatures.includes(`println(value: ${type} | null): void`), type);
    }
    const aliased = complete("import * as output\nfrom 'std'; fn main() { const text = `${output.printl§");
    assert.deepEqual(aliased.map(({ name }) => name), ["println"]);
    assert.deepEqual(
      complete("import * as std from 'std'; fn main() { std.pr§intln(0); }"),
      standard.filter(({ name }) => name.startsWith("pr")),
    );

    const local = complete("fn main() { lib.§; } import * as lib from './local library';");
    assert.deepEqual(local, [
      { name: "alpha", signatures: ["alpha(value: i32): string"] },
      { name: "map", signatures: ["map(items: Slice<Ptr<Array<u8, 1024>>>): void", "map(value: Ptr<u8>): i32"] },
      { name: "zed", signatures: ["zed(): u32"] },
    ]);

    const existing = path.join(library, "working.xts");
    fs.writeFileSync(existing, "fn main() {}");
    const link = path.join(directory, "link.xts");
    fs.symlinkSync(existing, link);
    const seedExisting = path.join(seedLibrary, "working.xts");
    fs.writeFileSync(seedExisting, "function main() {}");
    fs.symlinkSync(seedExisting, path.join(seedDirectory, "link.xts"));
    assert.deepEqual(complete("import * as api from './index'; fn main() { api.ma§ }", link), [local[1]]);

    for (const document of [
      ...(hasStdRoot ? [] : ["fn main() { std.§ }", "import { print } from 'std'; fn main() { std.§ }"]),
      "import * as std from './missing'; fn main() { std.§ }",
      "import * as std from 'std'; fn main() { object.std.§ }",
      "import * as std from 'std'; fn main() { // std.§\n}",
      "import * as std from 'std'; fn main() { /* std.§ */ }",
      "import * as std from 'std'; fn main() { std./* comment */§ }",
      "import * as std from 'std'; fn main() { const x = 'std.§'; }",
      "import * as std from 'std'; fn main() { const x = `std.§`; }",
      "fn main() { import * as local from 'std'; local.§ }",
    ]) {
      assert.deepEqual(complete(document), [], document);
    }

    const customStd = path.join(library, "custom std.xts");
    fs.writeFileSync(customStd, "export fn log(): void {}");
    const source = "import * as std from 'std'; std.";
    const args = buildCompletionArguments(input, Buffer.byteLength(source), ["--std", customStd]);
    for (const stage of stages) {
      assert.deepEqual(parseCompletionItems(output(stage, args, source, directory)), [
        { name: "log", signatures: ["log(): void"] },
      ]);
      // Nullable candidates must have both a concrete scalar and a string fallback.
      // The checker tries an existing nullable overload first, including optional tails.
      const replacement = path.join(library, "println.xts");
      fs.writeFileSync(replacement, [
        "export fn println(value: string): void {}",
        "export fn println(value: i32): void {}",
        "export fn println(value: i32 | null, extra?: i32): number { return 42; }",
        "export fn println(value: number): i32 { return 1; }",
        "export declare fn println(value: u8): void;",
      ].join("\n"));
      const replacementArgs = buildCompletionArguments(input, Buffer.byteLength(source), ["--std", replacement]);
      const [replacementPrint] = parseCompletionItems(output(stage, replacementArgs, source, directory));
      assert.deepEqual(replacementPrint.signatures.filter(sig => sig.includes(" | null")), [
        "println(value: i32 | null, extra?: i32): number",
        "println(value: string | null): void",
      ]);
      for (const [offset, text, expected] of [
        [1, "😀", "invalid_completion_offset"],
        [5, "😀", "invalid_completion_offset"],
        ["1844674407370955161600000", "😀", "invalid_completion_offset"],
        ["-1", "😀", "invalid_completion_offset"],
        [0, Buffer.from([0xff]), "source_read"],
        [0, Buffer.concat([Buffer.alloc(4095, 32), Buffer.from([0xf0, 0x9f, 0x98])]), "source_read"],
      ]) {
        const result = run(stage, buildCompletionArguments(input, offset), text);
        assert.equal(result.status, 2, result.stderr || result.stdout);
        assert.equal(JSON.parse(result.stdout).diagnostics[0].code, expected);
      }
    }
    assert.equal(fs.existsSync(input), false);
  } finally {
    fs.rmSync(directory, { recursive: true, force: true });
  }
});

if (hasStreams) {
  test("file methods respect access mode, borrowing, inferred aliases and prefixes", t => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "xts-file-methods-"));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    const sourcePath = path.join(dir, "example.xts");
    fs.writeFileSync(sourcePath, "fn main(): void {}\n");
    for (const stage of ["stage2", "stage3"]) {
      const compiler = path.resolve(bundle, stage, "xtsc");
      function methods(body) {
        const source = 'import { fs } from "std"; async fn main(): Promise<void> { ' + body;
        const response = spawnSync(compiler, buildCompletionArguments(sourcePath, Buffer.byteLength(source)),
          { cwd: dir, input: source, encoding: "utf8", timeout: 10000 });
        assert.equal(response.status, 0, response.stderr);
        return parseCompletionItems(response.stdout).map(item => item.name);
      }
      assert.deepEqual(methods('const r = fs.open("a", "r"); if (r.ok) { const file = r.file; file.'),
        ["close", "read", "readAll", "readInto", "stream"]);
      assert.deepEqual(methods('const r = fs.open("a", "rw"); if (r.ok) { r.file.stream.'),
        ["read", "readAll", "readInto", "write", "writeAll"]);
      assert.deepEqual(methods('const r = fs.createWritableStream("a"); if (r.ok) { r.stream.'),
        ["close", "commit", "write", "writeAll"]);
      assert.deepEqual(methods('const r = fs.createReadableStream("a"); if (r.ok) { r.stream.readA'), ["readAll"]);
    }
  });
}
