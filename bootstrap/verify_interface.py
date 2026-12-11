#!/usr/bin/env python3
"""Exercise structural interfaces through checking, C generation and native execution."""

import argparse
import ctypes
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from bootstrap import ROOT
from self_host import bundle_compilers


SHAPES = '''export interface Measured {
  distance: u32;
}

export type Movement = { distance: u32; };

export fn readMeasured(value: Measured): u32 {
  return value.distance;
}

export fn makeMeasured(distance: u32): Measured {
  const movement: Movement = { distance: distance };
  return movement;
}
'''

PROGRAM = '''import { Measured, Movement, makeMeasured, readMeasured } from "./shapes";

interface Coordinate {
  distance: u32;
}

type Point = {
  ignored: u32;
  distance: u32;
};

type Bundle = { distance: u32; extra: u32; };

fn fromLiteral(): Coordinate {
  return { distance: 5 };
}

fn choose(value: Bundle): u32 {
  return value.extra;
}

fn choose(value: Measured): u32 {
  return value.distance;
}

fn coordinateSize(): usize {
  const point: Point = { ignored: 300, distance: 17 };
  const coordinate: Coordinate = point;
  return sizeOf(coordinate);
}

fn main(): i32 {
  const movement: Movement = { distance: 3 };
  const measured: Measured = movement;
  const local: Coordinate = { distance: 7 };
  const bundle: Bundle = { distance: 13, extra: 200 };
  const projected: Measured = bundle;
  const produced = makeMeasured(11);
  const point: Point = { ignored: 300, distance: 17 };
  const coordinate: Coordinate = point;
  let assigned: Measured = movement;
  assigned = bundle;
  if (measured.distance != 3 || local.distance != 7) { return 1; }
  if (projected.distance != 13 || produced.distance != 11) { return 2; }
  if (readMeasured(movement) != 3 || readMeasured(bundle) != 13) { return 3; }
  if (fromLiteral().distance != 5) { return 4; }
  if (coordinate.distance != 17 || coordinateSize() != 4) { return 5; }
  if (choose(movement) != 3 || choose(bundle) != 200) { return 6; }
  if (assigned.distance != 13) { return 7; }
  return 0;
}
'''

POINTER_PROJECTION = '''interface Cell { x: u32; }
type Concrete = { ignored: u32; x: u32; };

fn main(): i32 {
  let plain: Cell = { x: 0 };
  let volatileCell: Cell = { x: 0 };
  const value: Concrete = { ignored: 41, x: 5 };
  unsafe(() => {
    ptrWrite(addressOf(plain), value);
    ptrWriteVolatile(addressOf(volatileCell), value);
    const observed = ptrReadVolatile(addressOf(volatileCell));
    if (observed.x != 5) { return 1; }
  });
  if (plain.x != 5 || volatileCell.x != 5) { return 2; }
  return 0;
}
'''

PROJECTION_API = '''export interface PairShape {
  b: u32;
  a: u32;
}

export fn take(pair: PairShape): u32 {
  return pair.b * 10 + pair.a;
}
'''

PROJECTION_PROGRAM = '''import * as std from "std";
import { take } from "./api";

type Pair = { extra: u32; a: u32; b: u32; };

fn make(): Pair {
  std.println("make");
  return { extra: 99, a: 7, b: 2 };
}

fn main(): i32 {
  std.println(take(make()));
  return 0;
}
'''

INHERITANCE_PROGRAM = '''interface Root { root: u32; }
interface Left extends Root { left: u32; }
interface Right extends Root { right: u32; }
interface Diamond extends Left, Right { top: u32; }
interface RootOnly extends Root {}

type Value = { top: u32; right: u32; extra: u32; left: u32; root: u32; };

fn take(value: Diamond): u32 {
  return value.root * 1000 + value.left * 100 + value.right * 10 + value.top;
}

fn up(value: Diamond): Root {
  return value;
}

fn main(): i32 {
  const concrete: Value = { root: 1, left: 2, right: 3, top: 4, extra: 99 };
  let diamond: Diamond = concrete;
  const root: RootOnly = concrete;
  unsafe(() => {
    const words = addressOf(diamond) as Ptr<u32>;
    if (ptrRead(words) != 1 || ptrRead(ptrOffset(words, 1)) != 2
        || ptrRead(ptrOffset(words, 2)) != 3 || ptrRead(ptrOffset(words, 3)) != 4) {
      return 1;
    }
  });
  if (sizeOf(diamond) != 16 || take(concrete) != 1234) { return 2; }
  if (up(concrete).root != 1 || root.root != 1) { return 3; }
  return 0;
}
'''

INTERFACE_CODEGEN = '''interface Inner { x: u32; }
interface Signatures {
  value: u32;
  make(): Inner;
  label(): string;
  main(): u32;
}
fn main(): i32 { return 0; }
'''

TEMPORARY_INTERFACE_FIELD = '''interface Holder { item: Item; }
type Item = { x: u32; };

fn make(): Holder { return { item: { x: 7 } }; }

fn main(): i32 {
  if (make().item.x != 7) { return 1; }
  return 0;
}
'''

NESTED_INTERFACE_MUTATION = '''interface View { child: Inner; }
type InnerNested = { count: u32; };
type Inner = {
  value: u32;
  nested: InnerNested;
};

fn main(): i32 {
  let view: View = { child: { value: 1, nested: { count: 2 } } };
  view.child.value = 3;
  view.child.nested.count = 4;
  unsafe(() => {
    const pointer = addressOf(view.child.value);
    ptrWrite(pointer, 5);
  });
  if (view.child.value != 5 || view.child.nested.count != 4) { return 1; }
  return 0;
}
'''

INHERITED_OVERLOADS = '''interface NumberSource {
  id: u32;
  read(value: u32): u32;
}
interface TextSource {
  label: u32;
  read(value: string): u32;
}
interface Both extends NumberSource, TextSource {
  extra: u32;
}

interface Concrete {
  id: u32; label: u32; extra: u32;
  read(value: u32): u32;
  read(value: string): u32;
}

fn projected(value: Concrete): Both { return value; }

fn main(): i32 { return 0; }
'''

DIAMOND_METHOD_DEDUPE = '''interface Root {
  value: u32;
  read(): u32;
}

interface Left extends Root {
  left: u32;
}

interface Right extends Root {
  right: u32;
}

interface Diamond extends Left, Right {
  top: u32;
}

interface Concrete {
  value: u32; left: u32; right: u32; top: u32;
  read(): u32;
}

fn projected(value: Concrete): Diamond { return value; }

fn main(): i32 { return 0; }
'''

SAME_SIGNATURE_METHOD_WITNESS = '''interface Actions {
  value: u32;
  left(): u32;
  right(): u32;
}

interface Witness { value: u32; left(): u32; right(): u32; }

fn projected(value: Witness): Actions { return value; }

fn main(): i32 { return 0; }
'''

INHERITANCE_BASE = '''export interface Base {
  base: u32;
}

export fn readBase(value: Base): u32 {
  return value.base;
}
'''

INHERITANCE_CHILD = '''import { Base, readBase } from "./base";

export interface Child extends Base {
  child: u32;
}

export fn forward(value: Child): u32 {
  return value.base * 100 + readBase(value) * 10 + value.child;
}
'''

INHERITANCE_CROSS = '''import { Child, forward } from "./child";

type Value = { child: u32; base: u32 };

fn main(): i32 {
  const value: Value = { base: 4, child: 2 };
  if (forward(value) != 442) { return 1; }
  return 0;
}
'''

READONLY_TYPES = '''export interface ReadView {
  readonly id: u32;
  value: u32;
}

export type RecordValue = {
  readonly id: u32;
  value: u32;
};

export type Tagged = {
  readonly kind: "ok";
  readonly value: u32;
} | {
  readonly kind: "bad";
};

export type Identity = { readonly readonly: u32; value: u32; };

export fn make(id: u32): RecordValue {
  return { id: id, value: id + 1 };
}
'''

READONLY_PROGRAM = '''import { Identity, ReadView, RecordValue, Tagged, make } from "./readonly-types";

type Inner = { value: u32; };
type Outer = { readonly child: Inner; other: u32; };
type ReadonlyInner = { readonly id: u32; value: u32; };
type Nested = { child: ReadonlyInner; };
type Keyword = { readonly: u32; };

fn main(): i32 {
  let record: RecordValue = make(5);
  record.value = 9;
  let view: ReadView = record;
  const tag: Tagged = { kind: "ok", value: 7 };
  let outer: Outer = { child: { value: 3 }, other: 4 };
  let keyword: Keyword = { readonly: 1 };
  outer.child.value = 8;
  keyword.readonly = 2;
  let identity: Identity = { readonly: 11, value: 0 };
  identity.value++;
  if (view.id != 5 || view.value != 9 || record.id != 5) { return 1; }
  if (tag.kind != "ok" || tag.value != 7) { return 2; }
  if (outer.child.value != 8 || outer.other != 4 || keyword.readonly != 2) { return 3; }
  if (identity.value != 1 || identity.readonly != 11) { return 4; }
  if (sizeOf(record) != 8 || sizeOf(view) != 8 || sizeOf(outer) != 8 || sizeOf(tag) != 8) { return 5; }
  if (sizeOf(identity) != 8) { return 6; }
  return 0;
}
'''


def invoke(command, *, cwd=ROOT, env=None, timeout=60):
    return subprocess.run(
        [str(part) for part in command],
        cwd=cwd,
        env=env,
        capture_output=True,
        timeout=timeout,
    )


def check_json(compiler, source, status, stdlib, env, message, allowed_codes=()):
    result = invoke([compiler, source, "--check", "--json", "--std", stdlib], env=env)
    assert result.returncode == status, (source, result.returncode, result.stdout, result.stderr)
    assert result.stderr == b"", (source, result.stderr)
    payload = json.loads(result.stdout)
    assert payload["version"] == 1 and payload["success"] == (status == 0), payload
    if status == 0:
        assert payload["diagnostics"] == [], payload
        return payload
    diagnostics = payload["diagnostics"]
    assert len(diagnostics) == 1, (source, payload)
    diagnostic = diagnostics[0]
    if allowed_codes:
        assert diagnostic["code"] in allowed_codes, (source, diagnostic)
    text = diagnostic["message"].lower()
    assert message.lower() in text, (source, message, diagnostic)
    assert Path(diagnostic["path"]).resolve() == Path(source).resolve(), diagnostic
    return payload


def build_and_run(compiler, source, directory, name, stdlib, runtime_dir, env, modules=1):
    for mode, flags in (("whole", []), ("split", ["--incremental", "--verbose"])):
        binary = directory / f"{name}-{mode}"
        result = invoke([
            compiler,
            source,
            "--std",
            stdlib,
            "--runtime-dir",
            runtime_dir,
            "--cc",
            os.environ.get("XTSC_CC", "clang"),
            "--no-cache",
            "-o",
            binary,
            *flags,
        ], env=env)
        expected = b""
        if mode == "split":
            compiled = 2 if name == "interface-program" else modules
            expected = f"xtsc: module objects: 0 hit, {compiled} compiled\n".encode()
        assert result.returncode == 0 and result.stderr == expected, (source, mode, result.stdout, result.stderr)
        executed = invoke([binary], cwd=directory, env=env, timeout=20)
        assert executed.returncode == 0 and executed.stdout == b"" and executed.stderr == b"", executed


def check_projection_once(compiler, work, stdlib, runtime_dir, env):
    project = work / "projection"
    project.mkdir()
    (project / "api.xts").write_text(PROJECTION_API, encoding="utf-8")
    entry = project / "main.xts"
    entry.write_text(PROJECTION_PROGRAM, encoding="utf-8")
    for profile in ("-O0", "--release"):
        for mode in ("whole", "split"):
            binary = project / f"program-{mode}{profile}"
            flags = [
                compiler,
                entry,
                "--std",
                stdlib,
                "--runtime-dir",
                runtime_dir,
                "--cc",
                os.environ.get("XTSC_CC", "clang"),
                "--no-cache",
                "-o",
                binary,
                profile,
            ]
            if mode == "split":
                flags.extend(["--incremental", "--verbose"])
            built = invoke(flags, env=env)
            expected = b"xtsc: module objects: 0 hit, 3 compiled\n" if mode == "split" else b""
            assert built.returncode == 0 and built.stderr == expected, built
            executed = invoke([binary], cwd=project, env=env, timeout=20)
            assert executed.returncode == 0 and executed.stdout == b"make\n27\n" and not executed.stderr, (
                profile,
                mode,
                executed,
            )


def check_inheritance(compiler, work, stdlib, runtime_dir, env):
    project = work / "inheritance"
    project.mkdir()
    program = project / "diamond.xts"
    program.write_text(INHERITANCE_PROGRAM, encoding="utf-8")
    check_json(compiler, program, 0, stdlib, env, "")
    build_and_run(compiler, program, project, "inheritance-diamond", stdlib, runtime_dir, env)

    emitted = project / "diamond.c"
    build = invoke([
        compiler,
        program,
        "--std",
        stdlib,
        "--emit=c",
        "--no-cache",
        "-o",
        emitted,
    ], env=env)
    assert build.returncode == 0 and not build.stdout and not build.stderr, build
    layouts = re.findall(
        r"typedef struct \{\n((?:uint32_t f_[A-Za-z0-9_]+;\n)+)\} xts_type_\d+;",
        emitted.read_text(encoding="utf-8"),
    )
    field_sets = [re.findall(r"f_([A-Za-z0-9_]+);", layout) for layout in layouts]
    assert ["root", "left", "right", "top"] in field_sets, field_sets

    same_signature_witness = project / "same-signature-method-witness.xts"
    same_signature_witness.write_text(SAME_SIGNATURE_METHOD_WITNESS, encoding="utf-8")
    check_json(compiler, same_signature_witness, 0, stdlib, env, "")
    build_and_run(
        compiler,
        same_signature_witness,
        project,
        "same-signature-method-witness",
        stdlib,
        runtime_dir,
        env,
    )

    inherited_overloads = project / "inherited-overloads.xts"
    inherited_overloads.write_text(INHERITED_OVERLOADS, encoding="utf-8")
    check_json(compiler, inherited_overloads, 0, stdlib, env, "")
    build_and_run(
        compiler,
        inherited_overloads,
        project,
        "inherited-overloads",
        stdlib,
        runtime_dir,
        env,
    )

    diamond_method = project / "diamond-method-dedupe.xts"
    diamond_method.write_text(DIAMOND_METHOD_DEDUPE, encoding="utf-8")
    check_json(compiler, diamond_method, 0, stdlib, env, "")
    build_and_run(
        compiler,
        diamond_method,
        project,
        "diamond-method-dedupe",
        stdlib,
        runtime_dir,
        env,
    )

    cross = project / "cross"
    cross.mkdir()
    (cross / "base.xts").write_text(INHERITANCE_BASE, encoding="utf-8")
    (cross / "child.xts").write_text(INHERITANCE_CHILD, encoding="utf-8")
    cross_program = cross / "main.xts"
    cross_program.write_text(INHERITANCE_CROSS, encoding="utf-8")
    check_json(compiler, cross_program, 0, stdlib, env, "")
    build_and_run(
        compiler,
        cross_program,
        cross,
        "inheritance-cross",
        stdlib,
        runtime_dir,
        env,
        modules=3,
    )

    failures = {
        "cycle-self.xts": (
            "interface A extends A { value: u32; }\n",
            "cycle",
            {"interface_inheritance_cycle"},
        ),
        "cycle-mutual.xts": (
            "interface A extends B { a: u32; }\ninterface B extends A { b: u32; }\n",
            "cycle",
            {"interface_inheritance_cycle"},
        ),
        "invalid-base.xts": (
            "type A = { value: u32; };\ninterface B extends A { extra: u32; }\n",
            "only interfaces",
            {"invalid_interface_base"},
        ),
        "duplicate-base.xts": (
            "interface A { value: u32; }\ninterface B extends A, A { extra: u32; }\n",
            "more than once",
            {"duplicate_interface_base"},
        ),
        "field-conflict.xts": (
            "interface A { value: u32; }\ninterface B { value: string; }\n"
            "interface C extends A, B { extra: u32; }\n",
            "conflicting",
            {"interface_member_conflict"},
        ),
        "method-conflict.xts": (
            "interface A { value: u32; read(): u32; }\n"
            "interface B { value: u32; read(): string; }\n"
            "interface C extends A, B { extra: u32; }\n",
            "conflicting",
            {"interface_member_conflict"},
        ),
        "inherited-redeclaration.xts": (
            "interface A { value: u32; }\n"
            "interface B extends A { value: u32; extra: u32; }\n",
            "redeclares",
            {"interface_member_conflict"},
        ),
        "literal-inherited-method.xts": (
            "interface A { value: u32; read(): u32; }\n"
            "interface B extends A { extra: u32; }\n"
            "fn make(): B { return { value: 1, extra: 2 }; }\n",
            "method",
            {"interface_method_missing"},
        ),
        "missing-inherited-field.xts": (
            "interface A { value: u32; }\ninterface B extends A { extra: u32; }\n"
            "type T = { extra: u32; };\n"
            "fn take(value: B): u32 { return value.value; }\n"
            "fn pass(value: T): u32 { return take(value); }\n",
            "field",
            {"interface_field_missing"},
        ),
        "same-signature-method-names.xts": (
            "interface A { a: u32; one(): u32; }\n"
            "interface B { b: u32; two(): u32; }\n"
            "interface C extends A, B { c: u32; }\n"
            "interface D extends A { b: u32; c: u32; }\n"
            "fn pass(value: D): C { return value; }\n",
            "method",
            {"interface_method_missing"},
        ),
        "inherited-second-method-missing.xts": (
            "interface A { value: u32; left(): u32; }\n"
            "interface B { other: u32; right(): u32; }\n"
            "interface C extends A, B { extra: u32; }\n"
            "interface LeftOnly { value: u32; other: u32; extra: u32; left(): u32; }\n"
            "fn take(value: C): u32 { return value.value + value.other + value.extra; }\n"
            "fn pass(value: LeftOnly): u32 { return take(value); }\n",
            "method",
            {"interface_method_missing"},
        ),
        "wrong-inherited-method.xts": (
            "interface A { value: u32; read(): u32; }\n"
            "interface B extends A { extra: u32; }\n"
            "interface Wrong { value: u32; extra: u32; read(): string; }\n"
            "fn take(value: B): u32 { return value.value; }\n"
            "fn pass(value: Wrong): u32 { return take(value); }\n",
            "method",
            {"interface_method_signature"},
        ),
        "dispatch-inherited-method.xts": (
            "interface A { value: u32; read(): u32; }\n"
            "interface B extends A { extra: u32; }\n"
            "fn call(value: B): u32 { return value.read(); }\n",
            "method",
            {"interface_method_dispatch"},
        ),
        "partial-overload-witness.xts": (
            "interface Overloaded { value: u32; read(step: u32): u32; read(step: string): u32; }\n"
            "interface Partial { value: u32; read(step: u32): u32; }\n"
            "fn take(value: Overloaded): u32 { return value.value; }\n"
            "fn pass(value: Partial): u32 { return take(value); }\n",
            "method",
            {"interface_method_signature"},
        ),
    }
    for filename, (source, message, codes) in failures.items():
        path = project / filename
        path.write_text(source, encoding="utf-8")
        check_json(compiler, path, 1, stdlib, env, message, codes)

    def inherited_chain(edges, base_first=False):
        if base_first:
            lines = ["interface I0 { f0: u32; }"]
            for index in range(1, edges + 1):
                lines.append(f"interface I{index} extends I{index - 1} {{ f{index}: u32; }}")
        else:
            lines = [f"interface I{edges} {{ f{edges}: u32; }}"]
            for index in range(edges - 1, -1, -1):
                lines.append(f"interface I{index} extends I{index + 1} {{ f{index}: u32; }}")
        return "\n".join(lines) + "\n"

    for base_first in (False, True):
        order = "base-first" if base_first else "derived-first"
        depth_limit = project / f"depth-limit-{order}.xts"
        depth_limit.write_text(inherited_chain(128, base_first), encoding="utf-8")
        check_json(compiler, depth_limit, 0, stdlib, env, "")
        depth_exceeded = project / f"depth-exceeded-{order}.xts"
        depth_exceeded.write_text(inherited_chain(129, base_first), encoding="utf-8")
        check_json(
            compiler,
            depth_exceeded,
            1,
            stdlib,
            env,
            "inheritance",
            {"interface_inheritance_depth"},
        )

    def derived_first_chain(edges):
        lines = [
            f"interface I{index} extends I{index + 1} {{ f{index}: u32; }}"
            for index in range(edges)
        ]
        lines.append(f"interface I{edges} {{ f{edges}: u32; }}")
        return "\n".join(lines) + "\n"

    deep_derived_first = project / "depth-derived-first.xts"
    deep_derived_first.write_text(derived_first_chain(10000), encoding="utf-8")
    check_json(
        compiler,
        deep_derived_first,
        1,
        stdlib,
        env,
        "inheritance",
        {"interface_inheritance_depth"},
    )

    abi_cases = {
        "nested-abi.xts": '''interface Base { value: u32; }
interface Derived extends Base { extra: u32; }
export type Box = { value: Derived; };
export fn read(box: Box): u32 { return box.value.value; }
''',
        "pointer-abi.xts": '''interface Shape { value: u32; }
export fn read(value: Ptr<Shape>): u32 {
  unsafe(() => { return ptrRead(value).value; });
}
''',
        "pointer-record-abi.xts": '''interface Shape { value: u32; }
export type Box = { value: Ptr<Shape>; };
export fn read(box: Box): u32 {
  unsafe(() => { return ptrRead(box.value).value; });
}
''',
        "union-interface-abi.xts": '''interface Shape { value: u32; }
type Payload = { kind: "shape"; shape: Shape } | { kind: "empty" };
export fn read(value: Payload): u32 {
  if (value.kind == "shape") { return value.shape.value; }
  return 0;
}
''',
    }
    for filename, text in abi_cases.items():
        nested = project / filename
        nested.write_text(text, encoding="utf-8")
        for flag, suffix in (("--emit=decl", ".d.xts"), ("--emit=header", ".h")):
            artifact = project / (nested.stem + suffix)
            rejected = invoke([
                compiler,
                nested,
                "--std",
                stdlib,
                flag,
                "-o",
                artifact,
            ], env=env)
            assert rejected.returncode == 1 and not artifact.exists(), rejected
            diagnostic = json.loads(rejected.stdout)["diagnostics"][0]
            assert diagnostic["code"] == "unsupported_c_interface_export", diagnostic

    deep_union = project / "union-interface-deep-abi.xts"
    deep_lines = ["interface Shape { value: u32; }", "type T0 = { shape: Shape };"]
    for index in range(1, 256):
        deep_lines.append(f"type T{index} = {{ inner: T{index - 1} }};")
    deep_lines.extend([
        'type Payload = { kind: "shape"; value: T255 } | { kind: "empty" };',
        "export fn read(value: Payload): u32 { return 0; }",
    ])
    deep_union.write_text("\n".join(deep_lines) + "\n", encoding="utf-8")
    check_json(compiler, deep_union, 0, stdlib, env, "")
    for flag, suffix in (("--emit=decl", ".d.xts"), ("--emit=header", ".h")):
        artifact = project / (deep_union.stem + suffix)
        rejected = invoke([
            compiler,
            deep_union,
            "--std",
            stdlib,
            flag,
            "-o",
            artifact,
        ], env=env)
        assert rejected.returncode == 1 and not artifact.exists(), rejected
        diagnostic = json.loads(rejected.stdout)["diagnostics"][0]
        assert diagnostic["code"] == "unsupported_c_interface_export", diagnostic

    shared_dag = project / "shared-abi-dag.xts"
    dag_lines = ["type T0 = { value: u32 };"]
    for index in range(1, 29):
        dag_lines.append(
            f"type T{index} = {{ left: T{index - 1}; right: T{index - 1} }};"
        )
    dag_lines.append("export fn read(value: T28): u32 { return 0; }")
    shared_dag.write_text("\n".join(dag_lines) + "\n", encoding="utf-8")
    check_json(compiler, shared_dag, 0, stdlib, env, "")
    for flag, suffix in (("--emit=decl", ".d.xts"), ("--emit=header", ".h")):
        artifact = project / f"shared-abi-dag{suffix}"
        emitted = invoke([
            compiler,
            shared_dag,
            "--std",
            stdlib,
            flag,
            "-o",
            artifact,
        ], env=env, timeout=10)
        assert emitted.returncode == 0 and artifact.is_file(), emitted

    # A legal alias-free record chain must not be bounded by the compiler's
    # process stack when calculating ABI hashes or emitting declarations.
    deep_records = project / "deep-record-chain.xts"
    record_lines = ["type T0 = { value: u32 };"]
    record_lines.extend(
        f"type T{index} = {{ inner: T{index - 1} }};"
        for index in range(1, 10000)
    )
    record_lines.append("export fn read(value: T9999): u32 { return 0; }")
    deep_records.write_text("\n".join(record_lines) + "\n", encoding="utf-8")
    check_json(compiler, deep_records, 0, stdlib, env, "")
    for flag, suffix in (("--emit=decl", ".d.xts"), ("--emit=header", ".h")):
        artifact = project / f"deep-record-chain{suffix}"
        emitted = invoke([
            compiler,
            deep_records,
            "--std",
            stdlib,
            flag,
            "-o",
            artifact,
        ], env=env, timeout=30)
        assert emitted.returncode == 0 and artifact.is_file() and artifact.stat().st_size != 0, emitted


def check_interface_codegen(compiler, work, stdlib, runtime_dir, env):
    project = work / "interface-codegen"
    project.mkdir()

    signatures = project / "signatures.xts"
    signatures.write_text(INTERFACE_CODEGEN, encoding="utf-8")
    check_json(compiler, signatures, 0, stdlib, env, "")
    emitted = project / "signatures.c"
    build = invoke([
        compiler,
        signatures,
        "--std",
        stdlib,
        "--emit=c",
        "--no-cache",
        "-o",
        emitted,
    ], env=env)
    assert build.returncode == 0 and not build.stdout and not build.stderr, build
    assert emitted.is_file(), emitted

    receiver = project / "temporary-field.xts"
    receiver.write_text(TEMPORARY_INTERFACE_FIELD, encoding="utf-8")
    check_json(compiler, receiver, 0, stdlib, env, "")
    build_and_run(compiler, receiver, project, "temporary-field", stdlib, runtime_dir, env)

    nested = project / "nested-interface-mutation.xts"
    nested.write_text(NESTED_INTERFACE_MUTATION, encoding="utf-8")
    check_json(compiler, nested, 0, stdlib, env, "")
    build_and_run(compiler, nested, project, "nested-interface-mutation", stdlib, runtime_dir, env)

def check_readonly_fields(compiler, work, stdlib, runtime_dir, env):
    project = work / "readonly"
    project.mkdir()
    types = project / "readonly-types.xts"
    types.write_text(READONLY_TYPES, encoding="utf-8")
    program = project / "main.xts"
    program.write_text(READONLY_PROGRAM, encoding="utf-8")

    check_json(compiler, program, 0, stdlib, env, "")
    build_and_run(compiler, program, project, "readonly-fields", stdlib, runtime_dir, env, modules=2)

    emitted = project / "readonly.c"
    build = invoke([
        compiler,
        program,
        "--std",
        stdlib,
        "--emit=c",
        "--no-cache",
        "-o",
        emitted,
    ], env=env)
    assert build.returncode == 0 and not build.stdout and not build.stderr, build
    c_source = emitted.read_text(encoding="utf-8")
    assert re.search(
        r"typedef struct \{\n\s*uint32_t f_id;\n\s*uint32_t f_value;\n\} xts_type_\d+;",
        c_source,
    ), c_source

    declaration_source = project / "readonly-decl.xts"
    declaration_source.write_text('''export type Persisted = {
  readonly id: u32;
  value: u32;
};

export fn makePersisted(id: u32): Persisted {
  return { id: id, value: id };
}
''', encoding="utf-8")
    generated_declaration = project / "readonly-generated.d.xts"
    declaration = invoke([
        compiler,
        declaration_source,
        "--std",
        stdlib,
        "--emit=decl",
        "--no-cache",
        "-o",
        generated_declaration,
    ], env=env)
    assert declaration.returncode == 0 and not declaration.stdout and not declaration.stderr, declaration
    declaration_text = generated_declaration.read_text(encoding="utf-8")
    assert re.search(
        r"export type Persisted = \{\n  readonly id: u32;\n  value: u32;\n\};",
        declaration_text,
    ), declaration_text

    declaration_consumer = project / "readonly-declaration-consumer.xts"
    declaration_consumer.write_text('''import { Persisted } from "./readonly-generated.d.xts";

fn main(): i32 {
  let value: Persisted = { id: 5, value: 7 };
  value.id = 6;
  return 0;
}
''', encoding="utf-8")
    check_json(
        compiler,
        declaration_consumer,
        1,
        stdlib,
        env,
        "readonly field",
        {"readonly_field_assignment"},
    )

    failures = {
        "record-assignment.xts": '''type Pair = { readonly id: u32; value: u32; };
fn main(): i32 {
  let pair: Pair = { id: 5, value: 7 };
  pair.id = 6;
  return 0;
}
''',
        "record-increment.xts": '''type Pair = { readonly id: u32; };
fn main(): i32 {
  let pair: Pair = { id: 5 };
  pair.id++;
  return 0;
}
''',
        "record-decrement.xts": '''type Pair = { readonly id: u32; };
fn main(): i32 {
  let pair: Pair = { id: 5 };
  pair.id--;
  return 0;
}
''',
        "union-assignment.xts": '''type Tagged = {
  readonly kind: "ok";
  readonly value: u32;
} | {
  readonly kind: "bad";
};
fn main(): i32 {
  let tag: Tagged = { kind: "ok", value: 7 };
  tag.value = 8;
  return 0;
}
''',
        "union-tag-assignment.xts": '''type Tagged = {
  readonly kind: "ok";
  readonly value: u32;
} | {
  readonly kind: "bad";
};
fn main(): i32 {
  let tag: Tagged = { kind: "ok", value: 7 };
  tag.kind = "bad";
  return 0;
}
''',
        "address-of.xts": '''type Pair = { readonly id: u32; };
fn main(): i32 {
  let pair: Pair = { id: 5 };
  unsafe(() => { const pointer = addressOf(pair.id); ptrRead(pointer); });
  return 0;
}
''',
        "nested-readonly.xts": '''type Inner = { readonly id: u32; };
type Outer = { child: Inner; };
fn main(): i32 {
  let outer: Outer = { child: { id: 5 } };
  outer.child.id = 6;
  return 0;
}
''',
        "cross-module.xts": '''import { RecordValue } from "./readonly-types";
fn main(): i32 {
  let value: RecordValue = { id: 5, value: 7 };
  value.id = 6;
  return 0;
}
''',
        "union-discriminant.xts": '''type Tagged = {
  readonly kind: "ok";
  value: u32;
} | {
  readonly kind: "bad";
};
fn main(): i32 {
  let value: Tagged = { kind: "ok", value: 7 };
  value.kind = "bad";
  return 0;
}
''',
    }
    for filename, source in failures.items():
        path = project / filename
        path.write_text(source, encoding="utf-8")
        check_json(
            compiler,
            path,
            1,
            stdlib,
            env,
            "readonly field",
            {"readonly_field_assignment"},
        )

    print("Verified readonly fields")


def check_hidden_native_helper(compiler, work, stdlib, runtime_dir, env):
    helper = work / "native-helper.xts"
    helper.write_text('''export interface Shape { x: u32; }
export fn Payload(value: Shape): u32 { return value.x; }
export fn forward(value: u32): u32 { return value; }
''', encoding="utf-8")
    source = work / "native-api.xts"
    source.write_text('''import * as helper from "./native-helper";
export type Payload = { x: u32; };
export fn makePayload(value: u32): Payload {
  return { x: helper.Payload({ x: value }) };
}
export fn scalar(): u32 { return helper.Payload({ x: 7 }); }
''', encoding="utf-8")
    base = [compiler, source, "--std", stdlib, "--runtime-dir", runtime_dir,
            "--cc", os.environ.get("XTSC_CC", "clang"), "--no-cache"]
    for filename, flags in (
        ("native-api.d.xts", ["--emit=decl"]),
        ("native-api.h", ["--emit=header"]),
        ("native-api.o", ["-c"]),
        ("native-whole.dylib", ["--emit=dylib"]),
        ("native-split.dylib", ["--emit=dylib", "--incremental", "--verbose"]),
    ):
        artifact = work / filename
        result = invoke([*base, *flags, "-o", artifact], env=env)
        expected = b"xtsc: module objects: 0 hit, 2 compiled\n" if "--incremental" in flags else b""
        assert result.returncode == 0 and not result.stdout and result.stderr == expected, result
        if artifact.suffix == ".xts":
            declarations = artifact.read_text()
            assert "export type Payload" in declarations, declarations
            assert "declare fn Payload(" not in declarations, declarations
            assert "declare fn forward(" in declarations, declarations
            continue
        header = artifact if artifact.suffix == ".h" else artifact.with_suffix(".h")
        content = header.read_text()
        symbol = re.search(r"\b(xts_api_scalar_[a-f0-9]+)\(", content)
        assert symbol and "xts_api_forward_" in content and "xts_api_Payload_" not in content, content
        if artifact.suffix != ".dylib":
            continue
        library = ctypes.CDLL(str(artifact))
        assert getattr(library, symbol[1])() == 7
        exported = invoke(["/usr/bin/nm", "-gU", artifact], env=env)
        assert exported.returncode == 0 and not exported.stderr, exported
        assert symbol[1].encode() in exported.stdout and b"xts_api_forward_" in exported.stdout, exported
        assert b"xts_api_Payload_" not in exported.stdout and b"_xts_fn_" not in exported.stdout, exported
        if "--incremental" in flags:
            local = invoke(["/usr/bin/nm", artifact], env=env)
            assert local.returncode == 0 and not local.stderr, local
            assert b"_xts_fn_2_e_Payload_" in local.stdout, local


def verify(compiler, directory, label, stdlib, runtime_dir, env):
    work = directory / label
    work.mkdir()
    shapes = work / "shapes.xts"
    shapes.write_text(SHAPES, encoding="utf-8")
    program = work / "main.xts"
    program.write_text(PROGRAM, encoding="utf-8")

    checked = check_json(compiler, program, 0, stdlib, env, "")
    hints = [
        hint for hint in checked["hints"]
        if Path(hint["path"]).resolve() == program.resolve()
    ]
    assert any(hint["label"] == ": Measured" for hint in hints), hints
    build_and_run(compiler, program, work, "interface-program", stdlib, runtime_dir, env)

    pointer_projection = work / "pointer-projection.xts"
    pointer_projection.write_text(POINTER_PROJECTION, encoding="utf-8")
    check_json(compiler, pointer_projection, 0, stdlib, env, "")
    build_and_run(compiler, pointer_projection, work, "pointer-projection", stdlib, runtime_dir, env)
    check_projection_once(compiler, work, stdlib, runtime_dir, env)
    check_inheritance(compiler, work, stdlib, runtime_dir, env)
    check_interface_codegen(compiler, work, stdlib, runtime_dir, env)
    check_readonly_fields(compiler, work, stdlib, runtime_dir, env)

    failures = {
        "missing-field.xts": (
            '''interface Coordinate { distance: u32; }
fn make(): Coordinate { return { ignored: 1 }; }
''',
            "interface",
            {"invalid_interface_literal", "interface_field_missing", "missing_interface_field"},
        ),
        "wrong-field-type.xts": (
            '''interface Coordinate { distance: u32; }
fn make(): Coordinate { return { distance: "wrong" }; }
''',
            "expected",
            {"type_mismatch", "interface_field_type", "invalid_interface_literal"},
        ),
        "literal-without-method-witness.xts": (
            '''interface Measured { distance: u32; travelled(): u32; }
fn make(): Measured { return { distance: 5 }; }
''',
            "required interface method",
            {"interface_method_missing"},
        ),
        "missing-method.xts": (
            '''interface Contract { value: u32; read(): u32; }
type Plain = { value: u32; };
fn take(value: Contract): u32 { return value.value; }
fn pass(value: Plain): u32 { return take(value); }
''',
            "method",
            {"interface_method_missing", "missing_interface_method"},
        ),
        "wrong-method.xts": (
            '''interface Contract { value: u32; read(): u32; }
interface Wrong { value: u32; read(): string; }
fn take(value: Contract): u32 { return value.value; }
fn pass(value: Wrong): u32 { return take(value); }
''',
            "method",
            {"interface_method_signature"},
        ),
        "dynamic-method.xts": (
            '''interface Contract { value: u32; read(): u32; }
fn call(value: Contract): u32 { return value.read(); }
''',
            "method",
            {"interface_method_dispatch"},
        ),
        "empty-interface.xts": (
            '''interface Empty {}
fn pass(value: Empty): u32 { return 0; }
''',
            "field",
            {"invalid_interface_declaration"},
        ),
        "read-only.xts": (
            '''interface Contract { value: u32; }
fn change(value: Contract): void { value.value = 1; }
''',
            "read-only",
            {"interface_field_readonly", "interface_fields_readonly"},
        ),
    }
    for filename, (source, message, codes) in failures.items():
        path = work / filename
        path.write_text(source, encoding="utf-8")
        check_json(compiler, path, 1, stdlib, env, message, codes)

    public = work / "public-api.xts"
    public.write_text(
        '''interface Contract { value: u32; }
export fn expose(value: Contract): u32 { return value.value; }
''',
        encoding="utf-8",
    )
    declaration = work / "public-api.d.xts"
    rejected = invoke([
        compiler,
        public,
        "--std",
        stdlib,
        "--emit=decl",
        "-o",
        declaration,
    ], env=env)
    assert rejected.returncode != 0 and not declaration.exists(), (
        rejected.stdout,
        rejected.stderr,
        declaration.exists(),
    )
    assert b"interface" in (rejected.stdout + rejected.stderr).lower(), rejected
    header = work / "public-api.h"
    rejected_header = invoke([
        compiler,
        public,
        "--std",
        stdlib,
        "--emit=header",
        "-o",
        header,
    ], env=env)
    assert rejected_header.returncode != 0 and not header.exists(), (
        rejected_header.stdout,
        rejected_header.stderr,
        header.exists(),
    )
    assert b"interface" in (rejected_header.stdout + rejected_header.stderr).lower(), rejected_header
    for flags, suffix in (
        (["-c"], ".o"),
        (["--emit=dylib"], ".dylib"),
        (["--emit=dylib", "--incremental"], "-incremental.dylib"),
    ):
        output = work / f"public-api{suffix}"
        rejected_native = invoke([
            compiler, public, "--std", stdlib, "--runtime-dir", runtime_dir,
            "--cc", os.environ.get("XTSC_CC", "clang"), *flags, "-o", output,
        ], env=env)
        assert rejected_native.returncode == 1 and not output.exists(), rejected_native
        diagnostic = json.loads(rejected_native.stdout)["diagnostics"][0]
        assert diagnostic["code"] == "unsupported_c_interface_export", diagnostic
    check_hidden_native_helper(compiler, work, stdlib, runtime_dir, env)
    print(f"Verified structural interfaces with {label}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--compiler", type=Path)
    source.add_argument("--bundle", type=Path, help="verify stage2 and stage3 from a bootstrap bundle")
    args = parser.parse_args()

    env = dict(os.environ)
    env.pop("XTSC_CACHE_DIR", None)
    with tempfile.TemporaryDirectory(prefix="xts-interface-verify-") as temporary:
        directory = Path(temporary)
        env["TMPDIR"] = temporary
        if args.bundle:
            bundle = args.bundle.resolve()
            stage2, stage3 = bundle_compilers(bundle)
            sources = bundle / "sources"
            stdlib = sources / "stdlib/std.xts"
            runtime_dir = sources / "src"
            verify(stage2, directory, "stage2", stdlib, runtime_dir, env)
            verify(stage3, directory, "stage3", stdlib, runtime_dir, env)
        else:
            verify(
                args.compiler.resolve(),
                directory,
                "compiler",
                ROOT / "stdlib/std.xts",
                ROOT / "src",
                env,
            )


if __name__ == "__main__":
    main()
