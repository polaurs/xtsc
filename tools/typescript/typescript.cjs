const fs = require('node:fs');
const path = require('node:path');

function loadTypeScript() {
  const candidates = [process.env.XTS_TYPESCRIPT_PATH, 'typescript'].filter(Boolean);
  for (const directory of (process.env.PATH || '').split(path.delimiter)) {
    try {
      const executable = fs.realpathSync(path.join(directory, 'tsc'));
      candidates.push(path.resolve(path.dirname(executable), '..'));
    } catch (error) {
      if (error.code !== 'ENOENT' && error.code !== 'ENOTDIR') throw error;
    }
  }
  for (const candidate of candidates) {
    let location;
    try {
      location = require.resolve(candidate);
    } catch (error) {
      if (error.code === 'MODULE_NOT_FOUND') continue;
      throw error;
    }
    const ts = require(location);
    if (ts.version !== '6.0.3') {
      throw new Error(`TypeScript 6.0.3 is required, found ${ts.version} at ${location}`);
    }
    return ts;
  }
  throw new Error('TypeScript 6.0.3 is required. Run npm install --prefix tools/typescript or set XTS_TYPESCRIPT_PATH.');
}

module.exports = { loadTypeScript };
