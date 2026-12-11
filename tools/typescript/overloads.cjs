// Keep the public declarations in the checker so imports and overload resolution
// retain their original symbols. Append ordinary typed copies of the shared
// body in memory. Each copy gets its own locals, flow types and closure scopes.
function prepareOverloads(ts, program, modules, names, fail) {
  const files = new Map();
  let next = 0;
  const primitives = new Set([ts.SyntaxKind.NumberKeyword, ts.SyntaxKind.StringKeyword, ts.SyntaxKind.BooleanKeyword]);
  const reject = (node, message) => fail(node, message, 'unsupported_overload');
  function fixed(decl) {
    return !decl.typeParameters && !decl.asteriskToken &&
      !decl.modifiers?.some(m => ![ts.SyntaxKind.ExportKeyword, ts.SyntaxKind.DefaultKeyword].includes(m.kind)) &&
      decl.parameters.every(p => ts.isIdentifier(p.name) && p.name.text !== 'this' && p.type && !p.initializer && !p.questionToken && !p.dotDotDotToken);
  }
  for (const [filename, { source }] of modules) {
    const groups = new Map();
    for (const decl of source.statements) {
      if (!ts.isFunctionDeclaration(decl)) continue;
      const name = decl.name?.text || 'default';
      if (!groups.has(name)) groups.set(name, []);
      groups.get(name).push(decl);
    }
    for (const group of groups.values()) {
      if (group.length < 2 || !group.some(d => !d.body)) continue;
      const impl = group.at(-1);
      const signatures = group.slice(0, -1);
      if (!impl.body || !fixed(impl) || signatures.some(d => d.body || !fixed(d) || d.parameters.length !== impl.parameters.length)) {
        reject(impl, 'Overloads require fixed-arity top-level signatures followed by one ordinary implementation.');
      }
      const scalarUnion = node => primitives.has(node.kind) || ts.isUnionTypeNode(node) && node.types.every(t => primitives.has(t.kind));
      if (impl.parameters.some(p => !scalarUnion(p.type)) || impl.type && impl.type.kind !== ts.SyntaxKind.VoidKeyword && !scalarUnion(impl.type)) {
        reject(impl, 'The overload implementation requires primitive parameters and results, or unions of those primitives.');
      }
      if (!files.has(filename)) files.set(filename, { source, signatures: new Map(), originals: new Set(), ranges: [], bodies: [], text: source.text });
      const info = files.get(filename);
      info.originals.add(impl.getStart(source));
      const body = impl.body;
      info.bodies.push([body.getStart(source) + 1, body.end - 1]);
      for (const decl of signatures) {
        if (!decl.type || !primitives.has(decl.type.kind) && decl.type.kind !== ts.SyntaxKind.VoidKeyword ||
            decl.parameters.some(p => !primitives.has(p.type.kind))) {
          reject(decl, 'Public overloads require number, string or boolean parameters and a primitive or void result.');
        }
        let name;
        do { name = '__ts2xts_overload_' + next++; } while (names.has(name) || program.getTypeChecker().resolveName(name, decl, ts.SymbolFlags.Value, false));
        names.add(name);
        const start = decl.getStart(source);
        info.originals.add(start);
        info.signatures.set(start, name);
        const params = impl.parameters.map((p, i) => p.name.getText(source) + ': ' + decl.parameters[i].type.getText(source));
        const header = '\nfunction ' + name + '(' + params.join(', ') + '): ' + decl.type.getText(source) + ' ';
        const copyStart = info.text.length;
        info.text += header + body.getText(source) + '\n';
        info.ranges.push({ copyStart, bodyStart: copyStart + header.length, end: info.text.length, originalBody: body.getStart(source), start });
      }
    }
  }
  for (const info of files.values()) {
    // Stripping only the body interior preserves all original import/declaration
    // positions. The adapter visits the appended implementations exactly once.
    const fragments = [];
    let previous = 0;
    for (const [start, end] of info.bodies) {
      fragments.push(info.text.slice(previous, start), info.text.slice(start, end).replace(/[^\r\n\u2028\u2029]/g, ' '));
      previous = end;
    }
    info.text = fragments.join('') + info.text.slice(previous);
  }
  return files;
}

function originalLocation(info, offset) {
  if (!info || offset < info.source.text.length) return offset;
  const range = info.ranges.find(r => offset >= r.copyStart && offset < r.end);
  return range && offset >= range.bodyStart ? range.originalBody + offset - range.bodyStart : range?.start ?? offset;
}

function overloadProgram(ts, original, options, host, files, physicalPath, fail) {
  const views = new Map(files);
  for (const source of original.getSourceFiles()) {
    if (source.isDeclarationFile) continue;
    const info = files.get(physicalPath(source.fileName));
    if (info) views.set(source.fileName, info);
  }
  const readOriginal = host.readFile;
  host.readFile = filename => views.get(filename)?.text ?? readOriginal(filename);
  // noCheck still needs a proof that each copied implementation produces the
  // return type its public declaration promises. Check only the appended code.
  const program = ts.createProgram(original.getRootFileNames(), { ...options, noCheck: false, noUnusedLocals: false }, host);
  for (const [filename, info] of files) {
    const source = program.getSourceFile(info.source.fileName) || program.getSourceFile(filename);
    for (const d of program.getSemanticDiagnostics(source)) {
      if (d.start === undefined || d.start < info.source.text.length) continue;
      const offset = originalLocation(info, d.start);
      fail(info.source, 'Cannot specialize overload: ' + ts.flattenDiagnosticMessageText(d.messageText, '\n'), 'unsupported_overload', offset);
    }
  }
  return program;
}

// getResolvedSignature can return a recovery candidate even when no overload
// accepts the call. In particular, noCheck suppresses the ordinary TS error.
function selectedOverload(ts, checker, call, name, resolve, fail) {
  const signature = checker.getResolvedSignature(call);
  const decl = signature?.declaration;
  const target = decl && name(decl);
  if (!target || call.typeArguments?.length || call.arguments.length !== decl.parameters.length ||
      call.arguments.some((arg, i) => {
        const type = resolve(checker.getTypeAtLocation(arg));
        return ts.isSpreadElement(arg) || !!(type.flags & (ts.TypeFlags.Any | ts.TypeFlags.Unknown | ts.TypeFlags.Never | ts.TypeFlags.Null | ts.TypeFlags.Undefined)) ||
          !checker.isTypeAssignableTo(type, checker.getTypeFromTypeNode(decl.parameters[i].type));
      })) fail(call, 'No statically applicable primitive overload for this call.', 'unsupported_overload');
  return target;
}

module.exports = { prepareOverloads, overloadProgram, selectedOverload, originalLocation };
