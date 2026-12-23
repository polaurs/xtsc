#!/usr/bin/env node
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const crypto = require('node:crypto');
const { spawnSync } = require('node:child_process');
const { loadTypeScript } = require('./typescript.cjs');

function treeDigest(directory) {
  const digest = crypto.createHash('sha256');
  function visit(current) {
    for (const entry of fs.readdirSync(current, { withFileTypes: true }).sort((left, right) => left.name.localeCompare(right.name, 'en'))) {
      const filename = path.join(current, entry.name);
      if (entry.isDirectory()) visit(filename);
      else if (entry.isFile()) {
        digest.update(path.relative(directory, filename));
        digest.update('\0');
        digest.update(crypto.createHash('sha256').update(fs.readFileSync(filename)).digest());
      } else throw new Error(`Unsupported installation entry ${filename}`);
    }
  }
  visit(directory);
  return digest.digest('hex');
}

function install(source, prefix, binDirectory) {
  source = path.resolve(source);
  prefix = path.resolve(prefix);
  binDirectory = path.resolve(binDirectory);
  if (!fs.existsSync(path.join(source, 'cli.cjs')) || !fs.existsSync(path.join(source, 'package.json'))) throw new Error(`Incomplete ts2xts source ${source}`);
  const release = JSON.parse(fs.readFileSync(path.join(source, 'package.json'), 'utf8')).version;
  if (typeof release !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9._+-]*$/.test(release)) throw new Error('The package version must be a safe installation directory name');
  const ts = loadTypeScript();
  const module = Object.values(require.cache).find(module => module.exports === ts);
  const dependency = path.resolve(path.dirname(module.filename), '..');
  if (JSON.parse(fs.readFileSync(path.join(dependency, 'package.json'), 'utf8')).version !== ts.version) throw new Error('TypeScript package version differs from its loaded runtime');
  const versions = path.join(prefix, 'versions');
  fs.mkdirSync(versions, { recursive: true });
  fs.mkdirSync(binDirectory, { recursive: true });
  fs.accessSync(binDirectory, fs.constants.W_OK);
  const staging = fs.mkdtempSync(path.join(versions, '.install-'));
  try {
    const sourceLicense = path.join(source, 'LICENSE');
    const license = fs.existsSync(sourceLicense) ? sourceLicense : path.resolve(__dirname, '../../LICENSE');
    if (!fs.existsSync(license)) throw new Error(`License file is missing for ${source}`);
    for (const filename of fs.readdirSync(source)) {
      if (filename.endsWith('.cjs') || filename === 'publish.py' || filename === 'package.json' || filename === 'README.md') fs.copyFileSync(path.join(source, filename), path.join(staging, filename));
    }
    fs.copyFileSync(license, path.join(staging, 'LICENSE'));
    fs.cpSync(dependency, path.join(staging, 'node_modules/typescript'), { recursive: true, mode: fs.constants.COPYFILE_FICLONE });
    fs.chmodSync(path.join(staging, 'cli.cjs'), 0o755);
    const checked = spawnSync(process.execPath, ['-e', 'require(process.argv[1]).loadTypeScript()', path.join(staging, 'typescript.cjs')], { encoding: 'utf8', timeout: 30_000 });
    if (checked.error) throw checked.error;
    if (checked.status !== 0) throw new Error(`Installed TypeScript check failed: ${checked.stderr}`);
    const digest = treeDigest(staging);
    const version = `${release}-${digest.slice(0, 16)}`;
    const destination = path.join(versions, version);
    if (fs.existsSync(destination)) {
      if (treeDigest(destination) !== digest) throw new Error(`Installed version has different contents ${destination}`);
    } else {
      try { fs.renameSync(staging, destination); }
      catch (error) {
        if (!['EEXIST', 'ENOTEMPTY'].includes(error.code) || treeDigest(destination) !== digest) throw error;
      }
    }
    fs.chmodSync(path.join(destination, 'cli.cjs'), 0o755);
    const published = spawnSync('python3', ['-B', path.join(__dirname, 'publish.py'), prefix, binDirectory, version], { encoding: 'utf8', timeout: 30_000 });
    const command = path.join(binDirectory, 'ts2xts');
    if (published.error || published.status !== 0) {
      let committed = false;
      try {
        committed = fs.realpathSync(path.join(prefix, 'current')) === fs.realpathSync(destination) &&
          fs.realpathSync(command) === fs.realpathSync(path.join(destination, 'cli.cjs'));
      } catch (error) {
        if (error.code !== 'ENOENT' && error.code !== 'ENOTDIR') throw error;
      }
      if (!committed) throw published.error || new Error(`Installation publication failed: ${published.stderr}`);
    }
    return { version, command, digest, typescript: ts.version };
  } finally {
    fs.rmSync(staging, { recursive: true, force: true });
  }
}

function main() {
  const options = { source: __dirname, prefix: path.join(process.env.XDG_DATA_HOME || path.join(os.homedir(), '.local/share'), 'ts2xts'), binDirectory: path.join(os.homedir(), '.local/bin') };
  const args = process.argv.slice(2);
  while (args.length) {
    const argument = args.shift();
    const option = { '--source': 'source', '--prefix': 'prefix', '--bin-dir': 'binDirectory' }[argument];
    if (!option || !args.length) throw new Error(`Expected --source, --prefix or --bin-dir with a path, received ${argument}`);
    options[option] = path.resolve(args.shift());
  }
  const installed = install(options.source, options.prefix, options.binDirectory);
  process.stdout.write(`Installed ${installed.version}\nCommand: ${installed.command}\nSHA-256: ${installed.digest}\nTypeScript: ${installed.typescript}\n`);
}

if (require.main === module) {
  try { main(); }
  catch (error) { process.stderr.write(`install-ts2xts: ${error.message}\n`); process.exitCode = 1; }
}
module.exports = { install };
