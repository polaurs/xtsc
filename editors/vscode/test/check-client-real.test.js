"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const { CheckClient } = require("../check-client");

const repository = path.resolve(__dirname, "../../..");
const compiler = process.env.XTSC_TEST_CHECK_SERVER || path.join(repository, "target/release/xtsc");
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
