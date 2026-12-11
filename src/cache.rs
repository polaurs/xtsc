use std::borrow::Cow;
use std::ffi::OsStr;
use std::fs;
use std::io;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

use crate::diagnostic::SourceFile;

const PROTOCOL_VERSION: &str = "xtsc-build-cache-v11";
const ARTIFACT_FILE: &str = "artifact";
const C_SOURCE_FILE: &str = "source.c";
const HEADER_FILE: &str = "header.h";
const MANIFEST_FILE: &str = "manifest";
const MANIFEST_HEADER: &str = "xtsc-cache-manifest-v6";

const INCLUDE_ENVIRONMENT_VARIABLES: &[&str] = &[
    "CPATH",
    "C_INCLUDE_PATH",
    "CPLUS_INCLUDE_PATH",
    "OBJC_INCLUDE_PATH",
    "OBJCPLUS_INCLUDE_PATH",
];

#[cfg(target_os = "macos")]
mod publish_signal_guard {
    use std::io;
    use std::os::raw::c_int;

    const SIG_BLOCK: c_int = 1;
    const SIG_SETMASK: c_int = 3;
    // Signal N occupies bit N-1 in the Darwin signal set: SIGINT (2) and SIGTERM (15),
    // plus SIGHUP (1), which is deferred alongside them during the cache critical section.
    const DEFERRED_SIGNALS: u32 = 1 | (1 << 1) | (1 << 14);

    #[repr(C)]
    #[derive(Default)]
    struct SigSet(u32);

    unsafe extern "C" {
        fn pthread_sigmask(how: c_int, set: *const SigSet, previous: *mut SigSet) -> c_int;
    }

    pub struct PublishSignalGuard {
        previous: SigSet,
        restored: bool,
    }

    impl PublishSignalGuard {
        pub fn new() -> io::Result<Self> {
            let blocked = SigSet(DEFERRED_SIGNALS);
            let mut previous = SigSet::default();
            let status = unsafe { pthread_sigmask(SIG_BLOCK, &blocked, &mut previous) };
            if status == 0 {
                Ok(Self {
                    previous,
                    restored: false,
                })
            } else {
                Err(io::Error::from_raw_os_error(status))
            }
        }

        pub fn restore(&mut self) -> io::Result<()> {
            if self.restored {
                return Ok(());
            }
            let status =
                unsafe { pthread_sigmask(SIG_SETMASK, &self.previous, std::ptr::null_mut()) };
            if status == 0 {
                self.restored = true;
                Ok(())
            } else {
                Err(io::Error::from_raw_os_error(status))
            }
        }
    }

    impl Drop for PublishSignalGuard {
        fn drop(&mut self) {
            let _ = self.restore();
        }
    }
}

#[cfg(not(target_os = "macos"))]
mod publish_signal_guard {
    use std::io;

    pub struct PublishSignalGuard;

    impl PublishSignalGuard {
        pub fn new() -> io::Result<Self> {
            Ok(Self)
        }

        pub fn restore(&mut self) -> io::Result<()> {
            Ok(())
        }
    }
}

pub const BUILD_ENVIRONMENT_VARIABLES: &[&str] = &[
    "CCC_OVERRIDE_OPTIONS",
    "CLANG_CONFIG_FILE_SYSTEM_DIR",
    "CLANG_CONFIG_FILE_USER_DIR",
    "PATH",
    "COMPILER_PATH",
    "LIBRARY_PATH",
    "SDKROOT",
    "DEVELOPER_DIR",
    "MACOSX_DEPLOYMENT_TARGET",
    "CPATH",
    "C_INCLUDE_PATH",
    "CPLUS_INCLUDE_PATH",
    "OBJC_INCLUDE_PATH",
    "OBJCPLUS_INCLUDE_PATH",
    "CC",
    "CFLAGS",
    "CPPFLAGS",
    "LDFLAGS",
    "SOURCE_DATE_EPOCH",
    "TZ",
    "ZERO_AR_DATE",
    "XTSC_TOOLCHAIN_FINGERPRINT",
];

static NEXT_TEMPORARY: AtomicU64 = AtomicU64::new(0);

#[derive(Debug)]
pub struct KeyOptions<'a> {
    pub emit: &'a str,
    pub optimization: &'a str,
    pub keep_c: bool,
    pub install_name: Option<&'a str>,
    pub executable_identifier: Option<&'a str>,
    pub compiler: &'a str,
    pub compiler_identity: &'a str,
    pub compiler_version: &'a str,
    pub executable_identity: &'a str,
    pub environment_fingerprint: &'a str,
    pub umask: u32,
}

#[derive(Clone, Debug)]
pub struct Cache {
    root: PathBuf,
    verbose: bool,
}

#[derive(Clone, Debug)]
pub struct Entry {
    directory: PathBuf,
    manifest: Manifest,
}

impl Entry {
    pub fn has_header(&self) -> bool {
        self.manifest.header.is_some()
    }
}

#[derive(Clone, Debug)]
pub struct Restored {
    pub header: Option<PathBuf>,
    pub c_source: Option<PathBuf>,
}

#[derive(Clone, Debug, Eq, PartialEq)]
struct FileRecord {
    sha256: String,
    length: u64,
    mode: Option<u32>,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct DependencyRecord {
    declared_path: PathBuf,
    resolved_path: PathBuf,
    file: FileRecord,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct DirectoryRecord {
    path: PathBuf,
    digest: String,
}

#[derive(Clone, Debug)]
struct Manifest {
    key: String,
    artifact: FileRecord,
    header: Option<FileRecord>,
    c_source: Option<FileRecord>,
    dependencies: Vec<DependencyRecord>,
    include_directories: Vec<DirectoryRecord>,
}

impl Cache {
    pub fn new(root: PathBuf, verbose: bool) -> Self {
        Self { root, verbose }
    }

    pub fn key(sources: &[SourceFile], root: usize, options: &KeyOptions<'_>) -> String {
        let mut hash = Sha256::new();
        field(&mut hash, PROTOCOL_VERSION.as_bytes());
        field(&mut hash, env!("CARGO_PKG_VERSION").as_bytes());
        field(&mut hash, std::env::consts::OS.as_bytes());
        field(&mut hash, std::env::consts::ARCH.as_bytes());
        field(&mut hash, options.emit.as_bytes());
        field(&mut hash, options.optimization.as_bytes());
        field(&mut hash, &[u8::from(options.keep_c)]);
        optional_field(&mut hash, options.install_name);
        optional_field(&mut hash, options.executable_identifier);
        field(&mut hash, options.compiler.as_bytes());
        field(&mut hash, options.compiler_identity.as_bytes());
        field(&mut hash, options.compiler_version.as_bytes());
        field(&mut hash, options.executable_identity.as_bytes());
        field(&mut hash, options.environment_fingerprint.as_bytes());
        field(&mut hash, &options.umask.to_le_bytes());
        match std::env::current_dir() {
            Ok(directory) => {
                hash.update(&[1]);
                field(&mut hash, &os_str_bytes(directory.as_os_str()));
            }
            Err(_) => hash.update(&[0]),
        }
        field(&mut hash, &(root as u64).to_le_bytes());
        field(&mut hash, &(sources.len() as u64).to_le_bytes());
        for source in sources {
            let path = os_str_bytes(source.path.as_os_str());
            field(&mut hash, &path);
            field(&mut hash, source.text.as_bytes());
        }
        let digest = hash.finish();
        digest.iter().map(|byte| format!("{byte:02x}")).collect()
    }

    pub fn lookup(&self, key: &str, require_c_source: bool) -> Option<Entry> {
        let directory = self.root.join(key);
        let manifest = match read_manifest(&directory) {
            Ok(manifest) => manifest,
            Err(_) if !directory.exists() => return None,
            Err(_) => {
                if self.verbose {
                    eprintln!(
                        "xtsc: discarding build cache entry with an invalid manifest `{}`",
                        directory.display()
                    );
                }
                let _ = fs::remove_dir_all(&directory);
                return None;
            }
        };
        if manifest.key != key {
            if self.verbose {
                eprintln!(
                    "xtsc: discarding build cache entry whose manifest key does not match `{}`",
                    directory.display()
                );
            }
            let _ = fs::remove_dir_all(&directory);
            return None;
        }
        if require_c_source && manifest.c_source.is_none() {
            return None;
        }
        if verify_manifest(&directory, &manifest).is_err() {
            if self.verbose {
                eprintln!(
                    "xtsc: discarding corrupt build cache entry `{}`",
                    directory.display()
                );
            }
            let _ = fs::remove_dir_all(&directory);
            return None;
        }
        Some(Entry {
            directory,
            manifest,
        })
    }

    pub fn restore(
        &self,
        entry: &Entry,
        output: &Path,
        restore_c_source: bool,
        stale_header: Option<&Path>,
    ) -> io::Result<Restored> {
        let header = entry.manifest.header.as_ref().map(|record| {
            (
                entry.directory.join(HEADER_FILE),
                output.with_extension("h"),
                record,
            )
        });
        let c_source = if restore_c_source {
            entry.manifest.c_source.as_ref().map(|record| {
                (
                    entry.directory.join(C_SOURCE_FILE),
                    output.with_extension("c"),
                    record,
                )
            })
        } else {
            None
        };

        let mut destinations = vec![output];
        if let Some((_, destination, _)) = &header {
            destinations.push(destination);
        }
        if let Some((_, destination, _)) = &c_source {
            destinations.push(destination);
        }
        for destination in &destinations {
            ensure_replaceable_file(destination)?;
        }

        let mut staged = Vec::new();
        let result = (|| {
            if let Some((cached, destination, record)) = &header {
                staged.push((
                    stage_copy(cached, destination, record)?,
                    destination.clone(),
                ));
            }
            if let Some((cached, destination, record)) = &c_source {
                staged.push((
                    stage_copy(cached, destination, record)?,
                    destination.clone(),
                ));
            }
            staged.push((
                stage_copy(
                    &entry.directory.join(ARTIFACT_FILE),
                    output,
                    &entry.manifest.artifact,
                )?,
                output.to_path_buf(),
            ));

            let removals = stale_header
                .into_iter()
                .map(Path::to_path_buf)
                .collect::<Vec<_>>();
            publish_files(&staged, &removals)?;
            Ok(())
        })();
        if let Err(error) = result {
            for (temporary, _) in &staged {
                let _ = fs::remove_file(temporary);
            }
            return Err(error);
        }

        Ok(Restored {
            header: header.map(|(_, destination, _)| destination),
            c_source: c_source.map(|(_, destination, _)| destination),
        })
    }

    pub fn store(
        &self,
        key: &str,
        artifact: &Path,
        c_source: Option<&[u8]>,
        header: Option<&[u8]>,
        dependencies: &[DependencyRecord],
        include_directories: &[DirectoryRecord],
    ) -> io::Result<()> {
        create_cache_root(&self.root)?;
        let staging = self.root.join(format!(".tmp-{key}-{}", unique_suffix()));
        fs::create_dir(&staging)?;

        let result = (|| {
            fs::copy(artifact, staging.join(ARTIFACT_FILE))?;
            if let Some(source) = c_source {
                fs::write(staging.join(C_SOURCE_FILE), source)?;
            }
            if let Some(header) = header {
                fs::write(staging.join(HEADER_FILE), header)?;
            }
            let manifest = create_manifest(
                &staging,
                key,
                c_source.is_some(),
                header.is_some(),
                dependencies,
                include_directories,
            )?;
            fs::write(staging.join(MANIFEST_FILE), render_manifest(&manifest))?;
            sync_directory(&staging);
            Ok(())
        })();
        if let Err(error) = result {
            let _ = fs::remove_dir_all(&staging);
            return Err(error);
        }

        let destination = self.root.join(key);
        match fs::rename(&staging, &destination) {
            Ok(()) => Ok(()),
            Err(_error)
                if read_manifest(&destination).ok().is_some_and(|manifest| {
                    manifest.key == key && verify_manifest(&destination, &manifest).is_ok()
                }) =>
            {
                let _ = fs::remove_dir_all(&staging);
                Ok(())
            }
            Err(first_error) => {
                if !destination.exists() {
                    let _ = fs::remove_dir_all(&staging);
                    return Err(first_error);
                }
                fs::remove_dir_all(&destination)?;
                let result = fs::rename(&staging, &destination);
                let _ = fs::remove_dir_all(&staging);
                result
            }
        }
    }

    pub fn report_fallback(&self, operation: &str, error: &io::Error) {
        if self.verbose {
            eprintln!("xtsc: build cache {operation} failed, compiling without it: {error}");
        }
    }
}

pub fn digest_fields(fields: &[&[u8]]) -> String {
    let mut hash = Sha256::new();
    for value in fields {
        field(&mut hash, value);
    }
    hash.finish()
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect()
}

fn sha256_hex(bytes: &[u8]) -> String {
    let mut hash = Sha256::new();
    hash.update(bytes);
    hash.finish()
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect()
}

pub fn environment_fingerprint(names: &[&str]) -> String {
    let mut hash = Sha256::new();
    for name in names {
        field(&mut hash, name.as_bytes());
        match std::env::var_os(name) {
            Some(value) => {
                hash.update(&[1]);
                field(&mut hash, &os_str_bytes(&value));
            }
            None => hash.update(&[0]),
        }
    }
    hash.finish()
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect()
}

pub fn include_search_directories() -> io::Result<Vec<PathBuf>> {
    let current_directory = std::env::current_dir()?;
    let mut directories = Vec::new();
    let mut seen = std::collections::BTreeSet::new();
    for name in INCLUDE_ENVIRONMENT_VARIABLES {
        let Some(value) = std::env::var_os(name) else {
            continue;
        };
        if value.is_empty() {
            continue;
        }
        for directory in std::env::split_paths(&value) {
            let directory = if directory.as_os_str().is_empty() {
                PathBuf::from(".")
            } else {
                directory
            };
            let directory = if directory.is_absolute() {
                directory
            } else {
                current_directory.join(directory)
            };
            if seen.insert(directory.clone()) {
                directories.push(directory);
            }
        }
    }
    Ok(directories)
}

pub fn snapshot_include_directories(directories: &[PathBuf]) -> io::Result<Vec<DirectoryRecord>> {
    directories
        .iter()
        .map(|path| {
            Ok(DirectoryRecord {
                path: path.clone(),
                digest: directory_digest(path)?,
            })
        })
        .collect()
}

pub fn include_directories_unchanged(records: &[DirectoryRecord]) -> io::Result<bool> {
    let directories = records
        .iter()
        .map(|record| record.path.clone())
        .collect::<Vec<_>>();
    Ok(snapshot_include_directories(&directories)? == records)
}

pub fn snapshot_dependencies(paths: &[PathBuf]) -> io::Result<Vec<DependencyRecord>> {
    paths
        .iter()
        .map(|path| {
            let resolved_path = fs::canonicalize(path)?;
            Ok(DependencyRecord {
                declared_path: path.clone(),
                file: file_record(&resolved_path)?,
                resolved_path,
            })
        })
        .collect()
}

pub fn configuration_digest(paths: &[PathBuf]) -> io::Result<String> {
    let mut hash = Sha256::new();
    field(&mut hash, b"xtsc-compiler-configuration-v1");
    let mut visited = std::collections::BTreeSet::new();
    for path in paths {
        field(&mut hash, &os_str_bytes(path.as_os_str()));
        hash_configuration_tree(&mut hash, path, &mut visited)?;
    }
    Ok(sha256_hex(&hash.finish()))
}

fn hash_configuration_tree(
    hash: &mut Sha256,
    path: &Path,
    visited: &mut std::collections::BTreeSet<PathBuf>,
) -> io::Result<()> {
    match fs::metadata(path) {
        Ok(metadata) if metadata.is_dir() => {}
        Ok(_) => {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                format!(
                    "compiler configuration path `{}` is not a directory",
                    path.display()
                ),
            ));
        }
        Err(error)
            if matches!(
                error.kind(),
                io::ErrorKind::NotFound | io::ErrorKind::NotADirectory
            ) =>
        {
            hash.update(&[0]);
            return Ok(());
        }
        Err(error) => return Err(error),
    }
    let canonical = fs::canonicalize(path)?;
    field(hash, &os_str_bytes(canonical.as_os_str()));
    if !visited.insert(canonical.clone()) {
        hash.update(&[0]);
        return Ok(());
    }
    hash.update(&[1]);
    let mut entries = fs::read_dir(&canonical)?
        .map(|entry| {
            let entry = entry?;
            Ok((os_str_bytes(&entry.file_name()).into_owned(), entry.path()))
        })
        .collect::<io::Result<Vec<_>>>()?;
    entries.sort_by(|left, right| left.0.cmp(&right.0));
    for (name, entry_path) in entries {
        field(hash, &name);
        let metadata = fs::symlink_metadata(&entry_path)?;
        if metadata.file_type().is_symlink() {
            hash.update(&[3]);
            field(hash, &os_str_bytes(fs::read_link(&entry_path)?.as_os_str()));
        } else if metadata.is_dir() {
            hash.update(&[2]);
        } else if metadata.is_file() {
            hash.update(&[1]);
        } else {
            hash.update(&[4]);
        }
        let target = fs::metadata(&entry_path);
        match target {
            Ok(metadata) if metadata.is_dir() => {
                hash_configuration_tree(hash, &entry_path, visited)?;
            }
            Ok(metadata) if metadata.is_file() => {
                let record = file_record(&entry_path)?;
                field(hash, record.sha256.as_bytes());
                field(hash, &record.length.to_le_bytes());
            }
            Ok(_) => {}
            Err(error) if error.kind() == io::ErrorKind::NotFound => {
                hash.update(&[0]);
            }
            Err(error) => return Err(error),
        }
    }
    Ok(())
}

fn directory_digest(path: &Path) -> io::Result<String> {
    let mut hash = Sha256::new();
    field(&mut hash, b"xtsc-include-directory-v1");
    match fs::metadata(path) {
        Ok(_) => {
            let mut visited = std::collections::BTreeSet::new();
            hash_directory_tree(&mut hash, path, &mut visited)?;
        }
        Err(error) if error.kind() == io::ErrorKind::NotFound => hash.update(&[0]),
        Err(error) => return Err(error),
    }
    Ok(sha256_hex(&hash.finish()))
}

fn hash_directory_tree(
    hash: &mut Sha256,
    path: &Path,
    visited: &mut std::collections::BTreeSet<PathBuf>,
) -> io::Result<()> {
    let canonical = fs::canonicalize(path)?;
    field(hash, &os_str_bytes(canonical.as_os_str()));
    if !visited.insert(canonical.clone()) {
        hash.update(&[0]);
        return Ok(());
    }
    hash.update(&[1]);
    let mut entries = fs::read_dir(&canonical)?
        .map(|entry| {
            let entry = entry?;
            Ok((os_str_bytes(&entry.file_name()).into_owned(), entry.path()))
        })
        .collect::<io::Result<Vec<_>>>()?;
    entries.sort_by(|left, right| left.0.cmp(&right.0));
    for (name, entry_path) in entries {
        field(hash, &name);
        let metadata = fs::symlink_metadata(&entry_path)?;
        hash_entry_metadata(hash, &metadata);
        if metadata.file_type().is_symlink() {
            field(hash, &os_str_bytes(fs::read_link(&entry_path)?.as_os_str()));
        }
        match fs::metadata(&entry_path) {
            Ok(target) => {
                hash.update(&[1]);
                hash_entry_metadata(hash, &target);
                if target.is_dir() {
                    hash_directory_tree(hash, &entry_path, visited)?;
                }
            }
            Err(error) if error.kind() == io::ErrorKind::NotFound => hash.update(&[0]),
            Err(error) => return Err(error),
        }
    }
    Ok(())
}

fn hash_entry_metadata(hash: &mut Sha256, metadata: &fs::Metadata) {
    let file_type = metadata.file_type();
    hash.update(&[
        match (
            file_type.is_file(),
            file_type.is_dir(),
            file_type.is_symlink(),
        ) {
            (true, false, false) => 1,
            (false, true, false) => 2,
            (false, false, true) => 3,
            _ => 4,
        },
    ]);
    hash.update(&metadata.len().to_le_bytes());
    hash.update(&file_mode(metadata.permissions()).to_le_bytes());
    match metadata.modified() {
        Ok(modified) => {
            hash.update(&[1]);
            let nanoseconds = modified
                .duration_since(UNIX_EPOCH)
                .map_or(0, |duration| duration.as_nanos());
            hash.update(&nanoseconds.to_le_bytes());
        }
        Err(_) => hash.update(&[0]),
    }
}

pub fn default_directory() -> PathBuf {
    if let Some(directory) = std::env::var_os("XTSC_CACHE_DIR")
        && !directory.is_empty()
    {
        return PathBuf::from(directory);
    }
    std::env::temp_dir().join(PROTOCOL_VERSION)
}

pub fn prepare_root(path: &Path) -> io::Result<()> {
    create_cache_root(path)
}

#[cfg(unix)]
pub fn process_umask() -> io::Result<u32> {
    use std::os::unix::fs::{OpenOptionsExt, PermissionsExt};

    for _ in 0..16 {
        let path = std::env::temp_dir().join(format!(
            ".xtsc-umask-probe-{}-{}",
            std::process::id(),
            unique_suffix()
        ));
        let file = match fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o777)
            .open(&path)
        {
            Ok(file) => file,
            Err(error) if error.kind() == io::ErrorKind::AlreadyExists => continue,
            Err(error) => return Err(error),
        };
        let mode = file.metadata()?.permissions().mode() & 0o777;
        drop(file);
        let _ = fs::remove_file(&path);
        return Ok(0o777 & !mode);
    }
    Err(io::Error::other("cannot create a umask probe file"))
}

#[cfg(not(unix))]
pub fn process_umask() -> io::Result<u32> {
    Ok(0)
}

fn create_cache_root(path: &Path) -> io::Result<()> {
    let existed = path.exists();
    fs::create_dir_all(path)?;
    if !existed {
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(path, fs::Permissions::from_mode(0o700))?;
        }
    }
    Ok(())
}

pub fn executable_identity() -> String {
    let Ok(path) = std::env::current_exe() else {
        return "<unknown executable>".to_owned();
    };
    let mut identity = path.to_string_lossy().into_owned();
    if let Ok(metadata) = fs::metadata(&path) {
        identity.push_str(&format!(":{}", metadata.len()));
        if let Ok(modified) = metadata.modified()
            && let Ok(duration) = modified.duration_since(UNIX_EPOCH)
        {
            identity.push_str(&format!(":{}", duration.as_nanos()));
        }
    }
    if let Ok(record) = file_record(&path) {
        identity.push_str(":sha256:");
        identity.push_str(&record.sha256);
    }
    identity
}

fn optional_field(hash: &mut Sha256, value: Option<&str>) {
    match value {
        Some(value) => {
            hash.update(&[1]);
            field(hash, value.as_bytes());
        }
        None => hash.update(&[0]),
    }
}

fn field(hash: &mut Sha256, value: &[u8]) {
    hash.update(&(value.len() as u64).to_le_bytes());
    hash.update(value);
}

#[cfg(unix)]
fn os_str_bytes(value: &OsStr) -> Cow<'_, [u8]> {
    use std::os::unix::ffi::OsStrExt;
    Cow::Borrowed(value.as_bytes())
}

#[cfg(not(unix))]
fn os_str_bytes(value: &OsStr) -> Cow<'_, [u8]> {
    Cow::Owned(value.to_string_lossy().as_bytes().to_vec())
}

fn read_manifest(directory: &Path) -> io::Result<Manifest> {
    parse_manifest(&fs::read_to_string(directory.join(MANIFEST_FILE))?)
}

fn parse_length(value: Option<&str>) -> io::Result<u64> {
    value
        .ok_or_else(|| invalid_cache("cache manifest file has no length"))?
        .parse::<u64>()
        .map_err(|_| invalid_cache("invalid cache manifest file length"))
}

fn parse_digest(value: Option<&str>) -> io::Result<String> {
    let digest = value.ok_or_else(|| invalid_cache("cache manifest file has no digest"))?;
    if digest.len() != 64 || !digest.bytes().all(|byte| byte.is_ascii_hexdigit()) {
        return Err(invalid_cache("invalid cache manifest digest"));
    }
    Ok(digest.to_ascii_lowercase())
}

fn parse_mode(value: Option<&str>) -> io::Result<u32> {
    value
        .ok_or_else(|| invalid_cache("cache manifest file has no mode"))?
        .parse::<u32>()
        .map_err(|_| invalid_cache("invalid cache manifest file mode"))
}

fn parse_manifest(text: &str) -> io::Result<Manifest> {
    let text = text.strip_suffix('\n').unwrap_or(text);
    let (body, footer) = text
        .rsplit_once('\n')
        .ok_or_else(|| invalid_cache("cache manifest has no footer"))?;
    let mut footer_fields = footer.split_whitespace();
    if footer_fields.next() != Some("end") {
        return Err(invalid_cache("cache manifest has no footer"));
    }
    let footer_digest = parse_digest(footer_fields.next())?;
    let expected_records = parse_length(footer_fields.next())?;
    if footer_fields.next().is_some() || sha256_hex(body.as_bytes()) != footer_digest {
        return Err(invalid_cache("cache manifest checksum does not match"));
    }

    let mut lines = body.lines();
    if lines.next() != Some(MANIFEST_HEADER) {
        return Err(invalid_cache("unknown or missing cache manifest header"));
    }
    let mut key = None;
    let mut artifact = None;
    let mut header = None;
    let mut c_source = None;
    let mut dependencies = Vec::new();
    let mut include_directories = Vec::new();
    let mut record_count = 0_u64;
    for line in lines {
        let mut fields = line.split_whitespace();
        let kind = fields.next();
        if kind.is_none() {
            continue;
        }
        let Some(kind) = kind else {
            return Err(invalid_cache("malformed cache manifest record"));
        };
        record_count += 1;
        if kind == "key" {
            let digest = parse_digest(fields.next())?;
            if fields.next().is_some() {
                return Err(invalid_cache("malformed cache manifest key"));
            }
            if key.replace(digest).is_some() {
                return Err(invalid_cache("duplicate cache manifest key"));
            }
        } else if kind == "dependency" {
            let length = parse_length(fields.next())?;
            let digest = parse_digest(fields.next())?;
            let declared_path = decode_path(
                fields
                    .next()
                    .ok_or_else(|| invalid_cache("dependency has no declared path"))?,
            )?;
            let resolved_path = decode_path(
                fields
                    .next()
                    .ok_or_else(|| invalid_cache("dependency has no resolved path"))?,
            )?;
            if fields.next().is_some() {
                return Err(invalid_cache("malformed dependency manifest record"));
            }
            dependencies.push(DependencyRecord {
                declared_path,
                resolved_path,
                file: FileRecord {
                    sha256: digest,
                    length,
                    mode: None,
                },
            });
        } else if kind == "include-directory" {
            let digest = parse_digest(fields.next())?;
            let path = decode_path(
                fields
                    .next()
                    .ok_or_else(|| invalid_cache("include directory has no path"))?,
            )?;
            if fields.next().is_some() {
                return Err(invalid_cache("malformed include directory manifest record"));
            }
            include_directories.push(DirectoryRecord { path, digest });
        } else {
            let mode = parse_mode(fields.next())?;
            let length = parse_length(fields.next())?;
            let digest = parse_digest(fields.next())?;
            if fields.next().is_some() {
                return Err(invalid_cache("malformed cache manifest record"));
            }
            let record = FileRecord {
                sha256: digest,
                length,
                mode: Some(mode),
            };
            let slot = match kind {
                "artifact" => &mut artifact,
                "header" => &mut header,
                "source" => &mut c_source,
                _ => return Err(invalid_cache("unknown cache manifest record")),
            };
            if slot.replace(record).is_some() {
                return Err(invalid_cache("duplicate cache manifest record"));
            }
        }
    }
    let artifact = artifact.ok_or_else(|| invalid_cache("cache manifest has no artifact"))?;
    let key = key.ok_or_else(|| invalid_cache("cache manifest has no key"))?;
    if artifact.length == 0 {
        return Err(invalid_cache("cache artifact is empty"));
    }
    if record_count != expected_records {
        return Err(invalid_cache("cache manifest record count does not match"));
    }
    Ok(Manifest {
        key,
        artifact,
        header,
        c_source,
        dependencies,
        include_directories,
    })
}

fn render_manifest(manifest: &Manifest) -> String {
    let mut body = format!("{MANIFEST_HEADER}\n");
    body.push_str(&format!("key {}\n", manifest.key));
    body.push_str(&format!(
        "artifact {} {} {}\n",
        manifest.artifact.mode.unwrap_or(0),
        manifest.artifact.length,
        manifest.artifact.sha256
    ));
    let mut record_count = 2_u64;
    if let Some(header) = &manifest.header {
        body.push_str(&format!(
            "header {} {} {}\n",
            header.mode.unwrap_or(0),
            header.length,
            header.sha256
        ));
        record_count += 1;
    }
    if let Some(source) = &manifest.c_source {
        body.push_str(&format!(
            "source {} {} {}\n",
            source.mode.unwrap_or(0),
            source.length,
            source.sha256
        ));
        record_count += 1;
    }
    for dependency in &manifest.dependencies {
        body.push_str(&format!(
            "dependency {} {} {} {}\n",
            dependency.file.length,
            dependency.file.sha256,
            encode_path(&dependency.declared_path),
            encode_path(&dependency.resolved_path)
        ));
        record_count += 1;
    }
    for directory in &manifest.include_directories {
        body.push_str(&format!(
            "include-directory {} {}\n",
            directory.digest,
            encode_path(&directory.path)
        ));
        record_count += 1;
    }
    body.pop();
    let digest = sha256_hex(body.as_bytes());
    format!("{body}\nend {digest} {record_count}\n")
}

fn create_manifest(
    directory: &Path,
    key: &str,
    has_c_source: bool,
    has_header: bool,
    dependencies: &[DependencyRecord],
    include_directories: &[DirectoryRecord],
) -> io::Result<Manifest> {
    Ok(Manifest {
        key: key.to_owned(),
        artifact: file_record(&directory.join(ARTIFACT_FILE))?,
        header: has_header
            .then(|| file_record(&directory.join(HEADER_FILE)))
            .transpose()?,
        c_source: has_c_source
            .then(|| file_record(&directory.join(C_SOURCE_FILE)))
            .transpose()?,
        dependencies: dependencies.to_vec(),
        include_directories: include_directories.to_vec(),
    })
}

fn verify_manifest(directory: &Path, manifest: &Manifest) -> io::Result<()> {
    verify_file(&directory.join(ARTIFACT_FILE), &manifest.artifact)?;
    if let Some(header) = &manifest.header {
        verify_file(&directory.join(HEADER_FILE), header)?;
    }
    if let Some(source) = &manifest.c_source {
        verify_file(&directory.join(C_SOURCE_FILE), source)?;
    }
    for dependency in &manifest.dependencies {
        let resolved_path = fs::canonicalize(&dependency.declared_path)?;
        if resolved_path != dependency.resolved_path {
            return Err(invalid_cache("dependency symlink target changed"));
        }
        verify_file(&resolved_path, &dependency.file)?;
    }
    for directory in &manifest.include_directories {
        if directory_digest(&directory.path)? != directory.digest {
            return Err(invalid_cache("include search directory changed"));
        }
    }
    Ok(())
}

fn verify_file(path: &Path, expected: &FileRecord) -> io::Result<()> {
    let actual = file_record(path)?;
    if actual.length != expected.length
        || actual.sha256 != expected.sha256
        || expected.mode.is_some_and(|mode| actual.mode != Some(mode))
    {
        return Err(invalid_cache("cache file does not match its manifest"));
    }
    Ok(())
}

fn file_record(path: &Path) -> io::Result<FileRecord> {
    use std::io::Read;

    let mut file = fs::File::open(path)?;
    let mut hash = Sha256::new();
    let mut buffer = [0_u8; 64 * 1024];
    let mut length = 0_u64;
    loop {
        let read = file.read(&mut buffer)?;
        if read == 0 {
            break;
        }
        hash.update(&buffer[..read]);
        length += read as u64;
    }
    let sha256 = hash
        .finish()
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect();
    let mode = file_mode(fs::metadata(path)?.permissions());
    Ok(FileRecord {
        sha256,
        length,
        mode: Some(mode),
    })
}

fn ensure_replaceable_file(path: &Path) -> io::Result<()> {
    for metadata in [fs::symlink_metadata(path), fs::metadata(path)]
        .into_iter()
        .filter_map(Result::ok)
    {
        if metadata.is_dir() {
            return Err(io::Error::other(format!(
                "cache output path `{}` is a directory",
                path.display()
            )));
        }
    }
    Ok(())
}

struct Publication {
    destination: PathBuf,
    backup: Option<PathBuf>,
    published: bool,
}

pub fn publish_files(files: &[(PathBuf, PathBuf)], removals: &[PathBuf]) -> io::Result<()> {
    let mut signals = publish_signal_guard::PublishSignalGuard::new()?;
    let mut publications = files
        .iter()
        .map(|(_, destination)| Publication {
            destination: destination.clone(),
            backup: None,
            published: false,
        })
        .collect::<Vec<_>>();
    publications.extend(removals.iter().map(|destination| Publication {
        destination: destination.clone(),
        backup: None,
        published: false,
    }));

    let backup_result = (|| {
        for publication in &mut publications {
            ensure_replaceable_file(&publication.destination)?;
            match fs::symlink_metadata(&publication.destination) {
                Ok(metadata) if metadata.is_dir() => {
                    return Err(io::Error::other(format!(
                        "publication destination `{}` is a directory",
                        publication.destination.display()
                    )));
                }
                Ok(_) => {
                    let backup = temporary_sibling(&publication.destination);
                    fs::rename(&publication.destination, &backup)?;
                    publication.backup = Some(backup);
                }
                Err(error) if error.kind() == io::ErrorKind::NotFound => {}
                Err(error) => return Err(error),
            }
        }
        Ok(())
    })();
    if let Err(error) = backup_result {
        let error = rollback_publications(&publications, error);
        return Err(publication_error_with_signal_restore(&mut signals, error));
    }

    for (index, (temporary, _)) in files.iter().enumerate() {
        if let Err(error) = fs::rename(temporary, &publications[index].destination) {
            let error = rollback_publications(&publications, error);
            return Err(publication_error_with_signal_restore(&mut signals, error));
        }
        publications[index].published = true;
    }

    for publication in &publications {
        if let Some(backup) = &publication.backup {
            let _ = fs::remove_file(backup);
        }
    }
    signals.restore()?;
    Ok(())
}

fn publication_error_with_signal_restore(
    signals: &mut publish_signal_guard::PublishSignalGuard,
    error: io::Error,
) -> io::Error {
    match signals.restore() {
        Ok(()) => error,
        Err(restore_error) => io::Error::other(format!(
            "{error}; cannot restore termination signal mask: {restore_error}"
        )),
    }
}

fn rollback_publications(publications: &[Publication], error: io::Error) -> io::Error {
    let mut rollback_errors = Vec::new();
    for publication in publications.iter().rev() {
        if publication.published
            && let Err(error) = fs::remove_file(&publication.destination)
        {
            rollback_errors.push(format!(
                "cannot remove `{}`: {error}",
                publication.destination.display()
            ));
        }
        if let Some(backup) = &publication.backup
            && let Err(error) = fs::rename(backup, &publication.destination)
        {
            rollback_errors.push(format!(
                "cannot restore `{}`: {error}",
                publication.destination.display()
            ));
        }
    }
    if rollback_errors.is_empty() {
        io::Error::other(format!("{error}; publication rolled back"))
    } else {
        io::Error::other(format!(
            "{error}; publication rollback failed: {}",
            rollback_errors.join("; ")
        ))
    }
}

fn stage_copy(from: &Path, to: &Path, expected: &FileRecord) -> io::Result<PathBuf> {
    if let Some(parent) = to.parent()
        && !parent.as_os_str().is_empty()
    {
        fs::create_dir_all(parent)?;
    }
    let temporary = temporary_sibling(to);
    if let Err(error) = fs::copy(from, &temporary) {
        let _ = fs::remove_file(&temporary);
        return Err(error);
    }
    if let Err(error) = verify_file(&temporary, expected) {
        let _ = fs::remove_file(&temporary);
        return Err(error);
    }
    Ok(temporary)
}

fn invalid_cache(message: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, message)
}

#[cfg(unix)]
fn file_mode(permissions: fs::Permissions) -> u32 {
    use std::os::unix::fs::PermissionsExt;
    permissions.mode() & 0o777
}

#[cfg(not(unix))]
fn file_mode(_permissions: fs::Permissions) -> u32 {
    0
}

fn encode_path(path: &Path) -> String {
    os_str_bytes(path.as_os_str())
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect()
}

fn decode_path(value: &str) -> io::Result<PathBuf> {
    if !value.len().is_multiple_of(2) || !value.bytes().all(|byte| byte.is_ascii_hexdigit()) {
        return Err(invalid_cache("invalid dependency path encoding"));
    }
    let mut bytes = Vec::with_capacity(value.len() / 2);
    for pair in value.as_bytes().chunks_exact(2) {
        let pair = std::str::from_utf8(pair).expect("hexadecimal pair is ASCII");
        bytes.push(
            u8::from_str_radix(pair, 16)
                .map_err(|_| invalid_cache("invalid dependency path encoding"))?,
        );
    }
    #[cfg(unix)]
    {
        use std::os::unix::ffi::OsStringExt;
        Ok(PathBuf::from(std::ffi::OsString::from_vec(bytes)))
    }
    #[cfg(not(unix))]
    {
        let text = String::from_utf8(bytes)
            .map_err(|_| invalid_cache("dependency path is not UTF-8 on this host"))?;
        Ok(PathBuf::from(text))
    }
}

fn temporary_sibling(path: &Path) -> PathBuf {
    path.with_file_name(format!(
        ".{}.xtsc-cache-{}",
        path.file_name()
            .map(|name| name.to_string_lossy())
            .unwrap_or_else(|| "output".into()),
        unique_suffix()
    ))
}

fn unique_suffix() -> String {
    let sequence = NEXT_TEMPORARY.fetch_add(1, Ordering::Relaxed);
    let timestamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |duration| duration.as_nanos());
    format!("{}-{timestamp}-{sequence}", std::process::id())
}

fn sync_directory(path: &Path) {
    #[cfg(unix)]
    {
        if let Ok(directory) = fs::File::open(path) {
            let _ = directory.sync_all();
        }
    }
    #[cfg(not(unix))]
    {
        let _ = path;
    }
}

#[derive(Clone)]
struct Sha256 {
    state: [u32; 8],
    buffer: [u8; 64],
    buffer_len: usize,
    message_len: u64,
}

impl Sha256 {
    fn new() -> Self {
        Self {
            state: [
                0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab,
                0x5be0cd19,
            ],
            buffer: [0; 64],
            buffer_len: 0,
            message_len: 0,
        }
    }

    fn update(&mut self, mut bytes: &[u8]) {
        self.message_len = self.message_len.wrapping_add(bytes.len() as u64);
        if self.buffer_len > 0 {
            let available = 64 - self.buffer_len;
            let count = available.min(bytes.len());
            self.buffer[self.buffer_len..self.buffer_len + count].copy_from_slice(&bytes[..count]);
            self.buffer_len += count;
            bytes = &bytes[count..];
            if self.buffer_len == 64 {
                let block = self.buffer;
                self.compress(&block);
                self.buffer_len = 0;
            }
            if bytes.is_empty() {
                return;
            }
        }
        while bytes.len() >= 64 {
            let block: [u8; 64] = bytes[..64].try_into().expect("64-byte SHA-256 block");
            self.compress(&block);
            bytes = &bytes[64..];
        }
        if !bytes.is_empty() {
            self.buffer[..bytes.len()].copy_from_slice(bytes);
            self.buffer_len = bytes.len();
        }
    }

    fn finish(mut self) -> [u8; 32] {
        let bit_len = self.message_len.wrapping_mul(8);
        self.buffer[self.buffer_len] = 0x80;
        self.buffer_len += 1;
        if self.buffer_len > 56 {
            self.buffer[self.buffer_len..].fill(0);
            let block = self.buffer;
            self.compress(&block);
            self.buffer = [0; 64];
        } else {
            self.buffer[self.buffer_len..56].fill(0);
        }
        self.buffer[56..].copy_from_slice(&bit_len.to_be_bytes());
        let block = self.buffer;
        self.compress(&block);

        let mut digest = [0_u8; 32];
        for (chunk, word) in digest.chunks_exact_mut(4).zip(self.state) {
            chunk.copy_from_slice(&word.to_be_bytes());
        }
        digest
    }

    fn compress(&mut self, block: &[u8; 64]) {
        const ROUND_CONSTANTS: [u32; 64] = [
            0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4,
            0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe,
            0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f,
            0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7,
            0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc,
            0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
            0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116,
            0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
            0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7,
            0xc67178f2,
        ];

        let mut words = [0_u32; 64];
        for (index, chunk) in block.chunks_exact(4).enumerate() {
            words[index] = u32::from_be_bytes(chunk.try_into().expect("SHA-256 word"));
        }
        for index in 16..64 {
            let s0 = words[index - 15].rotate_right(7)
                ^ words[index - 15].rotate_right(18)
                ^ (words[index - 15] >> 3);
            let s1 = words[index - 2].rotate_right(17)
                ^ words[index - 2].rotate_right(19)
                ^ (words[index - 2] >> 10);
            words[index] = words[index - 16]
                .wrapping_add(s0)
                .wrapping_add(words[index - 7])
                .wrapping_add(s1);
        }

        let [mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut h] = self.state;
        for index in 0..64 {
            let sum1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let choose = (e & f) ^ ((!e) & g);
            let temporary1 = h
                .wrapping_add(sum1)
                .wrapping_add(choose)
                .wrapping_add(ROUND_CONSTANTS[index])
                .wrapping_add(words[index]);
            let sum0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let majority = (a & b) ^ (a & c) ^ (b & c);
            let temporary2 = sum0.wrapping_add(majority);

            h = g;
            g = f;
            f = e;
            e = d.wrapping_add(temporary1);
            d = c;
            c = b;
            b = a;
            a = temporary1.wrapping_add(temporary2);
        }

        self.state[0] = self.state[0].wrapping_add(a);
        self.state[1] = self.state[1].wrapping_add(b);
        self.state[2] = self.state[2].wrapping_add(c);
        self.state[3] = self.state[3].wrapping_add(d);
        self.state[4] = self.state[4].wrapping_add(e);
        self.state[5] = self.state[5].wrapping_add(f);
        self.state[6] = self.state[6].wrapping_add(g);
        self.state[7] = self.state[7].wrapping_add(h);
    }
}

#[cfg(test)]
mod tests {
    use std::path::PathBuf;
    use std::time::{SystemTime, UNIX_EPOCH};

    use super::{Cache, KeyOptions, Sha256, field, publish_files, snapshot_include_directories};
    use crate::diagnostic::SourceFile;

    fn digest(value: &[u8]) -> String {
        let mut hash = Sha256::new();
        hash.update(value);
        hash.finish()
            .iter()
            .map(|byte| format!("{byte:02x}"))
            .collect()
    }

    fn chunked_digest(value: &[u8], chunk_size: usize) -> String {
        let mut hash = Sha256::new();
        for chunk in value.chunks(chunk_size) {
            hash.update(chunk);
        }
        hash.finish()
            .iter()
            .map(|byte| format!("{byte:02x}"))
            .collect()
    }

    #[test]
    fn computes_sha256_vectors() {
        assert_eq!(
            digest(b""),
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        );
        assert_eq!(
            digest(b"abc"),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );
        assert_ne!(digest(&[0]), digest(&[1]));

        let mut zero = Sha256::new();
        field(&mut zero, b"before");
        field(&mut zero, &[0]);
        field(&mut zero, b"after");
        let mut one = Sha256::new();
        field(&mut one, b"before");
        field(&mut one, &[1]);
        field(&mut one, b"after");
        assert_ne!(zero.finish(), one.finish());

        let long = b"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq";
        assert_eq!(
            digest(long),
            "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1"
        );
        assert_eq!(digest(long), chunked_digest(long, 7));
    }

    #[test]
    fn cache_key_covers_sources_and_build_inputs() {
        let source = SourceFile {
            path: PathBuf::from("/tmp/example.xts"),
            text: "fn main(): i32 { return 0; }".to_owned(),
        };
        let mut options = KeyOptions {
            emit: "executable",
            optimization: "debug",
            keep_c: false,
            install_name: None,
            executable_identifier: None,
            compiler: "clang",
            compiler_identity: "/usr/bin/clang:1",
            compiler_version: "clang version 1",
            executable_identity: "/tmp/xtsc:1",
            environment_fingerprint: "environment-1",
            umask: 0o022,
        };
        let baseline = Cache::key(std::slice::from_ref(&source), 0, &options);

        options.optimization = "release";
        assert_ne!(
            baseline,
            Cache::key(std::slice::from_ref(&source), 0, &options)
        );
        options.optimization = "debug";
        options.keep_c = true;
        assert_ne!(
            baseline,
            Cache::key(std::slice::from_ref(&source), 0, &options)
        );
        options.keep_c = false;
        options.install_name = Some("@rpath/example.dylib");
        assert_ne!(
            baseline,
            Cache::key(std::slice::from_ref(&source), 0, &options)
        );
        options.install_name = None;
        options.executable_identifier = Some("one");
        assert_ne!(
            baseline,
            Cache::key(std::slice::from_ref(&source), 0, &options)
        );
        options.executable_identifier = None;
        options.compiler_version = "clang version 2";
        assert_ne!(
            baseline,
            Cache::key(std::slice::from_ref(&source), 0, &options)
        );
        options.compiler_version = "clang version 1";
        options.environment_fingerprint = "environment-2";
        assert_ne!(
            baseline,
            Cache::key(std::slice::from_ref(&source), 0, &options)
        );
        options.environment_fingerprint = "environment-1";
        options.umask = 0o077;
        assert_ne!(
            baseline,
            Cache::key(std::slice::from_ref(&source), 0, &options)
        );
        options.umask = 0o022;

        let changed_source = SourceFile {
            path: source.path.clone(),
            text: "fn main(): i32 { return 1; }".to_owned(),
        };
        assert_ne!(
            baseline,
            Cache::key(std::slice::from_ref(&changed_source), 0, &options)
        );
    }

    #[test]
    fn include_directory_snapshot_detects_nested_entries() {
        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let root = std::env::temp_dir().join(format!(
            "xtsc-directory-snapshot-test-{}-{nonce}",
            std::process::id()
        ));
        let nested = root.join("nested");
        let missing = root.with_extension("missing");
        std::fs::create_dir_all(&nested).unwrap();
        let first = snapshot_include_directories(&[root.clone(), missing.clone()]).unwrap();
        std::fs::write(nested.join("shadow.h"), "/* visible later */\n").unwrap();
        std::fs::create_dir_all(&missing).unwrap();
        let second = snapshot_include_directories(&[root.clone(), missing.clone()]).unwrap();
        assert_ne!(first, second);
        std::fs::remove_dir_all(root).unwrap();
        std::fs::remove_dir_all(missing).unwrap();
    }

    #[test]
    fn failed_multi_file_publish_restores_every_destination_and_removal() {
        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let root = std::env::temp_dir().join(format!(
            "xtsc-publish-rollback-test-{}-{nonce}",
            std::process::id()
        ));
        std::fs::create_dir_all(&root).unwrap();
        let first_destination = root.join("first.out");
        let second_destination = root.join("second.out");
        let removal = root.join("stale.h");
        let first_staged = root.join("first.staged");
        let missing_staged = root.join("missing.staged");
        std::fs::write(&first_destination, b"first-old").unwrap();
        std::fs::write(&second_destination, b"second-old").unwrap();
        std::fs::write(&removal, b"stale-header").unwrap();
        std::fs::write(&first_staged, b"first-new").unwrap();
        let error = publish_files(
            &[
                (first_staged, first_destination.clone()),
                (missing_staged, second_destination.clone()),
            ],
            std::slice::from_ref(&removal),
        )
        .unwrap_err();
        assert!(error.to_string().contains("publication rolled back"));
        assert_eq!(std::fs::read(&first_destination).unwrap(), b"first-old");
        assert_eq!(std::fs::read(&second_destination).unwrap(), b"second-old");
        assert_eq!(std::fs::read(&removal).unwrap(), b"stale-header");
        std::fs::remove_dir_all(root).unwrap();
    }
}
