const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { loadTypeScript } = require('./typescript.cjs');
const { closureRuntime } = require('./closure-runtime.cjs');
const { scalarRuntime } = require('./scalar-runtime.cjs');
const { arrayRuntime, keyRuntime } = require('./array-runtime.cjs');
const { dynamicRuntime } = require('./dynamic-runtime.cjs');
const { nativeRuntime } = require('./native-runtime.cjs');
const { joinRuntime } = require('./join-runtime.cjs');
const { classRuntime } = require('./class-runtime.cjs');
const { loadProject } = require('./project.cjs');
const { prepareOverloads, overloadProgram, originalLocation, selectedOverload } = require('./overloads.cjs');
const { ConversionError, typescriptDiagnostic } = require('./diagnostics.cjs');

function convert(entryPath, settings = {}) {
  const ts = loadTypeScript();
  const f = ts.factory;
  const project = loadProject(ts, entryPath, settings.project);
  const { entry, options } = project;
  const host = ts.createCompilerHost(options);
  // Module selection, TS validation and native emission must use one view of
  // the inputs, including package.json and failed resolution lookups.
  const memoizePath = lookup => {
    const cache = new Map();
    return filename => {
      if (!cache.has(filename)) cache.set(filename, lookup(filename));
      return cache.get(filename);
    };
  };
  for (const method of ['readFile', 'fileExists', 'directoryExists', 'getDirectories', 'realpath']) {
    if (host[method]) host[method] = memoizePath(host[method].bind(host));
  }
  const physicalPath = memoizePath(fs.realpathSync);
  let program = ts.createProgram(project.rootNames, options, host);
  let checker = program.getTypeChecker();
  const overloadSources = new WeakMap();
  const modules = new Map();
  const active = [];
  const initializationOrder = [];
  const moduleInitializers = new Map();
  const diagnostics = [];
  const names = new Set();

  function report(node, code, message, offset) {
    const source = node.getSourceFile();
    const info = overloadSources.get(source);
    const start = originalLocation(info, offset ?? node.getStart(source));
    const position = (info?.source || source).getLineAndCharacterOfPosition(start);
    diagnostics.push({ path: source.fileName, line: position.line + 1, column: position.character + 1, code, message });
  }

  function fail(node, message, code = 'unsupported_ts', offset) {
    report(node, code, message, offset);
    throw new ConversionError(diagnostics);
  }

  function load(filename, importNode) {
    const canonical = physicalPath(filename);
    if (active.includes(canonical)) {
      fail(importNode, `Circular import: ${[...active, canonical].map(item => path.basename(item)).join(' -> ')}`, 'circular_import');
    }
    if (modules.has(canonical)) return;
    const source = program.getSourceFile(filename) || program.getSourceFile(canonical);
    if (!source || !canonical.endsWith('.ts') || canonical.endsWith('.d.ts')) {
      fail(importNode, 'Only .ts implementation modules are currently supported.', 'unsupported_import');
    }
    const dependencies = [];
    modules.set(canonical, { source, dependencies });
    active.push(canonical);
    for (const statement of source.statements) {
      if (!ts.isImportDeclaration(statement) && !ts.isExportDeclaration(statement)) continue;
      const specifier = statement.moduleSpecifier;
      if (!specifier) continue;
      if (!ts.isStringLiteral(specifier)) fail(statement, 'Module paths must be string literals.', 'unsupported_import');
      const mode = ts.getModeForUsageLocation(source, specifier, options);
      const resolved = ts.resolveModuleName(specifier.text, source.fileName, options, host, undefined, undefined, mode).resolvedModule;
      if (!resolved) {
        if (!specifier.text.startsWith('.') && !project.config) fail(specifier, 'Package imports require project resolution or the future npm compatibility runtime.', 'unsupported_import');
        fail(specifier, `Cannot resolve ${specifier.text}`, 'unresolved_import');
      }
      if (resolved.isExternalLibraryImport && resolved.resolvedFileName.endsWith('.d.ts')) fail(specifier,
        `Module ${specifier.text} resolves to declarations. Its executable implementation needs native translation or the npm compatibility runtime.`, 'unsupported_import');
      load(resolved.resolvedFileName, statement);
      dependencies.push({ path: physicalPath(resolved.resolvedFileName), statement });
    }
    active.pop();
    function collect(node) {
      if (ts.isIdentifier(node)) names.add(node.text);
      ts.forEachChild(node, collect);
    }
    collect(source);
  }
  load(entry);
  for (const diagnostic of ts.getPreEmitDiagnostics(program)) {
    diagnostics.push(typescriptDiagnostic(ts, diagnostic, project.config?.path || entry));
  }
  if (diagnostics.length) throw new ConversionError(diagnostics);

  const overloadFiles = prepareOverloads(ts, program, modules, names, fail);
  if (overloadFiles.size) {
    program = overloadProgram(ts, program, options, host, overloadFiles, physicalPath, fail);
    checker = program.getTypeChecker();
    modules.clear();
    load(entry);
    for (const [filename, info] of overloadFiles) overloadSources.set(modules.get(filename).source, info);
  }

  const runtimeReferences = new Map();
  function runtimeSymbols(source) {
    if (runtimeReferences.has(source)) return runtimeReferences.get(source);
    const symbols = new Set();
    function scan(node) {
      if (ts.isTypeNode(node) || ts.isImportDeclaration(node)) return;
      if (ts.isExportDeclaration(node)) {
        if (!node.isTypeOnly && !node.moduleSpecifier && node.exportClause && ts.isNamedExports(node.exportClause)) {
          node.exportClause.elements.filter(element => !element.isTypeOnly).forEach(element => symbols.add(checker.getExportSpecifierLocalTargetSymbol(element)));
        }
        return;
      }
      if (reference(node)) {
        const symbol = rawSymbolAt(node);
        if (symbol) symbols.add(symbol);
      }
      ts.forEachChild(node, scan);
    }
    scan(source);
    runtimeReferences.set(source, symbols);
    return symbols;
  }

  function runtimeDependency(source, statement) {
    if (statement.isTypeOnly || statement.importClause?.isTypeOnly) return false;
    if (options.verbatimModuleSyntax) return true;
    if (ts.isExportDeclaration(statement)) {
      if (!statement.exportClause || ts.isNamespaceExport(statement.exportClause)) return true;
      return statement.exportClause.elements.some(element => {
        if (element.isTypeOnly) return false;
        let symbol = checker.getSymbolAtLocation(element.name);
        if (symbol?.flags & ts.SymbolFlags.Alias) symbol = checker.getAliasedSymbol(symbol);
        return !!(symbol?.flags & ts.SymbolFlags.Value);
      });
    }
    const clause = statement.importClause;
    if (!clause) return true;
    const symbols = new Set();
    if (clause.name) symbols.add(checker.getSymbolAtLocation(clause.name));
    if (clause.namedBindings) {
      if (ts.isNamespaceImport(clause.namedBindings)) symbols.add(checker.getSymbolAtLocation(clause.namedBindings.name));
      else clause.namedBindings.elements.filter(element => !element.isTypeOnly).forEach(element => symbols.add(checker.getSymbolAtLocation(element.name)));
    }
    const used = runtimeSymbols(source);
    return [...symbols].some(symbol => used.has(symbol));
  }
  const evaluated = new Set();
  function commonJsModule(source) {
    return options.module === ts.ModuleKind.CommonJS || source.impliedNodeFormat === ts.ModuleKind.CommonJS &&
      [ts.ModuleKind.Node16, ts.ModuleKind.Node18, ts.ModuleKind.Node20, ts.ModuleKind.NodeNext].includes(options.module);
  }
  function schedule(filename) {
    if (evaluated.has(filename)) return;
    evaluated.add(filename);
    const module = modules.get(filename);
    module.runtimeDependencies = module.dependencies.filter(dependency => runtimeDependency(module.source, dependency.statement));
    if (commonJsModule(module.source)) initializationOrder.push(filename);
    for (const dependency of module.runtimeDependencies) schedule(dependency.path);
    if (!commonJsModule(module.source)) initializationOrder.push(filename);
  }
  schedule(entry);

  let prefix = '__xts_ts';
  while ([...names].some(name => name.startsWith(prefix))) prefix += '_';
  for (const [index, filename] of initializationOrder.entries()) moduleInitializers.set(filename, `${prefix}_module${index}_initialize`);
  const importStates = new Map();
  for (const filename of initializationOrder) {
    const module = modules.get(filename);
    if (!commonJsModule(module.source)) continue;
    for (const dependency of module.runtimeDependencies) {
      if (ts.isImportDeclaration(dependency.statement) && dependency.statement.importClause) {
        const key = JSON.stringify([filename, dependency.statement.pos]);
        importStates.set(key, { index: importStates.size, statement: dependency.statement });
      }
    }
  }
  const moduleSnapshots = new Map();
  for (const filename of initializationOrder) {
    const module = modules.get(filename);
    if (commonJsModule(module.source)) continue;
    for (const dependency of module.runtimeDependencies) {
      if (commonJsModule(modules.get(dependency.path).source) && !moduleSnapshots.has(dependency.path)) {
        moduleSnapshots.set(dependency.path, { index: moduleSnapshots.size, path: dependency.path, values: new Map() });
      }
    }
  }
  let boxedValues = importStates.size > 0;
  for (const { source } of modules.values()) {
    function scan(node) {
      if (ts.isClassDeclaration(node)) boxedValues = true;
      if (commonJsModule(source) && ts.isVariableStatement(node) && node.modifiers?.some(modifier => modifier.kind === ts.SyntaxKind.ExportKeyword)) boxedValues = true;
      if (ts.isArrayLiteralExpression(node) || ts.isArrayTypeNode(node) || ts.isTypeReferenceNode(node) &&
          checker.isArrayType(checker.getTypeFromTypeNode(node)) || ts.isNewExpression(node) && checker.isArrayType(checker.getTypeAtLocation(node))) boxedValues = true;
      if (ts.isCallExpression(node) && !ts.isExpressionStatement(node.parent) && checker.getTypeAtLocation(node).flags & ts.TypeFlags.Void) {
        const callee = ts.isPropertyAccessExpression(node.expression) ? node.expression.name : node.expression;
        let symbol = checker.getSymbolAtLocation(callee);
        if (symbol?.flags & ts.SymbolFlags.Alias) symbol = checker.getAliasedSymbol(symbol);
        if (symbol?.declarations?.some(declaration => !program.isSourceFileDefaultLibrary(declaration.getSourceFile()))) boxedValues = true;
      }
      if (ts.isIdentifier(node) && node.text === 'undefined') {
        const symbol = rawSymbolAt(node);
        if (symbol?.name === 'undefined' && !symbol.declarations?.length) boxedValues = true;
      }
      if (ts.isTypeNode(node) && checker.getTypeFromTypeNode(node).flags & ts.TypeFlags.Undefined) boxedValues = true;
      if (ts.isVariableDeclaration(node) && !node.initializer) boxedValues = true;
      ts.forEachChild(node, scan);
    }
    scan(source);
  }
  const stdName = `${prefix}_std`;
  const functionSymbols = new Set();
  const typeNames = new Map();
  const classes = new Map();
  const classMembers = new Set();
  const functionNames = new Map();
  const overloadGroups = new Set();
  const overloadTargets = new Map();
  const genericDefinitions = new Map();
  const genericDefaults = new Map();
  const genericVariants = new Map();
  const variantQueue = [];
  const canonicalSymbols = new Map();
  let substitutions = new Map();
  let moduleIndex = 0;

  function aliasTarget(symbol) {
    const declaration = symbol.declarations?.[0];
    if (declaration && ts.isExportAssignment(declaration)) return symbol;
    let imported;
    let name;
    if (declaration && ts.isImportClause(declaration)) { imported = declaration.parent; name = 'default'; }
    if (declaration && ts.isImportSpecifier(declaration)) { imported = declaration.parent.parent.parent; name = (declaration.propertyName || declaration.name).text; }
    if (declaration && ts.isExportSpecifier(declaration)) {
      imported = declaration.parent.parent;
      name = (declaration.propertyName || declaration.name).text;
      if (!imported.moduleSpecifier) return checker.getExportSpecifierLocalTargetSymbol(declaration);
    }
    if (imported?.moduleSpecifier) {
      const module = checker.getSymbolAtLocation(imported.moduleSpecifier);
      const target = module && checker.getExportsOfModule(module).find(value => value.name === name);
      if (target) return target;
    }
    return checker.getAliasedSymbol(symbol);
  }

  function canonicalSymbol(symbol) {
    if (genericDefaults.has(symbol)) return genericDefaults.get(symbol);
    if (symbol?.flags & ts.SymbolFlags.Alias) {
      const target = aliasTarget(symbol);
      if (target !== symbol) return canonicalSymbol(target);
    }
    const declaration = symbol?.valueDeclaration || symbol?.declarations?.[0];
    if (!declaration) return symbol;
    const source = declaration.getSourceFile();
    if (source.isDeclarationFile) return symbol;
    const filename = physicalPath(source.fileName);
    if (!modules.has(filename)) return symbol;
    const key = JSON.stringify([filename, declaration.pos, declaration.kind, symbol.name]);
    if (!canonicalSymbols.has(key)) canonicalSymbols.set(key, symbol);
    return canonicalSymbols.get(key);
  }

  for (const { source } of modules.values()) {
    function register(node) {
      if (ts.isIdentifier(node) && node.parent.name === node) {
        const symbol = checker.getSymbolAtLocation(node);
        if (!(symbol?.flags & ts.SymbolFlags.Alias) && symbol?.declarations?.includes(node.parent)) canonicalSymbol(symbol);
      }
      ts.forEachChild(node, register);
    }
    register(source);
  }

  function declarationSymbol(statement) {
    if (statement.name) return canonicalSymbol(checker.getSymbolAtLocation(statement.name));
    const module = checker.getSymbolAtLocation(statement.getSourceFile());
    return canonicalSymbol(module && checker.getExportsOfModule(module).find(symbol => symbol.name === 'default'));
  }
  for (const { source } of modules.values()) {
    for (const statement of source.statements) {
      if (ts.isClassDeclaration(statement)) {
        const symbol = declarationSymbol(statement);
        if (!statement.name || !/^[A-Za-z_$][\w$]*$/.test(statement.name.text) || classes.has(symbol) || symbol?.declarations?.length !== 1) {
          fail(statement, 'Classes require a single named declaration.', 'unsupported_class');
        }
        const name = `${prefix}_class${classes.size}`;
        if (statement.typeParameters || statement.heritageClauses || statement.modifiers?.some(modifier =>
          ![ts.SyntaxKind.ExportKeyword, ts.SyntaxKind.DefaultKeyword].includes(modifier.kind))) {
          fail(statement, 'Classes currently support ordinary, non-generic instance declarations.', 'unsupported_class');
        }
        const definition = { name, ready: `class${classes.size}`, fields: [], members: new Map(), constructorNode: undefined };
        classes.set(symbol, definition);
        for (const member of statement.members) {
          if (ts.isSemicolonClassElement(member)) continue;
          const nonPublic = member.modifiers?.some(modifier => modifier.kind !== ts.SyntaxKind.PublicKeyword);
          if (ts.isConstructorDeclaration(member) && member.body && !definition.constructorNode && !nonPublic) {
            definition.constructorNode = member;
            classMembers.add(member);
            continue;
          }
          if (!member.name || !ts.isIdentifier(member.name) || member.name.text === '__proto__' ||
            member.questionToken || member.exclamationToken || member.typeParameters || member.asteriskToken || nonPublic ||
            definition.members.has(member.name.text) ||
            !(ts.isPropertyDeclaration(member) || ts.isMethodDeclaration(member) && member.body)) {
            fail(member, 'Classes currently support required public fields, direct instance methods and a single constructor.', 'unsupported_class');
          }
          classMembers.add(member);
          const entry = { node: member, name: `${name}_member${definition.members.size}` };
          definition.members.set(member.name.text, entry);
          if (ts.isPropertyDeclaration(member)) {
            entry.field = `field${definition.fields.length}`;
            definition.fields.push(entry);
          }
        }
      } else if (ts.isFunctionDeclaration(statement) || ts.isTypeAliasDeclaration(statement) || ts.isInterfaceDeclaration(statement)) {
        const symbol = declarationSymbol(statement);
        const name = statement.name?.text || 'default';
        if (ts.isFunctionDeclaration(statement)) {
          functionNames.set(symbol, `${prefix}_m${moduleIndex}_fn_${name}`);
          functionSymbols.add(symbol);
          const info = overloadSources.get(source);
          if (info?.originals.has(statement.getStart(source))) overloadGroups.add(symbol);
          if (info && statement.getStart(source) >= info.source.text.length) overloadTargets.set(name, functionNames.get(symbol));
          if (statement.typeParameters) genericDefinitions.set(symbol, statement);
        } else {
          if (typeNames.has(symbol)) fail(statement, 'Merged type declarations are not yet supported.', 'unsupported_type');
          typeNames.set(symbol, `${prefix}_m${moduleIndex}_type_${name}`);
        }
      }
    }
    moduleIndex++;
  }
  for (const { source } of modules.values()) {
    for (const statement of source.statements) {
      if (ts.isExportAssignment(statement) && ts.isIdentifier(statement.expression)) {
        const target = canonicalSymbol(checker.getSymbolAtLocation(statement.expression));
        if (genericDefinitions.has(target)) genericDefaults.set(declarationSymbol(statement), target);
      }
    }
  }

  function rawSymbolAt(node) {
    return node.parent && ts.isShorthandPropertyAssignment(node.parent) && node.parent.name === node ?
      checker.getShorthandAssignmentValueSymbol(node.parent) : checker.getSymbolAtLocation(node);
  }

  function symbolAt(node) {
    return canonicalSymbol(rawSymbolAt(node));
  }

  function runtimeExport(module, name, seen = new Map()) {
    if (!module) return false;
    if (!seen.has(module)) seen.set(module, new Set());
    if (seen.get(module).has(name)) return false;
    seen.get(module).add(name);
    const source = module.declarations?.find(ts.isSourceFile);
    const exported = checker.getExportsOfModule(module).find(symbol => symbol.name === name);
    if (!source || !exported) return false;
    for (const statement of source.statements) {
      if (name === 'default' && ts.isExportAssignment(statement) && !statement.isExportEquals) return !ts.isIdentifier(statement.expression) || !erasedAlias(checker.getSymbolAtLocation(statement.expression));
      if (!ts.isExportDeclaration(statement) || !statement.exportClause) continue;
      if (ts.isNamespaceExport(statement.exportClause) && statement.exportClause.name.text === name) return !statement.isTypeOnly;
      if (!ts.isNamedExports(statement.exportClause)) continue;
      const specifier = statement.exportClause.elements.find(element => element.name.text === name);
      if (!specifier) continue;
      if (statement.isTypeOnly || specifier.isTypeOnly) return false;
      if (statement.moduleSpecifier) return runtimeExport(checker.getSymbolAtLocation(statement.moduleSpecifier), (specifier.propertyName || specifier.name).text, seen);
      const local = checker.getExportSpecifierLocalTargetSymbol(specifier);
      return !!(canonicalSymbol(local)?.flags & ts.SymbolFlags.Value) && !erasedAlias(local);
    }
    if (exported.declarations?.some(declaration => declaration.getSourceFile() === source)) return !!(canonicalSymbol(exported)?.flags & ts.SymbolFlags.Value) && !erasedAlias(exported);
    if (name === 'default') return false;
    return source.statements.some(statement => ts.isExportDeclaration(statement) && !statement.isTypeOnly && !statement.exportClause &&
      runtimeExport(checker.getSymbolAtLocation(statement.moduleSpecifier), name, seen));
  }

  function erasedAlias(symbol, seen = new Set()) {
    if (!symbol || seen.has(symbol)) return false;
    seen.add(symbol);
    const declaration = symbol.declarations?.[0];
    if (declaration && (ts.isImportClause(declaration) && declaration.isTypeOnly ||
        ts.isImportSpecifier(declaration) && (declaration.isTypeOnly || declaration.parent.parent.isTypeOnly) ||
        ts.isNamespaceImport(declaration) && declaration.parent.isTypeOnly ||
        ts.isExportSpecifier(declaration) && (declaration.isTypeOnly || declaration.parent.parent.isTypeOnly) ||
        ts.isNamespaceExport(declaration) && declaration.parent.isTypeOnly)) return true;
    let imported;
    let name;
    if (declaration && ts.isImportClause(declaration)) { imported = declaration.parent; name = 'default'; }
    if (declaration && ts.isImportSpecifier(declaration)) { imported = declaration.parent.parent.parent; name = (declaration.propertyName || declaration.name).text; }
    if (declaration && ts.isExportSpecifier(declaration)) { imported = declaration.parent.parent; name = (declaration.propertyName || declaration.name).text; }
    if (imported?.moduleSpecifier && !runtimeExport(checker.getSymbolAtLocation(imported.moduleSpecifier), name)) return true;
    if (declaration && ts.isExportAssignment(declaration) && ts.isIdentifier(declaration.expression)) return erasedAlias(checker.getSymbolAtLocation(declaration.expression), seen);
    if (symbol.flags & ts.SymbolFlags.Alias) {
      const target = aliasTarget(symbol);
      if (target !== symbol) return erasedAlias(target, seen);
    }
    return false;
  }

  function importState(node) {
    if (ts.isParenthesizedExpression(node)) return importState(node.expression);
    if (ts.isPropertyAccessExpression(node)) return importState(node.expression);
    if (!ts.isIdentifier(node)) return undefined;
    const declaration = rawSymbolAt(node)?.declarations?.[0];
    let statement;
    if (declaration && ts.isImportClause(declaration)) statement = declaration.parent;
    if (declaration && ts.isImportSpecifier(declaration)) statement = declaration.parent.parent.parent;
    if (declaration && ts.isNamespaceImport(declaration)) statement = declaration.parent.parent;
    if (!statement) return undefined;
    return importStates.get(JSON.stringify([physicalPath(statement.getSourceFile().fileName), statement.pos]));
  }

  function importedOrigin(symbol, namespace = false, seen = new Set()) {
    if (!symbol || seen.has(symbol)) return undefined;
    seen.add(symbol);
    const declaration = symbol.declarations?.[0];
    if (declaration && ts.isExportAssignment(declaration) && ts.isIdentifier(declaration.expression)) return importedOrigin(checker.getSymbolAtLocation(declaration.expression), namespace, seen);
    let statement;
    let name;
    if (declaration && ts.isImportClause(declaration)) { statement = declaration.parent; name = 'default'; }
    if (declaration && ts.isImportSpecifier(declaration)) { statement = declaration.parent.parent.parent; name = (declaration.propertyName || declaration.name).text; }
    if (declaration && ts.isExportSpecifier(declaration)) { statement = declaration.parent.parent; name = (declaration.propertyName || declaration.name).text; }
    if (namespace && declaration && ts.isNamespaceImport(declaration)) statement = declaration.parent.parent;
    if (namespace && declaration && ts.isNamespaceExport(declaration)) statement = declaration.parent;
    if (statement?.moduleSpecifier) {
      const module = checker.getSymbolAtLocation(statement.moduleSpecifier);
      if (namespace && name === undefined) return { module, source: statement.getSourceFile() };
      const origin = moduleBindingOrigin(module, name, statement.getSourceFile(), namespace, seen);
      if (origin) return origin;
    }
    if (symbol.flags & ts.SymbolFlags.Alias) {
      const target = aliasTarget(symbol);
      if (target !== symbol) return importedOrigin(target, namespace, seen);
    }
    return undefined;
  }

  function moduleBindingOrigin(module, name, importer, namespace = false, seen = new Set()) {
    const source = module?.declarations?.find(ts.isSourceFile);
    if (!source) return undefined;
    if (commonJsModule(source) && !commonJsModule(importer)) return { path: physicalPath(source.fileName), name };
    return exportedOrigin(module, name, namespace, seen);
  }

  function exportedOrigin(module, name, namespace = false, seen = new Set()) {
    const source = module?.declarations?.find(ts.isSourceFile);
    const exported = module && checker.getExportsOfModule(module).find(symbol => symbol.name === name);
    if (!source || !exported) return undefined;
    if (exported.declarations?.some(declaration => declaration.getSourceFile() === source)) return importedOrigin(exported, namespace, seen);
    for (const statement of source.statements) {
      if (!ts.isExportDeclaration(statement) || statement.isTypeOnly || statement.exportClause || !statement.moduleSpecifier || name === 'default') continue;
      const dependency = checker.getSymbolAtLocation(statement.moduleSpecifier);
      const candidate = dependency && checker.getExportsOfModule(dependency).find(symbol => symbol.name === name);
      if (canonicalSymbol(candidate) !== canonicalSymbol(exported)) continue;
      const origin = moduleBindingOrigin(dependency, name, source, namespace, seen);
      if (origin) return origin;
    }
    return undefined;
  }

  function snapshotOrigin(node) {
    if (ts.isParenthesizedExpression(node)) return snapshotOrigin(node.expression);
    if (ts.isPropertyAccessExpression(node)) {
      let receiver = node.expression;
      while (ts.isParenthesizedExpression(receiver)) receiver = receiver.expression;
      const type = checker.getTypeAtLocation(receiver).getSymbol();
      const namespace = type?.declarations?.some(ts.isSourceFile) && importedOrigin(checker.getSymbolAtLocation(receiver), true);
      if (namespace?.module) return moduleBindingOrigin(namespace.module, node.name.text, namespace.source);
      if (namespace?.path) return namespace;
      return importedOrigin(checker.getSymbolAtLocation(node.name));
    }
    return ts.isIdentifier(node) ? importedOrigin(rawSymbolAt(node)) : undefined;
  }

  const ambiguousExport = Symbol('ambiguous export');
  const runtimeBindings = new Map();
  function runtimeBinding(module, name) {
    const source = module?.declarations?.find(ts.isSourceFile);
    if (!source) return undefined;
    const filename = physicalPath(source.fileName);
    const key = JSON.stringify([filename, name]);
    if (runtimeBindings.has(key)) return runtimeBindings.get(key);
    function resolve() {
      if (commonJsModule(source)) return name === 'default' || runtimeExport(module, name) ? `cjs:${key}` : undefined;
      for (const statement of source.statements) {
        if (name === 'default' && ts.isExportAssignment(statement) && !statement.isExportEquals) return `default:${filename}`;
        if (!ts.isExportDeclaration(statement) || statement.isTypeOnly || !statement.exportClause) continue;
        if (ts.isNamespaceExport(statement.exportClause) && statement.exportClause.name.text === name) {
          return localBinding(checker.getSymbolAtLocation(statement.exportClause.name));
        }
        if (!ts.isNamedExports(statement.exportClause)) continue;
        const specifier = statement.exportClause.elements.find(element => !element.isTypeOnly && element.name.text === name);
        if (!specifier) continue;
        if (statement.moduleSpecifier) return runtimeBinding(checker.getSymbolAtLocation(statement.moduleSpecifier), (specifier.propertyName || specifier.name).text);
        return localBinding(checker.getExportSpecifierLocalTargetSymbol(specifier));
      }
      const exported = checker.getExportsOfModule(module).find(symbol => symbol.name === name);
      if (exported?.declarations?.some(declaration => declaration.getSourceFile() === source &&
          !ts.isExportSpecifier(declaration)) && exported.flags & ts.SymbolFlags.Value) return localBinding(exported);
      if (name === 'default') return undefined;
      let binding;
      for (const statement of source.statements) {
        if (!ts.isExportDeclaration(statement) || statement.isTypeOnly || statement.exportClause || !statement.moduleSpecifier) continue;
        const candidate = runtimeBinding(checker.getSymbolAtLocation(statement.moduleSpecifier), name);
        if (candidate === ambiguousExport || candidate !== undefined && binding !== undefined && candidate !== binding) return ambiguousExport;
        if (candidate !== undefined) binding = candidate;
      }
      return binding;
    }
    const binding = resolve();
    runtimeBindings.set(key, binding);
    return binding;
  }

  function localBinding(symbol) {
    const declaration = symbol?.valueDeclaration || symbol?.declarations?.[0];
    if (!declaration) return undefined;
    if (ts.isImportClause(declaration)) return runtimeBinding(checker.getSymbolAtLocation(declaration.parent.moduleSpecifier), 'default');
    if (ts.isImportSpecifier(declaration)) return runtimeBinding(checker.getSymbolAtLocation(declaration.parent.parent.parent.moduleSpecifier), (declaration.propertyName || declaration.name).text);
    return `local:${physicalPath(declaration.getSourceFile().fileName)}:${declaration.pos}`;
  }

  for (const { runtimeDependencies } of modules.values()) {
    for (const dependency of runtimeDependencies || []) {
      const statement = dependency.statement;
      const bindings = ts.isImportDeclaration(statement) && statement.importClause?.namedBindings && ts.isNamedImports(statement.importClause.namedBindings) ?
        statement.importClause.namedBindings.elements : ts.isExportDeclaration(statement) && statement.exportClause && ts.isNamedExports(statement.exportClause) ? statement.exportClause.elements : [];
      const module = checker.getSymbolAtLocation(statement.moduleSpecifier);
      for (const binding of bindings) {
        if (!binding.isTypeOnly && runtimeBinding(module, (binding.propertyName || binding.name).text) === ambiguousExport) {
          fail(binding, `Conflicting star exports for ${(binding.propertyName || binding.name).text}.`, 'ambiguous_export');
        }
      }
    }
  }

  for (const { source } of modules.values()) {
    function checkRuntimeBindings(node) {
      if (ts.isTypeNode(node) || ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) return;
      const origin = snapshotOrigin(node);
      if (origin?.name === 'default') fail(node, 'ESM default imports from CommonJS require the module.exports object representation.', 'unsupported_import');
      if (reference(node)) {
        const symbol = rawSymbolAt(node);
        if (erasedAlias(symbol)) fail(node, `Type-only import ${node.text} has no runtime binding.`, 'type_only_value');
        const declaration = symbol?.valueDeclaration;
        const declaringSource = declaration?.getSourceFile();
        if (!(symbol?.flags & ts.SymbolFlags.Alias) && declaringSource && !declaringSource.isDeclarationFile && declaringSource !== source &&
            modules.has(physicalPath(declaringSource.fileName)) && physicalPath(declaringSource.fileName) !== physicalPath(source.fileName)) {
          fail(node, `Script global ${node.text} has no imported runtime binding. Import an exported value explicitly.`, 'unsupported_global');
        }
      }
      if (ts.isPropertyAccessExpression(node)) {
        const namespace = checker.getTypeAtLocation(node.expression).getSymbol();
        if (namespace?.declarations?.some(ts.isSourceFile) && runtimeBinding(namespace, node.name.text) === ambiguousExport) fail(node,
          `Namespace member ${node.name.text} has conflicting star exports and no static native binding.`, 'ambiguous_export');
        if (erasedAlias(checker.getSymbolAtLocation(node.name)) || namespace?.declarations?.some(ts.isSourceFile) && !runtimeExport(namespace, node.name.text)) {
          fail(node, `Type-only export ${node.name.text} has no runtime binding.`, 'type_only_value');
        }
      }
      ts.forEachChild(node, checkRuntimeBindings);
    }
    checkRuntimeBindings(source);
  }

  const captured = new Map();
  const scopeCells = new Map();
  const writableParameters = new Map();
  const parameterScopes = new Map();
  const lambdaNodes = [];
  const implementations = [];
  const lambdaInstances = new Map();
  const moduleValues = new Map();
  const dispatchers = new Map();
  const cells = new Map();
  const nativeTypes = new Map();
  const arrays = new Map();
  const resolvingArrays = new Set();
  const arrayOperations = new Map();
  const arrayOperationInstances = new Map();
  const arrayLiterals = new Map();
  const arrayLiteralContexts = new Map();
  const arrayLoops = new Map();
  const guardedCalls = new Map();
  let guardedFunctionUsed = false;
  const lazyExpressions = new Map();
  const evolvingArrays = new Map();
  const lifted = [];
  let closureUsed = boxedValues || initializationOrder.length > 1;
  let emittingClosure;
  const heapName = `${prefix}_heap_pointer`;
  const selfName = `${prefix}_self`;
  const receiverName = `${prefix}_receiver`;
  const environmentName = `${prefix}_environment`;
  const printer = ts.createPrinter({ newLine: ts.NewLineKind.LineFeed });
  const typeText = node => printer.printNode(ts.EmitHint.Unspecified, node, undefined);
  function printDeclarations(declarations, source) {
    return declarations.map(declaration => {
      const text = printer.printNode(ts.EmitHint.Unspecified, declaration, source);
      if (!ts.isFunctionDeclaration(declaration)) return text;
      const scanner = ts.createScanner(ts.ScriptTarget.Latest, true, ts.LanguageVariant.Standard, text);
      for (let token = scanner.scan(); token !== ts.SyntaxKind.EndOfFileToken; token = scanner.scan()) {
        if (token === ts.SyntaxKind.FunctionKeyword) {
          return text.slice(0, scanner.getTokenStart()) + 'fn' + text.slice(scanner.getTextPos());
        }
      }
      throw new Error('A native function is missing its declaration keyword.');
    }).join('\n') + '\n';
  }
  const call = (name, args = []) => f.createCallExpression(f.createIdentifier(name), undefined, args);
  const pointerType = name => f.createTypeReferenceNode('Ptr', [f.createTypeReferenceNode(name)]);
  const unsafeBlock = statements => f.createBlock([f.createExpressionStatement(call('unsafe', [
    f.createArrowFunction(undefined, undefined, [], undefined, f.createToken(ts.SyntaxKind.EqualsGreaterThanToken), f.createBlock(statements, true)),
  ]))], true);
  const nullPointer = () => call('nullPtr');
  function templateText(node) {
    if (/[\uD800-\uDFFF]/u.test(node.text)) fail(node, 'Lone surrogate code units need a UTF-16 literal representation.', 'unsupported_string');
    return node.text.replace(/\\|`|\$\{|\n|\r|\t|\0/g, text => ({
      '\\': '\\\\', '`': '\\`', '${': '\\${', '\n': '\\n', '\r': '\\r', '\t': '\\t', '\0': '\\0',
    })[text]);
  }

  function contains(parent, node) {
    for (let current = node; current; current = current.parent) if (current === parent) return true;
    return false;
  }

  function capture(symbol) {
    if (captured.has(symbol)) return captured.get(symbol);
    const declaration = symbol.valueDeclaration || symbol.declarations?.find(ts.isExportAssignment);
    if (!declaration || !modules.has(physicalPath(declaration.getSourceFile().fileName)) ||
        ![ts.SyntaxKind.VariableDeclaration, ts.SyntaxKind.Parameter, ts.SyntaxKind.FunctionDeclaration, ts.SyntaxKind.FunctionExpression, ts.SyntaxKind.ExportAssignment].includes(declaration.kind)) return;
    let scope = declaration.parent;
    while (scope && !ts.isBlock(scope) && !ts.isSourceFile(scope) && !ts.isForStatement(scope) && !ts.isForOfStatement(scope) && !ts.isFunctionLike(scope)) scope = scope.parent;
    if (ts.isParameter(declaration)) scope = scope.body;
    if (ts.isFunctionExpression(declaration)) scope = declaration.body;
    const info = { symbol, declaration, scope, id: captured.size, name: `${prefix}_capture${captured.size}` };
    captured.set(symbol, info);
    if (!scopeCells.has(scope)) scopeCells.set(scope, []);
    scopeCells.get(scope).push(info);
    return info;
  }

  function reference(node) {
    if (!ts.isIdentifier(node)) return false;
    const parent = node.parent;
    if ((ts.isPropertyAccessExpression(parent) && parent.name === node) ||
        (ts.isPropertyAssignment(parent) && parent.name === node) ||
        (parent.name === node && !ts.isShorthandPropertyAssignment(parent))) return false;
    return true;
  }

  for (const { source } of modules.values()) {
    for (const statement of source.statements) {
      if (ts.isVariableStatement(statement) && statement.modifiers?.some(modifier => modifier.kind === ts.SyntaxKind.ExportKeyword)) {
        statement.declarationList.declarations.forEach(declaration => {
          if (ts.isIdentifier(declaration.name)) capture(symbolAt(declaration.name));
        });
      }
      if (ts.isExportAssignment(statement) && !statement.isExportEquals && !genericDefinitions.has(declarationSymbol(statement))) capture(declarationSymbol(statement));
    }
    function importReferences(node) {
      if (ts.isTypeNode(node) || ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) return;
      if (reference(node) || ts.isPropertyAccessExpression(node)) {
        snapshotBinding(node);
        const symbol = symbolAt(ts.isPropertyAccessExpression(node) ? node.name : node);
        const declaration = symbol?.valueDeclaration;
        if (declaration && ts.isVariableDeclaration(declaration) && !contains(source, declaration)) capture(symbol);
      }
      ts.forEachChild(node, importReferences);
    }
    importReferences(source);
  }

  for (const { source } of modules.values()) {
    function scan(node) {
      if (ts.isTypeNode(node)) return;
      if (ts.isFunctionDeclaration(node) && !ts.isSourceFile(node.parent) && !node.body) {
        fail(node, 'Nested overload signatures are not supported.', 'unsupported_overload');
      }
      if (ts.isArrowFunction(node) || ts.isFunctionExpression(node) || ts.isFunctionDeclaration(node) && !ts.isSourceFile(node.parent)) lambdaNodes.push(node);
      const target = ts.isBinaryExpression(node) && node.operatorToken.kind >= ts.SyntaxKind.FirstAssignment && node.operatorToken.kind <= ts.SyntaxKind.LastAssignment ? node.left :
        (ts.isPrefixUnaryExpression(node) || ts.isPostfixUnaryExpression(node)) &&
          [ts.SyntaxKind.PlusPlusToken, ts.SyntaxKind.MinusMinusToken].includes(node.operator) ? node.operand : undefined;
      const symbol = target && ts.isIdentifier(target) && symbolAt(target);
      const parameter = symbol?.valueDeclaration;
      if (parameter && ts.isParameter(parameter) && !writableParameters.has(symbol)) {
        const entry = { symbol, name: `${prefix}_parameter${writableParameters.size}`, declaration: parameter };
        writableParameters.set(symbol, entry);
        const scope = parameter.parent.body;
        if (!parameterScopes.has(scope)) parameterScopes.set(scope, []);
        parameterScopes.get(scope).push(entry);
      }
      ts.forEachChild(node, scan);
    }
    scan(source);
  }
  const lambdaCaptures = new Map();
  for (const lambda of lambdaNodes) {
    const references = new Set();
    function scan(node) {
      if (ts.isTypeNode(node)) return;
      if (reference(node)) {
        const symbol = symbolAt(node);
        const declaration = symbol?.valueDeclaration;
        if (declaration && !contains(lambda, declaration) && !functionSymbols.has(symbol)) {
          if (capture(symbol)) references.add(symbol);
        }
      }
      ts.forEachChild(node, scan);
    }
    scan(lambda.body);
    lambdaCaptures.set(lambda, references);
  }
  for (const { source } of modules.values()) {
    function scanGlobals(node) {
      if (ts.isTypeNode(node)) return;
      if (reference(node)) {
        const symbol = symbolAt(node);
        const declaration = symbol?.valueDeclaration;
        if (declaration && ts.isVariableDeclaration(declaration) && ts.isVariableStatement(declaration.parent.parent) &&
            ts.isSourceFile(declaration.parent.parent.parent)) capture(symbol);
      }
      ts.forEachChild(node, scanGlobals);
    }
    for (const statement of source.statements) {
      if (ts.isFunctionDeclaration(statement) && statement.body) scanGlobals(statement.body);
      if (ts.isClassDeclaration(statement)) statement.members.forEach(scanGlobals);
    }
  }

  function callable(type) {
    type = resolvedType(type);
    if (type.isUnion()) type = type.types.find(item => !(item.flags & ts.TypeFlags.Undefined)) || type;
    return type.getCallSignatures().length > 0;
  }

  function arrayType(type) {
    type = resolvedType(type);
    if (type.isUnion()) type = type.types.find(item => !(item.flags & ts.TypeFlags.Undefined)) || type;
    return checker.isArrayType(type) ? type : undefined;
  }

  function valueKind(type) {
    const scalar = primitiveType(type);
    if (scalar) return scalar;
    if (resolvedType(type).flags & ts.TypeFlags.Undefined) return 'undefined';
    if (boxedValues && resolvedType(type).flags & ts.TypeFlags.Void) return 'dynamic';
    if (callable(type)) return 'function';
    return undefined;
  }

  function arrayDefinition(type, node, useContext = true) {
    if (useContext && ts.isArrayLiteralExpression(node)) {
      const contextual = expectedArrayType(node);
      if (contextual) type = contextual;
    }
    let actual = arrayType(type);
    const initialElement = actual && checker.getTypeArguments(actual)[0];
    let inferredElement;
    if (useContext && initialElement?.flags & (ts.TypeFlags.Any | ts.TypeFlags.Never)) {
      const receiver = ts.isCallExpression(node) && ts.isPropertyAccessExpression(node.expression) ? node.expression.expression :
        ts.isElementAccessExpression(node) || ts.isPropertyAccessExpression(node) || ts.isForOfStatement(node) ? node.expression :
          ts.isBinaryExpression(node) && (ts.isElementAccessExpression(node.left) || ts.isPropertyAccessExpression(node.left)) ? node.left.expression :
            ts.isVariableDeclaration(node) ? node.name : node;
      const declaration = ts.isArrayLiteralExpression(node) && ts.isVariableDeclaration(node.parent) ? node.parent :
        ts.isIdentifier(receiver) ? symbolAt(receiver)?.valueDeclaration : undefined;
      if (declaration && ts.isVariableDeclaration(declaration) && declaration.initializer &&
          ts.isArrayLiteralExpression(declaration.initializer) && declaration.initializer.elements.length === 0) {
        const symbol = symbolAt(declaration.name);
        if (!evolvingArrays.has(symbol)) {
          let candidate;
          let writtenElement;
          function written(expression) {
            const type = checker.getTypeAtLocation(expression);
            if (type.flags & ts.TypeFlags.Undefined) return;
            const sameKind = valueKind(type) && valueKind(type) === valueKind(writtenElement || type);
            if (writtenElement && !sameKind && !checker.isTypeAssignableTo(type, writtenElement)) {
              fail(declaration, 'This evolving array has incompatible element layouts.', 'unsupported_array');
            }
            writtenElement = type;
          }
          function scan(expression) {
            if (reference(expression) && symbolAt(expression) === symbol) {
              const value = arrayType(checker.getTypeAtLocation(expression));
              const element = value && checker.getTypeArguments(value)[0];
              if (element && !(element.flags & (ts.TypeFlags.Any | ts.TypeFlags.Never))) {
                if (candidate && !checker.isTypeAssignableTo(element, checker.getTypeArguments(candidate)[0])) {
                  fail(declaration, 'This evolving array has incompatible element layouts.', 'unsupported_array');
                }
                candidate = value;
              }
            }
            if (ts.isCallExpression(expression) && ts.isPropertyAccessExpression(expression.expression) &&
                expression.expression.name.text === 'push' && ts.isIdentifier(expression.expression.expression) &&
                symbolAt(expression.expression.expression) === symbol) expression.arguments.forEach(written);
            if (ts.isBinaryExpression(expression) && expression.operatorToken.kind === ts.SyntaxKind.EqualsToken &&
                ts.isElementAccessExpression(expression.left) && ts.isIdentifier(expression.left.expression) &&
                symbolAt(expression.left.expression) === symbol) written(expression.right);
            ts.forEachChild(expression, scan);
          }
          scan(declaration.getSourceFile());
          evolvingArrays.set(symbol, { type: candidate, element: writtenElement || checker.getUndefinedType() });
        }
        const inferred = evolvingArrays.get(symbol);
        type = inferred.type || type;
        if (!inferred.type) inferredElement = inferred.element;
      }
    }
    actual = arrayType(type);
    if (!actual) fail(node, 'This value is not a supported array.', 'unsupported_array');
    const element = resolvedType(inferredElement || checker.getTypeArguments(actual)[0]);
    const kind = valueKind(element);
    if (resolvingArrays.has(actual)) fail(node, 'Recursive array layouts are not yet supported.', 'unsupported_array');
    resolvingArrays.add(actual);
    let nested;
    try { nested = arrayType(element) && arrayDefinition(element, node, false); }
    finally { resolvingArrays.delete(actual); }
    if (!kind && !nested) fail(node, 'Array elements need primitives, functions or nested arrays.', 'unsupported_array');
    const elementName = nested?.name || `${prefix}_${kind}_value`;
    if (!arrays.has(elementName)) {
      const base = nested?.name || `${prefix}_${kind}`;
      arrays.set(elementName, { name: `${prefix}_array${arrays.size}`, element, elementName, kind, nested,
        missing: `${base}_undefined()` });
    }
    return arrays.get(elementName);
  }

  function expectedArrayType(node) {
    const context = arrayLiteralContexts.get(node)?.find(entry => entry.bindings.length === substitutions.size &&
      entry.bindings.every(([symbol, type]) => substitutions.get(symbol) === type));
    const type = context?.type || checker.getContextualType(node);
    return type && arrayType(type);
  }

  function cellFor(info) {
    const type = typeText(inferredType(info.declaration, checker.getTypeOfSymbolAtLocation(info.symbol, info.declaration)));
    if (type === 'void') fail(info.declaration, 'Captured void values have no native storage.', 'unsupported_closure');
    let cell = cells.get(type);
    if (!cell) {
      cell = { name: `${prefix}_cell${cells.size}`, type };
      cells.set(type, cell);
    }
    closureUsed = true;
    return cell;
  }

  function snapshotBinding(node) {
    return snapshotForOrigin(snapshotOrigin(node), node);
  }

  function snapshotForOrigin(origin, node) {
    const snapshot = origin && moduleSnapshots.get(origin.path);
    if (!snapshot) return undefined;
    const module = checker.getSymbolAtLocation(modules.get(origin.path).source);
    const exported = checker.getExportsOfModule(module).find(symbol => symbol.name === origin.name);
    const symbol = canonicalSymbol(exported);
    if (!symbol || functionSymbols.has(symbol)) return undefined;
    if (!snapshot.values.has(origin.name)) {
      const upstream = exportedOrigin(module, origin.name);
      const original = upstream ? snapshotForOrigin(upstream, node) : capture(symbol);
      if (!original) fail(node, 'This CommonJS export needs an unsupported runtime representation.', 'unsupported_import');
      const info = { ...original, id: `s${snapshot.index}_${snapshot.values.size}`, snapshot: true, source: original };
      snapshot.values.set(origin.name, info);
      cellFor(info);
    }
    return snapshot.values.get(origin.name);
  }

  function dispatcher(signature, node, functionType) {
    if (!signature || signature.typeParameters?.length || signature.parameters.some(parameter => {
      const declaration = parameter.valueDeclaration;
      return declaration?.questionToken || declaration?.dotDotDotToken || declaration?.initializer;
    })) fail(node, 'This function value requires an unsupported call signature.', 'unsupported_closure');
    const parameters = signature.parameters.map(parameter => typeText(inferredType(node, checker.getTypeOfSymbolAtLocation(parameter, parameter.valueDeclaration || node))));
    const result = typeText(inferredType(node, checker.getReturnTypeOfSignature(signature)));
    const key = JSON.stringify([parameters, result]);
    if (!dispatchers.has(key)) dispatchers.set(key, { name: `${prefix}_invoke${dispatchers.size}`, parameters, result, signature, node,
      type: functionType || checker.getTypeAtLocation(ts.isCallExpression(node) ? node.expression : node), specialized: false, implementations: [] });
    if (substitutions.size) dispatchers.get(key).specialized = true;
    closureUsed = true;
    return dispatchers.get(key);
  }

  function lambdaInstance(node) {
    if (node.asteriskToken || node.modifiers?.some(modifier => modifier.kind === ts.SyntaxKind.AsyncKeyword)) {
      fail(node, 'Async and generator closures are not yet supported.', 'unsupported_closure');
    }
    const key = [...substitutions].map(([symbol, type]) => `${symbol.name}=${typeText(inferredType(node, type))}`).join('/');
    if (!lambdaInstances.has(node)) lambdaInstances.set(node, new Map());
    const instances = lambdaInstances.get(node);
    if (!instances.has(key)) {
      const signature = checker.getSignatureFromDeclaration(node);
      const target = dispatcher(signature, node);
      const instance = { node, bindings: new Map(substitutions), code: implementations.length + 1,
        name: `${prefix}_lambda${implementations.length}`, target,
        captures: [...lambdaCaptures.get(node)].filter(symbol => !ts.isSourceFile(captured.get(symbol).scope)) };
      instances.set(key, instance);
      implementations.push(instance);
      target.implementations.push(instance);
      for (const symbol of lambdaCaptures.get(node)) cellFor(captured.get(symbol));
      checkFunction(node);
    }
    return instances.get(key);
  }

  function moduleValue(symbol, node) {
    if (overloadGroups.has(symbol)) fail(node, 'An overloaded function currently requires a direct call.', 'unsupported_overload');
    if (genericDefinitions.has(symbol)) fail(node, 'Polymorphic function values need a concrete native signature.', 'unsupported_closure');
    if (!moduleValues.has(symbol)) {
      const definition = symbol.valueDeclaration;
      const target = dispatcher(checker.getSignatureFromDeclaration(definition), node);
      const instance = { code: implementations.length + 1, name: functionNames.get(symbol), target, module: true };
      implementations.push(instance);
      target.implementations.push(instance);
      moduleValues.set(symbol, instance);
    }
    return moduleValues.get(symbol);
  }

  function lazyExpression(node) {
    const key = [...substitutions].map(([symbol, type]) => `${symbol.name}=${typeText(inferredType(node, type))}`).join('/');
    if (!lazyExpressions.has(node)) lazyExpressions.set(node, new Map());
    if (!lazyExpressions.get(node).has(key)) {
      const references = new Set();
      function scan(expression) {
        if (ts.isTypeNode(expression)) return;
        if (reference(expression)) {
          const symbol = symbolAt(expression);
          if (symbol?.valueDeclaration && !contains(node.right, symbol.valueDeclaration) && !functionSymbols.has(symbol) && capture(symbol)) references.add(symbol);
        }
        ts.forEachChild(expression, scan);
      }
      scan(node.right);
      const target = { parameters: [], result: typeText(inferredType(node.right, checker.getTypeAtLocation(node.right))), type: checker.getTypeAtLocation(node.right) };
      const instance = { node, expression: node.right, bindings: new Map(substitutions), code: implementations.length + 1,
        name: `${prefix}_lambda${implementations.length}`, target,
        captures: [...references].filter(symbol => !ts.isSourceFile(captured.get(symbol).scope)) };
      references.forEach(symbol => cellFor(captured.get(symbol)));
      implementations.push(instance);
      lazyExpressions.get(node).set(key, instance);
    }
    return lazyExpressions.get(node).get(key);
  }

  function cellPointer(info, context = f.createIdentifier(heapName)) {
    if (ts.isSourceFile(info.scope)) return f.createPropertyAccessExpression(call('ptrRead', [context]), `g${info.id}`);
    if (emittingClosure?.captures.includes(info.symbol)) return f.createPropertyAccessExpression(f.createIdentifier(environmentName), `c${info.id}`);
    return f.createIdentifier(info.name);
  }

  function guardedHeap(node) {
    const state = importState(node);
    return state ? call(`${prefix}_import${state.index}_require`, [f.createIdentifier(heapName)]) : f.createIdentifier(heapName);
  }

  function guardedFunction(node, value) {
    const state = importState(node);
    if (!state) return value;
    guardedFunctionUsed = true;
    return call(`${prefix}_guarded_function`, [guardedHeap(node), value]);
  }

  function resolvedType(type, bindings = substitutions) {
    while (type.flags & ts.TypeFlags.TypeParameter) {
      const replacement = bindings.get(canonicalSymbol(type.getSymbol()));
      if (!replacement || replacement === type) break;
      type = replacement;
    }
    return type;
  }

  function withSubstitutions(bindings, action) {
    const previous = substitutions;
    substitutions = bindings;
    try {
      return action();
    } finally {
      substitutions = previous;
    }
  }

  function primitiveType(type) {
    type = resolvedType(type);
    if (type.flags & ts.TypeFlags.NumberLike) return 'number';
    if (type.flags & ts.TypeFlags.StringLike) return 'string';
    if (type.flags & ts.TypeFlags.BooleanLike) return 'boolean';
    if (type.isUnion()) {
      for (const [name, flags] of [['number', ts.TypeFlags.NumberLike], ['string', ts.TypeFlags.StringLike], ['boolean', ts.TypeFlags.BooleanLike]]) {
        if (type.types.every(item => resolvedType(item).flags & (boxedValues ? flags | ts.TypeFlags.Undefined : flags)) &&
            type.types.some(item => resolvedType(item).flags & flags)) return name;
      }
    }
    return undefined;
  }

  function instanceClass(type) {
    if (!classes.size || !type) return undefined;
    type = resolvedType(type);
    const definition = classes.get(canonicalSymbol(type.getSymbol()));
    return definition && !type.getConstructSignatures().length ? definition : undefined;
  }

  function instanceMember(node) {
    if (!classes.size || !ts.isPropertyAccessExpression(node)) return undefined;
    const definition = instanceClass(checker.getTypeAtLocation(node.expression));
    return definition?.members.get(node.name.text);
  }

  function classConstructor(node) {
    if (!classes.size) return undefined;
    if (ts.isIdentifier(node)) return classes.get(symbolAt(node));
    if (ts.isPropertyAccessExpression(node)) {
      return classes.get(symbolAt(node.name));
    }
  }

  function enclosingClassMember(node) {
    for (let parent = node.parent; parent; parent = parent.parent) {
      if (classMembers.has(parent)) return parent;
      if (ts.isFunctionLike(parent)) return undefined;
    }
  }

  function checkClassMemberType(node, type) {
    const nullable = item => item.flags & (ts.TypeFlags.Undefined | ts.TypeFlags.Null);
    if (nullable(type) || type.isUnion() && type.types.some(nullable)) {
      fail(node, 'Class fields and signatures currently require non-nullable types.', 'unsupported_class');
    }
  }

  function primitive(node) {
    let expression = node;
    while (ts.isParenthesizedExpression(expression)) expression = expression.expression;
    const field = instanceMember(expression);
    if (field?.field) return field.kind;
    if (substitutions.size && ts.isIdentifier(node)) {
      const symbol = symbolAt(node);
      const declared = symbol?.valueDeclaration && checker.getTypeOfSymbolAtLocation(symbol, symbol.valueDeclaration);
      if (declared?.flags & ts.TypeFlags.TypeParameter && substitutions.has(canonicalSymbol(declared.getSymbol()))) {
        return primitiveType(declared);
      }
    }
    const actual = checker.getTypeAtLocation(node);
    if (boxedValues && actual.flags & ts.TypeFlags.Never && ts.isIdentifier(node)) {
      const symbol = symbolAt(node);
      if (symbol?.valueDeclaration) return primitiveType(checker.getTypeOfSymbolAtLocation(symbol, symbol.valueDeclaration));
    }
    return primitiveType(actual);
  }

  function global(node, name) {
    if (!ts.isIdentifier(node) || node.text !== name) return false;
    const symbol = symbolAt(node);
    if (name === 'undefined' && symbol?.name === 'undefined' && !symbol.declarations?.length) return true;
    return symbol?.declarations?.some(declaration => declaration.getSourceFile().isDeclarationFile);
  }

  function inferredType(node, type) {
    type = resolvedType(type);
    const definition = instanceClass(type);
    if (definition) return pointerType(definition.name);
    const scalar = primitiveType(type);
    if (scalar) return boxedValues ? f.createTypeReferenceNode(`${prefix}_${scalar}_value`) :
      f.createKeywordTypeNode({ number: ts.SyntaxKind.NumberKeyword, string: ts.SyntaxKind.StringKeyword, boolean: ts.SyntaxKind.BooleanKeyword }[scalar]);
    if (type.flags & ts.TypeFlags.Void) return boxedValues ? f.createTypeReferenceNode(`${prefix}_dynamic_value`) : f.createKeywordTypeNode(ts.SyntaxKind.VoidKeyword);
    if (boxedValues && type.flags & ts.TypeFlags.Undefined) return f.createTypeReferenceNode(`${prefix}_undefined_value`);
    if (arrayType(type)) return f.createTypeReferenceNode(arrayDefinition(type, node).name);
    if (callable(type)) { closureUsed = true; return f.createTypeReferenceNode(boxedValues ? `${prefix}_function_value` : `${prefix}_closure`); }
    const symbol = canonicalSymbol(type.aliasSymbol || type.getSymbol());
    if (typeNames.has(symbol)) {
      const name = typeNames.get(symbol);
      nativeTypes.set(name, type);
      return f.createTypeReferenceNode(name);
    }
    fail(node, 'The inferred type needs a supported named record/interface or primitive annotation.', 'unsupported_type');
  }

  function checkType(node, inAlias = false) {
    if ([ts.SyntaxKind.NumberKeyword, ts.SyntaxKind.StringKeyword, ts.SyntaxKind.BooleanKeyword, ts.SyntaxKind.VoidKeyword].includes(node.kind)) return;
    if (instanceClass(checker.getTypeFromTypeNode(node))) return;
    if (boxedValues && (arrayType(checker.getTypeFromTypeNode(node)) || valueKind(checker.getTypeFromTypeNode(node)) === 'undefined' ||
        ts.isUnionTypeNode(node) && primitiveType(checker.getTypeFromTypeNode(node)))) {
      inferredType(node, checker.getTypeFromTypeNode(node)); return;
    }
    if (callable(checker.getTypeFromTypeNode(node))) { dispatcher(checker.getTypeFromTypeNode(node).getCallSignatures()[0], node); return; }
    if (ts.isTypeReferenceNode(node) && !node.typeArguments) {
      const symbol = symbolAt(node.typeName);
      if (substitutions.has(symbol)) { inferredType(node, substitutions.get(symbol)); return; }
      if (typeNames.has(symbol)) return;
    }
    if (ts.isLiteralTypeNode(node) && ts.isStringLiteral(node.literal)) return;
    if (ts.isTypeLiteralNode(node) && inAlias) {
      for (const member of node.members) {
        if (!ts.isPropertySignature(member) || !ts.isIdentifier(member.name) || member.questionToken || !member.type) {
          fail(member, 'Records and interfaces support required named fields.', 'unsupported_type');
        }
        checkType(member.type);
      }
      return;
    }
    if (ts.isUnionTypeNode(node) && inAlias && node.types.every(ts.isTypeLiteralNode)) {
      const tags = node.types.map(variant => variant.members.filter(member =>
        ts.isPropertySignature(member) && member.type && ts.isLiteralTypeNode(member.type) && ts.isStringLiteral(member.type.literal)));
      if (tags.some(tag => tag.length !== 1) || tags.some(tag => tag[0].name.getText() !== tags[0][0].name.getText()) ||
          new Set(tags.map(tag => tag[0].type.literal.text)).size !== tags.length) {
        fail(node, 'A union needs a common field with a unique string tag in every variant.', 'unsupported_type');
      }
      node.types.forEach(variant => checkType(variant, true));
      return;
    }
    fail(node, 'This TypeScript type has no native representation in the current adapter.', 'unsupported_type');
  }

  function specialization(call) {
    const callee = call.expression;
    const symbol = symbolAt(ts.isPropertyAccessExpression(callee) ? callee.name : callee);
    if (overloadGroups.has(symbol)) {
      if (ts.isPropertyAccessExpression(callee)) {
        let root = callee.expression;
        while (ts.isPropertyAccessExpression(root)) root = root.expression;
        if (!ts.isIdentifier(root) || !checker.getTypeAtLocation(root).getSymbol()?.declarations?.some(ts.isSourceFile)) {
          fail(callee, 'An overloaded member requires a static module namespace.', 'unsupported_overload');
        }
      }
      const name = selectedOverload(ts, checker, call, decl => {
        if (declarationSymbol(decl) !== symbol) return undefined;
        const info = overloadFiles.get(physicalPath(decl.getSourceFile().fileName));
        return overloadTargets.get(info?.signatures.get(decl.getStart()));
      }, resolvedType, fail);
      return { name };
    }
    const definition = genericDefinitions.get(symbol);
    if (!definition) return undefined;
    const signature = checker.getResolvedSignature(call);
    if (!signature) fail(call, 'Cannot resolve this generic function call.', 'unsupported_generic');
    const bindings = new Map();
    const parameterSymbols = definition.typeParameters.map(parameter => symbolAt(parameter.name));
    for (let index = 0; index < (call.typeArguments?.length || 0); index++) {
      bindings.set(parameterSymbols[index], resolvedType(checker.getTypeFromTypeNode(call.typeArguments[index])));
    }
    function infer(pattern, actual) {
      if (!pattern) return;
      actual = resolvedType(actual);
      if (ts.isTypeReferenceNode(pattern) && !pattern.typeArguments) {
        const typeSymbol = symbolAt(pattern.typeName);
        if (parameterSymbols.includes(typeSymbol) && !bindings.has(typeSymbol)) bindings.set(typeSymbol, actual);
      } else if (ts.isArrayTypeNode(pattern) && arrayType(actual)) {
        infer(pattern.elementType, checker.getTypeArguments(arrayType(actual))[0]);
      } else if (ts.isTypeReferenceNode(pattern) && pattern.typeArguments?.length === 1 && arrayType(actual)) {
        infer(pattern.typeArguments[0], checker.getTypeArguments(arrayType(actual))[0]);
      } else if (ts.isFunctionTypeNode(pattern)) {
        const signature = actual.getCallSignatures()[0];
        if (!signature) return;
        pattern.parameters.forEach((parameter, index) => {
          const value = signature.parameters[index];
          if (value) infer(parameter.type, checker.getTypeOfSymbolAtLocation(value, call));
        });
        infer(pattern.type, checker.getReturnTypeOfSignature(signature));
      }
    }
    definition.parameters.forEach((parameter, index) => {
      if (!signature.parameters[index]) fail(call, 'This generic signature requires an unsupported parameter shape.', 'unsupported_generic');
      const actual = checker.getTypeOfSymbolAtLocation(signature.parameters[index], call);
      infer(parameter.type, actual);
    });
    definition.typeParameters.forEach((parameter, index) => {
      const typeSymbol = parameterSymbols[index];
      if (!bindings.has(typeSymbol) && parameter.default) {
        const combined = new Map([...substitutions, ...bindings]);
        bindings.set(typeSymbol, resolvedType(checker.getTypeFromTypeNode(parameter.default), combined));
      }
    });
    for (const [typeSymbol, type] of bindings) {
      if (type.flags & (ts.TypeFlags.Any | ts.TypeFlags.Unknown | ts.TypeFlags.TypeParameter)) bindings.delete(typeSymbol);
    }
    const key = parameterSymbols.map(typeSymbol => {
      if (!bindings.has(typeSymbol)) return 'erased';
      const annotation = inferredType(call, bindings.get(typeSymbol));
      return typeText(annotation);
    }).join('/');
    let variants = genericVariants.get(symbol);
    if (!variants) { variants = new Map(); genericVariants.set(symbol, variants); }
    let variant = variants.get(key);
    if (!variant) {
      variant = { definition, bindings, name: `${functionNames.get(symbol)}_instance${variants.size}` };
      variants.set(key, variant);
      variantQueue.push(variant);
    }
    return variant;
  }

  function booleanCondition(node) {
    if (boxedValues && (valueKind(checker.getTypeAtLocation(node)) || arrayType(checker.getTypeAtLocation(node)))) return;
    if (primitive(node) !== 'boolean') fail(node, 'Conditions must be boolean. JavaScript truthiness is not yet supported.');
  }

  function arrayOperation(node) {
    if (!ts.isPropertyAccessExpression(node.expression)) return;
    const callee = node.expression;
    const type = arrayType(checker.getTypeAtLocation(callee.expression));
    if (!type) return;
    const definition = arrayDefinition(type, node);
    const key = `${definition.name}/${[...substitutions].map(([symbol, type]) => `${symbol.name}=${typeText(inferredType(node, type))}`).join('/')}`;
    if (!arrayOperationInstances.has(node)) arrayOperationInstances.set(node, new Map());
    const instances = arrayOperationInstances.get(node);
    if (instances.has(key)) return instances.get(key);
    const method = callee.name.text;
    if (!['map', 'filter', 'forEach', 'reduce', 'push', 'pop', 'join', 'toString'].includes(method)) {
      fail(node, `Array.${method} is not yet supported.`, 'unsupported_array');
    }
    const operation = { method, definition, name: `${prefix}_array_operation${arrayOperations.size}`, node };
    if (['join', 'toString'].includes(method)) {
      let element = definition;
      while (element.nested) element = element.nested;
      if (element.kind === 'function') fail(node, 'Function-array stringification needs function-source reflection.', 'unsupported_array');
    }
    if (['map', 'filter', 'forEach', 'reduce'].includes(method)) {
      const expected = method === 'reduce' ? [1, 2] : [1];
      if (!expected.includes(node.arguments.length)) fail(node, 'This array callback argument shape is not yet supported.', 'unsupported_array');
      const type = checker.getTypeAtLocation(node.arguments[0]);
      const signature = type.getCallSignatures()[0];
      operation.target = dispatcher(signature, node.arguments[0], type);
      if (method === 'map') operation.output = arrayDefinition(checker.getTypeAtLocation(node), node);
      if (method === 'map' && operation.output.elementName !== operation.target.result) fail(node, 'This map callback result needs an unsupported element conversion.', 'unsupported_array');
      if (method === 'reduce') operation.result = typeText(inferredType(node, checker.getTypeAtLocation(node)));
    } else if (method === 'push') {
      operation.count = node.arguments.length;
    } else if (['pop', 'toString'].includes(method) && node.arguments.length || method === 'join' && node.arguments.length > 1) {
      fail(node, 'This array method argument shape is not yet supported.', 'unsupported_array');
    }
    arrayOperations.set(operation.name, operation);
    instances.set(key, operation);
    return operation;
  }

  function discarded(node) {
    return ts.isExpressionStatement(node.parent) || (ts.isForStatement(node.parent) && node.parent.incrementor === node);
  }

  function checkConstantWrite(node) {
    if (!ts.isIdentifier(node)) return;
    const binding = checker.getSymbolAtLocation(node);
    if (binding?.declarations?.some(declaration => ts.isImportSpecifier(declaration) || ts.isImportClause(declaration))) {
      fail(node, `Cannot assign to imported binding ${node.text}.`, 'import_assignment');
    }
    const declaration = symbolAt(node)?.valueDeclaration;
    if (declaration && ts.isFunctionExpression(declaration) && declaration.name) {
      fail(node, `Cannot assign to the function's own name ${node.text}.`, 'const_assignment');
    }
    if (declaration && ts.isVariableDeclaration(declaration) && declaration.parent.flags & ts.NodeFlags.Const) {
      fail(node, `Cannot assign to constant ${node.text}.`, 'const_assignment');
    }
  }

  function checkClassValue(node, expected, inFunction) {
    if (!checker.isTypeAssignableTo(checker.getTypeAtLocation(node), expected)) {
      fail(node, 'This value does not match the declared class member type.', 'unsupported_class');
    }
    checkExpression(node, inFunction);
  }

  function checkClassArguments(args, parameters, inFunction) {
    args?.forEach((argument, index) => {
      if (ts.isSpreadElement(argument)) fail(argument, 'Class calls require individual arguments.', 'unsupported_class');
      checkClassValue(argument, checker.getTypeAtLocation(parameters[index]), inFunction);
    });
  }

  function checkExpression(node, inFunction) {
    if (node.questionDotToken) fail(node, 'Optional chaining is not yet supported.');
    if (classes.size) {
      const contextual = checker.getContextualType(node);
      if (contextual) {
        const expected = instanceClass(contextual);
        const actual = instanceClass(checker.getTypeAtLocation(node));
        if (actual !== expected && (actual || expected)) {
          fail(node, 'Class instances require the same concrete class type at this boundary.', 'unsupported_class');
        }
      }
    }
    if (node.kind === ts.SyntaxKind.ThisKeyword) {
      if (!enclosingClassMember(node)) fail(node, 'this currently requires a direct class member body or field initializer.', 'unsupported_class');
      return;
    }
    if (ts.isArrowFunction(node) || ts.isFunctionExpression(node)) { lambdaInstance(node); return; }
    if (ts.isNumericLiteral(node) || ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node) ||
        node.kind === ts.SyntaxKind.TrueKeyword || node.kind === ts.SyntaxKind.FalseKeyword) return;
    if (boxedValues && ts.isTypeOfExpression(node)) { checkExpression(node.expression, inFunction); return; }
    if (ts.isArrayLiteralExpression(node)) {
      const definition = arrayDefinition(checker.getTypeAtLocation(node), node);
      node.elements.forEach(element => {
        if (ts.isOmittedExpression(element)) return;
        if (definition.nested && ts.isArrayLiteralExpression(element)) {
          const contexts = arrayLiteralContexts.get(element) || [];
          const current = contexts.find(entry => entry.bindings.length === substitutions.size &&
            entry.bindings.every(([symbol, type]) => substitutions.get(symbol) === type));
          if (current) current.type = definition.element;
          else contexts.push({ bindings: [...substitutions], type: definition.element });
          arrayLiteralContexts.set(element, contexts);
        }
        checkExpression(element, inFunction);
      });
      return;
    }
    if (ts.isNewExpression(node)) {
      const definition = classConstructor(node.expression);
      if (definition) {
        if (node.typeArguments?.length || (node.arguments?.length || 0) !== (definition.constructorNode?.parameters.length || 0)) {
          fail(node, 'Class construction requires the declared arguments, without spreads or type arguments.', 'unsupported_class');
        }
        if (ts.isPropertyAccessExpression(node.expression)) {
          const receiver = node.expression.expression;
          if (!ts.isIdentifier(receiver) || !checker.getTypeAtLocation(receiver).getSymbol()?.declarations?.some(ts.isSourceFile)) {
            fail(node.expression, 'Constructors require a direct class name or module namespace member.', 'unsupported_class');
          }
          checkExpression(receiver, inFunction);
        }
        checkClassArguments(node.arguments, definition.constructorNode?.parameters || [], inFunction);
        return;
      }
    }
    if (boxedValues && ts.isNewExpression(node) && global(node.expression, 'Array')) {
      arrayDefinition(checker.getTypeAtLocation(node), node);
      if (node.arguments?.length !== 1 || primitive(node.arguments[0]) !== 'number') fail(node, 'Array construction currently takes a numeric length.', 'unsupported_array');
      checkExpression(node.arguments[0], inFunction); return;
    }
    if (boxedValues && ts.isElementAccessExpression(node) && arrayType(checker.getTypeAtLocation(node.expression))) {
      if (primitive(node.argumentExpression) !== 'number' && !ts.isStringLiteralLike(node.argumentExpression)) fail(node, 'Array indexes currently need numbers or literal property keys.', 'unsupported_array');
      if (ts.isStringLiteralLike(node.argumentExpression) && node.argumentExpression.text !== 'length' &&
          checker.getTypeAtLocation(node.expression).getProperty(node.argumentExpression.text)) {
        fail(node, 'Array method values and inherited properties are not yet supported.', 'unsupported_array');
      }
      checkExpression(node.expression, inFunction); checkExpression(node.argumentExpression, inFunction); return;
    }
    if (boxedValues && ts.isDeleteExpression(node) && ts.isElementAccessExpression(node.expression) && arrayType(checker.getTypeAtLocation(node.expression.expression))) {
      checkExpression(node.expression, inFunction); return;
    }
    if (ts.isIdentifier(node)) {
      if (boxedValues && global(node, 'undefined')) return;
      const symbol = symbolAt(node);
      if (classes.has(symbol)) fail(node, 'Class constructors currently require a direct new expression.', 'unsupported_class');
      if (!symbol || !symbol.declarations?.every(declaration => modules.has(physicalPath(declaration.getSourceFile().fileName)))) {
        fail(node, 'This JavaScript global value is not yet supported.');
      }
      if (captured.has(symbol)) { cellFor(captured.get(symbol)); return; }
      if (functionSymbols.has(symbol) && !(ts.isCallExpression(node.parent) && node.parent.expression === node)) moduleValue(symbol, node);
      if (inFunction && symbol.declarations.some(declaration => ts.isVariableDeclaration(declaration) &&
          ts.isVariableStatement(declaration.parent.parent) && ts.isSourceFile(declaration.parent.parent.parent))) {
        fail(node, 'Functions cannot capture module-level bindings yet.', 'unsupported_capture');
      }
      return;
    }
    if (ts.isParenthesizedExpression(node)) return checkExpression(node.expression, inFunction);
    if (ts.isTemplateExpression(node)) {
      for (const span of node.templateSpans) {
        if (!primitive(span.expression) && !(boxedValues && (arrayType(checker.getTypeAtLocation(span.expression)) ||
            ['undefined', 'dynamic'].includes(valueKind(checker.getTypeAtLocation(span.expression)))))) fail(span.expression, 'Template interpolation currently accepts primitives and arrays.');
        checkExpression(span.expression, inFunction);
        if (arrayType(checker.getTypeAtLocation(span.expression))) {
          let definition = arrayDefinition(checker.getTypeAtLocation(span.expression), span.expression);
          while (definition.nested) definition = definition.nested;
          if (definition.kind === 'function') fail(span.expression, 'Function-array stringification needs function-source reflection.', 'unsupported_array');
        }
      }
      return;
    }
    if (ts.isObjectLiteralExpression(node)) {
      for (const property of node.properties) {
        if (ts.isShorthandPropertyAssignment(property)) checkExpression(property.name, inFunction);
        else if (ts.isPropertyAssignment(property) && ts.isIdentifier(property.name)) {
          if (property.name.text === '__proto__') fail(property, 'The __proto__ initializer has JavaScript prototype semantics.', 'reference_semantics');
          checkExpression(property.initializer, inFunction);
        }
        else fail(property, 'Object spread, computed fields and methods are not yet supported.');
      }
      return;
    }
    if (ts.isPropertyAccessExpression(node)) {
      const member = instanceMember(node);
      if (member) {
        if (!member.field) fail(node, 'Instance methods currently require a direct call.', 'unsupported_class');
        return checkExpression(node.expression, inFunction);
      }
      if (classConstructor(node) || instanceClass(checker.getTypeAtLocation(node.expression))) {
        fail(node, 'This class member requires a supported field or direct call.', 'unsupported_class');
      }
      if (captured.has(symbolAt(node.name)) && ts.isSourceFile(captured.get(symbolAt(node.name)).scope)) {
        checkExpression(node.expression, inFunction); return;
      }
      if (ts.isIdentifier(node.name) && functionSymbols.has(symbolAt(node.name))) { checkExpression(node.expression, inFunction); return; }
      if (callable(checker.getTypeAtLocation(node.expression))) fail(node, 'Function properties and call/apply/bind are not yet supported.', 'unsupported_closure');
      if (arrayType(checker.getTypeAtLocation(node.expression))) {
        if (node.name.text !== 'length') fail(node, 'Array methods currently need a direct call.', 'unsupported_array');
        checkExpression(node.expression, inFunction); return;
      }
      if (primitive(node.expression) === 'string' && node.name.text === 'length') {
        if (boxedValues) { checkExpression(node.expression, inFunction); return; }
        fail(node, 'String length needs a native integer-to-number conversion that is not yet available.');
      }
      if (primitive(node.expression)) fail(node, 'This primitive property is not yet supported.');
      return checkExpression(node.expression, inFunction);
    }
    if (ts.isCallExpression(node)) {
      const callee = node.expression;
      const member = instanceMember(callee);
      if (member && !member.field) {
        if (node.typeArguments?.length || node.arguments.length !== member.node.parameters.length) {
          fail(node, 'Instance calls require the declared arguments, without spreads or type arguments.', 'unsupported_class');
        }
        checkExpression(callee.expression, inFunction);
        checkClassArguments(node.arguments, member.node.parameters, inFunction);
        return;
      }
      const array = arrayOperation(node);
      if (array) {
        checkExpression(callee.expression, inFunction);
        node.arguments.forEach(argument => checkExpression(argument, inFunction));
        return;
      }
      if (ts.isPropertyAccessExpression(callee) && global(callee.expression, 'console')) {
        if (callee.name.text !== 'log') fail(node, 'Only console.log is supported.');
        if (node.arguments.length > 1 && boxedValues && valueKind(checker.getTypeAtLocation(node.arguments[0])) === 'dynamic') fail(node, 'Multi-argument console.log with a dynamic first value needs format-string handling.');
        if (node.arguments.length > 1 && primitive(node.arguments[0]) === 'string' &&
            !(boxedValues && ts.isTypeOfExpression(node.arguments[0])) &&
            (!ts.isStringLiteralLike(node.arguments[0]) || node.arguments[0].text.includes('%'))) {
          fail(node, 'Multi-argument console.log with a format string is not yet supported.');
        }
        for (const argument of node.arguments) {
          checkExpression(argument, inFunction);
          if (!primitive(argument) && !(boxedValues && (global(argument, 'undefined') || ['undefined', 'dynamic'].includes(valueKind(checker.getTypeAtLocation(argument)))))) fail(argument, 'console.log currently accepts primitives.');
        }
        return;
      }
      if (ts.isPropertyAccessExpression(callee) && global(callee.expression, 'Math')) {
        const arity = { abs: 1, sqrt: 1, floor: 1, ceil: 1, trunc: 1 }[callee.name.text];
        if (arity === undefined && !['min', 'max'].includes(callee.name.text)) fail(node, 'This Math operation is not yet supported.');
        if (arity !== undefined && node.arguments.length !== arity) fail(node, 'This Math operation requires exactly one argument.');
        node.arguments.forEach(argument => {
          if (primitive(argument) !== 'number') fail(argument, 'Math arguments must be numbers.');
          checkExpression(argument, inFunction);
        });
        return;
      }
      if (ts.isPropertyAccessExpression(callee) && callee.name.text === 'toString' && primitive(callee.expression)) {
        if (node.arguments.length) fail(node, 'toString with arguments is not yet supported.');
        return checkExpression(callee.expression, inFunction);
      }
      const symbol = symbolAt(ts.isPropertyAccessExpression(callee) ? callee.name : callee);
      checkExpression(callee, inFunction);
      if (functionSymbols.has(symbol) && !captured.has(symbol)) specialization(node);
      else dispatcher(checker.getResolvedSignature(node), node);
      node.arguments.forEach(argument => checkExpression(argument, inFunction));
      return;
    }
    if (ts.isPrefixUnaryExpression(node) || ts.isPostfixUnaryExpression(node)) {
      const operator = node.operator;
      if (operator === ts.SyntaxKind.PlusPlusToken || operator === ts.SyntaxKind.MinusMinusToken) {
        checkConstantWrite(node.operand);
        const member = instanceMember(node.operand);
        if (member?.field && member.kind === 'number') return checkExpression(node.operand, inFunction);
        const arrayTarget = boxedValues && (ts.isElementAccessExpression(node.operand) && arrayType(checker.getTypeAtLocation(node.operand.expression)) ||
          ts.isPropertyAccessExpression(node.operand) && node.operand.name.text === 'length' && arrayType(checker.getTypeAtLocation(node.operand.expression)));
        if ((!ts.isIdentifier(node.operand) && !arrayTarget) || primitive(node.operand) !== 'number' || (!discarded(node) && !captured.has(symbolAt(node.operand)) && !arrayTarget)) {
          fail(node, 'Increment/decrement requires a numeric binding and a discarded result.');
        }
      } else if (operator === ts.SyntaxKind.ExclamationToken) booleanCondition(node.operand);
      else if (![ts.SyntaxKind.PlusToken, ts.SyntaxKind.MinusToken].includes(operator) || primitive(node.operand) !== 'number') {
        fail(node, 'This unary operation is not yet supported.');
      }
      return checkExpression(node.operand, inFunction);
    }
    if (ts.isBinaryExpression(node)) {
      const operator = node.operatorToken.kind;
      const left = primitive(node.left);
      const right = primitive(node.right);
      const assignments = [ts.SyntaxKind.EqualsToken, ts.SyntaxKind.PlusEqualsToken, ts.SyntaxKind.MinusEqualsToken,
        ts.SyntaxKind.AsteriskEqualsToken, ts.SyntaxKind.SlashEqualsToken, ts.SyntaxKind.PercentEqualsToken];
      if (assignments.includes(operator)) {
        checkConstantWrite(node.left);
        const member = instanceMember(node.left);
        if (member?.field) {
          if (operator !== ts.SyntaxKind.EqualsToken && (member.kind !== 'number' || right !== 'number')) {
            fail(node, 'Class field compound assignment currently accepts numbers.', 'unsupported_class');
          }
          checkExpression(node.left, inFunction);
          checkClassValue(node.right, checker.getTypeAtLocation(member.node), inFunction);
          return;
        }
        const arrayTarget = boxedValues && (ts.isElementAccessExpression(node.left) && arrayType(checker.getTypeAtLocation(node.left.expression)) ||
          ts.isPropertyAccessExpression(node.left) && node.left.name.text === 'length' && arrayType(checker.getTypeAtLocation(node.left.expression)));
        if (!ts.isIdentifier(node.left) && !arrayTarget) fail(node.left, 'Object mutation requires shared-reference runtime support.', 'reference_semantics');
        if (!discarded(node) && !captured.has(symbolAt(node.left)) && !arrayTarget) fail(node, 'Assignment expressions must have a discarded result.');
        if (operator !== ts.SyntaxKind.EqualsToken && (left !== 'number' || right !== 'number')) fail(node, 'Compound assignment currently accepts numbers.');
      } else if ([ts.SyntaxKind.AmpersandAmpersandToken, ts.SyntaxKind.BarBarToken].includes(operator)) {
        booleanCondition(node.left); booleanCondition(node.right);
        if (boxedValues) {
          if (enclosingClassMember(node)) {
            function checkDeferred(expression) {
              if (expression.kind === ts.SyntaxKind.ThisKeyword) fail(expression, 'Use a local alias to reference this in a short-circuit operand.', 'unsupported_class');
              ts.forEachChild(expression, checkDeferred);
            }
            checkDeferred(node.right);
          }
          const leftType = typeText(inferredType(node.left, checker.getTypeAtLocation(node.left)));
          const rightType = typeText(inferredType(node.right, checker.getTypeAtLocation(node.right)));
          if (leftType !== rightType) fail(node, 'Logical values currently need matching native types.', 'unsupported_type');
          lazyExpression(node);
        }
      } else if ([ts.SyntaxKind.EqualsEqualsToken, ts.SyntaxKind.EqualsEqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsToken,
        ts.SyntaxKind.ExclamationEqualsEqualsToken, ts.SyntaxKind.LessThanToken, ts.SyntaxKind.LessThanEqualsToken,
        ts.SyntaxKind.GreaterThanToken, ts.SyntaxKind.GreaterThanEqualsToken].includes(operator)) {
        const functions = callable(checker.getTypeAtLocation(node.left)) && callable(checker.getTypeAtLocation(node.right));
        const leftClass = instanceClass(checker.getTypeAtLocation(node.left));
        const rightClass = instanceClass(checker.getTypeAtLocation(node.right));
        if (leftClass || rightClass) {
          if (!leftClass || !rightClass || ![ts.SyntaxKind.EqualsEqualsToken, ts.SyntaxKind.EqualsEqualsEqualsToken,
            ts.SyntaxKind.ExclamationEqualsToken, ts.SyntaxKind.ExclamationEqualsEqualsToken].includes(operator)) {
            fail(node, 'Class identity comparison requires two class instances.', 'unsupported_class');
          }
          checkExpression(node.left, inFunction); checkExpression(node.right, inFunction);
          return;
        }
        const arrays = boxedValues && arrayType(checker.getTypeAtLocation(node.left)) && arrayType(checker.getTypeAtLocation(node.right));
        const undefinedValue = boxedValues && (['undefined', 'dynamic'].includes(valueKind(checker.getTypeAtLocation(node.left))) ||
          ['undefined', 'dynamic'].includes(valueKind(checker.getTypeAtLocation(node.right))));
        if ((!left || left !== right) && !functions && !arrays && !undefinedValue) fail(node, 'Comparison currently requires matching primitives or array/function identity.', 'reference_semantics');
        const ordered = [ts.SyntaxKind.LessThanToken, ts.SyntaxKind.LessThanEqualsToken,
          ts.SyntaxKind.GreaterThanToken, ts.SyntaxKind.GreaterThanEqualsToken].includes(operator);
        if (ordered && left !== 'number') fail(node, 'Ordering currently supports numbers.');
      } else if (operator === ts.SyntaxKind.PlusToken && (left === 'string' || right === 'string')) {
        if ((!left && !(boxedValues && ['undefined', 'dynamic'].includes(valueKind(checker.getTypeAtLocation(node.left))))) ||
            (!right && !(boxedValues && ['undefined', 'dynamic'].includes(valueKind(checker.getTypeAtLocation(node.right)))))) fail(node, 'String concatenation currently accepts primitives.');
      } else if (![ts.SyntaxKind.PlusToken, ts.SyntaxKind.MinusToken, ts.SyntaxKind.AsteriskToken,
        ts.SyntaxKind.SlashToken, ts.SyntaxKind.PercentToken].includes(operator) || left !== 'number' || right !== 'number') {
        fail(node, 'This binary operation is not yet supported.');
      }
      checkExpression(node.left, inFunction); checkExpression(node.right, inFunction);
      return;
    }
    fail(node, `${ts.SyntaxKind[node.kind]} is not yet supported.`);
  }

  function checkBindings(list, inFunction) {
    if (!(list.flags & (ts.NodeFlags.Const | ts.NodeFlags.Let)) || list.declarations.length !== 1) {
      fail(list, 'Use one const/let binding per declaration.');
    }
    for (const declaration of list.declarations) {
      if (!ts.isIdentifier(declaration.name)) fail(declaration, 'Bindings require a simple name.');
      if (!declaration.initializer && list.flags & ts.NodeFlags.Const) fail(declaration, 'Constant bindings require an initializer.');
      if (declaration.type) checkType(declaration.type);
      else inferredType(declaration.name, checker.getTypeAtLocation(declaration.name));
      if (declaration.initializer) checkExpression(declaration.initializer, inFunction);
      else if (!valueKind(checker.getTypeAtLocation(declaration.name)) && !arrayType(checker.getTypeAtLocation(declaration.name))) {
        fail(declaration, 'This uninitialized binding needs a supported undefined representation.', 'unsupported_type');
      }
    }
  }

  function checkStatement(node, inFunction) {
    if (ts.isFunctionDeclaration(node)) { lambdaInstance(node); return; }
    if (ts.isBlock(node)) return node.statements.forEach(statement => checkStatement(statement, inFunction));
    if (ts.isVariableStatement(node)) return checkBindings(node.declarationList, inFunction);
    if (ts.isExpressionStatement(node)) return checkExpression(node.expression, inFunction);
    if (ts.isReturnStatement(node)) {
      const member = enclosingClassMember(node);
      if (member && ts.isConstructorDeclaration(member) && node.expression) {
        fail(node, 'Constructors currently return their allocated instance.', 'unsupported_class');
      }
      if (member && ts.isMethodDeclaration(member)) {
        const expected = checker.getReturnTypeOfSignature(checker.getSignatureFromDeclaration(member));
        if (node.expression) checkClassValue(node.expression, expected, inFunction);
        else if (!(expected.flags & ts.TypeFlags.Void)) fail(node, 'This method must return its declared value.', 'unsupported_class');
        return;
      }
      if (node.expression) checkExpression(node.expression, inFunction);
      return;
    }
    if (ts.isIfStatement(node)) {
      booleanCondition(node.expression); checkExpression(node.expression, inFunction);
      checkStatement(node.thenStatement, inFunction);
      if (node.elseStatement) checkStatement(node.elseStatement, inFunction);
      return;
    }
    if (ts.isWhileStatement(node)) {
      booleanCondition(node.expression); checkExpression(node.expression, inFunction);
      return checkStatement(node.statement, inFunction);
    }
    if (ts.isForStatement(node)) {
      if (node.initializer) {
        if (ts.isVariableDeclarationList(node.initializer)) checkBindings(node.initializer, inFunction);
        else checkExpression(node.initializer, inFunction);
      }
      if (node.condition) { booleanCondition(node.condition); checkExpression(node.condition, inFunction); }
      if (node.incrementor) checkExpression(node.incrementor, inFunction);
      return checkStatement(node.statement, inFunction);
    }
    if (boxedValues && ts.isForOfStatement(node)) {
      if (node.awaitModifier || !ts.isVariableDeclarationList(node.initializer) || node.initializer.declarations.length !== 1 ||
          !(node.initializer.flags & (ts.NodeFlags.Const | ts.NodeFlags.Let)) ||
          !ts.isIdentifier(node.initializer.declarations[0].name)) fail(node, 'for-of currently needs a single const/let array binding.', 'unsupported_array');
      arrayDefinition(checker.getTypeAtLocation(node.expression), node);
      checkExpression(node.expression, inFunction);
      return checkStatement(node.statement, inFunction);
    }
    if ((ts.isBreakStatement(node) || ts.isContinueStatement(node)) && !node.label || ts.isEmptyStatement(node)) return;
    fail(node, `${ts.SyntaxKind[node.kind]} is not yet supported.`);
  }

  function checkFunction(statement) {
    if (!statement.body || statement.asteriskToken || statement.modifiers?.some(modifier => modifier.kind === ts.SyntaxKind.AsyncKeyword)) fail(statement, 'Async and generator closures are not yet supported.', 'unsupported_closure');
    for (const parameter of statement.parameters) {
      if (!ts.isIdentifier(parameter.name) || parameter.name.text === 'this' || parameter.initializer || parameter.questionToken || parameter.dotDotDotToken) fail(parameter, 'Closure parameters require simple bindings without this/optional/default/rest parameters.', 'unsupported_closure');
      if (parameter.type) checkType(parameter.type);
      else inferredType(parameter, checker.getTypeAtLocation(parameter));
    }
    if (statement.type) checkType(statement.type);
    else inferredType(statement, checker.getReturnTypeOfSignature(checker.getSignatureFromDeclaration(statement)));
    if (ts.isBlock(statement.body)) checkStatement(statement.body, true);
    else checkExpression(statement.body, true);
  }

  function returnsClassMethodValue(statement) {
    if (ts.isReturnStatement(statement)) return !!statement.expression;
    if (ts.isBlock(statement)) return statement.statements.some(returnsClassMethodValue);
    return ts.isIfStatement(statement) && statement.elseStatement &&
      returnsClassMethodValue(statement.thenStatement) && returnsClassMethodValue(statement.elseStatement);
  }

  for (const definition of classes.values()) {
    for (const field of definition.fields) {
      const type = checker.getTypeAtLocation(field.node);
      checkClassMemberType(field.node, type);
      field.kind = primitiveType(type);
      if (!field.kind) fail(field.node, 'Class fields require number, string or boolean storage.', 'unsupported_class');
    }
  }

  for (const [filename, { source }] of modules) {
    for (const statement of source.statements) {
      if (ts.isEmptyStatement(statement)) continue;
      if (ts.isFunctionDeclaration(statement) && overloadGroups.has(declarationSymbol(statement))) continue;
      if (ts.isImportDeclaration(statement) || ts.isExportDeclaration(statement)) {
        if (statement.attributes) fail(statement, 'Import/export attributes are not yet supported.', 'unsupported_import');
      } else if (ts.isExportAssignment(statement)) {
        if (statement.isExportEquals) fail(statement, 'CommonJS export assignment is not yet supported.', 'unsupported_export');
        if (ts.isIdentifier(statement.expression) && erasedAlias(checker.getSymbolAtLocation(statement.expression))) fail(statement.expression, 'Type-only value has no runtime default export.', 'type_only_value');
        if (!genericDefinitions.has(declarationSymbol(statement))) checkExpression(statement.expression, false);
      } else if (ts.isFunctionDeclaration(statement)) {
        if ((!statement.name && !statement.modifiers?.some(modifier => modifier.kind === ts.SyntaxKind.DefaultKeyword)) ||
            !statement.body || statement.asteriskToken ||
            statement.modifiers?.some(modifier => ![ts.SyntaxKind.ExportKeyword, ts.SyntaxKind.DefaultKeyword].includes(modifier.kind))) {
          fail(statement, 'Only ordinary function implementations are supported.');
        }
        for (const parameter of statement.parameters) {
          if (!ts.isIdentifier(parameter.name) || !parameter.type || parameter.questionToken || parameter.dotDotDotToken || parameter.initializer) {
            fail(parameter, 'Parameters require an explicit type, without optional/default/rest parameters.');
          }
        }
        if (!statement.typeParameters) checkFunction(statement);
      } else if (ts.isClassDeclaration(statement)) {
        const definition = classes.get(declarationSymbol(statement));
        for (const field of definition.fields) {
          if (field.node.initializer) checkClassValue(field.node.initializer, checker.getTypeAtLocation(field.node), true);
        }
        if (definition.constructorNode) {
          const constructor = definition.constructorNode;
          for (const parameter of constructor.parameters) {
            if (!ts.isIdentifier(parameter.name) || parameter.name.text === 'this' || !parameter.type || parameter.modifiers?.length ||
              parameter.initializer || parameter.questionToken || parameter.dotDotDotToken) {
              fail(parameter, 'Constructor parameters require simple required typed bindings.', 'unsupported_class');
            }
            checkType(parameter.type);
            checkClassMemberType(parameter, checker.getTypeAtLocation(parameter));
          }
          checkStatement(constructor.body, true);
        }
        for (const { node, field } of definition.members.values()) {
          if (field) continue;
          for (const parameter of node.parameters) checkClassMemberType(parameter, checker.getTypeAtLocation(parameter));
          const result = checker.getReturnTypeOfSignature(checker.getSignatureFromDeclaration(node));
          checkClassMemberType(node.type || node, result);
          checkFunction(node);
          if (!(result.flags & ts.TypeFlags.Void) && !returnsClassMethodValue(node.body)) {
            fail(node, 'This method must return its declared value on each path.', 'unsupported_class');
          }
        }
      } else if (ts.isTypeAliasDeclaration(statement)) {
        if (statement.typeParameters || !(boxedValues && valueKind(checker.getTypeFromTypeNode(statement.type))) && !instanceClass(checker.getTypeFromTypeNode(statement.type)) && !arrayType(checker.getTypeFromTypeNode(statement.type)) && !callable(checker.getTypeFromTypeNode(statement.type)) &&
            ![ts.SyntaxKind.TypeLiteral, ts.SyntaxKind.UnionType].includes(statement.type.kind)) fail(statement, 'Type aliases currently describe records, tagged unions and functions.', 'unsupported_type');
        checkType(statement.type, true);
      } else if (ts.isInterfaceDeclaration(statement)) {
        if (statement.typeParameters || statement.heritageClauses) fail(statement, 'Generic/inherited interfaces are not yet supported.', 'unsupported_type');
        for (const member of statement.members) {
          if (!ts.isPropertySignature(member) || !ts.isIdentifier(member.name) || member.questionToken || !member.type) fail(member, 'Interfaces currently support required fields.', 'unsupported_type');
          checkType(member.type);
        }
      } else {
        if (ts.isVariableStatement(statement) && statement.modifiers?.some(modifier => modifier.kind !== ts.SyntaxKind.ExportKeyword)) fail(statement, 'This module binding modifier is not supported.', 'unsupported_module_state');
        checkStatement(statement, false);
      }
    }
  }
  for (let index = 0; index < variantQueue.length; index++) {
    const variant = variantQueue[index];
    withSubstitutions(variant.bindings, () => checkFunction(variant.definition));
  }
  if (captured.size) closureUsed = true;

  function globalBindings() {
    const moduleBindings = [...captured.values()].filter(info => ts.isSourceFile(info.scope));
    const snapshots = [...moduleSnapshots.values()].flatMap(snapshot => [...snapshot.values.values()]);
    return [...moduleBindings, ...snapshots];
  }

  let root = path.dirname(entry);
  while ([...modules.keys()].some(filename => path.relative(root, filename).startsWith(`..${path.sep}`))) root = path.dirname(root);
  const outputPath = filename => path.relative(root, filename).replace(/\.ts$/, '.xts');
  const files = new Map();
  const sources = [];
  const helpers = new Set();
  let needsStd = false;
  let generated = '';

  for (const [filename, { source }] of modules) {
    const stdCall = (name, args) => {
      needsStd = true;
      return f.createCallExpression(f.createPropertyAccessExpression(f.createIdentifier(stdName), name), undefined, args);
    };
    const helperCall = (name, args) => {
      helpers.add(name);
      return f.createCallExpression(f.createIdentifier(`${prefix}_${name}`), undefined, args);
    };
    const number = value => f.createNumericLiteral(value);
    const binary = (left, operator, right) => f.createBinaryExpression(left, operator, right);
    const scalarCall = (kind, operation, args) => call(`${prefix}_${kind}_${operation}`, args);
    const box = (kind, value) => scalarCall(kind, 'box', [value]);
    const scalarKind = node => primitive(node) || valueKind(checker.getTypeAtLocation(node)) ||
      (arrayType(checker.getTypeAtLocation(node)) && arrayDefinition(checker.getTypeAtLocation(node), node).name.slice(prefix.length + 1));
    const compoundOperations = new Map([
      [ts.SyntaxKind.PlusEqualsToken, 'add'], [ts.SyntaxKind.MinusEqualsToken, 'subtract'],
      [ts.SyntaxKind.AsteriskEqualsToken, 'multiply'], [ts.SyntaxKind.SlashEqualsToken, 'divide'],
      [ts.SyntaxKind.PercentEqualsToken, 'remainder'],
    ]);
    let expectedValue;
    let visit;

    function tagField(property) {
      return property && ts.isPropertySignature(property) && ts.isTypeLiteralNode(property.parent) && ts.isUnionTypeNode(property.parent.parent) &&
        property.type && ts.isLiteralTypeNode(property.type) && ts.isStringLiteral(property.type.literal);
    }

    function missingReturn(node) {
      if (!boxedValues) return;
      const type = resolvedType(checker.getReturnTypeOfSignature(checker.getSignatureFromDeclaration(node)));
      if (type.flags & ts.TypeFlags.Void) return f.createReturnStatement(scalarCall('dynamic', 'undefined'));
      if (type.flags & ts.TypeFlags.Undefined || type.isUnion() && type.types.some(item => item.flags & ts.TypeFlags.Undefined)) {
        const array = arrayType(type) && arrayDefinition(type, node);
        return f.createReturnStatement(call(array ? `${array.name}_undefined` : `${prefix}_${valueKind(type) || primitiveType(type)}_undefined`));
      }
    }

    function visitValue(node, type) {
      const previous = expectedValue;
      expectedValue = type;
      try { return ts.visitNode(node, visit); }
      finally { expectedValue = previous; }
    }

    function undefinedValue(declaration) {
      const type = checker.getTypeAtLocation(declaration.name);
      const array = arrayType(type) && arrayDefinition(type, declaration);
      return call(array ? `${array.name}_undefined` : `${prefix}_${valueKind(type)}_undefined`);
    }

    function initialValue(declaration) {
      return declaration.initializer ? ts.visitNode(declaration.initializer, visit) : undefinedValue(declaration);
    }

    function tagMember(node) {
      if (!ts.isPropertyAccessExpression(node)) return false;
      const type = checker.getTypeAtLocation(node.expression);
      const variants = type.isUnion() ? type.types : [type];
      return variants.every(variant => {
        const symbol = variant.getProperty(node.name.text);
        return tagField(symbol?.valueDeclaration);
      });
    }

    function nativeCondition(node) {
      if (!boxedValues) return ts.visitNode(node, visit);
      if (ts.isParenthesizedExpression(node)) return f.createParenthesizedExpression(nativeCondition(node.expression));
      if (ts.isBinaryExpression(node)) {
        const op = node.operatorToken.kind;
        if ([ts.SyntaxKind.AmpersandAmpersandToken, ts.SyntaxKind.BarBarToken].includes(op)) return binary(nativeCondition(node.left), op, nativeCondition(node.right));
        if ([ts.SyntaxKind.EqualsEqualsToken, ts.SyntaxKind.EqualsEqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsToken, ts.SyntaxKind.ExclamationEqualsEqualsToken].includes(op) &&
            tagMember(node.left) && ts.isStringLiteral(node.right)) {
          return binary(f.updatePropertyAccessExpression(node.left, ts.visitNode(node.left.expression, visit), node.left.name), op, f.createStringLiteral(node.right.text));
        }
      }
      const type = checker.getTypeAtLocation(node);
      const array = arrayType(type) && arrayDefinition(type, node);
      return call(array ? `${array.name}_truth` : `${prefix}_${scalarKind(node)}_truth`, [ts.visitNode(node, visit)]);
    }

    function indexKey(node) {
      if (ts.isStringLiteralLike(node)) {
        const index = Number(node.text);
        const numeric = Number.isInteger(index) && index >= 0 && index <= 4294967294 && String(index) === node.text;
        return f.createObjectLiteralExpression([
          f.createPropertyAssignment('numeric', numeric ? f.createTrue() : f.createFalse()),
          f.createPropertyAssignment('index', number(numeric ? index : 0)),
          f.createPropertyAssignment('property', f.createStringLiteral(numeric ? '' : node.text)),
        ]);
      }
      return call(`${prefix}_array_key_number`, [ts.visitNode(node, visit)]);
    }

    function scalarBinary(operator, left, right, leftKind, rightKind) {
      if ([ts.SyntaxKind.EqualsEqualsToken, ts.SyntaxKind.EqualsEqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsToken, ts.SyntaxKind.ExclamationEqualsEqualsToken].includes(operator)) {
        let comparison;
        if ([ts.SyntaxKind.EqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsToken].includes(operator) && (leftKind === 'dynamic' || rightKind === 'dynamic')) {
          const convert = (value, kind) => kind === 'dynamic' ? value : call(`${prefix}_dynamic_from_${kind}`, [value]);
          comparison = call(`${prefix}_dynamic_loose_equal`, [convert(left, leftKind), convert(right, rightKind), f.createIdentifier(heapName)]);
        } else if (leftKind === 'undefined' && rightKind === 'undefined') comparison = scalarCall('undefined', 'equal', [left, right]);
        else if (leftKind === 'undefined' || rightKind === 'undefined') comparison = call(`${prefix}_${leftKind}_equal_${rightKind}`, [left, right]);
        else if ((leftKind === 'dynamic' || rightKind === 'dynamic') && leftKind !== rightKind) comparison = call(`${prefix}_${leftKind}_equal_${rightKind}`, [left, right]);
        else comparison = scalarCall(leftKind, 'equal', [left, right]);
        if ([ts.SyntaxKind.ExclamationEqualsToken, ts.SyntaxKind.ExclamationEqualsEqualsToken].includes(operator)) comparison = f.createPrefixUnaryExpression(ts.SyntaxKind.ExclamationToken, comparison);
        return box('boolean', comparison);
      }
      if (operator === ts.SyntaxKind.PlusToken && (leftKind === 'string' || rightKind === 'string')) return call(`${prefix}_add_${leftKind}_${rightKind}`,
        [left, right, ...(leftKind === 'dynamic' || rightKind === 'dynamic' ? [f.createIdentifier(heapName)] : [])]);
      const arithmetic = {
        [ts.SyntaxKind.PlusToken]: 'add', [ts.SyntaxKind.MinusToken]: 'subtract', [ts.SyntaxKind.AsteriskToken]: 'multiply',
        [ts.SyntaxKind.SlashToken]: 'divide', [ts.SyntaxKind.PercentToken]: 'remainder',
      };
      if (arithmetic[operator]) return scalarCall('number', arithmetic[operator], [left, right]);
      const comparisons = {
        [ts.SyntaxKind.LessThanToken]: 'less', [ts.SyntaxKind.LessThanEqualsToken]: 'less_equal',
        [ts.SyntaxKind.GreaterThanToken]: 'greater', [ts.SyntaxKind.GreaterThanEqualsToken]: 'greater_equal',
      };
      if (comparisons[operator]) return box('boolean', scalarCall('number', comparisons[operator], [left, right]));
    }

    const transformed = ts.transform(source, [context => {
      function emitClass(node) {
        const definition = classes.get(declarationSymbol(node));
        const ctor = definition.constructorNode;
        const receiver = f.createIdentifier(receiverName);
        const heap = f.createIdentifier(heapName);
        const parameter = (name, type) => f.createParameterDeclaration(undefined, undefined, name, undefined, type);
        const heapParameter = parameter(heapName, pointerType(`${prefix}_heap`));
        const ctorParameters = ctor ? ts.visitNodes(ctor.parameters, visit) : [];
        const initializers = definition.fields.filter(field => field.node.initializer).map(field => {
          field.write = true;
          return f.createExpressionStatement(call(`${field.name}_set`, [receiver,
            visitValue(field.node.initializer, checker.getTypeAtLocation(field.node))]));
        });
        function emitMember(member, name) {
          const constructor = ts.isConstructorDeclaration(member);
          const type = constructor ? f.createTypeReferenceNode(`${prefix}_dynamic_value`) :
            member.type ? ts.visitNode(member.type, visit) : inferredType(member, checker.getReturnTypeOfSignature(checker.getSignatureFromDeclaration(member)));
          const body = ts.visitNode(member.body, visit);
          const missing = constructor ? f.createReturnStatement(scalarCall('dynamic', 'undefined')) : missingReturn(member);
          return f.createFunctionDeclaration(undefined, undefined, name, undefined,
            [parameter(receiverName, pointerType(definition.name)), ...ts.visitNodes(member.parameters, visit), heapParameter],
            type, unsafeBlock([...body.statements, ...(missing ? [missing] : [])]));
        }
        const allocate = f.createVariableStatement(undefined, f.createVariableDeclarationList([
          f.createVariableDeclaration(receiver, undefined, undefined, call(`${definition.name}_allocate`, [heap])),
        ], ts.NodeFlags.Const));
        const constructorName = `${definition.name}_constructor`;
        const invoke = ctor ? [f.createExpressionStatement(call(constructorName, [receiver,
          ...ctor.parameters.map(parameter => f.createIdentifier(parameter.name.text)), heap]))] : [];
        const factory = f.createFunctionDeclaration(undefined, undefined, `${definition.name}_new`, undefined,
          [heapParameter, ...ctorParameters], pointerType(definition.name),
          unsafeBlock([allocate, ...initializers, ...invoke, f.createReturnStatement(receiver)]));
        return [factory, ...(ctor ? [emitMember(ctor, constructorName)] : []),
          ...[...definition.members.values()].filter(member => !member.field).map(member => emitMember(member.node, member.name)),
          f.createExpressionStatement(call(`${definition.name}_initialize`, [heap]))];
      }

      function initializeScope(scope) {
        const statements = [];
        for (const parameter of parameterScopes.get(scope) || []) {
          if (captured.has(parameter.symbol)) continue;
          statements.push(f.createVariableStatement(undefined, f.createVariableDeclarationList([
            f.createVariableDeclaration(parameter.name, undefined,
              inferredType(parameter.declaration, checker.getTypeAtLocation(parameter.declaration)), f.createIdentifier(parameter.declaration.name.text)),
          ], ts.NodeFlags.Let)));
        }
        for (const info of scopeCells.get(scope) || []) {
          if (ts.isSourceFile(scope)) continue;
          const cell = cellFor(info);
          statements.push(f.createVariableStatement(undefined, f.createVariableDeclarationList([
            f.createVariableDeclaration(info.name, undefined, pointerType(cell.name), call(`${cell.name}_allocate`, [f.createIdentifier(heapName)])),
          ], ts.NodeFlags.Let)));
          if (ts.isParameter(info.declaration)) statements.push(f.createExpressionStatement(call(`${cell.name}_initialize`, [
            cellPointer(info), f.createIdentifier(info.declaration.name.text),
          ])));
          if (ts.isFunctionExpression(info.declaration)) statements.push(f.createExpressionStatement(call(`${cell.name}_initialize`, [
            cellPointer(info), boxedValues ? box('function', f.createIdentifier(selfName)) : f.createIdentifier(selfName),
          ])));
        }
        if (ts.isBlock(scope)) {
          for (const declaration of scope.statements.filter(ts.isFunctionDeclaration)) {
            const value = createLambda(lambdaInstance(declaration));
            const info = captured.get(declarationSymbol(declaration));
            if (info) statements.push(f.createExpressionStatement(call(`${cellFor(info).name}_initialize`, [cellPointer(info), value])));
            else statements.push(f.createVariableStatement(undefined, f.createVariableDeclarationList([
              f.createVariableDeclaration(declaration.name, undefined, f.createTypeReferenceNode(`${prefix}_closure`), value),
            ], ts.NodeFlags.Let)));
          }
        }
        return statements;
      }

      function createLambda(instance) {
        const pointers = instance.captures.map(symbol => cellPointer(captured.get(symbol)));
        const value = call(`${instance.name}_create`, [...pointers, f.createIdentifier(heapName)]);
        return boxedValues ? box('function', value) : value;
      }

      function emitLambda(instance) {
        if (instance.emitted) return;
        instance.emitted = true;
        const previous = emittingClosure;
        emittingClosure = instance;
        withSubstitutions(instance.bindings, () => {
          const node = instance.node;
          const parameters = (instance.expression ? [] : node.parameters).map(parameter => f.updateParameterDeclaration(parameter, undefined, undefined,
            parameter.name, undefined, parameter.type ? ts.visitNode(parameter.type, visit) : inferredType(parameter, checker.getTypeAtLocation(parameter)), undefined));
          const statements = [];
          if (instance.captures.length) statements.push(f.createVariableStatement(undefined, f.createVariableDeclarationList([
            f.createVariableDeclaration(environmentName, undefined, undefined, call('ptrRead', [f.createAsExpression(
              f.createPropertyAccessExpression(f.createIdentifier(selfName), 'environment'), pointerType(`${instance.name}_environment`)),
            ])),
          ], ts.NodeFlags.Const)));
          const body = instance.expression || node.body;
          if (ts.isBlock(body)) statements.push(...ts.visitNode(body, visit).statements);
          else {
            const value = ts.visitNode(body, visit);
            const consoleCall = ts.isCallExpression(body) && ts.isPropertyAccessExpression(body.expression) && global(body.expression.expression, 'console');
            statements.push(...initializeScope(body), !boxedValues && checker.getTypeAtLocation(body).flags & ts.TypeFlags.Void || consoleCall ?
              f.createExpressionStatement(value) : f.createReturnStatement(value));
          }
          const missing = !instance.expression && missingReturn(node);
          if (missing) statements.push(missing);
          lifted.push(f.createFunctionDeclaration(undefined, undefined, instance.name, undefined, [
            f.createParameterDeclaration(undefined, undefined, selfName, undefined, f.createTypeReferenceNode(`${prefix}_closure`)),
            ...parameters,
            f.createParameterDeclaration(undefined, undefined, heapName, undefined, pointerType(`${prefix}_heap`)),
          ], instance.expression ? inferredType(node, checker.getTypeAtLocation(instance.expression)) :
            node.type ? ts.visitNode(node.type, visit) : inferredType(node, checker.getReturnTypeOfSignature(checker.getSignatureFromDeclaration(node))), unsafeBlock(statements)));
        });
        emittingClosure = previous;
      }

      function advanceLoop(loop) {
        const declaration = loop.initializer && ts.isVariableDeclarationList(loop.initializer) ? loop.initializer.declarations[0] : undefined;
        const info = declaration && captured.get(symbolAt(declaration.name));
        const statements = [];
        if (info) statements.push(f.createExpressionStatement(binary(cellPointer(info), ts.SyntaxKind.EqualsToken,
          call(`${cellFor(info).name}_clone`, [cellPointer(info), f.createIdentifier(heapName)]))));
        if (loop.incrementor) statements.push(f.createExpressionStatement(ts.visitNode(loop.incrementor, visit)));
        return statements;
      }

      visit = function(node) {
        if (ts.isClassDeclaration(node)) return emitClass(node);
        if (node.kind === ts.SyntaxKind.ThisKeyword) return f.createIdentifier(receiverName);
        if (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) {
          if (commonJsModule(source)) {
            const dependency = modules.get(filename).runtimeDependencies?.find(dependency => dependency.statement === node);
            if (dependency) {
              const initialize = f.createExpressionStatement(call(moduleInitializers.get(dependency.path), closureUsed ? [f.createIdentifier(heapName)] : []));
              const state = importStates.get(JSON.stringify([filename, node.pos]));
              return state ? [initialize, f.createExpressionStatement(call(`${prefix}_import${state.index}_initialize`, [f.createIdentifier(heapName)]))] : initialize;
            }
          }
          return undefined;
        }
        if (ts.isExportAssignment(node)) {
          if (genericDefinitions.has(declarationSymbol(node))) return undefined;
          const info = captured.get(declarationSymbol(node));
          return f.createExpressionStatement(call(`${cellFor(info).name}_initialize`, [cellPointer(info), ts.visitNode(node.expression, visit)]));
        }
        if (ts.isLiteralTypeNode(node) && ts.isStringLiteral(node.literal) && tagField(node.parent)) return f.createLiteralTypeNode(f.createStringLiteral(node.literal.text));
        if (boxedValues && ts.isTypeNode(node)) {
          const type = checker.getTypeFromTypeNode(node);
          if (instanceClass(type) || valueKind(type) || arrayType(type)) return inferredType(node, type);
        }
        if (boxedValues && ts.isIfStatement(node)) return f.updateIfStatement(node, nativeCondition(node.expression),
          ts.visitNode(node.thenStatement, visit), ts.visitNode(node.elseStatement, visit));
        if (boxedValues && ts.isWhileStatement(node)) return f.updateWhileStatement(node, nativeCondition(node.expression), ts.visitNode(node.statement, visit));
        if (boxedValues && ts.isPropertyAssignment(node) && ts.isIdentifier(node.name)) {
          const contextual = checker.getContextualType(node.parent);
          const field = contextual?.getProperty(node.name.text);
          if (field?.declarations?.some(tagField) && ts.isStringLiteral(node.initializer)) {
            return f.updatePropertyAssignment(node, node.name, f.createStringLiteral(node.initializer.text));
          }
          return f.updatePropertyAssignment(node, node.name, ts.visitNode(node.initializer, visit));
        }
        if (boxedValues && ts.isTypeOfExpression(node)) {
          const type = checker.getTypeAtLocation(node.expression);
          const definition = instanceClass(type);
          if (definition) {
            definition.typeofUsed = true;
            return call(`${definition.name}_typeof`, [ts.visitNode(node.expression, visit)]);
          }
          const array = arrayType(type) && arrayDefinition(type, node);
          return box('string', call(array ? `${array.name}_typeof` : `${prefix}_${scalarKind(node.expression)}_typeof`, [ts.visitNode(node.expression, visit)]));
        }
        if (boxedValues && ts.isArrayLiteralExpression(node)) {
          const definition = arrayDefinition(checker.getTypeAtLocation(node), node);
          const key = `${definition.name}/${node.elements.map(element => ts.isOmittedExpression(element) ? '0' : '1').join('')}`;
          if (!arrayLiterals.has(key)) arrayLiterals.set(key, { name: `${prefix}_array_literal${arrayLiterals.size}`, definition,
            present: node.elements.map(element => !ts.isOmittedExpression(element)) });
          return call(arrayLiterals.get(key).name, [...node.elements.filter(element => !ts.isOmittedExpression(element)).map(element => visitValue(element, definition.element)), f.createIdentifier(heapName)]);
        }
        if (boxedValues && ts.isNewExpression(node)) {
          const definition = classConstructor(node.expression);
          if (definition) return call(`${definition.name}_new`, [call(`${definition.name}_require`, [guardedHeap(node.expression)]),
            ...ts.visitNodes(node.arguments || [], visit)]);
          return call(`${arrayDefinition(checker.getTypeAtLocation(node), node).name}_create`,
            [scalarCall('number', 'get', [ts.visitNode(node.arguments[0], visit)]), f.createIdentifier(heapName)]);
        }
        if (boxedValues && ts.isElementAccessExpression(node) && arrayType(checker.getTypeAtLocation(node.expression))) {
          const definition = arrayDefinition(checker.getTypeAtLocation(node.expression), node);
          if (ts.isStringLiteralLike(node.argumentExpression) && node.argumentExpression.text === 'length') return call(`${definition.name}_length`, [ts.visitNode(node.expression, visit)]);
          return call(`${definition.name}_get`, [ts.visitNode(node.expression, visit), indexKey(node.argumentExpression)]);
        }
        if (boxedValues && ts.isDeleteExpression(node)) {
          const access = node.expression;
          const definition = arrayDefinition(checker.getTypeAtLocation(access.expression), node);
          return call(`${definition.name}_delete`, [ts.visitNode(access.expression, visit), indexKey(access.argumentExpression)]);
        }
        if (boxedValues && ts.isPropertyAccessExpression(node)) {
          const member = instanceMember(node);
          if (member?.field) {
            member.read = true;
            return call(`${member.name}_get`, [ts.visitNode(node.expression, visit)]);
          }
          const type = checker.getTypeAtLocation(node.expression);
          if (arrayType(type)) return call(`${arrayDefinition(type, node).name}_length`, [ts.visitNode(node.expression, visit)]);
          if (primitive(node.expression) === 'string' && node.name.text === 'length') return scalarCall('string', 'length', [ts.visitNode(node.expression, visit)]);
          if (tagMember(node)) return box('string', f.updatePropertyAccessExpression(node, ts.visitNode(node.expression, visit), node.name));
        }
        if (boxedValues && ts.isIdentifier(node) && global(node, 'undefined')) {
          const type = expectedValue || checker.getContextualType(node) || checker.getTypeAtLocation(node);
          const array = arrayType(type) && arrayDefinition(type, node);
          return call(array ? `${array.name}_undefined` : `${prefix}_${valueKind(type) || 'undefined'}_undefined`);
        }
        if (ts.isTypeNode(node) && callable(checker.getTypeFromTypeNode(node))) return f.createTypeReferenceNode(`${prefix}_closure`);
        if (ts.isStringLiteral(node)) {
          if (/[\uD800-\uDFFF]/u.test(node.text)) fail(node, 'Lone surrogate code units need a UTF-16 literal representation.', 'unsupported_string');
          if (/[\b\f\u2028\u2029]/u.test(node.text) && !ts.isLiteralTypeNode(node.parent)) return f.createNoSubstitutionTemplateLiteral(node.text, templateText(node));
          const literal = ts.setEmitFlags(f.createStringLiteral(node.text), ts.EmitFlags.NoAsciiEscaping);
          return boxedValues && !ts.isLiteralTypeNode(node.parent) ? box('string', literal) : literal;
        }
        if (ts.isNoSubstitutionTemplateLiteral(node)) {
          const literal = f.createNoSubstitutionTemplateLiteral(node.text, templateText(node));
          return boxedValues ? box('string', literal) : literal;
        }
        if (ts.isTemplateExpression(node)) {
          const template = f.createTemplateExpression(
          f.createTemplateHead(node.head.text, templateText(node.head)), node.templateSpans.map(span => f.createTemplateSpan(
            boxedValues ? call(arrayType(checker.getTypeAtLocation(span.expression)) ? `${arrayDefinition(checker.getTypeAtLocation(span.expression), span.expression).name}_text` :
              `${prefix}_${scalarKind(span.expression)}_text`, [ts.visitNode(span.expression, visit),
                ...(arrayType(checker.getTypeAtLocation(span.expression)) || scalarKind(span.expression) === 'dynamic' ? [f.createIdentifier(heapName)] : [])]) : ts.visitNode(span.expression, visit), ts.isTemplateTail(span.literal) ?
              f.createTemplateTail(span.literal.text, templateText(span.literal)) : f.createTemplateMiddle(span.literal.text, templateText(span.literal)),
          )));
          return boxedValues ? box('string', template) : template;
        }
        if (ts.isArrowFunction(node) || ts.isFunctionExpression(node)) {
          const instance = lambdaInstance(node);
          emitLambda(instance);
          return createLambda(instance);
        }
        if (ts.isBlock(node)) return f.updateBlock(node, [...initializeScope(node), ...ts.visitNodes(node.statements, visit)]);
        if (ts.isReturnStatement(node) && (!node.expression || !boxedValues && checker.getTypeAtLocation(node.expression).flags & ts.TypeFlags.Void ||
            boxedValues && ts.isCallExpression(node.expression) && ts.isPropertyAccessExpression(node.expression.expression) && global(node.expression.expression.expression, 'console'))) {
          return f.createBlock([...(node.expression ? [f.createExpressionStatement(ts.visitNode(node.expression, visit))] : []),
            f.createReturnStatement(boxedValues ? scalarCall('dynamic', 'undefined') : undefined)], true);
        }
        if (ts.isParameter(node)) return f.updateParameterDeclaration(node, undefined, undefined, node.name, undefined,
          node.type ? ts.visitNode(node.type, visit) : inferredType(node, checker.getTypeAtLocation(node)), undefined);
        if (ts.isVariableStatement(node) && captured.has(symbolAt(node.declarationList.declarations[0].name))) {
          const declaration = node.declarationList.declarations[0];
          const info = captured.get(symbolAt(declaration.name));
          return f.createExpressionStatement(call(`${cellFor(info).name}_initialize`, [cellPointer(info), initialValue(declaration)]));
        }
        if (boxedValues && ts.isForStatement(node) && !(node.initializer && ts.isVariableDeclarationList(node.initializer) && captured.has(symbolAt(node.initializer.declarations[0].name)))) {
          return f.updateForStatement(node, ts.visitNode(node.initializer, visit), node.condition ? nativeCondition(node.condition) : undefined,
            ts.visitNode(node.incrementor, visit), ts.visitNode(node.statement, visit));
        }
        if (boxedValues && ts.isForOfStatement(node)) {
          const array = arrayDefinition(checker.getTypeAtLocation(node.expression), node);
          const names = { value: `${prefix}_iteration${arrayLoops.size}`, index: `${prefix}_index${arrayLoops.size}` };
          arrayLoops.set(node, names);
          const declaration = node.initializer.declarations[0];
          const info = captured.get(symbolAt(declaration.name));
          const element = call(`${array.name}_get`, [f.createIdentifier(names.value), f.createObjectLiteralExpression([
            f.createPropertyAssignment('numeric', f.createTrue()), f.createPropertyAssignment('index', f.createIdentifier(names.index)),
            f.createPropertyAssignment('property', f.createStringLiteral('')),
          ])]);
          const binding = info ? f.createExpressionStatement(call(`${cellFor(info).name}_initialize`, [cellPointer(info), element])) :
            f.createVariableStatement(undefined, f.createVariableDeclarationList([f.createVariableDeclaration(declaration.name, undefined,
              inferredType(declaration, checker.getTypeAtLocation(declaration.name)), element)], node.initializer.flags));
          const body = ts.visitNode(node.statement, visit);
          return f.createBlock([
            f.createVariableStatement(undefined, f.createVariableDeclarationList([f.createVariableDeclaration(names.value, undefined, undefined,
              call(`${array.name}_require`, [ts.visitNode(node.expression, visit)]))], ts.NodeFlags.Const)),
            f.createVariableStatement(undefined, f.createVariableDeclarationList([f.createVariableDeclaration(names.index, undefined,
              f.createKeywordTypeNode(ts.SyntaxKind.NumberKeyword), number(0))], ts.NodeFlags.Let)),
            f.createWhileStatement(binary(f.createIdentifier(names.index), ts.SyntaxKind.LessThanToken,
              f.createPropertyAccessExpression(call(`${array.name}_length`, [f.createIdentifier(names.value)]), 'value')), f.createBlock([
                ...initializeScope(node), binding, body,
                f.createExpressionStatement(binary(f.createIdentifier(names.index), ts.SyntaxKind.EqualsToken,
                  binary(f.createIdentifier(names.index), ts.SyntaxKind.PlusToken, number(1)))),
              ], true)),
          ], true);
        }
        if (ts.isForStatement(node) && node.initializer && ts.isVariableDeclarationList(node.initializer) && captured.has(symbolAt(node.initializer.declarations[0].name))) {
          const declaration = node.initializer.declarations[0];
          const info = captured.get(symbolAt(declaration.name));
          const body = ts.visitNode(node.statement, visit);
          return f.createBlock([
            ...initializeScope(node),
            f.createExpressionStatement(call(`${cellFor(info).name}_initialize`, [cellPointer(info), initialValue(declaration)])),
            f.createExpressionStatement(binary(cellPointer(info), ts.SyntaxKind.EqualsToken,
              call(`${cellFor(info).name}_clone`, [cellPointer(info), f.createIdentifier(heapName)]))),
            f.createWhileStatement(node.condition ? nativeCondition(node.condition) : f.createTrue(), f.createBlock([
              body, ...advanceLoop(node),
            ], true)),
          ], true);
        }
        if (ts.isContinueStatement(node)) {
          let loop = node.parent;
          while (loop && !ts.isForStatement(loop) && !ts.isWhileStatement(loop) && !ts.isForOfStatement(loop)) loop = loop.parent;
          if (boxedValues && loop && ts.isForOfStatement(loop)) {
            const names = arrayLoops.get(loop);
            return f.createBlock([f.createExpressionStatement(binary(f.createIdentifier(names.index), ts.SyntaxKind.EqualsToken,
              binary(f.createIdentifier(names.index), ts.SyntaxKind.PlusToken, number(1)))), node], true);
          }
          if (loop && ts.isForStatement(loop) && loop.initializer && ts.isVariableDeclarationList(loop.initializer) && captured.has(symbolAt(loop.initializer.declarations[0].name))) {
            return f.createBlock([...advanceLoop(loop), node], true);
          }
        }
        if (ts.isEmptyStatement(node)) return f.createBlock([], false);
        if (ts.isNumericLiteral(node)) {
          const literal = Number(node.text) === Infinity ? binary(number(1), ts.SyntaxKind.SlashToken, number(0)) : f.createNumericLiteral(node.text);
          return boxedValues ? box('number', literal) : literal;
        }
        if (boxedValues && [ts.SyntaxKind.TrueKeyword, ts.SyntaxKind.FalseKeyword].includes(node.kind)) return box('boolean', node.kind === ts.SyntaxKind.TrueKeyword ? f.createTrue() : f.createFalse());
        if (reference(node)) {
          const symbol = symbolAt(node);
          const snapshot = snapshotBinding(node);
          if (snapshot) return call(`${cellFor(snapshot).name}_get`, [cellPointer(snapshot, guardedHeap(node))]);
          if (captured.has(symbol)) {
            const info = captured.get(symbol);
            return call(`${cellFor(info).name}_get`, [cellPointer(info, guardedHeap(node))]);
          }
          if (writableParameters.has(symbol)) return f.createIdentifier(writableParameters.get(symbol).name);
          if (emittingClosure?.node.name && symbol === symbolAt(emittingClosure.node.name)) return boxedValues ? box('function', f.createIdentifier(selfName)) : f.createIdentifier(selfName);
          if (functionNames.has(symbol)) {
            const instance = moduleValue(symbol, node);
            const value = f.createObjectLiteralExpression([
              f.createPropertyAssignment('code', f.createAsExpression(number(instance.code), f.createTypeReferenceNode('u32'))),
              f.createPropertyAssignment('environment', nullPointer()),
              f.createPropertyAssignment('identity', f.createAsExpression(number(0), f.createTypeReferenceNode('usize'))),
            ]);
            return guardedFunction(node, boxedValues ? box('function', value) : value);
          }
        }
        if (ts.isTypeReferenceNode(node)) {
          if (callable(checker.getTypeFromTypeNode(node))) return f.createTypeReferenceNode(`${prefix}_closure`);
          const symbol = symbolAt(node.typeName);
          if (substitutions.has(symbol)) return inferredType(node, substitutions.get(symbol));
          return f.createTypeReferenceNode(typeNames.get(symbol));
        }
        if (ts.isFunctionTypeNode(node)) return f.createTypeReferenceNode(`${prefix}_closure`);
        if (ts.isPropertyAccessExpression(node)) {
          const snapshot = snapshotBinding(node);
          if (snapshot) return call(`${cellFor(snapshot).name}_get`, [cellPointer(snapshot, guardedHeap(node))]);
        }
        if (ts.isPropertyAccessExpression(node) && captured.has(symbolAt(node.name)) && ts.isSourceFile(captured.get(symbolAt(node.name)).scope)) {
          const info = captured.get(symbolAt(node.name));
          return call(`${cellFor(info).name}_get`, [cellPointer(info, guardedHeap(node))]);
        }
        if (ts.isPropertyAccessExpression(node) && functionSymbols.has(symbolAt(node.name))) {
          const info = captured.get(symbolAt(node.name));
          if (info) return call(`${cellFor(info).name}_get`, [cellPointer(info, guardedHeap(node))]);
          const instance = moduleValue(symbolAt(node.name), node);
          const value = f.createObjectLiteralExpression([
            f.createPropertyAssignment('code', f.createAsExpression(number(instance.code), f.createTypeReferenceNode('u32'))),
            f.createPropertyAssignment('environment', nullPointer()),
            f.createPropertyAssignment('identity', f.createAsExpression(number(0), f.createTypeReferenceNode('usize'))),
          ]);
          return guardedFunction(node, boxedValues ? box('function', value) : value);
        }
        if (ts.isFunctionDeclaration(node)) {
          if (!ts.isSourceFile(node.parent)) { emitLambda(lambdaInstance(node)); return undefined; }
          if (overloadGroups.has(declarationSymbol(node))) return undefined;
          function emitFunction(name) {
            const result = node.type ? ts.visitNode(node.type, visit) : inferredType(node, checker.getReturnTypeOfSignature(checker.getSignatureFromDeclaration(node)));
            const parameters = ts.visitNodes(node.parameters, visit);
            const body = ts.visitNode(node.body, visit);
            const statements = [...body.statements];
            const missing = missingReturn(node);
            if (missing) statements.push(missing);
            return f.updateFunctionDeclaration(node, undefined, undefined, f.createIdentifier(name), undefined,
              closureUsed ? [...parameters, f.createParameterDeclaration(undefined, undefined, heapName, undefined, pointerType(`${prefix}_heap`))] : parameters,
              result, closureUsed ? unsafeBlock(statements) : body);
          }
          const symbol = declarationSymbol(node);
          if (node.typeParameters) {
            return [...(genericVariants.get(symbol)?.values() || [])].map(variant =>
              withSubstitutions(variant.bindings, () => emitFunction(variant.name)));
          }
          return emitFunction(functionNames.get(symbol));
        }
        if (ts.isTypeAliasDeclaration(node) && (callable(checker.getTypeFromTypeNode(node.type)) || arrayType(checker.getTypeFromTypeNode(node.type)) ||
            boxedValues && valueKind(checker.getTypeFromTypeNode(node.type)) || instanceClass(checker.getTypeFromTypeNode(node.type)))) return undefined;
        if (ts.isTypeAliasDeclaration(node)) return f.updateTypeAliasDeclaration(node, undefined,
          f.createIdentifier(typeNames.get(symbolAt(node.name))), undefined, ts.visitNode(node.type, visit));
        if (ts.isInterfaceDeclaration(node)) return f.updateInterfaceDeclaration(node, undefined,
          f.createIdentifier(typeNames.get(symbolAt(node.name))), undefined, undefined, ts.visitNodes(node.members, visit));
        if (ts.isVariableDeclaration(node)) return f.updateVariableDeclaration(node, node.name, undefined,
          node.type ? ts.visitNode(node.type, visit) : inferredType(node.name, checker.getTypeAtLocation(node.name)), initialValue(node));
        if (ts.isPropertySignature(node)) return f.updatePropertySignature(node, node.modifiers, node.name, undefined, ts.visitNode(node.type, visit));
        if (ts.isShorthandPropertyAssignment(node)) return f.createPropertyAssignment(node.name, ts.visitNode(node.name, visit));
        if (ts.isCallExpression(node)) {
          const callee = node.expression;
          const member = instanceMember(callee);
          if (member && !member.field) return call(member.name, [ts.visitNode(callee.expression, visit),
            ...ts.visitNodes(node.arguments, visit), f.createIdentifier(heapName)]);
          const operation = arrayOperation(node);
          if (operation) {
            const value = call(`${operation.definition.name}_require`, [ts.visitNode(callee.expression, visit)]);
            if (operation.method === 'pop') return call(`${operation.definition.name}_pop`, [value]);
            if (operation.method === 'join' || operation.method === 'toString') return call(`${operation.definition.name}_join`, [value,
              node.arguments.length ? visitValue(node.arguments[0], checker.getStringType()) : scalarCall('string', 'undefined'), f.createIdentifier(heapName)]);
            return call(operation.name, [value, ...node.arguments.map((argument, index) => operation.method === 'reduce' && index === 1 ?
              visitValue(argument, checker.getTypeAtLocation(node)) : ts.visitNode(argument, visit)), f.createIdentifier(heapName)]);
          }
          if (boxedValues && ts.isPropertyAccessExpression(callee) && callee.name.text === 'toString' && primitive(callee.expression)) {
            return scalarCall(scalarKind(callee.expression), 'to_string', [ts.visitNode(callee.expression, visit)]);
          }
          const symbol = symbolAt(ts.isPropertyAccessExpression(callee) ? callee.name : callee);
          const variant = specialization(node);
          if (functionSymbols.has(symbol) && !captured.has(symbol)) {
            const name = variant?.name || functionNames.get(symbol);
            const args = ts.visitNodes(node.arguments, visit);
            if (!importState(callee)) return call(name, [...args, ...(closureUsed ? [f.createIdentifier(heapName)] : [])]);
            const signature = checker.getResolvedSignature(node);
            const parameters = node.arguments.map((argument, index) => typeText(inferredType(argument,
              signature.parameters[index] ? checker.getTypeOfSymbolAtLocation(signature.parameters[index], node) : checker.getTypeAtLocation(argument))));
            const result = typeText(inferredType(node, checker.getTypeAtLocation(node)));
            const key = JSON.stringify([name, parameters, result]);
            if (!guardedCalls.has(key)) guardedCalls.set(key, { name: `${prefix}_guarded_call${guardedCalls.size}`, callee: name, parameters, result });
            return call(guardedCalls.get(key).name, [guardedHeap(callee), ...args]);
          }
          if (callable(checker.getTypeAtLocation(callee)) &&
              !(ts.isPropertyAccessExpression(callee) && (global(callee.expression, 'console') || global(callee.expression, 'Math') || primitive(callee.expression)))) {
            const target = dispatcher(checker.getResolvedSignature(node), node);
            return call(target.name, [ts.visitNode(callee, visit), ...ts.visitNodes(node.arguments, visit), f.createIdentifier(heapName)]);
          }
        }
        if (ts.isPrefixUnaryExpression(node) || ts.isPostfixUnaryExpression(node)) {
          if ([ts.SyntaxKind.PlusPlusToken, ts.SyntaxKind.MinusMinusToken].includes(node.operator)) {
            const member = instanceMember(node.operand);
            if (member?.field) {
              member.read = member.write = member.increment = true;
              return call(`${member.name}_increment`, [ts.visitNode(node.operand.expression, visit),
                node.operator === ts.SyntaxKind.PlusPlusToken ? number(1) : f.createPrefixUnaryExpression(ts.SyntaxKind.MinusToken, number(1)),
                ts.isPostfixUnaryExpression(node) ? f.createTrue() : f.createFalse()]);
            }
            if (boxedValues && (ts.isElementAccessExpression(node.operand) || ts.isPropertyAccessExpression(node.operand)) && arrayType(checker.getTypeAtLocation(node.operand.expression))) {
              const definition = arrayDefinition(checker.getTypeAtLocation(node.operand.expression), node);
              const length = ts.isPropertyAccessExpression(node.operand) ||
                ts.isStringLiteralLike(node.operand.argumentExpression) && node.operand.argumentExpression.text === 'length';
              const name = `${definition.name}_increment_${length ? 'length' : 'element'}`;
              if (!arrayOperations.has(name)) arrayOperations.set(name, { method: 'increment', definition, name, length, node });
              const reference = call(`${definition.name}_prepare${length ? '_length' : ''}`, [ts.visitNode(node.operand.expression, visit),
                ...(length ? [] : [indexKey(node.operand.argumentExpression)])]);
              return call(name, [reference, node.operator === ts.SyntaxKind.PlusPlusToken ? number(1) : f.createPrefixUnaryExpression(ts.SyntaxKind.MinusToken, number(1)),
                ts.isPostfixUnaryExpression(node) ? f.createTrue() : f.createFalse(), f.createIdentifier(heapName)]);
            }
            const info = captured.get(symbolAt(node.operand));
            if (info) return call(`${cellFor(info).name}_increment`, [cellPointer(info),
              node.operator === ts.SyntaxKind.PlusPlusToken ? number(1) : f.createPrefixUnaryExpression(ts.SyntaxKind.MinusToken, number(1)),
              ts.isPostfixUnaryExpression(node) ? f.createTrue() : f.createFalse()]);
            const target = ts.visitNode(node.operand, visit);
            if (boxedValues) return binary(target, ts.SyntaxKind.EqualsToken, scalarCall('number', node.operator === ts.SyntaxKind.PlusPlusToken ? 'add' : 'subtract', [target, box('number', number(1))]));
            return binary(target, ts.SyntaxKind.EqualsToken, binary(target,
              node.operator === ts.SyntaxKind.PlusPlusToken ? ts.SyntaxKind.PlusToken : ts.SyntaxKind.MinusToken, number(1)));
          }
          if (boxedValues) {
            if (node.operator === ts.SyntaxKind.ExclamationToken) return box('boolean', f.createPrefixUnaryExpression(ts.SyntaxKind.ExclamationToken, nativeCondition(node.operand)));
            const value = scalarCall('number', 'get', [ts.visitNode(node.operand, visit)]);
            return box('number', f.createPrefixUnaryExpression(node.operator, value));
          }
        }
        if (ts.isBinaryExpression(node)) {
          const operator = node.operatorToken.kind;
          const member = instanceMember(node.left);
          const compoundOperation = compoundOperations.get(operator);
          if (member?.field && (operator === ts.SyntaxKind.EqualsToken || compoundOperation)) {
            member.write = true;
            const receiver = ts.visitNode(node.left.expression, visit);
            const value = visitValue(node.right, checker.getTypeAtLocation(node.left));
            if (!compoundOperation) return call(`${member.name}_set`, [receiver, value]);
            member.read = true;
            (member.updates ??= new Set()).add(compoundOperation);
            return call(`${member.name}_${compoundOperation}`, [call(`${member.name}_prepare`, [receiver]), value]);
          }
          const left = ts.visitNode(node.left, visit);
          const right = ts.visitNode(node.right, visit);
          if (boxedValues) {
            if ([ts.SyntaxKind.EqualsEqualsToken, ts.SyntaxKind.EqualsEqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsToken,
              ts.SyntaxKind.ExclamationEqualsEqualsToken].includes(operator) &&
              instanceClass(checker.getTypeAtLocation(node.left)) && instanceClass(checker.getTypeAtLocation(node.right))) {
              const negate = operator === ts.SyntaxKind.ExclamationEqualsToken || operator === ts.SyntaxKind.ExclamationEqualsEqualsToken;
              const identity = instance => f.createPropertyAccessExpression(call('ptrRead', [instance]), 'identity');
              return box('boolean', binary(identity(left), negate ? ts.SyntaxKind.ExclamationEqualsToken : ts.SyntaxKind.EqualsEqualsToken, identity(right)));
            }
            const assignmentOperator = { [ts.SyntaxKind.PlusEqualsToken]: ts.SyntaxKind.PlusToken,
              [ts.SyntaxKind.MinusEqualsToken]: ts.SyntaxKind.MinusToken, [ts.SyntaxKind.AsteriskEqualsToken]: ts.SyntaxKind.AsteriskToken,
              [ts.SyntaxKind.SlashEqualsToken]: ts.SyntaxKind.SlashToken, [ts.SyntaxKind.PercentEqualsToken]: ts.SyntaxKind.PercentToken }[operator];
            const lengthTarget = (ts.isPropertyAccessExpression(node.left) && node.left.name.text === 'length' ||
              ts.isElementAccessExpression(node.left) && ts.isStringLiteralLike(node.left.argumentExpression) && node.left.argumentExpression.text === 'length') &&
              arrayType(checker.getTypeAtLocation(node.left.expression));
            if (ts.isElementAccessExpression(node.left) && !lengthTarget && arrayType(checker.getTypeAtLocation(node.left.expression)) &&
                (operator === ts.SyntaxKind.EqualsToken || assignmentOperator)) {
              const definition = arrayDefinition(checker.getTypeAtLocation(node.left.expression), node);
              const reference = call(`${definition.name}_prepare`, [ts.visitNode(node.left.expression, visit), indexKey(node.left.argumentExpression)]);
              if (!assignmentOperator) return call(`${definition.name}_set`, [reference, visitValue(node.right, definition.element), f.createIdentifier(heapName)]);
              const name = `${definition.name}_update_${assignmentOperator}`;
              if (!arrayOperations.has(name)) arrayOperations.set(name, { method: 'update', definition, name,
                operator: assignmentOperator, kind: definition.kind, node });
              return call(name, [reference, right, f.createIdentifier(heapName)]);
            }
            if (lengthTarget) {
              const definition = arrayDefinition(checker.getTypeAtLocation(node.left.expression), node);
              const value = call(`${definition.name}_require`, [ts.visitNode(node.left.expression, visit)]);
              if (!assignmentOperator) return call(`${definition.name}_set_length`, [value, right]);
              const name = `${definition.name}_update_length_${assignmentOperator}`;
              if (!arrayOperations.has(name)) arrayOperations.set(name, { method: 'update', definition, name, length: true, operator: assignmentOperator, kind: 'number', node });
              return call(name, [call(`${definition.name}_prepare_length`, [ts.visitNode(node.left.expression, visit)]), right, f.createIdentifier(heapName)]);
            }
            if (operator === ts.SyntaxKind.EqualsToken || assignmentOperator) {
              const value = assignmentOperator ? scalarBinary(assignmentOperator, left, right, scalarKind(node.left), scalarKind(node.right)) :
                visitValue(node.right, checker.getTypeAtLocation(node.left));
              const info = ts.isIdentifier(node.left) && captured.get(symbolAt(node.left));
              if (info) return call(`${cellFor(info).name}_set`, [cellPointer(info), value]);
              return binary(left, ts.SyntaxKind.EqualsToken, value);
            }
            if ([ts.SyntaxKind.AmpersandAmpersandToken, ts.SyntaxKind.BarBarToken].includes(operator)) {
              const instance = lazyExpression(node);
              emitLambda(instance);
              const name = `${instance.name}_logical`;
              if (!arrayOperations.has(name)) arrayOperations.set(name, { method: 'logical', name, instance,
                kind: scalarKind(node.left), operator, node });
              return call(name, [left, createLambda(instance), f.createIdentifier(heapName)]);
            }
            const array = arrayType(checker.getTypeAtLocation(node.left));
            if (array && arrayType(checker.getTypeAtLocation(node.right))) {
              const comparison = call(`${arrayDefinition(array, node).name}_equal`, [left, right]);
              return box('boolean', [ts.SyntaxKind.ExclamationEqualsToken, ts.SyntaxKind.ExclamationEqualsEqualsToken].includes(operator) ?
                f.createPrefixUnaryExpression(ts.SyntaxKind.ExclamationToken, comparison) : comparison);
            }
            return scalarBinary(operator, left, right, scalarKind(node.left), scalarKind(node.right));
          }
          if ([ts.SyntaxKind.EqualsEqualsToken, ts.SyntaxKind.EqualsEqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsToken,
            ts.SyntaxKind.ExclamationEqualsEqualsToken].includes(operator) && callable(checker.getTypeAtLocation(node.left))) {
            const comparison = call(`${prefix}_same_closure`, [left, right]);
            return [ts.SyntaxKind.ExclamationEqualsToken, ts.SyntaxKind.ExclamationEqualsEqualsToken].includes(operator) ?
              f.createPrefixUnaryExpression(ts.SyntaxKind.ExclamationToken, comparison) : comparison;
          }
          if (operator === ts.SyntaxKind.PercentToken) return stdCall('fmod', [left, right]);
          const compound = { [ts.SyntaxKind.PlusEqualsToken]: ts.SyntaxKind.PlusToken, [ts.SyntaxKind.MinusEqualsToken]: ts.SyntaxKind.MinusToken,
            [ts.SyntaxKind.AsteriskEqualsToken]: ts.SyntaxKind.AsteriskToken, [ts.SyntaxKind.SlashEqualsToken]: ts.SyntaxKind.SlashToken }[operator];
          const info = ts.isIdentifier(node.left) && captured.get(symbolAt(node.left));
          if (info && (operator === ts.SyntaxKind.EqualsToken || compound || operator === ts.SyntaxKind.PercentEqualsToken)) {
            const value = operator === ts.SyntaxKind.EqualsToken ? right : compound ? binary(left, compound, right) : stdCall('fmod', [left, right]);
            return call(`${cellFor(info).name}_set`, [cellPointer(info), value]);
          }
          if (compound) return binary(left, ts.SyntaxKind.EqualsToken, binary(left, compound, right));
          if (operator === ts.SyntaxKind.PercentEqualsToken) return binary(left, ts.SyntaxKind.EqualsToken, stdCall('fmod', [left, right]));
          return f.updateBinaryExpression(node, left, node.operatorToken, right);
        }
        if (ts.isCallExpression(node) && ts.isPropertyAccessExpression(node.expression)) {
          const callee = node.expression;
          const args = node.arguments.map(argument => ts.visitNode(argument, visit));
          if (global(callee.expression, 'console')) {
            if (boxedValues) {
              const strings = args.map((argument, index) => scalarCall(scalarKind(node.arguments[index]),
                ['number', 'dynamic'].includes(scalarKind(node.arguments[index])) ? 'log' : 'text',
                [argument, ...(scalarKind(node.arguments[index]) === 'dynamic' ? [f.createIdentifier(heapName)] : [])]));
              const joined = strings.length ? strings.slice(1).reduce((left, right) => binary(binary(left, ts.SyntaxKind.PlusToken,
                f.createStringLiteral(' ')), ts.SyntaxKind.PlusToken, right), strings[0]) : undefined;
              return stdCall('println', joined ? [joined] : []);
            }
            const strings = args.map((argument, index) => primitive(node.arguments[index]) === 'number' ?
              helperCall('log_number', [argument]) : primitive(node.arguments[index]) === 'string' ? argument :
                f.createCallExpression(f.createPropertyAccessExpression(argument, 'toString'), undefined, []));
            const joined = strings.length ? strings.slice(1).reduce((left, right) =>
              binary(binary(left, ts.SyntaxKind.PlusToken, f.createStringLiteral(' ')), ts.SyntaxKind.PlusToken, right), strings[0]) : undefined;
            return stdCall('println', joined ? [joined] : []);
          }
          if (global(callee.expression, 'Math')) {
            const actual = boxedValues ? args.map(argument => scalarCall('number', 'get', [argument])) : args;
            if (['min', 'max'].includes(callee.name.text)) {
              const value = !actual.length ? binary(callee.name.text === 'max' ? f.createPrefixUnaryExpression(ts.SyntaxKind.MinusToken, number(1)) : number(1), ts.SyntaxKind.SlashToken, number(0)) :
                actual.slice(1).reduce((left, right) => helperCall(callee.name.text, [left, right]), actual[0]);
              return boxedValues ? box('number', value) : value;
            }
            const value = stdCall(callee.name.text, actual);
            return boxedValues ? box('number', value) : value;
          }
        }
        return ts.visitEachChild(node, visit, context);
      }
      return node => {
        const output = ts.visitNode(node, visit);
        for (const instance of implementations) {
          if (!instance.module && instance.node.getSourceFile() === source) emitLambda(instance);
        }
        return output;
      };
    }]);
    const declarations = [];
    const statements = [];
    for (const statement of transformed.transformed[0].statements) {
      if (ts.isImportDeclaration(statement) || ts.isFunctionDeclaration(statement) || ts.isTypeAliasDeclaration(statement) || ts.isInterfaceDeclaration(statement)) declarations.push(statement);
      else statements.push(statement);
    }
    if (moduleInitializers.has(filename)) {
      const index = initializationOrder.indexOf(filename);
      const prologue = [];
      if (closureUsed) {
        const state = `${prefix}_initialization_state`;
        prologue.push(f.createVariableStatement(undefined, f.createVariableDeclarationList([
          f.createVariableDeclaration(state, undefined, undefined, call('ptrRead', [f.createIdentifier(heapName)])),
        ], ts.NodeFlags.Let)), f.createIfStatement(f.createPropertyAccessExpression(f.createIdentifier(state), `module${index}`), f.createBlock([f.createReturnStatement()])),
        f.createExpressionStatement(f.createBinaryExpression(f.createPropertyAccessExpression(f.createIdentifier(state), `module${index}`), ts.SyntaxKind.EqualsToken, f.createTrue())),
        f.createExpressionStatement(call('ptrWrite', [f.createIdentifier(heapName), f.createIdentifier(state)])));
      }
      if (!commonJsModule(source)) prologue.push(...modules.get(filename).runtimeDependencies.flatMap(dependency => {
        const initialize = f.createExpressionStatement(call(moduleInitializers.get(dependency.path), closureUsed ? [f.createIdentifier(heapName)] : []));
        const snapshot = moduleSnapshots.get(dependency.path);
        return snapshot ? [initialize, f.createExpressionStatement(call(`${prefix}_snapshot${snapshot.index}_initialize`, [f.createIdentifier(heapName)]))] : [initialize];
      }));
      else {
        for (const statement of source.statements) {
          if (!ts.isVariableStatement(statement) || !statement.modifiers?.some(modifier => modifier.kind === ts.SyntaxKind.ExportKeyword)) continue;
          for (const declaration of statement.declarationList.declarations) {
            const info = captured.get(symbolAt(declaration.name));
            const type = checker.getTypeAtLocation(declaration.name);
            if (info && (valueKind(type) || arrayType(type))) prologue.push(f.createExpressionStatement(call(`${cellFor(info).name}_initialize`, [cellPointer(info), undefinedValue(declaration)])));
          }
        }
      }
      declarations.push(f.createFunctionDeclaration(undefined, undefined, moduleInitializers.get(filename), undefined,
        closureUsed ? [f.createParameterDeclaration(undefined, undefined, heapName, undefined, pointerType(`${prefix}_heap`))] : [],
        f.createKeywordTypeNode(ts.SyntaxKind.VoidKeyword), closureUsed ? unsafeBlock([...prologue, ...statements]) : f.createBlock([...prologue, ...statements], true)));
    }
    if (filename === entry) {
      const initialization = [f.createExpressionStatement(call(moduleInitializers.get(entry), closureUsed ? [f.createIdentifier(heapName)] : []))];
      let body = f.createBlock(initialization, true);
      if (closureUsed) {
        const fields = [
          f.createPropertyAssignment('head', nullPointer()),
          f.createPropertyAssignment('identity', f.createAsExpression(number(0), f.createTypeReferenceNode('usize'))),
          ...initializationOrder.map((_, index) => f.createPropertyAssignment(`module${index}`, f.createFalse())),
          ...[...importStates.values()].map(state => f.createPropertyAssignment(`import${state.index}`, f.createFalse())),
          ...[...moduleSnapshots.values()].map(snapshot => f.createPropertyAssignment(`snapshot${snapshot.index}`, f.createFalse())),
          ...[...classes.values()].map(definition => f.createPropertyAssignment(definition.ready, f.createFalse())),
          ...globalBindings().map(info =>
            f.createPropertyAssignment(`g${info.id}`, f.createAsExpression(nullPointer(), pointerType(cellFor(info).name)))),
        ];
        body = unsafeBlock([
          f.createVariableStatement(undefined, f.createVariableDeclarationList([
            f.createVariableDeclaration(`${prefix}_state`, undefined, f.createTypeReferenceNode(`${prefix}_heap`), f.createObjectLiteralExpression(fields)),
          ], ts.NodeFlags.Let)),
          f.createVariableStatement(undefined, f.createVariableDeclarationList([
            f.createVariableDeclaration(heapName, undefined, undefined, call('addressOf', [f.createIdentifier(`${prefix}_state`)])),
          ], ts.NodeFlags.Const)),
          f.createExpressionStatement(call(`${prefix}_initialize_globals`, [f.createIdentifier(heapName)])),
          ...initialization,
          f.createExpressionStatement(call(`${prefix}_release`, [f.createIdentifier(heapName)])),
        ]);
      }
      declarations.push(f.createFunctionDeclaration(undefined, undefined, 'main', undefined, [],
        f.createKeywordTypeNode(ts.SyntaxKind.VoidKeyword), body));
    }
    generated += printDeclarations(declarations, source);
    transformed.dispose();
    const original = overloadSources.get(source)?.source || source;
    sources.push({ path: filename, output: outputPath(entry), sha256: crypto.createHash('sha256').update(original.text).digest('hex') });
  }
  if (needsStd) generated = `import * as ${stdName} from "std";\n` + generated;
  generated += [...helpers].map(name => helperSource(prefix, name)).join('');
  if (closureUsed) {
    const globals = globalBindings().map(info => ({ ...info, cell: cellFor(info) }));
    generated += printDeclarations(lifted, undefined);
    for (const instance of implementations.filter(item => !item.module)) {
      generated += withSubstitutions(instance.bindings, () => {
        const environment = `${instance.name}_environment`;
        const parameters = instance.captures.map(symbol => {
          const info = captured.get(symbol);
          return `c${info.id}: Ptr<${cellFor(info).name}>`;
        });
        const arguments = instance.captures.map(symbol => `c${captured.get(symbol).id}`);
        const declaration = instance.captures.length ? `type ${environment} = { ${parameters.map(parameter => `${parameter};`).join(' ')} };\n` : '';
        const allocation = instance.captures.length ? `const environment: ${environment} = { ${arguments.map(argument => `${argument}: ${argument}`).join(', ')} };
    const storage = ${prefix}_allocate(heap, sizeOf(environment));
    ptrWrite(storage as Ptr<${environment}>, environment);` : 'const storage = nullPtr();';
        return `\n${declaration}fn ${instance.name}_create(${[...parameters, `heap: Ptr<${prefix}_heap>`].join(', ')}): ${prefix}_closure {
  unsafe(() => {
    ${allocation}
    return ${prefix}_new_closure(${instance.code} as u32, storage, heap);
  });
}\n`;
      });
    }
    for (const target of dispatchers.values()) {
      function project(value, sourceName, targetName) {
        if (sourceName === targetName) return value;
        const sourceType = nativeTypes.get(sourceName);
        const targetType = nativeTypes.get(targetName);
        if (!sourceType || !targetType || sourceType.isUnion() || targetType.isUnion()) {
          fail(target.node, 'This callback needs an unsupported structural type conversion.', 'unsupported_closure');
        }
        const fields = targetType.getProperties().map(property => {
          const original = sourceType.getProperty(property.name);
          if (!original) fail(target.node, 'This callback needs a missing record field.', 'unsupported_closure');
          const sourceField = typeText(inferredType(target.node, checker.getTypeOfSymbolAtLocation(original, original.valueDeclaration || target.node)));
          const targetField = typeText(inferredType(target.node, checker.getTypeOfSymbolAtLocation(property, property.valueDeclaration || target.node)));
          return `${property.name}: ${project(`${value}.${property.name}`, sourceField, targetField)}`;
        });
        return `{ ${fields.join(', ')} }`;
      }
      const args = target.parameters.map((type, index) => `arg${index}: ${type}`);
      const branches = [];
      for (const instance of implementations) {
        const implementation = instance.target;
        const sameParameters = implementation.parameters.length <= target.parameters.length &&
          implementation.parameters.every((type, index) => type === target.parameters[index]);
        const compatible = !instance.expression && (sameParameters && (implementation.result === target.result || target.result === 'void' || target.result === `${prefix}_dynamic_value`) ||
          !instance.bindings?.size && !target.specialized && checker.isTypeAssignableTo(implementation.type, target.type));
        if (!compatible) continue;
        const actual = implementation.parameters.map((type, index) => project(`arg${index}`, target.parameters[index], type));
        const invocation = `${instance.name}(${[...(instance.module ? [] : [boxedValues ? 'value.value' : 'value']), ...actual, 'heap'].join(', ')})`;
        let body = target.result === 'void' ? `${invocation}; return;` : `return ${invocation};`;
        if (target.result !== 'void' && target.result !== implementation.result) {
          if (target.result === `${prefix}_dynamic_value`) {
            const kind = implementation.result.slice(prefix.length + 1).replace(/_value$/, '');
            const array = [...arrays.values()].find(array => array.name === implementation.result);
            if (!['number', 'string', 'boolean', 'function', 'undefined'].includes(kind) && !array) fail(target.node, 'This void callback returns a value that needs additional dynamic object support.', 'unsupported_closure');
            body = `return ${prefix}_dynamic_from_${array ? array.name.slice(prefix.length + 1) : kind}(${invocation});`;
          } else body = `const result: ${implementation.result} = ${invocation}; return ${project('result', implementation.result, target.result)};`;
        }
        branches.push(`if (${boxedValues ? 'value.value' : 'value'}.code == ${instance.code}) { ${body} }`);
      }
      const fallback = target.result === 'void' ? 'return;' : `return ptrRead(nullPtr() as Ptr<${target.result}>);`;
      generated += `\nfn ${target.name}(${[`value: ${prefix}_${boxedValues ? 'function_value' : 'closure'}`, ...args, `heap: Ptr<${prefix}_heap>`].join(', ')}): ${target.result} {
  unsafe(() => {
    ${boxedValues ? `if (!value.defined) { ${prefix}_exit(1); }` : ''}
    ${branches.join('\n    ')}
    ${prefix}_exit(1);
    ${fallback}
  });
}\n`;
    }
    generated += closureRuntime(prefix, globals, cells, boxedValues, initializationOrder.length, importStates.size, moduleSnapshots.size,
      [...classes.values()].map(definition => definition.ready));
    generated += classRuntime(prefix, classes);
    for (const snapshot of moduleSnapshots.values()) {
      const assignments = [...snapshot.values.values()].map(info => {
        const original = info.source;
        return `${cellFor(info).name}_initialize(ptrRead(heap).g${info.id}, ${cellFor(original).name}_get(ptrRead(heap).g${original.id}));`;
      });
      generated += `\nfn ${prefix}_snapshot${snapshot.index}_initialize(heap: Ptr<${prefix}_heap>): void {
  unsafe(() => {
    if (ptrRead(heap).snapshot${snapshot.index}) { return; }
    ${assignments.join('\n    ')}
    let state = ptrRead(heap); state.snapshot${snapshot.index} = true; ptrWrite(heap, state);
  });
}\n`;
    }
    for (const state of importStates.values()) {
      generated += `\nfn ${prefix}_import${state.index}_require(heap: Ptr<${prefix}_heap>): Ptr<${prefix}_heap> {
  unsafe(() => {
    if (!ptrRead(heap).import${state.index}) { ${prefix}_runtime_error("ReferenceError: import binding accessed before initialization"); }
    return heap;
  });
}
fn ${prefix}_import${state.index}_initialize(heap: Ptr<${prefix}_heap>): void {
  unsafe(() => { let state = ptrRead(heap); state.import${state.index} = true; ptrWrite(heap, state); });
}\n`;
    }
    if (guardedFunctionUsed) generated += `\nfn ${prefix}_guarded_function(heap: Ptr<${prefix}_heap>, value: ${prefix}_function_value): ${prefix}_function_value {
  return value;
}\n`;
    for (const target of guardedCalls.values()) {
      const parameters = target.parameters.map((type, index) => `arg${index}: ${type}`);
      const invocation = `${target.callee}(${[...target.parameters.map((_, index) => `arg${index}`), 'heap'].join(', ')})`;
      generated += `\nfn ${target.name}(${[`heap: Ptr<${prefix}_heap>`, ...parameters].join(', ')}): ${target.result} {
  unsafe(() => { ${target.result === 'void' ? `${invocation};` : `return ${invocation};`} });
}\n`;
    }
    generated += `\nfn ${prefix}_initialize_globals(heap: Ptr<${prefix}_heap>): void {\n  unsafe(() => {\n`;
    for (const info of globals) {
      generated += `    const pointer${info.id} = ${info.cell.name}_allocate(heap);
    let state${info.id} = ptrRead(heap);
    state${info.id}.g${info.id} = pointer${info.id};
    ptrWrite(heap, state${info.id});\n`;
      if (functionSymbols.has(info.symbol)) {
        const instance = moduleValue(info.symbol, info.declaration);
        generated += `    ${info.cell.name}_initialize(pointer${info.id}, { code: ${instance.code} as u32, environment: nullPtr(), identity: 0 as usize });\n`;
      }
    }
    generated += '  });\n}\n';
  }
  if (boxedValues) {
    generated += scalarRuntime(prefix) + keyRuntime(prefix) + dynamicRuntime(prefix, arrays);
    for (const [index, definition] of [...arrays.values()].entries()) generated += arrayRuntime(prefix, definition, index);
    generated += joinRuntime(prefix, arrays);
    for (const literal of arrayLiterals.values()) {
      const { definition, present, name } = literal;
      const parameters = present.flatMap((exists, index) => exists ? [`element${index}: ${definition.elementName}`] : []);
      const assignments = present.flatMap((exists, index) => exists ? [
        `${definition.name}_set(${definition.name}_prepare(value, { numeric: true, index: ${index}, property: "" }), element${index}, heap);`,
      ] : []);
      generated += `\nfn ${name}(${[...parameters, `heap: Ptr<${prefix}_heap>`].join(', ')}): ${definition.name} {
  unsafe(() => {
    const value = ${definition.name}_create(${present.length}, heap);
    ${assignments.join('\n    ')}
    return value;
  });
}\n`;
    }
    for (const operation of arrayOperations.values()) {
      const { definition, name, method } = operation;
      if (method === 'logical') {
        const { instance, kind, operator } = operation;
        const type = instance.target.result;
        const truth = `${prefix}_${kind}_truth(left)`;
        generated += `\nfn ${name}(left: ${type}, right: ${prefix}_function_value, heap: Ptr<${prefix}_heap>): ${type} {
  unsafe(() => {
    if (${operator === ts.SyntaxKind.AmpersandAmpersandToken ? '!' : ''}${truth}) { return left; }
    return ${instance.name}(right.value, heap);
  });
}\n`;
        continue;
      }
      const array = definition.name;
      if (['pop', 'join', 'toString'].includes(method)) continue;
      if (method === 'update') {
        const operator = { [ts.SyntaxKind.PlusToken]: 'add', [ts.SyntaxKind.MinusToken]: 'subtract',
          [ts.SyntaxKind.AsteriskToken]: 'multiply', [ts.SyntaxKind.SlashToken]: 'divide', [ts.SyntaxKind.PercentToken]: 'remainder' }[operation.operator];
        const type = operation.length ? `${prefix}_number_value` : definition.elementName;
        generated += `\nfn ${name}(reference: ${array}_${operation.length ? 'length_' : ''}reference, right: ${type}, heap: Ptr<${prefix}_heap>): ${type} {
  unsafe(() => { return ${operation.length ? `${array}_set_length(reference.array,` : `${array}_set(reference,`} ${prefix}_number_${operator}(reference.previous, right)${operation.length ? '' : ', heap'}); });
}\n`;
        continue;
      }
      if (method === 'increment') {
        generated += `\nfn ${name}(reference: ${array}_${operation.length ? 'length_' : ''}reference, delta: number, postfix: boolean, heap: Ptr<${prefix}_heap>): ${prefix}_number_value {
  unsafe(() => {
    const previous = ${prefix}_number_box(${prefix}_number_get(reference.previous));
    const next = ${prefix}_number_add(previous, ${prefix}_number_box(delta));
    ${operation.length ? `${array}_set_length(reference.array, next);` : `${array}_set(reference, next, heap);`}
    if (postfix) { return previous; }
    return next;
  });
}\n`;
        continue;
      }
      if (method === 'push') {
        const parameters = Array.from({ length: operation.count }, (_, index) => `element${index}: ${definition.elementName}`);
        const assignments = parameters.map((_, index) => `${array}_set(${array}_prepare(value, { numeric: true, index: ptrRead(value.state).length, property: "" }), element${index}, heap);`);
        generated += `\nfn ${name}(${[`value: ${array}`, ...parameters, `heap: Ptr<${prefix}_heap>`].join(', ')}): ${prefix}_number_value {
  unsafe(() => {
    ${assignments.join('\n    ')}
    return ${array}_length(value);
  });
}\n`;
        continue;
      }
      const target = operation.target;
      const callbackArguments = method === 'reduce' ? ['accumulator', 'element', `${prefix}_number_box(index)`, 'value'] :
        ['element', `${prefix}_number_box(index)`, 'value'];
      const invocation = `${target.name}(${['callback', ...callbackArguments.slice(0, target.parameters.length), 'heap'].join(', ')})`;
      let result = method === 'map' ? operation.output.name : method === 'filter' ? array : method === 'forEach' ? `${prefix}_dynamic_value` : operation.result;
      const parameters = [`value: ${array}`, `callback: ${prefix}_function_value`];
      if (method === 'reduce' && operation.node.arguments.length === 2) parameters.push(`initial: ${result}`);
      parameters.push(`heap: Ptr<${prefix}_heap>`);
      let initialization = '';
      let body = '';
      let finish = `return ${prefix}_dynamic_undefined();`;
      if (method === 'map') {
        initialization = `const output = ${operation.output.name}_create(length, heap);`;
        body = `${operation.output.name}_set(${operation.output.name}_prepare(output, { numeric: true, index: index, property: "" }), ${invocation}, heap);`;
        finish = 'return output;';
      } else if (method === 'filter') {
        initialization = `const output = ${array}_create(0, heap);`;
        const kind = target.result.slice(prefix.length + 1).replace(/_value$/, '');
        body = `if (${prefix}_${kind}_truth(${invocation})) {
        ${array}_set(${array}_prepare(output, { numeric: true, index: ptrRead(output.state).length, property: "" }), element, heap);
      }`;
        finish = 'return output;';
      } else if (method === 'forEach') body = `${invocation};`;
      else {
        if (operation.node.arguments.length === 2) initialization = `let accumulator: ${result} = initial;`;
        else initialization = `while (index < length && !${array}_has(value, index)) { index = index + 1; }
    if (index == length) { ${prefix}_runtime_error("TypeError: reduce of an empty array without an initial value"); }
    let accumulator: ${result} = ${array}_get(value, { numeric: true, index: index, property: "" });
    index = index + 1;`;
        body = `accumulator = ${invocation};`;
        finish = 'return accumulator;';
      }
      generated += `\nfn ${name}(${parameters.join(', ')}): ${result} {
  unsafe(() => {
    if (!callback.defined) { ${prefix}_runtime_error("TypeError: array callback is undefined"); }
    const length = ptrRead(value.state).length;
    let index: number = 0;
    ${initialization}
    while (index < length) {
      if (${array}_has(value, index)) {
        const element = ${array}_get(value, { numeric: true, index: index, property: "" });
        ${body}
      }
      index = index + 1;
    }
    ${finish}
  });
}\n`;
    }
  }
  const links = [];
  if (boxedValues) {
    const filename = 'array-runtime.c';
    links.push(filename);
    files.set(filename, nativeRuntime(prefix));
  }
  files.set(outputPath(entry), generated);
  return { entry: outputPath(entry), sourcePath: entry, files, sources, links, initializationOrder, typescript: ts.version, project: project.config };
}

function helperSource(prefix, name) {
  if (name === 'log_number') return `\nfn ${prefix}_log_number(value: number): string {\n  if (value === 0 && 1 / value < 0) { return "-0"; }\n  return value.toString();\n}\n`;
  const comparison = name === 'max' ? '>' : '<';
  return `\nfn ${prefix}_${name}(left: number, right: number): number {\n  if (left !== left || right !== right) { return left + right; }\n  if (left ${comparison} right) { return left; }\n  if (right ${comparison} left) { return right; }\n  if (left === 0 && 1 / left ${comparison} 1 / right) { return left; }\n  return right;\n}\n`;
}

function writeConversion(result, directory) {
  const output = path.resolve(directory);
  fs.mkdirSync(path.dirname(output), { recursive: true });
  if (fs.existsSync(output)) throw new Error(`Output already exists: ${output}. Choose a fresh output directory.`);
  const staging = fs.mkdtempSync(path.join(path.dirname(output), '.ts2xts-'));
  try {
    for (const [filename, content] of result.files) {
      const target = path.join(staging, filename);
      fs.mkdirSync(path.dirname(target), { recursive: true });
      fs.writeFileSync(target, content);
    }
    fs.writeFileSync(path.join(staging, 'ts2xts.json'), JSON.stringify({ version: 1, typescript: result.typescript, entry: result.entry, sources: result.sources, links: result.links, initializationOrder: result.initializationOrder, project: result.project }, null, 2) + '\n');
    fs.renameSync(staging, output);
  } finally {
    fs.rmSync(staging, { recursive: true, force: true });
  }
  return path.join(output, result.entry);
}

module.exports = { convert, writeConversion, ConversionError };
