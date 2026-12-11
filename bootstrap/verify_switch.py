#!/usr/bin/env python3
"""Run end-to-end acceptance checks for exhaustive discriminated-union switch."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from textwrap import dedent

from bootstrap import ROOT
from self_host import bundle_compilers


DEFAULT_COMPILER = ROOT / "target/release/xtsc"
RUN_TIMEOUT = 180
CHECK_TIMEOUT = 30

DIAGNOSTIC_NUMBERS = {
    "unknown_union_tag": 28,
    "invalid_switch_selector": 79,
    "invalid_switch_case": 80,
    "duplicate_switch_case": 81,
    "non_exhaustive_switch": 82,
    "unreachable_switch_default": 83,
    "invalid_switch_default": 84,
}
NUMBER_TO_NAME = {number: name for name, number in DIAGNOSTIC_NUMBERS.items()}


class VerificationFailure(Exception):
    pass


@dataclass(frozen=True)
class Compiler:
    label: str
    path: Path


@dataclass(frozen=True)
class PositiveCase:
    name: str
    files: tuple[tuple[str, str], ...]
    entry: str
    expected_stdout: bytes
    expected_exit_code: int


@dataclass(frozen=True)
class NegativeCase:
    name: str
    files: tuple[tuple[str, str], ...]
    expected_code: str
    anchor: str
    exact_column: bool
    anchor_occurrence: int = 1
    entry: str = "main.xts"


def source(text):
    return dedent(text).strip("\n") + "\n"


def single_file(text):
    return (("main.xts", source(text)),)


POSITIVE_CASES = (
    PositiveCase(
        name="boolean_discriminant",
        files=(
            ("result.xts", source('''
            export type Result =
              | { readonly ready: false; code: u32; }
              | { readonly ready: true; bytes: u32; };

            export fn result(ok: boolean): Result {
              if ok { return { ready: true, bytes: 42 }; }
              return { ready: false, code: 7 };
            }
            ''')),
            ("main.xts", source('''
            import * as std from "std";
            import { Result, result } from "./result";

            fn guarded(value: Result): u32 {
              if !value.ready { return value.code; }
              return value.bytes;
            }

            fn described(value: Result): u32 {
              switch (value.ready) {
                case (false): { return value.code; }
                case true: { return value.bytes; }
              }
            }

            fn main(): i32 {
              const good = result(true);
              const bad = result(false);
              if (true == good.ready && good.bytes == 42) { std.println(guarded(good)); }
              if (bad.ready) || bad.code == 7 { std.println(guarded(bad)); }
              if (good).ready && good.bytes == 42 { std.println(described(good)); }
              else if !bad.ready { return 1; }
              std.println(described(bad));
              std.println(result(true).ready);
              return 0;
            }
            ''')),
        ),
        entry="main.xts",
        expected_stdout=b"42\n7\n42\n7\ntrue\n",
        expected_exit_code=0,
    ),
    PositiveCase(
        name="exhaustive_without_default",
        files=single_file(
            """
            import * as std from "std";

            type Value =
              | { kind: "int"; amount: u32; }
              | { kind: "none"; }
              | { kind: "text"; text: string; };

            fn describe(value: Value): string {
              switch (value.kind) {
                case "int": {
                  return "number";
                }
                case "none": {
                  return "empty";
                }
                case "text": {
                  return "words";
                }
              }
            }

            fn main(): i32 {
              const number: Value = { kind: "int", amount: 42 };
              const empty: Value = { kind: "none" };
              std.println(describe(number));
              std.println(describe(empty));
              return 0;
            }
            """
        ),
        entry="main.xts",
        expected_stdout=b"number\nempty\n",
        expected_exit_code=0,
    ),
    PositiveCase(
        name="partial_cases_with_default",
        files=single_file(
            """
            import * as std from "std";

            type Value =
              | { kind: "first"; }
              | { kind: "second"; }
              | { kind: "other"; };

            fn describe(value: Value): string {
              switch (value.kind) {
                case "first": {
                  return "first";
                }
                case "second": {
                  return "second";
                }
                default: {
                  return "default";
                }
              }
            }

            fn main(): i32 {
              const first: Value = { kind: "first" };
              const other: Value = { kind: "other" };
              std.println(describe(first));
              std.println(describe(other));
              return 0;
            }
            """
        ),
        entry="main.xts",
        expected_stdout=b"first\ndefault\n",
        expected_exit_code=0,
    ),
    PositiveCase(
        name="payload_narrowing",
        files=single_file(
            """
            import * as std from "std";

            type Value =
              | { kind: "int"; amount: u32; }
              | { kind: "none"; };

            fn read(value: Value): u32 {
              switch (value.kind) {
                case "int": {
                  return value.amount;
                }
                case "none": {
                  return 0;
                }
              }
            }

            fn main(): i32 {
              const present: Value = { kind: "int", amount: 41 };
              const absent: Value = { kind: "none" };
              std.println(read(present) + 1);
              std.println(read(absent));
              return 0;
            }
            """
        ),
        entry="main.xts",
        expected_stdout=b"42\n0\n",
        expected_exit_code=0,
    ),
    PositiveCase(
        name="guaranteed_exit_and_program_status",
        files=single_file(
            """
            type Value =
              | { kind: "accepted"; }
              | { kind: "rejected"; };

            fn choose(value: Value): u32 {
              switch (value.kind) {
                case "accepted": {
                  return 37;
                }
                case "rejected": {
                  return 1;
                }
              }
            }

            fn main(): i32 {
              const value: Value = { kind: "accepted" };
              if (choose(value) == 37) {
                return 37;
              }
              return 1;
            }
            """
        ),
        entry="main.xts",
        expected_stdout=b"",
        expected_exit_code=37,
    ),
    PositiveCase(
        name="automatic_case_exit",
        files=single_file(
            """
            import * as std from "std";

            type Value =
              | { kind: "first"; }
              | { kind: "second"; };

            fn score(value: Value): u32 {
              let total: u32 = 10;
              switch (value.kind) {
                case "first": {
                  total = total + 2;
                }
                case "second": {
                  total = total + 20;
                }
              }
              total = total + 100;
              return total;
            }

            fn main(): i32 {
              const first: Value = { kind: "first" };
              const second: Value = { kind: "second" };
              std.println(score(first));
              std.println(score(second));
              return 0;
            }
            """
        ),
        entry="main.xts",
        expected_stdout=b"112\n130\n",
        expected_exit_code=0,
    ),
    PositiveCase(
        name="nested_switch",
        files=single_file(
            """
            import * as std from "std";

            type Inner =
              | { kind: "one"; }
              | { kind: "two"; };

            type Outer =
              | { kind: "wrapped"; inner: Inner; }
              | { kind: "empty"; };

            fn label(value: Outer): u32 {
              switch (value.kind) {
                case "wrapped": {
                  const inner: Inner = value.inner;
                  switch (inner.kind) {
                    case "one": {
                      return 11;
                    }
                    case "two": {
                      return 22;
                    }
                  }
                }
                case "empty": {
                  return 33;
                }
              }
            }

            fn main(): i32 {
              const one: Outer = {
                kind: "wrapped",
                inner: { kind: "one" },
              };
              const two: Outer = {
                kind: "wrapped",
                inner: { kind: "two" },
              };
              const empty: Outer = { kind: "empty" };
              std.println(label(one));
              std.println(label(two));
              std.println(label(empty));
              return 0;
            }
            """
        ),
        entry="main.xts",
        expected_stdout=b"11\n22\n33\n",
        expected_exit_code=0,
    ),
    PositiveCase(
        name="cross_module_union",
        files=(
            (
                "packets.xts",
                source(
                    """
                    export type Packet =
                      | { kind: "data"; value: u32; }
                      | { kind: "end"; };
                    """
                ),
            ),
            (
                "main.xts",
                source(
                    """
                    import * as std from "std";
                    import { Packet } from "./packets.xts";

                    fn unwrap(packet: Packet): u32 {
                      switch (packet.kind) {
                        case "data": {
                          return packet.value;
                        }
                        case "end": {
                          return 99;
                        }
                      }
                    }

                    fn main(): i32 {
                      const data: Packet = { kind: "data", value: 7 };
                      const end: Packet = { kind: "end" };
                      std.println(unwrap(data));
                      std.println(unwrap(end));
                      return 0;
                    }
                    """
                ),
            ),
        ),
        entry="main.xts",
        expected_stdout=b"7\n99\n",
        expected_exit_code=0,
    ),
    PositiveCase(
        name="unicode_case_labels",
        files=single_file(
            """
            import * as std from "std";

            type State =
              | { kind: "整数"; value: u32; }
              | { kind: "无"; }
              | { kind: "完成😀"; };

            fn printState(state: State): void {
              switch (state.kind) {
                case "整数": {
                  std.println("整数");
                }
                case "无": {
                  std.println("无");
                }
                case "完成😀": {
                  std.println("完成😀");
                }
              }
            }

            fn main(): i32 {
              const number: State = { kind: "整数", value: 1 };
              const none: State = { kind: "无" };
              const done: State = { kind: "完成😀" };
              printState(number);
              printState(none);
              printState(done);
              return 0;
            }
            """
        ),
        entry="main.xts",
        expected_stdout="整数\n无\n完成😀\n".encode(),
        expected_exit_code=0,
    ),
)


NEGATIVE_CASES = (
    NegativeCase(
        name="selector_non_union",
        files=single_file(
            """
            type State = { kind: string; };

            fn read(state: State): u32 {
              switch (state.kind) {
                case "ready": {
                  return 1;
                }
              }
            }

            fn main(): i32 {
              return 0;
            }
            """
        ),
        expected_code="invalid_switch_selector",
        anchor="state.kind",
        exact_column=True,
    ),
    NegativeCase(
        name="selector_mutable_binding",
        files=single_file(
            """
            type State =
              | { kind: "ready"; }
              | { kind: "waiting"; };

            fn read(): u32 {
              let state: State = { kind: "ready" };
              switch (state.kind) {
                case "ready": {
                  return 1;
                }
                case "waiting": {
                  return 2;
                }
              }
            }

            fn main(): i32 {
              return 0;
            }
            """
        ),
        expected_code="invalid_switch_selector",
        anchor="state.kind",
        exact_column=True,
    ),
    NegativeCase(
        name="selector_not_discriminant",
        files=single_file(
            """
            type State =
              | { kind: "ready"; payload: u32; }
              | { kind: "waiting"; payload: u32; };

            fn read(state: State): u32 {
              switch (state.payload) {
                default: {
                  return 0;
                }
              }
            }

            fn main(): i32 {
              return 0;
            }
            """
        ),
        expected_code="invalid_switch_selector",
        anchor="state.payload",
        exact_column=True,
    ),
    NegativeCase(
        name="selector_nested_field",
        files=single_file(
            """
            type Inner = { kind: string; };
            type State =
              | { kind: "ready"; inner: Inner; }
              | { kind: "waiting"; inner: Inner; };

            fn read(value: State): u32 {
              switch (value.inner.kind) {
                default: {
                  return 0;
                }
              }
            }

            fn main(): i32 {
              return 0;
            }
            """
        ),
        expected_code="invalid_switch_selector",
        anchor="value.inner.kind",
        exact_column=True,
    ),
    NegativeCase(
        name="selector_missing_member",
        files=single_file(
            """
            type State =
              | { kind: "ready"; }
              | { kind: "waiting"; };

            fn read(value: State): u32 {
              switch (value.missing.kind) {
                default: {
                  return 0;
                }
              }
            }

            fn main(): i32 {
              return 0;
            }
            """
        ),
        expected_code="invalid_switch_selector",
        anchor="value.missing.kind",
        exact_column=True,
    ),
    NegativeCase(
        name="case_label_not_string",
        files=single_file(
            """
            type State =
              | { kind: "ready"; }
              | { kind: "waiting"; };

            fn read(state: State): u32 {
              switch (state.kind) {
                case 1: {
                  return 1;
                }
                case "waiting": {
                  return 2;
                }
              }
            }

            fn main(): i32 {
              return 0;
            }
            """
        ),
        expected_code="invalid_switch_case",
        anchor="1:",
        exact_column=True,
    ),
    NegativeCase(
        name="unknown_union_tag",
        files=single_file(
            """
            type State =
              | { kind: "ready"; }
              | { kind: "waiting"; };

            fn read(state: State): u32 {
              switch (state.kind) {
                case "missing": {
                  return 1;
                }
                default: {
                  return 2;
                }
              }
            }

            fn main(): i32 {
              return 0;
            }
            """
        ),
        expected_code="unknown_union_tag",
        anchor='"missing"',
        exact_column=True,
    ),
    NegativeCase(
        name="duplicate_switch_case",
        files=single_file(
            """
            type State =
              | { kind: "first"; }
              | { kind: "second"; };

            fn read(state: State): u32 {
              switch (state.kind) {
                case "first": {
                  return 1;
                }
                case "second": {
                  return 2;
                }
                case "first": {
                  return 3;
                }
              }
            }

            fn main(): i32 {
              return 0;
            }
            """
        ),
        expected_code="duplicate_switch_case",
        anchor='"first"',
        exact_column=True,
        anchor_occurrence=3,
    ),
    NegativeCase(
        name="non_exhaustive_without_default",
        files=single_file(
            """
            type State =
              | { kind: "first"; }
              | { kind: "second"; };

            fn read(state: State): void {
              switch (state.kind) {
                case "first": {
                  return;
                }
              }
            }

            fn main(): i32 {
              return 0;
            }
            """
        ),
        expected_code="non_exhaustive_switch",
        anchor="switch (state.kind)",
        exact_column=True,
    ),
    NegativeCase(
        name="unreachable_switch_default",
        files=single_file(
            """
            type State =
              | { kind: "first"; }
              | { kind: "second"; };

            fn read(state: State): void {
              switch (state.kind) {
                case "first": {
                  return;
                }
                case "second": {
                  return;
                }
                default: {
                  return;
                }
              }
            }

            fn main(): i32 {
              return 0;
            }
            """
        ),
        expected_code="unreachable_switch_default",
        anchor="default:",
        exact_column=True,
    ),
    NegativeCase(
        name="misplaced_switch_default",
        files=single_file(
            """
            type State =
              | { kind: "first"; }
              | { kind: "second"; };

            fn read(state: State): void {
              switch (state.kind) {
                default: {
                  return;
                }
                case "first": {
                  return;
                }
                case "second": {
                  return;
                }
              }
            }

            fn main(): i32 {
              return 0;
            }
            """
        ),
        expected_code="invalid_switch_default",
        anchor="default:",
        exact_column=True,
    ),
    NegativeCase(
        name="duplicate_switch_default",
        files=single_file(
            """
            type State =
              | { kind: "first"; }
              | { kind: "second"; }
              | { kind: "third"; };

            fn read(state: State): void {
              switch (state.kind) {
                case "first": {
                  return;
                }
                default: {
                  return;
                }
                default: {
                  return;
                }
              }
            }

            fn main(): i32 {
              return 0;
            }
            """
        ),
        expected_code="invalid_switch_default",
        anchor="default:",
        exact_column=True,
        anchor_occurrence=1,
    ),
)


def file_digest(data):
    return hashlib.sha256(data).hexdigest()


def output_tail(result):
    output = result.stderr or result.stdout
    return output[-2000:].decode("utf-8", errors="replace").strip()


def run_process(command, env, timeout):
    try:
        return subprocess.run(
            command,
            cwd=ROOT,
            env=env,
            capture_output=True,
            timeout=timeout,
        )
    except OSError as error:
        raise VerificationFailure(f"cannot execute {command[0]}: {error}") from error
    except subprocess.TimeoutExpired as error:
        raise VerificationFailure(
            f"command timed out after {timeout}s: {' '.join(map(str, command))}"
        ) from error


def write_case_files(directory, kind, case):
    case_directory = directory / f"{kind}-{case.name}"
    case_directory.mkdir()
    for filename, text in case.files:
        path = case_directory / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return case_directory


def code_number(diagnostic):
    if not isinstance(diagnostic, dict):
        return None
    code = diagnostic.get("code")
    if type(code) is int:
        return code
    if isinstance(code, str):
        if code in DIAGNOSTIC_NUMBERS:
            return DIAGNOSTIC_NUMBERS[code]
        if code.isdecimal():
            return int(code)
    return None


def describe_code(diagnostic):
    code = diagnostic.get("code") if isinstance(diagnostic, dict) else diagnostic
    number = code_number(diagnostic)
    if number in NUMBER_TO_NAME:
        return f"{NUMBER_TO_NAME[number]}({number})"
    return repr(code)


def diagnostic_path(value):
    path = Path(value)
    if not path.is_absolute():
        path = ROOT / path
    return path.resolve()


def source_position(text, offset):
    prefix = text[:offset]
    line = prefix.count("\n") + 1
    last_newline = prefix.rfind("\n")
    column = offset - last_newline
    return line, column


def anchored_position(case):
    entry_source = dict(case.files)[case.entry]
    offset = -1
    search_from = 0
    for _ in range(case.anchor_occurrence):
        offset = entry_source.find(case.anchor, search_from)
        if offset < 0:
            raise VerificationFailure(
                f"fixture {case.name} does not contain anchor {case.anchor!r} "
                f"occurrence {case.anchor_occurrence}"
            )
        search_from = offset + len(case.anchor)
    return entry_source, offset, *source_position(entry_source, offset)


def validate_diagnostic(case, case_directory, diagnostic):
    expected_number = DIAGNOSTIC_NUMBERS[case.expected_code]
    if code_number(diagnostic) != expected_number:
        raise VerificationFailure(
            f"expected {case.expected_code}({expected_number}), got {describe_code(diagnostic)}"
        )

    expected_path = (case_directory / case.entry).resolve()
    for field in ("path", "line", "column", "endLine", "endColumn"):
        if field not in diagnostic:
            raise VerificationFailure(f"diagnostic is missing position field {field!r}")
    if not isinstance(diagnostic["path"], str) or not diagnostic["path"]:
        raise VerificationFailure("diagnostic path is not a non-empty string")
    for field in ("line", "column", "endLine", "endColumn"):
        if type(diagnostic[field]) is not int:
            raise VerificationFailure(f"diagnostic {field} is not an integer: {diagnostic[field]!r}")

    actual_path = diagnostic_path(diagnostic["path"])
    if actual_path != expected_path:
        raise VerificationFailure(
            f"diagnostic path {actual_path} does not match {expected_path}"
        )

    entry_source, _, expected_line, expected_column = anchored_position(case)
    line = diagnostic["line"]
    column = diagnostic["column"]
    end_line = diagnostic["endLine"]
    end_column = diagnostic["endColumn"]
    if line != expected_line:
        raise VerificationFailure(
            f"diagnostic position {line}:{column}-{end_line}:{end_column} "
            f"does not match line {expected_line} at {case.anchor!r}"
        )

    source_lines = entry_source.splitlines()
    if line < 1 or line > len(source_lines):
        raise VerificationFailure(f"diagnostic line {line} is outside the source")
    if column < 1 or column > len(source_lines[line - 1]) + 1:
        raise VerificationFailure(
            f"diagnostic column {column} is outside source line {line}"
        )
    if case.exact_column and column != expected_column:
        raise VerificationFailure(
            f"diagnostic position {line}:{column}-{end_line}:{end_column} "
            f"does not match {expected_line}:{expected_column} at {case.anchor!r}"
        )
    if end_line < line or (end_line == line and end_column < column):
        raise VerificationFailure(
            f"diagnostic end position {end_line}:{end_column} precedes "
            f"start position {line}:{column}"
        )
    if end_line < 1 or end_line > len(source_lines):
        raise VerificationFailure(f"diagnostic endLine {end_line} is outside the source")
    if end_column < 1 or end_column > len(source_lines[end_line - 1]) + 1:
        raise VerificationFailure(
            f"diagnostic endColumn {end_column} is outside source line {end_line}"
        )

    return {
        "code": case.expected_code,
        "number": expected_number,
        "path": str(actual_path),
        "line": line,
        "column": column,
        "endLine": end_line,
        "endColumn": end_column,
    }


def validate_run(result, expected_stdout, expected_exit_code):
    if result.returncode != expected_exit_code:
        raise VerificationFailure(
            f"expected exit {expected_exit_code}, got {result.returncode}; "
            f"output={output_tail(result)!r}"
        )
    if result.stdout != expected_stdout:
        raise VerificationFailure(
            f"expected stdout {expected_stdout!r}, got {result.stdout!r}"
        )
    if result.stderr:
        raise VerificationFailure(
            f"expected empty stderr, got {result.stderr!r}"
        )


def check_negative(tool, case, case_directory, env):
    entry = case_directory / case.entry
    result = run_process(
        [tool.path, entry, "--check", "--json"],
        env,
        CHECK_TIMEOUT,
    )
    if result.returncode != 1:
        raise VerificationFailure(
            f"expected diagnostic exit 1, got {result.returncode}; "
            f"output={output_tail(result)!r}"
        )
    if result.stderr:
        raise VerificationFailure(
            f"expected JSON on stdout with empty stderr, got {result.stderr!r}"
        )
    try:
        payload = json.loads(result.stdout)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise VerificationFailure(
            f"invalid check JSON: {error}; stdout={result.stdout[:1000]!r}"
        ) from error
    if not isinstance(payload, dict):
        raise VerificationFailure(f"check JSON is not an object: {payload!r}")
    if (
        type(payload.get("version")) is not int
        or payload.get("version") != 1
        or payload.get("success") is not False
    ):
        raise VerificationFailure(
            f"unexpected check envelope: version={payload.get('version')!r}, "
            f"success={payload.get('success')!r}"
        )
    diagnostics = payload.get("diagnostics")
    if not isinstance(diagnostics, list):
        raise VerificationFailure("check JSON diagnostics is not an array")

    expected_number = DIAGNOSTIC_NUMBERS[case.expected_code]
    matching = [item for item in diagnostics if code_number(item) == expected_number]
    if not matching:
        actual = ", ".join(describe_code(item) for item in diagnostics) or "none"
        raise VerificationFailure(
            f"expected {case.expected_code}({expected_number}), got {actual}"
        )
    return validate_diagnostic(case, case_directory, matching[0])


def verify_positive(case, tool, reference, case_directory, env, cc):
    entry = case_directory / case.entry
    command = [tool.path, "run", entry, "--cc", cc, "--no-cache"]
    result = run_process(command, env, RUN_TIMEOUT)
    validate_run(result, case.expected_stdout, case.expected_exit_code)

    if reference is not None:
        reference_command = [reference.path, *command[1:]]
        reference_result = run_process(reference_command, env, RUN_TIMEOUT)
        validate_run(
            reference_result,
            case.expected_stdout,
            case.expected_exit_code,
        )
        if (
            result.returncode != reference_result.returncode
            or result.stdout != reference_result.stdout
        ):
            raise VerificationFailure(
                "candidate and reference differ: "
                f"candidate=({result.returncode}, {result.stdout!r}), "
                f"reference=({reference_result.returncode}, {reference_result.stdout!r})"
            )

    message = (
        f"PASS positive/{case.name} compiler={tool.label} "
        f"exit={result.returncode} stdout={result.stdout!r}"
    )
    if reference is not None:
        message += " reference=match"
    print(message, flush=True)
    return {
        "kind": "positive",
        "name": case.name,
        "compiler": tool.label,
        "compilerPath": str(tool.path),
        "exitCode": result.returncode,
        "stdoutSha256": file_digest(result.stdout),
        "stdout": result.stdout.decode("utf-8", errors="replace"),
        "referenceMatched": reference is not None,
    }


def verify_negative(case, tool, reference, case_directory, env):
    diagnostic = check_negative(tool, case, case_directory, env)
    if reference is not None:
        reference_diagnostic = check_negative(reference, case, case_directory, env)
        if diagnostic != reference_diagnostic:
            raise VerificationFailure(
                "candidate and reference diagnostic positions differ: "
                f"candidate={diagnostic!r}, reference={reference_diagnostic!r}"
            )

    print(
        f"PASS negative/{case.name} compiler={tool.label} "
        f"code={case.expected_code}({diagnostic['number']}) "
        f"position={case.entry}:{diagnostic['line']}:{diagnostic['column']}"
        + (" reference=match" if reference is not None else ""),
        flush=True,
    )
    return {
        "kind": "negative",
        "name": case.name,
        "compiler": tool.label,
        "compilerPath": str(tool.path),
        **diagnostic,
        "referenceMatched": reference is not None,
    }


def parse_arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument(
        "--compiler",
        type=Path,
        help="compiler under test (default: target/release/xtsc)",
    )
    source.add_argument(
        "--bundle",
        type=Path,
        help="verified bootstrap bundle whose stage2 and stage3 compilers are tested",
    )
    parser.add_argument(
        "--reference",
        type=Path,
        help="Rust reference compiler used for success, failure, stdout and diagnostic parity",
    )
    parser.add_argument(
        "--report",
        type=Path,
        help="write a JSON report to this path (success is false on failure)",
    )
    args = parser.parse_args(argv)
    if args.compiler is None and args.bundle is None:
        args.compiler = DEFAULT_COMPILER
    return args


def compiler_set(args):
    if args.bundle is not None:
        bundle = args.bundle.resolve()
        try:
            stage2, stage3 = bundle_compilers(bundle)
        except (OSError, ValueError, json.JSONDecodeError) as error:
            raise VerificationFailure(f"cannot verify bundle {bundle}: {error}") from error
        return [Compiler("stage2", stage2), Compiler("stage3", stage3)]
    return [Compiler("compiler", args.compiler.resolve())]


def write_report(path, report):
    try:
        path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    except OSError as error:
        raise VerificationFailure(f"cannot write report {path}: {error}") from error


def main(argv=None):
    args = parse_arguments(argv)
    try:
        tools = compiler_set(args)
        reference = (
            Compiler("reference", args.reference.resolve())
            if args.reference is not None
            else None
        )
        clang_name = os.environ.get("XTSC_CC", "clang")
        clang = shutil.which(clang_name)
        if clang is None:
            raise VerificationFailure(
                f"cannot locate Clang {clang_name!r}; put it on PATH or set XTSC_CC"
            )
        clang = str(Path(clang).resolve())

        for tool in tools:
            if not tool.path.is_file():
                raise VerificationFailure(
                    f"{tool.label} compiler does not exist: {tool.path}"
                )
        if reference is not None and not reference.path.is_file():
            raise VerificationFailure(
                f"reference compiler does not exist: {reference.path}"
            )

        print(f"clang={clang}", flush=True)
        for tool in tools:
            print(f"{tool.label}={tool.path}", flush=True)
        if reference is not None:
            print(f"reference={reference.path}", flush=True)

        with tempfile.TemporaryDirectory(prefix="xts-switch-verify-") as temporary:
            directory = Path(temporary).resolve()
            env = dict(os.environ)
            env.pop("XTSC_CACHE_DIR", None)
            env["TMPDIR"] = str(directory)

            prepared_positive = [
                (case, write_case_files(directory, "positive", case))
                for case in POSITIVE_CASES
            ]
            prepared_negative = [
                (case, write_case_files(directory, "negative", case))
                for case in NEGATIVE_CASES
            ]

            results = []
            failures = []
            for tool in tools:
                for case, case_directory in prepared_positive:
                    try:
                        results.append(
                            verify_positive(
                                case,
                                tool,
                                reference,
                                case_directory,
                                env,
                                clang,
                            )
                        )
                    except VerificationFailure as error:
                        failures.append({
                            "compiler": tool.label,
                            "compilerPath": str(tool.path),
                            "kind": "positive",
                            "name": case.name,
                            "error": str(error),
                        })
                        print(
                            f"FAIL positive/{case.name} compiler={tool.label}: {error}",
                            file=sys.stderr,
                            flush=True,
                        )
                for case, case_directory in prepared_negative:
                    try:
                        results.append(
                            verify_negative(case, tool, reference, case_directory, env)
                        )
                    except VerificationFailure as error:
                        failures.append({
                            "compiler": tool.label,
                            "compilerPath": str(tool.path),
                            "kind": "negative",
                            "name": case.name,
                            "error": str(error),
                        })
                        print(
                            f"FAIL negative/{case.name} compiler={tool.label}: {error}",
                            file=sys.stderr,
                            flush=True,
                        )

        positive_count = len(POSITIVE_CASES) * len(tools)
        negative_count = len(NEGATIVE_CASES) * len(tools)
        report = {
            "version": 1,
            "success": not failures,
            "clang": clang,
            "compilers": [
                {"label": tool.label, "path": str(tool.path)}
                for tool in tools
            ],
            "reference": (
                {"label": reference.label, "path": str(reference.path)}
                if reference is not None
                else None
            ),
            "positiveCases": positive_count,
            "negativeCases": negative_count,
            "passedCases": len(results),
            "failedCases": len(failures),
            "results": results,
            "failures": failures,
        }

        if failures:
            if args.report is not None:
                write_report(args.report.resolve(), report)
                print(f"FAIL report={args.report.resolve()}", file=sys.stderr, flush=True)
            total = positive_count + negative_count
            raise VerificationFailure(
                f"{len(failures)} of {total} case checks failed"
            )

        summary = (
            f"PASS verify_switch: {positive_count} positive and "
            f"{negative_count} negative cases across {len(tools)} compiler(s)"
        )
        if reference is not None:
            summary += "; Rust reference parity matched"
        print(summary, flush=True)

        if args.report is not None:
            write_report(args.report.resolve(), report)
            print(f"PASS report={args.report.resolve()}", flush=True)
        return 0
    except VerificationFailure as error:
        print(f"FAIL verify_switch: {error}", file=sys.stderr, flush=True)
        return 1
    except OSError as error:
        print(f"FAIL verify_switch: filesystem error: {error}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
