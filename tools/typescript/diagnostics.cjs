class ConversionError extends Error {
  constructor(diagnostics) {
    super(diagnostics.map(item => `${item.path}:${item.line}:${item.column} [${item.code}] ${item.message}`).join('\n'));
    this.diagnostics = diagnostics;
  }
}

function typescriptDiagnostic(ts, diagnostic, fallback) {
  const position = diagnostic.file?.getLineAndCharacterOfPosition(diagnostic.start || 0);
  return {
    path: diagnostic.file?.fileName || fallback,
    line: (position?.line || 0) + 1,
    column: (position?.character || 0) + 1,
    code: `TS${diagnostic.code}`,
    message: ts.flattenDiagnosticMessageText(diagnostic.messageText, '\n'),
  };
}

module.exports = { ConversionError, typescriptDiagnostic };
