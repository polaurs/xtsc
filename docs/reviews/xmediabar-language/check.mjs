// Run from the xtsc root. All generated source and binaries stay under target/.
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { cases } from "./cases.mjs";

const [compiler, ...required] = process.argv.slice(2);
if (!compiler) throw Error("node check.mjs <path to xtsc.exe> [case ...]");
const exe = resolve(compiler);
const sha256 = createHash("sha256").update(readFileSync(exe)).digest("hex");
const root = fileURLToPath(new URL("../../../", import.meta.url));
const base = join(root, "target", "xmediabar-language");
mkdirSync(base, { recursive: true });
const out = mkdtempSync(join(base, sha256.slice(0, 8) + "-"));
const write = (name, source) => {
  const path = join(out, name);
  writeFileSync(path, source);
  return path;
};
const names = new Set(cases.map(c => c.name));
if (names.size !== cases.length) throw Error("duplicate probe name");
for (const name of required) {
  if (!names.has(name) && name !== "ffi-check") throw Error("unknown probe " + name);
}

function invoke(path, args, allowDiagnostic = false) {
  const p = spawnSync(path, args, { cwd: out, encoding: "utf8", timeout: 60000, windowsHide: true });
  if (p.error) throw p.error;
  const text = (p.stdout.trim() || p.stderr.trim());
  if (p.status !== 0 && !allowDiagnostic) throw Error([path, ...args, p.stdout, p.stderr].join(" "));
  return { status: p.status, text };
}
function diagnostic(p) {
  const result = JSON.parse(p.text);
  if (result.success !== (p.status === 0) || (!result.success && !result.diagnostics.length))
    throw Error("inconsistent compiler result: " + p.text);
  return result.diagnostics.map(({ code, message, line, column }) => ({ code, message, line, column }));
}
const flags = ["--release", "--no-cache"];
function probe({ name, kind, source }) {
  const src = write(name + ".xts", source);
  const check = invoke(exe, [src, "--check", "--json"], true);
  const diagnostics = diagnostic(check);
  if (check.status !== 0) return { name, stage: "check-rejected", diagnostics };
  const emit = kind === "ffi";
  const output = join(out, name + (emit ? ".c" : ".exe"));
  const build = invoke(exe, [src, ...flags, emit ? "--emit=c" : "--emit=exe", "-o", output], true);
  if (build.status !== 0) return { name, stage: "build-rejected", diagnostics: diagnostic(build) };
  if (!emit) invoke(output, []);
  if (name === "export-const") {
    // Only check a second module after the declaration itself works.
    write("constants.xts", 'export const count: i32 = 2;\n');
    const importer = write("importer.xts", 'import * as c from "./constants";\nfn main(): i32 { return c.count - 2; }\n');
    const linked = join(out, "importer.exe");
    const imported = invoke(exe, [importer, ...flags, "-o", linked], true);
    if (imported.status !== 0) return { name, stage: "build-rejected", diagnostics: diagnostic(imported) };
    invoke(linked, []);
  }
  return { name, stage: emit ? "emitted-c" : "ran" };
}
console.log("Results", out);
const results = cases.map(probe);
const select = stage => results.filter(r => r.stage === stage).map(r => r.name);
for (const stage of ["ran", "emitted-c", "check-rejected", "build-rejected"]) {
  const list = select(stage);
  console.log(stage, list.length, list.join(" "));
}

function measure(name, src, link) {
  const product = join(out, name + ".exe");
  invoke(exe, [src, ...flags, "--metrics", ...(link ? ["--link", link] : []), "-o", product]);
  const metrics = JSON.parse(invoke(product, []).text);
  console.log(name, "allocatedBytes", metrics.memory.allocatedBytes, "heapUsed", metrics.memory.heapUsed);
  return metrics;
}
const event = measure("event",
  write("event.xts", readFileSync(new URL("event.xts", import.meta.url))),
  write("events.c", readFileSync(new URL("events.c", import.meta.url))));

const c = join(out, "read_len.c");
writeFileSync(c, `#include <stdint.h>
#include <stddef.h>
typedef struct { const uint16_t *data; size_t len; } Text;
size_t read_len(Text s) { return s.len; }
`);
const ffi = 'declare fn readLen(s: string): usize from "read_len";\nfn label(s: string): usize { unsafe(() => { return readLen(s); }); }';
const local = "fn label(s: string): usize { return s.length; }";
const formats = [
  ["static-ffi", ffi, '"abc%"', "label(s)", 40000],
  ["format-local", local, 'i.toString() + "%"', "label(s)", 48890],
  ["format-ffi", ffi, 'i.toString() + "%"', "label(s)", 48890],
  ["format-ffi-long", ffi, 'i.toString() + "%"', "label(s)", 6888890, 1000000],
];
// Once the proposed syntax builds, run the same experiment with an annotated consumer.
if (select("emitted-c").includes("ffi-borrow"))
  formats.push(["format-borrow", ffi.replace("readLen(s:", "readLen(borrow s:"), 'i.toString() + "%"', "label(s)", 48890]);
const rows = [];
for (const [name, prefix, value, use, expected, count = 10000] of formats) {
  const src = join(out, name + ".xts");
  writeFileSync(src, `${prefix}
fn main(): i32 {
  let total: usize = 0;
  for (let i: i32 = 0; i < ${count}; i++) {
    const s = ${value};
    total = total + ${use};
  }
  if (total == ${expected}) { return 0; }
  return 1;
}
`);
  const report = JSON.parse(invoke(exe, [src, "--release", "--explain-alloc", "--json"]).text);
  if (!report.success) throw Error("failed to explain " + name);
  invoke(exe, [src, ...flags, "--metrics", "--emit=c", "-o", join(out, name + ".c")]);
  const metrics = measure(name, src, prefix === local ? undefined : c);
  rows.push({ name, count, metrics, sites: report.sites.map(({ line, kind, storage, allocation, release, reason }) =>
    ({ line, kind, storage, allocation, release, reason })) });
}
write("results.json", JSON.stringify({ sha256, results, event, text: rows }, null, 2) + "\n");

// A new supported feature is welcome. Keep known working controls green.
const controls = ["string-helper", "switch-union", "local-array", "array-string", "slice-i32",
  "nullable-record", "nested-record", "nullable-field", "increment", "cast-f32", "optional",
  "overload", "internal-string", "ffi-string-out", "ffi-record", "ffi-record-ptr", "ffi-string-in",
  "ffi-return-record", "ffi-slice", "strict-i32", "null-check", "inferred-array", "array-usize-index", "ignored-result"];
const passed = new Set([...select("ran"), ...select("emitted-c")]);
const directString = results.find(r => r.name === "ffi-string-return");
if (directString.stage === "emitted-c") throw Error("unexpected managed string return across the C ABI");
if (directString.stage === "check-rejected" && directString.diagnostics[0].code.startsWith("unsupported_c_"))
  passed.add("ffi-check");
const missing = [...new Set([...controls, ...required])].filter(k => !passed.has(k));
if (missing.length) {
  process.exitCode = 1;
  for (const key of missing) {
    const item = key === "ffi-check" ? directString : results.find(r => r.name === key);
    const first = item.diagnostics?.[0];
    const detail = first ? first.code + " at " + first.line + ":" + first.column + " " + first.message : "";
    console.error("Missing", key, "in", item.name + ".xts", item.stage, detail);
  }
}
if (required.includes("ffi-borrow") && passed.has("ffi-borrow") &&
    rows.find(r => r.name === "format-borrow")?.metrics.memory.allocatedBytes !== 0)
  throw Error("borrowed short text should not allocate");
