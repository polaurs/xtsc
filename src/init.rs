use std::fs::{self, OpenOptions};
use std::io::{self, Write};
use std::path::{Path, PathBuf};

const MAIN_SOURCE: &str = "import * as std from \"std\";\n\nfn main(): i32 {\n  std.println(\"Hello, XTS!\");\n  return 0;\n}\n";
const README: &str = "# XTS project\n\nRun the project with:\n\n```sh\nxtsc run main.xts\n```\n";
const GITIGNORE: &str = "/main\n*.o\n*.dylib\n*.so\n*.dll\n*.exe\n";
const FILES: [(&str, &str); 3] = [
    ("main.xts", MAIN_SOURCE),
    ("README.md", README),
    (".gitignore", GITIGNORE),
];

fn cleanup(target: &Path, created_directory: bool, created_files: &[PathBuf]) {
    for path in created_files.iter().rev() {
        let _ = fs::remove_file(path);
    }
    if created_directory {
        let _ = fs::remove_dir(target);
    }
}

pub fn initialize(target: &Path) -> Result<(), String> {
    let created_directory = match fs::metadata(target) {
        Ok(metadata) => {
            if !metadata.is_dir() {
                return Err(format!("target is not a directory: {}", target.display()));
            }
            let mut entries = fs::read_dir(target).map_err(|error| {
                format!(
                    "cannot read target directory `{}`: {error}",
                    target.display()
                )
            })?;
            if entries.next().is_some() {
                return Err(format!(
                    "target directory is not empty: {}",
                    target.display()
                ));
            }
            false
        }
        Err(error) if error.kind() == io::ErrorKind::NotFound => {
            fs::create_dir(target).map_err(|error| {
                format!(
                    "cannot create target directory `{}`: {error}",
                    target.display()
                )
            })?;
            true
        }
        Err(error) => {
            return Err(format!(
                "cannot inspect target directory `{}`: {error}",
                target.display()
            ));
        }
    };

    let mut created_files = Vec::new();
    for (name, contents) in FILES {
        let path = target.join(name);
        let mut file = match OpenOptions::new().write(true).create_new(true).open(&path) {
            Ok(file) => file,
            Err(error) => {
                cleanup(target, created_directory, &created_files);
                return Err(format!("cannot create `{}`: {error}", path.display()));
            }
        };
        created_files.push(path.clone());
        let result = file
            .write_all(contents.as_bytes())
            .and_then(|()| file.flush());
        drop(file);
        if let Err(error) = result {
            cleanup(target, created_directory, &created_files);
            return Err(format!("cannot write `{}`: {error}", path.display()));
        }
    }
    Ok(())
}
