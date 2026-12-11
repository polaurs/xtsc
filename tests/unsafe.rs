use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

static NEXT_TEMP: AtomicU64 = AtomicU64::new(0);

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
        "xtsc-unsafe-test-{name}-{}-{nonce}-{sequence}",
        std::process::id()
    ));
    fs::create_dir_all(&directory).unwrap();
    directory
}

fn compile(source: &Path, output: &Path, extra: &[&str]) -> std::process::Output {
    let mut command = Command::new(compiler());
    command.arg(source).arg("-o").arg(output).args(extra);
    command.output().unwrap()
}

#[test]
fn runs_checked_unsafe_pointer_operations() {
    let directory = temporary_directory("pointer-run");
    let executable = directory.join("unsafe");
    let result = compile(
        &PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("examples/unsafe.xts"),
        &executable,
        &["--release", "--no-cache"],
    );
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let run = Command::new(executable).output().unwrap();
    assert!(run.status.success());
    assert_eq!(String::from_utf8_lossy(&run.stdout), "42\n7\n");
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn rejects_pointer_operations_outside_unsafe() {
    let directory = temporary_directory("pointer-reject");
    let source = directory.join("safe.xts");
    fs::write(
        &source,
        "fn main(): i32 {\n\
           let value: u32 = 1;\n\
           const pointer: Ptr<u32> = addressOf(value);\n\
           ptrWrite(pointer, 2);\n\
           return 0;\n\
         }\n",
    )
    .unwrap();
    let result = compile(
        &source,
        &directory.join("safe"),
        &["--release", "--no-cache"],
    );
    assert!(!result.status.success());
    let stderr = String::from_utf8_lossy(&result.stderr);
    assert!(stderr.contains("addressOf"), "unexpected stderr: {stderr}");
    assert!(
        stderr.contains("requires an `unsafe(() => { ... })` block"),
        "unexpected stderr: {stderr}"
    );
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn rejects_extern_calls_outside_unsafe() {
    let directory = temporary_directory("extern-reject");
    let source = directory.join("safe-extern.xts");
    fs::write(
        &source,
        "declare fn abs(value: i32): i32;\n\
         fn main(): i32 {\n\
           return abs(-1);\n\
         }\n",
    )
    .unwrap();
    let result = compile(
        &source,
        &directory.join("safe-extern"),
        &["--release", "--no-cache"],
    );
    assert!(!result.status.success());
    let stderr = String::from_utf8_lossy(&result.stderr);
    assert!(
        stderr.contains("requires an `unsafe(() => { ... })` block"),
        "unexpected stderr: {stderr}"
    );
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn preserves_left_to_right_evaluation_and_single_target_evaluation() {
    let directory = temporary_directory("evaluation-order");
    let source = directory.join("order.xts");
    let executable = directory.join("order");
    fs::write(
        &source,
        r#"
import * as std from "std";
fn left(): u32 {
  std.print("L");
  return 1;
}

fn right(): u32 {
  std.print("R");
  return 2;
}

fn sum(first: u32, second: u32): u32 {
  return first + second;
}

fn target(): usize {
  std.print("T");
  return 1;
}

fn source(): u32 {
  std.print("S");
  return 9;
}

fn nextIndex(counter: Ptr<u32>): usize {
  unsafe(() => {
    ptrWrite(counter, ptrRead(counter) + 1);
  });
  std.print("I");
  return 1;
}

fn choose(first: Ptr<u32>, second: Ptr<u32>, state: Ptr<u32>): Ptr<u32> {
  std.print("P");
  let pick: Ptr<u32> = first;
  unsafe(() => {
    if (ptrRead(state) == 1) {
      pick = second;
    }
  });
  return pick;
}

fn produce(state: Ptr<u32>): u32 {
  std.print("V");
  unsafe(() => {
    ptrWrite(state, 1);
  });
  return 70;
}

fn main(): i32 {
  std.print(sum(left(), right()));
  std.println();
  std.print(left() + right());
  std.println();
  let aliased: u32 = 10;
  unsafe(() => {
    std.print(aliased + produce(addressOf(aliased)));
  });
  std.println();

  let values: Array<u32, 3> = [0, 10, 0];
  values[target()] = source();
  std.print(values[1]);
  std.println();

  let counter: u32 = 0;
  unsafe(() => {
    values[nextIndex(addressOf(counter))]++;
  });
  std.print(counter);
  std.print(":");
  std.print(values[1]);
  std.println();

  let first: u32 = 10;
  let second: u32 = 20;
  let state: u32 = 0;
  unsafe(() => {
    ptrWrite(
      choose(addressOf(first), addressOf(second), addressOf(state)),
      produce(addressOf(state))
    );
  });
  std.print(first);
  std.print(":");
  std.print(second);
  std.println();
  return 0;
}
"#,
    )
    .unwrap();
    let result = compile(&source, &executable, &["--release", "--no-cache"]);
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let run = Command::new(&executable).output().unwrap();
    assert!(
        run.status.success(),
        "{}",
        String::from_utf8_lossy(&run.stderr)
    );
    assert_eq!(
        String::from_utf8_lossy(&run.stdout),
        "LR3\nLR3\nV80\nTS9\nI1:10\nPV70:20\n"
    );
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn rejects_inline_assembly_with_unmodeled_register_clobbers() {
    let directory = temporary_directory("asm-clobber");
    let source = directory.join("clobber.xts");
    fs::write(
        &source,
        "fn main(): i32 {\n\
           unsafe(() => { asm(\"mov w0, #9\"); });\n\
           return 0;\n\
         }\n",
    )
    .unwrap();
    let result = compile(
        &source,
        &directory.join("clobber"),
        &["--release", "--no-cache"],
    );
    assert!(!result.status.success());
    let stderr = String::from_utf8_lossy(&result.stderr);
    assert!(
        stderr.contains("only accepts the no-op template"),
        "unexpected stderr: {stderr}"
    );
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn traps_pointer_offset_overflow_instead_of_emitting_c_pointer_ub() {
    let directory = temporary_directory("pointer-offset-overflow");
    let source = directory.join("offset.xts");
    fs::write(
        &source,
        "fn main(): i32 {\n\
           let value: u32 = 1;\n\
           unsafe(() => {\n\
             const pointer: Ptr<u32> = addressOf(value);\n\
             const far: Ptr<u32> = ptrOffset(pointer, 9223372036854775808);\n\
             ptrWrite(far, 2);\n\
           });\n\
           return 0;\n\
         }\n",
    )
    .unwrap();
    let executable = directory.join("offset");
    let result = compile(&source, &executable, &["--release", "--no-cache"]);
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let run = Command::new(executable).output().unwrap();
    assert!(!run.status.success());
    let stderr = String::from_utf8_lossy(&run.stderr);
    assert!(
        stderr.contains("pointer offset overflow"),
        "unexpected stderr: {stderr}"
    );
    fs::remove_dir_all(directory).unwrap();
}
