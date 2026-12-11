const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const { createHash } = require('node:crypto');
const fs = require('node:fs');
const { createRequire } = require('node:module');
const os = require('node:os');
const path = require('node:path');
const { parseArgs } = require('node:util');
const { loadTypeScript } = require('../../../tools/typescript/typescript.cjs');

const cli = require.resolve('../../../tools/typescript/cli.cjs');
const ts = loadTypeScript();
const { values } = parseArgs({ options: { 'node-modules': { type: 'string' }, compiler: { type: 'string' } } });
if (!values['node-modules']) throw new Error('Usage: node verify.cjs --node-modules <directory> [--compiler <xtsc>]');
const packages = fs.realpathSync(values['node-modules']);
const compiler = values.compiler ? ['--compiler', path.resolve(values.compiler)] : [];

function pinnedPackage(name, version) {
  const root = fs.realpathSync(path.join(packages, name));
  const manifest = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'));
  assert.equal(manifest.name, name);
  assert.equal(manifest.version, version, 'Unexpected version of ' + name);
  return root;
}

function pinnedBytes(filename, sha256) {
  const bytes = fs.readFileSync(filename);
  assert.equal(createHash('sha256').update(bytes).digest('hex'), sha256, filename);
  return bytes;
}

function run(args, cwd) {
  const result = spawnSync(process.execPath, args, { cwd, encoding: 'utf8', timeout: 60000 });
  if (result.error) throw result.error;
  assert.equal(result.signal, null);
  return result;
}

const identityFile = 'src/internal/util/identity.ts';
const rxjs = pinnedPackage('rxjs', '7.8.1');
const balanced = pinnedPackage('balanced-match', '4.0.4');
const workspace = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'xts-package-probes-')));
try {
  fs.writeFileSync(path.join(workspace, 'package.json'), JSON.stringify({ type: 'commonjs' }));
  const identity = pinnedBytes(path.join(rxjs, identityFile), '7a2ce7656d10bea71016d7bbf4db3eec35a0699d9974d7c98e34b7528e917a8e');
  fs.writeFileSync(path.join(workspace, 'identity.ts'), identity);
  fs.mkdirSync(path.join(workspace, 'node_modules'));
  fs.symlinkSync(balanced, path.join(workspace, 'node_modules/balanced-match'), 'dir');
  const requireFromWorkspace = createRequire(path.join(workspace, 'package.json'));
  const publicEntry = fs.realpathSync(requireFromWorkspace.resolve('balanced-match'));
  assert.equal(publicEntry, path.join(balanced, 'dist/commonjs/index.js'));
  pinnedBytes(publicEntry, '180549ef6f34f31e245f3060395dc453a602849558fd6657d11c28509b33347c');
  pinnedBytes(path.join(balanced, 'dist/commonjs/index.d.ts'), '1ba52b275da70d08b5e1d9441ede6f776610f1a560f1d948f2d8225209efe5ce');

  const cases = [
    { file: 'rxjs', scope: 'rxjs@7.8.1 ' + identityFile, stdout: '42\nXTS\n',
      source: 'import { identity } from "./identity.js";\nconsole.log(identity(42));\nconsole.log(identity("XTS"));' },
    { file: 'balanced', scope: 'balanced-match@4.0.4 public CommonJS entry', stdout: 'true\n',
      source: 'import { balanced } from "balanced-match";\nconsole.log(balanced("{", "}", "{x}") !== false);', blocker: 'unsupported_import' },
  ];
  fs.writeFileSync(path.join(workspace, 'tsconfig.json'), JSON.stringify({ compilerOptions: { module: 'NodeNext', strict: true, types: [] } }));
  const entries = cases.map(c => {
    const entry = path.join(workspace, c.file + '.ts');
    fs.writeFileSync(entry, c.source + '\n');
    return entry;
  });
  const options = { module: ts.ModuleKind.NodeNext, target: ts.ScriptTarget.ES2022, strict: true, types: [],
    rootDir: workspace, outDir: path.join(workspace, 'js'), noEmitOnError: true };
  const program = ts.createProgram(entries, options);
  const emitted = program.emit();
  assert.equal(emitted.emitSkipped, false, emitted.diagnostics.map(d => ts.flattenDiagnosticMessageText(d.messageText, '\n')).join('\n'));
  for (const c of cases) {
    const reference = run(['js/' + c.file + '.js'], workspace);
    assert.equal(reference.status, 0, reference.stderr);
    assert.equal(reference.stderr, '');
    assert.equal(reference.stdout, c.stdout);
    const native = run([cli, 'run', c.file + '.ts', ...compiler], workspace);
    let outcome = 'pass';
    if (native.status === 1 && c.blocker) {
      assert.equal(native.stdout, '');
      const lines = native.stderr.trim().split('\n');
      assert.equal(lines.length, 1, native.stderr);
      assert.ok(lines[0].startsWith('ts2xts: ' + path.join(workspace, c.file + '.ts') + ':1:'), native.stderr);
      assert.ok(lines[0].includes('[' + c.blocker + ']') && lines[0].includes('balanced-match'), native.stderr);
      outcome = 'blocked: ' + c.blocker;
    } else {
      assert.equal(native.status, 0, native.stderr);
      assert.equal(native.stderr, '');
      assert.equal(native.stdout, reference.stdout);
    }
    console.log(JSON.stringify({ scope: c.scope, node: reference.stdout, native: outcome }));
  }
} finally {
  fs.rmSync(workspace, { recursive: true, force: true });
}
