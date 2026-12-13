use std::collections::{BTreeSet, HashMap};
use std::ffi::OsString;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, ExitStatus};
use std::time::Instant;
use std::time::{SystemTime, UNIX_EPOCH};

use crate::cache::{Cache, DependencyRecord, DirectoryRecord, KeyOptions};
use crate::codegen;
use crate::diagnostic::{Diagnostic, SourceFile};
use crate::loader::{LoadCache, load, load_cached};
use crate::typecheck;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Emit {
    Executable,
    Object,
    Dylib,
    C,
    Declaration,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Optimization {
    Debug,
    Release,
}

#[derive(Clone, Debug)]
pub struct BuildOptions {
    pub input: PathBuf,
    pub output: PathBuf,
    pub emit: Emit,
    pub optimization: Optimization,
    pub keep_c: bool,
    pub compiler: String,
    pub verbose: bool,
    pub cache: bool,
    pub cache_dir: Option<PathBuf>,
}

#[derive(Clone, Debug)]
pub struct BuildResult {
    pub output: PathBuf,
    pub header: Option<PathBuf>,
    pub c_source: Option<PathBuf>,
    pub cached: bool,
}

#[derive(Clone, Debug)]
pub struct DriverError {
    pub message: String,
}

#[derive(Clone, Debug)]
pub struct CheckedProgram {
    pub program: typecheck::Program,
    pub sources: Vec<SourceFile>,
}

#[derive(Clone, Debug)]
pub struct CheckError {
    pub diagnostics: Vec<Diagnostic>,
    pub sources: Vec<SourceFile>,
}

pub struct CheckSession {
    cache: LoadCache,
    summaries: HashMap<PathBuf, typecheck::EditorSummary>,
}

#[derive(Clone, Debug)]
pub struct CheckHints {
    pub hints: Vec<typecheck::InferredLocal>,
    pub sources: Vec<SourceFile>,
    pub reused_functions: usize,
    pub function_count: usize,
    pub load_micros: u128,
    pub check_micros: u128,
}

impl Default for CheckSession {
    fn default() -> Self {
        Self::new()
    }
}

impl CheckSession {
    pub fn new() -> Self {
        Self {
            cache: LoadCache::default(),
            summaries: HashMap::new(),
        }
    }

    pub fn check_hints(&mut self, input: &Path) -> Result<CheckHints, CheckError> {
        let load_started = Instant::now();
        let unit = load_cached(input, &mut self.cache).map_err(|error| CheckError {
            diagnostics: error.error.diagnostics,
            sources: error.sources,
        })?;
        let load_micros = load_started.elapsed().as_micros();
        let check_started = Instant::now();
        let root = unit.sources[unit.root].path.clone();
        let previous = self.summaries.get(&root);
        let checked = match typecheck::check_editor(&unit, previous) {
            Ok(checked) => checked,
            Err(error) => {
                return Err(CheckError {
                    diagnostics: error.diagnostics,
                    sources: unit.sources,
                });
            }
        };
        let reused_functions = checked.reused_functions;
        let function_count = checked.total_functions;
        let hints = checked.hints;
        self.summaries.insert(root, checked.summary);
        let check_micros = check_started.elapsed().as_micros();
        Ok(CheckHints {
            hints,
            sources: unit.sources,
            reused_functions,
            function_count,
            load_micros,
            check_micros,
        })
    }
}

#[derive(Clone, Debug)]
struct BuildCacheState {
    cache: Cache,
    key: String,
    compiler_identity: String,
    include_directories: Vec<DirectoryRecord>,
}

impl DriverError {
    fn new(message: impl Into<String>) -> Self {
        Self {
            message: message.into(),
        }
    }
}

pub fn check(input: &Path) -> Result<CheckedProgram, CheckError> {
    check_loaded(load(input))
}

fn check_loaded(
    loaded: Result<crate::loader::CompilationUnit, crate::loader::LoadError>,
) -> Result<CheckedProgram, CheckError> {
    let unit = loaded.map_err(|error| CheckError {
        diagnostics: error.error.diagnostics,
        sources: error.sources,
    })?;
    match typecheck::check(&unit, typecheck::EntryPolicy::None) {
        Ok(program) => Ok(CheckedProgram {
            program,
            sources: unit.sources,
        }),
        Err(error) => Err(CheckError {
            diagnostics: error.diagnostics,
            sources: unit.sources,
        }),
    }
}

pub fn compile_and_run(
    mut options: BuildOptions,
    arguments: &[OsString],
) -> Result<ExitStatus, DriverError> {
    let directory = TemporaryDirectory(temp_directory("run")?);
    options.output = directory.0.join(if cfg!(windows) {
        "program.exe"
    } else {
        "program"
    });
    options.emit = Emit::Executable;
    let result = compile(&options)?;
    Command::new(&result.output)
        .args(arguments)
        .status()
        .map_err(|error| {
            DriverError::new(format!("cannot run `{}`: {error}", result.output.display()))
        })
}

pub fn compile(options: &BuildOptions) -> Result<BuildResult, DriverError> {
    let unit = load(&options.input)
        .map_err(|error| DriverError::new(error.error.render(&error.sources)))?;
    let output = absolute_path(&options.output);

    if options.emit == Emit::Declaration {
        if output
            .extension()
            .is_none_or(|extension| extension != "xts")
        {
            return Err(DriverError::new(format!(
                "declaration output `{}` must use the `.xts` extension",
                output.display()
            )));
        }
        let destination = fs::canonicalize(&output).unwrap_or_else(|_| output.clone());
        if unit
            .sources
            .iter()
            .any(|source| paths_collide(&source.path, &destination))
        {
            return Err(DriverError::new(format!(
                "declaration output `{}` would overwrite a source file; choose a different output path",
                output.display()
            )));
        }
        let program = typecheck::check(&unit, typecheck::EntryPolicy::None)
            .map_err(|error| DriverError::new(error.render(&unit.sources)))?;
        let declaration = codegen::generate_declaration(&program)
            .map_err(|error| DriverError::new(error.render(&unit.sources)))?;
        atomic_write(&output, declaration.as_bytes())?;
        return Ok(BuildResult {
            output,
            header: None,
            c_source: None,
            cached: false,
        });
    }

    let cache_state = if options.cache {
        build_cache_state(options, &unit)
    } else {
        None
    };
    if let Some(state) = &cache_state {
        let cache = &state.cache;
        let key = &state.key;
        let require_c_source = options.keep_c && options.emit != Emit::C;
        if let Some(entry) = cache.lookup(key, require_c_source) {
            let header_path = entry.has_header().then(|| output.with_extension("h"));
            let kept_c_path =
                (options.keep_c && options.emit != Emit::C).then(|| output.with_extension("c"));
            validate_derived_outputs(&output, header_path.as_deref(), kept_c_path.as_deref())?;
            let restore_c_source = options.keep_c && options.emit != Emit::C;
            let stale_header = stale_generated_header(&output, header_path.is_some())?;
            match cache.restore(&entry, &output, restore_c_source, stale_header.as_deref()) {
                Ok(restored) => {
                    if options.verbose {
                        eprintln!("xtsc: build cache hit ({key})");
                    }
                    let c_source = if options.emit == Emit::C {
                        Some(output.clone())
                    } else {
                        restored.c_source
                    };
                    return Ok(BuildResult {
                        output,
                        header: restored.header,
                        c_source,
                        cached: true,
                    });
                }
                Err(error) => cache.report_fallback("restore", &error),
            }
        } else if options.verbose {
            eprintln!("xtsc: build cache miss ({key})");
        }
    }

    let entry_policy = match options.emit {
        Emit::Executable => typecheck::EntryPolicy::Required,
        Emit::C => typecheck::EntryPolicy::Optional,
        Emit::Object | Emit::Dylib | Emit::Declaration => typecheck::EntryPolicy::None,
    };
    let program = typecheck::check(&unit, entry_policy)
        .map_err(|error| DriverError::new(error.render(&unit.sources)))?;
    let (source, header) = codegen::generate_artifacts(&program, &unit.sources)
        .map_err(|error| DriverError::new(error.render(&unit.sources)))?;

    if let Some(parent) = output.parent()
        && !parent.as_os_str().is_empty()
    {
        fs::create_dir_all(parent).map_err(|error| {
            DriverError::new(format!(
                "cannot create output directory `{}`: {error}",
                parent.display()
            ))
        })?;
    }

    let has_exports = program
        .functions
        .iter()
        .any(typecheck::Function::native_export);
    let header_path = has_exports.then(|| output.with_extension("h"));
    let kept_c_path =
        (options.keep_c && options.emit != Emit::C).then(|| output.with_extension("c"));
    validate_derived_outputs(&output, header_path.as_deref(), kept_c_path.as_deref())?;

    if options.emit == Emit::C {
        let output_parent = output
            .parent()
            .filter(|parent| !parent.as_os_str().is_empty())
            .unwrap_or_else(|| Path::new("."));
        let staging_directory = unique_output_staging_directory(output_parent)?;
        let _staging = TemporaryDirectory(staging_directory.clone());
        let staged_output = staging_directory.join("output.c");
        fs::write(&staged_output, source.as_bytes()).map_err(|error| {
            DriverError::new(format!(
                "cannot stage generated C source `{}`: {error}",
                staged_output.display()
            ))
        })?;
        let mut publications = Vec::new();
        if let Some(path) = &header_path {
            let staged_header = staging_directory.join("header.h");
            fs::write(&staged_header, header.as_bytes()).map_err(|error| {
                DriverError::new(format!(
                    "cannot stage generated header `{}`: {error}",
                    staged_header.display()
                ))
            })?;
            publications.push((staged_header, path.clone()));
        }
        let stale_header = stale_generated_header(&output, header_path.is_some())?;
        let removals = stale_header.into_iter().collect::<Vec<_>>();
        publications.push((staged_output, output.clone()));
        crate::cache::publish_files(&publications, &removals).map_err(|error| {
            DriverError::new(format!(
                "cannot publish generated C sources for `{}`: {error}",
                output.display()
            ))
        })?;
        store_cache(
            &cache_state,
            &output,
            None,
            has_exports.then_some(header.as_bytes()),
            Some((&[], &[])),
        );
        return Ok(BuildResult {
            output: output.clone(),
            header: header_path,
            c_source: Some(output),
            cached: false,
        });
    }

    let temporary_directory = TemporaryDirectory(temp_directory("build")?);
    let c_path = temporary_directory.0.join("program.c");
    let dependency_path = temporary_directory.0.join("program.d");
    fs::write(&c_path, source.as_bytes()).map_err(|error| {
        DriverError::new(format!(
            "cannot write generated C source `{}`: {error}",
            c_path.display()
        ))
    })?;

    let output_parent = output
        .parent()
        .filter(|parent| !parent.as_os_str().is_empty())
        .unwrap_or_else(|| Path::new("."));
    let staging_directory = unique_output_staging_directory(output_parent)?;
    let _staging = TemporaryDirectory(staging_directory.clone());
    let preflight = if cache_state.is_some() {
        match preflight_dependencies(options, &c_path, &temporary_directory.0.join("preflight.d")) {
            Ok(preflight) => Some(preflight),
            Err(error) => {
                if options.verbose {
                    eprintln!(
                        "xtsc: cannot snapshot C header dependencies before compilation, skipping cache store: {error}"
                    );
                }
                None
            }
        }
    } else {
        None
    };
    let mut temporary_output = staging_directory.join(
        output
            .file_name()
            .map(|name| name.to_string_lossy().into_owned())
            .unwrap_or_else(|| "output".to_owned()),
    );
    // MinGW appends .exe to an extensionless linker output. Give the staged
    // file an explicit suffix and publish it under the caller's exact name.
    if cfg!(windows) && options.emit == Emit::Executable && temporary_output.extension().is_none() {
        temporary_output.set_extension("exe");
    }
    let mut command = Command::new(&options.compiler);
    configure_compiler(&mut command, options);
    command
        .arg("-MD")
        .arg("-MF")
        .arg(&dependency_path)
        .arg(&c_path)
        .arg("-o")
        .arg(&temporary_output);
    if options.emit == Emit::Object {
        command.arg("-c");
    } else {
        if cfg!(windows) && options.emit == Emit::Dylib {
            command.arg("-shared");
        } else if options.emit == Emit::Dylib {
            command.arg("-dynamiclib").arg("-fPIC");
            command
                .arg("-install_name")
                .arg(dylib_install_name(&output));
        }
        if cfg!(windows) {
            command.arg("-Wl,--no-insert-timestamp,--stack,16777216");
        } else {
            command.arg("-lm");
        }
    }
    let result = command.output().map_err(|error| {
        DriverError::new(format!(
            "cannot run C compiler `{}`: {error}",
            options.compiler
        ))
    })?;
    if !result.status.success() {
        let stderr = String::from_utf8_lossy(&result.stderr);
        return Err(DriverError::new(format!(
            "C compiler failed with status {}\n{}",
            result.status,
            stderr.trim_end()
        )));
    }
    if options.verbose && !result.stderr.is_empty() {
        eprint!("{}", String::from_utf8_lossy(&result.stderr));
    }
    let mut publications = Vec::new();
    if let Some(path) = &header_path {
        let staged_header = staging_directory.join("generated.h");
        fs::write(&staged_header, header.as_bytes()).map_err(|error| {
            DriverError::new(format!(
                "cannot stage generated header `{}`: {error}",
                staged_header.display()
            ))
        })?;
        publications.push((staged_header, path.clone()));
    }
    if let Some(path) = &kept_c_path {
        let staged_c = staging_directory.join("generated.c");
        fs::write(&staged_c, source.as_bytes()).map_err(|error| {
            DriverError::new(format!(
                "cannot stage generated C source `{}`: {error}",
                staged_c.display()
            ))
        })?;
        publications.push((staged_c, path.clone()));
    }
    let stale_header = stale_generated_header(&output, header_path.is_some())?;
    let removals = stale_header.into_iter().collect::<Vec<_>>();
    publications.push((temporary_output, output.clone()));
    crate::cache::publish_files(&publications, &removals).map_err(|error| {
        DriverError::new(format!(
            "cannot publish build outputs for `{}`: {error}",
            output.display()
        ))
    })?;
    let cache_inputs = cache_inputs_after_compile(
        options,
        cache_state.as_ref(),
        &c_path,
        &dependency_path,
        preflight.as_ref(),
    );
    store_cache(
        &cache_state,
        &output,
        options.keep_c.then_some(source.as_bytes()),
        has_exports.then_some(header.as_bytes()),
        cache_inputs,
    );
    Ok(BuildResult {
        output,
        header: header_path,
        c_source: kept_c_path,
        cached: false,
    })
}

#[derive(Clone, Debug)]
struct DependencyPreflight {
    paths: Vec<PathBuf>,
    records: Vec<DependencyRecord>,
}

fn configure_compiler(command: &mut Command, options: &BuildOptions) {
    command
        .arg("-std=c11")
        .arg("-fno-fast-math")
        .arg("-ffp-contract=off")
        .arg("-Wall")
        .arg("-Wextra")
        .arg("-Wno-unused-function")
        .arg("-Wno-unused-parameter")
        .arg("-fvisibility=hidden")
        .arg(match options.optimization {
            Optimization::Debug => "-O0",
            Optimization::Release => "-O2",
        });
}

fn preflight_dependencies(
    options: &BuildOptions,
    c_path: &Path,
    dependency_path: &Path,
) -> std::io::Result<DependencyPreflight> {
    let mut command = Command::new(&options.compiler);
    configure_compiler(&mut command, options);
    command
        .arg("-M")
        .arg("-MF")
        .arg(dependency_path)
        .arg(c_path);
    let result = command.output()?;
    if !result.status.success() {
        return Err(std::io::Error::other(format!(
            "C compiler preprocessing failed with status {}: {}",
            result.status,
            String::from_utf8_lossy(&result.stderr).trim_end()
        )));
    }
    let paths = read_dependencies(dependency_path, c_path)?;
    reject_volatile_predefined_macros(c_path, &paths)?;
    if let Some(compiler) = resolved_compiler_path(&options.compiler) {
        let configuration = compiler_configuration_directories(&compiler);
        reject_volatile_macros_in_configuration(&configuration)?;
    }
    let records = crate::cache::snapshot_dependencies(&paths)?;
    Ok(DependencyPreflight { paths, records })
}

fn reject_volatile_predefined_macros(
    generated_c: &Path,
    dependencies: &[PathBuf],
) -> std::io::Result<()> {
    for path in std::iter::once(generated_c).chain(dependencies.iter().map(PathBuf::as_path)) {
        if contains_any_token(
            path,
            &[b"__TIME__", b"__DATE__", b"__TIMESTAMP__", b"__BASE_FILE__"],
        )? {
            return Err(std::io::Error::other(format!(
                "cache input `{}` uses a volatile predefined macro",
                path.display()
            )));
        }
    }
    Ok(())
}

fn contains_any_token(path: &Path, tokens: &[&[u8]]) -> std::io::Result<bool> {
    use std::io::Read;

    let mut file = fs::File::open(path)?;
    let mut buffer = [0_u8; 64 * 1024];
    let mut carry = Vec::new();
    let longest = tokens.iter().map(|token| token.len()).max().unwrap_or(0);
    loop {
        let read = file.read(&mut buffer)?;
        if read == 0 {
            return Ok(false);
        }
        let mut bytes = Vec::with_capacity(carry.len() + read);
        bytes.extend_from_slice(&carry);
        bytes.extend_from_slice(&buffer[..read]);
        if tokens.iter().any(|token| {
            bytes
                .windows(token.len())
                .any(|candidate| candidate == *token)
        }) {
            return Ok(true);
        }
        let retained = longest.saturating_sub(1).min(bytes.len());
        carry.clear();
        carry.extend_from_slice(&bytes[bytes.len() - retained..]);
    }
}

fn reject_volatile_macros_in_configuration(directories: &[PathBuf]) -> std::io::Result<()> {
    let mut visited = BTreeSet::new();
    for directory in directories {
        reject_volatile_macros_in_directory(directory, &mut visited)?;
    }
    Ok(())
}

fn reject_volatile_macros_in_directory(
    directory: &Path,
    visited: &mut BTreeSet<PathBuf>,
) -> std::io::Result<()> {
    match fs::metadata(directory) {
        Ok(metadata) if metadata.is_dir() => {}
        Ok(_) => {
            return Err(std::io::Error::new(
                std::io::ErrorKind::InvalidData,
                format!(
                    "compiler configuration path `{}` is not a directory",
                    directory.display()
                ),
            ));
        }
        Err(error)
            if matches!(
                error.kind(),
                std::io::ErrorKind::NotFound | std::io::ErrorKind::NotADirectory
            ) =>
        {
            return Ok(());
        }
        Err(error) => return Err(error),
    }
    let canonical = fs::canonicalize(directory)?;
    if !visited.insert(canonical.clone()) {
        return Ok(());
    }
    for entry in fs::read_dir(&canonical)? {
        let entry = entry?;
        let path = entry.path();
        let metadata = fs::metadata(&path)?;
        if metadata.is_dir() {
            reject_volatile_macros_in_directory(&path, visited)?;
        } else if metadata.is_file()
            && contains_any_token(
                &path,
                &[b"__TIME__", b"__DATE__", b"__TIMESTAMP__", b"__BASE_FILE__"],
            )?
        {
            return Err(std::io::Error::other(format!(
                "compiler configuration `{}` uses a volatile predefined macro",
                path.display()
            )));
        }
    }
    Ok(())
}

fn cache_inputs_after_compile<'a>(
    options: &BuildOptions,
    cache_state: Option<&'a BuildCacheState>,
    c_path: &Path,
    dependency_path: &Path,
    preflight: Option<&'a DependencyPreflight>,
) -> Option<(&'a [DependencyRecord], &'a [DirectoryRecord])> {
    let state = cache_state?;
    let preflight = preflight?;
    let dependencies = match read_dependencies(dependency_path, c_path) {
        Ok(dependencies) => dependencies,
        Err(error) => {
            if options.verbose {
                eprintln!(
                    "xtsc: cannot record C header dependencies, skipping cache store: {error}"
                );
            }
            return None;
        }
    };
    if dependencies != preflight.paths {
        if options.verbose {
            eprintln!(
                "xtsc: C header dependency set changed during compilation, skipping cache store"
            );
        }
        return None;
    }
    match crate::cache::snapshot_dependencies(&preflight.paths) {
        Ok(current) if current == preflight.records => {}
        Ok(_) => {
            if options.verbose {
                eprintln!(
                    "xtsc: C header contents changed during compilation, skipping cache store"
                );
            }
            return None;
        }
        Err(error) => {
            if options.verbose {
                eprintln!(
                    "xtsc: cannot verify C header dependencies after compilation, skipping cache store: {error}"
                );
            }
            return None;
        }
    }
    match crate::cache::include_directories_unchanged(&state.include_directories) {
        Ok(true) => {}
        Ok(false) => {
            if options.verbose {
                eprintln!(
                    "xtsc: include search directories changed during compilation, skipping cache store"
                );
            }
            return None;
        }
        Err(error) => {
            if options.verbose {
                eprintln!(
                    "xtsc: cannot verify include search directories after compilation, skipping cache store: {error}"
                );
            }
            return None;
        }
    }
    match compiler_identity(&options.compiler) {
        Ok(current) if current == state.compiler_identity => {}
        Ok(_) => {
            if options.verbose {
                eprintln!(
                    "xtsc: C compiler configuration changed during compilation, skipping cache store"
                );
            }
            return None;
        }
        Err(error) => {
            if options.verbose {
                eprintln!(
                    "xtsc: cannot verify C compiler configuration after compilation, skipping cache store: {error}"
                );
            }
            return None;
        }
    }
    Some((
        preflight.records.as_slice(),
        state.include_directories.as_slice(),
    ))
}

fn build_cache_state(
    options: &BuildOptions,
    unit: &crate::loader::CompilationUnit,
) -> Option<BuildCacheState> {
    if let Some(reason) = custom_link_inputs() {
        if options.verbose {
            eprintln!(
                "xtsc: build cache disabled because custom link inputs are active ({reason})"
            );
        }
        return None;
    }
    let umask = match crate::cache::process_umask() {
        Ok(umask) => umask,
        Err(error) => {
            if options.verbose {
                eprintln!(
                    "xtsc: cannot determine the process umask, compiling without cache: {error}"
                );
            }
            return None;
        }
    };
    let root = options
        .cache_dir
        .clone()
        .unwrap_or_else(crate::cache::default_directory);
    if let Err(error) = crate::cache::prepare_root(&root) {
        if options.verbose {
            eprintln!(
                "xtsc: cannot prepare build cache directory `{}`, compiling without cache: {error}",
                root.display()
            );
        }
        return None;
    }
    let compiler_identity = match compiler_identity(&options.compiler) {
        Ok(identity) => identity,
        Err(error) => {
            if options.verbose {
                eprintln!(
                    "xtsc: cannot identify C compiler `{}` for cache key, compiling without cache: {error}",
                    options.compiler
                );
            }
            return None;
        }
    };
    let compiler_version = match cached_compiler_version(
        &root,
        &options.compiler,
        &compiler_identity,
    ) {
        Ok(version) => version,
        Err(error) => {
            if options.verbose {
                eprintln!(
                    "xtsc: cannot query C compiler `{}` for cache key, compiling without cache: {error}",
                    options.compiler
                );
            }
            return None;
        }
    };
    let executable_identity = crate::cache::executable_identity();
    let install_name = (options.emit == Emit::Dylib).then(|| dylib_install_name(&options.output));
    let executable_identifier = (cfg!(target_os = "macos") && options.emit == Emit::Executable)
        .then(|| executable_identifier(&options.output));
    let environment_fingerprint =
        crate::cache::environment_fingerprint(crate::cache::BUILD_ENVIRONMENT_VARIABLES);
    let include_directories = match crate::cache::include_search_directories()
        .and_then(|directories| crate::cache::snapshot_include_directories(&directories))
    {
        Ok(directories) => directories,
        Err(error) => {
            if options.verbose {
                eprintln!(
                    "xtsc: cannot snapshot include search directories, compiling without cache: {error}"
                );
            }
            return None;
        }
    };
    let key = Cache::key(
        &unit.sources,
        unit.root,
        &KeyOptions {
            emit: emit_name(options.emit),
            optimization: optimization_name(options.optimization),
            keep_c: options.keep_c,
            install_name: install_name.as_deref(),
            executable_identifier: executable_identifier.as_deref(),
            compiler: &options.compiler,
            compiler_identity: &compiler_identity,
            compiler_version: &compiler_version,
            executable_identity: &executable_identity,
            environment_fingerprint: &environment_fingerprint,
            umask,
        },
    );
    Some(BuildCacheState {
        cache: Cache::new(root, options.verbose),
        key,
        compiler_identity,
        include_directories,
    })
}

fn custom_link_inputs() -> Option<String> {
    for name in ["LIBRARY_PATH", "COMPILER_PATH", "CCC_OVERRIDE_OPTIONS"] {
        if std::env::var_os(name).is_some_and(|value| !value.is_empty()) {
            return Some(name.to_owned());
        }
    }
    None
}

fn store_cache(
    cache_state: &Option<BuildCacheState>,
    artifact: &Path,
    c_source: Option<&[u8]>,
    header: Option<&[u8]>,
    inputs: Option<(&[DependencyRecord], &[DirectoryRecord])>,
) {
    let Some(state) = cache_state else {
        return;
    };
    let Some((dependencies, include_directories)) = inputs else {
        return;
    };
    if let Err(error) = state.cache.store(
        &state.key,
        artifact,
        c_source,
        header,
        dependencies,
        include_directories,
    ) {
        state.cache.report_fallback("store", &error);
    }
}

fn read_dependencies(dependency_path: &Path, generated_c: &Path) -> std::io::Result<Vec<PathBuf>> {
    let text = fs::read_to_string(dependency_path)?;
    let mut normalized = text.replace("\\\r\n", " ").replace("\\\n", " ");
    if cfg!(windows) && normalized.ends_with("\r\n") {
        normalized.truncate(normalized.len() - 2);
    } else if normalized.ends_with('\n') {
        normalized.pop();
    }
    if normalized.contains('\r') || normalized.contains('\n') {
        return Err(std::io::Error::new(
            std::io::ErrorKind::InvalidData,
            "dependency path contains an unescaped line break",
        ));
    }
    let separator = normalized
        .char_indices()
        .find_map(|(index, character)| {
            let is_separator = character == ':'
                && normalized[index + 1..]
                    .chars()
                    .next()
                    .is_none_or(char::is_whitespace);
            is_separator.then_some(index)
        })
        .ok_or_else(|| {
            std::io::Error::new(std::io::ErrorKind::InvalidData, "missing make target")
        })?;
    let generated_c = fs::canonicalize(generated_c).unwrap_or_else(|_| generated_c.to_path_buf());
    let mut dependencies = BTreeSet::new();
    let mut current = String::new();
    let mut characters = normalized[separator + 1..].chars().peekable();
    while let Some(character) = characters.next() {
        if character == '\\' && cfg!(windows) && !matches!(characters.peek(), Some(' ' | '#')) {
            // Clang writes Windows path separators literally, even for UNC paths.
            current.push(character);
        } else if character == '\\' {
            let Some(escaped) = characters.next() else {
                return Err(std::io::Error::new(
                    std::io::ErrorKind::InvalidData,
                    "trailing dependency escape",
                ));
            };
            current.push(escaped);
        } else if character == '$' {
            if characters.peek() == Some(&'$') {
                characters.next();
            }
            current.push('$');
        } else if character == ' ' {
            if !current.is_empty() {
                let path = PathBuf::from(std::mem::take(&mut current));
                push_dependency(path, &mut dependencies, &generated_c)?;
            }
        } else {
            current.push(character);
        }
    }
    if !current.is_empty() {
        let path = PathBuf::from(current);
        push_dependency(path, &mut dependencies, &generated_c)?;
    }
    Ok(dependencies.into_iter().collect())
}

fn push_dependency(
    path: PathBuf,
    dependencies: &mut BTreeSet<PathBuf>,
    generated_c: &Path,
) -> std::io::Result<()> {
    let declared = absolute_path(&path);
    let resolved = fs::canonicalize(&declared).map_err(|error| {
        std::io::Error::new(
            std::io::ErrorKind::InvalidData,
            format!(
                "cannot resolve dependency `{}`: {error}",
                declared.display()
            ),
        )
    })?;
    if resolved != generated_c {
        dependencies.insert(declared);
    }
    Ok(())
}

fn query_compiler_version(compiler: &str) -> std::io::Result<String> {
    let result = Command::new(compiler).arg("--version").output()?;
    if !result.status.success() {
        return Err(std::io::Error::other(format!(
            "`{compiler} --version` exited with {}",
            result.status
        )));
    }
    let mut version = String::from_utf8_lossy(&result.stdout).into_owned();
    version.push('\n');
    version.push_str(&String::from_utf8_lossy(&result.stderr));
    Ok(version)
}

fn cached_compiler_version(
    cache_root: &Path,
    compiler: &str,
    compiler_identity: &str,
) -> std::io::Result<String> {
    let key = crate::cache::digest_fields(&[
        b"xtsc-toolchain-version-v1",
        compiler.as_bytes(),
        compiler_identity.as_bytes(),
    ]);
    let path = cache_root.join("toolchains").join(key).join("version.txt");
    if let Ok(version) = fs::read_to_string(&path)
        && !version.trim().is_empty()
    {
        return Ok(version);
    }
    let version = query_compiler_version(compiler)?;
    let _ = atomic_write(&path, version.as_bytes());
    Ok(version)
}

fn compiler_identity(compiler: &str) -> std::io::Result<String> {
    let Some(canonical) = resolved_compiler_path(compiler) else {
        return Err(std::io::Error::new(
            std::io::ErrorKind::NotFound,
            format!("cannot resolve compiler `{compiler}`"),
        ));
    };
    let mut identity = canonical.to_string_lossy().into_owned();
    if let Ok(metadata) = fs::metadata(&canonical) {
        identity.push_str(&format!(":{}", metadata.len()));
        if let Ok(modified) = metadata.modified()
            && let Ok(duration) = modified.duration_since(UNIX_EPOCH)
        {
            identity.push_str(&format!(":{}", duration.as_nanos()));
        }
        if metadata.len() <= 1024 * 1024
            && let Ok(contents) = fs::read(&canonical)
        {
            identity.push_str(":sha256:");
            identity.push_str(&crate::cache::digest_fields(&[&contents]));
        }
    }
    identity.push_str(":config:");
    identity.push_str(&crate::cache::configuration_digest(
        &compiler_configuration_directories(&canonical),
    )?);
    if let Some(fingerprint) = std::env::var_os("XTSC_TOOLCHAIN_FINGERPRINT") {
        identity.push_str(":toolchain:");
        identity.push_str(&fingerprint.to_string_lossy());
    }
    Ok(identity)
}

fn resolved_compiler_path(compiler: &str) -> Option<PathBuf> {
    let mut configured = PathBuf::from(compiler);
    if cfg!(windows) && configured.extension().is_none() {
        configured.set_extension("exe");
    }
    let path = if configured.components().count() > 1 {
        Some(configured.to_path_buf())
    } else {
        std::env::var_os("PATH").and_then(|path| {
            std::env::split_paths(&path)
                .map(|directory| directory.join(&configured))
                .find(|candidate| candidate.is_file())
        })
    };
    path.map(|path| fs::canonicalize(&path).unwrap_or(path))
}

fn compiler_configuration_directories(compiler: &Path) -> Vec<PathBuf> {
    let mut directories = BTreeSet::new();
    if let Some(directory) = std::env::var_os("CLANG_CONFIG_FILE_SYSTEM_DIR")
        && !directory.is_empty()
    {
        directories.insert(PathBuf::from(directory));
    } else {
        for ancestor in compiler.ancestors() {
            directories.insert(ancestor.join("etc").join("clang"));
        }
        directories.insert(PathBuf::from("/etc/clang"));
    }
    if let Some(directory) = std::env::var_os("CLANG_CONFIG_FILE_USER_DIR")
        && !directory.is_empty()
    {
        directories.insert(PathBuf::from(directory));
    } else if let Some(config_home) = std::env::var_os("XDG_CONFIG_HOME")
        .filter(|value| !value.is_empty())
        .map(PathBuf::from)
        .or_else(|| {
            std::env::var_os("HOME")
                .filter(|value| !value.is_empty())
                .map(|home| PathBuf::from(home).join(".config"))
        })
    {
        directories.insert(config_home.join("clang"));
    }
    directories.into_iter().collect()
}

fn emit_name(emit: Emit) -> &'static str {
    match emit {
        Emit::Executable => "executable",
        Emit::Object => "object",
        Emit::Dylib => "dylib",
        Emit::C => "c",
        Emit::Declaration => "decl",
    }
}

fn dylib_install_name(output: &Path) -> String {
    format!(
        "@rpath/{}",
        output
            .file_name()
            .map(|name| name.to_string_lossy())
            .unwrap_or_else(|| "library".into())
    )
}

fn executable_identifier(output: &Path) -> String {
    output
        .file_name()
        .map(|name| name.to_string_lossy().into_owned())
        .unwrap_or_else(|| "a.out".to_owned())
}

fn optimization_name(optimization: Optimization) -> &'static str {
    match optimization {
        Optimization::Debug => "debug",
        Optimization::Release => "release",
    }
}

fn temp_directory(operation: &str) -> Result<PathBuf, DriverError> {
    let path = std::env::temp_dir().join(format!(
        "xtsc-{operation}-{}-{}",
        std::process::id(),
        timestamp_nonce()
    ));
    let builder = fs::DirBuilder::new();
    #[cfg(unix)]
    let builder = {
        use std::os::unix::fs::DirBuilderExt;
        let mut builder = builder;
        builder.mode(0o700);
        builder
    };
    builder.create(&path).map_err(|error| {
        DriverError::new(format!(
            "cannot create temporary directory `{}`: {error}",
            path.display()
        ))
    })?;
    Ok(path)
}

struct TemporaryDirectory(PathBuf);

impl Drop for TemporaryDirectory {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn timestamp_nonce() -> u128 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |duration| duration.as_nanos())
}

fn absolute_path(path: &Path) -> PathBuf {
    if path.is_absolute() {
        path.to_path_buf()
    } else {
        std::env::current_dir()
            .unwrap_or_else(|_| PathBuf::from("."))
            .join(path)
    }
}

fn stale_generated_header(output: &Path, has_header: bool) -> Result<Option<PathBuf>, DriverError> {
    if has_header {
        return Ok(None);
    }
    let path = output.with_extension("h");
    if paths_collide(&path, output) {
        return Ok(None);
    }
    let contents = match fs::read(&path) {
        Ok(contents) => contents,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(None),
        Err(error) => {
            return Err(DriverError::new(format!(
                "cannot inspect derived header `{}`: {error}",
                path.display()
            )));
        }
    };
    let text = String::from_utf8_lossy(&contents);
    if !text.contains("Generated by xtsc. Do not edit.") && !text.contains("#ifndef XTSC_API_") {
        return Ok(None);
    }
    Ok(Some(path))
}

fn validate_derived_outputs(
    output: &Path,
    header: Option<&Path>,
    kept_c: Option<&Path>,
) -> Result<(), DriverError> {
    if header.is_some_and(|path| paths_collide(path, output)) {
        return Err(DriverError::new(format!(
            "output `{}` collides with the generated API header; choose a different output extension",
            output.display()
        )));
    }
    if kept_c.is_some_and(|path| paths_collide(path, output)) {
        return Err(DriverError::new(format!(
            "output `{}` collides with the `--keep-c` generated source; choose a different output extension",
            output.display()
        )));
    }
    Ok(())
}

fn paths_collide(left: &Path, right: &Path) -> bool {
    if left == right {
        return true;
    }
    #[cfg(any(target_os = "macos", target_os = "windows"))]
    {
        left.to_string_lossy().to_lowercase() == right.to_string_lossy().to_lowercase()
    }
    #[cfg(not(any(target_os = "macos", target_os = "windows")))]
    {
        false
    }
}

fn unique_output_staging_directory(parent: &Path) -> Result<PathBuf, DriverError> {
    let directory = parent.join(format!(
        ".xtsc-output-{}-{}",
        std::process::id(),
        timestamp_nonce()
    ));
    fs::create_dir(&directory).map_err(|error| {
        DriverError::new(format!(
            "cannot create output staging directory `{}`: {error}",
            directory.display()
        ))
    })?;
    Ok(directory)
}

fn atomic_write(path: &Path, contents: &[u8]) -> Result<(), DriverError> {
    if let Some(parent) = path.parent()
        && !parent.as_os_str().is_empty()
    {
        fs::create_dir_all(parent).map_err(|error| {
            DriverError::new(format!(
                "cannot create directory `{}`: {error}",
                parent.display()
            ))
        })?;
    }
    let temporary = path.with_file_name(format!(
        ".{}.xtsc-{}-{}",
        path.file_name()
            .map(|name| name.to_string_lossy())
            .unwrap_or_else(|| "output".into()),
        std::process::id(),
        timestamp_nonce()
    ));
    fs::write(&temporary, contents).map_err(|error| {
        DriverError::new(format!(
            "cannot write temporary output `{}`: {error}",
            temporary.display()
        ))
    })?;
    replace_file(&temporary, path)
}

fn replace_file(from: &Path, to: &Path) -> Result<(), DriverError> {
    match fs::rename(from, to) {
        Ok(()) => Ok(()),
        Err(first_error) => {
            if to.exists() {
                fs::remove_file(to).map_err(|remove_error| {
                    DriverError::new(format!(
                        "cannot replace `{}`: {remove_error} (initial rename failed: {first_error})",
                        to.display()
                    ))
                })?;
                fs::rename(from, to).map_err(|error| {
                    DriverError::new(format!("cannot publish `{}`: {error}", to.display()))
                })
            } else {
                Err(DriverError::new(format!(
                    "cannot publish `{}`: {first_error}",
                    to.display()
                )))
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use std::fs;
    use std::path::Path;
    use std::time::{SystemTime, UNIX_EPOCH};

    use super::read_dependencies;

    #[test]
    fn parses_dependency_paths_with_spaces() {
        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let parent =
            std::env::temp_dir().join(format!("xtsc-depfile-test-{}-{nonce}", std::process::id()));
        fs::create_dir_all(&parent).unwrap();
        let root = fs::canonicalize(&parent).unwrap();
        let source = root.join("program.c");
        let header = root.join(if cfg!(windows) {
            "header with $dollar and space.h"
        } else {
            "header with \t tab, $dollar and space.h"
        });
        fs::write(&source, "").unwrap();
        fs::write(&header, "").unwrap();
        let dependency_path = root.join("program.d");
        let escape = |path: &Path| {
            path.to_string_lossy()
                .replace('$', "$$")
                .replace('#', "\\#")
                .replace(' ', "\\ ")
        };
        fs::write(
            &dependency_path,
            format!(
                "{}: {} {}\n",
                source.display(),
                escape(&source),
                escape(&header)
            ),
        )
        .unwrap();
        let dependencies = read_dependencies(&dependency_path, &source).unwrap();
        assert_eq!(dependencies, vec![header]);
        fs::remove_dir_all(parent).unwrap();
    }

    #[cfg(unix)]
    #[test]
    fn parses_make_targets_containing_colons() {
        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let parent =
            std::env::temp_dir().join(format!("xtsc-depfile-colon-{}-{nonce}", std::process::id()));
        let root = parent.join("target:directory");
        fs::create_dir_all(&root).unwrap();
        let source = root.join("program.c");
        let header = root.join("header.h");
        fs::write(&source, "").unwrap();
        fs::write(&header, "").unwrap();
        let dependency_path = root.join("program.d");
        fs::write(
            &dependency_path,
            format!(
                "{}: {} {}\n",
                source.with_extension("o").display(),
                source.display(),
                header.display()
            ),
        )
        .unwrap();
        let dependencies = read_dependencies(&dependency_path, &source).unwrap();
        assert_eq!(dependencies, vec![header]);
        fs::remove_dir_all(parent).unwrap();
    }

    #[cfg(unix)]
    #[test]
    fn rejects_unescaped_line_breaks_in_dependency_paths() {
        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let root = std::env::temp_dir().join(format!(
            "xtsc-depfile-line-breaks-{}-{nonce}",
            std::process::id()
        ));
        fs::create_dir_all(&root).unwrap();
        let source = root.join("program.c");
        let dependency_path = root.join("program.d");
        fs::write(&source, "").unwrap();
        for control in ['\r', '\n'] {
            fs::write(
                &dependency_path,
                format!(
                    "{}: {}header{control}name.h\n",
                    source.with_extension("o").display(),
                    root.display()
                ),
            )
            .unwrap();
            let error = read_dependencies(&dependency_path, &source).unwrap_err();
            assert_eq!(error.kind(), std::io::ErrorKind::InvalidData);
        }
        fs::remove_dir_all(root).unwrap();
    }
}
