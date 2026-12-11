"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { test } = require("node:test");
const { buildCompletionArguments, parseCompletionItems } = require("../completions");

const bundle = process.env.XTSC_TEST_BUNDLE;
const hasAsyncTcp = bundle && fs.existsSync(path.resolve(bundle, "sources/examples/net-async-loopback.xts"));
const hasAsyncServer = bundle && fs.existsSync(path.resolve(bundle, "sources/examples/net-async-server.xts"));
const hasHttp = bundle && fs.existsSync(path.resolve(bundle, "sources/examples/http-health-server.xts"));
const hasHttpBody = bundle && fs.existsSync(path.resolve(bundle, "sources/examples/http-kv-server.xts"));
const hasHttpRouter = bundle && fs.existsSync(path.resolve(bundle, "sources/examples/http-router-server.xts"));
const hasJwt = bundle && fs.existsSync(path.resolve(bundle, "sources/stdlib/jwt.xts"));
const httpModule = bundle && path.resolve(bundle, "sources/stdlib/http.xts");
const hasRequestLookups = hasHttpRouter && fs.readFileSync(httpModule, "utf8").includes("export fn header<T>(");
const hasBorrowedRecords = bundle && fs.existsSync(path.resolve(bundle, "sources/examples/borrowed-request.xts"));
const hasGenericRequests = bundle && fs.existsSync(path.resolve(bundle, "sources/examples/generic-results.xts"));
const hasKvSnapshot = bundle && fs.existsSync(path.resolve(bundle, "sources/examples/http-kv-snapshot.xts"));
const netModule = bundle && path.resolve(bundle, "sources/stdlib/net.xts");
const hasWriteTimeout = hasAsyncTcp && /writeAsync\([^\n]*timeoutMs: u32/.test(fs.readFileSync(netModule, "utf8"));
const hasTime = bundle && fs.existsSync(path.resolve(bundle, "sources/stdlib/time.xts"));

if (bundle && fs.existsSync(path.resolve(bundle, "sources/src/runtime/http_fetch.c"))) {
  test("native HTTP completes the server and fetch APIs for namespace aliases", (t) => {
    const directory = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-http-")));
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

if (hasJwt) {
  test("native JWT completes its HS256 verifier for namespace aliases", (t) => {
    const directory = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-jwt-")));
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

test("native time, OS and filesystem namespaces complete their public APIs", { skip: !bundle }, (t) => {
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
    const disk = complete("fs");
    assert.deepEqual([...disk.keys()], ["fileSize", "listDirectory", "makeDirectory", "readFileInto",
      "removeDirectory", "removeFile", "renamePath", "writeFile"]);
    assert.deepEqual(disk.get("fileSize"), ["fileSize(path: Slice<u8>): FileSizeResult"]);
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
    for (const name of ["unixMillis", "utcIso", "sleepMillis", "readFileInto", "runCommand"]) {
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
      const names = ["accept", "bindUdp", "close", "connect", "ipv4", "ipv6", "listen", "read", "readInto",
        "receiveFrom", "receiveFromInto", "sendTo", "write"];
      if (hasAsyncTcp) names.push("readAsync", "writeAsync");
      if (hasAsyncServer) names.push("acceptAsync");
      assert.deepEqual(items.map(({ name }) => name), names.sort());
      assert.deepEqual(items.find(({ name }) => name === "listen").signatures,
        ["listen(endpoint: IPv4Endpoint, backlog?: i32): ListenResult",
          "listen(endpoint: IPv6Endpoint, backlog?: i32): ListenResult"]);
      assert.deepEqual(items.find(({ name }) => name === "connect").signatures,
        ["connect(endpoint: IPv4Endpoint): StreamResult", "connect(endpoint: IPv6Endpoint): StreamResult"]);
      assert.deepEqual(items.find(({ name }) => name === "ipv6").signatures,
        ["ipv6(address: string, port: u32, scopeId?: u32): IPv6Endpoint"]);
      assert.deepEqual(items.find(({ name }) => name === "write").signatures,
        ["write(stream: TcpStream, data: Slice<u8>, offset?: usize): WriteResult"]);
      assert.deepEqual(items.find(({ name }) => name === "bindUdp").signatures,
        ["bindUdp(endpoint: IPv4Endpoint): UdpBindResult",
          "bindUdp(endpoint: IPv6Endpoint): Udp6BindResult"]);
      assert.deepEqual(items.find(({ name }) => name === "sendTo").signatures,
        ["sendTo(socket: UdpSocket, data: Slice<u8>, endpoint: IPv4Endpoint): WriteResult",
          "sendTo(socket: Udp6Socket, data: Slice<u8>, endpoint: IPv6Endpoint): WriteResult",
          "sendTo(socket: Udp6Socket, data: Slice<u8>, endpoint: IPv6SocketAddress): WriteResult"]);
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
  const seed = path.resolve(__dirname, "../../../bootstrap/seeds/seed-v3-switch/xtsc");
  const sources = path.resolve(bundle, "sources");
  const directory = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "xts-editor-completion-")));
  const input = path.join(directory, "未保存.xts");
  const seedDirectory = path.join(directory, "seed");
  const forSeed = (source) => source.replace(/\bfn(?=\s+[A-Za-z_$][\w$]*\s*\()/g, "function");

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

  function complete(document, file = input) {
    const cursor = document.indexOf("§");
    assert.notEqual(cursor, -1);
    const args = buildCompletionArguments(file, Buffer.byteLength(document.slice(0, cursor)));
    const source = document.replace("§", "");
    const results = stages.map((stage) => output(stage, args, source));
    assert.equal(results[0], results[1]);
    const items = parseCompletionItems(results[0]);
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
    const shared = items.filter(({ name }) => seedNames.has(name)).map(item => item.name === "println"
      ? { ...item, signatures: item.signatures.filter(sig => !sig.includes(" | null")) }
      : item);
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
    assert.deepEqual(standard.map(({ name }) => name), exportedNames);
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
      "fn main() { std.§ }",
      "import { print } from 'std'; fn main() { std.§ }",
      "import * as std from './missing'; fn main() { std.§ }",
      "import * as std from 'std'; fn main() { object.std.§ }",
      "import * as std from 'std'; fn main() { // std.§\n}",
      "import * as std from 'std'; fn main() { /* std.§ */ }",
      "import * as std from 'std'; fn main() { std./* comment */§ }",
      "import * as std from 'std'; fn main() { const x = 'std.§'; }",
      "import * as std from 'std'; fn main() { const x = `std.§`; }",
      "fn main() { import * as std from 'std'; std.§ }",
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
