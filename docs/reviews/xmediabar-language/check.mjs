// Run from the xtsc root. All generated source and binaries stay under target/.
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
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
  if (!names.has(name) && name !== "ffi-check" && name !== "ffi-header") throw Error("unknown probe " + name);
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

// Older baselines can still run the original probes without a C++ frontend.
const headers = [];
if (required.includes("ffi-header")) {
  const bundled = resolve(dirname(realpathSync(exe)), "../toolchain/bin/clang.exe");
  const cc = process.env.XTSC_CC || (existsSync(bundled) ? bundled : "clang");
  for (const name of select("emitted-c")) {
    const header = join(out, name + ".imports.h");
    invoke(exe, [join(out, name + ".xts"), ...flags, "--emit=import-header", "-o", header]);
    const text = readFileSync(header, "utf8");
    const symbol = cases.find(item => item.name === name).source.match(/\bfrom "(\w+)";/)[1];
    if (text.split(" " + symbol + "(").length !== 2) throw Error("missing or duplicated prototype for " + name);
    if (name === "ffi-borrow" && !text.includes("/* borrow */")) throw Error("missing borrow contract");
    if (name === "ffi-string-copy" && (!text.includes("xts_string sample_read(void)")
        || !text.includes("Host owns the result"))) throw Error("missing native result contract");
    if (name === "ffi-readonly" && (!text.includes("const uint8_t * sample_picture(void)")
        || !text.includes("sample_capture(const void * p_p)"))) throw Error("lost read-only qualifier");
    for (const [language, standard] of [["c", "c11"], ["c++", "c++20"]]) {
      invoke(cc, ["-x", language, "-std=" + standard, "-pedantic-errors", "-Werror", "-fsyntax-only", header]);
    }
    const entry = { name, symbol };
    if (name === "ffi-string-copy" || name === "ffi-string-out") {
      const method = name === "ffi-string-copy"
        ? "xts_string sample_read(void) { return (xts_string){units, 2}; }"
        : "void sample_read(xts_string *result) { *result = (xts_string){units, 2}; }";
      const host = write(name + "-host.c", `#include "${name}.imports.h"
static const uint16_t units[] = {'a', 'b'};
${method}
`);
      entry.memory = measure(name, join(out, name + ".xts"), host).memory;
      if (entry.memory.allocatedBytes !== 0) throw Error("unexpected allocation for " + name);
    }
    headers.push(entry);
  }
  console.log("C11/C++20 headers", headers.length);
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
if (select("ran").includes("ternary"))
  formats.push(["format-choice", local, 'i % 2 == 0 ? i.toString() + "%" : i.toString() + "x"', "label(s)", 48890]);
// Compare the same mutating write with and without compound syntax. Keep
// both distinct from an immutable binding with a known last use.
formats.push(["format-reassign", local, '"a"', "label(s)", 48890, 10000, "s = s + i;"]);
if (select("ran").includes("add-assign"))
  formats.push(["format-append", local, '"a"', "label(s)", 48890, 10000, "s += i;"]);
if (select("ran").includes("mutable-text")) {
  formats.push(["format-reassign-million", local, '"a"', "label(s)", 6888890, 1000000, "s = s + i;"]);
  formats.push(["format-append-million", local, '"a"', "label(s)", 6888890, 1000000, "s += i;"]);
}
const rows = [];
for (const [name, prefix, value, use, expected, count = 10000, update] of formats) {
  const src = join(out, name + ".xts");
  const binding = update ? `let s = ${value}; ${update}` : `const s = ${value};`;
  writeFileSync(src, `${prefix}
fn main(): i32 {
  let total: usize = 0;
  for (let i: i32 = 0; i < ${count}; i++) {
    ${binding}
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
write("results.json", JSON.stringify({ sha256, results, event, text: rows, headers }, null, 2) + "\n");

// A new supported feature is welcome. Keep known working controls green.
const controls = ["string-helper", "switch-union", "local-array", "array-string", "slice-i32",
  "nullable-record", "nested-record", "nullable-field", "increment", "cast-f32", "optional",
  "overload", "internal-string", "ffi-string-out", "ffi-record", "ffi-record-ptr", "ffi-string-in",
  "ffi-return-record", "ffi-slice", "strict-i32", "null-check", "inferred-array", "array-usize-index", "ignored-result", "pointer-control"];
const passed = new Set([...select("ran"), ...select("emitted-c")]);
if (headers.some(h => h.name === "ffi-borrow")) passed.add("ffi-header");
if (passed.has("readonly-pointer")) {
  for (const [name, code] of [["readonly-write", "readonly_pointer_write"], ["readonly-cast", "readonly_pointer_cast"]]) {
    const item = results.find(r => r.name === name);
    if (item.stage !== "check-rejected" || item.diagnostics[0].code !== code)
      throw Error("expected " + code + " for " + name);
  }
}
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
if (required.includes("ternary") && passed.has("ternary") &&
    rows.find(r => r.name === "format-choice")?.metrics.memory.allocatedBytes !== 0)
  throw Error("a short selected temporary should not allocate");
if (required.includes("mutable-text") && passed.has("mutable-text")) {
  for (const name of ["format-reassign", "format-append", "format-reassign-million", "format-append-million"]) {
    const row = rows.find(r => r.name === name);
    if (row?.metrics.memory.allocatedBytes !== 0 || row.metrics.memory.heapUsed !== 0 ||
        !row.sites.some(s => s.kind === "string-join" && s.storage === "local"))
      throw Error("expected a local zero-allocation string update for " + name);
  }
}
