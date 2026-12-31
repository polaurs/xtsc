"use strict";

const { spawn } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const { parseCheckOutput } = require("./diagnostics");

const HANDSHAKE = "XTS-CHECK-SERVER 2";

class CheckServerUnavailable extends Error {
  constructor(message, options = {}) {
    super(message);
    this.name = "CheckServerUnavailable";
    this.attempted = options.attempted !== false;
    this.cause = options.cause;
  }
}

class CheckServer {
  constructor(command, cwd, options = {}) {
    this.command = command;
    this.conditions = options.conditions || [];
    this.cwd = cwd;
    this.spawnProcess = options.spawnProcess || spawn;
    this.startupTimeoutMs = options.startupTimeoutMs ?? 3000;
    this.requestTimeoutMs = options.requestTimeoutMs ?? 60000;
    this.child = undefined;
    this.reader = undefined;
    this.stderr = "";
    this.exit = undefined;
    this.failure = undefined;
    this.stdinFailure = undefined;
    this.nextId = 0;
    this.disposed = false;
  }

  async start() {
    this.child = this.spawnProcess(this.command, ["check-server", ...this.conditions], {
      cwd: this.cwd,
      env: process.env,
      shell: false,
      windowsHide: true,
      stdio: ["pipe", "pipe", "pipe"],
    });
    this.child.once("error", (error) => {
      this.failure = error;
    });
    this.child.once("exit", (code, signal) => {
      this.exit = { code, signal };
    });
    this.child.stderr.setEncoding("utf8");
    this.child.stderr.on("data", (chunk) => {
      if (this.stderr.length < 64 * 1024) {
        this.stderr += chunk;
      }
    });
    this.child.stdin.on("error", (error) => {
      this.stdinFailure = error;
    });
    this.reader = new BufferedProcessReader(this.child.stdout);

    let line;
    try {
      line = await withTimeout(
        this.reader.readLine(),
        this.startupTimeoutMs,
        "check server startup timed out",
      );
    } catch (error) {
      this.dispose();
      throw this.decorateError(error);
    }
    if (line !== HANDSHAKE) {
      this.dispose();
      throw new CheckServerUnavailable(
        `unsupported check server handshake: ${JSON.stringify(line)}${this.stderrHint()}`,
      );
    }
  }

  async request(mode, filePath, token) {
    if (!this.reader || !this.child) {
      throw new Error("check server is not running");
    }
    try {
      this.reader.throwIfClosed();
    } catch (error) {
      throw this.decorateError(error);
    }
    if (this.stdinFailure) {
      throw this.decorateError(this.stdinFailure);
    }
    if (token?.isCancellationRequested) {
      throw new Error("check request cancelled");
    }

    const id = ++this.nextId;
    const encodedPath = Buffer.from(filePath, "utf8").toString("hex");
    try {
      return await withTimeout(
        this.exchange(mode, id, encodedPath),
        this.requestTimeoutMs,
        "check request timed out",
      );
    } catch (error) {
      throw this.decorateError(error);
    }
  }

  async exchange(mode, id, encodedPath) {
    await writeAsync(this.child.stdin, `${mode} ${id} ${encodedPath}\n`);
    const header = await this.reader.readLine();
    if (!/^\d+ \d+$/.test(header)) {
      throw new Error(`invalid check response header: ${header}`);
    }
    const separator = header.indexOf(" ");
    const responseId = Number(header.slice(0, separator));
    const length = Number(header.slice(separator + 1));
    if (!Number.isSafeInteger(responseId) || responseId !== id) {
      throw new Error(`check response id ${responseId} does not match request ${id}`);
    }
    if (!Number.isSafeInteger(length) || length <= 0) {
      throw new Error(`invalid check response length: ${length}`);
    }

    const payload = await this.reader.readExactly(length);
    const newline = await this.reader.readExactly(1);
    if (newline[0] !== 0x0a) {
      throw new Error("check response is missing its trailing newline");
    }

    const stdout = payload.toString("utf8");
    let value;
    try {
      value = parseCheckOutput(stdout);
    } catch (error) {
      throw new Error(`invalid JSON from check server: ${error.message}`);
    }
    return {
      code: value.success ? 0 : 1,
      signal: null,
      stdout,
      stderr: "",
      transport: "server",
    };
  }

  decorateError(error) {
    const detail = this.stderr.trim();
    const suffix = detail ? `; stderr: ${detail}` : "";
    return new Error(`${error.message}${this.exitHint()}${suffix}`);
  }

  stderrHint() {
    const detail = this.stderr.trim();
    return detail ? `; stderr: ${detail}` : "";
  }

  exitHint() {
    if (!this.exit) {
      return "";
    }
    return this.exit.signal
      ? `; server exited with signal ${this.exit.signal}`
      : `; server exited with code ${this.exit.code}`;
  }

  dispose() {
    if (this.disposed) {
      return;
    }
    this.disposed = true;
    if (this.child) {
      this.child.stdin.destroy();
      this.child.stdout.destroy();
      this.child.stderr.destroy();
      this.child.kill();
      this.child.unref();
    }
  }
}

class CheckClient {
  constructor(options = {}) {
    this.spawnProcess = options.spawnProcess || spawn;
    this.stat = options.stat || fs.statSync;
    this.pathEnv = options.pathEnv ?? process.env.PATH ?? "";
    this.platform = options.platform || process.platform;
    this.startupTimeoutMs = options.startupTimeoutMs;
    this.requestTimeoutMs = options.requestTimeoutMs;
    this.servers = new Map();
    this.starting = new Map();
    this.unavailable = new Map();
    this.latestFingerprints = new Map();
    this.disposed = false;
  }

  async check(options) {
    return this.request("check", options);
  }

  async lint(options) {
    return this.request("lint", options);
  }

  async request(mode, { command, cwd, filePath, token, conditions = [] }) {
    if (this.disposed) {
      throw new CheckServerUnavailable("check client is disposed", {
        attempted: false,
      });
    }
    if (
      typeof command !== "string" ||
      typeof cwd !== "string" ||
      typeof filePath !== "string"
    ) {
      throw new CheckServerUnavailable("invalid check server arguments");
    }

    const key = JSON.stringify([command, cwd, conditions]);
    const fingerprint = this.compilerFingerprint(command, cwd);
    this.latestFingerprints.set(key, fingerprint);
    let entry = this.servers.get(key);
    if (entry && entry.fingerprint !== fingerprint) {
      entry.server.dispose();
      this.servers.delete(key);
      this.unavailable.delete(key);
      entry = undefined;
    }

    const unavailable = this.unavailable.get(key);
    if (unavailable && unavailable.fingerprint === fingerprint) {
      throw new CheckServerUnavailable(unavailable.reason, {
        attempted: false,
        cause: unavailable.cause,
      });
    }

    if (!entry) {
      entry = await this.startServer(key, fingerprint, command, cwd, conditions);
    }

    const request = entry.tail.then(() => entry.server.request(mode, filePath, token));
    entry.tail = request.catch(() => undefined);
    try {
      return await request;
    } catch (error) {
      entry.server.dispose();
      if (this.servers.get(key) === entry) {
        this.servers.delete(key);
        if (this.latestFingerprints.get(key) === fingerprint) {
          this.unavailable.set(key, {
            fingerprint,
            reason: error.message,
            cause: error,
          });
        }
      }
      throw new CheckServerUnavailable(`check server request failed: ${error.message}`, {
        attempted: true,
        cause: error,
      });
    }
  }

  async startServer(key, fingerprint, command, cwd, conditions) {
    const startKey = `${key}\0${fingerprint}`;
    let starting = this.starting.get(startKey);
    if (!starting) {
      const server = new CheckServer(command, cwd, {
        conditions,
        spawnProcess: this.spawnProcess,
        startupTimeoutMs: this.startupTimeoutMs,
        requestTimeoutMs: this.requestTimeoutMs,
      });
      starting = {
        server,
        fingerprint,
        promise: undefined,
      };
      starting.promise = server.start().then(
        () => {
          if (this.starting.get(startKey) === starting) {
            this.starting.delete(startKey);
          }
        },
        (error) => {
          if (this.starting.get(startKey) === starting) {
            this.starting.delete(startKey);
          }
          if (
            !this.disposed &&
            this.latestFingerprints.get(key) === fingerprint
          ) {
            this.unavailable.set(key, {
              fingerprint,
              reason: error.message,
              cause: error,
            });
          }
          throw error;
        },
      );
      this.starting.set(startKey, starting);
    }

    try {
      await starting.promise;
    } catch (error) {
      throw new CheckServerUnavailable(error.message, {
        attempted: true,
        cause: error,
      });
    }

    if (this.disposed) {
      starting.server.dispose();
      throw new CheckServerUnavailable("check client is disposed", {
        attempted: false,
      });
    }
    if (this.latestFingerprints.get(key) !== fingerprint) {
      starting.server.dispose();
      throw new CheckServerUnavailable(
        "compiler changed while the check server was starting",
        { attempted: false },
      );
    }

    const current = this.servers.get(key);
    if (current) {
      if (current.fingerprint === fingerprint) {
        return current;
      }
      starting.server.dispose();
      throw new CheckServerUnavailable(
        "compiler changed while the check server was starting",
        { attempted: false },
      );
    }

    const entry = {
      server: starting.server,
      fingerprint,
      tail: Promise.resolve(),
    };
    this.servers.set(key, entry);
    this.unavailable.delete(key);
    return entry;
  }

  compilerFingerprint(command, cwd) {
    const executable = this.resolveExecutable(command, cwd);
    try {
      const stats = this.stat(executable);
      return [
        stats.dev,
        stats.ino,
        stats.size,
        stats.mtimeMs,
        stats.ctimeMs,
      ].join(":");
    } catch {
      return `missing:${executable}`;
    }
  }

  resolveExecutable(command, cwd) {
    if (path.isAbsolute(command)) {
      return command;
    }
    if (command.includes("/") || command.includes("\\")) {
      return path.resolve(cwd, command);
    }

    const extensions =
      this.platform === "win32"
        ? (process.env.PATHEXT || ".EXE;.CMD;.BAT;.COM").split(";")
        : [""];
    for (const directory of this.pathEnv.split(path.delimiter)) {
      if (!directory) {
        continue;
      }
      for (const extension of extensions) {
        const candidate = path.join(directory, `${command}${extension}`);
        try {
          if (this.stat(candidate).isFile() !== false) {
            return candidate;
          }
        } catch {
          // Try the next PATH entry.
        }
      }
    }
    return command;
  }

  dispose() {
    this.disposed = true;
    for (const starting of this.starting.values()) {
      starting.server.dispose();
    }
    this.starting.clear();
    for (const entry of this.servers.values()) {
      entry.server.dispose();
    }
    this.servers.clear();
    this.unavailable.clear();
    this.latestFingerprints.clear();
  }
}

class BufferedProcessReader {
  constructor(stream) {
    this.buffer = Buffer.alloc(0);
    this.waiters = [];
    this.ended = false;
    this.failure = undefined;
    stream.on("data", (chunk) => {
      this.buffer = this.buffer.length === 0 ? chunk : Buffer.concat([this.buffer, chunk]);
      this.wake();
    });
    stream.once("end", () => {
      this.ended = true;
      this.wake();
    });
    stream.once("close", () => {
      this.ended = true;
      this.wake();
    });
    stream.once("error", (error) => {
      this.failure = error;
      this.wake();
    });
  }

  async readLine() {
    while (true) {
      const newline = this.buffer.indexOf(0x0a);
      if (newline >= 0) {
        const line = this.buffer.subarray(0, newline);
        this.buffer = this.buffer.subarray(newline + 1);
        return line.toString("utf8").replace(/\r$/, "");
      }
      this.throwIfClosed();
      await this.wait();
    }
  }

  async readExactly(length) {
    // The self-hosted checker also reports call sites. Consume large frames
    // as they arrive instead of copying the entire prefix for every chunk.
    const chunks = [];
    let remaining = length;
    while (this.buffer.length < remaining) {
      this.throwIfClosed();
      if (this.buffer.length) {
        chunks.push(this.buffer);
        remaining -= this.buffer.length;
        this.buffer = Buffer.alloc(0);
      }
      await this.wait();
    }
    const tail = this.buffer.subarray(0, remaining);
    this.buffer = this.buffer.subarray(remaining);
    if (!chunks.length) return tail;
    chunks.push(tail);
    return Buffer.concat(chunks, length);
  }

  throwIfClosed() {
    if (this.failure) {
      throw this.failure;
    }
    if (this.ended) {
      throw new Error("check server closed its stdout");
    }
  }

  wait() {
    return new Promise((resolve) => {
      this.waiters.push(resolve);
    });
  }

  wake() {
    for (const resolve of this.waiters.splice(0)) {
      resolve();
    }
  }
}

function writeAsync(stream, value) {
  return new Promise((resolve, reject) => {
    stream.write(value, "utf8", (error) => {
      if (error) {
        reject(error);
      } else {
        resolve();
      }
    });
  });
}

function withTimeout(promise, timeoutMs, message) {
  let timer;
  return Promise.race([
    promise,
    new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error(message)), timeoutMs);
    }),
  ]).finally(() => clearTimeout(timer));
}

module.exports = {
  CheckClient,
  CheckServerUnavailable,
  HANDSHAKE,
};
