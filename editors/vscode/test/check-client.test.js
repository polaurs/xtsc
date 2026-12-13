"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { spawn } = require("node:child_process");
const test = require("node:test");

const {
  CheckClient,
  CheckServerUnavailable,
} = require("../check-client");

function spawnScript(script, args, options) {
  return spawn(process.execPath, [script, ...args], options);
}

function fakeCompiler(root, mode, log) {
  const script = path.join(root, `fake-check-server-${mode}.js`);
  fs.writeFileSync(
    script,
    `"use strict";
const fs = require("node:fs");
const log = ${JSON.stringify(log)};
fs.appendFileSync(log, "start\\n");
const mode = ${JSON.stringify(mode)};
if (mode === "unsupported") {
  process.stderr.write("check-server is not supported\\n");
  process.exit(2);
}
process.stdout.write("XTS-CHECK-SERVER 2\\n");
let pending = "";
let requests = 0;
process.stdin.setEncoding("utf8");
process.stdin.on("data", (chunk) => {
  pending += chunk;
  while (true) {
    const newline = pending.indexOf("\\n");
    if (newline < 0) break;
    const header = pending.slice(0, newline);
    pending = pending.slice(newline + 1);
    const [request, id, encoded] = header.split(" ");
    if (!request || !id || !encoded) continue;
    requests++;
    fs.appendFileSync(log, "request " + requests + "\\n");
    if (mode === "timeout") continue;
    if (mode === "partial") {
      process.stdout.write(id + " 1024\\n{");
      continue;
    }
    const payload = mode === "schema"
      ? JSON.stringify({ version: 1, success: true })
      : JSON.stringify({
        version: 1,
        success: true,
        diagnostics: [],
        hints: [],
      });
    process.stdout.write(id + " " + Buffer.byteLength(payload) + "\\n");
    process.stdout.write(payload + "\\n");
  }
});
`,
  );
  return script;
}

// Dispose all child processes before removing their working directories.
// Windows can retain the directory handle briefly after termination.
const workspaces = [];
test.after(async () => {
  for (const root of workspaces) {
    await fs.promises.rm(root, { recursive: true, force: true, maxRetries: 5 });
  }
});

function temporaryDirectory(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "xtsc-check-client-"));
  workspaces.push(root);
  const log = path.join(root, "server.log");
  fs.writeFileSync(log, "");
  process.env.CHECK_SERVER_LOG = log;
  t.after(() => {
    delete process.env.CHECK_SERVER_LOG;
  });
  return { root, log };
}

async function waitFor(predicate, timeoutMs = 10000) {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    if (predicate()) {
      return;
    }
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
  throw new Error("timed out waiting for condition");
}

test(
  "reuses one check server across requests and restarts after a compiler change",
  async (t) => {
    const { root, log } = temporaryDirectory(t);
    const compiler = fakeCompiler(root, "ok", log);
    let fingerprint = 1;
    const client = new CheckClient({
      spawnProcess: spawnScript,
      stat: () => ({ size: 10, mtimeMs: fingerprint }),
    });
    t.after(() => client.dispose());

    const first = await client.check({
      command: compiler,
      cwd: root,
      filePath: path.join(root, "first.xts"),
    });
    const second = await client.check({
      command: compiler,
      cwd: root,
      filePath: path.join(root, "second.xts"),
    });
    assert.equal(first.transport, "server");
    assert.equal(second.code, 0);
    assert.equal(
      fs.readFileSync(log, "utf8").split("\n").filter((line) => line === "start").length,
      1,
    );

    fingerprint = 2;
    await client.check({
      command: compiler,
      cwd: root,
      filePath: path.join(root, "third.xts"),
    });
    assert.equal(
      fs.readFileSync(log, "utf8").split("\n").filter((line) => line === "start").length,
      2,
    );
  },
);

test("fingerprints the resolved PATH compiler rather than its command name", (t) => {
  const { root } = temporaryDirectory(t);
  const compiler = path.join(root, "xtsc");
  fs.writeFileSync(compiler, "first\n");
  const client = new CheckClient({
    pathEnv: root,
    platform: "darwin",
  });
  t.after(() => client.dispose());

  const first = client.compilerFingerprint("xtsc", root);
  fs.writeFileSync(compiler, "second build with a different size\n");
  const second = client.compilerFingerprint("xtsc", root);

  assert.notEqual(first, second);
  assert.match(first, /^\d+:\d+:\d+:/);
});

test(
  "remembers an unsupported compiler without spawning it for every check",
  async (t) => {
    const { root, log } = temporaryDirectory(t);
    const compiler = fakeCompiler(root, "unsupported", log);
    const client = new CheckClient({
      spawnProcess: spawnScript,
      stat: () => ({ size: 10, mtimeMs: 1 }),
    });
    t.after(() => client.dispose());

    await assert.rejects(
      client.check({
        command: compiler,
        cwd: root,
        filePath: path.join(root, "first.xts"),
      }),
      (error) => error instanceof CheckServerUnavailable && error.attempted,
    );
    await assert.rejects(
      client.check({
        command: compiler,
        cwd: root,
        filePath: path.join(root, "second.xts"),
      }),
      (error) => error instanceof CheckServerUnavailable && !error.attempted,
    );
    assert.equal(
      fs.readFileSync(log, "utf8").split("\n").filter((line) => line === "start").length,
      1,
    );
  },
);

test(
  "times out a silent request, disposes the server, and caches the fallback",
  async (t) => {
    const { root, log } = temporaryDirectory(t);
    const compiler = fakeCompiler(root, "timeout", log);
    const client = new CheckClient({
      spawnProcess: spawnScript,
      startupTimeoutMs: 5000,
      requestTimeoutMs: 100,
      stat: () => ({ size: 10, mtimeMs: 1 }),
    });
    t.after(() => client.dispose());

    await assert.rejects(
      client.check({
        command: compiler,
        cwd: root,
        filePath: path.join(root, "first.xts"),
      }),
      (error) =>
        error instanceof CheckServerUnavailable &&
        error.attempted &&
        /check request timed out/.test(error.message),
    );
    await assert.rejects(
      client.check({
        command: compiler,
        cwd: root,
        filePath: path.join(root, "second.xts"),
      }),
      (error) => error instanceof CheckServerUnavailable && !error.attempted,
    );
    assert.equal(
      fs.readFileSync(log, "utf8").split("\n").filter((line) => line === "start").length,
      1,
    );
  },
);

test("a valid header with an incomplete payload still times out", { timeout: 5000 }, async (t) => {
  const { root, log } = temporaryDirectory(t);
  const client = new CheckClient({ spawnProcess: spawnScript, requestTimeoutMs: 150 });
  t.after(() => client.dispose());
  const command = fakeCompiler(root, "partial", log);
  await assert.rejects(
    client.check({ command, cwd: root, filePath: path.join(root, "partial.xts") }),
    (error) => error instanceof CheckServerUnavailable && /check request timed out/.test(error.message),
  );
});

test(
  "rejects an incomplete check envelope and caches the one-shot fallback",
  async (t) => {
    const { root, log } = temporaryDirectory(t);
    const compiler = fakeCompiler(root, "schema", log);
    const client = new CheckClient({
      spawnProcess: spawnScript,
      stat: () => ({ size: 10, mtimeMs: 1 }),
    });
    t.after(() => client.dispose());

    await assert.rejects(
      client.check({
        command: compiler,
        cwd: root,
        filePath: path.join(root, "first.xts"),
      }),
      (error) =>
        error instanceof CheckServerUnavailable &&
        error.attempted &&
        /invalid JSON from check server/.test(error.message),
    );
    await assert.rejects(
      client.check({
        command: compiler,
        cwd: root,
        filePath: path.join(root, "second.xts"),
      }),
      (error) => error instanceof CheckServerUnavailable && !error.attempted,
    );
    assert.equal(
      fs.readFileSync(log, "utf8").split("\n").filter((line) => line === "start").length,
      1,
    );
  },
);

test(
  "replacing an in-flight compiler keeps the new server and disposes both children",
  async (t) => {
    const { root, log } = temporaryDirectory(t);
    const script = path.join(root, "fake-delayed-server.js");
    fs.writeFileSync(
      script,
      `"use strict";
const fs = require("node:fs");
const path = require("node:path");
const log = ${JSON.stringify(log)};
const index = fs.readFileSync(log, "utf8").split("\\n").filter((line) => line === "start").length + 1;
fs.appendFileSync(log, "start\\n");
process.stdout.write("XTS-CHECK-SERVER 2\\n");
process.stdin.setEncoding("utf8");
process.stdin.on("data", (chunk) => {
  fs.appendFileSync(log, "request\\n");
  const [, id, encoded] = chunk.trim().split(" ");
  const file = Buffer.from(encoded, "hex").toString("utf8");
  if (index === 1) {
    return;
  }
  const payload = JSON.stringify({
    version: 1,
    success: true,
    diagnostics: [],
    hints: [{ path: file, line: 1, column: 1, label: ": test" }],
  });
  process.stdout.write(id + " " + Buffer.byteLength(payload) + "\\n");
  process.stdout.write(payload + "\\n");
});
`,
    );
    const compiler = script;

    let fingerprint = 1;
    const children = [];
    const client = new CheckClient({
      requestTimeoutMs: 250,
      stat: () => ({ size: 10, mtimeMs: fingerprint }),
      spawnProcess: (command, argumentsList, options) => {
        const child = spawnScript(command, argumentsList, options);
        children.push(child);
        return child;
      },
    });
    t.after(() => {
      client.dispose();
      for (const child of children) {
        if (child.exitCode === null) {
          child.kill("SIGKILL");
        }
      }
    });

    const first = client.check({
      command: compiler,
      cwd: root,
      filePath: path.join(root, "first.xts"),
    });
    const firstFailure = first.then(
      () => undefined,
      (error) => error,
    );
    await waitFor(() =>
      fs.readFileSync(log, "utf8").split("\n").filter((line) => line === "request").length === 1,
    );

    fingerprint = 2;
    const second = await client.check({
      command: compiler,
      cwd: root,
      filePath: path.join(root, "second.xts"),
    });
    assert.equal(second.transport, "server");
    assert.ok((await firstFailure) instanceof CheckServerUnavailable);

    const third = await client.check({
      command: compiler,
      cwd: root,
      filePath: path.join(root, "third.xts"),
    });
    assert.equal(third.transport, "server");
    assert.equal(
      fs.readFileSync(log, "utf8").split("\n").filter((line) => line === "start").length,
      2,
    );

    client.dispose();
    await waitFor(() =>
      children.every(
        (child) => child.exitCode !== null || child.signalCode !== null,
      ),
    );
  },
);

test(
  "an older compiler cannot finish starting after a newer compiler request",
  async (t) => {
    const { root, log } = temporaryDirectory(t);
    const script = path.join(root, "fake-overlapping-start.js");
    fs.writeFileSync(
      script,
      `"use strict";
const fs = require("node:fs");
const log = ${JSON.stringify(log)};
const index = fs.readFileSync(log, "utf8").split("\\n").filter((line) => line === "start").length + 1;
fs.appendFileSync(log, "start\\n");
function run() {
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
      const [, id] = header.split(" ");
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
}
if (index === 1) {
  setTimeout(run, 300);
} else {
  run();
}
`,
    );
    const compiler = script;

    let fingerprint = 1;
    const children = [];
    const client = new CheckClient({
      startupTimeoutMs: 5000,
      stat: () => ({ size: 10, mtimeMs: fingerprint }),
      spawnProcess: (command, argumentsList, options) => {
        const child = spawnScript(command, argumentsList, options);
        children.push(child);
        return child;
      },
    });
    t.after(() => {
      client.dispose();
      for (const child of children) {
        if (child.exitCode === null && child.signalCode === null) {
          child.kill("SIGKILL");
        }
      }
    });

    const first = client.check({
      command: compiler,
      cwd: root,
      filePath: path.join(root, "old.xts"),
    });
    const firstFailure = first.then(
      () => undefined,
      (error) => error,
    );
    await waitFor(() =>
      fs.readFileSync(log, "utf8").split("\n").filter((line) => line === "start").length === 1,
    );

    fingerprint = 2;
    const second = await client.check({
      command: compiler,
      cwd: root,
      filePath: path.join(root, "new.xts"),
    });
    assert.equal(second.transport, "server");
    const failure = await firstFailure;
    assert.ok(failure instanceof CheckServerUnavailable);
    assert.equal(failure.attempted, false);
    assert.match(failure.message, /compiler changed while the check server was starting/);

    const third = await client.check({
      command: compiler,
      cwd: root,
      filePath: path.join(root, "newer.xts"),
    });
    assert.equal(third.transport, "server");
    assert.equal(
      fs.readFileSync(log, "utf8").split("\n").filter((line) => line === "start").length,
      2,
    );

    client.dispose();
    await waitFor(() =>
      children.every(
        (child) => child.exitCode !== null || child.signalCode !== null,
      ),
    );
  },
);

test(
  "dispose terminates a server that is still waiting for its handshake",
  async (t) => {
    const { root } = temporaryDirectory(t);
    const script = path.join(root, "fake-silent-server.js");
    fs.writeFileSync(
      script,
      `"use strict";
process.stdin.resume();
setInterval(() => {}, 1000);
`,
    );
    const compiler = script;

    const children = [];
    const client = new CheckClient({
      startupTimeoutMs: 10000,
      spawnProcess: (command, argumentsList, options) => {
        const child = spawnScript(command, argumentsList, options);
        children.push(child);
        return child;
      },
    });
    t.after(() => {
      client.dispose();
      for (const child of children) {
        if (child.exitCode === null && child.signalCode === null) {
          child.kill("SIGKILL");
        }
      }
    });

    const pending = client.check({
      command: compiler,
      cwd: root,
      filePath: path.join(root, "pending.xts"),
    });
    const pendingFailure = pending.then(
      () => undefined,
      (error) => error,
    );
    await waitFor(() => children.length === 1);

    client.dispose();
    assert.ok((await pendingFailure) instanceof CheckServerUnavailable);
    await waitFor(
      () =>
        children[0].exitCode !== null || children[0].signalCode !== null,
    );
  },
);

test(
  "rejects the next request safely after an idle server exits",
  async (t) => {
    const { root } = temporaryDirectory(t);
    const script = path.join(root, "fake-exiting-server.js");
    fs.writeFileSync(
      script,
      `"use strict";
process.stdout.write("XTS-CHECK-SERVER 2\\n");
setTimeout(() => process.exit(0), 50);
process.stdin.resume();
`,
    );
    const compiler = script;

    const client = new CheckClient({
      spawnProcess: spawnScript,
      startupTimeoutMs: 5000,
      requestTimeoutMs: 500,
      stat: () => ({ size: 10, mtimeMs: 1 }),
    });
    t.after(() => client.dispose());

    const first = client.check({
      command: compiler,
      cwd: root,
      filePath: path.join(root, "first.xts"),
    });
    const firstFailure = first.then(
      () => undefined,
      (error) => error,
    );
    await new Promise((resolve) => setTimeout(resolve, 150));

    const failure = await firstFailure;
    assert.ok(failure instanceof CheckServerUnavailable);
    assert.equal(failure.attempted, true);
    await assert.rejects(
      client.check({
        command: compiler,
        cwd: root,
        filePath: path.join(root, "second.xts"),
      }),
      (error) => error instanceof CheckServerUnavailable && !error.attempted,
    );
  },
);

test(
  "shares one cold startup between concurrent check and lint requests",
  async (t) => {
    const { root, log } = temporaryDirectory(t);
    const script = path.join(root, "fake-delayed-check-server.js");
    fs.writeFileSync(
      script,
      `"use strict";
const fs = require("node:fs");
const log = ${JSON.stringify(log)};
fs.appendFileSync(log, "start\\n");
setTimeout(() => {
  process.stdout.write("XTS-CHECK-SERVER 2\\n");
}, 150);
let pending = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", (chunk) => {
  pending += chunk;
  while (true) {
    const newline = pending.indexOf("\\n");
    if (newline < 0) break;
    const header = pending.slice(0, newline);
    pending = pending.slice(newline + 1);
    const [, id] = header.split(" ");
    fs.appendFileSync(log, "request\\n");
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
`,
    );
    const compiler = script;

    const children = [];
    const client = new CheckClient({
      startupTimeoutMs: 5000,
      stat: () => ({ size: 10, mtimeMs: 1 }),
      spawnProcess: (command, argumentsList, options) => {
        const child = spawnScript(command, argumentsList, options);
        children.push(child);
        return child;
      },
    });
    t.after(() => {
      client.dispose();
      for (const child of children) {
        if (child.exitCode === null && child.signalCode === null) {
          child.kill("SIGKILL");
        }
      }
    });

    const [checked, linted] = await Promise.all([
      client.check({
        command: compiler,
        cwd: root,
        filePath: path.join(root, "checked.xts"),
      }),
      client.lint({
        command: compiler,
        cwd: root,
        filePath: path.join(root, "linted.xts"),
      }),
    ]);

    assert.equal(checked.transport, "server");
    assert.equal(linted.transport, "server");
    const lines = fs.readFileSync(log, "utf8").split("\n");
    assert.equal(lines.filter((line) => line === "start").length, 1);
    assert.equal(lines.filter((line) => line === "request").length, 2);

    client.dispose();
    await waitFor(
      () =>
        children[0].exitCode !== null || children[0].signalCode !== null,
    );
  },
);
