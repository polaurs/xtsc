const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawn, spawnSync } = require('node:child_process');
const { setTimeout: delay } = require('node:timers/promises');
const { test } = require('node:test');
const { convert, writeConversion, ConversionError } = require('../convert.cjs');
const { loadTypeScript } = require('../typescript.cjs');
const { findCompiler, parseArguments } = require('../cli.cjs');

const root = path.resolve(__dirname, '../../..');
const cli = path.join(root, 'tools/typescript/cli.cjs');
const examples = path.join(root, 'examples/typescript-compatibility');
const compiler = path.resolve(process.env.XTSC_TS_TEST_COMPILER || path.join(root, require('../package.json').xtsCompiler));
const ts = loadTypeScript();

function fixture(t, files) {
  const directory = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'ts2xts-test-')));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  for (const [filename, content] of Object.entries(files)) {
    const target = path.join(directory, filename);
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.writeFileSync(target, content);
  }
  return directory;
}

function run(command, args, cwd) {
  const result = spawnSync(command, args, { cwd, encoding: 'utf8', timeout: 60_000 });
  assert.ifError(result.error);
  return result;
}

function native(entry, cwd, ...flags) {
  return run(process.execPath, [cli, 'run', entry, '--compiler', compiler, ...flags], cwd);
}

function reference(entry, cwd, options = {}) {
  const js = path.join(cwd, 'js');
  const program = ts.createProgram([entry], {
    strict: true, target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.NodeNext,
    moduleResolution: ts.ModuleResolutionKind.NodeNext, types: [], rootDir: cwd,
    outDir: js, rewriteRelativeImportExtensions: true,
    ...options,
  });
  const diagnostics = ts.getPreEmitDiagnostics(program);
  assert.deepEqual(diagnostics.map(item => ts.flattenDiagnosticMessageText(item.messageText, '\n')), []);
  assert.equal(program.emit().emitSkipped, false);
  return run(process.execPath, [path.join(js, path.relative(cwd, entry).replace(/\.ts$/, '.js'))], cwd);
}

function equalExecution(t, files, expected, flags = [], referenceOptions = {}) {
  const directory = fixture(t, files);
  const entry = path.join(directory, 'main.ts');
  const js = reference(entry, directory, referenceOptions);
  const xts = native(entry, directory, ...flags);
  assert.equal(js.status, 0, js.stderr);
  assert.equal(xts.status, 0, xts.stdout + xts.stderr);
  assert.equal(xts.stderr, '');
  assert.equal(xts.stdout, js.stdout);
  if (expected !== undefined) assert.equal(xts.stdout, expected);
  return directory;
}

function projectReference(entry, directory, project = 'tsconfig.json') {
  const filename = path.join(directory, project);
  const parsed = ts.getParsedCommandLineOfConfigFile(filename, {}, {
    ...ts.sys,
    onUnRecoverableConfigFileDiagnostic(diagnostic) {
      assert.fail(ts.flattenDiagnosticMessageText(diagnostic.messageText, '\n'));
    },
  });
  assert.deepEqual(parsed.errors.map(error => error.code), []);
  const program = ts.createProgram([...new Set([...parsed.fileNames, entry])], {
    ...parsed.options, noEmit: false, declaration: false, declarationMap: false,
    outDir: path.join(directory, 'js'), rootDir: path.join(directory, 'src'),
    rewriteRelativeImportExtensions: true,
  });
  assert.deepEqual(ts.getPreEmitDiagnostics(program).map(error => ts.flattenDiagnosticMessageText(error.messageText, '\n')), []);
  assert.equal(program.emit().emitSkipped, false);
  return run(process.execPath, [path.join(directory, 'js', path.relative(path.join(directory, 'src'), entry).replace(/\.ts$/, '.js'))], directory);
}

test('real CLI converts and runs hello from an external working directory', t => {
  equalExecution(t, { 'main.ts': fs.readFileSync(path.join(examples, 'convert/hello.ts'), 'utf8') }, 'Hello, XTS!\n');
});

test('xtsc selects the TypeScript adapter only for an explicit --source=ts', t => {
  const tsSource = `import { value } from "./dep";
function main(): void { console.log([value, 2].join(" ") + " function stays text"); }
main();
`;
  const directory = fixture(t, {
    '输入 file.ts': tsSource,
    'dep.ts': 'export const value = 40;',
    'broken.ts': 'const invalid: number = "bad";',
    'native.xts': 'fn main(): i32 { return 42; }',
  });
  const bin = path.join(directory, 'bin');
  fs.mkdirSync(bin);
  fs.symlinkSync(cli, path.join(bin, 'ts2xts'));
  const env = { ...process.env, PATH: [bin, path.dirname(process.execPath), process.env.PATH].join(path.delimiter),
    XTSC: path.join(directory, 'missing-compiler') };
  const invoke = (args, environment = env) => {
    const result = spawnSync(compiler, args, { cwd: directory, env: environment, encoding: 'utf8', timeout: 60_000 });
    assert.ifError(result.error);
    return result;
  };
  const expectOutput = child => {
    assert.equal(child.status, 0, child.stdout + child.stderr);
    assert.equal(child.stdout, '40 2 function stays text\n');
  };

  const input = '输入 file.ts';
  const nativeOnly = { ...env, PATH: path.dirname(process.execPath) };
  assert.equal(invoke(['run', 'native.xts', '--cc', '/usr/bin/clang'], nativeOnly).status, 42);
  assert.equal(JSON.parse(invoke(['--check', '--json', input]).stdout).diagnostics[0].code, 'input_path');
  const missingAdapter = invoke(['run', '--source=ts', input], nativeOnly);
  assert.equal(JSON.parse(missingAdapter.stdout).diagnostics[0].code, 'typescript_adapter_failed');
  const duplicate = invoke(['--source=ts', '--source=xts', input]);
  assert.equal(duplicate.status, 2);

  expectOutput(invoke(['run', '--source=ts', input, '--release', '--out-dir', 'generated', '--', '--source=invalid', '--check']));
  const lowered = fs.readFileSync(path.join(directory, 'generated', '输入 file.xts'), 'utf8');
  assert.match(lowered, /^fn main\(/m);
  assert.doesNotMatch(lowered, /^function /m);
  assert.match(lowered, /" function stays text"/);
  expectOutput(invoke(['--source=ts', 'run', input]));

  const checked = invoke([input, '--source=ts', '--check', '--json']);
  assert.equal(checked.status, 0, checked.stdout + checked.stderr);
  assert.equal(JSON.parse(checked.stdout).success, true);
  const invalid = invoke(['--source=ts', 'broken.ts', '--check', '--json']);
  assert.equal(invalid.status, 1);
  const [issue] = JSON.parse(invalid.stdout).diagnostics;
  assert.equal(issue.code, 'TS2322');
  assert.equal(issue.path, path.join(directory, 'broken.ts'));

  const built = invoke(['--source=ts', input, '--release']);
  assert.equal(built.status, 0, built.stdout + built.stderr);
  expectOutput(run(path.join(directory, '输入 file'), [], directory));
  const conflict = invoke(['--source=ts', input, '-o', 'dep.ts']);
  assert.equal(conflict.status, 1);
  assert.match(conflict.stderr, /Output would replace a TypeScript input/);
  assert.equal(fs.readFileSync(path.join(directory, 'dep.ts'), 'utf8'), 'export const value = 40;');
});

test('versioned global installation bundles TypeScript and preserves current after source failure', t => {
  const directory = fixture(t, { 'main.ts': 'console.log(42);', 'broken/package.json': '{}' });
  const prefix = path.join(directory, 'share');
  const bin = path.join(directory, 'bin');
  const installer = path.join(root, 'tools/typescript/install.cjs');
  const args = [installer, '--prefix', prefix, '--bin-dir', bin];
  const installed = run(process.execPath, args, directory);
  assert.equal(installed.status, 0, installed.stderr);
  const version = fs.readlinkSync(path.join(prefix, 'current'));
  fs.chmodSync(path.join(prefix, 'current/cli.cjs'), 0o644);
  const repeated = run(process.execPath, args, directory);
  assert.equal(repeated.status, 0, repeated.stderr);
  assert.equal(fs.readlinkSync(path.join(prefix, 'current')), version);
  assert.equal(fs.statSync(path.join(prefix, 'current/cli.cjs')).mode & 0o111, 0o111);
  assert.equal(
    fs.readFileSync(path.join(prefix, 'current/LICENSE'), 'utf8'),
    fs.readFileSync(path.join(root, 'LICENSE'), 'utf8'),
  );
  const dependency = spawnSync(process.execPath, ['-e', 'console.log(require(process.argv[1]).loadTypeScript().version)', path.join(prefix, 'current/typescript.cjs')], {
    cwd: directory, encoding: 'utf8', timeout: 30_000,
    env: { ...process.env, PATH: path.dirname(process.execPath), XTS_TYPESCRIPT_PATH: '' },
  });
  assert.ifError(dependency.error);
  assert.equal(dependency.status, 0, dependency.stderr);
  assert.equal(dependency.stdout, '6.0.3\n');
  const execution = run(path.join(bin, 'ts2xts'), ['run', 'main.ts', '--compiler', compiler], directory);
  assert.equal(execution.status, 0, execution.stdout + execution.stderr);
  assert.equal(execution.stdout, '42\n');
  const failed = run(process.execPath, [...args, '--source', path.join(directory, 'broken')], directory);
  assert.equal(failed.status, 1);
  assert.equal(fs.readlinkSync(path.join(prefix, 'current')), version);
  const changed = path.join(directory, 'changed');
  fs.cpSync(path.join(root, 'tools/typescript'), changed, { recursive: true, filter: source => path.basename(source) !== 'node_modules' });
  fs.appendFileSync(path.join(changed, 'README.md'), '\nInstallation failure fixture.\n');
  const blocked = path.join(directory, 'blocked');
  fs.mkdirSync(path.join(blocked, 'ts2xts'), { recursive: true });
  const unpublished = run(process.execPath, [installer, '--source', changed, '--prefix', prefix, '--bin-dir', blocked], directory);
  assert.equal(unpublished.status, 1);
  assert.equal(fs.readlinkSync(path.join(prefix, 'current')), version);
});

test('concurrent failed installations serialize publication and restore the previous version', async t => {
  for (const distinctPrefixes of [false, true]) {
    await t.test(distinctPrefixes ? 'two prefixes' : 'one prefix', async subtest => {
      const directory = fixture(subtest, {});
      const prefix = path.join(directory, 'share');
      const prefixes = [prefix, distinctPrefixes ? path.join(directory, 'other-share') : prefix];
      const uniquePrefixes = [...new Set(prefixes)];
      const bin = path.join(directory, 'bin');
      const installer = path.join(root, 'tools/typescript/install.cjs');
      const versions = new Map();
      for (const selected of uniquePrefixes) {
        const installed = run(process.execPath, [installer, '--prefix', selected, '--bin-dir', bin], directory);
        assert.equal(installed.status, 0, installed.stderr);
        versions.set(selected, fs.readlinkSync(path.join(selected, 'current')));
      }
      const blocked = path.join(directory, 'blocked');
      fs.mkdirSync(path.join(blocked, 'ts2xts'), { recursive: true });
      const ready = path.join(directory, 'ready');
      const release = path.join(directory, 'release');
      const holder = spawn('python3', ['-c', `import fcntl, sys, time
from pathlib import Path
with open(sys.argv[1], "a") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    Path(sys.argv[2]).touch()
    deadline = time.monotonic() + 20
    while not Path(sys.argv[3]).exists() and time.monotonic() < deadline:
        time.sleep(0.01)
`, path.join(blocked, '.ts2xts.publish.lock'), ready, release]);
      const processes = [holder];
      const completions = [new Promise(resolve => holder.on('close', resolve))];
      async function waitFor(condition) {
        for (let attempt = 0; attempt < 400; attempt++) {
          if (condition()) return;
          await delay(25);
        }
        assert.fail('Timed out waiting for installation publication');
      }
      try {
        await waitFor(() => fs.existsSync(ready));
        for (const [index, name] of ['first', 'second'].entries()) {
          const source = path.join(directory, name);
          fs.cpSync(path.join(root, 'tools/typescript'), source, { recursive: true, filter: filename => path.basename(filename) !== 'node_modules' });
          fs.appendFileSync(path.join(source, 'README.md'), `\n${name} installation fixture.\n`);
          const child = spawn(process.execPath, [installer, '--source', source, '--prefix', prefixes[index], '--bin-dir', blocked], { stdio: 'ignore' });
          processes.push(child);
          completions.push(new Promise(resolve => child.on('close', resolve)));
        }
        await waitFor(() => uniquePrefixes.every(selected => fs.readdirSync(path.join(selected, 'versions')).filter(name => !name.startsWith('.')).length === (distinctPrefixes ? 2 : 3)));
        await delay(100);
        assert.ok(processes.slice(1).every(child => child.exitCode === null));
        for (const selected of uniquePrefixes) assert.equal(fs.readlinkSync(path.join(selected, 'current')), versions.get(selected));
        fs.writeFileSync(release, 'release');
        assert.deepEqual(await Promise.all(completions.slice(1)), [1, 1]);
        for (const selected of uniquePrefixes) assert.equal(fs.readlinkSync(path.join(selected, 'current')), versions.get(selected));
      } finally {
        for (const child of processes) if (child.exitCode === null) child.kill();
        await Promise.all(completions);
      }
    });
  }
});

test('publication timeouts preserve current and clean up the prepared command', async t => {
  for (const target of ['ts2xts', 'current', 'committed']) {
    await t.test(target, subtest => {
      const directory = fixture(subtest, {});
      const prefix = path.join(directory, 'share');
      const bin = path.join(directory, 'bin');
      const installer = path.join(root, 'tools/typescript/install.cjs');
      const baseline = run(process.execPath, [installer, '--prefix', prefix, '--bin-dir', bin], directory);
      assert.equal(baseline.status, 0, baseline.stderr);
      const version = fs.readlinkSync(path.join(prefix, 'current'));
      const source = path.join(directory, 'changed');
      fs.cpSync(path.join(root, 'tools/typescript'), source, { recursive: true, filter: filename => path.basename(filename) !== 'node_modules' });
      const publisher = path.join(source, 'publish.py');
      const injected = `import time
original_replace = os.replace
def delayed_replace(source, destination):
    if Path(destination).name == ${JSON.stringify(target === 'committed' ? 'current' : target)}:
        ${target === 'committed' ? 'original_replace(source, destination)' : 'pass'}
        time.sleep(60)
        ${target === 'committed' ? 'return None' : 'pass'}
    return original_replace(source, destination)
os.replace = delayed_replace
`;
      fs.writeFileSync(publisher, fs.readFileSync(publisher, 'utf8').replace('if __name__ == "__main__":', injected + '\nif __name__ == "__main__":'));
      const preload = path.join(directory, 'timeout.cjs');
      fs.writeFileSync(preload, `const processes = require('node:child_process');
const original = processes.spawnSync;
processes.spawnSync = (command, args, options) => original(command, args,
  command === 'python3' && args[1]?.endsWith('publish.py') ? { ...options, timeout: 1000 } : options);
`);
      const pendingBin = path.join(directory, 'pending-bin');
      const result = run(process.execPath, ['--require', preload, path.join(source, 'install.cjs'), '--prefix', prefix, '--bin-dir', pendingBin], directory);
      if (target === 'committed') {
        assert.equal(result.status, 0, result.stdout + result.stderr);
        assert.notEqual(fs.readlinkSync(path.join(prefix, 'current')), version);
        assert.equal(fs.readlinkSync(path.join(pendingBin, 'ts2xts')), path.join(prefix, 'current/cli.cjs'));
      } else {
        assert.equal(result.status, 1, result.stdout + result.stderr);
        assert.match(result.stderr, /ETIMEDOUT/);
        assert.equal(fs.readlinkSync(path.join(prefix, 'current')), version);
        assert.throws(() => fs.lstatSync(path.join(pendingBin, 'ts2xts')), error => error.code === 'ENOENT');
      }
      const retry = run(process.execPath, [installer, '--source', source, '--prefix', prefix, '--bin-dir', pendingBin], directory);
      assert.equal(retry.status, 0, retry.stderr);
    });
  }
});

test('relative .js import, inferred return types, source main, numeric ++ and +=', t => {
  equalExecution(t, {
    'main.ts': fs.readFileSync(path.join(examples, 'convert/main.ts'), 'utf8'),
    'math.ts': fs.readFileSync(path.join(examples, 'convert/math.ts'), 'utf8'),
  }, 'answer=42\nremainder -2\n', ['--release']);
});

test('scalar conversions preserve argument evaluation, short circuit and primitive printing', t => {
  equalExecution(t, { 'main.ts': `
function value(n: number) { console.log(n); return n; }
function truth() { return true; }
console.log(value(20) + value(22));
console.log(truth() && false);
console.log("abc");
console.log("value=" + true);
let count = 2;
count--; --count;
console.log(count);
console.log();
` }, '20\n22\n42\nfalse\nabc\nvalue=true\n0\n\n');
});

test('Math min/max, remainder and console.log preserve NaN, negative zero and infinities', t => {
  equalExecution(t, { 'main.ts': `
console.log(Math.max(0 / 0, 1));
console.log(Math.min(1, 0 / 0));
console.log(Math.max(-0, 0), Math.min(-0, 0));
console.log(Math.min(), Math.max());
console.log(Math.max(-0));
console.log(-0 % 3);
console.log(-8 % 3, 8 % -3);
console.log(Math.abs(-1.5), Math.sqrt(4), Math.floor(-1.5), Math.ceil(-0.5), Math.trunc(-0.5));
console.log(0.1 + 0.2, 1e-7, 1e21);
` });
});

test('read-only records, tagged unions, interface fields and both type-only import forms', t => {
  const directory = equalExecution(t, {
    'types.ts': `export interface Value { readonly id: number; value: number; }
export type Outcome = { readonly kind: "ok"; readonly value: number; } | { readonly kind: "error"; };
export function read(value: Value) { return value.value; }
`,
    'main.ts': `import type { Outcome } from "./types.ts";
import { type Value, read } from "./types.ts";
function result(o: Outcome) { if (o.kind === "ok") { return o.value; } return 0; }
const value: Value = { id: 1, value: 42 };
const copy: Value = value;
console.log(read(copy));
console.log(result({ kind: "ok", value: 42 }));
`,
  }, '42\n42\n');
  const converted = convert(path.join(directory, 'main.ts'));
  const generated = converted.files.get(converted.entry);
  assert.match(generated, /readonly id: number;/);
  assert.match(generated, /readonly kind: "ok";/);
  assert.match(generated, /readonly value: number;/);
});

test('namespace imports and exported main are renamed consistently', t => {
  equalExecution(t, {
    'dep.ts': 'export function main() { return 42; }',
    'main.ts': 'import * as dep from "./dep"; console.log(dep.main());',
  }, '42\n');
});

test('bundled module symbols and inferred named returns preserve distinct same-named types', t => {
  equalExecution(t, {
    'a.ts': 'export type Item = { text: string; }; export function make() { const item: Item = { text: "XTS" }; return item; } export function label(item: Item) { return item.text; }',
    'b.ts': 'export interface Item { value: number; } export function make() { const item: Item = { value: 42 }; return item; }',
    'main.ts': 'import * as a from "./a"; import * as b from "./b"; const first = a.make(); const second = b.make(); console.log(`${a.label(first)} ${second.value}`);',
  }, 'XTS 42\n');
});

test('supported existing compatibility probes convert, check and execute', async t => {
  const supported = {
    'numerics-and-control': ['result', '6', '42\n'],
    'relative-named-import': ['result', '', '42\n'],
    'tagged-union': ['result', '{ kind: "ok", value: 42 }', '42\n'],
    'record-and-template': ['label', '{ x: 20, y: 22 }', 'point=42\n'],
    'fields-only-interface': ['read', '{ value: 42 }', '42\n'],
    'js-global-math': ['result', '', '42\n'],
    'type-only-import': ['read', '{ value: 42 }', '42\n'],
    'default-export': ['default', '', '42\n'],
    'generic-function': ['identity', '42', '42\n'],
    'closure': ['result', '40', '42\n'],
    'ordinary-class': ['result', '', '1\n'],
    'typescript-overloads': ['result', '42', '42\n'],
  };
  supported['standard-array-map'] = ['result', '[21]', '42\n', '.join(",")'];
  for (const [name, [functionName, argument, expected, suffix = '']] of Object.entries(supported)) {
    await t.test(name, subtest => {
      equalExecution(subtest, {
        'subject.ts': fs.readFileSync(path.join(examples, `cases/${name}.ts`), 'utf8'),
        'dep.ts': fs.readFileSync(path.join(examples, 'fixtures/dep.ts'), 'utf8'),
        'main.ts': functionName === 'default' ? 'import result from "./subject"; console.log(result());' :
          `import { ${functionName} } from "./subject"; console.log(${functionName}(${argument})${suffix});`,
      }, expected);
    });
  }
});

test('shared type/value names, empty statements and unimported inferred record types run', t => {
  equalExecution(t, {
    'dep.ts': 'export interface Box { value: number }; export function Box(value: number): Box { return { value }; }',
    'main.ts': '; import { Box } from "./dep"; const box = Box(42); console.log(box.value); for (let i = 0; i < 1; i++);',
  }, '42\n');
});

test('default, renamed, type and namespace imports resolve through re-export barrels', t => {
  equalExecution(t, {
    'dep.ts': 'export interface Box { value: number; } export default function build(value: number): Box { return { value }; } export function read(box: Box) { return box.value; }',
    'barrel.ts': 'export { default as make, read as value, type Box as Item } from "./dep.js"; export * as original from "./dep";',
    'main.ts': 'import make, { read as get, type Box as B } from "./dep"; import * as barrel from "./barrel"; import { make as create, type Item } from "./barrel"; const box: B = make(20); const other: barrel.Item = create(22); const copy: Item = other; console.log(get(box) + barrel.value(copy)); console.log(barrel.original.read(other));',
  }, '42\n22\n');
});

test('anonymous default functions, export assignment aliases and export-star chains run', t => {
  equalExecution(t, {
    'a.ts': 'export default function(value: number) { return value + 2; }',
    'b.ts': 'function answer() { return 40; } export default answer; export { answer as base };',
    'c.ts': 'export * from "./b"; export { default } from "./a";',
    'main.ts': 'import add from "./c"; import { base as get } from "./c"; import value from "./b"; console.log(add(get())); console.log(value());',
  }, '42\n40\n');
});

test('side-effect imports of declaration-only modules are valid and named default functions recurse', t => {
  equalExecution(t, {
    'dep.ts': 'export default function sum(n: number): number { if (n === 0) return 0; return n + sum(n - 1); }',
    'main.ts': 'import "./dep"; import sum from "./dep"; console.log(sum(6) * 2);',
  }, '42\n');
});

test('re-export cycles and non-function default expressions fail before output', async t => {
  for (const [name, files, code] of [
    ['cycle', { 'main.ts': 'export * from "./dep";', 'dep.ts': 'export * from "./main";' }, 'circular_import'],
    ['mixed type cycle', { 'main.ts': 'export type { Box } from "./dep";', 'dep.ts': 'import type { Box } from "./main"; export interface Box { value: number; }' }, 'circular_import'],
  ]) {
    await t.test(name, subtest => {
      const directory = fixture(subtest, files);
      assert.throws(() => convert(path.join(directory, 'main.ts')), error =>
        error instanceof ConversionError && error.diagnostics[0].code === code);
    });
  }
});

test('generic function instances infer primitives, explicit types and named records', t => {
  equalExecution(t, { 'main.ts': `
type Box = { value: number; };
function identity<T>(value: T): T { let copy = value; return copy; }
function read<T extends Box>(box: T) { return box.value; }
function text<T extends number | string | boolean>(value: T) { return value.toString(); }
const box: Box = { value: 42 };
console.log(identity(42));
console.log(identity<string>("XTS"));
console.log(identity(true));
console.log(identity(box).value);
console.log(read(box));
console.log(text(42)); console.log(text("XTS")); console.log(text(false));
` }, '42\nXTS\ntrue\n42\n42\n42\nXTS\nfalse\n');
});

test('nested and recursive generic calls, multiple parameters and default types run', t => {
  equalExecution(t, {
    'dep.ts': `export function identity<T>(value: T) { return value; }
export function choose<T, U = T>(left: T, right: U): U { return right; }
export function answer<T = number>(): number { return 42; }
export function unused<T>(): number { return 42; }
`,
    'main.ts': `import * as dep from "./dep";
function outer<T>(value: T): T { return dep.identity<T>(value); }
function sum<T extends number>(n: T): number { if (n <= 0) return 0; return n + sum<number>(n - 1); }
function count<T>(n: number): number { if (n === 0) return 42; return count<T>(n - 1); }
console.log(outer(42)); console.log(outer("XTS"));
console.log(dep.choose<number>(40, 42)); console.log(dep.choose(0, "XTS"));
console.log(dep.answer()); console.log(dep.unused()); console.log(sum(6) * 2);
console.log(count(2)); console.log(count<any>(2)); console.log(count<unknown>(2));
`,
  }, '42\nXTS\n42\nXTS\n42\n42\n42\n42\n42\n42\n');
});

test('generic literal types reuse instances and output is deterministic', t => {
  const directory = fixture(t, { 'main.ts': 'function identity<T>(value: T): T { return value; } console.log(identity(40)); console.log(identity(42)); console.log(identity("a")); console.log(identity("b"));' });
  const result = convert(path.join(directory, 'main.ts'));
  const output = result.files.get(result.entry);
  assert.equal((output.match(/fn .*_identity_instance\d+/g) || []).length, 2);
  assert.doesNotMatch(output, /identity<T>|value: T/);
  assert.deepEqual([...convert(path.join(directory, 'main.ts')).files], [...result.files]);
});

test('runnable generic example uses default re-export, renamed import and namespace type', t => {
  equalExecution(t, {
    'main.ts': fs.readFileSync(path.join(examples, 'convert/generics.ts'), 'utf8'),
    'modules/index.ts': fs.readFileSync(path.join(examples, 'convert/modules/index.ts'), 'utf8'),
    'modules/generic.ts': fs.readFileSync(path.join(examples, 'convert/modules/generic.ts'), 'utf8'),
  }, 'record=42\nXTS\ntrue\n');
});

// Overload signatures stay inside the static, fixed-arity number/string slice:
// every declared signature becomes a concrete native signature and the single
// implementation body serves all calls. Function-typed overloads, unions at
// call sites, optional/rest parameters and generic overload signatures are
// outside this slice and are not exercised here.
test('migrated overload probe runs both number and string signatures', t => {
  equalExecution(t, {
    'subject.ts': fs.readFileSync(path.join(examples, 'cases/typescript-overloads.ts'), 'utf8'),
    'main.ts': 'import { result } from "./subject"; console.log(result(42)); console.log(result("XTS"));',
  }, '42\nXTS\n');
});

test('overloaded signatures specialize number and string parameters and returns', t => {
  equalExecution(t, { 'main.ts': `
function pick(value: number): number;
function pick(value: string): string;
function pick(value: number | string): number | string {
  return value;
}
console.log(pick(40) + 2);
console.log(pick("XT") + "S");
` }, '42\nXTS\n');
});

test('overload calls evaluate arguments once and enter the implementation once', t => {
  equalExecution(t, { 'main.ts': `
let calls = 0;
function result(value: number): number;
function result(value: string): string;
function result(value: number | string): number | string {
  calls += 1;
  console.log("implementation");
  return value;
}
function argument(value: number) { console.log("argument"); return value; }
console.log(result(argument(40)) + 2);
console.log(result("XTS"));
console.log(calls);
` }, 'argument\nimplementation\n42\nimplementation\nXTS\n2\n');
});

test('renamed and namespace imports dispatch overloads across modules', t => {
  equalExecution(t, {
    'dep.ts': `
let calls = 0;
export function pick(value: number): number;
export function pick(value: string): string;
export function pick(value: number | string): number | string {
  calls += 1;
  console.log("dep-implementation");
  return value;
}
export function count() { return calls; }
`,
    'main.ts': `
import { pick as choose, count } from "./dep";
import * as dep from "./dep";
function argument() { console.log("argument"); return 40; }
console.log(choose(argument()) + 2);
console.log(dep.pick("XTS"));
console.log(count());
`,
  }, 'argument\ndep-implementation\n42\ndep-implementation\nXTS\n2\n');
});

test('invalid overload calls keep the TypeScript source diagnostic', async t => {
  const declarations = `function result(value: number): number;
function result(value: string): string;
function result(value: number | string): number | string { return value; }
`;
  for (const [name, call] of [
    ['boolean argument', 'console.log(result(true));'],
    ['union argument', 'function forward(value: number | string) { console.log(result(value)); }'],
  ]) {
    await t.test(name, subtest => {
      const source = declarations + call;
      const directory = fixture(subtest, { 'main.ts': source });
      assert.throws(() => convert(path.join(directory, 'main.ts')), error => {
        assert.equal(error instanceof ConversionError, true, error.stack);
        assert.equal(error.diagnostics[0].code, 'TS2769', error.message);
        assert.equal(error.diagnostics[0].path, path.join(directory, 'main.ts'));
        assert.equal(error.diagnostics[0].line, source.split('\n').length);
        assert.ok(error.diagnostics[0].column >= 1);
        assert.match(error.diagnostics[0].message, /No overload matches this call/);
        return true;
      });
    });
  }
});

test('runnable overload example uses one implementation for number and string', t => {
  equalExecution(t, { 'main.ts': fs.readFileSync(path.join(examples, 'convert/overloads.ts'), 'utf8') },
    'argument\n42\nXTS\n2\n');
});

test('overload specialization emits the exact dependencies checked during conversion', t => {
  const original = 'export function read(): number { return 42; }';
  const directory = fixture(t, {
    'dep.ts': original,
    'main.ts': 'import { read } from "./dep";\n' +
      fs.readFileSync(path.join(examples, 'cases/typescript-overloads.ts'), 'utf8') +
      '\nconsole.log(result(read()));',
  });
  const dep = path.join(directory, 'dep.ts');
  const entry = path.join(directory, 'main.ts');
  const readFile = fs.readFileSync;
  let replaced = false;
  const mock = t.mock.method(fs, 'readFileSync', function (filename, ...args) {
    const bytes = readFile.call(this, filename, ...args);
    if (filename === dep && !replaced) {
      replaced = true;
      fs.writeFileSync(dep, 'export function read(): number { return "changed"; }');
    }
    return bytes;
  });
  const result = convert(entry);
  mock.mock.restore();
  assert.ok(replaced);
  assert.equal(result.sources.find(s => s.path === dep).sha256,
    require('node:crypto').createHash('sha256').update(original).digest('hex'));
  assert.throws(() => convert(entry), error => error.diagnostics?.some(d => d.path === dep && d.code === 'TS2322'));
});

test('overload errors retain source positions for unchecked calls, incompatible bodies and nested signatures', async t => {
  const group = fs.readFileSync(path.join(examples, 'cases/typescript-overloads.ts'), 'utf8');
  for (const [name, source, expectedLine] of [
    ['noCheck fallback candidate', group + '\nresult(true);', group.split('\n').length + 1],
    ['noCheck call inside console.log', group + '\nconsole.log(result(true));', group.split('\n').length + 1],
    ['incompatible specialized return', group.replace('return value;', 'return 42;'), 4],
    ['nested declarations', 'function outer() {\n' + group.replaceAll('export ', '') + '\n}', 2],
  ]) {
    await t.test(name, subtest => {
      const directory = fixture(subtest, { 'main.ts': source, 'tsconfig.json': '{"compilerOptions":{"noCheck":true}}' });
      const entry = path.join(directory, 'main.ts');
      assert.throws(() => convert(entry), error => error.diagnostics?.some(d =>
        d.path === entry && d.line === expectedLine && d.code === 'unsupported_overload'));
    });
  }
});

test('default CLI selects the verified bundle and runs the interface/generic example', t => {
  const configured = process.env.XTSC;
  try {
    delete process.env.XTSC;
    assert.equal(findCompiler(), path.join(root, require('../package.json').xtsCompiler));
    assert.equal(findCompiler('/explicit/compiler'), '/explicit/compiler');
    process.env.XTSC = '/environment/compiler';
    assert.equal(findCompiler(), '/environment/compiler');
    delete process.env.XTSC;
    const directory = fixture(t, {});
    const child = run(process.execPath, [cli, 'run', path.join(examples, 'convert/generics.ts')], directory);
    assert.equal(child.status, 0, child.stdout + child.stderr);
    assert.equal(child.stdout, 'record=42\nXTS\ntrue\n');
  } finally {
    if (configured === undefined) delete process.env.XTSC;
    else process.env.XTSC = configured;
  }
});

test('namespace receiver expressions retain validation before static call lowering', async t => {
  for (const [name, expression] of [
    ['comma receiver', '(console.log("side"), dep).value()'],
    ['conditional receiver', '(side() ? dep : dep).value()'],
    ['generic comma receiver', '(console.log("side"), dep).identity(42)'],
    ['generic conditional receiver', '(side() ? dep : dep).identity<number>(42)'],
  ]) {
    await t.test(name, subtest => {
      const directory = fixture(subtest, {
        'dep.ts': 'export function value() { return 42; } export function identity<T>(value: T): T { return value; }',
        'main.ts': `import * as dep from "./dep"; function side() { console.log("side"); return true; } console.log(${expression});`,
      });
      assert.throws(() => convert(path.join(directory, 'main.ts')), error =>
        error instanceof ConversionError && error.diagnostics[0].code === 'unsupported_ts');
    });
  }
  await t.test('parenthesized pure receiver', subtest => {
    equalExecution(subtest, {
      'dep.ts': 'export function value() { return 42; }',
      'main.ts': 'import * as dep from "./dep"; console.log((dep).value());',
    }, '42\n');
  });
});

test('generic unsupported layouts and called unsupported bodies keep original diagnostics', async t => {
  for (const [name, source, code] of [
    ['called throw', 'function identity<T>(value: T): T { throw value; } console.log(identity(42));', 'unsupported_ts'],
    ['default parameter', 'function value<T>(n: T = 42 as T): T { return n; } console.log(value<number>());', 'unsupported_ts'],
    ['runtime any layout', 'function identity<T>(value: T): T { return value; } identity<any>(42);', 'unsupported_type'],
    ['runtime unknown layout', 'function identity<T>(value: T): T { return value; } identity<unknown>(42);', 'unsupported_type'],
  ]) {
    await t.test(name, subtest => {
      const directory = fixture(subtest, { 'main.ts': source });
      assert.throws(() => convert(path.join(directory, 'main.ts')), error =>
        error instanceof ConversionError && error.diagnostics[0].code === code);
    });
  }
});

test('closures preserve mutable captures across returned functions and independent activations', t => {
  equalExecution(t, { 'main.ts': `
function counter(start: number) {
  let value = start;
  const next = () => { return value++; };
  value += 1;
  return next;
}
const first = counter(40);
const second = counter(0);
console.log(first(), first(), second(), first());
` }, '41 42 1 43\n');
});

test('runnable closure example covers returned counters, callbacks and loop cells', t => {
  equalExecution(t, { 'main.ts': fs.readFileSync(path.join(examples, 'convert/closures.ts'), 'utf8') },
    'counter=41,42\ncallback=42\niteration=0\n');
});

test('function type aliases, contextual arrow parameters and module function values run', t => {
  equalExecution(t, {
    'dep.ts': 'export function add(n: number) { return n + 2; }',
    'main.ts': `import { add } from "./dep";
type Transform = (n: number) => number;
function apply(value: number, transform: Transform): number { return transform(value); }
const twice: Transform = n => n * 2;
console.log(apply(21, twice)); console.log(apply(40, add));
let selected: Transform = twice; selected = add; console.log(selected(40));
function ignore(value: number, callback: (n: number) => void) { callback(value); }
ignore(40, add);
function fixed() { return 42; }
console.log(apply(1, fixed));
`,
  }, '42\n42\n42\n42\n');
});

test('parenthesized function aliases and compatible callback unions normalize to function values', t => {
  equalExecution(t, { 'main.ts': `
type Action = ((value: number) => number);
type Either = Action | (() => number);
const add: Action = value => value + 2;
function apply(callback: Either) { return callback(40); }
console.log(apply(add)); console.log(apply(() => 42));
` }, '42\n42\n');
});

test('nested function declarations hoist, recurse and share captured bindings', t => {
  equalExecution(t, { 'main.ts': `
function make(start: number) {
  let value = start;
  function even(n: number): boolean { if (n === 0) return true; return odd(n - 1); }
  function odd(n: number): boolean { if (n === 0) return false; return even(n - 1); }
  function next() { value += 1; if (even(value)) return value; return value + 1; }
  return next;
}
const next = make(40); console.log(next(), next());
const fact = function factorial(n: number): number { if (n <= 1) return 1; return n * factorial(n - 1); };
console.log(fact(5));
` }, '42 42\n120\n');
});

test('nested returned closures retain transitive captures and string storage', t => {
  equalExecution(t, { 'main.ts': `
function factory(seed: string) {
  const text = seed + "!";
  return (n: number) => { return () => text + n; };
}
const middle = factory("XTS");
const first = middle(42); const second = middle(43);
console.log(first()); console.log(second()); console.log(first());
` }, 'XTS!42\nXTS!43\nXTS!42\n');
});

test('function identity distinguishes fresh closures while aliases share identity', t => {
  equalExecution(t, { 'main.ts': `
function make() { return () => 42; }
const first = make(); const alias = first; const second = make();
console.log(first === alias, first === second, first !== second);
function answer() { return 42; }
const selected = answer;
console.log(answer === selected);
` }, 'true false true\ntrue\n');
});

test('for-let captures get per-iteration cells across continue and break', t => {
  equalExecution(t, { 'main.ts': `
let first: () => number = () => -1;
let second: () => number = () => -1;
let third: () => number = () => -1;
for (let i = 0; i < 4; i++) {
  const current = () => i;
  if (i === 0) { first = current; continue; }
  if (i === 1) second = current;
  if (i === 2) { third = current; break; }
}
console.log(first(), second(), third());
` }, '0 1 2\n');
});

test('entry globals and captured function bindings share state', t => {
  equalExecution(t, { 'main.ts': `
let value = 40;
function read() { return value; }
const update = () => { value += 2; return value; };
console.log(read()); console.log(update()); console.log(read());
function answer(n: number) { return n + 2; }
function twice(n: number) { return n * 2; }
const original = answer;
let selected = answer;
const select = () => { selected = twice; };
select();
console.log(selected(21)); console.log(original(40)); console.log(selected === twice);
` }, '40\n42\n42\n42\n42\ntrue\n');
});

test('closures inside generic instances retain concrete captured types', t => {
  equalExecution(t, { 'main.ts': `
function keep<T>(value: T) { return () => value; }
const numberValue = keep(42); const stringValue = keep("XTS");
console.log(numberValue()); console.log(stringValue());
` }, '42\nXTS\n');
});

test('uninstantiated generic captures preserve consistent hidden-context signatures', t => {
  equalExecution(t, { 'main.ts': `
function answer() { return 42; }
let value = 40;
function unused<T>() { return value; }
console.log(answer());
` }, '42\n');
});

test('closure argument evaluation order observes shared mutations', t => {
  equalExecution(t, { 'main.ts': `
let value = 0;
const next = () => { value++; return value; };
const add = (a: number, b: number) => a + b;
console.log(add(next(), next())); console.log(value);
const set = () => { return value = 42; };
console.log(set());
` }, '3\n2\n42\n');
});

test('lifted templates and literals preserve cooked and raw text', t => {
  equalExecution(t, { 'main.ts': [
    'const interpolate = (value: string) => `prefix=${value}!`;',
    'const plain = () => `plain`;',
    'const escaped = (value: string) => `a\\n${value}\\t!`;',
    'const quote = () => "quote=\\\"XTS\\\"";',
    'const unicode = (value: string) => `\\u4F60${value}\\u597D`;',
    'const special = () => "\\b\\f\\u2028\\u2029";',
    'console.log(interpolate("XTS")); console.log(plain()); console.log(escaped("🦊")); console.log(quote());',
    'console.log(unicode("XTS")); console.log(special());',
  ].join('\n') }, 'prefix=XTS!\nplain\na\n🦊\t!\nquote="XTS"\n你XTS好\n\b\f\u2028\u2029\n');
});

test('closure globals map console and Math without capturing library declarations', t => {
  equalExecution(t, { 'main.ts': 'const run = (value: number) => { console.log(Math.max(value, 42)); }; run(40); const emit = (value: number) => console.log(value); emit(43); function again(value: number) { return emit(value); } again(44); const repeat = (value: number) => { return console.log(value); }; repeat(45);' }, '42\n43\n44\n45\n');
});

test('generic mutable closure instances keep dispatcher and cell types separate', t => {
  equalExecution(t, { 'main.ts': `
function make<T>(value: T) {
  const get = () => value;
  return (next: T) => { value = next; return get(); };
}
const numberValue = make(40); const stringValue = make("before");
console.log(numberValue(42)); console.log(stringValue("XTS")); console.log(numberValue(43));
` }, '42\nXTS\n43\n');
});

test('nested closures capture the self binding of a named function expression', t => {
  equalExecution(t, { 'main.ts': `
const result = function recur(n: number): number {
  const next = () => recur(n - 1);
  if (n === 0) return 42;
  return next();
};
console.log(result(3));
` }, '42\n');
});

test('for-let initializer captures retain their initial environment', t => {
  equalExecution(t, { 'main.ts': `
let initial: () => number = () => -1;
function initialize(callback: () => number) { initial = callback; return 0; }
for (let i = initialize(() => i); i < 1; i++) { i += 1; }
console.log(initial());
` }, '0\n');
});

test('for-let condition and update captures follow JavaScript iteration environments', t => {
  equalExecution(t, { 'main.ts': `
let observed: () => number = () => -1;
let updated: () => number = () => -1;
let first: () => number = () => -1;
function condition(callback: () => number, result: boolean) { observed = callback; return result; }
function update(callback: () => number, previous: number) { updated = callback; }
for (let i = 0; condition(() => i, i < 2); update(() => i, i++)) {
  if (i === 0) first = () => i;
}
console.log(first(), observed(), updated());
` }, '0 2 2\n');
});

test('captured reads and writes before initialization fail with matching visible effects', async t => {
  for (const [name, source, output] of [
    ['read', 'const read = () => value; console.log("before"); read(); let value = 42;', 'before\n'],
    ['write', 'const write = () => { value = side(); }; function side() { console.log("side"); return 42; } write(); let value = 0;', 'side\n'],
    ['compound write', 'const write = () => { value += side(); }; function side() { console.log("side"); return 42; } console.log("before"); write(); let value = 0;', 'before\n'],
    ['loop initializer', 'function initialize(callback: () => number) { return callback(); } for (let i: number = initialize(() => i); i < 1; i++) {}', ''],
  ]) {
    await t.test(name, subtest => {
      const directory = fixture(subtest, { 'main.ts': source });
      const entry = path.join(directory, 'main.ts');
      const js = reference(entry, directory);
      const xts = native(entry, directory);
      assert.equal(js.status, 1, js.stderr);
      assert.match(js.stderr, /ReferenceError/);
      assert.equal(xts.status, 1, xts.stdout + xts.stderr);
      assert.equal(xts.stdout, output);
      assert.equal(xts.stdout, js.stdout);
    });
  }
});

test('callback parameter and result variance projects nested records once', t => {
  equalExecution(t, { 'main.ts': `
type Small = { value: number; };
type Large = { value: number; other: number; };
type SmallBox = { item: Small; };
type LargeBox = { item: Large; };
function read(value: SmallBox): number { return value.item.value; }
function use(value: LargeBox, callback: (value: LargeBox) => number) { return callback(value); }
const large: LargeBox = { item: { value: 42, other: 1 } };
console.log(use(large, read));
let calls = 0;
function build(): LargeBox { calls++; return large; }
function receive(callback: () => SmallBox) { return callback().item.value; }
console.log(receive(build)); console.log(calls);
const closure = (): LargeBox => { calls++; return large; };
console.log(receive(closure)); console.log(calls);
` }, '42\n42\n1\n42\n2\n');
});

test('captured shorthand fields read current bindings and function values', t => {
  equalExecution(t, { 'main.ts': `
type Box = { value: number; };
type Action = { run: () => number; };
function update(value: number): Box { const change = () => { value++; }; change(); return { value }; }
console.log(update(41).value);
function action(): Action { let value = 40; const run = () => { value += 2; return value; }; return { run }; }
const item = action(); console.log(item.run()); console.log(item.run());
` }, '42\n42\n44\n');
});

test('closure allocation cleanup passes ASan, UBSan and allocation accounting', t => {
  const directory = fixture(t, { 'main.ts': `
function keep<T>(value: T) { return () => value; }
let first: () => number = () => -1;
let last: () => number = () => -1;
for (let i = 0; i < 256; i++) {
  const current = () => i;
  if (i === 0) first = current;
  last = current;
}
console.log(first(), last());
console.log(keep(42)()); console.log(keep("XTS")());
const values: number[] = [];
for (let i = 0; i < 1024; i++) { values.push(i); }
values.length = 65; values.length = 100;
console.log(values[64], values[65]);
console.log(values.join(",").length);
const leaf: () => void = () => 42;
let nested: void[] = [leaf()];
for (let index = 1; index < 10000; index++) {
  const previous = nested;
  const child: () => void = () => previous;
  nested = [child()];
}
console.log(nested.join()); console.log(nested.join());
` });
  checkAllocationCleanup(directory, '0 255\n42\nXTS\n64 undefined\n219\n42\n42\n');
});

test('ordinary class allocation cleanup passes ASan, UBSan and allocation accounting', t => {
  const directory = fixture(t, { 'main.ts': `
class Counter {
  value: number;
  constructor(value: number) { this.value = value; }
  tick(): number { return ++this.value; }
}
for (let i = 0; i < 4096; i++) {
  const value = new Counter(i);
  value.tick();
}
` });
  checkAllocationCleanup(directory, '', 4096);
});

function checkAllocationCleanup(directory, output, peak) {
  const result = convert(path.join(directory, 'main.ts'));
  const entry = writeConversion(result, path.join(directory, 'generated'));
  const cSource = path.join(directory, 'main.c');
  const generated = run(compiler, [entry, '--emit=c', '--no-cache', '-o', cSource], directory);
  assert.equal(generated.status, 0, generated.stdout + generated.stderr);
  const instrumented = path.join(directory, 'instrumented.c');
  const code = fs.readFileSync(cSource, 'utf8')
    .replaceAll('XTS_ASM_LABEL("calloc")', 'XTS_ASM_LABEL("xts_test_calloc")')
    .replaceAll('XTS_ASM_LABEL("free")', 'XTS_ASM_LABEL("xts_test_free")');
  assert.match(code, /XTS_ASM_LABEL\("xts_test_calloc"\)/);
  assert.match(code, /XTS_ASM_LABEL\("xts_test_free"\)/);
  fs.writeFileSync(instrumented, code);
  const wrapper = path.join(directory, 'allocation.c');
  fs.writeFileSync(wrapper, `
#include <stdio.h>
#include <stdlib.h>
static size_t outstanding;
static size_t maximum;
static int registered;
static void check_allocations(void) {
  if (outstanding != 0 || ${peak === undefined ? 'maximum < 256' : `maximum != ${peak}`}) {
    fprintf(stderr, "allocation check failed: live=%zu peak=%zu\\n", outstanding, maximum);
    abort();
  }
}
static void record(void *pointer) {
  if (!registered) { atexit(check_allocations); registered = 1; }
  if (pointer) { outstanding++; if (outstanding > maximum) maximum = outstanding; }
}
void *xts_test_malloc(size_t size) { void *pointer = malloc(size); record(pointer); return pointer; }
void *xts_test_calloc(size_t count, size_t size) { void *pointer = calloc(count, size); record(pointer); return pointer; }
void xts_test_free(void *pointer) { if (pointer) outstanding--; free(pointer); }
`);
  const clang = process.env.XTSC_TS_TEST_CC || process.env.XTSC_CC || 'clang';
  const bundledRuntime = path.resolve(path.dirname(compiler), '../sources/src');
  const runtime = fs.existsSync(path.join(bundledRuntime, 'runtime/format.c')) ? bundledRuntime : path.join(root, 'src');
  const flags = ['-std=c11', '-O1', '-g', '-ffp-contract=off', '-fsanitize=address,undefined', '-fno-omit-frame-pointer', '-I', runtime];
  const object = path.join(directory, 'main.o');
  const compiled = run(clang, [...flags, '-Dmalloc=xts_test_malloc', '-Dcalloc=xts_test_calloc', '-Dfree=xts_test_free', '-c', instrumented, '-o', object], directory);
  assert.equal(compiled.status, 0, compiled.stdout + compiled.stderr);
  const binary = path.join(directory, 'sanitized');
  const linked = run(clang, [...flags, object, wrapper, ...(result.links || []).map(filename => path.join(directory, 'generated', filename)), '-lm', '-o', binary], directory);
  assert.equal(linked.status, 0, linked.stdout + linked.stderr);
  const previous = process.env.ASAN_OPTIONS;
  try {
    process.env.ASAN_OPTIONS = 'detect_leaks=0:halt_on_error=1';
    const execution = run(binary, [], directory);
    assert.equal(execution.status, 0, execution.stdout + execution.stderr);
    assert.equal(execution.stderr, '');
    assert.equal(execution.stdout, output);
  } finally {
    if (previous === undefined) delete process.env.ASAN_OPTIONS;
    else process.env.ASAN_OPTIONS = previous;
  }
}

test('unsupported closure reflection and surrogate literals keep original diagnostics', async t => {
  for (const [name, source, code] of [
    ['function length', 'const f = () => 42; console.log(f.length);', 'unsupported_closure'],
    ['function name', 'const f = () => 42; console.log(f.name);', 'unsupported_closure'],
    ['function source', 'const f = () => 42; console.log(f.toString());', 'unsupported_closure'],
    ['function call', 'const f = () => 42; console.log(f.call(null));', 'unsupported_closure'],
    ['string surrogate', 'const f = () => "\\uD800"; console.log(f());', 'unsupported_string'],
    ['template surrogate', 'const f = () => `\\uD800`; console.log(f());', 'unsupported_string'],
    ['async lambda', 'const f = async () => 42; f();', 'unsupported_closure'],
  ]) {
    await t.test(name, subtest => {
      const directory = fixture(subtest, { 'main.ts': source });
      assert.throws(() => convert(path.join(directory, 'main.ts')), error => {
        assert.equal(error instanceof ConversionError, true, error.stack);
        assert.equal(error.diagnostics[0].code, code, error.message);
        assert.equal(error.diagnostics[0].path, path.join(directory, 'main.ts'));
        return true;
      });
    });
  }
});

test('remaining existing probes report explicit unsupported features', async t => {
  for (const name of ['async-await', 'package-with-declaration']) {
    await t.test(name, subtest => {
      const directory = fixture(subtest, { 'main.ts': fs.readFileSync(path.join(examples, `cases/${name}.ts`), 'utf8') });
      assert.throws(() => convert(path.join(directory, 'main.ts')), error =>
        error instanceof ConversionError && error.diagnostics.some(item => item.code.startsWith('unsupported_')));
    });
  }
});

test('ordinary classes preserve alias writes, independent identity and typed returns', t => {
  equalExecution(t, { 'main.ts': fs.readFileSync(path.join(examples, 'convert/classes.ts'), 'utf8') }, '42 41\ntrue false\n');
});

test('ordinary class arguments, initializers, direct calls and field updates keep evaluation order', t => {
  equalExecution(t, { 'main.ts': `
function trace(label: string, value: number): number { console.log(label); return value; }
class Value {
  prior: number = this.read();
  base = trace('field', 1);
  label = 'initial';
  active = false;
  constructor(base: number) { console.log('ctor'); this.base = base; }
  read(): number { return this.base; }
  add(step: number): number { return this.base += step; }
}
const first = new Value(trace('arg', 20));
console.log(first.prior);
function receiver(): Value { console.log('receiver'); return first; }
function rhs(): number { console.log('rhs'); first.base = 50; return 2; }
console.log(receiver().base += rhs());
console.log(receiver().add(trace('method-arg', 17)));
console.log(receiver().base++, ++first.base);
first.label = 'named';
first.active = true;
console.log(first.active, first.label, typeof receiver());
` }, 'arg\nfield\nctor\nundefined\nreceiver\nrhs\n22\nreceiver\nmethod-arg\n39\nreceiver\n39 41\nreceiver\ntrue named object\n');
});

test('ordinary classes pass through module aliases, rebinding and closures', t => {
  equalExecution(t, {
    'a.ts': 'export class Counter { value = 40; tick(): void { this.value += 1; } }',
    'b.ts': 'export { Counter as Meter } from "./a";',
    'main.ts': `import * as api from './b';
import { Meter as Counter } from './b';
type Item = Counter;
function keep(value: Item): () => Item { return () => value; }
let first = new api.Meter();
const alias = keep(first);
const other = new Counter();
first = other;
alias().tick(); alias().tick();
console.log(alias().value, first.value, alias() !== other, first === other);
`,
  }, '42 40 true true\n');
});

test('ordinary classes keep their concrete types through generic specialization', t => {
  equalExecution(t, { 'main.ts': `
class Left { value = 40; }
class Right { value = 2; }
function identity<T>(value: T): T { return value; }
const left = new Left();
const right = new Right();
console.log(identity(left).value + identity(right).value);
console.log(identity(left) === left, identity(right) === right);
` }, '42\ntrue true\n');
});

test('ordinary class construction respects the CommonJS import position', t => {
  const directory = fixture(t, {
    'tsconfig.json': '{"compilerOptions":{"module":"NodeNext","moduleResolution":"NodeNext"}}',
    'dep.ts': 'export class Counter { value: number; public constructor(value: number) { this.value = value; } }',
    'main.ts': `
import './dep';
function argument(): number { console.log('argument evaluated'); return 42; }
function build(): Counter { return new Counter(argument()); }
build();
import { Counter } from './dep';
`,
  });
  const entry = path.join(directory, 'main.ts');
  for (const result of [reference(entry, directory), native(entry, directory)]) {
    assert.equal(result.status, 1, result.stdout + result.stderr);
    assert.equal(result.stdout, '');
    assert.match(result.stderr, /ReferenceError/);
  }
});

test('ordinary class construction checks binding initialization before arguments', t => {
  const directory = fixture(t, { 'main.ts': `
function sideEffect(): number { console.log('argument evaluated'); return 42; }
function build(): Later { return new Later(sideEffect()); }
build();
class Later { value: number; constructor(value: number) { this.value = value; } }
` });
  const entry = path.join(directory, 'main.ts');
  for (const [result, error] of [[reference(entry, directory), /ReferenceError/], [native(entry, directory), /ReferenceError: class binding is uninitialized/]]) {
    assert.equal(result.status, 1, result.stdout + result.stderr);
    assert.equal(result.stdout, '');
    assert.match(result.stderr, error);
  }
});

test('ordinary class unsupported dispatch and structural conversions fail in TypeScript', async t => {
  for (const [name, source, projectNoCheck = true] of [
    ['inheritance', 'class Base {} class Derived extends Base {} new Derived();'],
    ['detached method', 'class C { tick(): number { return 1; } } const invoke = new C().tick; invoke();'],
    ['record as class', 'class C { value = 1; } const instance: C = { value: 42 }; console.log(instance.value);'],
    ['class as interface', 'interface Shape { value: number; } class C { value = 1; } const instance: Shape = new C(); console.log(instance.value);'],
    ['nullable field storage', 'class C { value: number | undefined = undefined; } console.log(new C().value);'],
    ['nullable method parameter', 'class C { method(value: number | undefined): void { if (value === undefined) console.log(value); } } new C().method(undefined);'],
    ['unchecked missing argument', 'class C { value: number; constructor(value: number) { this.value = value; } } new C();'],
    ['unchecked field initializer', 'class C { value: number = "wrong"; } new C();'],
    ['unchecked field assignment', 'class C { value = 1; } const c = new C(); c.value = "wrong";'],
    ['unchecked constructor argument', 'class C { value: number; constructor(value: number) { this.value = value; } } new C("wrong");'],
    ['unchecked method argument', 'class C { method(value: number): number { return value; } } new C().method("wrong");'],
    ['unchecked bare return', 'class C { method(): number { return; } } new C().method();'],
    ['unchecked missing return', 'class C { method(flag: boolean): number { if (flag) return 1; } } new C().method(false);'],
    ['file-level unchecked missing return', '// @ts-nocheck\nclass C { method(): number {} } new C().method();', false],
  ]) await t.test(name, subtest => {
    const directory = fixture(subtest, { 'main.ts': source, ...(projectNoCheck ? { 'tsconfig.json': '{"compilerOptions":{"noCheck":true}}' } : {}) });
    const entry = path.join(directory, 'main.ts');
    assert.throws(() => convert(entry), error => error instanceof ConversionError &&
      error.diagnostics[0].path === entry && error.diagnostics[0].code === 'unsupported_class', name);
  });
});

test('arrays share aliases and preserve holes, explicit undefined and length changes', t => {
  equalExecution(t, { 'main.ts': `
const values: (number | undefined)[] = [1, , undefined];
const alias = values;
alias[5] = 42;
console.log(values.length, values[1], values[2], values[5]);
console.log(values[1] === undefined, values[2] === undefined);
console.log(values.join("|"));
values.length = 2;
values.length = 6;
console.log(values[5], values.length);
console.log(values === alias);
` }, '6 undefined undefined 42\ntrue true\n1|||||42\nundefined 6\ntrue\n');
});

test('map, filter and forEach snapshot length while observing current elements', t => {
  equalExecution(t, { 'main.ts': `
const values = [1, 2, 3, 4]; delete values[1];
const mapped = values.map((value, index, source) => {
  console.log(index, value);
  if (index === 0) { source[1] = 2; delete source[3]; source.push(5); }
  return value * 2;
});
console.log(mapped.join(","));
console.log(values.filter(value => value > 2).join(","));
values.forEach((value, index) => { console.log(index, value); });
` }, '0 1\n1 2\n2 3\n2,4,6,\n3,5\n0 1\n1 2\n2 3\n4 5\n');
});

test('reduce supports absent initial values, sparse arrays and string accumulators', t => {
  equalExecution(t, { 'main.ts': `
const values = [1, 2, 3, 4]; delete values[1];
console.log(values.reduce((total, value) => total + value));
console.log(values.reduce((total, value, index) => total + value + index, 0));
console.log(values.reduce((text, value) => text + value.toString(), ""));
const empty: number[] = [];
console.log(empty.reduce((total, value) => total + value, 42));
` }, '8\n13\n134\n42\n');
});

test('push, pop, paged growth and shrinking preserve values and property keys', t => {
  equalExecution(t, { 'main.ts': `
const values: number[] = [];
for (let i = 0; i < 1024; i++) { values.push(i); }
console.log(values.length, values[31], values[32], values[1023]);
values[-1] = 42; values[1.5] = 43;
console.log(values[-1], values[1.5], values.length);
values.length = 33; values.length = 1000;
console.log(values[32], values[33], values[999]);
console.log(values.pop(), values.length);
console.log(values.push(40, 42), values.pop());
const sparse: number[] = [];
sparse[4294967294] = 42;
console.log(sparse.length, sparse[4294967294], sparse[4294967293]);
` }, '1024 31 32 1023\n42 43 1024\n32 undefined undefined\nundefined 999\n1001 42\n4294967295 42 undefined\n');
});

test('for-of uses live length, includes holes and preserves captured iteration values', t => {
  equalExecution(t, { 'main.ts': `
const values = [1, 2, 3]; delete values[1];
let first: () => number = () => -1;
let last: () => number = () => -1;
for (const value of values) {
  if (value === 1) { first = () => value; values.push(4); continue; }
  console.log(value);
  last = () => value;
}
console.log(first(), last());
` }, 'undefined\n3\n4\n1 4\n');
});

test('missing primitives cross function boundaries, coercion, typeof and logical expressions', t => {
  equalExecution(t, { 'main.ts': `
function number(value: number) { return value; }
function string(value: string) { return value; }
const numbers = [0, 42]; const strings = ["XTS"]; const booleans = [true];
console.log(number(numbers[9]), string(strings[9]), booleans[9]);
console.log(typeof numbers[9], typeof strings[9], typeof booleans[9]);
console.log(numbers[9] + 1, strings[9] + 1, strings[9] + "!", "!" + strings[9]);
console.log(strings[0].length, "🦊".length);
console.log(numbers[0] || numbers[1], numbers[9] && numbers[1]);
console.log(booleans[9] && true, booleans[9] || false);
console.log(strings.join(undefined));
console.log(undefined);
` }, 'undefined undefined undefined\nundefined undefined undefined\nNaN NaN undefined! !undefined\n3 2\n42 undefined\nundefined false\nXTS\nundefined\n');
});

test('array assignments evaluate receiver and key once before right-hand effects', t => {
  equalExecution(t, { 'main.ts': `
const values = [40];
function receiver() { console.log("receiver"); return values; }
function key() { console.log("key"); return 0; }
function right() { console.log("right"); values[0] = 1; return 2; }
receiver()[key()] += right();
console.log(values[0]);
console.log(receiver()[key()]++); console.log(values[0]);
console.log(values[9]++); console.log(values[9]);
receiver()["length"] = 1;
receiver().length += 1;
console.log(values.length, values[1]);
console.log(values.length = -0, values.length);
` }, 'receiver\nkey\nright\n42\nreceiver\nkey\n42\n43\nNaN\nNaN\nreceiver\nreceiver\n2 undefined\n-0 0\n');
});

test('function arrays and nested arrays retain references and callable values', t => {
  equalExecution(t, { 'main.ts': `
const functions = [() => 42];
const alias = functions[0];
console.log(functions[0](), functions[0] === alias, typeof functions[9]);
const values = [[1, 2], [3]];
const nested = values[0]; nested.push(42);
console.log(values[0].join(",")); console.log(values.join("|"));
` }, '42 true undefined\n1,2,42\n1,2,42|3\n');
});

test('Array(length) creates holes and lazy logical values preserve short circuit', t => {
  equalExecution(t, { 'main.ts': `
const values = new Array<number>(3);
console.log(values.length, values[0]);
let calls = 0;
function right() { calls++; return 42; }
console.log(values[0] && right(), calls);
console.log(values[0] || right(), calls);
values[0] = 1;
console.log(values[0] || right(), calls);
console.log(values[0] && right(), calls);
const empty = new Array<number>(-0);
console.log(empty.length);
` }, '3 undefined\nundefined 0\n42 1\n1 1\n42 2\n0\n');
});

test('generic array parameters and callback results specialize for each element type', t => {
  equalExecution(t, { 'main.ts': `
function first<T>(items: T[]): T { return items[0]; }
function copy<T>(items: T[]): T[] { return items.map(value => value); }
function convert<T, U>(items: T[], transform: (value: T) => U): U[] { return items.map(transform); }
console.log(first([42])); console.log(first(["XTS"]));
console.log(copy([1, 2]).join(",")); console.log(copy(["a", "b"]).join(","));
console.log(convert([20, 22], value => value.toString()).join("|"));
console.log(copy([[1], [2]]).join(";"));
const values = []; values.push(40); values.push(42); console.log(values.join(","));
` }, '42\nXTS\n1,2\na,b\n20|22\n1;2\n40,42\n');
});

test('empty evolving arrays support length-only use and element writes', t => {
  equalExecution(t, { 'main.ts': `
const empty = []; console.log(empty.length);
const values = []; values.push(42); console.log(values.length);
const sparse = []; sparse[42] = 1; console.log(sparse.length);
const callbacks = [1, 2].map(value => () => value);
console.log(callbacks[0](), callbacks[1]());
const readonlyValues: readonly number[] = [1, 2];
console.log(readonlyValues.map(value => value * 2).join(","));
` }, '0\n1\n43\n1 2\n2,4\n');
});

test('runnable array example converts and matches Node', t => {
  equalExecution(t, { 'main.ts': fs.readFileSync(path.join(examples, 'convert/arrays.ts'), 'utf8') },
    'mapped=40,42,44\nholes=40,,44\nmissing=true\ntotal=63\nXTS | 数组\n');
});

test('empty reduce and invalid array lengths fail with matching visible effects', async t => {
  for (const [name, source, message] of [
    ['empty reduce', 'const values: number[] = []; console.log("before"); values.reduce((sum, value) => sum + value);', /TypeError/],
    ['negative length', 'const values = [42]; console.log("before"); values.length = -1;', /RangeError/],
    ['fractional length', 'const values = [42]; console.log("before"); values.length = 1.5;', /RangeError/],
    ['undefined length', 'const values = [42]; console.log("before"); values.length = values[9];', /RangeError/],
    ['undefined callback', 'const values = [42]; const callbacks: ((value: number) => number)[] = []; console.log("before"); values.map(callbacks[0]);', /TypeError/],
  ]) {
    await t.test(name, subtest => {
      const directory = fixture(subtest, { 'main.ts': source });
      const entry = path.join(directory, 'main.ts');
      const js = reference(entry, directory);
      const xts = native(entry, directory);
      assert.equal(js.status, 1, js.stderr);
      assert.match(js.stderr, message);
      assert.equal(xts.status, 1, xts.stdout + xts.stderr);
      assert.equal(xts.stdout, js.stdout);
      assert.equal(xts.stdout, 'before\n');
      assert.match(xts.stderr, /ts2xts runtime error: (TypeError|RangeError)/);
    });
  }
});

test('unsupported heterogeneous and recursive arrays retain source diagnostics', async t => {
  for (const [name, source] of [
    ['mixed elements', 'const values = [1, "XTS"]; console.log(values.length);'],
    ['record elements', 'type Box = { value: number }; const values: Box[] = [{ value: 42 }]; console.log(values.length);'],
    ['recursive arrays', 'type Nested = Nested[]; const values: Nested = []; console.log(values.length);'],
    ['function text', 'const values = [() => 42]; console.log(values.join());'],
    ['function template', 'const values = [() => 42]; console.log(`${values}`);'],
    ['var iteration', 'const values = [1, 2]; for (var value of values) { console.log(value); }'],
    ['inherited method value', 'const values = [() => 42]; console.log(typeof values["map"]);'],
    ['inherited constructor', 'const values = [() => 42]; console.log(typeof values["constructor"]);'],
  ]) {
    await t.test(name, subtest => {
      const directory = fixture(subtest, { 'main.ts': source });
      assert.throws(() => convert(path.join(directory, 'main.ts')), error =>
        error instanceof ConversionError && error.diagnostics[0].code === 'unsupported_array');
    });
  }
});

test('undefined equality preserves side effects and void-returning maps preserve elements', t => {
  equalExecution(t, { 'main.ts': `
const values = [1, 2];
function missing(): undefined { console.log("side"); return undefined; }
console.log(missing() === undefined);
console.log(undefined !== missing());
console.log(values[0] === missing()); console.log(missing() === values[0]);
const mapped = values.map(value => console.log(value));
console.log(mapped.length, mapped[0], typeof mapped[0]);
console.log(values.forEach(value => { console.log(value); }));
function exact(callback: () => undefined) { return callback(); }
function ignored(callback: () => void) { callback(); }
const absent = () => undefined;
exact(absent); ignored(() => 42);
` }, 'side\ntrue\nside\nfalse\nside\nfalse\nside\nfalse\n1\n2\n2 undefined undefined\n1\n2\nundefined\n');
});

test('void callback types preserve actual scalar and array return values', t => {
  equalExecution(t, { 'main.ts': `
const values = [1, 2];
const callback: (value: number) => void = value => value * 2;
console.log(values.map(callback).join(","));
console.log(values.filter(callback).join(","));
const value: () => void = () => 42;
const text: () => void = () => "XTS";
const flag: () => void = () => false;
const array: () => void = () => values;
console.log(value()); console.log(text()); console.log(flag());
console.log(typeof value()); console.log(typeof array());
console.log(value() === undefined);
console.log(array() === array());
console.log(values.map(() => array()).join(";"));
const forward = () => value();
console.log(forward());
` }, '2,4\n1,2\n42\nXTS\nfalse\nnumber\nobject\nfalse\ntrue\n1,2;1,2\n42\n');
});

test('void function values preserve their actual return even without arrays', t => {
  equalExecution(t, { 'main.ts': 'const f: () => void = () => 42; const g: () => void = () => "XTS"; console.log(f()); console.log(g());' }, '42\nXTS\n');
});

test('array compatibility retains tagged unions and implicit undefined returns', t => {
  equalExecution(t, { 'main.ts': `
type Outcome = { kind: "ok"; value: number; } | { kind: "error"; };
function read(value: Outcome) { if (value.kind === "ok") return value.value; return 0; }
const values = [42];
console.log(read({ kind: "ok", value: values[0] }));
function partial(flag: boolean) { if (flag) return 42; }
console.log(partial(false)); console.log(partial(true));
console.log(values.map(value => { if (value < 0) return value; }).join(","));
function absent(): undefined {}
console.log(absent());
` }, '42\nundefined\n42\n\nundefined\n');
});

test('dynamic equality preserves JavaScript numeric coercion and strict comparisons', t => {
  equalExecution(t, { 'main.ts': `
const number: () => void = () => 1;
const string: () => void = () => "1";
const falseValue: () => void = () => false;
const zero: () => void = () => 0;
console.log(number() == string(), number() === string());
console.log(falseValue() == zero(), falseValue() !== zero());
const values: string[] = ["", " ", "0x10", "0b10000", "0o20", "+0x10", "nan", "inf", "1e", "1_0", "\\uFEFF16\\u3000", "0x1p4"];
const expected: () => void = () => 16;
values.forEach(value => { const read: () => void = () => value; console.log(expected() == read()); });
const array: () => void = () => [1];
console.log(array() == number());
` }, 'true false\ntrue true\nfalse\nfalse\ntrue\ntrue\ntrue\nfalse\nfalse\nfalse\nfalse\nfalse\ntrue\nfalse\ntrue\n');
});

test('dynamic arrays stringify cycles and unrelated function values stay callable', t => {
  equalExecution(t, { 'main.ts': `
const values: void[] = [];
const read: () => void = () => values;
values.push(read());
console.log(values.join());
const number: () => void = () => 42;
values.push(number());
console.log(values.join());
const h = () => () => 42;
console.log(h()());
const f: () => void = () => 42;
console.log(f());
const original = () => 42;
const functionValue: () => void = () => original;
values.push(functionValue());
console.log(functionValue() === values[2]);
` }, '\n,42\n42\n42\ntrue\n');
});

test('array join traverses deep graphs with explicit heap frames', async t => {
  for (const depth of [2626, 10000]) {
    await t.test(`${depth} levels`, subtest => {
      const directory = fixture(subtest, { 'main.ts': `
const leaf: () => void = () => 42;
let current: void[] = [leaf()];
for (let index = 1; index < ${depth}; index++) {
  const previous = current;
  const child: () => void = () => previous;
  current = [child()];
}
console.log("built");
console.log(current.join());
console.log(current.join());
console.log("done");
` });
      const entry = path.join(directory, 'main.ts');
      const js = reference(entry, directory);
      const child = native(entry, directory);
      assert.equal(child.status, 0, child.stdout + child.stderr);
      assert.equal(child.stderr, '');
      assert.equal(child.stdout, 'built\n42\n42\ndone\n');
      if (js.status === 0) assert.equal(child.stdout, js.stdout);
      else assert.match(js.stderr, /RangeError/);
    });
  }
});

test('array join preserves nested separators, repeated DAG branches and cycle edges', t => {
  equalExecution(t, { 'main.ts': `
const left: void[] = [];
const right: void[] = [];
const readLeft: () => void = () => left;
const readRight: () => void = () => right;
const number: () => void = () => 42;
left.push(number(), readRight());
right.push(readLeft(), number());
const root = [left, left];
console.log(root.join("|"));
console.log(root.join("|"));
console.log(left.join(";"));
const nested = [["XTS", "数组"], [], ["🦊"]];
console.log(nested.join(" / "));
` }, '42,,42|42,,42\n42,,42|42,,42\n42;,42\nXTS,数组 /  / 🦊\n');
});

test('nested empty literals retain their generic instance context', t => {
  equalExecution(t, { 'main.ts': `
function matrix<T>(value: T): T[][] { return [[value], []]; }
console.log(matrix(42).join(";"));
console.log(matrix("XTS").join(";"));
console.log(matrix([1, 2]).join(";"));
console.log(matrix(["a", "b"]).join(";"));
` }, '42;\nXTS;\n1,2;\na,b;\n');
});

test('dynamic numeric coercion matches Node across numeric grammar and rounding boundaries', t => {
  const samples = [
    '', ' ', '\u00a0\ufeff16\u3000', '0', '-0', '+1', '.5', '-.5', '1.', '1e-7',
    'Infinity', '+Infinity', '-Infinity', 'nan', 'inf', 'INFINITY', '1e', '.', '+',
    '0x10', '0Xff', '0b101', '0B101', '0o20', '0O20', '-0x10', '+0x10', '0x', '0o8',
    '0x1p4', '1_0', '16\0', '\u0661', '0x1000000000000080', '0b' + '1'.repeat(64),
    '0o' + '7'.repeat(22), '0x' + 'f'.repeat(256), '0b' + '1'.repeat(1024),
    '0o1' + '0'.repeat(341), '0x' + '0'.repeat(1024) + '1',
    '1.00000000000000011102230246251565404236316680908203125',
    '1.00000000000000011102230246251565404236316680908203126', '1e309', '-1e309', '5e-324',
  ];
  const literal = value => Number.isNaN(value) ? '0 / 0' : value === Infinity ? '1 / 0' : value === -Infinity ? '-1 / 0' : String(value);
  const code = ['function compare(number: number, text: string) { const left: () => void = () => number; const right: () => void = () => text; console.log(left() == right()); }'];
  const expected = [];
  for (const sample of samples) {
    for (const reference of [Number(sample), 0, 1, 16, Infinity, -Infinity]) {
      code.push(`compare(${literal(reference)}, ${JSON.stringify(sample)});`);
      expected.push(String(reference == sample));
    }
  }
  equalExecution(t, { 'main.ts': code.join('\n') }, expected.join('\n') + '\n');
});

test('unimplemented dynamic function stringification reports a visible runtime error', async t => {
  for (const [name, source] of [
    ['function output', 'const value: () => void = () => () => 42; console.log(value());'],
    ['function equality coercion', 'const value: () => void = () => () => 42; const text: () => void = () => "() => 42"; console.log(value() == text());'],
  ]) {
    await t.test(name, subtest => {
      const directory = fixture(subtest, { 'main.ts': source });
      const child = native(path.join(directory, 'main.ts'), directory);
      assert.equal(child.status, 1, child.stdout + child.stderr);
      assert.equal(child.stdout, '');
      assert.match(child.stderr, /ts2xts runtime error: function-to-string coercion is not implemented/);
    });
  }
});

test('semantic hazards and unsupported types fail at their original source positions', async t => {
  const cases = [
    ['record mutation', fs.readFileSync(path.join(examples, 'runtime/record-aliasing.ts'), 'utf8'), 'reference_semantics'],
    ['object identity', 'type P = { x: number; }; const p: P = { x: 1 }; console.log(p === p);', 'reference_semantics'],
    ['truthiness', 'if (1) { console.log(42); }', 'unsupported_ts'],
    ['valued increment', 'let n = 0; console.log(n++);', 'unsupported_ts'],
    ['format string', 'console.log("%s", "value");', 'unsupported_ts'],
    ['number coercion', 'const n: number | string = "1"; console.log(n == 1);', 'TS2367'],
    ['nullable inference', 'function value(b: boolean) { if (b) return 42; } console.log(value(true));', 'unsupported_type'],
    ['optional param', 'function value(n = 42) { return n; } console.log(value());', 'unsupported_ts'],
    ['Math rounding', 'console.log(Math.round(-1.5));', 'unsupported_ts'],
    ['Math alias', 'const math = Math; console.log(math.max(40, 42));', 'unsupported_type'],
    ['prototype initializer', 'type Box = { __proto__: number }; const p: Box = { __proto__: 42 }; console.log(p.__proto__ === 42);', 'reference_semantics'],
    ['string length', 'console.log("🐱".length + 1);', 'unsupported_ts'],
    ['string ordering', 'console.log("abc" < "abd");', 'unsupported_ts'],
    ['optional field', 'type Box = { x: number }; const p: Box = { x: 42 }; console.log(p?.x);', 'unsupported_ts'],
    ['optional call', 'function f() { return 42; } console.log(f?.());', 'unsupported_ts'],
  ];
  for (const [name, source, code, dependency] of cases) {
    await t.test(name, subtest => {
      const directory = fixture(subtest, { 'main.ts': source, ...(dependency ? { 'dep.ts': dependency } : {}) });
      assert.throws(() => convert(path.join(directory, 'main.ts')), error => {
        assert.equal(error instanceof ConversionError, true, error.stack);
        assert.equal(error.diagnostics[0].code, code, error.message);
        assert.equal(error.diagnostics[0].path.startsWith(directory), true);
        assert.ok(error.diagnostics[0].line >= 1);
        assert.ok(error.diagnostics[0].column >= 1);
        return true;
      });
    });
  }
});

test('nondecimal literals, separators and overflow are normalized', t => {
  equalExecution(t, { 'main.ts': 'console.log(0x10, 0b11, 0o10, 1_000, .5, 1e999, -1e999);' }, '16 3 8 1000 0.5 Infinity -Infinity\n');
});

test('cyclic imports, including type-only edges, are rejected before emission', t => {
  const directory = fixture(t, {
    'main.ts': 'import type { B } from "./dep"; export type A = { value: number; };',
    'dep.ts': 'import type { A } from "./main"; export type B = { value: number; };',
  });
  assert.throws(() => convert(path.join(directory, 'main.ts')), error =>
    error instanceof ConversionError && error.diagnostics[0].code === 'circular_import');
  assert.equal(fs.existsSync(path.join(directory, 'main.xts')), false);
});

test('convert emits an inspectable module graph, source hashes and deterministic files', t => {
  const directory = fixture(t, {
    'main.ts': 'import { f } from "./nested/dep"; console.log(f());',
    'nested/dep.ts': 'export function f() { return 42; }',
    'main.xts': 'user source\n',
  });
  const result = convert(path.join(directory, 'main.ts'));
  const output = path.join(directory, 'generated');
  const entry = writeConversion(result, output);
  assert.equal(entry, path.join(output, 'main.xts'));
  assert.equal(result.files.size, 1);
  assert.match(fs.readFileSync(entry, 'utf8'), /fn __xts_ts_m1_fn_f\(__xts_ts_heap_pointer: Ptr<__xts_ts_heap>\): number/);
  assert.doesNotMatch(fs.readFileSync(entry, 'utf8'), /export function|\.\/nested\/dep/);
  const manifest = JSON.parse(fs.readFileSync(path.join(output, 'ts2xts.json'), 'utf8'));
  assert.equal(manifest.version, 1);
  assert.equal(manifest.typescript, '6.0.3');
  assert.equal(manifest.sources.length, 2);
  assert.deepEqual(manifest.initializationOrder, [path.join(directory, 'nested/dep.ts'), path.join(directory, 'main.ts')]);
  assert.ok(manifest.sources.every(source => /^[a-f0-9]{64}$/.test(source.sha256)));
  assert.throws(() => writeConversion(result, output), /Output already exists/);
  assert.equal(fs.readFileSync(path.join(directory, 'main.xts'), 'utf8'), 'user source\n');
  assert.deepEqual([...convert(path.join(directory, 'main.ts')).files], [...result.files]);
});

test('run preserves stdout and working directory and removes temporary sources after failure', t => {
  const directory = fixture(t, { 'main.ts': 'console.log(42);', 'fake-xtsc': `#!/bin/sh
test "$1" = "run" || exit 90
test -f "$2" || exit 91
echo "$2" > "$PWD/generated-path"
printf '%s\\n' "$PWD" "$4" "$5"
exit 7
` });
  fs.chmodSync(path.join(directory, 'fake-xtsc'), 0o755);
  const child = run(process.execPath, [cli, 'run', 'main.ts', '--compiler', './fake-xtsc', '--', 'one', 'two'], directory);
  assert.equal(child.status, 7, child.stderr);
  assert.equal(child.stdout, `${directory}\none\ntwo\n`);
  const generated = fs.readFileSync(path.join(directory, 'generated-path'), 'utf8').trim();
  assert.equal(fs.existsSync(generated), false);
});

test('CLI convert and failed conversion protect sources and avoid partial output', t => {
  const directory = fixture(t, { 'main.ts': 'console.log(42);', 'invalid.ts': 'console.log([1, 2]);' });
  const output = path.join(directory, 'generated');
  const child = run(process.execPath, [cli, 'convert', 'main.ts', '--out-dir', output], directory);
  assert.equal(child.status, 0, child.stderr);
  assert.equal(child.stdout, `${output}/main.xts\n`);
  const failed = run(process.execPath, [cli, 'convert', 'invalid.ts', '--out-dir', 'failed'], directory);
  assert.equal(failed.status, 1);
  assert.equal(fs.existsSync(path.join(directory, 'failed')), false);
  assert.match(failed.stderr, /invalid.ts:1:/);
  assert.equal(fs.readFileSync(path.join(directory, 'main.ts'), 'utf8'), 'console.log(42);');
});

test('native import headers keep a separate suffix and pass link-name selection through', () => {
  const flags = ['--emit=import-header', '--import-prefix', 'app_'];
  const parsed = parseArguments(['build', 'main.ts', ...flags]);
  assert.equal(parsed.suffix, '.imports.h');
  assert.deepEqual(parsed.nativeArgs, flags);
  assert.throws(() => parseArguments(['build', 'main.ts', '--import-prefix']), /requires a value/);
});

test('project CLI parses directory/file options and selects a single implementation entry', t => {
  assert.deepEqual(parseArguments(['run', '-p', 'project', '--', 'argument']), {
    command: 'run', project: 'project', runtimeArgs: ['argument'], nativeArgs: [], suffix: '', check: false, json: false,
  });
  assert.throws(() => parseArguments(['run', '-p']), /requires a value/);
  assert.throws(() => parseArguments(['run', '-p', 'a', '--project', 'b']), /specified twice/);
  const directory = fixture(t, { 'tsconfig.json': '{"files":["src/main.ts"]}', 'src/main.ts': 'console.log(42);' });
  const child = run(process.execPath, [cli, 'run', '--project', directory, '--compiler', compiler], directory);
  assert.equal(child.status, 0, child.stdout + child.stderr);
  assert.equal(child.stdout, '42\n');
  const result = convert(undefined, { project: path.join(directory, 'tsconfig.json') });
  assert.equal(result.entry, 'main.xts');
  assert.equal(result.project.path, path.join(directory, 'tsconfig.json'));
});

test('automatic project discovery follows JSONC extends and wildcard paths', t => {
  const directory = fixture(t, {
    'package.json': JSON.stringify({ type: 'module', imports: { '#lib/*': './js/lib/*.js' } }),
    'tsconfig.base.json': JSON.stringify({ compilerOptions: {
      strict: true, target: 'ES2022', module: 'ESNext', moduleResolution: 'Bundler', paths: { '#lib/*': ['./src/lib/*'] },
    } }),
    'tsconfig.json': '{ // project configuration\n "extends": "./tsconfig.base.json", "include": ["src/**/*.ts"], "exclude": ["src/excluded.ts"] }',
    'src/main.ts': 'import { value } from "#lib/api"; console.log(value());',
    'src/lib/api.ts': 'export { value } from "#lib/math";',
    'src/lib/math.ts': 'export function value() { return 42; }',
    'src/excluded.ts': 'const invalid: number = "excluded";',
  });
  const entry = path.join(directory, 'src/main.ts');
  const js = projectReference(entry, directory);
  const xts = native(entry, directory);
  assert.equal(js.status, 0, js.stderr);
  assert.equal(xts.status, 0, xts.stdout + xts.stderr);
  assert.equal(xts.stdout, js.stdout);
  assert.equal(xts.stdout, '42\n');
  const result = convert(entry);
  assert.equal(result.sources.length, 3);
  assert.equal(result.project.files.length, 2);
  assert.ok(result.project.files.every(file => /^[a-f0-9]{64}$/.test(file.sha256)));
  assert.equal(result.project.fileNames.includes(path.join(directory, 'src/excluded.ts')), false);
  const generated = path.join(directory, 'generated');
  writeConversion(result, generated);
  const manifest = JSON.parse(fs.readFileSync(path.join(generated, 'ts2xts.json'), 'utf8'));
  assert.deepEqual(manifest.project, result.project);
});

test('explicit project uses inherited paths relative to the declaring config and exact mapping precedence', t => {
  const directory = fixture(t, {
    'tsconfig.base.json': JSON.stringify({ compilerOptions: { module: 'ESNext', moduleResolution: 'Bundler',
      paths: { '#source': ['./src/value.ts'], '#source/*': ['./src/lib/*'] }, target: 'ES2022', strict: true } }),
    'configuration/tsconfig.json': '{"extends":"../tsconfig.base.json","files":["../src/main.ts"]}',
    'src/main.ts': 'import { value } from "#source"; import { extra } from "#source/extra"; console.log(value() + extra());',
    'src/value.ts': 'export function value() { return 40; }',
    'src/lib/extra.ts': 'export function extra() { return 2; }',
  });
  const child = run(process.execPath, [cli, 'run', 'src/main.ts', '--project', 'configuration', '--compiler', compiler], directory);
  assert.equal(child.status, 0, child.stdout + child.stderr);
  assert.equal(child.stdout, '42\n');
});

test('baseUrl resolution and paths fallbacks use TypeScript resolution', t => {
  const directory = fixture(t, {
    'tsconfig.json': JSON.stringify({ compilerOptions: { module: 'ESNext', moduleResolution: 'Bundler',
      ignoreDeprecations: '6.0', baseUrl: './src', paths: { '@math': ['./missing.ts', './lib/math.ts'] } }, files: ['src/main.ts'] }),
    'src/main.ts': 'import { value } from "@math"; import { extra } from "lib/extra"; console.log(value() + extra());',
    'src/lib/math.ts': 'export function value() { return 40; }',
    'src/lib/extra.ts': 'export function extra() { return 2; }',
  });
  const child = native(path.join(directory, 'src/main.ts'), directory);
  assert.equal(child.status, 0, child.stdout + child.stderr);
  assert.equal(child.stdout, '42\n');
});

test('configured ambient console declarations and strict options participate in checking', t => {
  const directory = fixture(t, {
    'tsconfig.json': JSON.stringify({ compilerOptions: { lib: ['ES2022'], types: [], strict: false }, files: ['src/main.ts', 'src/globals.d.ts'] }),
    'src/main.ts': 'function answer(value: number): number { return value; } console.log(answer(42));',
    'src/globals.d.ts': 'declare const console: { log(value: number): void; };',
  });
  const child = native(path.join(directory, 'src/main.ts'), directory);
  assert.equal(child.status, 0, child.stdout + child.stderr);
  assert.equal(child.stdout, '42\n');
  assert.equal(convert(path.join(directory, 'src/main.ts')).sources.length, 1);
});

test('configured types and typeRoots load ambient declarations', t => {
  const directory = fixture(t, {
    'tsconfig.json': JSON.stringify({ compilerOptions: { lib: ['ES2022'], types: ['environment'], typeRoots: ['./typings'], strict: true }, files: ['src/main.ts'] }),
    'typings/environment/index.d.ts': 'declare const console: { log(value: number): void; };',
    'src/main.ts': 'console.log(42);',
  });
  const child = native(path.join(directory, 'src/main.ts'), directory);
  assert.equal(child.status, 0, child.stdout + child.stderr);
  assert.equal(child.stdout, '42\n');
});

test('CommonJS project options and inheritance arrays participate in resolution', t => {
  const directory = fixture(t, {
    'base.json': '{"compilerOptions":{"strict":true,"target":"ES2022"}}',
    'modules.json': '{"compilerOptions":{"module":"CommonJS","moduleResolution":"Node10","ignoreDeprecations":"6.0","paths":{"#value":["./value.ts"]}}}',
    'tsconfig.json': '{"extends":["./base.json","./modules.json"],"files":["main.ts"]}',
    'main.ts': 'import value from "#value"; console.log(value());',
    'value.ts': 'export default function value() { return 42; }',
  });
  const child = native(path.join(directory, 'main.ts'), directory);
  assert.equal(child.status, 0, child.stdout + child.stderr);
  assert.equal(child.stdout, '42\n');
  assert.equal(convert(path.join(directory, 'main.ts')).project.files.length, 3);
});

test('project configuration errors identify the original JSONC file and protect output', async t => {
  for (const [name, config, code] of [
    ['unknown option', '{\n "compilerOptions": { "unknownXtsOption": true }\n}', 'TS5023'],
    ['invalid JSON', '{ "compilerOptions": { "strict": } }', 'TS1109'],
    ['missing closing brace', '{ "compilerOptions": { "strict": true }', 'TS1005'],
    ['missing extends', '{"extends":"./missing.json"}', 'TS5083'],
    ['project references', '{"references":[{"path":"./dependency"}],"files":["main.ts"]}', 'unsupported_project_references'],
  ]) {
    await t.test(name, subtest => {
      const directory = fixture(subtest, { 'tsconfig.json': config, 'main.ts': 'console.log(42);' });
      assert.throws(() => convert(path.join(directory, 'main.ts')), error => {
        assert.ok(error instanceof ConversionError, error.stack);
        assert.equal(error.diagnostics[0].code, code, error.message);
        assert.equal(error.diagnostics[0].path, path.join(directory, 'tsconfig.json'));
        return true;
      });
      assert.equal(fs.existsSync(path.join(directory, 'main.xts')), false);
    });
  }
});

test('project selection reports ambiguity and explicit entries remain checked outside include', t => {
  const directory = fixture(t, {
    'tsconfig.json': '{"include":["source.ts"]}',
    'source.ts': 'export function value() { return 40; }',
    'main.ts': 'import { value } from "./source"; console.log(value() + 2);',
    'alternate.json': '{"files":["source.ts","main.ts"]}',
  });
  assert.throws(() => convert(undefined, { project: path.join(directory, 'alternate.json') }), error =>
    error instanceof ConversionError && error.diagnostics[0].code === 'project_entry');
  const child = native(path.join(directory, 'main.ts'), directory);
  assert.equal(child.status, 0, child.stdout + child.stderr);
  assert.equal(child.stdout, '42\n');
});

test('all included project roots get diagnostics, alias imports participate in cycle checks', t => {
  const directory = fixture(t, {
    'tsconfig.json': '{"compilerOptions":{"paths":{"#lib/*":["./src/*"]}},"include":["src/*.ts"]}',
    'src/main.ts': 'console.log(42);',
    'src/other.ts': 'const value: number = "invalid";',
  });
  assert.throws(() => convert(path.join(directory, 'src/main.ts')), error =>
    error instanceof ConversionError && error.diagnostics.some(diagnostic => diagnostic.path.endsWith('/src/other.ts') && diagnostic.code === 'TS2322'));
  fs.writeFileSync(path.join(directory, 'src/main.ts'), 'export type { Box } from "#lib/other";');
  fs.writeFileSync(path.join(directory, 'src/other.ts'), 'import type { Box } from "#lib/main"; export interface Box { value: number; }');
  assert.throws(() => convert(path.join(directory, 'src/main.ts')), error =>
    error instanceof ConversionError && error.diagnostics[0].code === 'circular_import');
});

test('runnable project example uses project entry discovery and aliases', t => {
  const directory = fixture(t, {
    'tsconfig.base.json': fs.readFileSync(path.join(examples, 'convert/project/tsconfig.base.json'), 'utf8'),
    'tsconfig.json': fs.readFileSync(path.join(examples, 'convert/project/tsconfig.json'), 'utf8'),
    'src/main.ts': fs.readFileSync(path.join(examples, 'convert/project/src/main.ts'), 'utf8'),
    'src/lib/math.ts': fs.readFileSync(path.join(examples, 'convert/project/src/lib/math.ts'), 'utf8'),
  });
  const child = run(process.execPath, [cli, 'run', '--project', directory, '--compiler', compiler], directory);
  assert.equal(child.status, 0, child.stdout + child.stderr);
  assert.equal(child.stdout, 'project=42\n');
});

test('rootDirs, alternate configs and include-free explicit entries resolve their source graph', t => {
  const directory = fixture(t, {
    'configuration.json': '{"compilerOptions":{"rootDirs":["src","generated"]},"include":["missing/*.ts"]}',
    'src/main.ts': 'import { value } from "./support"; console.log(value());',
    'generated/support.ts': 'export function value() { return 42; }',
  });
  const child = run(process.execPath, [cli, 'run', 'src/main.ts', '-p', 'configuration.json', '--compiler', compiler], directory);
  assert.equal(child.status, 0, child.stdout + child.stderr);
  assert.equal(child.stdout, '42\n');
});

test('project root canonicalization handles symlink paths without duplicate global declarations', t => {
  const directory = fixture(t, {
    'project/tsconfig.json': '{"files":["main.ts"]}',
    'project/main.ts': 'const number = 42; console.log(number);',
  });
  const link = path.join(directory, 'alias');
  fs.symlinkSync(path.join(directory, 'project'), link, 'dir');
  const child = run(process.execPath, [cli, 'run', path.join(link, 'main.ts'), '--project', link, '--compiler', compiler], directory);
  assert.equal(child.status, 0, child.stdout + child.stderr);
  assert.equal(child.stdout, '42\n');
  fs.writeFileSync(path.join(directory, 'duplicate.json'), '{"files":["project/main.ts","alias/main.ts"]}');
  const selected = run(process.execPath, [cli, 'run', '--project', path.join(directory, 'duplicate.json'), '--compiler', compiler], directory);
  assert.equal(selected.status, 0, selected.stdout + selected.stderr);
  assert.equal(selected.stdout, '42\n');
});

test('missing projects and malformed inherited JSON return diagnostics', async t => {
  for (const [name, files, project, code] of [
    ['missing config', { 'main.ts': 'console.log(42);' }, 'missing.json', 'TS5083'],
    ['inherited syntax', { 'main.ts': 'console.log(42);', 'tsconfig.json': '{"extends":"./base.json"}', 'base.json': '{"compilerOptions":{"strict":true}' }, 'tsconfig.json', 'TS1005'],
  ]) {
    await t.test(name, subtest => {
      const directory = fixture(subtest, files);
      assert.throws(() => convert(path.join(directory, 'main.ts'), { project: path.join(directory, project) }), error =>
        error instanceof ConversionError && error.diagnostics[0].code === code);
    });
  }
});

test('project configuration changes are re-read and alter the resolved implementation', t => {
  const directory = fixture(t, {
    'tsconfig.json': '{"compilerOptions":{"paths":{"#value":["./a.ts"]}},"files":["main.ts"]}',
    'main.ts': 'import { value } from "#value"; console.log(value());',
    'a.ts': 'export function value() { return 40; }',
    'b.ts': 'export function value() { return 42; }',
  });
  const first = convert(path.join(directory, 'main.ts'));
  fs.writeFileSync(path.join(directory, 'tsconfig.json'), '{"compilerOptions":{"paths":{"#value":["./b.ts"]}},"files":["main.ts"]}');
  const second = convert(path.join(directory, 'main.ts'));
  assert.notDeepEqual(first.project.files, second.project.files);
  assert.ok(first.sources.some(source => source.path.endsWith('/a.ts')));
  assert.ok(second.sources.some(source => source.path.endsWith('/b.ts')));
  const child = native(path.join(directory, 'main.ts'), directory);
  assert.equal(child.status, 0, child.stdout + child.stderr);
  assert.equal(child.stdout, '42\n');
});

test('NodeNext module conditions match Node for ESM import and CommonJS require', async t => {
  for (const [type, expected] of [['module', '42\n'], ['commonjs', '7\n']]) {
    await t.test(type, subtest => {
      const directory = fixture(subtest, {
        'package.json': JSON.stringify({ type, imports: { '#math': {
          import: { types: './src/esm.ts', default: './js/esm.js' },
          require: { types: './src/cjs.ts', default: './js/cjs.js' },
        } } }),
        'tsconfig.json': JSON.stringify({ compilerOptions: { module: 'NodeNext', moduleResolution: 'NodeNext', strict: true, target: 'ES2022' }, files: ['src/main.ts'] }),
        'src/main.ts': 'import { value } from "#math"; console.log(value());',
        'src/esm.ts': 'export function value() { return 42; }',
        'src/cjs.ts': 'export function value() { return 7; }',
      });
      const entry = path.join(directory, 'src/main.ts');
      const js = projectReference(entry, directory);
      const child = native(entry, directory);
      assert.equal(js.status, 0, js.stdout + js.stderr);
      assert.equal(child.status, 0, child.stdout + child.stderr);
      assert.equal(child.stdout, js.stdout);
      assert.equal(child.stdout, expected);
      const result = convert(entry);
      assert.ok(result.sources.some(source => source.path.endsWith(type === 'module' ? '/esm.ts' : '/cjs.ts')));
      assert.equal(result.sources.length, 2);
    });
  }
});

test('conditional module initialization executes on the selected ESM branch', t => {
  const directory = fixture(t, {
    'package.json': JSON.stringify({ type: 'module', imports: { '#math': { import: './src/esm.ts', require: './src/cjs.ts' } } }),
    'tsconfig.json': '{"compilerOptions":{"module":"NodeNext","moduleResolution":"NodeNext"},"files":["src/main.ts"]}',
    'src/main.ts': 'import { value } from "#math"; console.log(value());',
    'src/esm.ts': 'console.log("esm-init"); export function value() { return 42; }',
    'src/cjs.ts': 'export function value() { return 42; }',
  });
  const child = native(path.join(directory, 'src/main.ts'), directory);
  assert.equal(child.status, 0, child.stdout + child.stderr);
  assert.equal(child.stdout, 'esm-init\n42\n');
});

test('module initialization follows dependency order and runs shared dependencies once', t => {
  equalExecution(t, {
    'package.json': '{"type":"module"}',
    'shared.ts': 'console.log("shared"); export const value = 40;',
    'left.ts': 'import { value } from "./shared.js"; console.log("left"); export const left = value + 1;',
    'right.ts': 'import { value } from "./shared.js"; console.log("right"); export const right = value + 2;',
    'barrel.ts': 'export { left } from "./left.js"; export { right } from "./right.js"; console.log("barrel");',
    'main.ts': 'console.log("before-imports"); import { left, right } from "./barrel.js"; console.log(left, right);',
  }, 'shared\nleft\nright\nbarrel\nbefore-imports\n41 42\n');
});

test('module-state example runs with one initialization and live bindings', t => {
  const files = {};
  for (const filename of ['package.json', 'state.ts', 'index.ts', 'main.ts']) {
    files[filename] = fs.readFileSync(path.join(examples, 'convert/module-state', filename), 'utf8');
  }
  equalExecution(t, files, 'state initialized\nbefore=40, initial=40, snapshot=40\nafter=42, namespace=42, snapshot=40\n');
});

test('CommonJS initialization occurs at the emitted require position', t => {
  const directory = fixture(t, {
    'tsconfig.json': '{"compilerOptions":{"module":"CommonJS","moduleResolution":"Node10","ignoreDeprecations":"6.0"},"files":["src/main.ts"]}',
    'src/shared.ts': 'console.log("shared"); export const value = 40;',
    'src/left.ts': 'console.log("left-before"); import { value } from "./shared"; console.log("left-after"); export const left = value + 1;',
    'src/right.ts': 'console.log("right-before"); import { value } from "./shared"; console.log("right-after"); export const right = value + 2;',
    'src/main.ts': 'console.log("main-before"); import { left } from "./left"; console.log("main-middle"); import { right } from "./right"; console.log(left, right);',
  });
  const entry = path.join(directory, 'src/main.ts');
  const js = projectReference(entry, directory);
  const child = native(entry, directory);
  assert.equal(js.status, 0, js.stdout + js.stderr);
  assert.equal(child.status, 0, child.stdout + child.stderr);
  assert.equal(child.stdout, js.stdout);
  assert.equal(child.stdout, 'main-before\nleft-before\nshared\nleft-after\nmain-middle\nright-before\nright-after\n41 42\n');
});

test('exported variables are live through named, namespace and re-export bindings', t => {
  equalExecution(t, {
    'state.ts': 'export let value = 40; export const initial = value; export function increment() { value += 2; }',
    'barrel.ts': 'export { value as current, initial, increment } from "./state";',
    'main.ts': 'import { current, initial, increment } from "./barrel"; import * as state from "./state"; console.log(current, state.value, initial); increment(); console.log(current, state.value, initial);',
  }, '40 40 40\n42 42 40\n');
});

test('exported arrays and reassigned callbacks share state across modules', t => {
  equalExecution(t, {
    'package.json': '{"type":"module"}',
    'state.ts': 'const items = [40]; export { items }; export let read = () => items.length; export function advance() { items.push(42); read = () => items[1]; }',
    'main.ts': 'import { items, read, advance } from "./state.js"; import * as state from "./state.js"; console.log(read(), items.join(",")); advance(); console.log(read(), state.read(), state.items.join(","));',
  }, '1 40\n42 42 40,42\n', ['--release']);
});

test('default expression exports snapshot values while explicit default re-exports stay live', t => {
  equalExecution(t, {
    'snapshot.ts': 'let value = 40; export default value; value = 42; export { value };',
    'live.ts': 'export let value = 40; export { value as default }; export function increment() { value += 2; }',
    'barrel.ts': 'export { default as snapshot } from "./snapshot"; export { default as live, increment } from "./live";',
    'main.ts': 'import { snapshot, live, increment } from "./barrel"; import current, { value } from "./snapshot"; console.log(snapshot, current, value, live); increment(); console.log(snapshot, live);',
  }, '40 40 42 40\n40 42\n');
});

test('module default expressions and exported closures preserve initialization order', t => {
  equalExecution(t, {
    'state.ts': 'let value = 40; export const next = () => { value += 1; return value; }; export default next(); console.log("state-ready");',
    'main.ts': 'import initial, { next } from "./state"; console.log(initial, next(), next());',
  }, 'state-ready\n41 42 43\n');
});

test('type-only and unused imports follow TypeScript elision but explicit side effects run', t => {
  equalExecution(t, {
    'types.ts': 'console.log("type-init"); export interface Box { value: number; }',
    'unused.ts': 'console.log("unused-init"); export function unused() { return 0; }',
    'used.ts': 'console.log("used-init"); export const value = 42;',
    'effect.ts': 'console.log("effect-init");',
    'main.ts': 'import type { Box } from "./types"; import { unused } from "./unused"; import { value } from "./used"; import "./effect"; const box: Box = { value }; console.log(box.value);',
  }, 'used-init\neffect-init\n42\n');
});

test('named type imports are elided while local re-exported values initialize dependencies', t => {
  equalExecution(t, {
    'types.ts': 'console.log("types"); export interface Box { value: number; }',
    'state.ts': 'console.log("state"); export const value = 42;',
    'barrel.ts': 'import { Box } from "./types"; import { value } from "./state"; export type { Box }; export { value };',
    'main.ts': 'import { value, type Box } from "./barrel"; const box: Box = { value }; console.log(box.value);',
  }, 'state\n42\n');
});

test('generic function default references retain monomorphic direct calls', t => {
  equalExecution(t, {
    'generic.ts': 'function identity<T>(value: T): T { return value; } export default identity;',
    'barrel.ts': 'export { default } from "./generic";',
    'main.ts': 'import identity from "./barrel"; console.log(identity(42)); console.log(identity("XTS"));',
  }, '42\nXTS\n');
});

test('noCheck cannot assign to imported live bindings', async t => {
  for (const expression of ['value = 42', 'value += 2', 'value++']) {
    await t.test(expression, subtest => {
      const directory = fixture(subtest, {
        'tsconfig.json': '{"compilerOptions":{"noCheck":true},"files":["main.ts"]}',
        'state.ts': 'export let value = 40;',
        'main.ts': `import { value } from "./state"; ${expression}; console.log(value);`,
      });
      assert.throws(() => convert(path.join(directory, 'main.ts')), error =>
        error instanceof ConversionError && error.diagnostics[0].code === 'import_assignment');
    });
  }
});

test('noCheck cannot use erased type-only imports as runtime values', async t => {
  for (const source of [
    'import type { value } from "./state"; console.log(value);',
    'import { type value } from "./state"; console.log(value);',
    'import type * as state from "./state"; console.log(state.value);',
    'import type { answer } from "./state"; console.log(answer());',
    'import type * as state from "./state"; console.log(state.answer());',
    'import type * as state from "./state"; console.log(state.identity(42));',
    'import type * as state from "./state"; console.log(state.default());',
    'import type { answer } from "./state"; interface Box { answer: () => number; } const box: Box = { answer }; console.log(box.answer());',
    'import { type answer } from "./state"; interface Box { answer: () => number; } const box: Box = { answer }; console.log(box.answer());',
    'import type * as state from "./state"; const box = { state }; console.log(box.state.answer());',
  ]) {
    await t.test(source, subtest => {
      const directory = fixture(subtest, {
        'tsconfig.json': '{"compilerOptions":{"noCheck":true},"files":["main.ts"]}',
        'state.ts': 'export const value = 42; export function answer() { return value; } export function identity<T>(value: T): T { return value; } export default answer;',
        'main.ts': source,
      });
      assert.throws(() => convert(path.join(directory, 'main.ts')), error =>
        error instanceof ConversionError && error.diagnostics[0].code === 'type_only_value');
    });
  }
});

test('script globals require explicit module bindings across implementation files', async t => {
  for (const [name, source, reference] of [
    ['variable', 'const shared = 42;', 'console.log(shared);'],
    ['function', 'function hidden() { return 42; }', 'console.log(hidden());'],
    ['shorthand', 'const shared = 42;', 'interface Box { shared: number; } const box: Box = { shared }; console.log(box.shared);'],
  ]) {
    await t.test(name, subtest => {
      const directory = fixture(subtest, {
        'package.json': '{"type":"module"}',
        'tsconfig.json': '{"compilerOptions":{"module":"ESNext","moduleResolution":"Bundler","moduleDetection":"legacy"},"files":["src/main.ts"]}',
        'src/state.ts': source,
        'src/main.ts': `import "./state.js"; ${reference}`,
      });
      const entry = path.join(directory, 'src/main.ts');
      const js = projectReference(entry, directory);
      assert.equal(js.status, 1, js.stderr);
      assert.match(js.stderr, /ReferenceError/);
      assert.throws(() => convert(entry), error => error instanceof ConversionError && error.diagnostics[0].code === 'unsupported_global');
    });
  }
});

test('noCheck rejects values erased along type-only re-export paths', async t => {
  for (const [name, barrel, source] of [
    ['named', 'export type { answer } from "./state";', 'import { answer } from "./barrel"; console.log(answer());'],
    ['local', 'import type { answer } from "./state"; export { answer };', 'import { answer } from "./barrel"; console.log(answer());'],
    ['star named', 'export type * from "./state";', 'import { answer } from "./barrel"; console.log(answer());'],
    ['star namespace', 'export type * from "./state";', 'import * as state from "./barrel"; console.log(state.answer());'],
    ['star generic', 'export type * from "./state";', 'import * as state from "./barrel"; console.log(state.identity(42));'],
    ['namespace', 'export type * as state from "./state";', 'import { state } from "./barrel"; console.log(state.answer());'],
    ['default generic', 'import type { identity } from "./state"; export default identity;', 'import identity from "./barrel"; console.log(identity(42));'],
  ]) {
    await t.test(name, subtest => {
      const directory = fixture(subtest, {
        'tsconfig.json': '{"compilerOptions":{"noCheck":true},"files":["main.ts"]}',
        'state.ts': 'export function answer() { return 42; } export function identity<T>(value: T): T { return value; }',
        'barrel.ts': barrel,
        'main.ts': source,
      });
      assert.throws(() => convert(path.join(directory, 'main.ts')), error =>
        error instanceof ConversionError && error.diagnostics[0].code === 'type_only_value');
    });
  }
});

test('CommonJS import bindings retain independent TDZ and guard before arguments', async t => {
  for (const [name, source] of [
    ['named function', 'console.log(answer()); import { answer } from "./state";'],
    ['default function', 'console.log(answer()); import answer from "./state";'],
    ['namespace function', 'console.log(state.answer()); import * as state from "./state";'],
    ['generic function', 'console.log(identity(42)); import { identity } from "./state";'],
    ['generic namespace', 'console.log(state.identity(42)); import * as state from "./state";'],
    ['function value', 'const callback = answer; import { answer } from "./state"; console.log(callback());'],
    ['namespace function value', 'const callback = state.answer; import * as state from "./state"; console.log(callback());'],
    ['named value', 'console.log(value); import { value } from "./state";'],
    ['namespace value', 'console.log(state.value); import * as state from "./state";'],
    ['already loaded function', 'import "./state"; console.log(answer()); import { answer } from "./state";'],
    ['already loaded value', 'import "./state"; console.log(value); import { value } from "./state";'],
    ['already loaded shorthand value', 'import "./state"; interface Box { value: number; } const box: Box = { value }; import { value } from "./state"; console.log(box.value);'],
    ['already loaded shorthand function', 'import "./state"; interface Box { answer: () => number; } const box: Box = { answer }; import { answer } from "./state"; console.log(box.answer());'],
    ['argument side effect', 'function side() { console.log("side"); return 42; } console.log(identity(side())); import { identity } from "./state";'],
    ['captured callback', 'const call = () => answer(); call(); import { answer } from "./state";'],
  ]) {
    await t.test(name, subtest => {
      const directory = fixture(subtest, {
        'tsconfig.json': '{"compilerOptions":{"module":"CommonJS","moduleResolution":"Node10","ignoreDeprecations":"6.0","noCheck":true},"files":["src/main.ts"]}',
        'src/state.ts': 'console.log("state-init"); export const value = 42; export function answer() { return value; } export function identity<T>(value: T): T { return value; } export default answer;',
        'src/main.ts': source,
      });
      const entry = path.join(directory, 'src/main.ts');
      const js = projectReference(entry, directory);
      const child = native(entry, directory);
      assert.equal(js.status, 1, js.stderr);
      assert.match(js.stderr, /ReferenceError/);
      assert.equal(child.status, 1, child.stdout + child.stderr);
      assert.match(child.stderr, /ReferenceError/);
      assert.equal(child.stdout, js.stdout);
    });
  }
});

test('CommonJS ready imports preserve generic calls, function identity and live values', t => {
  const directory = fixture(t, {
    'tsconfig.json': '{"compilerOptions":{"module":"CommonJS","moduleResolution":"Node10","ignoreDeprecations":"6.0"},"files":["src/main.ts"]}',
    'src/state.ts': 'console.log("state-init"); export let value = 40; export function answer() { return value; } export function identity<T>(value: T): T { return value; } export function advance() { value += 2; } export default answer;',
    'src/main.ts': 'import "./state"; import answer, { value, identity, advance } from "./state"; import * as state from "./state"; console.log(answer(), identity(42), state.identity("XTS")); console.log(answer === state.answer); const callback = state.answer; advance(); console.log(value, callback());',
  });
  const entry = path.join(directory, 'src/main.ts');
  const js = projectReference(entry, directory);
  const child = native(entry, directory);
  assert.equal(js.status, 0, js.stderr);
  assert.equal(child.status, 0, child.stdout + child.stderr);
  assert.equal(child.stdout, js.stdout);
  assert.equal(child.stdout, 'state-init\n40 42 XTS\ntrue\n42 42\n');
});

test('CommonJS call guards preserve contextual record-literal parameter types', t => {
  const directory = fixture(t, {
    'tsconfig.json': '{"compilerOptions":{"module":"CommonJS","moduleResolution":"Node10","ignoreDeprecations":"6.0"},"files":["src/main.ts"]}',
    'src/state.ts': 'export interface Box { value: number; } export function read(value: Box) { return value.value; }',
    'src/main.ts': 'import { read } from "./state"; console.log(read({ value: 42 }));',
  });
  const entry = path.join(directory, 'src/main.ts');
  const js = projectReference(entry, directory);
  const child = native(entry, directory);
  assert.equal(js.status, 0, js.stderr);
  assert.equal(child.status, 0, child.stdout + child.stderr);
  assert.equal(child.stdout, js.stdout);
  assert.equal(child.stdout, '42\n');
});

test('NodeNext ESM imports of CommonJS exports snapshot bindings and retain object contents', t => {
  const directory = fixture(t, {
    'package.json': '{"type":"module"}',
    'src/cjs/package.json': '{"type":"commonjs"}',
    'js/cjs/package.json': '{"type":"commonjs"}',
    'tsconfig.json': '{"compilerOptions":{"module":"NodeNext","moduleResolution":"NodeNext"},"files":["src/main.ts"]}',
    'src/cjs/state.ts': 'export let value = 40; export let items = [40]; export let callback = () => value; export function read() { return value; } export function change() { value += 2; items.push(value); items = [value]; callback = () => 0; }',
    'src/barrel.ts': 'export { value, read, change, items, callback } from "./cjs/state.js"; export * as state from "./cjs/state.js";',
    'src/main.ts': 'import { value, read, change, items, callback, state } from "./barrel.js"; import * as ns from "./cjs/state.js"; interface Box { value: number; items: number[]; callback: () => number; } console.log(value, ns.value, read()); change(); const box: Box = { value, items, callback }; console.log(value, (ns).value, read(), state.value); console.log(`${items.join(",")} ${ns.items.join(",")}`); console.log(callback(), ns.callback()); console.log(box.value, box.callback()); console.log(box.items.join(","));',
  });
  const entry = path.join(directory, 'src/main.ts');
  const js = projectReference(entry, directory);
  const child = native(entry, directory);
  assert.equal(js.status, 0, js.stderr);
  assert.equal(child.status, 0, child.stdout + child.stderr);
  assert.equal(child.stdout, js.stdout);
  assert.equal(child.stdout, '40 40 40\n40 40 42 40\n40,42 40,42\n42 42\n40 42\n40,42\n');
});

test('NodeNext export-star barrels preserve CommonJS snapshots through namespace wrappers', t => {
  const directory = fixture(t, {
    'package.json': '{"type":"module"}',
    'src/cjs/package.json': '{"type":"commonjs"}',
    'js/cjs/package.json': '{"type":"commonjs"}',
    'tsconfig.json': '{"compilerOptions":{"module":"NodeNext","moduleResolution":"NodeNext"},"files":["src/main.ts"]}',
    'src/cjs/state.ts': 'export interface Box { value: number; } export const box: Box = { value: 42 }; export let value = 40; export let items = [40]; export let callback = () => value; export function change() { value += 2; items.push(value); items = [99]; callback = () => 0; }',
    'src/barrel.ts': 'export * from "./cjs/state.js";',
    'src/outer.ts': 'export * from "./barrel.js"; export * as state from "./barrel.js";',
    'src/main.ts': 'import { value, items, callback, change, state, box } from "./outer.js"; import * as ns from "./barrel.js"; change(); console.log(value, ns.value, state.value, box.value, ns.box.value); console.log(`${items.join(",")} ${ns.items.join(",")} ${state.items.join(",")}`); console.log(callback(), ns.callback(), state.callback());',
  });
  const entry = path.join(directory, 'src/main.ts');
  const js = projectReference(entry, directory);
  const child = native(entry, directory, '--release');
  assert.equal(js.status, 0, js.stderr);
  assert.equal(child.status, 0, child.stdout + child.stderr);
  assert.equal(child.stdout, js.stdout);
  assert.equal(child.stdout, '40 40 40 42 42\n40,42 40,42 40,42\n42 42 42\n');
});

test('NodeNext star conflicts compare runtime CommonJS bindings and allow explicit overrides', async t => {
  for (const [name, barrel, main, expected] of [
    ['distinct CommonJS modules', 'export * from "./cjs/a.js"; export * from "./cjs/b.js";', 'import { value } from "./barrel.js"; console.log(value);', undefined],
    ['distinct namespace exports', 'export * from "./ns-left.js"; export * from "./ns-right.js";', 'import { ns } from "./barrel.js"; console.log(ns.value);', undefined],
    ['distinct local namespace bindings', 'export * from "./local-left.js"; export * from "./local-right.js";', 'import { ns } from "./barrel.js"; console.log(ns.value);', undefined],
    ['same forwarded namespace binding', 'export * from "./ns-left.js"; export * from "./ns-forward.js";', 'import { ns } from "./barrel.js"; console.log(ns.value);', '40\n'],
    ['same CommonJS binding', 'export * from "./left.js"; export * from "./right.js";', 'import { value } from "./barrel.js"; import { change } from "./cjs/state.js"; change(); console.log(value);', '40\n'],
    ['explicit override', 'export * from "./cjs/a.js"; export * from "./cjs/b.js"; export { value } from "./cjs/a.js";', 'import { value } from "./barrel.js"; console.log(value);', '40\n'],
    ['unused conflict', 'export * from "./cjs/a.js"; export * from "./cjs/b.js";', 'import "./barrel.js"; console.log("loaded");', 'loaded\n'],
  ]) {
    await t.test(name, subtest => {
      const directory = fixture(subtest, {
        'package.json': '{"type":"module"}',
        'src/cjs/package.json': '{"type":"commonjs"}',
        'js/cjs/package.json': '{"type":"commonjs"}',
        'tsconfig.json': '{"compilerOptions":{"module":"NodeNext","moduleResolution":"NodeNext"},"files":["src/main.ts"]}',
        'src/cjs/state.ts': 'export let value = 40; export function change() { value += 2; }',
        'src/cjs/a.ts': 'export { value } from "./state.js";',
        'src/cjs/b.ts': 'export { value } from "./state.js";',
        'src/left.ts': 'export * from "./cjs/a.js";',
        'src/right.ts': 'export * from "./cjs/a.js";',
        'src/ns-left.ts': 'export * as ns from "./cjs/state.js";',
        'src/ns-right.ts': 'export * as ns from "./cjs/state.js";',
        'src/ns-forward.ts': 'export { ns } from "./ns-left.js";',
        'src/state.ts': 'export const value = 40;',
        'src/local-left.ts': 'import * as all from "./state.js"; export { all as ns };',
        'src/local-right.ts': 'import * as all from "./state.js"; export { all as ns };',
        'src/barrel.ts': barrel,
        'src/main.ts': main,
      });
      const entry = path.join(directory, 'src/main.ts');
      const js = projectReference(entry, directory);
      if (expected === undefined) {
        assert.equal(js.status, 1, js.stderr);
        assert.match(js.stderr, /conflicting star exports/);
        assert.throws(() => convert(entry), error => error instanceof ConversionError && error.diagnostics[0].code === 'ambiguous_export');
      } else {
        const child = native(entry, directory);
        assert.equal(js.status, 0, js.stderr);
        assert.equal(child.status, 0, child.stdout + child.stderr);
        assert.equal(child.stdout, js.stdout);
        assert.equal(child.stdout, expected);
      }
    });
  }
});

test('ambiguous ESM namespace members report the missing static native binding', t => {
  const directory = fixture(t, {
    'package.json': '{"type":"module"}',
    'src/cjs/package.json': '{"type":"commonjs"}',
    'js/cjs/package.json': '{"type":"commonjs"}',
    'tsconfig.json': '{"compilerOptions":{"module":"NodeNext","moduleResolution":"NodeNext"},"files":["src/main.ts"]}',
    'src/cjs/state.ts': 'export const value = 42;',
    'src/cjs/a.ts': 'export { value } from "./state.js";',
    'src/cjs/b.ts': 'export { value } from "./state.js";',
    'src/barrel.ts': 'export * from "./cjs/a.js"; export * from "./cjs/b.js";',
    'src/main.ts': 'import * as state from "./barrel.js"; console.log(state.value);',
  });
  const entry = path.join(directory, 'src/main.ts');
  const js = projectReference(entry, directory);
  assert.equal(js.status, 0, js.stderr);
  assert.equal(js.stdout, 'undefined\n');
  assert.throws(() => convert(entry), error => error instanceof ConversionError && error.diagnostics[0].code === 'ambiguous_export');
});

test('NodeNext CommonJS exports snapshot when the ESM namespace first initializes', t => {
  const directory = fixture(t, {
    'package.json': '{"type":"commonjs"}',
    'src/esm/package.json': '{"type":"module"}',
    'js/esm/package.json': '{"type":"module"}',
    'tsconfig.json': '{"compilerOptions":{"module":"NodeNext","moduleResolution":"NodeNext"},"files":["src/main.ts"]}',
    'src/state.ts': 'export let value = 40; export function change() { value += 2; } export function read() { return value; }',
    'src/esm/reader.ts': 'import { value, read } from "../state.js"; export { value }; export function show() { console.log(value, read()); }',
    'src/barrel.ts': 'export { value } from "./esm/reader.js";',
    'src/esm/outer.ts': 'import { value } from "../barrel.js"; export function outer() { console.log(value); }',
    'src/main.ts': 'import { change } from "./state.js"; change(); import { show } from "./esm/reader.js"; show(); change(); show(); import { outer } from "./esm/outer.js"; outer();',
  });
  const entry = path.join(directory, 'src/main.ts');
  const js = projectReference(entry, directory);
  const child = native(entry, directory);
  assert.equal(js.status, 0, js.stderr);
  assert.equal(child.status, 0, child.stdout + child.stderr);
  assert.equal(child.stdout, js.stdout);
  assert.equal(child.stdout, '42 42\n42 44\n42\n');
});

test('ESM default CommonJS imports report the pending module.exports representation', async t => {
  for (const [name, bridge, main] of [
    ['direct', '', 'import state from "./cjs/state.js"; console.log(state.value);'],
    ['snapshot expression', 'import state from "./cjs/state.js"; export default state;', 'import state from "./bridge.js"; console.log(state.value);'],
    ['shorthand expression', 'import state from "./cjs/state.js"; export default { state };', 'import box from "./bridge.js"; console.log(box.state.value);'],
  ]) {
    await t.test(name, subtest => {
      const directory = fixture(subtest, {
        'package.json': '{"type":"module"}',
        'src/cjs/package.json': '{"type":"commonjs"}',
        'tsconfig.json': '{"compilerOptions":{"module":"NodeNext","moduleResolution":"NodeNext"},"files":["src/main.ts"]}',
        'src/cjs/state.ts': 'export const value = 42;',
        'src/bridge.ts': bridge,
        'src/main.ts': main,
      });
      assert.throws(() => convert(path.join(directory, 'src/main.ts')), error =>
        error instanceof ConversionError && error.diagnostics[0].code === 'unsupported_import');
    });
  }
});

test('CommonJS direct exports start undefined while local re-exports retain TDZ', async t => {
  for (const [name, source, expected] of [
    ['direct export', 'export function read() { return value; } console.log(read()); export let value = 42; console.log(read());', 'undefined\n42\n'],
    ['direct function value', 'console.log(typeof callback); export const callback = () => 42; console.log(callback());', 'undefined\n42\n'],
    ['local re-export', 'export function read() { return value; } console.log(read()); let value = 42; export { value };', undefined],
  ]) {
    await t.test(name, subtest => {
      const directory = fixture(subtest, {
        'tsconfig.json': '{"compilerOptions":{"module":"CommonJS","moduleResolution":"Node10","ignoreDeprecations":"6.0","noCheck":true},"files":["src/main.ts"]}',
        'src/main.ts': 'import "./state";',
        'src/state.ts': source,
      });
      const entry = path.join(directory, 'src/main.ts');
      const js = projectReference(entry, directory);
      const child = native(entry, directory);
      assert.equal(js.status, expected === undefined ? 1 : 0, js.stderr);
      assert.equal(child.status, js.status, child.stdout + child.stderr);
      assert.equal(child.stdout, js.stdout);
      if (expected === undefined) assert.match(js.stderr, /ReferenceError/);
      else assert.equal(child.stdout, expected);
    });
  }
});

test('uninitialized module lets publish undefined after declaration and retain numeric coercion', t => {
  equalExecution(t, {
    'package.json': '{"type":"module"}',
    'tsconfig.json': '{"compilerOptions":{"strict":false},"files":["main.ts"]}',
    'state.ts': 'export let value: number; export let text: string; export let callback: () => number; export default value; export function advance() { return value++; }',
    'main.ts': 'import initial, { value, text, callback, advance } from "./state.js"; console.log(initial, value, text, typeof callback); console.log(advance(), value);',
  }, 'undefined undefined undefined undefined\nNaN NaN\n', [], { strict: false });
});

test('module-local and exported bindings keep TDZ before their declarations', async t => {
  for (const source of [
    'export function read() { return value; } read(); export let value = 42;',
    'const read = () => value; read(); let value = 42;',
  ]) {
    await t.test(source, subtest => {
      const directory = fixture(subtest, {
        'package.json': '{"type":"module"}',
        'state.ts': source,
        'main.ts': 'import "./state.js"; console.log("after");',
      });
      const entry = path.join(directory, 'main.ts');
      const js = reference(entry, directory);
      const child = native(entry, directory);
      assert.equal(js.status, 1, js.stderr);
      assert.match(js.stderr, /ReferenceError/);
      assert.equal(child.status, 1, child.stdout + child.stderr);
      assert.equal(child.stdout, js.stdout);
    });
  }
});

test('verbatim module syntax retains unused value and explicit empty imports', t => {
  const directory = fixture(t, {
    'package.json': '{"type":"module"}',
    'tsconfig.json': '{"compilerOptions":{"module":"NodeNext","moduleResolution":"NodeNext","verbatimModuleSyntax":true},"files":["src/main.ts"]}',
    'src/unused.ts': 'console.log("unused"); export const value = 42;',
    'src/empty.ts': 'console.log("empty"); export interface Box { value: number; }',
    'src/type.ts': 'console.log("type"); export interface Part { value: number; }',
    'src/main.ts': 'import { value } from "./unused.js"; import { type Box } from "./empty.js"; import type { Part } from "./type.js"; console.log("main");',
  });
  const entry = path.join(directory, 'src/main.ts');
  const js = projectReference(entry, directory);
  const child = native(entry, directory);
  assert.equal(js.status, 0, js.stdout + js.stderr);
  assert.equal(child.status, 0, child.stdout + child.stderr);
  assert.equal(child.stdout, js.stdout);
  assert.equal(child.stdout, 'unused\nempty\nmain\n');
});

test('namespace global reads preserve receiver validation before static lowering', t => {
  const directory = fixture(t, {
    'state.ts': 'export const value = 42;',
    'main.ts': 'import * as state from "./state"; console.log((console.log("side"), state).value);',
  });
  assert.throws(() => convert(path.join(directory, 'main.ts')), error =>
    error instanceof ConversionError && error.diagnostics[0].code === 'unsupported_ts');
});

test('noCheck keeps independent native constant-write checks', async t => {
  for (const [name, source] of [
    ['captured assignment', 'const n = 1; const get = () => n; n = 42; console.log(get());'],
    ['captured prefix', 'const n = 1; const get = () => n; ++n; console.log(get());'],
    ['captured postfix', 'const n = 1; const get = () => n; n++; console.log(get());'],
    ['captured compound', 'const n = 1; const get = () => n; n += 41; console.log(get());'],
    ['plain assignment', 'const n = 1; n = 42; console.log(n);'],
    ['named self assignment', 'const f = function named(): number { const get = () => named; named = () => 42; return 1; }; console.log(f());'],
  ]) {
    await t.test(name, subtest => {
      const directory = fixture(subtest, {
        'tsconfig.json': '{"compilerOptions":{"noCheck":true},"files":["main.ts"]}',
        'main.ts': source,
      });
      assert.throws(() => convert(path.join(directory, 'main.ts')), error =>
        error instanceof ConversionError && error.diagnostics[0].code === 'const_assignment');
    });
  }
});

test('named function expressions retain independent mutable parameter names under noCheck', t => {
  const directory = fixture(t, {
    'tsconfig.json': '{"compilerOptions":{"noCheck":true,"strict":true},"files":["main.ts"]}',
    'main.ts': 'const f = function named(named: number): number { const get = () => named; named = 42; return get(); }; console.log(f(1));',
  });
  const child = native(path.join(directory, 'main.ts'), directory);
  assert.equal(child.status, 0, child.stdout + child.stderr);
  assert.equal(child.stdout, '42\n');
});

test('ordinary parameter writes use mutable locals and preserve caller bindings', t => {
  equalExecution(t, { 'main.ts': `
function increment(value: number) { value += 1; value++; return value; }
const f = function named(named: number): number { named = 42; return named; };
const caller = 40;
console.log(increment(caller), caller, f(1));
const arrow = (value: number) => { value = 42; return value; };
console.log(arrow(1));
function replace<T>(value: T, next: T): T { value = next; return value; }
console.log(replace(1, 42)); console.log(replace("before", "XTS"));
` }, '42 40 42\n42\n42\nXTS\n');
});

test('aliased typeRoots and explicit declarations resolve one physical environment', t => {
  const directory = fixture(t, {
    'project/tsconfig.json': '{"compilerOptions":{"preserveSymlinks":true,"lib":["ES2022"],"types":["environment"],"typeRoots":["./types"]},"files":["main.ts","types/environment/index.d.ts"]}',
    'project/main.ts': 'console.log(42);',
    'project/types/environment/index.d.ts': 'declare const console: { log(value: number): void; };',
  });
  fs.symlinkSync(path.join(directory, 'project'), path.join(directory, 'alias'), 'dir');
  const child = native(path.join(directory, 'alias/main.ts'), directory);
  assert.equal(child.status, 0, child.stdout + child.stderr);
  assert.equal(child.stdout, '42\n');
});

test('realpath and symlink imports share function, generic and type symbols', async t => {
  for (const preserveSymlinks of [false, true]) {
    await t.test(String(preserveSymlinks), subtest => {
      const directory = fixture(subtest, {
        'package.json': '{"type":"module"}',
        'tsconfig.json': JSON.stringify({ compilerOptions: { preserveSymlinks }, files: ['src/main.ts'] }),
        'src/dep.ts': 'export interface Box { value: number; } export function make(value: number): Box { return { value }; } export function identity<T>(value: T): T { return value; }',
        'src/main.ts': 'import { make, type Box } from "./dep.ts"; import * as other from "./alias.ts"; const value: Box = make(40); const copy: other.Box = other.make(2); console.log(value.value + copy.value); console.log(other.identity(make(42)).value); console.log(other.make === make);',
      });
      fs.symlinkSync(path.join(directory, 'src/dep.ts'), path.join(directory, 'src/alias.ts'));
      const entry = path.join(directory, 'src/main.ts');
      const javascript = path.join(directory, 'js');
      fs.mkdirSync(javascript);
      for (const name of ['main', 'dep']) {
        const source = fs.readFileSync(path.join(directory, `src/${name}.ts`), 'utf8');
        const emitted = ts.transpileModule(source, { compilerOptions: {
          target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext, rewriteRelativeImportExtensions: true,
        } });
        fs.writeFileSync(path.join(javascript, `${name}.js`), emitted.outputText);
      }
      fs.symlinkSync(path.join(javascript, 'dep.js'), path.join(javascript, 'alias.js'));
      const js = run(process.execPath, [path.join(javascript, 'main.js')], directory);
      const child = native(entry, directory);
      assert.equal(js.status, 0, js.stdout + js.stderr);
      assert.equal(child.status, 0, child.stdout + child.stderr);
      assert.equal(child.stdout, js.stdout);
      assert.equal(child.stdout, '42\n42\ntrue\n');
      assert.equal(convert(entry).sources.length, 2);
    });
  }
});
