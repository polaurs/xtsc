"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");
const { CheckClient } = require("../check-client");
const { queryOptions, buildCompletionArguments } = require("../completions");
const { parseCheckOutput, inactiveOffsets } = require("../diagnostics");

test("feature identifiers and when blocks are available in XTS settings and snippets", () => {
  const features = require("../package.json").contributes.configuration.properties["staticTs.features"];
  assert.deepEqual(features.default, []);
  const identifier = new RegExp(features.items.pattern);
  assert.ok(identifier.test("_gpu2"));
  assert.ok(!identifier.test("2d") && !identifier.test("no-alloc"));
  const snippets = JSON.parse(fs.readFileSync(path.resolve(__dirname, "../snippets/static-ts.code-snippets")));
  assert.deepEqual(snippets["XTS compile-time selection"].body, ["when (${1:target.windows}) {", "  $0", "}"]);
  assert.ok(snippets["XTS Windows event loop"].body.includes("    std.window.close(w);"));
  assert.ok(snippets["XTS single precision vector"].body[0].includes("std.math.vec3("));
  const rule = require("../language-configuration.json").onEnterRules[0];
  assert.ok(new RegExp(rule.beforeText).test("} else when (feature.trace) {"));
  const grammar = require("../syntaxes/static-ts.tmLanguage.json").repository;
  assert.ok(new RegExp(grammar.types.match).test("const time: f32 = 1;"));
  const pattern = new RegExp(grammar.keywords.patterns.find(p => p.name?.includes(".when.")).match);
  assert.ok(pattern.test("when (!target.windows && (true || build.debug)) {"));
  assert.ok(!pattern.test("obj.when(x);"));
});

test("editor queries forward feature and profile arguments without consuming linker or run operands", () => {
  const extra = ["--link", "--release", "--feature", "trace", "--std", "std.xts",
    "-O0", "--feature", "gpu", "--no-alloc", "--", "--feature", "hidden"];
  const conditions = ["--feature", "trace", "-O0", "--feature", "gpu", "--no-alloc"];
  assert.deepEqual(queryOptions(extra), { standard: "std.xts", conditions });
  assert.deepEqual(buildCompletionArguments("a.xts", 0, extra),
    ["--complete", "0", "--json", "a.xts", "--std", "std.xts", ...conditions]);
});

function decode(inactive) {
  return parseCheckOutput(JSON.stringify({ version: 1, success: true, hints: [], diagnostics: [], inactive }));
}

test("inactive ranges round trip over UTF-8, surrogate pairs, empty blocks and CRLF", () => {
  const text = "// 中文 🎨\r\n{隐🎨藏}\r\n{} {尾}";
  const spans = ["隐🎨藏", "", "尾"].map((s) => {
    const start = s ? text.indexOf(s) : text.indexOf("{}") + 1;
    const bytes = Buffer.byteLength(text.slice(0, start));
    return { start: bytes, end: bytes + Buffer.byteLength(s) };
  });
  const { inactive } = decode(spans);
  assert.deepEqual(inactiveOffsets(text, inactive).map(r => text.slice(r.start, r.end)), ["隐🎨藏", "尾"]);
  assert.deepEqual(inactiveOffsets(text, [{ start: 4, end: 5 }]), []);
  assert.deepEqual(inactiveOffsets(text, [{ start: 0, end: 999 }]), []);
  assert.throws(() => decode([spans[2], spans[0]]), /ordered/);
  assert.throws(() => decode([{ start: -1, end: 6 }]), /ordered/);
  assert.equal(decode(undefined).inactive, undefined);
});

const bundle = process.env.XTSC_TEST_BUNDLE;
if (bundle && fs.existsSync(path.resolve(bundle, "sources/compiler/conditions.xts"))) {
  test("a persistent check client never shares the wrong when branch across profiles", async (t) => {
    const command = path.resolve(bundle, "stage2", process.platform === "win32" ? "xtsc.exe" : "xtsc");
    const cwd = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), "xts when ")));
    const filePath = path.join(cwd, "main.xts");
    const text = "// 🎨\r\nfn main(): void { when (feature.trace && build.debug) { std.println(1); } else { std.println(2); } }";
    fs.writeFileSync(filePath, text);
    const client = new CheckClient();
    t.after(async () => {
      client.dispose();
      await fs.promises.rm(cwd, { recursive: true, force: true, maxRetries: 5 });
    });
    for (const [conditions, excluded] of [[[], 1], [["--feature", "trace"], 2],
      [["--feature", "trace", "--release"], 1], [["--feature", "trace"], 2]]) {
      const result = await client.check({ command, cwd, filePath, conditions });
      assert.equal(result.transport, "server");
      const { inactive } = parseCheckOutput(result.stdout);
      const [range] = inactiveOffsets(text, inactive);
      assert.equal(text.slice(range.start, range.end).trim(), "std.println(" + excluded + ");");
    }
  });
}
