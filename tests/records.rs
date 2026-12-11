use std::fs;
use std::path::PathBuf;
use std::process::{Command, Output};
use std::sync::atomic::{AtomicU64, Ordering};

static NEXT_TEMP: AtomicU64 = AtomicU64::new(0);

struct Workspace(PathBuf);

impl Workspace {
    fn new() -> Self {
        let sequence = NEXT_TEMP.fetch_add(1, Ordering::Relaxed);
        let path =
            std::env::temp_dir().join(format!("xtsc-records-{}-{sequence}", std::process::id()));
        fs::create_dir_all(&path).unwrap();
        Self(path)
    }

    fn command(&self, source: &str) -> Command {
        let path = self.0.join("main.xts");
        fs::write(&path, source).unwrap();
        let mut command = Command::new(env!("CARGO_BIN_EXE_xtsc"));
        command.arg(path);
        command
    }

    fn compile(&self, source: &str, arguments: &[&str]) -> Output {
        self.command(source)
            .args(["--no-cache", "--release", "-o"])
            .arg(self.0.join("program"))
            .args(arguments)
            .output()
            .unwrap()
    }
}

impl Drop for Workspace {
    fn drop(&mut self) {
        fs::remove_dir_all(&self.0).unwrap();
    }
}

fn success(output: &Output) {
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
}

#[test]
fn composes_exported_records_and_preserves_call_order() {
    let workspace = Workspace::new();
    fs::write(
        workspace.0.join("part.xts"),
        r#"
        export type Part = { count: u32; };
        export fn snapshot(part: Part): u32 { return part.count; }
        export fn withAdded(part: Part, delta: u32): Part {
          return { count: part.count + delta };
        }
        "#,
    )
    .unwrap();
    let source = r#"
        import * as std from "std";
        import { Part, snapshot, withAdded } from "./part.xts";
        type Whole = { part: Part; };
        fn next(pointer: Ptr<u32>): u32 {
          unsafe(() => {
            let value = ptrRead(pointer) + 1;
            ptrWrite(pointer, value);
            return value;
          });
        }
        fn pair(first: u32, second: u32): Part {
          return { count: first * 10 + second };
        }
        fn main(): i32 {
          let value: Whole = { part: { count: 1 } };
          const copy = value;
          value.part = withAdded(value.part, 2);
          std.println(snapshot(copy.part));
          std.println(snapshot(value.part));
          let sequence: u32 = 0;
          unsafe(() => {
            std.println(pair(next(addressOf(sequence)), next(addressOf(sequence))).count);
          });
          return 0;
        }
    "#;
    for options in [&["--release"][..], &["-O0"][..]] {
        success(&workspace.compile(source, options));
        let result = Command::new(workspace.0.join("program")).output().unwrap();
        success(&result);
        assert_eq!(result.stdout, b"1\n3\n12\n");
    }
    success(
        &workspace
            .command(source)
            .arg("--emit=decl")
            .output()
            .unwrap(),
    );
    let declarations = fs::read_to_string(workspace.0.join("main.d.xts")).unwrap();
    assert!(declarations.contains("declare fn snapshot"));
    assert!(declarations.contains("export type Part = {"));
}

#[test]
fn exits_and_continues_the_innermost_loop() {
    let workspace = Workspace::new();
    let source = r#"
        import * as std from "std";
        type Step = { kind: "add"; value: u32; } | { kind: "skip"; };

        fn step(index: u32): Step {
          if (index == 1) { return { kind: "skip" }; }
          return { kind: "add", value: index };
        }

        fn main(): i32 {
          let sum: u32 = 0;
          let i: u32 = 0;
          let passes: u32 = 0;
          for (; i < 5; i++) {
            passes++;
            if (passes > 5) { break; }
            const action = step(i);
            if (action.kind !== "add") continue;
            let j: u32 = 0;
            while (j < 5) {
              j++;
              if (j < 2) { continue; }
              if (j == 3) { break; }
              sum = sum + action.value + j;
            }
            if (i == 3) { break; }
          }
          std.println(sum);
          std.println(i);
          return 0;
        }
    "#;
    for profile in ["--release", "-O0"] {
        success(&workspace.compile(source, &[profile]));
        let result = Command::new(workspace.0.join("program")).output().unwrap();
        success(&result);
        assert_eq!(result.stdout, b"11\n3\n");
    }
}

#[test]
fn checks_loop_jump_scope() {
    let workspace = Workspace::new();
    for (source, expected) in [
        (
            "fn f(): void { break; }",
            "`break` is only allowed inside a loop",
        ),
        (
            "fn f(): void { for (;;) { break; } continue; }",
            "`continue` is only allowed inside a loop",
        ),
        (
            "fn f(): u32 { while (true) { break; } }",
            "can reach the end without returning",
        ),
    ] {
        let output = workspace.command(source).arg("--check").output().unwrap();
        let error = String::from_utf8_lossy(&output.stderr);
        assert!(
            !output.status.success() && error.contains(expected),
            "{source}: {error}"
        );
    }
}

#[test]
fn rejects_removed_value_classes_and_reserved_class_syntax() {
    let workspace = Workspace::new();
    for (source, message) in [
        ("@value class P { x: u32; }", "decorators are not supported"),
        (
            "@value export class P { x: u32; }",
            "decorators are not supported",
        ),
        (
            "export @value class P { x: u32; }",
            "decorators are not supported",
        ),
        (
            "class P { x: u32; }",
            "class declarations are not supported",
        ),
        (
            "export class P { x: u32; }",
            "class declarations are not supported",
        ),
        (
            "@reflect([std.ecs]) class P {}",
            "decorators are not supported",
        ),
        (
            "type P = { x: u32; }; fn make(): P { return new P(); }",
            "class construction is not supported",
        ),
        (
            "fn f(): number { return this.x; }",
            "this requires a supported instance method",
        ),
    ] {
        let output = workspace.command(source).arg("--check").output().unwrap();
        let error = String::from_utf8_lossy(&output.stderr);
        assert!(
            !output.status.success() && error.contains(message),
            "{source}: {error}"
        );
    }
}

#[test]
fn copies_nested_records_and_sequences_literal_fields() {
    let workspace = Workspace::new();
    let output = workspace.compile(
        r#"
        import * as std from "std";
        type Point = { x: u32; y: u32; };
        type Value = { point: Point; default: u32; $a: u32; _da: u32; };
        fn next(pointer: Ptr<u32>): u32 {
          unsafe(() => { let value = ptrRead(pointer); ptrWrite(pointer, value + 1); return value; });
        }
        fn identity(value: Value): Value { return value; }
        fn main(): i32 {
          let counter: u32 = 1;
          let point: Point = { x: 0, y: 0 };
          unsafe(() => { point = { y: next(addressOf(counter)), x: next(addressOf(counter)) }; });
          const $a: u32 = 4;
          const _da: u32 = 5;
          let value = identity({ point, default: 3, $a, _da });
          let copy = identity(value);
          copy.point.x++;
          std.print(value.point.x);
          std.print(copy.point.x);
          std.print(copy.point.y);
          std.print(copy.default);
          std.print(copy.$a);
          std.print(copy._da);
          return 0;
        }
        "#,
        &[],
    );
    success(&output);
    let result = Command::new(workspace.0.join("program")).output().unwrap();
    success(&result);
    assert_eq!(result.stdout, b"231345");
}

#[test]
fn imports_record_types_and_links_generated_xts_record_abi() {
    let workspace = Workspace::new();
    let library = workspace.0.join("library.xts");
    fs::write(&library, "export type Point = { x: u32; y: u32; }; export fn make(x: u32): Point { return { x: x, y: x + 1 }; }").unwrap();
    let compiler = env!("CARGO_BIN_EXE_xtsc");
    success(
        &Command::new(compiler)
            .arg(&library)
            .args(["--emit=obj", "--release", "--no-cache", "-o"])
            .arg(workspace.0.join("library.o"))
            .output()
            .unwrap(),
    );
    success(
        &Command::new(compiler)
            .arg(&library)
            .arg("--emit=decl")
            .output()
            .unwrap(),
    );
    fs::write(workspace.0.join("main.xts"), "import * as std from \"std\"; import { Point, make } from \"./library.d.xts\"; fn main(): i32 { unsafe(() => { let point: Point = make(41); std.print(point.y); }); return 0; }").unwrap();
    success(
        &Command::new(compiler)
            .arg(workspace.0.join("main.xts"))
            .args(["--emit=c", "--no-cache", "-o"])
            .arg(workspace.0.join("main.c"))
            .output()
            .unwrap(),
    );
    success(
        &Command::new("clang")
            .args(["-std=c11", "-O2"])
            .arg(workspace.0.join("main.c"))
            .arg(workspace.0.join("library.o"))
            .args(["-lm", "-o"])
            .arg(workspace.0.join("program"))
            .output()
            .unwrap(),
    );
    let result = Command::new(workspace.0.join("program")).output().unwrap();
    success(&result);
    assert_eq!(result.stdout, b"42");
}

#[test]
fn diagnoses_record_layout_and_mutability_errors() {
    for (source, message) in [
        (
            "type A = { value: u32; }; fn main(): i32 { let a: A = {}; return 0; }",
            "missing field",
        ),
        (
            "type A = { value: u32; }; fn main(): i32 { let a: A = { value: 1, value: 2 }; return 0; }",
            "duplicate field",
        ),
        (
            "type A = { value: u32; }; fn main(): i32 { const value: u32 = 1; let a: A = { value, value: 2 }; return 0; }",
            "duplicate field",
        ),
        (
            "type A = { value: u32; }; fn main(): i32 { let a: A = { other: 1 }; return 0; }",
            "unknown field",
        ),
        (
            "type A = { value: u32; }; fn main(): i32 { const a: A = { value: 1 }; a.value = 2; return 0; }",
            "immutable",
        ),
        (
            "type A = { value: A; }; fn main(): i32 { return 0; }",
            "recursive record",
        ),
        (
            "type A = { value: u32; value: u32; }; fn main(): i32 { return 0; }",
            "duplicate field",
        ),
        (
            "type A = { value: u32; }; fn main(): i32 { let a: A; return 0; }",
            "must be initialized",
        ),
        (
            "fn main(): i32 { let a = { value: 1 }; return 0; }",
            "named record type context",
        ),
        (
            "type A = { value: u32; }; type B = { value: u32; }; fn f(a: A): void {} fn main(): i32 { let b: B = { value: 1 }; f(b); return 0; }",
            "expected `A`",
        ),
        (
            "type A = { value: Ptr<u8>; }; fn f(a: A): void {} fn main(): i32 { let a: A = { value: argument(0) }; f(a); return 0; }",
            "unsafe",
        ),
    ] {
        let workspace = Workspace::new();
        let output = workspace.compile(source, &[]);
        assert!(!output.status.success(), "accepted {source}");
        assert!(
            String::from_utf8_lossy(&output.stderr).contains(message),
            "{}",
            String::from_utf8_lossy(&output.stderr)
        );
    }
}

#[test]
fn checks_integer_conversions_and_process_arguments() {
    let workspace = Workspace::new();
    let output = workspace.compile("import * as std from \"std\"; fn main(): i32 { let count = argumentCount(); std.print(count); unsafe(() => { let arg = argument(1); std.print(ptrRead(arg) as u32); if (!ptrIsNull(argument(count))) { return 1; } }); return 0; }", &[]);
    success(&output);
    let result = Command::new(workspace.0.join("program"))
        .arg("A")
        .output()
        .unwrap();
    success(&result);
    assert_eq!(result.stdout, b"265");
    for value in ["300", "-1"] {
        let source = format!(
            "import * as std from \"std\"; fn main(): i32 {{ let value: i32 = {value}; let byte = value as u8; std.print(byte as u32); return 0; }}"
        );
        success(&workspace.compile(&source, &[]));
        let result = Command::new(workspace.0.join("program")).output().unwrap();
        assert!(!result.status.success());
        assert!(String::from_utf8_lossy(&result.stderr).contains("conversion out of range"));
    }
}

#[test]
fn checks_number_conversion_limits_and_cast_precedence() {
    let workspace = Workspace::new();
    let output = workspace.compile(
        r#"
        import * as std from "std";
        fn main(): i32 {
          let left: i32 = 2;
          let right: i32 = 3;
          std.print(left + right as u32);
          std.print((left as u32) + (right as u32));
          if (left as u32 < 3 && right as u32 == 3) { std.print(1); }
          let inferred = 42;
          std.print(inferred as u32);
          return 0;
        }
    "#,
        &[],
    );
    success(&output);
    let result = Command::new(workspace.0.join("program")).output().unwrap();
    success(&result);
    assert_eq!(result.stdout, b"55142");
    for value in ["1.5", "-1", "1e309", "18446744073709551616", "4294967296"] {
        let target = if value == "18446744073709551616" {
            "usize"
        } else {
            "u32"
        };
        let source = format!(
            "fn main(): i32 {{ let value = {value}; let converted = value as {target}; return 0; }}"
        );
        success(&workspace.compile(&source, &[]));
        let result = Command::new(workspace.0.join("program")).output().unwrap();
        assert!(!result.status.success());
        assert!(String::from_utf8_lossy(&result.stderr).contains("conversion out of range"));
    }
}

#[test]
fn casts_integers_to_exact_numbers() {
    let workspace = Workspace::new();
    let output = workspace.compile(
        r#"
        import * as std from "std";
        fn main(): i32 {
          const signed: i32 = -7;
          const signedMinimum: i32 = -2147483648;
          const small: u8 = 9;
          const smallMaximum: u8 = 255;
          const wide: u32 = 42;
          const wideMaximum: u32 = 4294967295;
          const exact: usize = 9007199254740992;
          const fraction: number = 1.5;
          const sum: number = (signed as number) + (small as number) + (wide as number);
          if (sum != 44) { return 1; }
          if ((exact as number) != 9007199254740992) { return 2; }
          if ((fraction as number) != 1.5) { return 3; }
          if ((signedMinimum as number) != -2147483648) { return 4; }
          if ((smallMaximum as number) != 255) { return 5; }
          if ((wideMaximum as number) != 4294967295) { return 6; }
          if ((255.0 as u8) != 255) { return 7; }
          if ((4294967295.0 as u32) != 4294967295) { return 8; }
          if ((2147483647.0 as i32) != 2147483647) { return 9; }
          if ((-2147483648.0 as i32) != -2147483648) { return 10; }
          std.print(sum);
          return 0;
        }
    "#,
        &[],
    );
    success(&output);
    let result = Command::new(workspace.0.join("program")).output().unwrap();
    success(&result);
    assert_eq!(result.stdout, b"44");

    let output = workspace.compile(
        r#"
        fn main() {
          const exact: usize = 9007199254740992;
          const converted = (exact + 1) as number;
        }
    "#,
        &[],
    );
    success(&output);
    let result = Command::new(workspace.0.join("program")).output().unwrap();
    assert!(!result.status.success());
    assert!(String::from_utf8_lossy(&result.stderr).contains("conversion out of range"));
}

#[test]
fn checks_deeply_shared_record_types_without_expanding_them() {
    let workspace = Workspace::new();
    let mut source = String::from("type Value0 = { value: u32; };\n");
    for level in 1..=28 {
        source.push_str(&format!(
            "type Value{level} = {{ left: Value{}; right: Value{}; }};\n",
            level - 1,
            level - 1
        ));
    }
    source.push_str("fn main(): i32 { return 0; }");
    fs::write(workspace.0.join("main.xts"), source).unwrap();
    let output = Command::new(env!("CARGO_BIN_EXE_xtsc"))
        .arg(workspace.0.join("main.xts"))
        .arg("--check")
        .output()
        .unwrap();
    success(&output);
}

#[test]
fn compiles_discriminated_unions_across_source_modules() {
    let workspace = Workspace::new();
    fs::write(
        workspace.0.join("unions.xts"),
        r#"
        export type Value =
          | { tag: "int"; first: u32; second: u32; }
          | { tag: "文本"; text: string; }
          | { tag: "none"; };
        export type Boxed = { value: Value; };
        export type Flag = { kind: "on"; } | { kind: "off"; };
        export fn wrap(value: Value): Boxed { return { value: value }; }
        export fn off(): Flag { return { kind: "off" }; }
        "#,
    )
    .unwrap();
    let output = workspace.compile(
        r#"
        import * as std from "std";
        import { Boxed, Value, Flag, wrap, off } from "./unions.xts";
        fn next(counter: Ptr<u32>): u32 {
          unsafe(() => { let value = ptrRead(counter); ptrWrite(counter, value + 1); return value; });
        }
        fn print(value: Value): void {
          if ("none" === value.tag || (value.tag !== "int" && value.text.length == 0)) { return; }
          if (!(value.tag === "int")) { std.print(value.text); return; }
          std.print(value.first);
          std.print(value.second);
        }
        fn main(): i32 {
          let counter: u32 = 1;
          let boxed: Boxed = wrap({ tag: "none" });
          unsafe(() => { boxed.value = { second: next(addressOf(counter)), tag: "int", first: next(addressOf(counter)) }; });
          const saved = boxed.value;
          boxed = wrap({ tag: "文本", text: "ok" });
          print(saved);
          print(boxed.value);
          print({ tag: "none" });
          const flag: Flag = off();
          std.print(flag.kind);
          std.print(boxed.value.tag);
          return 0;
        }
        "#,
        &[],
    );
    success(&output);
    let result = Command::new(workspace.0.join("program")).output().unwrap();
    success(&result);
    assert_eq!(result.stdout, "21okoff文本".as_bytes());
    assert!(!workspace.0.join("program.h").exists());

    let declarations = Command::new(env!("CARGO_BIN_EXE_xtsc"))
        .arg(workspace.0.join("unions.xts"))
        .arg("--emit=decl")
        .output()
        .unwrap();
    assert!(!declarations.status.success());
    assert!(String::from_utf8_lossy(&declarations.stderr).contains("cannot cross the native ABI"));
}

#[test]
fn compiles_boolean_discriminants_with_braced_conditions_and_switch() {
    let workspace = Workspace::new();
    fs::write(
        workspace.0.join("results.xts"),
        r#"
        export type Result = { readonly ok: false; code: u32; }
            | { readonly ok: true; value: u32; };
        export fn succeed(): Result { return { ok: true, value: 42 }; }
        export fn fail(): Result { return { ok: false, code: 7 }; }
        "#,
    )
    .unwrap();
    let source = r#"
        import { Result, succeed, fail } from "./results.xts";

        fn recover(r: Result): u32 {
          if !r.ok { return r.code; }
          return r.value;
        }

        fn inspect(r: Result): u32 {
          if (r).ok && r.value > 0 { return r.value; }
          else if (r.ok) == false && r.code > 0 { return r.code; }
          return 0;
        }

        fn matchResult(r: Result): u32 {
          switch (r.ok) {
            case true: { return r.value; }
            case (false): { return r.code; }
          }
        }

        fn main(): i32 {
          const success = succeed();
          const failure = fail();
          const flag = success.ok;
          if !flag || failure.ok { return 1; }
          if (recover(success) != 42 || recover(failure) != 7) return 2;
          if (true != success.ok) || !failure.ok && failure.code != 7 { return 3; }
          if inspect(success) != 42 || inspect(failure) != 7 { return 4; }
          if matchResult(success) != 42 || matchResult(failure) != 7 { return 5; }
          let value: u32 = 0;
          if (flag) (value) = 20;
          if (flag) -1;
          if (flag) [value];
          if (flag) (recover)(success);
          if value != 20 { return 6; }
          return 0;
        }
    "#;
    success(&workspace.compile(source, &[]));
    success(&Command::new(workspace.0.join("program")).output().unwrap());

    let generated = workspace.0.join("tag.c");
    success(
        &workspace
            .command(source)
            .args(["--emit=c", "--no-cache", "-o"])
            .arg(&generated)
            .output()
            .unwrap(),
    );
    let generated = fs::read_to_string(generated).unwrap();
    assert!(generated.contains("uint32_t tag;"));
    assert!(!generated.contains("xts_union_tags"));
}

#[test]
fn rejects_invalid_boolean_discriminants_and_unbraced_if() {
    let workspace = Workspace::new();
    let union = "type R = { readonly ok: true; value: u32; } | { readonly ok: false; code: u32; };";
    for (source, message) in [
        (
            "type Mixed = { tag: true; } | { tag: \"false\"; };",
            "same discriminant type",
        ),
        (
            "type Duplicate = { ok: true; value: u8; } | { ok: true; code: u8; };",
            "duplicate union tag",
        ),
        (
            "type Single = { ok: false; };",
            "boolean-literal fields are only supported as union discriminants",
        ),
        (
            "fn f(v: boolean): R { return { ok: v, value: 42 }; }",
            "requires a boolean literal",
        ),
        (
            "fn f(): R { return { ok: \"true\", value: 42 }; }",
            "requires a boolean literal",
        ),
        (
            "fn f(): u32 { let r: R = { ok: true, value: 1 }; if r.ok { return r.value; } return 0; }",
            "requires narrowing an immutable",
        ),
        (
            "fn f(): void { let r: R = { ok: false, code: 7 }; r.ok = true; }",
            "readonly field cannot be modified",
        ),
        (
            "fn f(r: R): u32 { switch (r.ok) { case \"true\": { return 42; } default: { return 0; } } }",
            "switch case labels must be boolean literals",
        ),
        (
            "fn f(r: R): u32 { if r.ok return r.value; return 0; }",
            "an unparenthesized if condition requires a block",
        ),
    ] {
        let source = format!("{union}\n{source}");
        let output = workspace.command(&source).arg("--check").output().unwrap();
        let error = String::from_utf8_lossy(&output.stderr);
        assert!(
            !output.status.success() && error.contains(message),
            "{source}: {error}"
        );
    }
}

#[test]
fn rejects_invalid_union_declarations_and_unproven_payload_access() {
    let workspace = Workspace::new();
    let union = r#"type U = { kind: "a"; value: u32; } | { kind: "b"; };"#;
    for (source, message) in [
        (
            r#"type U = { value: u32; } | { kind: "b"; };"#,
            "requires a string-literal discriminant",
        ),
        (
            r#"type U = { kind: "a"; } | { tag: "b"; };"#,
            "same discriminant field",
        ),
        (
            r#"type U = { kind: "a"; } | { kind: "a"; };"#,
            "duplicate union tag",
        ),
        (
            r#"type U = { kind: "a"; value: U; } | { kind: "b"; };"#,
            "recursive union layouts",
        ),
        (
            r#"type U = { kind: "a"; extra: "b"; } | { kind: "b"; };"#,
            "only one discriminant",
        ),
        (
            r#"type U = { kind: "a"; kind: string; } | { kind: "b"; };"#,
            "duplicate field",
        ),
    ] {
        let output = workspace.command(source).arg("--check").output().unwrap();
        let error = String::from_utf8_lossy(&output.stderr);
        assert!(
            !output.status.success() && error.contains(message),
            "{source}: {error}"
        );
    }
    for (source, message) in [
        (
            r#"fn f(x: U): u32 { return x.value; }"#,
            "requires narrowing",
        ),
        (
            r#"fn f(x: U): u32 { if (x.kind == "b") { return x.value; } return 0; }"#,
            "has no field",
        ),
        (
            r#"fn f(): void { let x: U = { kind: "a", value: 3 }; if (x.kind == "a") { const n = x.value; } }"#,
            "immutable",
        ),
        (
            r#"fn f(): void { let x: U = { kind: "b" }; x.kind = "a"; }"#,
            "replace the entire union",
        ),
        (
            r#"fn f(x: U): void { if (x.kind == "a") {} const n = x.value; }"#,
            "requires narrowing",
        ),
        (
            r#"fn f(x: U): void { if (x.kind == "a") { const x: U = { kind: "b" }; const n = x.value; } }"#,
            "requires narrowing",
        ),
        (
            r#"fn f(x: U): void { if (x.kind == "c") {} }"#,
            "unknown union tag",
        ),
        (r#"fn f(): U { return { kind: "a" }; }"#, "missing field"),
        (
            r#"fn f(): U { return { kind: "b", value: 1 }; }"#,
            "unknown field",
        ),
        (
            r#"fn f(kind: string): U { return { kind: kind, value: 1 }; }"#,
            "requires a string literal",
        ),
        (
            r#"declare fn f(x: Ptr<U>): void;"#,
            "not supported at the C ABI boundary",
        ),
    ] {
        let output = workspace
            .command(&format!("{union}\n{source}"))
            .arg("--check")
            .output()
            .unwrap();
        let error = String::from_utf8_lossy(&output.stderr);
        assert!(
            !output.status.success() && error.contains(message),
            "{source}: {error}"
        );
    }
}

#[test]
fn runs_the_xts_expression_parser() {
    let workspace = Workspace::new();
    let parser = workspace.0.join("parser");
    success(
        &Command::new(env!("CARGO_BIN_EXE_xtsc"))
            .arg(concat!(env!("CARGO_MANIFEST_DIR"), "/compiler/parser.xts"))
            .args(["--release", "--no-cache", "-o"])
            .arg(&parser)
            .output()
            .unwrap(),
    );
    let input = workspace.0.join("expression.xts");
    fs::write(&input, "1 + -(x * 3);\n").unwrap();
    let result = Command::new(&parser).arg(&input).output().unwrap();
    success(&result);
    let json = String::from_utf8(result.stdout).unwrap();
    assert!(json.contains(r#""success":true,"root":6"#), "{json}");
    assert!(
        json.contains(r#""operator":"*","left":1,"right":2"#),
        "{json}"
    );
    assert!(
        json.contains(r#""kind":"identifier","start":6,"end":7,"line":1,"column":7,"name":"x""#),
        "{json}"
    );
    assert!(
        json.contains(r#""operator":"+","left":0,"right":5"#),
        "{json}"
    );

    for (source, message) in [
        ("(1 + 2", "expected closing parenthesis"),
        ("1 2", "expected end of expression"),
        ("1 +", "expected an expression"),
        ("#", "unexpected character"),
    ] {
        fs::write(&input, source).unwrap();
        let result = Command::new(&parser).arg(&input).output().unwrap();
        assert_eq!(result.status.code(), Some(1));
        let json = String::from_utf8(result.stdout).unwrap();
        assert!(json.contains(message), "{source}: {json}");
    }
}
