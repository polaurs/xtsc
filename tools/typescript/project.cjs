const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { ConversionError, typescriptDiagnostic } = require('./diagnostics.cjs');

function loadProject(ts, entryPath, projectPath) {
  const input = entryPath && path.resolve(entryPath);
  let configPath;
  if (projectPath) {
    const requested = path.resolve(projectPath);
    configPath = fs.existsSync(requested) && fs.statSync(requested).isDirectory() ?
      path.join(requested, 'tsconfig.json') : requested;
  } else if (input) {
    configPath = ts.findConfigFile(path.dirname(input), ts.sys.fileExists, 'tsconfig.json');
  }
  if (!input && !configPath) throw new Error('A .ts input file or --project is required.');

  let parsed;
  const files = new Map();
  if (configPath) {
    configPath = path.resolve(configPath);
    const errors = [];
    const host = {
      ...ts.sys,
      readFile(filename) {
        const contents = ts.sys.readFile(filename);
        if (contents !== undefined) {
          files.set(path.resolve(filename), contents);
          const parsed = ts.parseConfigFileTextToJson(filename, contents);
          if (parsed.error) errors.push(parsed.error);
        }
        return contents;
      },
      onUnRecoverableConfigFileDiagnostic(diagnostic) { errors.push(diagnostic); },
    };
    parsed = ts.getParsedCommandLineOfConfigFile(configPath, {}, host);
    errors.push(...(parsed?.errors || []));
    const relevant = errors.filter(error => !input || error.code !== 18003);
    if (relevant.length) {
      const diagnostics = relevant.map(error => typescriptDiagnostic(ts, error, configPath));
      throw new ConversionError([...new Map(diagnostics.map(error => [JSON.stringify(error), error])).values()]);
    }
    if (!parsed) throw new Error(`Cannot read TypeScript project ${configPath}`);
    if (parsed.projectReferences?.length) {
      throw new ConversionError([{
        path: configPath, line: 1, column: 1, code: 'unsupported_project_references',
        message: 'Project references require a multi-project native build. Select an implementation project with --project.',
      }]);
    }
  }

  let entry = input;
  if (!entry) {
    const candidates = [...new Set(parsed.fileNames.filter(filename => filename.endsWith('.ts') && !filename.endsWith('.d.ts'))
      .map(filename => fs.existsSync(filename) ? fs.realpathSync(filename) : path.resolve(filename)))];
    if (candidates.length !== 1) {
      throw new ConversionError([{
        path: configPath, line: 1, column: 1, code: 'project_entry',
        message: `Project contains ${candidates.length} .ts implementation files. Specify the executable .ts entry.`,
      }]);
    }
    [entry] = candidates;
  }
  entry = fs.realpathSync(entry);
  if (!entry.endsWith('.ts') || entry.endsWith('.d.ts')) throw new Error('The input must be a .ts implementation file.');
  const configured = parsed?.options || {};
  const options = {
    ...configured,
    strict: configured.strict ?? true,
    target: configured.target ?? ts.ScriptTarget.ES2022,
    module: configured.module ?? ts.ModuleKind.ESNext,
    noEmit: true,
    allowImportingTsExtensions: configured.allowImportingTsExtensions ?? true,
  };
  if (configured.module === undefined && configured.moduleResolution === undefined) options.moduleResolution = ts.ModuleResolutionKind.Bundler;
  if (options.typeRoots) options.typeRoots = [...new Set(options.typeRoots.map(directory =>
    fs.existsSync(directory) ? fs.realpathSync(directory) : directory))];
  if (!parsed) options.types = [];
  return {
    entry, options,
    rootNames: [...new Set([...(parsed?.fileNames || []), entry].map(filename =>
      fs.existsSync(filename) ? fs.realpathSync(filename) : path.resolve(filename)))],
    config: configPath && {
      path: configPath,
      fileNames: parsed.fileNames,
      files: [...files].map(([filename, contents]) => ({
        path: filename, sha256: crypto.createHash('sha256').update(contents).digest('hex'),
      })),
    },
  };
}

module.exports = { loadProject };
