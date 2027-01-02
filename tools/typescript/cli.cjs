#!/usr/bin/env node
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const { convert, writeConversion, ConversionError } = require('./convert.cjs');

const usage = `Usage
  ts2xts convert input.ts --out-dir generated
  ts2xts build input.ts [-o output] [--check --json] [--release]
  ts2xts run input.ts [--compiler /path/to/xtsc] [--out-dir generated] [--release] [-- args...]
  ts2xts run [input.ts] --project tsconfig.json [--release] [-- args...]

Conversion uses TypeScript 6.0.3 and the nearest tsconfig.json. Output directories must be fresh.
Run executes the file's top-level statements. Call main() explicitly in TypeScript if needed.
`;

const pathOptions = new Set(['--cc', '--std', '--runtime-dir', '--link', '--cache-dir', '--import-prefix']);
const buildFlags = new Set(['-O0', '-O2', '--check', '--json', '--no-cache', '--verbose', '--incremental']);
const artifactSuffix = new Map([
  ['--emit=exe', ''], ['--emit=c', '.c'], ['--emit=obj', '.o'], ['-c', '.o'],
  ['--emit=dylib', '.dylib'], ['--emit=header', '.h'], ['--emit=import-header', '.imports.h'], ['--emit=decl', '.d.xts'],
]);

function parseArguments(args) {
  if (!args.length || args[0] === '--help' || args[0] === '-h') return { help: true };
  const command = args.shift();
  if (!['convert', 'build', 'run'].includes(command)) throw new Error(`Unknown command ${command}`);
  const result = { command, runtimeArgs: [], nativeArgs: [], suffix: '', check: false, json: false };
  while (args.length) {
    const argument = args.shift();
    if (argument === '--' && command === 'run') { result.runtimeArgs = args; break; }
    if (['--out-dir', '--compiler', '--project', '-p'].includes(argument)) {
      const value = args.shift();
      if (!value || value.startsWith('--')) throw new Error(`${argument} requires a value.`);
      const key = { '--out-dir': 'output', '--compiler': 'compiler', '--project': 'project', '-p': 'project' }[argument];
      if (result[key]) throw new Error(`${argument} was specified twice.`);
      result[key] = value;
    } else if (command !== 'convert' && (pathOptions.has(argument) || argument === '-o' || argument === '--output')) {
      const value = args.shift();
      if (!value || value.startsWith('--')) throw new Error(`${argument} requires a value.`);
      if (argument === '-o' || argument === '--output') result.artifact = value;
      else result.nativeArgs.push(argument, value);
    } else if (command !== 'convert' && (argument === '--release' || buildFlags.has(argument) || artifactSuffix.has(argument))) {
      result.nativeArgs.push(argument);
      if (artifactSuffix.has(argument)) result.suffix = artifactSuffix.get(argument);
      if (argument === '--check') result.check = true;
      if (argument === '--json') result.json = true;
    } else if (!argument.startsWith('-') && !result.input) result.input = argument;
    else throw new Error(`Unexpected argument ${argument}`);
  }
  if (!result.input && !result.project) throw new Error('A .ts input file or --project is required.');
  if (command === 'convert' && !result.output) throw new Error('convert requires --out-dir.');
  if (command === 'convert' && result.compiler) throw new Error('--compiler requires run or build.');
  return result;
}

function findCompiler(configured) {
  if (configured) return configured.includes(path.sep) ? path.resolve(configured) : configured;
  if (process.env.XTSC) return findCompiler(process.env.XTSC);
  const root = path.resolve(__dirname, '../..');
  const bundled = path.join(root, require('./package.json').xtsCompiler);
  try {
    fs.accessSync(bundled, fs.constants.X_OK);
    return bundled;
  } catch (error) {
    if (!['ENOENT', 'EACCES'].includes(error.code)) throw error;
  }
  const candidates = ['target/release/xtsc', 'target/debug/xtsc'].map(filename => path.join(root, filename));
  const available = candidates.flatMap(filename => {
    try {
      fs.accessSync(filename, fs.constants.X_OK);
      return [{ filename, modified: fs.statSync(filename).mtimeMs }];
    } catch (error) {
      if (['ENOENT', 'EACCES'].includes(error.code)) return [];
      throw error;
    }
  });
  available.sort((left, right) => right.modified - left.modified);
  return available[0]?.filename || 'xtsc';
}

function main() {
  let temporary;
  let args;
  try {
    args = parseArguments(process.argv.slice(2));
    if (args.help) { process.stdout.write(usage); return; }
    const result = convert(args.input && path.resolve(args.input), { project: args.project });
    let artifact = args.artifact;
    if (args.command === 'build' && !args.check) artifact ??= result.sourcePath.slice(0, -3) + args.suffix;
    if (artifact) {
      const destination = path.resolve(artifact);
      const original = fs.existsSync(destination) ? fs.realpathSync(destination) : destination;
      const inputs = [...result.sources.map(source => source.path),
        ...(result.project?.fileNames || []), ...(result.project?.files || []).map(file => file.path)];
      if (inputs.some(filename => {
        const input = path.resolve(filename);
        return input === destination || (fs.existsSync(input) && fs.realpathSync(input) === original);
      })) throw new Error(`Output would replace a TypeScript input: ${artifact}`);
    }
    let directory = args.output;
    if (!directory) {
      temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'ts2xts-run-'));
      directory = path.join(temporary, 'sources');
    }
    const entry = writeConversion(result, directory);
    if (args.command === 'convert') { process.stdout.write(`${entry}\n`); return; }
    const compiler = findCompiler(args.compiler);
    const launch = args.command === 'run';
    const command = [...(launch ? ['run'] : []), entry, ...args.nativeArgs];
    if (!args.check && ['', '.dylib'].includes(args.suffix)) {
      command.push(...result.links.flatMap(filename => ['--link', path.resolve(directory, filename)]));
    }
    if (artifact) command.push('-o', artifact);
    if (launch) command.push('--', ...args.runtimeArgs);
    const child = spawnSync(compiler, command, { stdio: 'inherit' });
    if (child.error) throw new Error(`Cannot run XTS compiler ${compiler}: ${child.error.message}`);
    process.exitCode = child.status ?? (child.signal ? 128 + os.constants.signals[child.signal] : 1);
  } catch (error) {
    if (args?.check && args.json && error instanceof ConversionError) {
      const diagnostics = error.diagnostics.map(item => ({ ...item, endLine: item.line, endColumn: item.column }));
      process.stdout.write(JSON.stringify({ version: 1, success: false, diagnostics, hints: [] }) + '\n');
    } else process.stderr.write(`ts2xts: ${error.message}\n`);
    process.exitCode = 1;
  } finally {
    if (temporary) fs.rmSync(temporary, { recursive: true, force: true });
  }
}

if (require.main === module) main();
module.exports = { parseArguments, findCompiler };
