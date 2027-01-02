// Optional. Read the sibling repositories without opening the desktop application.
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../../../", import.meta.url));
const [compiler, appDir = join(root, "../xmediabar")] = process.argv.slice(2);
if (!compiler) throw Error("node project.mjs <path to xtsc.exe> [XMediaBar root]");
const exe = resolve(compiler);
const app = resolve(appDir);
const base = join(root, "target", "xmediabar-language");
mkdirSync(base, { recursive: true });
const out = mkdtempSync(join(base, "project-"));
const read = p => readFileSync(p, "utf8").replaceAll("\r", "");
const srcDir = join(app, "src");
const files = readdirSync(srcDir, { recursive: true }).filter(p => p.endsWith(".xts")).sort();
const sources = files.map(f => read(join(srcDir, f)));
const source = sources.join("\n");
const calls = [...source.matchAll(/\bb\.(get|flag|at|real|text|str|set|command)\(\s*(?:"([^"]+)")?/g)];
const keys = calls.map(m => m[2]).filter(Boolean);
const channels = new Map();
for (const [, method, key] of calls) {
  if (!key || method === "set" || method === "command") continue;
  const channel = ["str", "text"].includes(method) ? "text" : method === "real" ? "real" : "int";
  if (!channels.has(key)) channels.set(key, new Set());
  channels.get(key).add(channel);
}
const count = pattern => [...source.matchAll(pattern)].length;
// Textual candidates, not an AST count. Keep the operator breakdown so a
// single heavily repeated idiom cannot hide other missing assignments.
function assignmentCandidates(texts, paths) {
  const operators = {};
  const locations = [];
  texts.forEach((text, file) => {
    text.split("\n").forEach((line, index) => {
      if (line.trimStart().startsWith("//")) return;
      for (const [, name, op] of line.matchAll(/\b([A-Za-z_]\w*)[ \t]*=[ \t]*\1[ \t]*([-+*]|\|(?!\|)|\/(?![/*]))/g)) {
        const key = op + "=";
        operators[key] = (operators[key] ?? 0) + 1;
        if (paths) locations.push({ file: paths[file].replaceAll("\\", "/"), line: index + 1, name, operator: key });
      }
    });
  });
  return { total: Object.values(operators).reduce((a, b) => a + b, 0), operators, locations };
}
const appAssignments = assignmentCandidates(sources, files);
const compilerAssignments = {};
for (const dir of ["compiler", "bootstrap/windows"]) {
  const path = join(root, dir);
  const modules = readdirSync(path, { recursive: true }).filter(p => p.endsWith(".xts")).sort();
  const { total, operators } = assignmentCandidates(modules.map(f => read(join(path, f))));
  compilerAssignments[dir] = { total, operators };
}
const stats = {
  files: files.length, hostDeclarations: count(/^declare fn .* from "xmb_/gm),
  calls: calls.length, literalCalls: keys.length, uniqueKeys: new Set(keys).size,
  mixedReadChannels: [...channels].filter(([, s]) => s.size > 1).map(([key]) => key),
  comparisons: count(/same\(key,\s*"/g), castsToF32: count(/\bas f32\b/g),
  castsFromGetToF32: count(/\bb\.get\([^()\n]*\)\s*as\s+f32\b/g),
  actionCases: count(/^\s*case "[^"]+":/gm),
  borrowedInputs: count(/\bborrow \w+: string\b/g),
  repeatedLeft: appAssignments.total, repeatedByOperator: appAssignments.operators, compilerAssignments,
};
function run(binary, args, cwd) {
  const p = spawnSync(binary, args, { cwd, encoding: "utf8", timeout: 90000, windowsHide: true, maxBuffer: 8 * 1024 * 1024 });
  if (p.error) throw p.error;
  if (p.status !== 0) throw Error(p.stdout + p.stderr);
  return (p.stdout || p.stderr).trim();
}
const main = ["src/main.xts", "--locked", "--release"];
const xtsc = (...args) => run(exe, [...main, ...args], app);
if (!JSON.parse(xtsc("--check", "--json")).success) throw Error("project check failed");
for (const [emit, suffix] of [["header", "h"], ["c", "c"]]) {
  const path = join(out, "app." + suffix);
  xtsc("--emit=" + emit, "-o", path);
  const text = read(path);
  stats["importsIn_" + emit] = new Set(text.match(/\bxmb_\w+/g)).size;
}
const report = JSON.parse(xtsc("--explain-alloc", "--json"));
stats.storage = {};
for (const s of report.sites) {
  const key = s.kind + "/" + s.storage;
  stats.storage[key] = (stats.storage[key] ?? 0) + 1;
}

// Only compile this label call to a storage plan. It uses an inert canvas.
const dep = JSON.parse(read(join(app, "xts.json"))).dependencies.xframe;
const path = relative(out, resolve(app, dep.path)).replaceAll("\\", "/");
writeFileSync(join(out, "xts.json"), JSON.stringify({ dependencies: { xframe: { ...dep, path } } }));
writeFileSync(join(out, "label.xts"), `import * as g from "xframe/graphics";

fn draw(c: g.Canvas, n: i32): boolean {
  const s = n.toString() + "%";
  return g.label(c, s, 0, 0, 60, 20, 12, 0, 0, 1, 0, 0, 0);
}

fn main(): i32 {
  const c: g.Canvas = { id: 0, owner: 0 };
  if (draw(c, 72)) { return 0; }
  return 1;
}
`);
const plan = JSON.parse(run(exe, ["label.xts", "--release", "--explain-alloc", "--json"], out));
stats.label = plan.sites.filter(s => s.path.endsWith("label.xts")).map(s => [s.kind, s.storage]);

// An isolated alternative for the current 29 names. Do not copy or run scene rendering.
const scenes = read(join(srcDir, "scenes.xts"));
const scene = scenes.match(/export fn name\(id: i32\): string \{[\s\S]*?\n\}/)?.[0];
if (!scene) throw Error("scenes.name changed, review the extraction pattern");
const table = scenes.match(/const names: Array<string> = \[([\s\S]*?)\];\s*export const count = names\.length;/);
const entries = [...scene.matchAll(/if \(id == (\d+)\) \{ return ("[^"]*"); \}/g)];
const labels = table ? JSON.parse("[" + table[1].trimEnd().replace(/,$/, "") + "]") : entries.map(m => JSON.parse(m[2]));
if (!labels.length || entries.some((m, i) => Number(m[1]) !== i)) throw Error("scene identifiers changed");
const n = labels.length;
writeFileSync(join(out, "scene.xts"), `import { strings } from "std";
${table?.[0] ?? ""}
${scene}
fn table(id: i32): string {
  const labels: Array<string, ${n}> = ${JSON.stringify(labels)};
  if (id < 0 || (id as usize) >= labels.length) { return ""; }
  return labels[id as usize];
}
fn main(): i32 {
  for (let i: i32 = -1; i <= ${n}; i++) {
    const a = name(i);
    const b = table(i);
    if (a.length != b.length || !strings.startsWith(a, b)) { return 1; }
  }
  return 0;
}
`);
const sceneExe = join(out, "scene.exe");
run(exe, ["scene.xts", "--release", "--no-cache", "--metrics", "-o", sceneExe], out);
stats.sceneMemory = JSON.parse(run(sceneExe, [], out)).memory;
stats.sceneCases = n + 2;
console.log("Results", out);
console.log(stats);
writeFileSync(join(out, "project.json"), JSON.stringify({ ...stats, repeatedLocations: appAssignments.locations }, null, 2) + "\n");
