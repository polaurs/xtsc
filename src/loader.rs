use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::{Path, PathBuf};

use crate::ast::{Item, Module};
use crate::diagnostic::{CompileError, Diagnostic, SourceFile, Span};
use crate::lexer::lex;
use crate::parser::parse;

const STD_MODULE: &str = "std";
const STD_PATH: &str = "std:std.xts";
const STD_SOURCE: &str = include_str!("../stdlib/std.xts");
const TIME_PATH: &str = "std:time.xts";
const TIME_SOURCE: &str = include_str!("../stdlib/time.xts");
const OS_PATH: &str = "std:os.xts";
const OS_SOURCE: &str = include_str!("../stdlib/os.xts");
const FS_PATH: &str = "std:fs.xts";
const FS_SOURCE: &str = include_str!("../stdlib/fs.xts");

#[derive(Default)]
pub struct LoadCache {
    modules: HashMap<PathBuf, CachedModule>,
}

struct CachedModule {
    text: String,
    module: Module,
}

#[derive(Debug)]
pub struct CompilationUnit {
    pub sources: Vec<SourceFile>,
    pub modules: Vec<Module>,
    pub root: usize,
    pub(crate) std_module: Option<usize>,
}

impl CompilationUnit {
    pub(crate) fn is_internal_library(&self, module: usize) -> bool {
        self.std_module == Some(module)
            || [TIME_PATH, OS_PATH, FS_PATH]
                .iter()
                .any(|path| self.sources[module].path == Path::new(path))
    }
}

#[derive(Debug)]
pub struct LoadError {
    pub error: CompileError,
    pub sources: Vec<SourceFile>,
}

pub fn load(root_path: &Path) -> Result<CompilationUnit, LoadError> {
    load_with_cache(root_path, None)
}

pub fn load_cached(root_path: &Path, cache: &mut LoadCache) -> Result<CompilationUnit, LoadError> {
    load_with_cache(root_path, Some(cache))
}

fn load_with_cache(
    root_path: &Path,
    cache: Option<&mut LoadCache>,
) -> Result<CompilationUnit, LoadError> {
    let root = resolve_input(root_path).map_err(|message| LoadError {
        error: CompileError::one(Diagnostic::global(format!(
            "cannot open `{}`: {message}",
            root_path.display()
        ))),
        sources: Vec::new(),
    })?;
    let mut loader = Loader {
        sources: Vec::new(),
        modules: Vec::new(),
        states: HashMap::new(),
        std_module: None,
        cache,
    };
    match loader.load_module(&root, None) {
        Ok(root_id) => {
            if loader.std_module.is_none() && loader.sources[root_id].text == STD_SOURCE {
                loader.std_module = Some(root_id);
            }
            prune_cache(&mut loader);
            Ok(CompilationUnit {
                sources: loader.sources,
                modules: loader.modules,
                root: root_id,
                std_module: loader.std_module,
            })
        }
        Err(error) => {
            prune_cache(&mut loader);
            Err(LoadError {
                error,
                sources: loader.sources,
            })
        }
    }
}

fn prune_cache(loader: &mut Loader<'_>) {
    if let Some(cache) = loader.cache.as_deref_mut() {
        let active = loader
            .sources
            .iter()
            .map(|source| source.path.as_path())
            .collect::<HashSet<_>>();
        cache
            .modules
            .retain(|path, _| active.contains(path.as_path()));
    }
}

struct Loader<'cache> {
    sources: Vec<SourceFile>,
    modules: Vec<Module>,
    states: HashMap<PathBuf, ModuleState>,
    std_module: Option<usize>,
    cache: Option<&'cache mut LoadCache>,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
enum ModuleState {
    Loading(usize),
    Loaded(usize),
}

impl Loader<'_> {
    fn load_module(
        &mut self,
        path: &Path,
        import_span: Option<Span>,
    ) -> Result<usize, CompileError> {
        if let Some(state) = self.states.get(path) {
            return match state {
                ModuleState::Loaded(id) => Ok(*id),
                ModuleState::Loading(_id) => {
                    let span = import_span.unwrap_or_default();
                    Err(CompileError::one(Diagnostic::new(
                        span,
                        format!(
                            "module cycle is not supported: `{}` is already being loaded",
                            path.display()
                        ),
                    )))
                }
            };
        }

        let text = read_module_source(path).map_err(|error| {
            let message = format!("cannot read `{}`: {error}", path.display());
            CompileError::one(match import_span {
                Some(span) => Diagnostic::new(span, message),
                None => Diagnostic::global(message),
            })
        })?;
        let source_id = self.sources.len();
        self.states
            .insert(path.to_path_buf(), ModuleState::Loading(source_id));
        self.sources.push(SourceFile {
            path: path.to_path_buf(),
            text: text.clone(),
        });

        let cached = self
            .cache
            .as_deref()
            .and_then(|cache| cache.modules.get(path))
            .filter(|entry| entry.module.source_id == source_id && entry.text == text);
        let mut module = if let Some(entry) = cached {
            entry.module.clone()
        } else {
            let tokens = lex(source_id, &text).map_err(CompileError::one)?;
            let module = parse(tokens).map_err(CompileError::one)?;
            if let Some(cache) = self.cache.as_deref_mut() {
                cache.modules.insert(
                    path.to_path_buf(),
                    CachedModule {
                        text: text.clone(),
                        module: module.clone(),
                    },
                );
            }
            module
        };
        if path == Path::new(OS_PATH) || text == OS_SOURCE {
            // Async markers belong to the self-hosted compiler. They have no C binding.
            module.items.retain(|item| {
                !matches!(item, Item::Function(decl) if decl.external && decl.link_name.is_none())
            });
        }
        self.modules.push(Module {
            source_id,
            items: Vec::new(),
        });

        let mut seen_imports = HashMap::new();
        for item in &mut module.items {
            let Item::Import(import) = item else {
                continue;
            };
            for name in import.bindings.names() {
                if let Some(previous) = seen_imports.insert(name.name.clone(), name.span) {
                    return Err(CompileError::one(Diagnostic::new(
                        name.span,
                        format!(
                            "duplicate import `{}` in this module (first imported at {}:{})",
                            name.name, previous.line, previous.column
                        ),
                    )));
                }
            }
            if builtin_path(&import.module).is_none() && !is_relative_import(&import.module) {
                return Err(CompileError::one(Diagnostic::new(
                    import.module_span,
                    format!(
                        "unknown package `{}`; use `std`, `time`, `os`, `fs`, or a relative module path",
                        import.module
                    ),
                )));
            }
            let resolved = resolve_import(path, &import.module).ok_or_else(|| {
                CompileError::one(Diagnostic::new(
                    import.module_span,
                    format!(
                        "cannot resolve relative import `{}` from `{}`",
                        import.module,
                        path.display()
                    ),
                ))
            })?;
            let target = self.load_module(&resolved, Some(import.module_span))?;
            if import.module == STD_MODULE {
                self.std_module = Some(target);
            }
            import.target = Some(target);
        }

        module.source_id = source_id;
        self.modules[source_id] = module;
        self.states
            .insert(path.to_path_buf(), ModuleState::Loaded(source_id));
        Ok(source_id)
    }
}

pub fn resolve_input(path: &Path) -> Result<PathBuf, String> {
    let candidate = match path.extension() {
        Some(extension) if extension == "xts" => path.to_path_buf(),
        Some(_) => return Err("XTS source files must use the `.xts` extension".to_owned()),
        None => {
            let module = path.with_extension("xts");
            if module.is_file() {
                module
            } else {
                path.join("index.xts")
            }
        }
    };
    if !candidate.is_file() {
        return Err("file does not exist".to_owned());
    }
    fs::canonicalize(candidate).map_err(|error| error.to_string())
}

pub fn resolve_import(source_path: &Path, module: &str) -> Option<PathBuf> {
    if let Some(path) = builtin_path(module) {
        return Some(PathBuf::from(path));
    }
    if !is_relative_import(module) {
        return None;
    }
    resolve_input(&source_path.parent()?.join(module)).ok()
}

fn builtin_path(module: &str) -> Option<&'static str> {
    match module {
        STD_MODULE => Some(STD_PATH),
        "time" => Some(TIME_PATH),
        "os" => Some(OS_PATH),
        "fs" => Some(FS_PATH),
        _ => None,
    }
}

fn is_relative_import(module: &str) -> bool {
    module.starts_with("./") || module.starts_with("../")
}

// The bootstrap subset excludes APIs that require self-hosted collection
// types and native host bindings. Keep its low-level implementation shared.
fn seed_module(source: &str) -> String {
    let mut result = String::new();
    let mut include = true;
    for line in source.lines() {
        match line {
            "// Self-hosted XTS extensions" => include = false,
            "// End self-hosted extensions" => include = true,
            _ if include => {
                result.push_str(line);
                result.push('\n');
            }
            _ => {}
        }
    }
    assert!(include, "unterminated self-hosted section");
    result
}

pub(crate) fn read_module_source(path: &Path) -> std::io::Result<String> {
    if path == Path::new(STD_PATH) {
        Ok(STD_SOURCE.to_owned())
    } else if path == Path::new(TIME_PATH) {
        Ok(TIME_SOURCE.to_owned())
    } else if path == Path::new(OS_PATH) {
        Ok(seed_module(OS_SOURCE))
    } else if path == Path::new(FS_PATH) {
        Ok(seed_module(FS_SOURCE))
    } else {
        fs::read_to_string(path)
    }
}

#[cfg(test)]
mod tests {
    use std::fs;
    use std::path::PathBuf;
    use std::sync::atomic::{AtomicU64, Ordering};
    use std::time::{SystemTime, UNIX_EPOCH};

    use super::{LoadCache, load, load_cached, resolve_import};

    static NEXT_TEMP: AtomicU64 = AtomicU64::new(0);

    fn temporary_directory(name: &str) -> PathBuf {
        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let sequence = NEXT_TEMP.fetch_add(1, Ordering::Relaxed);
        let directory = std::env::temp_dir().join(format!(
            "xtsc-loader-{name}-{}-{nonce}-{sequence}",
            std::process::id()
        ));
        fs::create_dir_all(&directory).unwrap();
        directory
    }

    #[test]
    fn loads_relative_modules() {
        let directory = temporary_directory("relative");
        fs::write(
            directory.join("main.xts"),
            "import { answer } from \"./answer\"; fn main(): i32 { return answer(); }",
        )
        .unwrap();
        fs::write(
            directory.join("answer.xts"),
            "export fn answer(): i32 { return 42; }",
        )
        .unwrap();
        let unit = load(&directory.join("main")).unwrap();
        assert_eq!(unit.modules.len(), 2);
        assert_eq!(unit.root, 0);
        fs::remove_dir_all(directory).unwrap();
    }

    #[test]
    fn resolves_only_xts_sources() {
        let directory = temporary_directory("xts-only");
        let api = directory.join("api");
        fs::create_dir_all(&api).unwrap();
        let root = directory.join("main.xts");
        let implementation = "export fn answer(): i32 { return 42; }";
        for extension in ["tsr", "tsh", "ts", "sts"] {
            let filename = format!("answer.{extension}");
            let source = directory.join(&filename);
            fs::write(&source, implementation).unwrap();
            fs::write(api.join(format!("index.{extension}")), implementation).unwrap();
            assert!(load(&source).is_err());
            assert!(resolve_import(&root, &format!("./{filename}")).is_none());
        }
        fs::write(directory.join("answer"), implementation).unwrap();
        assert!(resolve_import(&root, "./answer").is_none());
        assert!(resolve_import(&root, "./api").is_none());
        fs::remove_dir_all(directory).unwrap();
    }

    #[test]
    fn resolves_directory_index_xts() {
        let directory = temporary_directory("xts-index");
        fs::create_dir_all(directory.join("api")).unwrap();
        fs::write(
            directory.join("main.xts"),
            "import { answer } from \"./api\"; fn main(): i32 { return answer(); }",
        )
        .unwrap();
        fs::write(
            directory.join("api/index.xts"),
            "export fn answer(): i32 { return 43; }",
        )
        .unwrap();

        let unit = load(&directory.join("main.xts")).unwrap();
        assert_eq!(unit.modules.len(), 2);
        assert!(unit.sources[1].path.ends_with("index.xts"));
        fs::remove_dir_all(directory).unwrap();
    }

    #[test]
    fn loads_xts_declarations_without_implementations() {
        let directory = temporary_directory("xts-declaration");
        fs::write(
            directory.join("native.xts"),
            "export declare fn answer(): i32;\n",
        )
        .unwrap();
        let unit = load(&directory.join("native.xts")).unwrap();
        assert_eq!(unit.modules.len(), 1);
        assert!(unit.modules[0].items.iter().any(|item| {
            matches!(
                item,
                crate::ast::Item::Function(declaration) if declaration.external
            )
        }));
        fs::remove_dir_all(directory).unwrap();
    }

    #[test]
    fn reuses_parsed_modules_and_reloads_changed_sources() {
        let directory = temporary_directory("cached-modules");
        fs::write(
            directory.join("main.xts"),
            "import { value } from \"./api\"; fn main(): i32 { return value(); }",
        )
        .unwrap();
        fs::write(
            directory.join("api.xts"),
            "import { leaf } from \"./leaf\"; export fn value(): i32 { return leaf(); }",
        )
        .unwrap();
        fs::write(
            directory.join("leaf.xts"),
            "export fn leaf(): i32 { return 1; }",
        )
        .unwrap();

        let root = directory.join("main.xts");
        let mut cache = LoadCache::default();
        let first = load_cached(&root, &mut cache).unwrap();
        assert_eq!(first.modules.len(), 3);

        fs::write(
            directory.join("leaf.xts"),
            "export fn leaf(): i32 { return 2; }",
        )
        .unwrap();
        let second = load_cached(&root, &mut cache).unwrap();
        assert_eq!(
            second.sources[2].text,
            "export fn leaf(): i32 { return 2; }"
        );
        assert!(matches!(
            second.modules[2].items[0],
            crate::ast::Item::Function(ref declaration)
                if matches!(
                    declaration
                        .body
                        .as_ref()
                        .and_then(|body| body.statements.first())
                        .map(|statement| &statement.kind),
                    Some(crate::ast::StmtKind::Return(Some(expression)))
                        if matches!(expression.kind, crate::ast::ExprKind::Number(2.0))
                )
        ));

        fs::write(
            directory.join("api.xts"),
            "import { other } from \"./other\"; export fn value(): i32 { return other(); }",
        )
        .unwrap();
        fs::write(
            directory.join("other.xts"),
            "export fn other(): i32 { return 3; }",
        )
        .unwrap();
        let third = load_cached(&root, &mut cache).unwrap();
        assert_eq!(third.modules.len(), 3);
        assert!(third.sources[2].path.ends_with("other.xts"));
        assert_eq!(
            third
                .modules
                .iter()
                .flat_map(|module| &module.items)
                .filter_map(|item| match item {
                    crate::ast::Item::Import(import) => Some(import.target.unwrap()),
                    _ => None,
                })
                .collect::<Vec<_>>(),
            vec![1, 2]
        );
        fs::remove_dir_all(directory).unwrap();
    }

    #[test]
    fn rejects_implicit_externs_in_sources() {
        let directory = temporary_directory("declaration-rules");
        let implementation = directory.join("signature.xts");
        for signature in [
            "export fn answer(): i32;",
            "export fn answer(): i32 from \"native_answer\";",
        ] {
            fs::write(&implementation, signature).unwrap();
            let error = load(&implementation).unwrap_err();
            assert!(
                error.error.diagnostics[0]
                    .message
                    .contains("without a body needs `declare fn`")
            );
        }
        fs::remove_dir_all(directory).unwrap();
    }
}
