#!/usr/bin/env python3
"""Compare the bootstrap-built XTS type checker against the Rust reference."""
import argparse
import copy
import hashlib
import json
import shutil
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

from bootstrap import ROOT
from self_host import WINDOWS, source_manifest
from verify_parser import build_tool


EXE = ".exe" if WINDOWS else ""
DEFAULT_COMPILER = ROOT / ("target/release/xtsc" + EXE)
STD_PATH = (ROOT / "stdlib/std.xts").resolve()

CHECKER_SUCCESS_FIELDS = {"version", "success", "diagnostics", "hints", "calls"}
CHECKER_ERROR_FIELDS = {"version", "success", "diagnostics", "hints"}
REFERENCE_FIELDS = {"version", "success", "diagnostics", "hints"}
HINT_FIELDS = {"path", "line", "column", "label"}
CALL_FIELDS = {
    "path", "start", "end", "line", "column",
    "targetPath", "targetLine", "targetColumn", "returnType",
}
REFERENCE_DIAGNOSTIC_FIELDS = {"path", "line", "column", "endLine", "endColumn", "message", "code"}
REFERENCE_DIAGNOSTIC_REQUIRED_FIELDS = {"path", "line", "column", "endLine", "endColumn", "message"}
CHECKER_DIAGNOSTIC_FIELDS = REFERENCE_DIAGNOSTIC_FIELDS | {
    "code", "start", "end", "name", "expected", "actual", "argument",
}
CHECKER_DIAGNOSTIC_REQUIRED_FIELDS = {
    "path", "code", "start", "end", "line", "column", "endLine", "endColumn", "message",
}


def compiler_identity(path, digest):
    return f"{path} (sha256={digest})"


def snapshot_compiler(source, directory, name):
    snapshot = directory / (name + EXE)
    shutil.copy2(source, snapshot)
    digest = hashlib.sha256(snapshot.read_bytes()).hexdigest()
    return snapshot, digest


def run_command(command):
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=20)


def parse_json(label, result):
    assert not result.stderr, (label, result.stderr, result.stdout[:1000])
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise AssertionError((label, error, result.stdout[:1000])) from error
    assert isinstance(payload, dict), (label, payload)
    return payload


def validate_payload(payload, status, source):
    if source == "reference":
        expected_fields = REFERENCE_FIELDS
    elif status == 0:
        expected_fields = CHECKER_SUCCESS_FIELDS
    else:
        expected_fields = CHECKER_ERROR_FIELDS
    assert set(payload) == expected_fields, (source, payload.keys(), expected_fields)
    assert type(payload["version"]) is int and payload["version"] == 1, payload
    assert type(payload["success"]) is bool and payload["success"] == (status == 0), payload
    assert isinstance(payload["diagnostics"], list), payload
    assert isinstance(payload["hints"], list), payload

    for hint in payload["hints"]:
        assert set(hint) == HINT_FIELDS, (source, hint)
        assert type(hint["line"]) is int and type(hint["column"]) is int, hint
        assert isinstance(hint["path"], str) and isinstance(hint["label"], str), hint

    if source == "checker":
        assert ("calls" in payload) == (status == 0), payload
        for call in payload.get("calls", []):
            assert set(call) == CALL_FIELDS, call
            for field in ("start", "end", "line", "column", "targetLine", "targetColumn"):
                assert type(call[field]) is int, (field, call)
            for field in ("path", "targetPath", "returnType"):
                assert isinstance(call[field], str), (field, call)

    for diagnostic in payload["diagnostics"]:
        allowed = CHECKER_DIAGNOSTIC_FIELDS if source == "checker" else REFERENCE_DIAGNOSTIC_FIELDS
        assert set(diagnostic) <= allowed, (source, diagnostic)
        required = (
            CHECKER_DIAGNOSTIC_REQUIRED_FIELDS if source == "checker"
            else REFERENCE_DIAGNOSTIC_REQUIRED_FIELDS
        )
        assert required <= set(diagnostic), (source, diagnostic)
        position_fields = ("line", "column", "endLine", "endColumn")
        if source == "checker":
            position_fields += ("start", "end")
        for field in position_fields:
            assert type(diagnostic[field]) is int, (field, diagnostic)
        for field in ("path", "message"):
            assert isinstance(diagnostic[field], str) and diagnostic[field], (field, diagnostic)
        if "code" in diagnostic:
            assert isinstance(diagnostic["code"], str) and diagnostic["code"], diagnostic
        if source == "checker":
            assert isinstance(diagnostic["code"], str) and diagnostic["code"], diagnostic
            if "argument" in diagnostic:
                assert type(diagnostic["argument"]) is int, diagnostic
            for field in ("expected", "actual"):
                if field in diagnostic:
                    assert isinstance(diagnostic[field], str), diagnostic


def normalize_path(value):
    if value == "std:std.xts":
        return value
    # Rust canonicalizes Windows paths with the extended-length prefix.
    # Compare the same drive or UNC location against the Win32 spelling.
    if WINDOWS and value.startswith("\\\\?\\"):
        if value.startswith("\\\\?\\UNC\\"):
            value = "\\\\" + value[8:]
        elif len(value) >= 7 and value[5:7] == ":\\":
            value = value[4:]
    try:
        if Path(value).resolve() == STD_PATH:
            return "std:std.xts"
    except OSError:
        pass
    return value


def normalize_payload(payload):
    # Compiler-sized payloads repeat the same paths for thousands of calls.
    normalize = lru_cache(maxsize=None)(normalize_path)
    normalized = copy.deepcopy(payload)
    for diagnostic in normalized["diagnostics"]:
        diagnostic["path"] = normalize(diagnostic["path"])
    for hint in normalized["hints"]:
        hint["path"] = normalize(hint["path"])
    for call in normalized.get("calls", []):
        call["path"] = normalize(call["path"])
        call["targetPath"] = normalize(call["targetPath"])
    return normalized


def byte_position(source, offset):
    prefix = source[:offset].decode("utf-8")
    line = prefix.count("\n") + 1
    column = len(prefix[prefix.rfind("\n") + 1:]) + 1
    return line, column


def constructor_initialization_cases(directory):
    def make_class(name, fields, statements):
        return (f"class {name} {{\n" + "\n".join(fields) + "\nconstructor() {\n"
                + "\n".join(statements) + "\n}\n}\n")

    # Exercise empty, partial and full storage units in one project. Defaults
    # read earlier defaults; other fields are initialized in reverse order.
    sizes = (0, 1, 7, 8, 31, 32, 33, 63, 64, 65)
    valid = []
    for size in sizes:
        fields = []
        body = []
        for i in range(size):
            if i % 8 == 0:
                fields.append(f"readonly f{i}: u32 = 1;")
            elif i % 8 == 1:
                fields.append(f"f{i}: u32 = this.f{i - 1};")
            else:
                fields.append(f"f{i}: u32;")
                body.append(f"this.f{i} = this.f0;")
        if len(body) > 1:
            body.append(body[-1])  # A repeated mutable write still initializes one field.
        valid.append(make_class(f"Size{size}", fields, list(reversed(body)) + ["return;"]))

    fields = [f"f{i}: u32;" for i in range(65)]
    assignments = [f"this.f{i} = {i};" for i in range(65)]
    # A completed class populates the same field ordinals that the next
    # class must still treat as uninitialized, both locally and on import.
    previous = make_class("Prior", fields, assignments)
    following = make_class("Next", fields, ["this.f0 = this.f64;"] + assignments[1:])
    (directory / "next.xts").write_bytes(("export " + following).encode())
    return [
        ("".join(valid), None),
        (make_class("MissingLast", fields, assignments[:-1] + [assignments[0]]), "uninitialized_class_field"),
        (make_class("ReadBeforeWrite", fields, assignments[:32] + ["this.f32 = this.f64;"]
                    + assignments[33:]), "uninitialized_class_field"),
        (make_class("ForwardDefault", ["f0: u32 = this.f64;"] + fields[1:-1] + ["f64: u32 = 1;"],
                    assignments[1:-1]), "uninitialized_class_field"),
        (make_class("DuplicateReadonly", fields[:-1] + ["readonly f64: u32;"],
                    [assignments[-1], assignments[-1]] + assignments[:-1]), "readonly_field_assignment"),
        (previous + following, "uninitialized_class_field"),
        ('import { Next } from "./next";\n' + previous, "uninitialized_class_field"),
    ]


def verify_class_types(checker, reference_checker, directory):
    # Compile the same XTS checker with each bootstrap and verify its class contract.
    counter = """class Counter {
  value: number;
  constructor(start: number) { this.value = start; }
  read(): number { return this.value; }
}
"""
    point = "type Point = { x: i32; readonly y: u32; }; "
    actor = point + "class C { readonly position: Point; constructor(p: Point) { this.position = p; } } "
    mutable_actor = point + "class C { position: Point; constructor(p: Point) { this.position = p; } } "
    # Each record contains exactly one child, so the physical layout stays
    # small even beyond the general pointer inspection depth limit.
    deep = "type Layer0 = { leaf: u32; };\n" + "".join(
        f"type Layer{i} = {{ value: Layer{i - 1}; }};\n" for i in range(1, 145)
    )
    deep_class = ("class Holder { payload: Layer144; constructor(p: Layer144) { this.payload = p; } }\n"
                  "fn build(p: Layer144): Holder { return new Holder(p); }")
    cases = [
        (counter + "fn f(): Counter { const a = new Counter(2); a.value = 3; return a; }", None),
        ("class C { readonly a: u8 = 1; b: u8 = this.a; } fn f(): C { return new C(); }", None),
        ("class C { a: number; b: number; constructor() { this.a = 3; this.b = this.a; } }", None),
        ('class C { readonly name: string; constructor(s: string) { this.name = s; }'
         ' get(): string { return this.name; } }', None),
        ('class C { name: string; constructor() {} }', "uninitialized_class_field"),
        ('class C { readonly name: string = "a"; change(): void { this.name = "b"; } }',
         "readonly_field_assignment"),
        ('class C { name: string = ""; change(): void { this.name = 42; } }', "type_mismatch"),
        (actor + "fn move(c: C): void { c.position.x++; }", None),
        (actor + "fn replace(c: C, p: Point): void { c.position = p; }", "readonly_field_assignment"),
        (actor + "fn move(c: C): void { c.position.y++; }", "readonly_field_assignment"),
        (mutable_actor + "fn ptr(c: C): void { unsafe(() => { addressOf(c.position); }); }", "invalid_address_target"),
        (mutable_actor + "fn ptr(c: C): void { unsafe(() => { addressOf(c.position.x); }); }", "invalid_address_target"),
        (point + "class C { position: Point; }", "uninitialized_class_field"),
        (point + "class C { position: Point; constructor() { this.position.x = 2; } }", "constructor_initialization"),
        (point + "class C { position: Point; constructor() { this.position = this.position; } }", "uninitialized_class_field"),
        ('type Text = { value: string; }; type Box = { text: Text; }; class C { box: Box; }', "invalid_class_field"),
        ("type Raw = { p: Ptr<u8>; }; class C { raw: Raw; }", "invalid_class_field"),
        ('type U = { kind: "x"; } | { kind: "y"; }; type Box = { choice: U; }; class C { box: Box; }', "invalid_class_field"),
        (point + "type B = { x: boolean; }; class C { p: Point; constructor(b: B) { this.p = b; } }", "type_mismatch"),
        (deep + deep_class, None),
        (deep.replace("leaf: u32", "leaf: Ptr<u8>") + deep_class, "invalid_class_field"),
        ("class C { a: number; }", "uninitialized_class_field"),
        ("class C { a: number = this.b; b: number = 1; }", "uninitialized_class_field"),
        ("class C { a: number; constructor() { this.a = this.a; } }", "uninitialized_class_field"),
        ("class C { a: number; constructor() { this.a = leak(this); } }"
         "fn leak(c: C): number { return c.a; }", "invalid_this"),
        ("class C { a: number; constructor() { return; this.a = 1; } }", "constructor_initialization"),
        ("class C { a: number; constructor() { if (true) { this.a = 1; } } }", "constructor_initialization"),
        ("class C { readonly a: number = 1; f(): void { this.a = 2; } }", "readonly_field_assignment"),
        ("class C { a: number = 1; a(): void {} }", "method_field_conflict"),
        ("class C { f(): void {} f(n: number): void {} }", "duplicate_class_method"),
        ("class C { a: C; }", "invalid_class_field"),
        (counter + "fn f(a: Ptr<Ptr<Counter>>): void {}", "invalid_class_pointer"),
        (counter + "fn f(c: Counter): void { unsafe(() => { addressOf(c.value); }); }", "invalid_address_target"),
        (counter + "fn f(): Counter { return { value: 1 }; }", "invalid_record_literal"),
        (counter + "interface HasValue { value: number; }"
         "fn project(c: Counter): HasValue { return c; }", "type_mismatch"),
        (counter + "declare fn make(): Counter;", "unsupported_class_abi"),
        (counter + "declare fn take(c: Counter): void;", "unsupported_class_abi"),
        (counter + "fn f(): Counter { return new Counter(true); }", "argument_type"),
        (counter + "fn f(): Counter { return new Counter(); }", "argument_count"),
    ]
    cases.extend(constructor_initialization_cases(directory))
    return verify_native_cases(checker, reference_checker, directory, "class", cases)


def verify_nullable_types(checker, reference_checker, directory):
    optional = "fn read(v?: i32): i32 { if (v == null) { return -1; } return v; }"
    call = "fn g(): i32 { return "
    point = "type Point = { x: i32; }; "
    cases = [
        (optional + call + "read() + read(null) + read(0); }", None),
        (optional + call + 'read("wrong"); }', "argument_type"),
        (optional + call + "read(0, 1); }", "argument_count"),
        ("fn f(x: i32 | null): i32 { return x; }", "type_mismatch"),
        ("fn f(x?: i32): i32 { if (null != x) { return x; } return 0; }", None),
        ("fn f(x?: i32): boolean { return x == null || x >= 0; }", None),
        ("fn f(x?: string): boolean { return x != null && x.length > 0; }", None),
        ("fn f(x: i32 | null): void {} fn g(): void { f(); }", "argument_count"),
        ("fn f(x: i32 | null): void {} fn g(): void { f(null); }", None),
        ("fn f(): string { const n = null; return n; }", "type_mismatch"),
        ("fn f(): string | null { const n = null; return n; }", None),
        ("fn f(x?: string): i32 { if(x == null) { return 0; } return x.length as i32; }", None),
        ("fn f(x?: i32, y?: string): void {} fn g(): void { f(0); }", None),
        (point + "fn f(p?: Point): i32 { if (p != null) { return p.x; } return 0; }", None),
        (point + "fn f(p?: Point): i32 { return p.x; }", "invalid_member"),
        (point + "fn f(): Point | null {return {x: 1};}", None),
        ("class C { a: string | null = null; f(v?: string): void { this.a = v; } }", None),
        ("type R = { x: R | null; };", "recursive_layout"),
        ("type R = { x: i32 | null; }; type B = { r: R; }; declare fn bad(b: B): void;", "unsupported_nullable_abi"),
        ("declare fn bad(x?: string): void;", "unsupported_nullable_abi"),
        ("fn f(x?: Slice<i32>): void {}", "invalid_nullable_type"),
        ("fn f(x: Ptr<u8> | null): void {}", "invalid_nullable_type"),
        ("fn f(x?: void): void {}", "invalid_nullable_type"),
        ("fn f(x?: i32): i32 { return 1; } fn f(x?: string): i32 { return 2; }" + call + "f(null); }", "ambiguous_overload"),
        ("fn f(): i32 {return 1;} fn f(x?: i32): string {return \"a\";}" + call + "f(); }", None),
        ("fn f(x:i32): i32 {return 1;} fn f(x?: i32): string {return \"a\";}"
         + "fn g(x: i32): i32 {return f(x);}", None),
    ]
    return verify_native_cases(checker, reference_checker, directory, "nullable", cases)


def verify_native_cases(checker, reference_checker, directory, feature, cases):
    for i, (source, expected) in enumerate(cases):
        path = directory / f"{feature}-type-{i}.xts"
        path.write_bytes(source.encode())
        checked = []
        for compiler in dict.fromkeys((checker, reference_checker)):
            result = run_command([compiler, path])
            assert result.returncode == int(expected is not None), (source, result)
            payload = parse_json(str(compiler), result)
            validate_payload(payload, result.returncode, "checker")
            errors = [d["code"] for d in payload["diagnostics"]]
            assert errors == ([] if expected is None else [expected]), (source, errors, expected)
            checked.append(payload)
        assert checked[0] == checked[-1], (source, checked)
    return len(cases)


def verify(checker, reference_checker, reference, directory, compiler_sources):
    count = 0

    def write(filename, source):
        path = directory / filename
        path.write_bytes(source.encode())
        return path.resolve()

    def check(path, status):
        nonlocal count
        commands = {
            "bootstrapChecker": [checker, path],
            "referenceChecker": [reference_checker, path],
            "rustReference": [reference, "--check", "--json", path],
        }
        results = {label: run_command(command) for label, command in commands.items()}
        mismatches = {
            label: (result.returncode, result.stderr, result.stdout[:1000])
            for label, result in results.items()
            if result.returncode != status
        }
        assert not mismatches, (path, status, mismatches)
        checked = parse_json("bootstrapChecker", results["bootstrapChecker"])
        peer = parse_json("referenceChecker", results["referenceChecker"])
        baseline = parse_json("rustReference", results["rustReference"])
        validate_payload(checked, status, "checker")
        validate_payload(peer, status, "checker")
        validate_payload(baseline, status, "reference")
        checked = normalize_payload(checked)
        peer = normalize_payload(peer)
        baseline = normalize_payload(baseline)
        assert checked == peer, (path, checked, peer)
        assert checked["hints"] == baseline["hints"], (path, checked["hints"], baseline["hints"])
        if status == 0:
            assert checked["diagnostics"] == [] and baseline["diagnostics"] == [], checked
        else:
            assert len(checked["diagnostics"]) == 1 and "calls" not in checked and checked["hints"] == [], checked
            assert baseline["diagnostics"], (path, baseline)
            diagnostic = checked["diagnostics"][0]
            source = path.read_bytes()
            assert diagnostic["path"] == str(path), (path, diagnostic)
            assert 0 <= diagnostic["start"] <= diagnostic["end"] <= len(source), (path, diagnostic)
            line, column = byte_position(source, diagnostic["start"])
            end_line, end_column = byte_position(source, diagnostic["end"])
            if (end_line, end_column) == (line, column):
                end_column += 1
            assert (
                diagnostic["line"], diagnostic["column"],
                diagnostic["endLine"], diagnostic["endColumn"],
            ) == (line, column, end_line, end_column), (path, diagnostic)
        count += 1
        return checked, baseline

    inference, _ = check(ROOT / "examples/inference.xts", 0)
    inference_path = (ROOT / "examples/inference.xts").resolve()
    inference["hints"] = [
        hint for hint in inference["hints"] if Path(hint["path"]) == inference_path
    ]
    assert [hint["label"] for hint in inference["hints"]] == [": boolean", ": string", ": Array<number, 3>", ": number", ": u32"]
    inference_calls = [call for call in inference["calls"] if Path(call["path"]) == inference_path]
    assert len(inference_calls) == 5 and inference_calls[0]["returnType"] == "u32"

    library = write("library.xts", '''export type Point = { x: u32; };
export type Size = { width: u32; };
export fn pick(value: number): number { return value; }
export fn pick(value: u32): u32 { return value; }
export fn pick(value: string, count: u32): string { return value + count; }
export fn pick(value: Point): boolean { return value.x > 0; }
export fn pick(value: Size): u8 { return 1; }
fn pick(value: boolean): string { return "private"; }
export fn count(values: Slice<u32>): usize { return values.length; }
export fn count(values: Slice<i32>): i32 { return 0; }
''')
    source = '''// 中文
import { Point, pick } from "./library";
import * as api from "./library.xts";
fn byteWidth(value: u8): u8 { return 8; }
fn byteWidth(value: u32): u32 { return 32; }
fn single(value: u32): u32 { return value; }
fn pair(first: number, second: u32): string { return "better"; }
fn pair(first: u32, second: u32): boolean { return false; }
fn main(): i32 {
  const exact: u32 = 7;
  const plain = pick(7);
  const fixed = api.pick(exact);
  const mixed = pick("prefix", 3);
  const record = pick(({ x: single(4) }));
  const alternate = api.pick({ width: 2 });
  const throughRange = byteWidth(256);
  const throughContext = single(11 + (1 as u32));
  const dominant = pair(1, 2);
  const values: Array<u32, 2> = [1, 2];
  const borrowed = api.count(values);
  const length = values.length;
  let value = values[0];
  {
    const value = "inner";
    const description = value.toString();
  }
  for (let i: usize = 0; i < length; i++) { value = value + values[i]; }
  let point: Point = { x: 3 };
  point.x = value;
  const copied = point;
  const member = copied.x;
  return 0;
}
'''
    entry = write("positive.xts", source)
    checked, _ = check(entry, 0)
    calls = {source.encode()[call["start"]:call["end"]].decode(): call for call in checked["calls"] if Path(call["path"]) == entry.resolve()}
    expected = {
        "pick(7)": (library, 3, "number"), "api.pick(exact)": (library, 4, "u32"),
        'pick("prefix", 3)': (library, 5, "string"), "pick(({ x: single(4) }))": (library, 6, "boolean"),
        "api.pick({ width: 2 })": (library, 7, "u8"), "byteWidth(256)": (entry, 5, "u32"),
        "single(4)": (entry, 6, "u32"), "single(11 + (1 as u32))": (entry, 6, "u32"),
        "pair(1, 2)": (entry, 7, "string"), "api.count(values)": (library, 9, "usize"),
    }
    assert len([call for call in checked["calls"] if Path(call["path"]) == entry.resolve()]) == len(expected)
    assert {text: (Path(call["targetPath"]), call["targetLine"], call["returnType"]) for text, call in calls.items()} == expected, calls

    safety = write("safety.xts", '''declare fn abs(value: number): number from "fabs";
fn abs(value: u32): u32 { return value; }
fn checks(): void {
  const safe = abs(1 as u32);
  unsafe(() => { const native = abs(-1); });
}
''')
    checked, _ = check(safety, 0)
    assert [call["targetLine"] for call in checked["calls"]] == [2, 1]

    bitwise = write("bitwise.xts", '''fn calculate(left: u32, right: u32, amount: u32, width: usize): u32 {
  const union = left | right;
  const xor = left ^ right;
  const intersection = left & right;
  const inverse = ~left;
  const shifted = left << amount;
  const typed: u8 = (1 as u8) << (4 as u8);
  const masked = width & (64 as usize);
  const literalLeft = 3 << amount;
  const literalRight = left & 3;
  const zeroLeft = left << 0;
  const zeroRight = left >> 0;
  return union + xor + intersection + inverse + shifted + (typed as u32) + (masked as u32);
}
''')
    checked, _ = check(bitwise, 0)
    assert [hint["label"] for hint in checked["hints"]] == [
        ": u32", ": u32", ": u32", ": u32", ": u32", ": usize",
        ": u32", ": u32", ": u32", ": u32",
    ]

    inherited = write("signed.xts", '''fn pick(x: i32): i32 { return x; }
fn pick(x: u8): u8 { return x; }
fn f() { const signed = pick((-2147483648)); }
''')
    signed, _ = check(inherited, 0)
    assert signed["hints"][0]["label"] == ": i32" and signed["calls"][0]["targetLine"] == 1

    cases = [
        ('fn f(x: u32) {} fn run() { f(); }', "argument_count", "f()", "expects 1 arguments"),
        ('fn f(x: boolean, y: u32) {} fn run() { f(true, "bad"); }', "argument_type", '"bad"', "argument 2"),
        ('fn f(x: u32) {} fn run() { const x = 1; f(x); }', "argument_type", "x", "expects `u32`"),
        ('fn f(x: u8) {} fn run() { f(256); }', "argument_type", "256", "expects `u8`"),
        ('fn f(x: usize) {} fn run() { f(18446744073709551616); }', "argument_type", "18446744073709551616", "expects `usize`"),
        ('fn f(x: u32) {} fn run() { f(1e999); }', "argument_type", "1e999", "expects `u32`"),
        ('fn f(x: u8) {} fn f(x: u32) {} fn run() { f(1); }', "ambiguous_overload", "f(1)", "ambiguous call"),
        ('fn f(x: u32, y: u32, z: number) {} fn f(x: number, y: number, z: u32) {} fn run() { f(1, 2, 3); }',
         "ambiguous_overload", "f(1, 2, 3)", "ambiguous call"),
        ('type A = { value: u32; }; type B = { value: u32; }; fn f(x: A) {} fn f(x: B) {} fn run() { f({ value: 1 }); }',
         "ambiguous_overload", "f({ value: 1 })", "ambiguous call"),
        ('import { pick } from "./library"; fn run() { pick(true); }', "no_overload", "pick(true)", "no overload"),
        ('fn f(x: u8) {} fn f(x: u32) {} fn run() { f("a"); }', "no_overload", 'f("a")', "no overload"),
        ('fn f(x: u8) {} fn f(x: u32) {} fn run() { f(); }', "argument_count", "f()", "accepts 0 arguments"),
        ('declare fn f(x: number): number from "fabs"; fn f(x: u32): u32 { return 0; } fn run() { f(1); }',
         "unsafe_required", "f(1)", "requires an `unsafe"),
        ('type Handle = { data: Ptr<u8>; }; fn f(handle: Handle) {} fn run(handle: Handle) { f(handle); }',
         "unsafe_required", "f(handle)", "requires an `unsafe"),
        ('fn run() { let x; }', "invalid_local", "x", "needs a type annotation or initializer"),
        ('fn run() { const x: u32; }', "invalid_local", "x", "must be initialized"),
        ('fn run() { const x: u8 = 300; }', "type_mismatch", "300", "expected `u8`"),
        ('fn run() { const x = []; }', "invalid_array", "[]", "empty array literals"),
        ('fn f(values: Slice<u32>) {} fn run() { f([1, 2]); }', "invalid_array", "[1, 2]", "fixed `Array<T, N>` context"),
        ('fn run() { const x = [1, 2]; const bad = x[2]; }', "invalid_index", "x[2]", "outside array bounds"),
        ('fn run() { const x = 1; const x = 2; }', "duplicate_local", "x", "duplicate variable"),
        ('fn run() { { const x = 1; } const value = x; }', "unknown_value", "x", "unknown value"),
        ('fn f() {} fn run() { const f = 1; f(); }', "not_callable", "f", "is not callable"),
        ('type Item = { value: u8; }; fn run() { const Item = 1; Item(); }',
         "not_callable", "Item", "is not callable"),
        ('type Item = { value: u8; }; fn run(Item: u8) { Item(); }',
         "not_callable", "Item", "is not callable"),
        ('fn run(): u32 { const x = 1; }', "invalid_return", "{ const x = 1; }", "can reach the end"),
        ('fn run() { const value: number = 1; value & value; }', "invalid_operator", "value & value",
         "bitwise operator requires compatible integer operands"),
        ('fn run() { const value: number = 1; value << value; }', "invalid_operator", "value << value",
         "shift requires compatible integer operands"),
        ('fn run() { const value: number = 1; value >> value; }', "invalid_operator", "value >> value",
         "shift requires compatible integer operands"),
        ('fn run() { const left = true; const right = false; left | right; }', "invalid_operator",
         "left | right", "bitwise operator requires compatible integer operands"),
        ('fn run() { const byte: u8 = 1; const word: u32 = 1; byte & word; }', "invalid_operator",
         "byte & word", "bitwise operator requires compatible integer operands"),
        ('fn run() { const byte: u8 = 1; const word: u32 = 1; byte << word; }', "invalid_operator",
         "byte << word", "shift requires compatible integer operands"),
        ('fn run() { const value = ~true; }', "invalid_operator", "~true",
         "unary `~` requires an integer operand"),
        ('import * as time from "time"; fn run() { const date = time.DateTime(0); }',
         "type_not_callable", "DateTime", "is a type, not a function"),
    ]
    for program, code, span, message in cases:
        program = "// 中文\n" + program
        checked, baseline = check(write("negative.xts", program), 1)
        diagnostic, = checked["diagnostics"]
        start = program.rindex(span)
        assert diagnostic["code"] == code, (program, diagnostic)
        assert diagnostic["path"] == str((directory / "negative.xts").resolve()), diagnostic
        assert diagnostic["start"] == len(program[:start].encode()) and diagnostic["end"] == len(program[:start + len(span)].encode()), diagnostic
        assert any(message in item["message"] for item in baseline["diagnostics"]), (program, baseline)
        if span == '"bad"':
            assert (diagnostic["argument"], diagnostic["expected"], diagnostic["actual"]) == (2, "u32", "string"), diagnostic

    # Growing the intern tables must preserve all cached annotation IDs.
    many = write("many.xts", "\n".join(
        f"fn a{size}() {{ let array: Array<u32, {size}>; const view: Slice<u32> = array; const size = view.length; }}"
        for size in range(1, 100)
    ))
    checked, _ = check(many, 0)
    assert len(checked["hints"]) == 99 and all(hint["label"] == ": usize" for hint in checked["hints"])

    write("first.xts", "export type Item = { value: u8; }; export fn take(value: Item) {}")
    write("second.xts", "export type Item = { value: u8; }; export fn make(): Item { return { value: 1 }; }")
    different = write("different.xts", '''import * as first from "./first";
import * as second from "./second";
fn check() { first.take(second.make()); }
''')
    checked, _ = check(different, 1)
    diagnostic, = checked["diagnostics"]
    assert diagnostic["code"] == "argument_type" and diagnostic["argument"] == 1, diagnostic

    ambiguous = write("ambiguous-union.xts", '''type Value = { tag: "inline"; } | { tag: "empty"; };
type Record = { tag: string; };
fn f(value: Record): boolean { return true; }
fn f(value: Value): number { return 1; }
fn check() { const value = f({ tag: "inline" }); }
''')
    checked, _ = check(ambiguous, 1)
    assert checked["diagnostics"][0]["code"] == "ambiguous_overload"

    union = 'type U = { kind: "int"; value: u32; } | { kind: "文本"; text: string; } | { kind: ""; };'
    write("unions.xts", f'''export {union}
export fn make(): U {{ return {{value: 2, kind: "int"}}; }}
''')
    guards = write("guards.xts", '''import { U, make } from "./unions";
type Boxed = { item: U; };
fn choose(x: U): U { return x; }
fn choose(x: Boxed): u32 { return 1; }
fn test(x: U): u32 {
  const tag = x.kind;
  const copied = choose({ kind: ("文本"), text: "str" });
  if (("" === x.kind) || (x.kind !== "int" && x.text.length == 0)) { return 0; }
  if (!(x.kind === "int")) { const text = x.text; return 1; }
  const inferred = x.value;
  const boxed: Boxed = { item: make() };
  if (boxed.item.kind == "int") { return inferred; }
  return 0;
}
fn alternatives(x: U): u32 {
  if (x.kind == "int") {} else { return 0; }
  const result = x.value;
  return result;
}
fn loops(x: U): void {
  while (x.kind == "int" && x.value > 0) { const left = x.value; break; }
  for (; x.kind == "文本"; ) { const right = x.text; continue; }
  for (;;) {
    if (x.kind != "int") { break; }
    const afterBreak = x.value;
    if (x.kind != "int") { continue; }
    const afterContinue = x.value;
    break;
  }
}
fn replace() {
  let x: U = { kind: "" };
  x = { kind: "int", value: 10 };
  const copy = x;
  if (copy.kind == "int") { const afterCopy = copy.value; }
}
''')
    checked, _ = check(guards, 0)
    assert any(call["returnType"] == "U" and call["targetLine"] == 3 for call in checked["calls"]), checked

    # The checker uses variant handles and a growable refinement log, including beyond 64 variants.
    arms = [f'{{ kind: "skip{i}"; }}' for i in range(69)] + ['{ kind: "keep"; value: u32; }']
    excluded = " || ".join(f'x.kind == "skip{i}"' for i in range(69))
    wide = write("wide-union.xts", "type Wide = " + " | ".join(arms) + ";\n" +
                 f"fn f(x: Wide): u32 {{ if ({excluded}) {{ return 0; }} return x.value; }}")
    check(wide, 0)

    for source, code, message in [
        ('fn f(x: U) { const n = x.value; }', "union_narrowing", "requires narrowing"),
        ('fn f(x: U) { if (x.kind == "文本") { const n = x.value; } }', "invalid_union_field", "has no field"),
        ('fn f(x: U) { if (!(x.kind == "")) { const n = x.value; } }', "union_narrowing", "requires narrowing"),
        ('fn f(x: U) { if (x.kind == "int" && x.kind == "") { const n = x.value; } }', "union_narrowing", "requires narrowing"),
        ('fn f(x: U, flag: boolean) { if (x.kind == "int" || flag) { const n = x.value; } }', "union_narrowing", "requires narrowing"),
        ('fn f(x: U) { if (x.kind != "int" && x.value > 0) {} }', "union_narrowing", "requires narrowing"),
        ('fn f() { let x: U = { kind: "" }; if (x.kind == "int") { const n = x.value; } }', "union_narrowing", "immutable"),
        ('fn f(x: U) { if (x.kind == "int") {} const n = x.value; }', "union_narrowing", "requires narrowing"),
        ('fn f(x: U) { while (x.kind == "int") { break; } const n = x.value; }', "union_narrowing", "requires narrowing"),
        ('fn f(x: U) { { if (x.kind != "int") { return; } } const n = x.value; }', "union_narrowing", "requires narrowing"),
        ('fn f(x: U) { if (x.kind == "int") { const x: U = { kind: "" }; const n = x.value; } }', "union_narrowing", "requires narrowing"),
        ('type Box = { item: U; }; fn f(x: Box) { if (x.item.kind == "int") { const n = x.item.value; } }',
         "union_narrowing", "requires narrowing"),
        ('fn f(x: U) { if ("unknown" == x.kind) {} }', "unknown_union_tag", "unknown union tag"),
        ('fn f(): U { return { kind: "unknown" }; }', "unknown_union_tag", "unknown union tag"),
        ('fn f(): U { return { value: 1 }; }', "invalid_union_discriminant", "missing discriminant"),
        ('fn f(tag: string): U { return { kind: tag, value: 1 }; }', "invalid_union_discriminant", "requires a string literal"),
        ('fn f(): U { return { kind: "int" }; }', "invalid_record_literal", "missing field"),
        ('fn f(): U { return { kind: "", value: 1 }; }', "invalid_record_literal", "unknown field"),
        ('fn f() { let x: U = { kind: "" }; x.kind = "int"; }', "invalid_assignment", "replace the entire union"),
        ('type V = { value: u32; } | { tag: "a"; };', "invalid_union_declaration", "requires a string-literal discriminant"),
        ('type V = { kind: "a"; } | { tag: "b"; };', "invalid_union_declaration", "same discriminant"),
        ('type V = { ok: true; } | { ok: "false"; };', "invalid_union_declaration", "same discriminant type"),
        ('type V = { ok: false; } | { ok: false; x: u32; };', "invalid_union_declaration", "duplicate union tag"),
        ('''type V = { kind: ""; } | { kind: ''; };''', "invalid_union_declaration", "duplicate union tag"),
        ('type V = { kind: "a"; x: "extra"; } | { kind: "b"; };', "invalid_union_declaration", "only one discriminant"),
        ('type V = { kind: "a"; x: u32; x: number; } | { kind: "b"; };', "invalid_union_declaration", "duplicate field"),
        ('type V = { kind: "a"; x: Slice<u8>; } | { kind: "b"; };', "invalid_union_declaration", "fields require scalar"),
    ]:
        checked, baseline = check(write("invalid-union.xts", union + "\n" + source), 1)
        diagnostic, = checked["diagnostics"]
        assert diagnostic["code"] == code, (source, diagnostic)
        assert any(message in item["message"] for item in baseline["diagnostics"]), (source, baseline)

    intrinsics = write("intrinsics.xts", '''type Cell = { data: u32; };
type Wrapper = { cell: Cell; };
type Tagged = { tag: "on"; value: u32; } | { tag: "off"; };
fn exercise(input: Ptr<u8>, view: Slice<u8>) {
  const count = argumentCount();
  const isNull = ptrIsNull(input);
  const viewSize = sizeOf(view);
  let wrapped: Wrapper = { cell: { data: 1 } };
  let tagged: Tagged = { tag: "off" };
  let array: Array<u8, 2> = [1, 2];
  unsafe(() => {
    const argv = argument(count);
    const nullByte = nullPtr();
    const slot = addressOf(wrapped.cell.data);
    const selected = ptrOffset(slot, 0);
    ptrWriteVolatile(selected, 4);
    const word = ptrReadVolatile(selected);
    let pointer: Ptr<u32> = slot;
    const nested = addressOf(pointer);
    const restored = ptrRead(nested);
    const cell = ptrRead(addressOf(wrapped.cell));
    const layout = sizeOf(cell);
    const byte = ptrRead(addressOf(array[1]));
    const taggedValue = ptrRead(addressOf(tagged));
    ptrWrite(addressOf(tagged), { tag: "on", value: word });
  });
}
''')
    checked, _ = check(intrinsics, 0)
    assert [hint["label"] for hint in checked["hints"]] == [
        ": usize", ": boolean", ": usize", ": Ptr<u8>", ": Ptr<u8>", ": Ptr<u32>", ": Ptr<u32>",
        ": u32", ": Ptr<Ptr<u32>>", ": Ptr<u32>", ": Cell", ": usize", ": u8", ": Tagged",
    ]

    shadow = write("shadow-intrinsic.xts", '''fn ptrRead(x: boolean): boolean { return x; }
fn f() { const result = ptrRead(true); }
''')
    checked, _ = check(shadow, 0)
    assert len(checked["calls"]) == 1 and checked["calls"][0]["targetLine"] == 1

    for call in ("addressOf(value)", "nullPtr()", "argument(0)", "ptrRead(p)", "ptrWrite(p, 1)",
                 "ptrReadVolatile(p)", "ptrWriteVolatile(p, 1)", "ptrOffset(p, 0)"):
        program = f"fn f(p: Ptr<u8>) {{ let value: u8 = 1; {call}; }}"
        checked, baseline = check(write("unsafe-intrinsic.xts", program), 1)
        diagnostic, = checked["diagnostics"]
        assert diagnostic["code"] == "unsafe_required", (call, diagnostic)
        assert program[diagnostic["start"]:diagnostic["end"]] == call.split("(")[0], diagnostic
        assert any("requires an `unsafe" in item["message"] for item in baseline["diagnostics"]), baseline

    for body, code, message in [
        ("ptrIsNull(1);", "pointer_required", "expects `Ptr<T>`"),
        ("unsafe(() => { ptrReadVolatile(true); });", "pointer_required", "expects `Ptr<T>`"),
        ("unsafe(() => { ptrWrite(1, 0); });", "pointer_required", "expects `Ptr<T>`"),
        ('unsafe(() => { ptrWriteVolatile(p, "invalid"); });', "type_mismatch", "expected `u8`"),
        ("unsafe(() => { ptrOffset(p, -1); });", "type_mismatch", "expected `usize`"),
        ("unsafe(() => { ptrOffset(p, n); });", "type_mismatch", "expected `usize`"),
        ("unsafe(() => { argument(n); });", "type_mismatch", "expected `usize`"),
        ("sizeOf([1]);", "invalid_size_operand", "sizeOf requires"),
        ("sizeOf(none());", "invalid_size_operand", "sizeOf requires"),
        ("unsafe(() => { addressOf(1); });", "invalid_address_target", "assignment target"),
        ("const value = 1; unsafe(() => { addressOf(value); });", "invalid_address_target", "immutable"),
        ("unsafe(() => { addressOf(view[0]); });", "invalid_address_target", "read-only"),
        ("let a: Array<u8, 1> = [0]; unsafe(() => { addressOf(a); });", "invalid_address_target", "cannot form a pointer"),
        ("unsafe(() => { nullPtr(1); });", "argument_count", "expects 0 arguments"),
        ("argumentCount(1);", "argument_count", "expects 0 arguments"),
        ("sizeOf();", "argument_count", "expects 1 arguments"),
        ("unsafe(() => { ptrWrite(p); });", "argument_count", "expects 2 arguments"),
        ("let ptrRead = 1; ptrRead(p);", "not_callable", "is not callable"),
        ("writeStdout(1, true);", "unknown_function", "unknown function"),
    ]:
        source = "fn none() {}\nfn f(p: Ptr<u8>, n: number, view: Slice<u8>) { " + body + " }"
        checked, baseline = check(write("invalid-intrinsic.xts", source), 1)
        diagnostic, = checked["diagnostics"]
        assert diagnostic["code"] == code, (body, diagnostic)
        assert any(message in item["message"] for item in baseline["diagnostics"]), (body, baseline)

    std_source = STD_PATH.read_bytes().decode()
    copied_standard = write("copied-std.xts", std_source)
    standard, _ = check(copied_standard, 0)
    assert any(call["returnType"] == "number" for call in standard["calls"]), standard

    altered_source = std_source.replace(
        "export fn print(value: string)", "export fn xrint(value: string)", 1
    )
    assert len(altered_source.encode()) == STD_PATH.stat().st_size
    altered_standard = write("altered-std.xts", altered_source)
    altered, _ = check(altered_standard, 1)
    assert altered["diagnostics"][0]["code"] == "unknown_function", altered

    for source in compiler_sources:
        check(source, 0)
    return count


def parse_arguments(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--bootstrap", type=Path,
        help="compiler used to build compiler/typecheck.xts (default: target/release/xtsc)",
    )
    cli.add_argument(
        "--reference", type=Path, default=DEFAULT_COMPILER,
        help="stable Rust compiler used for the baseline and reference checker (default: target/release/xtsc)",
    )
    cli.add_argument(
        "--compiler", type=Path,
        help="deprecated alias for --bootstrap; it never selects the reference compiler",
    )
    cli.add_argument("--sanitize", action="store_true")
    args = cli.parse_args(argv)
    if args.compiler is not None:
        if args.bootstrap is not None:
            cli.error("use either --bootstrap or its deprecated alias --compiler, not both")
        args.bootstrap = args.compiler
    if args.bootstrap is None:
        args.bootstrap = DEFAULT_COMPILER
    return args


def main():
    args = parse_arguments()
    bootstrap_source = args.bootstrap.resolve()
    reference_source = args.reference.resolve()
    with tempfile.TemporaryDirectory(prefix="xts-typecheck-verify-") as temporary:
        directory = Path(temporary)
        bootstrap, bootstrap_digest = snapshot_compiler(
            bootstrap_source, directory, "bootstrap-compiler",
        )
        reference, reference_digest = snapshot_compiler(
            reference_source, directory, "reference-compiler",
        )
        print(f"bootstrap={compiler_identity(bootstrap_source, bootstrap_digest)}")
        print(f"reference={compiler_identity(reference_source, reference_digest)}")
        # Both compilers need the same platform bindings. On Windows the
        # checkout's host.xts is replaced when the bundle is staged.
        root = ROOT
        compiler_sources = sorted((ROOT / "compiler").glob("*.xts"))
        if WINDOWS:
            root = directory / "sources"
            source_manifest(ROOT, root)
            # Check every original module against its own dependencies. The
            # Windows driver bypasses the standalone POSIX cache modules.
            compiler_sources += [
                root / "compiler" / source.name for source in compiler_sources
                if source.name == "driver.xts" or (ROOT / "bootstrap/windows" / source.name).is_file()
            ]
        checker = directory / ("xts-check" + EXE)
        build_tool(bootstrap, root / "compiler/typecheck.xts", checker, args.sanitize, root)
        if reference_digest == bootstrap_digest:
            reference_checker = checker
        else:
            reference_checker = directory / ("xts-reference-check" + EXE)
            build_tool(reference, root / "compiler/typecheck.xts", reference_checker, args.sanitize, root)
        count = verify(checker, reference_checker, reference, directory, compiler_sources)
        class_count = verify_class_types(checker, reference_checker, directory)
        nullable_count = verify_nullable_types(checker, reference_checker, directory)
    print(
        f"Verified {count} type-checker cases against the Rust reference; "
        f"class checker cases={class_count}; nullable cases={nullable_count}; compilerSources={len(compiler_sources)}; sanitizers={args.sanitize}"
    )


if __name__ == "__main__":
    main()
