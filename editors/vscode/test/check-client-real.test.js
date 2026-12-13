"use strict";

const assert = require("node:assert/strict");
const { spawn, spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");

const { CheckClient } = require("../check-client");

const repository = path.resolve(__dirname, "../../..");
const executable = process.platform === "win32" ? "xtsc.exe" : "xtsc";
const compiler = process.env.XTSC_TEST_CHECK_SERVER || path.join(repository, "target/release", executable);
const source = path.join(repository, "examples/main.xts");

test(
  "uses the real xtsc check server for repeated checks",
  {
    skip: !fs.existsSync(compiler)
      ? "build target/release/xtsc to run the real check-server probe"
      : false,
  },
  async (t) => {
    const client = new CheckClient();
    t.after(() => client.dispose());

    const first = await client.check({
      command: compiler,
      cwd: repository,
      filePath: source,
    });
    const second = await client.check({
      command: compiler,
      cwd: repository,
      filePath: source,
    });

    assert.equal(first.transport, "server");
    assert.equal(first.code, 0);
    assert.equal(second.transport, "server");
    assert.equal(second.code, 0);
    const parsed = JSON.parse(second.stdout);
    assert.equal(parsed.version, 1);
    assert.equal(parsed.success, true);
    assert.ok(Array.isArray(parsed.hints));
  },
);

const bundle = process.env.XTSC_TEST_BUNDLE;
if (bundle && fs.existsSync(path.resolve(bundle, "sources/compiler/check_server.xts"))) {
  for (const stage of ["stage2", "stage3"]) {
    test(`${stage} shares one real server across checks, lint and error recovery`, async (t) => {
      const command = path.resolve(bundle, stage, executable);
      const cwd = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), "xts 检查 ")));
      const input = path.join(cwd, "编辑 sample.xts");
      let starts = 0;
      let generation = 0;
      const client = new CheckClient({
        spawnProcess(...args) {
          starts++;
          return spawn(...args);
        },
        stat(file) {
          const info = fs.statSync(file);
          info.mtimeMs += generation;
          return info;
        },
      });
      t.after(async () => {
        client.dispose();
        await fs.promises.rm(cwd, { recursive: true, force: true, maxRetries: 5 });
      });
      async function compare(filePath, success) {
        const options = { command, cwd, filePath };
        const pair = await Promise.all([client.check(options), client.lint(options)]);
        for (const [i, mode] of ["--check", "lint"].entries()) {
          const once = spawnSync(command, [mode, "--json", filePath], {
            cwd, encoding: "utf8", timeout: 30000, maxBuffer: 16 * 1024 * 1024,
          });
          assert.ifError(once.error);
          assert.equal(pair[i].transport, "server");
          assert.ok(pair[i].stdout === once.stdout, `${mode} response differs from the CLI`);
        }
        assert.equal(JSON.parse(pair[0].stdout).success, success);
      }
      await compare(path.resolve(bundle, "sources/compiler/driver.xts"), true);
      fs.writeFileSync(input, "fn main(): i32 { return false; }\n");
      await compare(input, false);
      fs.writeFileSync(input, "fn main(): i32 { const value = 42; return value as i32; }\n");
      await compare(input, true);
      assert.equal(starts, 1);
      generation++;
      await compare(input, true);
      assert.equal(starts, 2);
    });
  }
}
