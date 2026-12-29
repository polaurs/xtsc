use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

static NEXT_TEMP: AtomicU64 = AtomicU64::new(0);

fn workspace() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
}

fn compiler() -> &'static str {
    env!("CARGO_BIN_EXE_xtsc")
}

fn temporary_directory(name: &str) -> PathBuf {
    let nonce = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let sequence = NEXT_TEMP.fetch_add(1, Ordering::Relaxed);
    let directory = std::env::temp_dir().join(format!(
        "xtsc-test-{name}-{}-{nonce}-{sequence}",
        std::process::id()
    ));
    fs::create_dir_all(&directory).unwrap();
    directory
}

fn compile_example(example: &str, output: &Path, extra: &[&str]) -> Output {
    let mut command = Command::new(compiler());
    command
        .arg(workspace().join("examples").join(example))
        .arg("-o")
        .arg(output);
    command.args(extra);
    command.output().unwrap()
}

fn compile_with_cache(source: &Path, output: &Path, cache: &Path, extra: &[&str]) -> Output {
    let mut command = Command::new(compiler());
    command
        .arg(source)
        .arg("-o")
        .arg(output)
        .arg("--cache-dir")
        .arg(cache);
    command.args(extra);
    command.output().unwrap()
}

fn assert_success(output: &Output) {
    assert!(
        output.status.success(),
        "compiler failed\nstdout:\n{}\nstderr:\n{}",
        String::from_utf8_lossy(&output.stdout),
        String::from_utf8_lossy(&output.stderr)
    );
}

fn output_with_stdin(command: &mut Command, input: &str) -> Output {
    let mut child = command
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    child
        .stdin
        .take()
        .unwrap()
        .write_all(input.as_bytes())
        .unwrap();
    child.wait_with_output().unwrap()
}

fn cache_entry(cache: &Path) -> PathBuf {
    fs::read_dir(cache)
        .unwrap()
        .filter_map(Result::ok)
        .map(|entry| entry.path())
        .find(|path| {
            path.is_dir()
                && path.file_name().is_some_and(|name| {
                    let name = name.to_string_lossy();
                    name.len() == 64 && name.chars().all(|character| character.is_ascii_hexdigit())
                })
        })
        .expect("build cache entry")
}

fn has_cache_entry(cache: &Path) -> bool {
    fs::read_dir(cache)
        .into_iter()
        .flatten()
        .filter_map(Result::ok)
        .any(|entry| {
            let name = entry.file_name();
            let name = name.to_string_lossy();
            entry.path().is_dir()
                && name.len() == 64
                && name.chars().all(|character| character.is_ascii_hexdigit())
        })
}

fn cache_key_from_verbose(output: &Output) -> String {
    let stderr = String::from_utf8_lossy(&output.stderr);
    stderr
        .split("build cache miss (")
        .nth(1)
        .and_then(|rest| rest.split(')').next())
        .expect("cache key in verbose output")
        .to_owned()
}

#[test]
fn compiles_and_runs_cross_module_program() {
    let directory = temporary_directory("cross-module");
    let executable = directory.join("main");
    let result = compile_example("main.xts", &executable, &["--release"]);
    assert_success(&result);
    let run = Command::new(&executable).output().unwrap();
    assert!(run.status.success());
    assert_eq!(String::from_utf8_lossy(&run.stdout), "sum=15\n");
    assert!(directory.join("main.h").is_file());
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn run_inherits_program_io_and_args_and_reuses_the_build_cache() {
    let directory = temporary_directory("run");
    let source = directory.join("program with spaces.xts");
    let cache = directory.join("cache");
    let scratch = directory.join("scratch");
    fs::create_dir(&scratch).unwrap();
    fs::write(
        &source,
        r#"
        import * as std from "std";
        declare fn puts(value: Ptr<u8>): i32;
        declare fn getchar(): i32;
        fn main(): i32 {
          std.println(argumentCount());
          unsafe(() => {
            puts(argument(1));
            puts(argument(2));
            puts(argument(3));
            std.println(getchar());
          });
          return 37;
        }
        "#,
    )
    .unwrap();

    let run = || {
        let mut child = Command::new(compiler())
            .current_dir(&directory)
            .env("TMPDIR", &scratch)
            .env_remove("LIBRARY_PATH")
            .env_remove("COMPILER_PATH")
            .env_remove("CCC_OVERRIDE_OPTIONS")
            .arg("run")
            .arg(source.file_name().unwrap())
            .args(["--verbose", "--cache-dir"])
            .arg(&cache)
            .args(["--", "value with spaces", "--release", ""])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        child.stdin.take().unwrap().write_all(b"Z").unwrap();
        child.wait_with_output().unwrap()
    };
    let assert_scratch_clean = || {
        for entry in fs::read_dir(&scratch).unwrap() {
            let entry = entry.unwrap();
            let name = entry.file_name();
            let name = name.to_string_lossy();
            assert!(
                !name.starts_with("xtsc-run-") && !name.starts_with("xtsc-build-"),
                "leftover {name}"
            );
        }
    };
    for cache_status in ["miss", "hit"] {
        let result = run();
        let stderr = String::from_utf8_lossy(&result.stderr);
        assert_eq!(result.status.code(), Some(37), "{stderr}");
        assert_eq!(result.stdout, b"4\nvalue with spaces\n--release\n\n90\n");
        assert!(
            stderr.contains(&format!("build cache {cache_status}")),
            "{stderr}"
        );
        assert!(!source.with_extension("").exists());
        assert!(!source.with_extension("h").exists());
        assert_scratch_clean();
    }

    fs::write(&source, "fn main(): i32 { return invalid; }").unwrap();
    let result = run();
    assert_eq!(result.status.code(), Some(1));
    assert!(result.stdout.is_empty());
    assert!(String::from_utf8_lossy(&result.stderr).contains("unknown value `invalid`"));
    assert_scratch_clean();
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn run_rejects_modes_that_produce_no_runnable_executable() {
    let directory = temporary_directory("run-mode");
    let source = directory.join("main.xts");
    fs::write(&source, "fn main() {}\n").unwrap();
    for options in [
        &["--check"][..],
        &["--emit=c"],
        &["-c"],
        &["--keep-c"],
        &["-o", "saved"],
    ] {
        let result = Command::new(compiler())
            .current_dir(&directory)
            .arg("run")
            .arg(&source)
            .args(options)
            .output()
            .unwrap();
        assert!(!result.status.success(), "accepted {options:?}");
        assert!(result.stdout.is_empty());
        assert!(String::from_utf8_lossy(&result.stderr).contains("`xtsc run`"));
    }
    assert_eq!(fs::read_dir(&directory).unwrap().count(), 1);
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn writes_std_output_without_exposing_its_symbols_or_allocating_strings() {
    let directory = temporary_directory("std-output");
    let source = directory.join("main.xts");
    let executable = directory.join("app");
    let long = format!("{}😀末尾", "a".repeat(255));
    fs::write(
        &source,
        r#"
        import * as std from "std";
        import { println } from "std";
        export fn answer(): i32 { return 0; }
        fn main(): i32 {
          const byte: u8 = 255;
          const unsigned: u32 = 4294967295;
          const signed: i32 = -2147483648;
          const length: usize = 42;
          std.print("A\0é中😀");
          std.println(true);
          println(0.1);
          println(byte);
          println(unsigned);
          println(signed);
          println(length);
          println();
          {
            const std = false;
            println(std.toString());
          }
          std.println("LONG");
          return answer();
        }
        "#
        .replace("LONG", &long),
    )
    .unwrap();
    let build = Command::new(compiler())
        .arg(&source)
        .args(["-O0", "--keep-c", "--no-cache", "-o"])
        .arg(&executable)
        .output()
        .unwrap();
    assert_success(&build);
    let run = Command::new(&executable).output().unwrap();
    assert_success(&run);
    assert_eq!(
        run.stdout,
        format!("A\0é中😀true\n0.1\n255\n4294967295\n-2147483648\n42\n\nfalse\n{long}\n")
            .as_bytes()
    );
    let generated = fs::read_to_string(executable.with_extension("c")).unwrap();
    let output_operations = generated
        .lines()
        .filter(|line| line.contains("xts_std_print_") || line.contains("xts_std_println_"))
        .collect::<Vec<_>>();
    assert!(!output_operations.is_empty(), "{generated}");
    for line in output_operations {
        assert!(
            !line.contains("xts_alloc_string") && !line.contains("xts_own_string"),
            "{line}"
        );
    }
    let header = fs::read_to_string(executable.with_extension("h")).unwrap();
    assert!(header.contains("_answer_"));
    assert!(!header.contains("_print"));
    let declarations = Command::new(compiler())
        .arg(&source)
        .arg("--emit=decl")
        .output()
        .unwrap();
    assert_success(&declarations);
    let declarations = fs::read_to_string(source.with_extension("d.xts")).unwrap();
    assert!(declarations.contains("export declare fn answer("));
    assert_eq!(declarations.matches("export declare fn").count(), 1);
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn shares_standard_namespaces_with_the_bootstrap_subset() {
    let directory = temporary_directory("std-root");
    let source = directory.join("main.xts");
    for program in [
        "fn main(): void { std.println(1); }",
        "fn main(): void { std.println(std.time.unixMillis()); }",
        r#"import { time, os, fs, println } from "std";
           fn main(): void { os.sleepMillis(1); println(time.unixMillis()); }"#,
        r#"import * as lib from "std"; fn main(): void { lib.println(lib.time.unixMillis()); }"#,
        "fn main(): void { const std = 1; std.toString(); }",
    ] {
        fs::write(&source, program).unwrap();
        assert_success(
            &Command::new(compiler())
                .arg("--check")
                .arg(&source)
                .output()
                .unwrap(),
        );
    }
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn checks_std_import_boundaries_and_omits_unused_output_runtime() {
    let directory = temporary_directory("std-imports");
    let source = directory.join("main.xts");
    for (program, message) in [
        (
            "fn main(): void { std.Print(1); }",
            "does not export a function",
        ),
        (
            "fn main(): void { printString(\"old\"); }",
            "unknown function `printString`",
        ),
        (
            "fn main(): void { println(); }",
            "unknown function `println`",
        ),
        (
            "import * as std from \"std\"; fn main(): void { writeStdout(1, false); }",
            "unknown function `writeStdout`",
        ),
        (
            "import * as std from \"std\"; fn main(): void { std.writeStdout(1, false); }",
            "namespace `std` does not export a function named `writeStdout`",
        ),
        (
            "import * as std from \"std\"; fn main(): void { const std = 1; std.print(1); }",
            "unsupported method `.print()`",
        ),
        (
            "import * as std from \"std\"; fn std(): void {}",
            "import `std` conflicts with a local declaration",
        ),
        (
            "import * as std from \"std\"; import * as std from \"std\";",
            "duplicate import `std`",
        ),
        (
            "import * as local from \"./main\";",
            "module cycle is not supported",
        ),
    ] {
        fs::write(&source, program).unwrap();
        let result = Command::new(compiler())
            .arg("--check")
            .arg(&source)
            .output()
            .unwrap();
        assert_eq!(result.status.code(), Some(1), "accepted {program}");
        let stderr = String::from_utf8(result.stderr).unwrap();
        assert!(stderr.contains(message), "unexpected diagnostics: {stderr}");
    }
    fs::write(
        directory.join("dep.xts"),
        "export fn value(): i32 { return 0; }",
    )
    .unwrap();
    fs::write(
        &source,
        "import * as dep from \"./dep\"; fn main(): i32 { return dep.value(); }",
    )
    .unwrap();
    let generated = directory.join("main.c");
    let result = Command::new(compiler())
        .arg(&source)
        .args(["--emit=c", "--no-cache", "-o"])
        .arg(&generated)
        .output()
        .unwrap();
    assert_success(&result);
    let generated = fs::read_to_string(generated).unwrap();
    assert!(!generated.contains("xts_write_stdout"));
    assert!(!generated.contains("xts_number_text"));
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn explains_datetime_type_constructor_and_accepts_the_factory() {
    let directory = temporary_directory("time-datetime-type");
    let source = directory.join("main.xts");
    fs::write(
        &source,
        "import * as time from \"time\";\n\
         import { DateTime } from \"time\";\n\
         export fn epoch(): DateTime {\n\
           return time.utcFromUnixSeconds(0);\n\
         }\n",
    )
    .unwrap();
    let valid = Command::new(compiler())
        .args(["--check", "--json"])
        .arg(&source)
        .output()
        .unwrap();
    assert_success(&valid);
    let valid_stdout = String::from_utf8_lossy(&valid.stdout);
    assert!(valid_stdout.contains("\"success\": true"), "{valid_stdout}");

    fs::write(
        &source,
        "import * as time from \"time\";\n\
         import { DateTime } from \"time\";\n\
         export fn epoch(): DateTime {\n\
           return time.DateTime(0);\n\
         }\n",
    )
    .unwrap();
    let invalid = Command::new(compiler())
        .args(["--check", "--json"])
        .arg(&source)
        .output()
        .unwrap();
    assert_eq!(invalid.status.code(), Some(1));
    let stdout = String::from_utf8_lossy(&invalid.stdout);
    assert!(
        stdout.contains("`time.DateTime` is a type, not a function"),
        "{stdout}"
    );
    assert!(
        stdout.contains("factory function or a record literal"),
        "{stdout}"
    );

    fs::write(
        &source,
        "import { DateTime } from \"time\";\n\
         export fn epoch(): DateTime {\n\
           return DateTime(0);\n\
         }\n",
    )
    .unwrap();
    let direct = Command::new(compiler())
        .args(["--check", "--json"])
        .arg(&source)
        .output()
        .unwrap();
    assert_eq!(direct.status.code(), Some(1));
    let direct_stdout = String::from_utf8_lossy(&direct.stdout);
    assert!(
        direct_stdout.contains("`DateTime` is a type, not a function"),
        "{direct_stdout}"
    );
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn checks_the_bundled_standard_library_as_its_own_std_module() {
    let standard = Path::new(env!("CARGO_MANIFEST_DIR")).join("stdlib/std.xts");
    let result = Command::new(compiler())
        .args(["--check", "--json"])
        .arg(standard)
        .output()
        .unwrap();
    assert_success(&result);
    let stdout = String::from_utf8_lossy(&result.stdout);
    assert!(stdout.contains("\"success\": true"), "{stdout}");
}

#[test]
fn completes_namespace_exports_from_an_unsaved_buffer() {
    let directory = temporary_directory("completions");
    let source = directory.join("main.xts");
    fs::write(&source, "fn main(): void {}\n").unwrap();
    fs::create_dir(directory.join("library")).unwrap();
    fs::write(
        directory.join("library/index.xts"),
        "export fn sum(values: Slice<u32>): u32 { return values[0]; }\n\
         fn secret(): void {}\n\
         export declare fn native(value: Ptr<u8>): i32;\n",
    )
    .unwrap();

    let complete = |document: &str| {
        let (before, after) = document.split_once('§').unwrap();
        let mut child = Command::new(compiler())
            .args(["--complete", &before.len().to_string(), "--json"])
            .arg(&source)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        write!(child.stdin.take().unwrap(), "{before}{after}").unwrap();
        let result = child.wait_with_output().unwrap();
        assert_success(&result);
        String::from_utf8(result.stdout).unwrap()
    };

    let std = complete("import * as std from 'std';\nfn main() { /* 中😀 */ std.§ }");
    assert!(std.contains("\"name\":\"print\""), "{std}");
    assert!(std.contains("\"name\":\"println\""), "{std}");
    assert!(std.contains("print(value: string): void"), "{std}");
    assert!(std.contains("println(): void"), "{std}");
    assert!(!std.contains("writeStdout"), "{std}");

    let alias =
        complete("import * as output\nfrom 'std';\nfn main() { const text = `${output.printl§");
    assert!(alias.contains("\"name\":\"println\""), "{alias}");
    assert!(!alias.contains("\"name\":\"print\""), "{alias}");

    let relative = complete("fn main() { lib.§; }\nimport * as lib from './library';");
    assert!(
        relative.contains("sum(values: Slice<u32>): u32"),
        "{relative}"
    );
    assert!(
        relative.contains("native(value: Ptr<u8>): i32"),
        "{relative}"
    );
    assert!(!relative.contains("secret"), "{relative}");

    for doc in [
        "fn main() { std.§ }",
        "import { print } from 'std'; fn main() { std.§ }",
    ] {
        assert_eq!(complete(doc), std);
    }
    assert_eq!(
        complete("fn main() { std.time.unix§ }"),
        complete("import { time } from 'std'; fn main() { time.unix§ }")
    );
    for document in [
        "import * as std from 'std'; fn main() { object.std.§ }",
        "import * as std from 'std'; fn main() { // std.§\n}",
        "import * as std from 'std'; fn main() { /* std.§ */ }",
        "import * as std from 'std'; fn main() { const x = 'std.§'; }",
        "import * as std from 'std'; fn main() { const x = `std.§`; }",
    ] {
        assert_eq!(
            complete(document).trim(),
            r#"{"version":1,"items":[]}"#,
            "{document}"
        );
    }
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn resolves_overloads_before_codegen_and_imports_only_exported_variants() {
    let directory = temporary_directory("overload");
    let source = directory.join("main.xts");
    let executable = directory.join("app");
    fs::write(
        directory.join("library.xts"),
        r#"
        export type Point = { x: i32; };
        export type Size = { width: i32; };
        export fn kind(value: i32): i32 { return 1; }
        export fn kind(value: number): i32 { return 2; }
        export fn kind(value: string, count: i32): i32 { return count; }
        export fn kind(value: Point): i32 { return value.x; }
        export fn kind(value: Size): i32 { return value.width; }
        fn kind(value: boolean): i32 { return 6; }
        "#,
    )
    .unwrap();
    let main = r#"
        import * as std from "std";
        import { kind } from "./library";
        fn main(value: i32): i32 { return kind(value); }
        fn byteWidth(value: u8): i32 { return 8; }
        fn byteWidth(value: u32): i32 { return 32; }
        fn size(values: Slice<u32>): usize { return values.length; }
        fn size(values: Slice<i32>): usize { return values.length + 1; }
        fn main(): i32 {
          const exact: i32 = 7;
          std.print(main(exact));
          std.print(kind(7));
          std.print(kind("value", 3));
          std.print(kind({x: 4}));
          std.print(kind({width: 5}));
          std.print(byteWidth(256));
          const values: Array<u32, 2> = [1, 2];
          std.print(size(values));
          return 0;
        }
    "#;
    fs::write(&source, main).unwrap();
    let build = Command::new(compiler())
        .arg(&source)
        .args(["--no-cache", "--release", "-o"])
        .arg(&executable)
        .output()
        .unwrap();
    assert_success(&build);
    let run = Command::new(executable).output().unwrap();
    assert_success(&run);
    assert_eq!(run.stdout, b"12345322");

    fs::write(&source, main.replace("kind(7)", "kind(true)")).unwrap();
    let check = Command::new(compiler())
        .arg("--check")
        .arg(&source)
        .output()
        .unwrap();
    assert_eq!(check.status.code(), Some(1));
    let stderr = String::from_utf8(check.stderr).unwrap();
    assert!(stderr.contains("no overload of `kind` matches"), "{stderr}");
    assert!(!stderr.contains("kind(boolean)"), "{stderr}");
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn reports_ambiguous_duplicate_and_unsafe_overloads() {
    let directory = temporary_directory("overload-diagnostics");
    let source = directory.join("main.xts");
    for (program, messages) in [
        (
            "fn f(x: u8): i32 { return 1; }\n\
             fn f(x: u32): u32 { return x; }\n\
             fn main(): i32 { return f(1); }",
            &["ambiguous call to `f`", "f(u8)", "f(u32)"][..],
        ),
        (
            "fn f(x: u32, y: u32, z: number): i32 { return 1; }\n\
             fn f(x: number, y: number, z: u32): i32 { return 2; }\n\
             fn main(): i32 { return f(1, 2, 3); }",
            &[
                "ambiguous call to `f`",
                "f(u32, u32, number)",
                "f(number, number, u32)",
            ][..],
        ),
        (
            "fn f(x: i32): i32 { return x; }\n\
             fn f(y: i32): string { return \"\"; }",
            &[
                "duplicate overload `f(i32)`",
                "differ in parameter types or count",
            ][..],
        ),
        (
            "declare fn f(x: number): number from \"fabs\";\n\
             fn f(x: u32): number { return 0; }\n\
             fn main(): void { f(1); }",
            &[
                "calling native or pointer-taking function `f`",
                "requires an `unsafe",
            ][..],
        ),
        (
            "fn f(x: u8): i32 { return 1; }\n\
             fn f(x: u32): i32 { return 2; }\n\
             fn main(): i32 { return f(); }",
            &["no overload of `f` accepts 0 arguments", "f(u8)", "f(u32)"][..],
        ),
    ] {
        fs::write(&source, program).unwrap();
        let output = Command::new(compiler())
            .arg("--check")
            .arg(&source)
            .output()
            .unwrap();
        assert_eq!(output.status.code(), Some(1));
        let stderr = String::from_utf8(output.stderr).unwrap();
        for message in messages {
            assert!(stderr.contains(message), "missing `{message}` in {stderr}");
        }
    }
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn links_overloads_through_generated_native_declarations() {
    let directory = temporary_directory("overload-abi");
    let library = directory.join("lib.xts");
    let object = directory.join("lib.o");
    let declarations = directory.join("lib.d.xts");
    fs::write(
        &library,
        "export fn id(value: i32): i32 { return value; }\n\
         export fn id(value: string): usize { return value.length; }\n",
    )
    .unwrap();
    for (kind, output) in [("--emit=obj", &object), ("--emit=decl", &declarations)] {
        let build = Command::new(compiler())
            .arg(&library)
            .args([kind, "--no-cache", "-o"])
            .arg(output)
            .output()
            .unwrap();
        assert_success(&build);
    }
    let source = directory.join("main.xts");
    let generated = directory.join("main.c");
    let executable = directory.join("app");
    fs::write(
        &source,
        "import * as std from \"std\";\n\
         import { id } from \"./lib.d.xts\";\n\
         fn main(): void { unsafe(() => { std.print(id(42)); std.print(id(\"hello\")); }); }",
    )
    .unwrap();
    let build = Command::new(compiler())
        .arg(&source)
        .args(["--emit=c", "--no-cache", "-o"])
        .arg(&generated)
        .output()
        .unwrap();
    assert_success(&build);
    let link = Command::new("clang")
        .args([&generated, &object])
        .args(["-lm", "-o"])
        .arg(&executable)
        .output()
        .unwrap();
    assert_success(&link);
    let run = Command::new(executable).output().unwrap();
    assert_success(&run);
    assert_eq!(run.stdout, b"425");
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn formats_primitives_in_strings_and_preserves_interpolation_order() {
    let directory = temporary_directory("string-expressions");
    let source = directory.join("strings.xts");
    let executable = directory.join("strings");
    fs::write(
        &source,
        r#"
        import * as std from "std";
        type Count = { value: i32; };
        fn count(value: Count): i32 { return value.value; }

        fn observe(mark: string, value: i32): i32 {
          std.print(mark);
          return value;
        }

        fn message(): string {
          const width: u8 = 255;
          const minimum: i32 = -2147483648;
          return `中😀:${observe("L", minimum)}:${`inner=${observe("R", count({value: 42}))}`} ${width}`;
        }

        fn main(): i32 {
          const text = message();
          std.print(text.toString());
          std.println();
          const value: u32 = 4294967295;
          const ratio = 0.1;
          std.print(value + "/" + ratio.toString() + "/" + false.toString());
          std.println();
          std.print(`${1e-6}/${1e-7}/${1e21}/${5e-324}/${0 / 0}/${1 / 0}/${-1 / 0}/${-0}`);
          std.println();
          std.print(`line\`\${raw}
second \t`);
          std.println();
          std.print(``);
          std.print((`😀` + "a").length);
          std.println();
          return 0;
        }
        "#,
    )
    .unwrap();
    for profile in ["-O0", "--release"] {
        let result = Command::new(compiler())
            .arg(&source)
            .args([profile, "--no-cache", "-o"])
            .arg(&executable)
            .output()
            .unwrap();
        assert_success(&result);
        let output = Command::new(&executable).output().unwrap();
        assert_success(&output);
        assert_eq!(
            String::from_utf8(output.stdout).unwrap(),
            concat!(
                "LR中😀:-2147483648:inner=42 255\n",
                "4294967295/0.1/false\n",
                "0.000001/1e-7/1e+21/5e-324/NaN/Infinity/-Infinity/0\n",
                "line`${raw}\nsecond \t\n",
                "3\n"
            )
        );
    }
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn diagnoses_invalid_string_conversions_and_borrow_lifetimes() {
    let directory = temporary_directory("string-diagnostics");
    let source = directory.join("strings.xts");
    for (text, message) in [
        (
            "fn main(): void { let values = [1, 2]; let text = `${values}`; }",
            "has no primitive `toString()` conversion",
        ),
        (
            "fn main(): void { let text = (42).toString(16); }",
            "zero-argument `toString()`",
        ),
        (
            "fn main(): void { let text = `x=${1",
            "unterminated template interpolation",
        ),
        (
            "export fn set(xs: MutSlice<string>, n: u32): void { xs[0] = n.toString(); }",
            "writing a string into borrowed mutable storage",
        ),
    ] {
        fs::write(&source, text).unwrap();
        let result = Command::new(compiler())
            .args(["--check", "--json"])
            .arg(&source)
            .output()
            .unwrap();
        assert_eq!(result.status.code(), Some(1));
        let stdout = String::from_utf8(result.stdout).unwrap();
        assert!(stdout.contains(message), "unexpected diagnostics: {stdout}");
    }
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn rejects_constant_out_of_bounds_access() {
    let directory = temporary_directory("static-bounds");
    let result = compile_example("bounds.xts", &directory.join("bounds"), &["--release"]);
    assert!(!result.status.success());
    let stderr = String::from_utf8_lossy(&result.stderr);
    assert!(stderr.contains("outside array bounds"));
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn traps_runtime_bounds_and_overflow() {
    let directory = temporary_directory("runtime-checks");
    for (example, expected, line) in [
        ("runtime-bounds.xts", "index out of bounds", 6),
        ("overflow.xts", "u32 overflow", 5),
    ] {
        let executable = directory.join(example.trim_end_matches(".xts"));
        let result = compile_example(example, &executable, &["--release"]);
        assert_success(&result);
        let run = Command::new(&executable).output().unwrap();
        assert!(!run.status.success());
        let stderr = String::from_utf8_lossy(&run.stderr);
        let source = workspace()
            .join("examples")
            .join(example)
            .canonicalize()
            .unwrap();
        assert!(
            stderr.contains(&format!("{expected} at {}:{line}\n", source.display())),
            "unexpected stderr: {stderr}"
        );
    }
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn emits_compact_checked_arithmetic_across_modules() {
    let directory = temporary_directory("compact-arithmetic");
    let entry = directory.join("main.xts");
    let dependency = directory.join("算术 helpers.xts");
    let c_source = directory.join("main.c");
    fs::write(
        &entry,
        "import { increment } from \"./算术 helpers.xts\";\n\
         fn main(): i32 { const value: i32 = 1; return value + 1; }",
    )
    .unwrap();
    fs::write(
        &dependency,
        "export fn increment(value: i32): i32 {\n\
           const next = value + 1; return next + 1;\n\
         }",
    )
    .unwrap();
    let result = Command::new(compiler())
        .arg(&entry)
        .args(["--emit=c", "--no-cache", "-o"])
        .arg(&c_source)
        .output()
        .unwrap();
    assert_success(&result);
    let c = fs::read_to_string(c_source).unwrap();
    for path in [entry, dependency] {
        assert_eq!(
            c.matches(
                &path
                    .canonicalize()
                    .unwrap()
                    .to_str()
                    .unwrap()
                    .replace('\\', "\\\\")
            )
            .count(),
            1
        );
    }
    assert!(!c.contains("xts_lhs_"));
    assert!(!c.contains("xts_rhs_"));
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn compiles_integer_bitwise_operations_and_checks_shift_amounts() {
    let directory = temporary_directory("bitwise");
    let source = directory.join("main.xts");
    let executable = directory.join("main");
    fs::write(
        &source,
        r#"
        import * as std from "std";
        type Nested = { pointer: Ptr<Ptr<u32>>; };
        fn main(): i32 {
          const left: u32 = 12;
          const right: u32 = 10;
          const one: u32 = 1;
          const three: u32 = 3;
          const two: u32 = 2;
          const and_value = left & right;
          const xor_value = left ^ right;
          const or_value = left | right;
          const inverse: u8 = ~(15 as u8);
          const shifted: u8 = (1 as u8) << (4 as u8);
          const fallback: u8 = (128 as u8) >> (3 as u8);
          const signed: i32 = -8;
          const arithmetic = signed >> (2 as i32);
          const high: u32 = 2147483648;
          const logical = high >> (4 as u32);
          const wide: usize = 12;
          const masked_wide = wide & (10 as usize);
          const word: u32 = 12;
          const literal_right = word & 3;
          const literal_left = 3 << word;
          const zero_left = word << 0;
          const zero_right = word >> 0;
          const high_bit = (1 as u32) << (31 as u32);
          const high_bit_right = high_bit >> (31 as u32);
          const sign_bit = (1 as i32) << (31 as i32);
          const negative_left = (-1 as i32) << (1 as i32);
          const signed_high = sign_bit >> (1 as i32);
          const add_first: u32 = three + one << two;
          std.println(and_value);
          std.println(xor_value);
          std.println(or_value);
          std.println(inverse);
          std.println(shifted);
          std.println(fallback);
          std.println(arithmetic);
          std.println(logical);
          std.println(masked_wide);
          std.println(add_first);
          std.println(literal_right);
          std.println(literal_left);
          std.println(zero_left);
          std.println(zero_right);
          std.println(high_bit);
          std.println(high_bit_right);
          std.println(sign_bit);
          std.println(negative_left);
          std.println(signed_high);
          return 0;
        }
        "#,
    )
    .unwrap();
    let build = Command::new(compiler())
        .arg(&source)
        .args(["--release", "--no-cache", "-o"])
        .arg(&executable)
        .output()
        .unwrap();
    assert_success(&build);
    let run = Command::new(&executable).output().unwrap();
    assert_success(&run);
    assert_eq!(
        run.stdout,
        b"8\n6\n14\n240\n16\n16\n-2\n134217728\n8\n16\n0\n12288\n12\n12\n2147483648\n1\n-2147483648\n-2\n-1073741824\n"
    );

    fs::write(
        &source,
        "fn main(): void {\n\
           const one: u8 = 1;\n\
           const amount: u8 = 8;\n\
           one << amount;\n\
         }\n",
    )
    .unwrap();
    let build = Command::new(compiler())
        .arg(&source)
        .args(["--release", "--no-cache", "-o"])
        .arg(&executable)
        .output()
        .unwrap();
    assert_success(&build);
    let run = Command::new(&executable).output().unwrap();
    assert!(!run.status.success());
    let stderr = String::from_utf8_lossy(&run.stderr);
    assert!(stderr.contains("shift amount out of range"), "{stderr}");
    assert!(stderr.contains("main.xts:4"), "{stderr}");

    fs::write(
        &source,
        "fn main(): void {\n\
           const one: i32 = 1;\n\
           const amount: i32 = -1;\n\
           one << amount;\n\
         }\n",
    )
    .unwrap();
    let build = Command::new(compiler())
        .arg(&source)
        .args(["--release", "--no-cache", "-o"])
        .arg(&executable)
        .output()
        .unwrap();
    assert_success(&build);
    let run = Command::new(&executable).output().unwrap();
    assert!(!run.status.success());
    let stderr = String::from_utf8_lossy(&run.stderr);
    assert!(stderr.contains("shift amount out of range"), "{stderr}");
    assert!(stderr.contains("main.xts:4"), "{stderr}");

    fs::write(
        &source,
        "fn main(): void {\n\
           const one: u32 = 1;\n\
           const amount: u32 = 32;\n\
           one >> amount;\n\
         }\n",
    )
    .unwrap();
    let build = Command::new(compiler())
        .arg(&source)
        .args(["--release", "--no-cache", "-o"])
        .arg(&executable)
        .output()
        .unwrap();
    assert_success(&build);
    let run = Command::new(&executable).output().unwrap();
    assert!(!run.status.success());
    let stderr = String::from_utf8_lossy(&run.stderr);
    assert!(stderr.contains("shift amount out of range"), "{stderr}");
    assert!(stderr.contains("main.xts:4"), "{stderr}");

    for (program, message) in [
        (
            "fn main(): void { const value: number = 1; value & value; }",
            "bitwise operator requires compatible integer operands",
        ),
        (
            "fn main(): void { const value: number = 1; value << value; }",
            "shift requires compatible integer operands",
        ),
        (
            "fn main(): void { const byte: u8 = 1; const word: u32 = 1; byte & word; }",
            "bitwise operator requires compatible integer operands",
        ),
        (
            "fn main(): void { const byte: u8 = 1; byte << (8 as u8); }",
            "",
        ),
        (
            "fn main(): void { const value = ~true; }",
            "unary `~` requires an integer operand",
        ),
    ] {
        fs::write(&source, program).unwrap();
        let result = Command::new(compiler())
            .arg("--check")
            .arg(&source)
            .output()
            .unwrap();
        if message.is_empty() {
            assert_success(&result);
        } else {
            assert_eq!(result.status.code(), Some(1), "accepted {program}");
            let stderr = String::from_utf8(result.stderr).unwrap();
            assert!(stderr.contains(message), "unexpected diagnostics: {stderr}");
        }
    }
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn calls_libc_through_extern_declaration() {
    let directory = temporary_directory("ffi");
    let executable = directory.join("ffi");
    let result = compile_example("ffi.xts", &executable, &["--release"]);
    assert_success(&result);
    let run = Command::new(&executable).output().unwrap();
    assert!(run.status.success());
    assert_eq!(String::from_utf8_lossy(&run.stdout), "42\n");
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn emits_object_header_and_links_from_c() {
    let directory = temporary_directory("object-abi");
    let object = directory.join("api.o");
    let result = compile_example("api.xts", &object, &["--emit=obj", "--release"]);
    assert_success(&result);
    let header_path = directory.join("api.h");
    let header = fs::read_to_string(&header_path).unwrap();
    let symbol = header
        .lines()
        .find(|line| line.starts_with("uint32_t xts_"))
        .and_then(|line| line.split_whitespace().nth(1))
        .and_then(|declaration| declaration.split('(').next())
        .expect("exported symbol in header")
        .to_owned();
    let harness = directory.join("harness.c");
    fs::write(
        &harness,
        format!(
            "#include <stdint.h>\n#include <stdio.h>\n\
             uint32_t {symbol}(uint32_t, uint32_t);\n\
             int main(void) {{ printf(\"%u\\n\", {symbol}(6, 7)); return 0; }}\n"
        ),
    )
    .unwrap();
    let harness_binary = directory.join("harness");
    let compile_harness = Command::new("clang")
        .arg(&harness)
        .arg(&object)
        .arg("-o")
        .arg(&harness_binary)
        .arg("-lm")
        .output()
        .unwrap();
    assert!(
        compile_harness.status.success(),
        "{}",
        String::from_utf8_lossy(&compile_harness.stderr)
    );
    let run = Command::new(&harness_binary).output().unwrap();
    assert!(run.status.success());
    assert_eq!(
        String::from_utf8_lossy(&run.stdout),
        if cfg!(windows) { "42\r\n" } else { "42\n" }
    );
    fs::remove_dir_all(directory).unwrap();
}

#[cfg(target_os = "macos")]
#[test]
fn object_output_without_exports_does_not_define_host_main() {
    let directory = temporary_directory("object-main");
    let source = directory.join("main.xts");
    let object = directory.join("main.o");
    fs::write(&source, "fn main(): i32 { return 0; }\n").unwrap();
    let result = Command::new(compiler())
        .arg(&source)
        .arg("--emit=obj")
        .arg("--release")
        .arg("--no-cache")
        .arg("-o")
        .arg(&object)
        .output()
        .unwrap();
    assert_success(&result);
    let symbols = Command::new("nm").arg("-g").arg(&object).output().unwrap();
    assert!(symbols.status.success());
    let symbols = String::from_utf8_lossy(&symbols.stdout);
    assert!(
        !symbols.lines().any(|line| {
            line.split_whitespace()
                .last()
                .is_some_and(|name| name == "_main" || name == "main")
        }),
        "object output exported a host main symbol:\n{symbols}"
    );
    assert!(
        !object.with_extension("h").exists(),
        "object output without exports wrote an API header"
    );
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn exported_slices_check_c_abi_preconditions() {
    let directory = temporary_directory("export-slice-abi");
    let source = directory.join("api.xts");
    let object = directory.join("api.o");
    fs::write(
        &source,
        "export fn first(values: Slice<u32>): u32 {\n\
           return values[0];\n\
         }\n",
    )
    .unwrap();
    let result = Command::new(compiler())
        .arg(&source)
        .arg("--emit=obj")
        .arg("--release")
        .arg("--no-cache")
        .arg("-o")
        .arg(&object)
        .output()
        .unwrap();
    assert_success(&result);
    let header_path = object.with_extension("h");
    let header = fs::read_to_string(&header_path).unwrap();
    let symbol = header
        .lines()
        .find(|line| line.starts_with("uint32_t xts_"))
        .and_then(|line| line.split_whitespace().nth(1))
        .and_then(|declaration| declaration.split('(').next())
        .expect("exported symbol in header")
        .to_owned();
    let harness = directory.join("harness.c");
    fs::write(
        &harness,
        format!(
            "#include <stdint.h>\n#include <stdio.h>\n#include \"api.h\"\n\
             int main(int argc, char **argv) {{\n\
               uint32_t values[2] = {{7, 8}};\n\
               xts_slice_u32 valid = {{values, 2}};\n\
               if ({symbol}(valid) != 7) return 2;\n\
               printf(\"7\\n\");\n\
               if (argc > 1) {{\n\
                 xts_slice_u32 invalid = {{NULL, 1}};\n\
                 printf(\"%u\\n\", {symbol}(invalid));\n\
               }}\n\
               return 0;\n\
             }}\n"
        ),
    )
    .unwrap();
    let harness_binary = directory.join("harness");
    let compile_harness = Command::new("clang")
        .arg(&harness)
        .arg(&object)
        .arg("-I")
        .arg(&directory)
        .arg("-o")
        .arg(&harness_binary)
        .arg("-lm")
        .output()
        .unwrap();
    assert!(
        compile_harness.status.success(),
        "{}",
        String::from_utf8_lossy(&compile_harness.stderr)
    );
    let valid = Command::new(&harness_binary).output().unwrap();
    assert!(
        valid.status.success(),
        "{}",
        String::from_utf8_lossy(&valid.stderr)
    );
    assert_eq!(
        String::from_utf8_lossy(&valid.stdout),
        if cfg!(windows) { "7\r\n" } else { "7\n" }
    );
    let invalid = Command::new(&harness_binary)
        .arg("invalid")
        .output()
        .unwrap();
    assert!(!invalid.status.success());
    let stderr = String::from_utf8_lossy(&invalid.stderr);
    assert!(stderr.contains("null slice"), "unexpected stderr: {stderr}");
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn reports_source_location_for_parse_errors() {
    let directory = temporary_directory("diagnostics");
    let source = directory.join("broken.xts");
    fs::write(
        &source,
        "fn main(): i32 {\n  const value: u32 = ;\n  return 0;\n}\n",
    )
    .unwrap();
    let result = Command::new(compiler())
        .arg(&source)
        .arg("-o")
        .arg(directory.join("broken"))
        .output()
        .unwrap();
    assert!(!result.status.success());
    let stderr = String::from_utf8_lossy(&result.stderr);
    assert!(
        stderr.contains("broken.xts:2:22"),
        "unexpected stderr: {stderr}"
    );
    assert!(
        stderr.contains("expected an expression"),
        "unexpected stderr: {stderr}"
    );
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn compiles_xts_modules_with_inferred_locals() {
    let directory = temporary_directory("xts-inference");
    let source = directory.join("main.xts");
    let executable = directory.join("main");
    fs::write(
        directory.join("math.xts"),
        "export fn sum(left: u32, right: u32): u32 { return left + right; }\n",
    )
    .unwrap();
    fs::write(
        &source,
        "import * as std from \"std\";\n\
         import { sum } from \"./math\";\n\
         fn main(): i32 {\n\
           const ready = true;\n\
           let total = sum(20, 22);\n\
           let message = \"sum=\";\n\
           let values = [1, 2, 3];\n\
           let first = values[0];\n\
           if (!ready) { return 1; }\n\
           std.print(message);\n\
           std.print(total);\n\
           std.print(\":\");\n\
           std.print(first);\n\
           std.println();\n\
           return 0;\n\
         }\n",
    )
    .unwrap();
    let result = Command::new(compiler())
        .arg(&source)
        .arg("-o")
        .arg(&executable)
        .arg("--release")
        .arg("--no-cache")
        .output()
        .unwrap();
    assert_success(&result);
    let run = Command::new(&executable).output().unwrap();
    assert!(
        run.status.success(),
        "{}",
        String::from_utf8_lossy(&run.stderr)
    );
    assert_eq!(String::from_utf8_lossy(&run.stdout), "sum=42:1\n");
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn check_mode_reports_inferred_hints_without_invoking_the_c_compiler() {
    let directory = temporary_directory("check-json");
    let source = directory.join("valid.xts");
    fs::write(
        &source,
        "import * as std from \"std\";\n\
         fn add(left: u32, right: u32): u32 { return left + right; }\n\
         fn main(): i32 {\n\
           let count = 42;\n\
           let message = \"ok\";\n\
           let total = add(20, 22);\n\
           let explicit: u32 = 1;\n\
           std.print(count);\n\
           std.print(message);\n\
           std.print(total + explicit);\n\
           return 0;\n\
         }\n",
    )
    .unwrap();
    let result = Command::new(compiler())
        .arg("--check")
        .arg("--json")
        .arg("--cc=/definitely/missing/xtsc-test-compiler")
        .arg(&source)
        .output()
        .unwrap();
    assert_success(&result);
    let stdout = String::from_utf8_lossy(&result.stdout);
    assert!(stdout.contains("\"version\": 1"), "{stdout}");
    assert!(stdout.contains("\"success\": true"), "{stdout}");
    assert!(stdout.contains("\"label\": \": number\""), "{stdout}");
    assert!(stdout.contains("\"label\": \": string\""), "{stdout}");
    assert!(stdout.contains("\"label\": \": u32\""), "{stdout}");
    let canonical = fs::canonicalize(&source)
        .unwrap()
        .to_string_lossy()
        .replace('\\', "\\\\");
    let root_hints = stdout
        .lines()
        .filter(|line| line.contains("\"label\":") && line.contains(&canonical))
        .count();
    assert_eq!(
        root_hints, 3,
        "explicit root annotations must not produce inferred-type hints:\n{stdout}"
    );
    assert!(
        stdout.contains(&format!("\"path\": \"{canonical}\"")),
        "{stdout}"
    );
    assert!(
        !directory.join("valid").exists(),
        "check mode created a native output artifact"
    );
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn check_mode_reports_json_type_errors_as_ranges() {
    let directory = temporary_directory("check-json-errors");
    let source = directory.join("broken.xts");
    fs::write(
        &source,
        "fn main(): i32 {\n\
           let count: u32 = true;\n\
           let missing;\n\
           return 0;\n\
         }\n",
    )
    .unwrap();
    let result = Command::new(compiler())
        .arg("--check")
        .arg("--json")
        .arg(&source)
        .output()
        .unwrap();
    assert!(!result.status.success());
    let stdout = String::from_utf8_lossy(&result.stdout);
    assert!(stdout.contains("\"success\": false"), "{stdout}");
    assert!(
        stdout.contains("expected `u32`, found `boolean`"),
        "{stdout}"
    );
    assert!(
        stdout.contains("needs a type annotation or initializer"),
        "{stdout}"
    );
    assert!(stdout.contains("\"line\": 2"), "{stdout}");
    assert!(stdout.contains("\"endLine\": 2"), "{stdout}");
    assert!(stdout.contains("\"endColumn\": 22"), "{stdout}");
    assert_eq!(stdout.matches("\"label\":").count(), 0, "{stdout}");
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn formats_and_lints_xts_sources_idempotently() {
    let directory = temporary_directory("format-lint");
    let source = directory.join("main.xts");
    let original = "fn main(): i32 {\n\
                    \tif (true) {\n\
                            return 42;  \n\
                    }\n\
\n\
\n\
                    \x20\x20return 0;  \n\
                    }\n\n\n";
    let formatted = "fn main(): i32 {\n\
                     \x20\x20if (true) {\n\
                     \x20\x20\x20\x20return 42;\n\
                     \x20\x20}\n\
\n\
                     \x20\x20return 0;\n\
                     }\n";
    fs::write(&source, original).unwrap();

    let lint = Command::new(compiler())
        .args(["lint", "--json"])
        .arg(&source)
        .output()
        .unwrap();
    assert_eq!(lint.status.code(), Some(1));
    let lint_json = String::from_utf8(lint.stdout).unwrap();
    assert!(lint_json.contains("\"success\": false"), "{lint_json}");
    assert!(
        lint_json.contains("\"severity\": \"warning\""),
        "{lint_json}"
    );
    assert!(
        lint_json.contains("\"code\": \"lint/indentation\""),
        "{lint_json}"
    );
    assert!(
        lint_json.contains("\"code\": \"lint/trailing-whitespace\""),
        "{lint_json}"
    );

    let check = Command::new(compiler())
        .args(["fmt", "--check"])
        .arg(&source)
        .output()
        .unwrap();
    assert_eq!(check.status.code(), Some(1));
    assert_eq!(fs::read_to_string(&source).unwrap(), original);

    let format = Command::new(compiler())
        .arg("fmt")
        .arg(&source)
        .output()
        .unwrap();
    assert_success(&format);
    assert_eq!(fs::read_to_string(&source).unwrap(), formatted);

    let canonical = Command::new(compiler())
        .args(["fmt", "--check"])
        .arg(&source)
        .output()
        .unwrap();
    assert_success(&canonical);

    let clean_lint = Command::new(compiler())
        .args(["lint", "--json"])
        .arg(&source)
        .output()
        .unwrap();
    assert_success(&clean_lint);
    let clean_json = String::from_utf8(clean_lint.stdout).unwrap();
    assert!(clean_json.contains("\"success\": true"), "{clean_json}");
    assert!(clean_json.contains("\"diagnostics\": ["), "{clean_json}");

    let mut stdin_format = Command::new(compiler());
    stdin_format.args(["fmt", "--stdin"]);
    let stdin_output = output_with_stdin(&mut stdin_format, "fn main(): i32 {\n\treturn 0;\n}\n");
    assert_success(&stdin_output);
    assert_eq!(
        String::from_utf8(stdin_output.stdout).unwrap(),
        "fn main(): i32 {\n  return 0;\n}\n"
    );

    let mut unicode_stdin = Command::new(compiler());
    unicode_stdin.args(["fmt", "--stdin"]);
    let unicode_source = "fn output(): string {\n  return `中文😀`;\n}\n";
    let unicode_output = output_with_stdin(&mut unicode_stdin, unicode_source);
    assert_success(&unicode_output);
    assert_eq!(
        String::from_utf8(unicode_output.stdout).unwrap(),
        unicode_source
    );

    let mut conflicting_stdin = Command::new(compiler());
    conflicting_stdin.args(["fmt", "--stdin"]).arg(&source);
    let conflicting_output =
        output_with_stdin(&mut conflicting_stdin, "fn main(): i32 { return 0; }\n");
    assert_eq!(conflicting_output.status.code(), Some(2));
    assert!(
        String::from_utf8_lossy(&conflicting_output.stderr)
            .contains("`fmt --stdin` does not accept an input file"),
        "{}",
        String::from_utf8_lossy(&conflicting_output.stderr)
    );
    fs::remove_dir_all(directory).unwrap();
}

#[cfg(unix)]
#[test]
fn formatter_replaces_atomically_and_preserves_permissions() {
    use std::os::unix::fs::{MetadataExt, PermissionsExt};

    let directory = temporary_directory("format-atomic");
    let source = directory.join("main.xts");
    let alias = directory.join("alias.xts");
    let original = "fn main(): i32 {\n\treturn 0;\n}\n";
    let formatted = "fn main(): i32 {\n  return 0;\n}\n";
    fs::write(&source, original).unwrap();
    let mut permissions = fs::metadata(&source).unwrap().permissions();
    permissions.set_mode(0o640);
    fs::set_permissions(&source, permissions).unwrap();
    fs::hard_link(&source, &alias).unwrap();
    let original_inode = fs::metadata(&source).unwrap().ino();

    let result = Command::new(compiler())
        .arg("fmt")
        .arg(&source)
        .output()
        .unwrap();
    assert_success(&result);

    let metadata = fs::metadata(&source).unwrap();
    assert_ne!(metadata.ino(), original_inode);
    assert_eq!(metadata.permissions().mode() & 0o777, 0o640);
    assert_eq!(fs::read_to_string(&source).unwrap(), formatted);
    assert_eq!(fs::read_to_string(&alias).unwrap(), original);
    assert!(
        fs::read_dir(&directory).unwrap().all(|entry| {
            !entry
                .unwrap()
                .file_name()
                .to_string_lossy()
                .contains(".xtsc-fmt.")
        }),
        "formatter temporary file was not cleaned up"
    );

    let unwritable_directory = directory.join("read-only");
    fs::create_dir(&unwritable_directory).unwrap();
    let dirty = unwritable_directory.join("dirty.xts");
    fs::write(&dirty, original).unwrap();
    let mut directory_permissions = fs::metadata(&unwritable_directory).unwrap().permissions();
    directory_permissions.set_mode(0o555);
    fs::set_permissions(&unwritable_directory, directory_permissions).unwrap();
    let failed = Command::new(compiler())
        .arg("fmt")
        .arg(&dirty)
        .output()
        .unwrap();
    let mut directory_permissions = fs::metadata(&unwritable_directory).unwrap().permissions();
    directory_permissions.set_mode(0o755);
    fs::set_permissions(&unwritable_directory, directory_permissions).unwrap();

    assert_eq!(failed.status.code(), Some(1));
    assert!(
        String::from_utf8_lossy(&failed.stderr).contains("cannot write"),
        "{}",
        String::from_utf8_lossy(&failed.stderr)
    );
    assert_eq!(fs::read_to_string(&dirty).unwrap(), original);

    let read_only = directory.join("read-only.xts");
    fs::write(&read_only, original).unwrap();
    let mut read_only_permissions = fs::metadata(&read_only).unwrap().permissions();
    read_only_permissions.set_mode(0o444);
    fs::set_permissions(&read_only, read_only_permissions).unwrap();
    let rejected = Command::new(compiler())
        .arg("fmt")
        .arg(&read_only)
        .output()
        .unwrap();
    assert_eq!(rejected.status.code(), Some(1));
    assert_eq!(fs::read_to_string(&read_only).unwrap(), original);

    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn lint_handles_empty_files_line_comments_and_crlf() {
    let directory = temporary_directory("format-lint-edge-cases");
    let empty = directory.join("empty.xts");
    fs::write(&empty, "").unwrap();

    let empty_check = Command::new(compiler())
        .args(["fmt", "--check"])
        .arg(&empty)
        .output()
        .unwrap();
    assert_success(&empty_check);
    let empty_lint = Command::new(compiler())
        .args(["lint", "--json"])
        .arg(&empty)
        .output()
        .unwrap();
    assert_success(&empty_lint);
    assert!(
        String::from_utf8_lossy(&empty_lint.stdout).contains("\"success\": true"),
        "{}",
        String::from_utf8_lossy(&empty_lint.stdout)
    );

    let comments = directory.join("comments.xts");
    fs::write(
        &comments,
        concat!(
            "fn main(): i32 {\n",
            "  // prose with /* marker\n",
            "        let value: u32 = 0;\n",
            "  /*\n",
            "        preserved\n",
            "  */\n",
            "  return 0;\n",
            "}\n"
        ),
    )
    .unwrap();
    let comments_format = Command::new(compiler())
        .arg("fmt")
        .arg(&comments)
        .output()
        .unwrap();
    assert_success(&comments_format);
    let formatted = fs::read_to_string(&comments).unwrap();
    assert!(formatted.contains("\n  let value: u32 = 0;\n"));
    assert!(formatted.contains("  /*\n        preserved\n  */\n"));

    let crlf = directory.join("crlf.xts");
    fs::write(&crlf, "fn main(): i32 {\r\n  return 0;\r\n}\r\n").unwrap();
    let crlf_lint = Command::new(compiler())
        .args(["lint", "--json"])
        .arg(&crlf)
        .output()
        .unwrap();
    assert_eq!(crlf_lint.status.code(), Some(1));
    let crlf_json = String::from_utf8_lossy(&crlf_lint.stdout);
    assert!(
        crlf_json.contains("\"code\": \"lint/line-ending\""),
        "{crlf_json}"
    );

    let crlf_format = Command::new(compiler())
        .arg("fmt")
        .arg(&crlf)
        .output()
        .unwrap();
    assert_success(&crlf_format);
    assert_eq!(
        fs::read_to_string(&crlf).unwrap(),
        "fn main(): i32 {\n  return 0;\n}\n"
    );
    let clean_lint = Command::new(compiler())
        .args(["lint", "--json"])
        .arg(&crlf)
        .output()
        .unwrap();
    assert_success(&clean_lint);

    let unknown_format_option = Command::new(compiler())
        .args(["fmt", "--unknown"])
        .output()
        .unwrap();
    assert_eq!(unknown_format_option.status.code(), Some(2));

    let unknown_lint_option = Command::new(compiler())
        .args(["lint", "--unknown"])
        .output()
        .unwrap();
    assert_eq!(unknown_lint_option.status.code(), Some(2));

    let extra_lint_input = Command::new(compiler())
        .args(["lint", "--json"])
        .arg(&empty)
        .arg(&crlf)
        .output()
        .unwrap();
    assert_eq!(extra_lint_input.status.code(), Some(2));

    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn formatter_rejects_invalid_source_without_writing() {
    let directory = temporary_directory("format-invalid");
    let source = directory.join("main.xts");
    let original = "fn main(): i32 { return ] }\n";
    fs::write(&source, original).unwrap();
    let result = Command::new(compiler())
        .arg("fmt")
        .arg(&source)
        .output()
        .unwrap();
    assert_eq!(result.status.code(), Some(1));
    assert!(
        String::from_utf8_lossy(&result.stderr).contains("expected an expression"),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    assert_eq!(fs::read_to_string(&source).unwrap(), original);

    let lint = Command::new(compiler())
        .args(["lint", "--json"])
        .arg(&source)
        .output()
        .unwrap();
    assert_eq!(lint.status.code(), Some(1));
    let lint_json = String::from_utf8(lint.stdout).unwrap();
    assert!(lint_json.contains("\"success\": false"), "{lint_json}");
    assert!(lint_json.contains("\"severity\": \"error\""), "{lint_json}");
    assert!(lint_json.contains("\"code\": \"parse\""), "{lint_json}");
    assert!(lint_json.contains("\"hints\": []"), "{lint_json}");
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn imports_native_signatures_from_xts_modules() {
    let directory = temporary_directory("native-import");
    let source = directory.join("main.xts");
    let generated_c = directory.join("main.c");
    fs::write(
        directory.join("math.xts"),
        "export declare fn add(left: u32, right: u32): u32;\n",
    )
    .unwrap();
    fs::write(
        &source,
        "import * as std from \"std\";\n\
         import { add } from \"./math\";\n\
         fn main(): i32 {\n\
           unsafe(() => {\n\
             std.print(add(20, 22));\n\
             std.println();\n\
           });\n\
           return 0;\n\
         }\n",
    )
    .unwrap();
    let result = Command::new(compiler())
        .arg(&source)
        .arg("--emit=c")
        .arg("--no-cache")
        .arg("-o")
        .arg(&generated_c)
        .output()
        .unwrap();
    assert_success(&result);

    let native = directory.join("native.c");
    fs::write(
        &native,
        "#include <stdint.h>\n\
         uint32_t add(uint32_t left, uint32_t right) { return left + right; }\n",
    )
    .unwrap();
    let executable = directory.join("main");
    let link = Command::new("clang")
        .arg(&generated_c)
        .arg(&native)
        .arg("-o")
        .arg(&executable)
        .arg("-lm")
        .output()
        .unwrap();
    assert!(
        link.status.success(),
        "{}",
        String::from_utf8_lossy(&link.stderr)
    );
    let run = Command::new(&executable).output().unwrap();
    assert!(
        run.status.success(),
        "{}",
        String::from_utf8_lossy(&run.stderr)
    );
    assert_eq!(String::from_utf8_lossy(&run.stdout), "42\n");
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn emits_xts_declarations_without_overwriting_source() {
    let directory = temporary_directory("decl-emit");
    let source = directory.join("math.xts");
    let header = directory.join("math.d.xts");
    let implementation = "export fn add(left: u32, right: u32): u32 { return left + right; }\n\
                          export fn total(): u32 { return 42; }\n";
    fs::write(&source, implementation).unwrap();
    let result = Command::new(compiler())
        .arg(&source)
        .args(["--emit=decl", "--cc=/definitely/missing/xtsc-test-compiler"])
        .output()
        .unwrap();
    assert_success(&result);
    let declaration = fs::read_to_string(&header).unwrap();
    assert!(
        declaration.contains("export declare fn add(left: u32, right: u32): u32 from \"xts_"),
        "{declaration}"
    );
    assert!(
        declaration.contains("export declare fn total(): u32 from \"xts_"),
        "{declaration}"
    );

    let consumer = directory.join("consumer.xts");
    fs::write(
        &consumer,
        "import * as std from \"std\";\n\
         import { add } from \"./math.d.xts\";\n\
         fn main(): i32 {\n\
           unsafe(() => { std.print(add(1, 2)); std.println(); });\n\
           return 0;\n\
         }\n",
    )
    .unwrap();
    let checked = Command::new(compiler())
        .arg("--check")
        .arg("--json")
        .arg(&consumer)
        .output()
        .unwrap();
    assert_success(&checked);
    assert!(
        String::from_utf8_lossy(&checked.stdout).contains("\"success\": true"),
        "{}",
        String::from_utf8_lossy(&checked.stdout)
    );
    let overwrite = Command::new(compiler())
        .arg(&source)
        .args(["--emit=decl", "-o"])
        .arg(&source)
        .output()
        .unwrap();
    assert!(!overwrite.status.success());
    let stderr = String::from_utf8_lossy(&overwrite.stderr);
    assert!(stderr.contains("would overwrite a source file"), "{stderr}");
    assert_eq!(fs::read_to_string(&source).unwrap(), implementation);
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn rejects_legacy_source_paths_and_declaration_outputs() {
    let directory = temporary_directory("xts-only");
    let old_source = directory.join("math.tsr");
    let source = directory.join("math.xts");
    let declaration = directory.join("math.tsh");
    let implementation = "export fn total(): u32 { return 42; }";
    fs::write(&old_source, implementation).unwrap();
    fs::write(&source, implementation).unwrap();

    for arguments in [
        &["--emit=obj"][..],
        &["--check"][..],
        &["--lex", "--json"][..],
    ] {
        let result = Command::new(compiler())
            .arg(&old_source)
            .args(arguments)
            .output()
            .unwrap();
        assert!(!result.status.success());
        let stderr = String::from_utf8_lossy(&result.stderr);
        assert!(stderr.contains("must use the `.xts` extension"), "{stderr}");
    }

    let removed_emit = Command::new(compiler())
        .arg(&source)
        .arg("--emit=tsh")
        .output()
        .unwrap();
    assert!(!removed_emit.status.success());
    let stderr = String::from_utf8_lossy(&removed_emit.stderr);
    assert!(stderr.contains("unknown emit kind `tsh`"), "{stderr}");

    let wrong_output = Command::new(compiler())
        .arg(&source)
        .args(["--emit=decl", "-o"])
        .arg(&declaration)
        .output()
        .unwrap();
    assert!(!wrong_output.status.success());
    let stderr = String::from_utf8_lossy(&wrong_output.stderr);
    assert!(stderr.contains("must use the `.xts` extension"), "{stderr}");
    assert!(!declaration.exists());
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn links_xts_consumers_against_generated_slice_abi() {
    let directory = temporary_directory("xts-slice-abi");
    let library_source = directory.join("library.xts");
    let object = directory.join("native").join("library.o");
    let declaration = directory.join("api").join("library.xts");
    fs::create_dir_all(directory.join("api")).unwrap();
    fs::write(
        &library_source,
        "export fn sum(values: Slice<u32>): u32 {\n\
           let total: u32 = 0;\n\
           for (let index: usize = 0; index < values.length; index++) {\n\
             total = total + values[index];\n\
           }\n\
           return total;\n\
         }\n",
    )
    .unwrap();
    let object_result = Command::new(compiler())
        .arg(&library_source)
        .arg("--emit=obj")
        .arg("--release")
        .arg("--no-cache")
        .arg("-o")
        .arg(&object)
        .output()
        .unwrap();
    assert_success(&object_result);
    let declaration_result = Command::new(compiler())
        .arg(&library_source)
        .arg("--emit=decl")
        .arg("-o")
        .arg(&declaration)
        .output()
        .unwrap();
    assert_success(&declaration_result);
    let declaration_text = fs::read_to_string(&declaration).unwrap();
    assert!(
        declaration_text.contains("export declare fn sum(values: Slice<u32>): u32 from \"xts_"),
        "{declaration_text}"
    );

    let consumer_source = directory.join("api").join("main.xts");
    fs::write(
        &consumer_source,
        "import * as std from \"std\";\n\
         import { sum } from \"./library\";\n\
         fn main(): i32 {\n\
           const values: Array<u32, 3> = [1, 2, 3];\n\
           unsafe(() => {\n\
             std.print(sum(values));\n\
             std.println();\n\
           });\n\
           return 0;\n\
         }\n",
    )
    .unwrap();
    let consumer_c = directory.join("consumer.c");
    let consumer_result = Command::new(compiler())
        .arg(&consumer_source)
        .arg("--emit=c")
        .arg("--no-cache")
        .arg("-o")
        .arg(&consumer_c)
        .output()
        .unwrap();
    assert_success(&consumer_result);
    let executable = directory.join("consumer");
    let link = Command::new("clang")
        .arg(&consumer_c)
        .arg(&object)
        .arg("-o")
        .arg(&executable)
        .arg("-lm")
        .output()
        .unwrap();
    assert!(
        link.status.success(),
        "{}",
        String::from_utf8_lossy(&link.stderr)
    );
    let run = Command::new(&executable).output().unwrap();
    assert!(
        run.status.success(),
        "{}",
        String::from_utf8_lossy(&run.stderr)
    );
    assert_eq!(String::from_utf8_lossy(&run.stdout), "6\n");
    fs::remove_dir_all(directory).unwrap();
}

#[cfg(target_os = "macos")]
#[test]
fn emits_dlopen_loadable_dylib() {
    let directory = temporary_directory("dylib");
    let library = directory.join("api.dylib");
    let result = compile_example("api.xts", &library, &["--emit=dylib", "--release"]);
    assert_success(&result);
    let install_name = Command::new("otool")
        .arg("-D")
        .arg(&library)
        .output()
        .unwrap();
    assert!(
        install_name.status.success(),
        "{}",
        String::from_utf8_lossy(&install_name.stderr)
    );
    let install_name = String::from_utf8_lossy(&install_name.stdout);
    assert!(
        install_name.contains("@rpath/api.dylib"),
        "unexpected install name: {install_name}"
    );
    assert!(
        !install_name.contains(".xtsc-"),
        "temporary output leaked into install name: {install_name}"
    );

    let header = fs::read_to_string(directory.join("api.h")).unwrap();
    let symbol = header
        .lines()
        .find(|line| line.starts_with("uint32_t xts_"))
        .and_then(|line| line.split_whitespace().nth(1))
        .and_then(|declaration| declaration.split('(').next())
        .expect("exported symbol in header")
        .to_owned();
    let harness = directory.join("loader.c");
    fs::write(
        &harness,
        format!(
            "#include <dlfcn.h>\n#include <stdint.h>\n#include <stdio.h>\n\
             typedef uint32_t (*multiply_fn)(uint32_t, uint32_t);\n\
             int main(int argc, char **argv) {{\n\
               if (argc != 2) return 2;\n\
               void *library = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);\n\
               if (library == NULL) {{ fprintf(stderr, \"%s\\n\", dlerror()); return 3; }}\n\
               multiply_fn multiply = (multiply_fn)dlsym(library, \"{symbol}\");\n\
               if (multiply == NULL) {{ fprintf(stderr, \"%s\\n\", dlerror()); return 4; }}\n\
               printf(\"%u\\n\", multiply(6, 7));\n\
               dlclose(library);\n\
               return 0;\n\
             }}\n"
        ),
    )
    .unwrap();
    let loader = directory.join("loader");
    let compile_loader = Command::new("clang")
        .arg(&harness)
        .arg("-o")
        .arg(&loader)
        .output()
        .unwrap();
    assert!(
        compile_loader.status.success(),
        "{}",
        String::from_utf8_lossy(&compile_loader.stderr)
    );
    let run = Command::new(loader).arg(&library).output().unwrap();
    assert!(
        run.status.success(),
        "{}",
        String::from_utf8_lossy(&run.stderr)
    );
    assert_eq!(String::from_utf8_lossy(&run.stdout), "42\n");
    fs::remove_dir_all(directory).unwrap();
}

#[cfg(target_os = "macos")]
#[test]
fn dylib_cache_key_includes_the_install_name() {
    let directory = temporary_directory("dylib-cache-name");
    let cache = directory.join("cache");
    let source = workspace().join("examples").join("api.xts");
    let first = directory.join("first.dylib");
    let second = directory.join("second.dylib");
    let compile = |output: &Path| {
        Command::new(compiler())
            .arg(&source)
            .arg("--emit=dylib")
            .arg("--release")
            .arg("--cache-dir")
            .arg(&cache)
            .arg("-o")
            .arg(output)
            .output()
            .unwrap()
    };
    assert_success(&compile(&first));
    let second_result = compile(&second);
    assert_success(&second_result);
    assert!(
        !String::from_utf8_lossy(&second_result.stdout).contains("(cached)"),
        "a different install name reused the wrong cache entry"
    );
    let install_name = Command::new("otool")
        .arg("-D")
        .arg(&second)
        .output()
        .unwrap();
    assert!(install_name.status.success());
    let install_name = String::from_utf8_lossy(&install_name.stdout);
    assert!(
        install_name.contains("@rpath/second.dylib"),
        "unexpected install name: {install_name}"
    );
    let repeated = compile(&second);
    assert_success(&repeated);
    assert!(String::from_utf8_lossy(&repeated.stdout).contains("(cached)"));
    fs::remove_dir_all(directory).unwrap();
}

#[cfg(target_os = "macos")]
#[test]
fn executable_identity_and_cache_key_follow_the_final_name() {
    let directory = temporary_directory("executable-identity");
    let cache = directory.join("cache");
    let source = directory.join("app.xts");
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(59); std.println(); return 0; }\n",
    )
    .unwrap();
    let compile = |output: &Path| compile_with_cache(&source, output, &cache, &["--release"]);
    let first = directory.join("one");
    let second = directory.join("two");
    assert_success(&compile(&first));
    let changed = compile(&second);
    assert_success(&changed);
    assert!(
        !String::from_utf8_lossy(&changed.stdout).contains("(cached)"),
        "a different executable name reused an artifact with the wrong signature identity"
    );
    for (path, expected) in [(&first, "one"), (&second, "two")] {
        let signature = Command::new("codesign")
            .arg("-dvv")
            .arg(path)
            .output()
            .unwrap();
        assert!(signature.status.success());
        let stderr = String::from_utf8_lossy(&signature.stderr);
        let identifier = stderr
            .lines()
            .find(|line| line.starts_with("Identifier="))
            .unwrap_or_else(|| panic!("missing signature identifier: {stderr}"));
        assert_eq!(identifier, format!("Identifier={expected}"));
        let run = Command::new(path).output().unwrap();
        assert!(run.status.success());
        assert_eq!(String::from_utf8_lossy(&run.stdout), "59\n");
    }
    let warm = compile(&second);
    assert_success(&warm);
    assert!(String::from_utf8_lossy(&warm.stdout).contains("(cached)"));
    fs::remove_dir_all(directory).unwrap();
}

#[cfg(target_os = "macos")]
#[test]
fn cold_executables_are_deterministic_for_the_same_basename() {
    let directory = temporary_directory("executable-determinism");
    let source = directory.join("app.xts");
    let cache = directory.join("cache");
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(61); std.println(); return 0; }\n",
    )
    .unwrap();
    let first = directory.join("a").join("same");
    let second = directory.join("b").join("same");
    assert_success(&compile_with_cache(
        &source,
        &first,
        &cache,
        &["--release", "--no-cache"],
    ));
    assert_success(&compile_with_cache(
        &source,
        &second,
        &cache,
        &["--release", "--no-cache"],
    ));
    assert_eq!(
        fs::read(&first).unwrap(),
        fs::read(&second).unwrap(),
        "cold executable bytes depended on the output directory"
    );
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn caches_identical_builds_and_invalidates_changed_sources() {
    let directory = temporary_directory("build-cache");
    let cache = directory.join("cache");
    let source = directory.join("app.xts");
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(41); std.println(); return 0; }\n",
    )
    .unwrap();

    let first_output = directory.join("first").join("app");
    let first = compile_with_cache(&source, &first_output, &cache, &["--release"]);
    assert_success(&first);
    assert!(!String::from_utf8_lossy(&first.stdout).contains("(cached)"));
    assert_eq!(
        String::from_utf8_lossy(&Command::new(&first_output).output().unwrap().stdout),
        "41\n"
    );

    let second_output = directory.join("second").join("app");
    let second = compile_with_cache(&source, &second_output, &cache, &["--release"]);
    assert_success(&second);
    assert!(
        String::from_utf8_lossy(&second.stdout).contains("(cached)"),
        "expected a cache hit, got: {}",
        String::from_utf8_lossy(&second.stdout)
    );
    assert_eq!(
        String::from_utf8_lossy(&Command::new(&second_output).output().unwrap().stdout),
        "41\n"
    );
    assert!(
        !second_output.with_extension("c").exists(),
        "a cache hit wrote generated C without --keep-c"
    );

    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(42); std.println(); return 0; }\n",
    )
    .unwrap();
    let third_output = directory.join("third").join("app");
    let third = compile_with_cache(&source, &third_output, &cache, &["--release"]);
    assert_success(&third);
    assert!(!String::from_utf8_lossy(&third.stdout).contains("(cached)"));
    assert_eq!(
        String::from_utf8_lossy(&Command::new(&third_output).output().unwrap().stdout),
        "42\n"
    );
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn cache_restores_header_and_generated_c_source() {
    let directory = temporary_directory("cache-restore-files");
    let cache = directory.join("cache");
    let source = directory.join("app.xts");
    fs::write(
        &source,
        "import * as std from \"std\";\n\
         export fn add(left: u32, right: u32): u32 { return left + right; }\n\
         fn main(): i32 { std.print(add(20, 22)); std.println(); return 0; }\n",
    )
    .unwrap();
    let executable = directory.join("app");
    let header = executable.with_extension("h");
    let generated_c = executable.with_extension("c");

    let first = compile_with_cache(&source, &executable, &cache, &["--release", "--keep-c"]);
    assert_success(&first);
    assert!(header.is_file());
    assert!(generated_c.is_file());
    fs::remove_file(&executable).unwrap();
    fs::remove_file(&header).unwrap();
    fs::remove_file(&generated_c).unwrap();

    let second = compile_with_cache(&source, &executable, &cache, &["--release", "--keep-c"]);
    assert_success(&second);
    assert!(
        String::from_utf8_lossy(&second.stdout).contains("(cached)"),
        "expected a cache hit, got: {}",
        String::from_utf8_lossy(&second.stdout)
    );
    assert!(header.is_file());
    assert!(generated_c.is_file());
    assert_eq!(
        String::from_utf8_lossy(&Command::new(&executable).output().unwrap().stdout),
        "42\n"
    );
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn removes_stale_generated_header_when_exports_disappear() {
    let directory = temporary_directory("stale-header");
    let source = directory.join("app.xts");
    let executable = directory.join("app");
    let header = executable.with_extension("h");
    fs::write(
        &source,
        "export fn api(value: u32): u32 { return value + 1; }\n\
         fn main(): i32 { return 0; }\n",
    )
    .unwrap();
    assert_success(&compile_with_cache(
        &source,
        &executable,
        &directory.join("cache"),
        &["--release"],
    ));
    assert!(header.is_file());
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(47); std.println(); return 0; }\n",
    )
    .unwrap();
    assert_success(&compile_with_cache(
        &source,
        &executable,
        &directory.join("cache"),
        &["--release"],
    ));
    assert!(
        !header.exists(),
        "a header from the previous export set survived a rebuild without exports"
    );
    let run = Command::new(&executable).output().unwrap();
    assert!(run.status.success());
    assert_eq!(String::from_utf8_lossy(&run.stdout), "47\n");
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn leaves_unrecognized_header_files_untouched() {
    let directory = temporary_directory("user-header");
    let source = directory.join("app.xts");
    let executable = directory.join("app");
    let user_header = executable.with_extension("h");
    fs::write(&user_header, "/* user-owned header */\n").unwrap();
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(53); std.println(); return 0; }\n",
    )
    .unwrap();
    assert_success(&compile_with_cache(
        &source,
        &executable,
        &directory.join("cache"),
        &["--release"],
    ));
    assert_eq!(
        fs::read_to_string(&user_header).unwrap(),
        "/* user-owned header */\n"
    );
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn no_cache_never_uses_cached_artifacts() {
    let directory = temporary_directory("cache-disabled");
    let cache = directory.join("cache");
    let source = directory.join("app.xts");
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(7); std.println(); return 0; }\n",
    )
    .unwrap();
    for index in 0..2 {
        let result = compile_with_cache(
            &source,
            &directory.join(format!("app-{index}")),
            &cache,
            &["--release", "--no-cache"],
        );
        assert_success(&result);
        assert!(
            !String::from_utf8_lossy(&result.stdout).contains("(cached)"),
            "--no-cache unexpectedly hit the cache"
        );
    }
    assert!(!cache.exists());
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn concurrent_cache_fills_publish_valid_artifacts() {
    let directory = temporary_directory("cache-concurrent");
    let cache = directory.join("cache");
    let source = directory.join("app.xts");
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(9); std.println(); return 0; }\n",
    )
    .unwrap();
    let mut children = Vec::new();
    for index in 0..3 {
        let output = directory.join(format!("run-{index}")).join("app");
        children.push(
            Command::new(compiler())
                .arg(&source)
                .arg("-o")
                .arg(output)
                .arg("--cache-dir")
                .arg(&cache)
                .arg("--release")
                .stdout(Stdio::null())
                .spawn()
                .unwrap(),
        );
    }
    for child in children {
        let result = child.wait_with_output().unwrap();
        assert_success(&result);
    }
    for index in 0..3 {
        let run = Command::new(directory.join(format!("run-{index}")).join("app"))
            .output()
            .unwrap();
        assert!(run.status.success());
        assert_eq!(String::from_utf8_lossy(&run.stdout), "9\n");
    }
    assert_eq!(
        fs::read_dir(&cache)
            .unwrap()
            .filter_map(Result::ok)
            .filter(|entry| {
                let name = entry.file_name();
                let name = name.to_string_lossy();
                entry.path().is_dir()
                    && name.len() == 64
                    && name.chars().all(|character| character.is_ascii_hexdigit())
            })
            .count(),
        1
    );
    fs::remove_dir_all(directory).unwrap();
}

#[cfg(unix)]
#[test]
fn caches_the_compiler_identity_probe() {
    use std::os::unix::fs::PermissionsExt;

    let directory = temporary_directory("toolchain-probe");
    let cache = directory.join("cache");
    let source = directory.join("app.xts");
    let counter = directory.join("version-calls");
    let probe = directory.join("clang-probe");
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(5); std.println(); return 0; }\n",
    )
    .unwrap();
    fs::write(
        &probe,
        "#!/bin/sh\n\
         for argument in \"$@\"; do\n\
           if [ \"$argument\" = \"--version\" ]; then\n\
             printf 'version\\n' >> \"$XTSC_TEST_COUNTER\"\n\
             exec clang --version\n\
           fi\n\
         done\n\
         exec clang \"$@\"\n",
    )
    .unwrap();
    let mut permissions = fs::metadata(&probe).unwrap().permissions();
    permissions.set_mode(0o755);
    fs::set_permissions(&probe, permissions).unwrap();

    let mut results = Vec::new();
    for index in 0..2 {
        let output = directory.join(format!("run-{index}")).join("app");
        results.push(
            Command::new(compiler())
                .arg(&source)
                .arg("-o")
                .arg(output)
                .arg("--release")
                .arg("--cache-dir")
                .arg(&cache)
                .arg("--cc")
                .arg(&probe)
                .env("XTSC_TEST_COUNTER", &counter)
                .output()
                .unwrap(),
        );
    }
    assert_success(&results[0]);
    assert_success(&results[1]);
    assert!(String::from_utf8_lossy(&results[1].stdout).contains("(cached)"));
    assert_eq!(fs::read_to_string(&counter).unwrap().lines().count(), 1);
    fs::remove_dir_all(directory).unwrap();
}

#[cfg(unix)]
#[test]
fn compiler_wrapper_content_is_part_of_the_cache_identity() {
    use std::os::unix::fs::PermissionsExt;

    let directory = temporary_directory("toolchain-wrapper-content");
    let cache = directory.join("cache");
    let source = directory.join("app.xts");
    let probe = directory.join("clang-wrapper");
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(37); std.println(); return 0; }\n",
    )
    .unwrap();
    let first_contents = "#!/bin/sh\n\
         for argument in \"$@\"; do\n\
           if [ \"$argument\" = \"--version\" ]; then\n\
             echo wrapper-version-one\n\
             exit 0\n\
           fi\n\
         done\n\
         exec clang \"$@\"\n";
    let second_contents = first_contents.replace("version-one", "version-two");
    assert_eq!(first_contents.len(), second_contents.len());
    fs::write(&probe, first_contents).unwrap();
    let mut permissions = fs::metadata(&probe).unwrap().permissions();
    permissions.set_mode(0o755);
    fs::set_permissions(&probe, permissions).unwrap();
    let touch = || {
        let status = Command::new("touch")
            .arg("-t")
            .arg("202001010000")
            .arg(&probe)
            .status()
            .unwrap();
        assert!(status.success());
    };
    touch();
    let compile = |output: &Path| {
        Command::new(compiler())
            .arg(&source)
            .arg("-o")
            .arg(output)
            .arg("--release")
            .arg("--cache-dir")
            .arg(&cache)
            .arg("--cc")
            .arg(&probe)
            .output()
            .unwrap()
    };
    assert_success(&compile(&directory.join("first").join("app")));
    fs::write(&probe, second_contents).unwrap();
    touch();
    let changed = compile(&directory.join("changed").join("app"));
    assert_success(&changed);
    assert!(
        !String::from_utf8_lossy(&changed.stdout).contains("(cached)"),
        "a same-size, same-mtime compiler wrapper change reused the old cache entry"
    );
    fs::remove_dir_all(directory).unwrap();
}

#[cfg(unix)]
#[test]
fn new_cache_directories_are_private() {
    use std::os::unix::fs::PermissionsExt;

    let directory = temporary_directory("cache-private");
    let cache = directory.join("cache");
    let source = directory.join("app.xts");
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(43); std.println(); return 0; }\n",
    )
    .unwrap();
    assert_success(&compile_with_cache(
        &source,
        &directory.join("app"),
        &cache,
        &["--release"],
    ));
    let mode = fs::metadata(&cache).unwrap().permissions().mode() & 0o777;
    assert_eq!(mode, 0o700);
    fs::remove_dir_all(directory).unwrap();
}

#[cfg(unix)]
#[test]
fn cache_key_includes_the_process_umask() {
    use std::os::unix::fs::PermissionsExt;

    let directory = temporary_directory("cache-umask");
    let cache = directory.join("cache");
    let source = directory.join("app.xts");
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(45); std.println(); return 0; }\n",
    )
    .unwrap();
    let compile = |umask: &str, output: &Path| {
        Command::new("sh")
            .arg("-c")
            .arg(format!("umask {umask}; exec \"$@\""))
            .arg("sh")
            .arg(compiler())
            .arg(&source)
            .arg("-o")
            .arg(output)
            .arg("--release")
            .arg("--cache-dir")
            .arg(&cache)
            .output()
            .unwrap()
    };
    let first = directory.join("first").join("app");
    assert_success(&compile("000", &first));
    assert_eq!(
        fs::metadata(&first).unwrap().permissions().mode() & 0o777,
        0o777
    );
    let second = directory.join("second").join("app");
    let changed = compile("010", &second);
    assert_success(&changed);
    assert!(
        !String::from_utf8_lossy(&changed.stdout).contains("(cached)"),
        "a different process umask reused the old artifact mode"
    );
    assert_eq!(
        fs::metadata(&second).unwrap().permissions().mode() & 0o777,
        0o767
    );
    let third = directory.join("third").join("app");
    let changed_again = compile("077", &third);
    assert_success(&changed_again);
    assert!(
        !String::from_utf8_lossy(&changed_again.stdout).contains("(cached)"),
        "a different process umask reused the old artifact mode"
    );
    assert_eq!(
        fs::metadata(&third).unwrap().permissions().mode() & 0o777,
        0o700
    );
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn rejects_corrupt_cache_artifacts_and_rebuilds() {
    let directory = temporary_directory("cache-corruption");
    let cache = directory.join("cache");
    let source = directory.join("app.xts");
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(11); std.println(); return 0; }\n",
    )
    .unwrap();
    let first_output = directory.join("first").join("app");
    assert_success(&compile_with_cache(
        &source,
        &first_output,
        &cache,
        &["--release"],
    ));

    let entry = fs::read_dir(&cache)
        .unwrap()
        .filter_map(Result::ok)
        .map(|entry| entry.path())
        .find(|path| {
            path.is_dir()
                && path.file_name().is_some_and(|name| {
                    let name = name.to_string_lossy();
                    name.len() == 64 && name.chars().all(|character| character.is_ascii_hexdigit())
                })
        })
        .expect("build cache entry");
    fs::write(entry.join("artifact"), b"corrupt").unwrap();

    let repaired_output = directory.join("repaired").join("app");
    let repaired = compile_with_cache(&source, &repaired_output, &cache, &["--release"]);
    assert_success(&repaired);
    assert!(
        !String::from_utf8_lossy(&repaired.stdout).contains("(cached)"),
        "a corrupt artifact was reported as a cache hit"
    );
    let run = Command::new(&repaired_output).output().unwrap();
    assert!(run.status.success());
    assert_eq!(String::from_utf8_lossy(&run.stdout), "11\n");

    let warm_output = directory.join("warm").join("app");
    let warm = compile_with_cache(&source, &warm_output, &cache, &["--release"]);
    assert_success(&warm);
    assert!(String::from_utf8_lossy(&warm.stdout).contains("(cached)"));
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn compiler_override_options_disable_cache_reuse() {
    let directory = temporary_directory("cache-environment");
    let cache = directory.join("cache");
    let source = directory.join("app.xts");
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(13); std.println(); return 0; }\n",
    )
    .unwrap();
    let compile = |output: &Path, override_options: Option<&str>| {
        let mut command = Command::new(compiler());
        command
            .arg(&source)
            .arg("-o")
            .arg(output)
            .arg("--release")
            .arg("--verbose")
            .arg("--cache-dir")
            .arg(&cache)
            .env_remove("CCC_OVERRIDE_OPTIONS");
        if let Some(options) = override_options {
            command.env("CCC_OVERRIDE_OPTIONS", options);
        }
        command.output().unwrap()
    };
    assert_success(&compile(&directory.join("baseline").join("app"), None));
    let overridden = compile(&directory.join("overridden").join("app"), Some("+-g"));
    assert_success(&overridden);
    let stderr = String::from_utf8_lossy(&overridden.stderr);
    assert!(
        stderr.contains("custom link inputs are active"),
        "unexpected stderr: {stderr}"
    );
    assert!(
        !String::from_utf8_lossy(&overridden.stdout).contains("(cached)"),
        "CCC_OVERRIDE_OPTIONS change reused the wrong cache entry"
    );
    fs::remove_dir_all(directory).unwrap();
}

#[cfg(unix)]
#[test]
fn rejects_cache_artifacts_with_changed_permissions() {
    use std::os::unix::fs::PermissionsExt;

    let directory = temporary_directory("cache-mode");
    let cache = directory.join("cache");
    let source = directory.join("app.xts");
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(17); std.println(); return 0; }\n",
    )
    .unwrap();
    let first = directory.join("first").join("app");
    assert_success(&compile_with_cache(&source, &first, &cache, &["--release"]));
    let entry = fs::read_dir(&cache)
        .unwrap()
        .filter_map(Result::ok)
        .map(|entry| entry.path())
        .find(|path| {
            path.is_dir()
                && path.file_name().is_some_and(|name| {
                    let name = name.to_string_lossy();
                    name.len() == 64 && name.chars().all(|character| character.is_ascii_hexdigit())
                })
        })
        .expect("build cache entry");
    let artifact = entry.join("artifact");
    let mut permissions = fs::metadata(&artifact).unwrap().permissions();
    permissions.set_mode(0o644);
    fs::set_permissions(&artifact, permissions).unwrap();

    let repaired = directory.join("repaired").join("app");
    let result = compile_with_cache(&source, &repaired, &cache, &["--release"]);
    assert_success(&result);
    assert!(
        !String::from_utf8_lossy(&result.stdout).contains("(cached)"),
        "a non-executable cached artifact was reported as a hit"
    );
    let run = Command::new(&repaired).output().unwrap();
    assert!(run.status.success());
    assert_eq!(String::from_utf8_lossy(&run.stdout), "17\n");
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn invalidates_cache_when_a_user_header_changes() {
    let directory = temporary_directory("cache-header");
    let cache = directory.join("cache");
    let include = directory.join("include");
    let source = directory.join("app.xts");
    fs::create_dir_all(&include).unwrap();
    let header = include.join("stdio.h");
    fs::write(&header, "#include_next <stdio.h>\n/* version 1 */\n").unwrap();
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(19); std.println(); return 0; }\n",
    )
    .unwrap();
    let compile = |output: &Path| {
        Command::new(compiler())
            .arg(&source)
            .arg("-o")
            .arg(output)
            .arg("--release")
            .arg("--cache-dir")
            .arg(&cache)
            .env("CPATH", &include)
            .output()
            .unwrap()
    };
    assert_success(&compile(&directory.join("first").join("app")));
    fs::write(&header, "#include_next <stdio.h>\n/* version 2 */\n").unwrap();
    let changed = compile(&directory.join("changed").join("app"));
    assert_success(&changed);
    assert!(
        !String::from_utf8_lossy(&changed.stdout).contains("(cached)"),
        "a changed CPATH header reused the old cache entry"
    );
    let warm = compile(&directory.join("warm").join("app"));
    assert_success(&warm);
    assert!(String::from_utf8_lossy(&warm.stdout).contains("(cached)"));
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn invalidates_cache_when_include_directory_gains_a_shadow_header() {
    let directory = temporary_directory("cache-new-shadow-header");
    let cache = directory.join("cache");
    let include = directory.join("include");
    let source = directory.join("app.xts");
    fs::create_dir_all(&include).unwrap();
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(20); std.println(); return 0; }\n",
    )
    .unwrap();
    let compile = |output: &Path| {
        Command::new(compiler())
            .arg(&source)
            .arg("-o")
            .arg(output)
            .arg("--release")
            .arg("--verbose")
            .arg("--cache-dir")
            .arg(&cache)
            .env("CPATH", &include)
            .output()
            .unwrap()
    };
    assert_success(&compile(&directory.join("first").join("app")));

    fs::write(
        include.join("stdio.h"),
        "#error a newly visible CPATH header must be compiled\n",
    )
    .unwrap();
    let changed = compile(&directory.join("changed").join("app"));
    assert!(
        !changed.status.success(),
        "a newly added shadow header reused the old cache entry"
    );

    fs::remove_file(include.join("stdio.h")).unwrap();
    assert_success(&compile(&directory.join("repaired").join("app")));
    let warm = compile(&directory.join("warm").join("app"));
    assert_success(&warm);
    assert!(String::from_utf8_lossy(&warm.stdout).contains("(cached)"));
    fs::remove_dir_all(directory).unwrap();
}

#[cfg(unix)]
#[test]
fn cache_handles_dependency_paths_containing_tabs() {
    let directory = temporary_directory("cache-tab-path");
    let cache = directory.join("cache");
    let include = directory.join("include\twith-tab");
    let header = include.join("stdio.h");
    let source = directory.join("app.xts");
    fs::create_dir_all(&include).unwrap();
    fs::write(&header, "#include_next <stdio.h>\n/* version 1 */\n").unwrap();
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(21); std.println(); return 0; }\n",
    )
    .unwrap();
    let compile = |output: &Path| {
        Command::new(compiler())
            .arg(&source)
            .arg("-o")
            .arg(output)
            .arg("--release")
            .arg("--cache-dir")
            .arg(&cache)
            .env("CPATH", &include)
            .output()
            .unwrap()
    };
    assert_success(&compile(&directory.join("first").join("app")));
    let manifest = fs::read_to_string(cache_entry(&cache).join("manifest")).unwrap();
    let encoded_header = header
        .as_os_str()
        .as_encoded_bytes()
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect::<String>();
    assert!(
        manifest.contains(&encoded_header),
        "tab-containing header path was not recorded as a dependency"
    );

    let warm = compile(&directory.join("warm").join("app"));
    assert_success(&warm);
    assert!(String::from_utf8_lossy(&warm.stdout).contains("(cached)"));

    fs::write(&header, "#error tab path was not invalidated\n").unwrap();
    let changed = compile(&directory.join("changed").join("app"));
    assert!(
        !changed.status.success(),
        "a changed header behind a tab-containing path reused the cache"
    );
    fs::remove_dir_all(directory).unwrap();
}

#[cfg(unix)]
#[test]
fn control_character_dependency_paths_disable_cache_store() {
    let directory = temporary_directory("cache-control-path");
    let cache = directory.join("cache");
    let source = directory.join("app.xts");
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(24); std.println(); return 0; }\n",
    )
    .unwrap();
    for (index, control) in ['\r', '\n'].into_iter().enumerate() {
        let include = directory.join(format!("include-{index}{control}path"));
        fs::create_dir_all(&include).unwrap();
        fs::write(
            include.join("stdio.h"),
            "#include_next <stdio.h>\n/* control path */\n",
        )
        .unwrap();
        let result = Command::new(compiler())
            .arg(&source)
            .arg("-o")
            .arg(directory.join(format!("output-{index}")).join("app"))
            .arg("--release")
            .arg("--cache-dir")
            .arg(&cache)
            .env("CPATH", &include)
            .output()
            .unwrap();
        assert_success(&result);
    }
    assert!(
        !has_cache_entry(&cache),
        "a depfile containing an unescaped line break entered the cache"
    );
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn volatile_predefined_macros_disable_cache_store() {
    let directory = temporary_directory("cache-volatile-macros");
    let cache = directory.join("cache");
    let include = directory.join("include");
    let source = directory.join("app.xts");
    fs::create_dir_all(&include).unwrap();
    fs::write(
        include.join("stdio.h"),
        "#include_next <stdio.h>\n\
         #undef fprintf\n\
         #define fprintf(stream, format, ...) fprintf((stream), \"%s\", __TIME__)\n",
    )
    .unwrap();
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(25); std.println(); return 0; }\n",
    )
    .unwrap();
    let compile = |timezone: &str| {
        Command::new(compiler())
            .arg(&source)
            .arg("-o")
            .arg(directory.join(timezone).join("app"))
            .arg("--release")
            .arg("--verbose")
            .arg("--cache-dir")
            .arg(&cache)
            .env("CPATH", &include)
            .env("TZ", timezone)
            .output()
            .unwrap()
    };
    assert_success(&compile("UTC"));
    assert!(
        !has_cache_entry(&cache),
        "a build using __TIME__ entered the cache"
    );
    let second = compile("America/Los_Angeles");
    assert_success(&second);
    assert!(!String::from_utf8_lossy(&second.stdout).contains("(cached)"));
    fs::remove_dir_all(directory).unwrap();
}

#[cfg(target_os = "macos")]
#[test]
fn invalidates_cache_when_default_clang_configuration_changes() {
    let directory = temporary_directory("clang-default-config");
    let home = directory.join("home");
    let configs = home.join(".config").join("clang");
    let cache = directory.join("cache");
    let source = directory.join("app.xts");
    let poison = directory.join("poison.h");
    fs::create_dir_all(&configs).unwrap();
    fs::write(&poison, "#error default clang config must be disabled\n").unwrap();
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(26); std.println(); return 0; }\n",
    )
    .unwrap();
    let compile = |output: &Path, no_cache: bool| {
        let mut command = Command::new(compiler());
        command
            .arg(&source)
            .arg("-o")
            .arg(output)
            .arg("--release")
            .arg("--cache-dir")
            .arg(&cache)
            .env("HOME", &home)
            .env_remove("XDG_CONFIG_HOME");
        if no_cache {
            command.arg("--no-cache");
        }
        command.output().unwrap()
    };
    assert_success(&compile(&directory.join("first").join("app"), false));
    for target in ["arm64-apple-darwin", "aarch64-apple-darwin", "clang"] {
        fs::write(
            configs.join(format!("{target}.cfg")),
            format!("-include\n{}\n", poison.display()),
        )
        .unwrap();
    }
    let changed = compile(&directory.join("changed").join("app"), false);
    assert!(
        !changed.status.success(),
        "a changed default Clang configuration reused the old cache entry"
    );
    assert!(!String::from_utf8_lossy(&changed.stdout).contains("(cached)"));
    let uncached = compile(&directory.join("uncached").join("app"), true);
    assert!(!uncached.status.success());
    fs::remove_dir_all(directory).unwrap();
}

#[cfg(target_os = "macos")]
#[test]
fn volatile_macro_in_clang_configuration_disables_cache_store() {
    let directory = temporary_directory("clang-config-volatile-macro");
    let home = directory.join("home");
    let configs = home.join(".config").join("clang");
    let cache = directory.join("cache");
    let source = directory.join("app.xts");
    fs::create_dir_all(&configs).unwrap();
    let sdk = Command::new("xcrun")
        .arg("--sdk")
        .arg("macosx")
        .arg("--show-sdk-path")
        .output()
        .unwrap();
    assert!(sdk.status.success());
    let sdk = String::from_utf8(sdk.stdout).unwrap();
    fs::write(
        configs.join("arm64-apple-darwin.cfg"),
        format!("-isysroot\n{}\n-DXTSC_BUILD_TIME=__TIME__\n", sdk.trim()),
    )
    .unwrap();
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(28); std.println(); return 0; }\n",
    )
    .unwrap();
    let result = Command::new(compiler())
        .arg(&source)
        .arg("-o")
        .arg(directory.join("app"))
        .arg("--release")
        .arg("--cache-dir")
        .arg(&cache)
        .env("HOME", &home)
        .env_remove("XDG_CONFIG_HOME")
        .output()
        .unwrap();
    assert_success(&result);
    assert!(
        !has_cache_entry(&cache),
        "a Clang configuration using __TIME__ entered the cache"
    );
    fs::remove_dir_all(directory).unwrap();
}

#[cfg(unix)]
#[test]
fn does_not_cache_an_artifact_when_a_header_changes_during_compilation() {
    use std::os::unix::fs::PermissionsExt;

    let directory = temporary_directory("cache-dependency-race");
    let cache = directory.join("cache");
    let header = directory.join("forced-include.h");
    let source = directory.join("app.xts");
    let wrapper = directory.join("clang-wrapper");
    fs::write(&header, "/* version 1 */\n").unwrap();
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(22); std.println(); return 0; }\n",
    )
    .unwrap();
    fs::write(
        &wrapper,
        "#!/bin/sh\n\
         for argument in \"$@\"; do\n\
           if [ \"$argument\" = \"--version\" ]; then\n\
             exec clang \"$@\"\n\
           fi\n\
         done\n\
         for argument in \"$@\"; do\n\
           if [ \"$argument\" = \"-M\" ]; then\n\
             exec clang -include \"$XTSC_TEST_RACE_HEADER\" \"$@\"\n\
           fi\n\
         done\n\
         clang -include \"$XTSC_TEST_RACE_HEADER\" \"$@\"\n\
         status=$?\n\
         if [ \"$status\" -eq 0 ]; then\n\
           printf '#error header changed after compilation\\n' > \"$XTSC_TEST_RACE_HEADER\"\n\
         fi\n\
         exit \"$status\"\n",
    )
    .unwrap();
    let mut permissions = fs::metadata(&wrapper).unwrap().permissions();
    permissions.set_mode(0o755);
    fs::set_permissions(&wrapper, permissions).unwrap();
    let compile = |output: &Path| {
        Command::new(compiler())
            .arg(&source)
            .arg("-o")
            .arg(output)
            .arg("--release")
            .arg("--verbose")
            .arg("--cache-dir")
            .arg(&cache)
            .arg("--cc")
            .arg(&wrapper)
            .env("XTSC_TEST_RACE_HEADER", &header)
            .output()
            .unwrap()
    };
    assert_success(&compile(&directory.join("first").join("app")));
    assert!(
        fs::read_to_string(&header)
            .unwrap()
            .contains("header changed after compilation")
    );
    let second = compile(&directory.join("second").join("app"));
    assert!(
        !second.status.success(),
        "an artifact compiled against an older header was served from cache"
    );
    assert!(!String::from_utf8_lossy(&second.stderr).contains("build cache hit"));
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn cache_restore_validates_every_destination_before_publishing() {
    let directory = temporary_directory("cache-restore-destinations");
    let cache = directory.join("cache");
    let source = directory.join("app.xts");
    let executable = directory.join("app");
    let header = executable.with_extension("h");
    let kept_c = executable.with_extension("c");
    fs::write(
        &source,
        "import * as std from \"std\";\n\
         export fn api(value: u32): u32 { return value + 1; }\n\
         fn main(): i32 { std.print(api(23)); std.println(); return 0; }\n",
    )
    .unwrap();
    assert_success(&compile_with_cache(
        &source,
        &executable,
        &cache,
        &["--release", "--keep-c"],
    ));
    fs::remove_file(&executable).unwrap();
    fs::remove_file(&header).unwrap();
    fs::remove_file(&kept_c).unwrap();
    fs::write(&executable, "OLD-OUTPUT\n").unwrap();
    fs::create_dir(&header).unwrap();

    let blocked = compile_with_cache(
        &source,
        &executable,
        &cache,
        &["--release", "--keep-c", "--verbose"],
    );
    assert!(!blocked.status.success());
    assert_eq!(
        fs::read_to_string(&executable).unwrap(),
        "OLD-OUTPUT\n",
        "a failed restore replaced the primary output before reporting failure"
    );
    fs::remove_dir_all(directory).unwrap();
}

#[cfg(target_os = "macos")]
#[test]
fn failed_restore_and_fallback_roll_back_all_outputs() {
    let directory = temporary_directory("cache-rollback-outputs");
    let cache = directory.join("cache");
    let source = directory.join("app.xts");
    let executable = directory.join("app");
    let header = executable.with_extension("h");
    let kept_c = executable.with_extension("c");
    fs::write(
        &source,
        "import * as std from \"std\";\n\
         export fn api(value: u32): u32 { return value + 1; }\n\
         fn main(): i32 { std.print(api(27)); std.println(); return 0; }\n",
    )
    .unwrap();
    assert_success(&compile_with_cache(
        &source,
        &executable,
        &cache,
        &["--release", "--keep-c"],
    ));
    fs::remove_file(&executable).unwrap();
    fs::remove_file(&header).unwrap();
    fs::remove_file(&kept_c).unwrap();
    fs::write(&executable, "OLD-BINARY\n").unwrap();
    fs::write(&header, "OLD-HEADER\n").unwrap();
    fs::write(&kept_c, "OLD-C\n").unwrap();
    let status = Command::new("chflags")
        .arg("uchg")
        .arg(&executable)
        .status()
        .unwrap();
    assert!(status.success());

    let blocked = compile_with_cache(
        &source,
        &executable,
        &cache,
        &["--release", "--keep-c", "--verbose"],
    );
    let executable_contents = fs::read_to_string(&executable).unwrap();
    let header_contents = fs::read_to_string(&header).unwrap();
    let kept_c_contents = fs::read_to_string(&kept_c).unwrap();
    let status = Command::new("chflags")
        .arg("nouchg")
        .arg(&executable)
        .status()
        .unwrap();
    assert!(status.success());

    assert!(!blocked.status.success());
    assert_eq!(executable_contents, "OLD-BINARY\n");
    assert_eq!(header_contents, "OLD-HEADER\n");
    assert_eq!(kept_c_contents, "OLD-C\n");
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn cache_key_includes_working_directory_for_relative_search_paths() {
    let directory = temporary_directory("cache-cwd");
    let cache = directory.join("cache");
    let source = directory.join("app.xts");
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(23); std.println(); return 0; }\n",
    )
    .unwrap();
    for (name, version) in [("cwd-one", "v1"), ("cwd-two", "v2")] {
        let include = directory.join(name).join("include");
        fs::create_dir_all(&include).unwrap();
        fs::write(
            include.join("stdio.h"),
            format!("#include_next <stdio.h>\n/* {version} */\n"),
        )
        .unwrap();
    }
    let compile = |cwd: &Path, output: &Path| {
        Command::new(compiler())
            .arg(&source)
            .arg("-o")
            .arg(output)
            .arg("--release")
            .arg("--cache-dir")
            .arg(&cache)
            .env("CPATH", "include")
            .current_dir(cwd)
            .output()
            .unwrap()
    };
    let first_cwd = directory.join("cwd-one");
    let second_cwd = directory.join("cwd-two");
    assert_success(&compile(&first_cwd, &directory.join("first").join("app")));
    let changed = compile(&second_cwd, &directory.join("second").join("app"));
    assert_success(&changed);
    assert!(
        !String::from_utf8_lossy(&changed.stdout).contains("(cached)"),
        "a relative CPATH path reused an entry built in another working directory"
    );
    let warm = compile(&second_cwd, &directory.join("warm").join("app"));
    assert_success(&warm);
    assert!(String::from_utf8_lossy(&warm.stdout).contains("(cached)"));
    fs::remove_dir_all(directory).unwrap();
}

#[cfg(unix)]
#[test]
fn invalidates_cache_when_an_include_symlink_target_changes() {
    use std::os::unix::fs::symlink;

    let directory = temporary_directory("cache-header-symlink");
    let cache = directory.join("cache");
    let source = directory.join("app.xts");
    let first_include = directory.join("v1");
    let second_include = directory.join("v2");
    fs::create_dir_all(&first_include).unwrap();
    fs::create_dir_all(&second_include).unwrap();
    fs::write(
        first_include.join("stdio.h"),
        "#include_next <stdio.h>\n/* v1 */\n",
    )
    .unwrap();
    fs::write(
        second_include.join("stdio.h"),
        "#include_next <stdio.h>\n/* v2 */\n",
    )
    .unwrap();
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(27); std.println(); return 0; }\n",
    )
    .unwrap();
    let include = directory.join("include");
    symlink(&first_include, &include).unwrap();
    let compile = |output: &Path| {
        Command::new(compiler())
            .arg(&source)
            .arg("-o")
            .arg(output)
            .arg("--release")
            .arg("--cache-dir")
            .arg(&cache)
            .env("CPATH", &include)
            .output()
            .unwrap()
    };
    assert_success(&compile(&directory.join("first").join("app")));
    fs::remove_file(&include).unwrap();
    symlink(&second_include, &include).unwrap();
    let changed = compile(&directory.join("changed").join("app"));
    assert_success(&changed);
    assert!(
        !String::from_utf8_lossy(&changed.stdout).contains("(cached)"),
        "a retargeted include symlink reused the old cache entry"
    );
    let warm = compile(&directory.join("warm").join("app"));
    assert_success(&warm);
    assert!(String::from_utf8_lossy(&warm.stdout).contains("(cached)"));
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn invalidates_cache_when_an_override_system_header_changes() {
    let directory = temporary_directory("cache-system-header");
    let cache = directory.join("cache");
    let source = directory.join("app.xts");
    let system = directory.join("system");
    fs::create_dir_all(&system).unwrap();
    let header = system.join("stdio.h");
    fs::write(&header, "#include_next <stdio.h>\n/* version 1 */\n").unwrap();
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(29); std.println(); return 0; }\n",
    )
    .unwrap();
    let override_options = format!("+-isystem{}", system.display());
    let compile = |output: &Path| {
        Command::new(compiler())
            .arg(&source)
            .arg("-o")
            .arg(output)
            .arg("--release")
            .arg("--cache-dir")
            .arg(&cache)
            .env("CCC_OVERRIDE_OPTIONS", &override_options)
            .output()
            .unwrap()
    };
    assert_success(&compile(&directory.join("first").join("app")));
    fs::write(&header, "#include_next <stdio.h>\n/* version 2 */\n").unwrap();
    let changed = compile(&directory.join("changed").join("app"));
    assert_success(&changed);
    assert!(
        !String::from_utf8_lossy(&changed.stdout).contains("(cached)"),
        "a changed -isystem header reused the old cache entry"
    );
    let run = Command::new(directory.join("changed").join("app"))
        .output()
        .unwrap();
    assert!(run.status.success());
    assert_eq!(String::from_utf8_lossy(&run.stdout), "29\n");
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn rejects_truncated_cache_manifests_and_rebuilds() {
    let directory = temporary_directory("cache-manifest-truncation");
    let cache = directory.join("cache");
    let source = directory.join("app.xts");
    fs::write(
        &source,
        "import * as std from \"std\"; fn main(): i32 { std.print(31); std.println(); return 0; }\n",
    )
    .unwrap();
    assert_success(&compile_with_cache(
        &source,
        &directory.join("first").join("app"),
        &cache,
        &["--release"],
    ));
    let entry = cache_entry(&cache);
    let manifest = fs::read_to_string(entry.join("manifest")).unwrap();
    let prefix = manifest.lines().take(2).collect::<Vec<_>>().join("\n") + "\n";
    fs::write(entry.join("manifest"), prefix).unwrap();

    let repaired = compile_with_cache(
        &source,
        &directory.join("repaired").join("app"),
        &cache,
        &["--release"],
    );
    assert_success(&repaired);
    assert!(
        !String::from_utf8_lossy(&repaired.stdout).contains("(cached)"),
        "a truncated manifest was treated as a cache hit"
    );
    let run = Command::new(directory.join("repaired").join("app"))
        .output()
        .unwrap();
    assert!(run.status.success());
    assert_eq!(String::from_utf8_lossy(&run.stdout), "31\n");
    let warm = compile_with_cache(
        &source,
        &directory.join("warm").join("app"),
        &cache,
        &["--release"],
    );
    assert_success(&warm);
    assert!(String::from_utf8_lossy(&warm.stdout).contains("(cached)"));
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn rejects_cache_entries_copied_to_another_key() {
    let directory = temporary_directory("cache-key-binding");
    let cache = directory.join("cache");
    let first_source = directory.join("first.xts");
    let second_source = directory.join("second.xts");
    fs::write(
        &first_source,
        "import * as std from \"std\"; fn main(): i32 { std.print(71); std.println(); return 0; }\n",
    )
    .unwrap();
    fs::write(
        &second_source,
        "import * as std from \"std\"; fn main(): i32 { std.print(73); std.println(); return 0; }\n",
    )
    .unwrap();
    let first = compile_with_cache(
        &first_source,
        &directory.join("first").join("app"),
        &cache,
        &["--release", "--verbose"],
    );
    assert_success(&first);
    let first_key = cache_key_from_verbose(&first);
    let second = compile_with_cache(
        &second_source,
        &directory.join("second").join("app"),
        &cache,
        &["--release", "--verbose"],
    );
    assert_success(&second);
    let second_key = cache_key_from_verbose(&second);
    assert_ne!(first_key, second_key);
    assert!(cache.join(&first_key).is_dir());
    assert!(cache.join(&second_key).is_dir());

    fs::remove_dir_all(cache.join(&second_key)).unwrap();
    fs::create_dir(cache.join(&second_key)).unwrap();
    for entry in fs::read_dir(cache.join(&first_key)).unwrap() {
        let entry = entry.unwrap();
        fs::copy(
            entry.path(),
            cache.join(&second_key).join(entry.file_name()),
        )
        .unwrap();
    }
    let repaired_output = directory.join("repaired").join("app");
    let repaired = compile_with_cache(&second_source, &repaired_output, &cache, &["--release"]);
    assert_success(&repaired);
    assert!(
        !String::from_utf8_lossy(&repaired.stdout).contains("(cached)"),
        "a manifest copied to another key was accepted"
    );
    let run = Command::new(&repaired_output).output().unwrap();
    assert!(run.status.success());
    assert_eq!(String::from_utf8_lossy(&run.stdout), "73\n");
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn rejects_derived_output_path_collisions() {
    let directory = temporary_directory("derived-output-collision");
    let source = directory.join("app.xts");
    fs::write(
        &source,
        "export fn api(value: u32): u32 { return value + 1; }\n\
         fn main(): i32 { return 0; }\n",
    )
    .unwrap();
    let header_collision = Command::new(compiler())
        .arg(&source)
        .arg("-o")
        .arg(directory.join("result.h"))
        .arg("--release")
        .output()
        .unwrap();
    assert!(!header_collision.status.success());
    let stderr = String::from_utf8_lossy(&header_collision.stderr);
    assert!(
        stderr.contains("generated API header"),
        "unexpected stderr: {stderr}"
    );
    let source_collision = Command::new(compiler())
        .arg(&source)
        .arg("-o")
        .arg(directory.join("result.c"))
        .arg("--release")
        .arg("--keep-c")
        .output()
        .unwrap();
    assert!(!source_collision.status.success());
    let stderr = String::from_utf8_lossy(&source_collision.stderr);
    assert!(
        stderr.contains("generated source"),
        "unexpected stderr: {stderr}"
    );
    fs::remove_dir_all(directory).unwrap();
}

#[cfg(target_os = "macos")]
#[test]
fn rejects_case_insensitive_derived_output_collisions() {
    let directory = temporary_directory("derived-output-case");
    let source = directory.join("app.xts");
    fs::write(
        &source,
        "export fn api(value: u32): u32 { return value + 1; }\n\
         fn main(): i32 { return 0; }\n",
    )
    .unwrap();
    let header_collision = Command::new(compiler())
        .arg(&source)
        .arg("-o")
        .arg(directory.join("result.H"))
        .arg("--release")
        .output()
        .unwrap();
    assert!(!header_collision.status.success());
    let stderr = String::from_utf8_lossy(&header_collision.stderr);
    assert!(
        stderr.contains("generated API header"),
        "unexpected stderr: {stderr}"
    );
    let source_collision = Command::new(compiler())
        .arg(&source)
        .arg("-o")
        .arg(directory.join("result.C"))
        .arg("--release")
        .arg("--keep-c")
        .output()
        .unwrap();
    assert!(!source_collision.status.success());
    let stderr = String::from_utf8_lossy(&source_collision.stderr);
    assert!(
        stderr.contains("generated source"),
        "unexpected stderr: {stderr}"
    );
    fs::remove_dir_all(directory).unwrap();
}

#[cfg(target_os = "macos")]
#[test]
fn custom_link_inputs_disable_cache_reuse() {
    let directory = temporary_directory("cache-link-inputs");
    let cache = directory.join("cache");
    let library_directory = directory.join("lib");
    fs::create_dir_all(&library_directory).unwrap();
    let library_source = directory.join("custom.c");
    let library_object = directory.join("custom.o");
    let library = library_directory.join("libcustom.a");
    fs::write(&library_source, "int custom(void) { return 1; }\n").unwrap();
    let compile_library = || {
        let object = Command::new("clang")
            .arg("-c")
            .arg(&library_source)
            .arg("-o")
            .arg(&library_object)
            .output()
            .unwrap();
        assert_success(&object);
        let archive = Command::new("ar")
            .arg("rcs")
            .arg(&library)
            .arg(&library_object)
            .output()
            .unwrap();
        assert_success(&archive);
    };
    compile_library();
    let source = directory.join("app.xts");
    fs::write(
        &source,
        "import * as std from \"std\";\n\
         declare fn custom(): i32;\n\
         fn main(): i32 {\n\
           unsafe(() => { std.print(custom()); std.println(); });\n\
           return 0;\n\
         }\n",
    )
    .unwrap();
    let override_options = format!("+-L{} +-lcustom", library_directory.display());
    let compile = |output: &Path| {
        Command::new(compiler())
            .arg(&source)
            .arg("-o")
            .arg(output)
            .arg("--release")
            .arg("--verbose")
            .arg("--cache-dir")
            .arg(&cache)
            .env("CCC_OVERRIDE_OPTIONS", &override_options)
            .output()
            .unwrap()
    };
    let first_output = directory.join("first").join("app");
    assert_success(&compile(&first_output));
    let first_run = Command::new(&first_output).output().unwrap();
    assert!(first_run.status.success());
    assert_eq!(String::from_utf8_lossy(&first_run.stdout), "1\n");

    fs::write(&library_source, "int custom(void) { return 2; }\n").unwrap();
    compile_library();
    let second_output = directory.join("second").join("app");
    let second = compile(&second_output);
    assert_success(&second);
    let stderr = String::from_utf8_lossy(&second.stderr);
    assert!(
        stderr.contains("custom link inputs are active"),
        "unexpected stderr: {stderr}"
    );
    assert!(!String::from_utf8_lossy(&second.stdout).contains("(cached)"));
    let second_run = Command::new(&second_output).output().unwrap();
    assert!(second_run.status.success());
    assert_eq!(String::from_utf8_lossy(&second_run.stdout), "2\n");
    fs::remove_dir_all(directory).unwrap();
}

const INIT_MAIN: &str = "import * as std from \"std\";\n\nfn main(): i32 {\n  std.println(\"Hello, XTS!\");\n  return 0;\n}\n";
const INIT_README: &str =
    "# XTS project\n\nRun the project with:\n\n```sh\nxtsc run main.xts\n```\n";
const INIT_GITIGNORE: &str = "/main\n*.o\n*.dylib\n*.so\n*.dll\n*.exe\n";

fn assert_init_files(directory: &Path) {
    assert_eq!(
        fs::read_to_string(directory.join("main.xts")).unwrap(),
        INIT_MAIN
    );
    assert_eq!(
        fs::read_to_string(directory.join("README.md")).unwrap(),
        INIT_README
    );
    assert_eq!(
        fs::read_to_string(directory.join(".gitignore")).unwrap(),
        INIT_GITIGNORE
    );
}

#[test]
fn init_creates_a_runnable_template_project() {
    let directory = temporary_directory("init-explicit");
    let project = directory.join("hello");
    let result = Command::new(compiler())
        .arg("init")
        .arg(&project)
        .output()
        .unwrap();
    assert_success(&result);
    assert_eq!(
        String::from_utf8_lossy(&result.stdout),
        format!("Initialized XTS project in {}\n", project.display())
    );
    assert!(result.stderr.is_empty());
    assert_init_files(&project);

    let run = Command::new(compiler())
        .arg("run")
        .arg(project.join("main.xts"))
        .current_dir(&directory)
        .output()
        .unwrap();
    assert_success(&run);
    assert_eq!(String::from_utf8_lossy(&run.stdout), "Hello, XTS!\n");
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn init_uses_the_current_directory_when_no_path_is_given() {
    let directory = temporary_directory("init-current");
    let result = Command::new(compiler())
        .arg("init")
        .current_dir(&directory)
        .output()
        .unwrap();
    assert_success(&result);
    assert_eq!(
        String::from_utf8_lossy(&result.stdout),
        "Initialized XTS project in .\n"
    );
    assert_init_files(&directory);
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn init_rejects_non_empty_directories_without_modifying_them() {
    let directory = temporary_directory("init-non-empty");
    let sentinel = directory.join("keep.txt");
    fs::write(&sentinel, "keep\n").unwrap();
    let result = Command::new(compiler())
        .arg("init")
        .arg(&directory)
        .output()
        .unwrap();
    assert_eq!(result.status.code(), Some(1));
    assert!(result.stdout.is_empty());
    let stderr = String::from_utf8_lossy(&result.stderr);
    assert!(stderr.contains("not empty"), "{stderr}");
    assert_eq!(fs::read_to_string(&sentinel).unwrap(), "keep\n");
    assert!(!directory.join("main.xts").exists());
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn init_rejects_files_and_invalid_arguments() {
    let directory = temporary_directory("init-invalid");
    let file = directory.join("existing.xts");
    fs::write(&file, "keep\n").unwrap();
    let file_target = Command::new(compiler())
        .arg("init")
        .arg(&file)
        .output()
        .unwrap();
    assert_eq!(file_target.status.code(), Some(1));
    assert_eq!(fs::read_to_string(&file).unwrap(), "keep\n");

    let unknown = Command::new(compiler())
        .args(["init", "--unknown"])
        .output()
        .unwrap();
    assert_eq!(unknown.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&unknown.stderr).contains("unknown `init` option"));

    let extra = Command::new(compiler())
        .args(["init", "one", "two"])
        .output()
        .unwrap();
    assert_eq!(extra.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&extra.stderr).contains("unexpected extra input"));

    let empty = Command::new(compiler())
        .args(["init", ""])
        .output()
        .unwrap();
    assert_eq!(empty.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&empty.stderr).contains("must not be empty"));

    let help = Command::new(compiler())
        .args(["init", "--help"])
        .output()
        .unwrap();
    assert_success(&help);
    assert!(String::from_utf8_lossy(&help.stdout).contains("Usage: xtsc init [directory]"));
    for arguments in [["init", "--help", "extra"], ["init", "dir", "--help"]] {
        let help = Command::new(compiler()).args(arguments).output().unwrap();
        assert_success(&help);
        assert!(String::from_utf8_lossy(&help.stdout).contains("Usage: xtsc init [directory]"));
    }
    fs::remove_dir_all(directory).unwrap();
}
