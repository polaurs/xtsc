#!/usr/bin/env python3
"""Verify the XTS fmt and lint subcommands with fixed source cases."""

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

from bootstrap import ROOT
from self_host import bundle_compilers


MESSY = (
    "\n\nfn main(): i32 {\r\n"
    "\tif (true) {  \r\n"
    "        const text = `keep  \n"
    "  this`;   \r\n"
    "    }\r\n"
    "\r\n"
    "\r\n"
    "  return 0;\r\n"
    "}"
)

FORMATTED = (
    "fn main(): i32 {\n"
    "  if (true) {\n"
    "        const text = `keep  \n"
    "  this`;   \n"
    "  }\n"
    "\n"
    "  return 0;\n"
    "}\n"
)

BARE_IF = (
    "fn choose(ready: boolean, count: u32): u32 {\n"
    "if!ready||count<2{\n"
    "return 0;\n"
    "} else if(ready)&&count>=3{\n"
    "return 1;\n"
    "} else if (count==2) return 2;\n"
    "else return 3;\n"
    "}\n"
)

BARE_IF_FORMATTED = (
    "fn choose(ready: boolean, count: u32): u32 {\n"
    "  if !ready || count < 2 {\n"
    "    return 0;\n"
    "  } else if (ready) && count >= 3 {\n"
    "    return 1;\n"
    "  } else if (count == 2) return 2;\n"
    "  else return 3;\n"
    "}\n"
)

PROTECTED = (
    "fn main(): i32 {\n"
    "  const text = `first\n"
    "\n"
    "third`;\n"
    "  /*\n"
    "\n"
    "  */\n"
    "  return 0;\n"
    "}\n"
)

STYLE = "fn main(): i32 {  \n\treturn 0;\n}\n\n\n"

BAD_SYNTAX = "fn main(: i32 {\n  return 0;\n}\n"

TAB_INDENT = "fn main(): i32 {\n\t return 0;\n}\n"

CRLF = "fn main(): i32 {\r\n  return 0;\r\n}\r\n"

UNICODE_TEMPLATE = "fn output(): string {\n  return `中文😀`;\n}\n"

TEMPLATE_BOUNDARIES = (
    "fn output(n: i32): string {\n"
    "  let interpolation=`raw line\n"
    "${n+1}`;\n"
    "  let plain = `another line\n"
    "`;\n"
    "  return interpolation + plain;\n"
    "}\n"
)

LINE_COMMENT_MARKER = (
    "fn main(): i32 {\n"
    "        // prose with /* marker\n"
    "      /// docs with /* closed marker */\n"
    "        let value: u32 = 0;\n"
    "        return 0;\n"
    "}\n"
)

LINE_COMMENT_FORMATTED = (
    "fn main(): i32 {\n"
    "  // prose with /* marker\n"
    "  /// docs with /* closed marker */\n"
    "  let value: u32 = 0;\n"
    "  return 0;\n"
    "}\n"
)

REAL_COMMENT_AFTER_MARKER = (
    "fn main(): i32 {\n"
    "  // prose with /* marker\n"
    "  /*\n"
    "        preserved\n"
    "  */\n"
    "  return 0;\n"
    "}\n"
)

OPERATOR_SPACING = (
    "type Box={ value: u32; };\n"
    "fn score(values: Slice<Ptr<u32>>, a: i32, b: i32): i32 {\n"
    "  let n:i32=a+\t b*-2;\n"
    "  let bits:u32=1<<2|3;\n"
    "  n=n>>1;\n"
    "  if (n>=0&&n!= b) {\n"
    "    n=n+1; // 中文 a+b\n"
    "  }\n"
    "  n = n\n"
    "  +1;\n"
    "  let text=`keep a+b  ${a+b}`;\n"
    "  let comment=1/* keep a+b */+2;\n"
    '  let literal = "a=b+c";\n'
    "  unsafe(()=>{ ptrWrite(nullPtr() as Ptr<i32>,n); });\n"
    "  return n;\n"
    "}\n"
    'type Choice = { tag: "one"; }|{ tag: "two"; };\n'
)

OPERATORS_FORMATTED = (
    "type Box = { value: u32; };\n"
    "fn score(values: Slice<Ptr<u32>>, a: i32, b: i32): i32 {\n"
    "  let n: i32 = a + b * -2;\n"
    "  let bits: u32 = 1 << 2 | 3;\n"
    "  n = n >> 1;\n"
    "  if (n >= 0 && n != b) {\n"
    "    n = n + 1; // 中文 a+b\n"
    "  }\n"
    "  n = n\n"
    "  + 1;\n"
    "  let text=`keep a+b  ${a+b}`;\n"
    "  let comment=1/* keep a+b */+2;\n"
    '  let literal = "a=b+c";\n'
    "  unsafe(() => { ptrWrite(nullPtr() as Ptr<i32>, n); });\n"
    "  return n;\n"
    "}\n"
    'type Choice = { tag: "one"; }|{ tag: "two"; };\n'
)


def run(command, input_bytes=None):
    return subprocess.run(
        command,
        cwd=ROOT,
        input=input_bytes,
        capture_output=True,
        timeout=60,
    )


def lint_json(compiler, source):
    result = run([compiler, "lint", "--json", source])
    return result, json.loads(result.stdout)


def verify_operator_spacing(compiler, stage):
    source = stage / "operators.xts"
    # Preserve the exact line endings being tested, including on Windows.
    source.write_bytes(OPERATOR_SPACING.encode())

    checked = run([compiler, "fmt", "--check", source])
    assert checked.returncode == 1 and not checked.stderr, checked
    assert source.read_text(encoding="utf-8") == OPERATOR_SPACING

    lint, report = lint_json(compiler, source)
    assert lint.returncode == 1 and not lint.stderr, lint
    diagnostics = report["diagnostics"]
    operators = "lint/operator-spacing"
    punctuation = "lint/punctuation-spacing"
    assert [(issue["line"], issue["code"]) for issue in diagnostics] == [
        (1, operators), (3, operators), (3, punctuation), (4, operators), (4, punctuation),
        (5, operators), (6, operators), (7, operators), (10, operators), (14, punctuation),
    ], diagnostics
    for issue in diagnostics:
        line = OPERATOR_SPACING.splitlines()[issue["line"] - 1]
        assert issue["severity"] == "warning", issue
        expected = "normalize inline punctuation spacing" if issue["code"] == punctuation else "use one space on each side of inline operators"
        assert issue["message"] == expected, issue
        assert issue["column"] == len(line) - len(line.lstrip()) + 1, issue
        assert issue["endLine"] == issue["line"] and issue["endColumn"] == len(line) + 1, issue

    formatted = run([compiler, "fmt", "--stdin"], OPERATOR_SPACING.encode())
    assert formatted.returncode == 0 and not formatted.stderr, formatted
    assert formatted.stdout == OPERATORS_FORMATTED.encode(), formatted.stdout
    assert run([compiler, "fmt", source]).returncode == 0
    assert source.read_text(encoding="utf-8") == OPERATORS_FORMATTED
    assert run([compiler, "fmt", "--check", source]).returncode == 0
    clean, report = lint_json(compiler, source)
    assert clean.returncode == 0 and report["diagnostics"] == [], report

    asserted = (
        "fn f(v?: boolean): boolean {\n"
        "  return v \t! ! == !v !||v!!=v || v!!==v;\n"
        "}\n"
    )
    expected = asserted.replace("v \t! ! == !v !||v!!=v || v!!==v", "v!! == !v! || v! != v || v! !== v")
    source.write_bytes(asserted.encode())
    lint, report = lint_json(compiler, source)
    issue, = report["diagnostics"]
    assert issue["code"] == "lint/operator-spacing" and "non-null assertion" in issue["message"], issue
    assert run([compiler, "fmt", source]).returncode == 0 and source.read_text() == expected
    assert run([compiler, "fmt", "--check", source]).returncode == 0

    source.write_bytes(b"fn run(a: i32): i32 {\r\n\t let n:i32=a+1;  \r\n  return n;\r\n}")
    mixed, report = lint_json(compiler, source)
    assert mixed.returncode == 1 and not mixed.stderr, mixed
    assert [issue["code"] for issue in report["diagnostics"]] == [
        "lint/line-ending",
        "lint/indentation",
        "lint/operator-spacing",
        "lint/punctuation-spacing",
        "lint/trailing-whitespace",
        "lint/final-newline",
    ], report

    source.write_bytes("fn run(): i32 {\n\t// 中文😀  \n  return 0;\n}\n".encode())
    unicode, report = lint_json(compiler, source)
    assert unicode.returncode == 1 and not unicode.stderr, unicode
    assert [issue["code"] for issue in report["diagnostics"]] == [
        "lint/indentation",
        "lint/trailing-whitespace",
    ], report
    assert all(
        issue["line"] == 2
        and issue["column"] == 2
        and issue["endLine"] == 2
        and issue["endColumn"] == 8
        for issue in report["diagnostics"]
    ), report


def verify_inline_punctuation(compiler, stage):
    source = stage / "inline.xts"
    before = (
        'import {Map   } from "collect";\n'
        "fn run(value :number){\n"
        "  const table = new Map<i32,number>();\n"
        "  for (let j:i32 = 0; j < 5; j++){\n"
        "    table.set(j ,value);\n"
        "  }\n"
        '  const text = "keep , : ){ and {}";\n'
        "}\n"
        "fn optional(value ? :i32): i32 | null{ return value; }\n"
    )
    after = (
        'import { Map } from "collect";\n'
        "fn run(value: number) {\n"
        "  const table = new Map<i32, number>();\n"
        "  for (let j: i32 = 0; j < 5; j++) {\n"
        "    table.set(j, value);\n"
        "  }\n"
        '  const text = "keep , : ){ and {}";\n'
        "}\n"
        "fn optional(value?: i32): i32 | null { return value; }\n"
    )
    source.write_bytes(before.encode())
    result, report = lint_json(compiler, source)
    assert result.returncode == 1 and not result.stderr, result
    assert [(issue["line"], issue["code"]) for issue in report["diagnostics"]] == [
        (line, "lint/punctuation-spacing") for line in [1, 2, 3, 4, 5, 9]
    ], report
    assert run([compiler, "fmt", "--check", source]).returncode == 1
    assert source.read_text() == before
    for text in (before, after):
        formatted = run([compiler, "fmt", "--stdin"], text.encode())
        assert formatted.returncode == 0 and formatted.stdout == after.encode(), formatted
    assert run([compiler, "fmt", source]).returncode == 0
    assert source.read_text() == after
    result, report = lint_json(compiler, source)
    assert result.returncode == 0 and report["diagnostics"] == [], report


def verify(compiler, directory, name):
    stage = directory / name
    stage.mkdir()
    verify_operator_spacing(compiler, stage)
    verify_inline_punctuation(compiler, stage)

    stdin_result = run([compiler, "fmt", "--stdin"], MESSY.encode())
    assert stdin_result.returncode == 0, stdin_result
    assert stdin_result.stdout == FORMATTED.encode(), stdin_result.stdout
    assert stdin_result.stderr == b"", stdin_result.stderr

    idempotent = run([compiler, "fmt", "--stdin"], FORMATTED.encode())
    assert idempotent.returncode == 0, idempotent
    assert idempotent.stdout == FORMATTED.encode(), idempotent.stdout
    assert idempotent.stderr == b"", idempotent.stderr

    for text in (BARE_IF, BARE_IF_FORMATTED):
        bare_if = run([compiler, "fmt", "--stdin"], text.encode())
        assert bare_if.returncode == 0 and not bare_if.stderr, bare_if
        assert bare_if.stdout == BARE_IF_FORMATTED.encode(), bare_if.stdout

    protected = run([compiler, "fmt", "--stdin"], PROTECTED.encode())
    assert protected.returncode == 0, protected
    assert protected.stdout == PROTECTED.encode(), protected.stdout
    assert protected.stderr == b"", protected.stderr

    line_comment = run([compiler, "fmt", "--stdin"], LINE_COMMENT_MARKER.encode())
    assert line_comment.returncode == 0, line_comment
    assert line_comment.stdout == LINE_COMMENT_FORMATTED.encode(), line_comment.stdout
    assert line_comment.stderr == b"", line_comment.stderr

    real_comment = run([compiler, "fmt", "--stdin"], REAL_COMMENT_AFTER_MARKER.encode())
    assert real_comment.returncode == 0, real_comment
    assert real_comment.stdout == REAL_COMMENT_AFTER_MARKER.encode(), real_comment.stdout
    assert real_comment.stderr == b"", real_comment.stderr

    unicode_template = run([compiler, "fmt", "--stdin"], UNICODE_TEMPLATE.encode())
    assert unicode_template.returncode == 0, unicode_template
    assert unicode_template.stdout == UNICODE_TEMPLATE.encode(), unicode_template.stdout
    assert unicode_template.stderr == b"", unicode_template.stderr

    template_boundaries = run([compiler, "fmt", "--stdin"], TEMPLATE_BOUNDARIES.encode())
    assert template_boundaries.returncode == 0 and not template_boundaries.stderr, template_boundaries
    assert template_boundaries.stdout == TEMPLATE_BOUNDARIES.encode(), template_boundaries.stdout

    source = stage / "messy.xts"
    source.write_bytes(MESSY.encode())

    checked = run([compiler, "fmt", "--check", source])
    assert checked.returncode == 1, checked
    assert checked.stdout == f"would format {source}\n".encode(), checked.stdout
    assert checked.stderr == b"", checked.stderr

    formatted = run([compiler, "fmt", source])
    assert formatted.returncode == 0, formatted
    assert formatted.stdout == f"formatted {source}\n".encode(), formatted.stdout
    assert formatted.stderr == b"", formatted.stderr
    assert source.read_bytes() == FORMATTED.encode(), source.read_bytes()

    stable = run([compiler, "fmt", "--check", source])
    assert stable.returncode == 0, stable
    assert stable.stdout == f"formatted {source}\n".encode(), stable.stdout
    assert stable.stderr == b"", stable.stderr

    atomic = stage / "atomic.xts"
    aliased = stage / "atomic-alias.xts"
    atomic.write_bytes(MESSY.encode())
    atomic.chmod(0o640)
    before = atomic.stat()
    os.link(atomic, aliased)
    atomic_result = run([compiler, "fmt", atomic])
    assert atomic_result.returncode == 0, atomic_result
    assert atomic_result.stdout == f"formatted {atomic}\n".encode(), atomic_result.stdout
    after = atomic.stat()
    assert after.st_ino != before.st_ino, (before, after)
    assert aliased.read_bytes() == MESSY.encode(), aliased.read_bytes()
    assert atomic.read_bytes() == FORMATTED.encode(), atomic.read_bytes()
    # chmod on Windows only controls the read-only bit.
    assert after.st_mode & 0o777 == before.st_mode & 0o777, (oct(before.st_mode), oct(after.st_mode))
    assert not list(stage.glob(".xtsc-fmt.*")), list(stage.glob(".xtsc-fmt.*"))

    style = stage / "style.xts"
    style.write_bytes(STYLE.encode())
    style_lint, report = lint_json(compiler, style)
    assert style_lint.returncode == 1, style_lint
    assert style_lint.stderr == b"", style_lint.stderr
    assert report["version"] == 1, report
    assert report["success"] is False, report
    codes = {diagnostic["code"] for diagnostic in report["diagnostics"]}
    assert {
        "lint/indentation",
        "lint/trailing-whitespace",
        "lint/blank-line",
    } <= codes, report
    assert all(diagnostic["severity"] == "warning" for diagnostic in report["diagnostics"]), report
    assert all(Path(diagnostic["path"]).resolve() == style.resolve() for diagnostic in report["diagnostics"]), report

    style_text = run([compiler, "lint", style])
    assert style_text.returncode == 1, style_text
    assert b"warning:" in style_text.stdout, style_text.stdout
    assert b"lint/indentation" in style_text.stdout, style_text.stdout
    assert style_text.stderr == b"", style_text.stderr

    clean_lint, clean = lint_json(compiler, source)
    assert clean_lint.returncode == 0, clean_lint
    assert clean_lint.stderr == b"", clean_lint.stderr
    assert clean == {"version": 1, "success": True, "diagnostics": [], "hints": []}, clean

    empty = stage / "empty.xts"
    empty.write_bytes(b"")
    empty_lint, empty_report = lint_json(compiler, empty)
    assert empty_lint.returncode == 0, empty_lint
    assert empty_report == {"version": 1, "success": True, "diagnostics": [], "hints": []}, empty_report

    blank = stage / "blank-line.xts"
    blank.write_bytes(b"   \nfn main(): i32 {\n  return 0;\n}\n")
    blank_lint, blank_report = lint_json(compiler, blank)
    assert blank_lint.returncode == 1, blank_lint
    assert blank_report["diagnostics"] == [{
        "path": str(blank.resolve()),
        "severity": "warning",
        "message": "remove redundant blank line",
        "code": "lint/blank-line",
        "line": 1,
        "column": 4,
        "endLine": 2,
        "endColumn": 1,
    }], blank_report

    blank_crlf = stage / "blank-crlf.xts"
    blank_crlf.write_bytes(b"   \r\nfn main(): i32 {\r\n  return 0;\r\n}\r\n")
    crlf_lint, crlf_report = lint_json(compiler, blank_crlf)
    assert crlf_lint.returncode == 1, crlf_lint
    crlf_blank = [item for item in crlf_report["diagnostics"] if item["code"] == "lint/blank-line"]
    assert len(crlf_blank) == 1, crlf_report
    assert (crlf_blank[0]["line"], crlf_blank[0]["column"], crlf_blank[0]["endLine"],
            crlf_blank[0]["endColumn"]) == (1, 4, 1, 5), crlf_report

    blank_eof = stage / "blank-eof.xts"
    blank_eof.write_bytes(b"fn main(): i32 {\n  return 0;\n}\n   ")
    eof_lint, eof_report = lint_json(compiler, blank_eof)
    assert eof_lint.returncode == 1, eof_lint
    eof_blank = [item for item in eof_report["diagnostics"] if item["code"] == "lint/blank-line"]
    assert len(eof_blank) == 1, eof_report
    assert (eof_blank[0]["line"], eof_blank[0]["column"], eof_blank[0]["endLine"],
            eof_blank[0]["endColumn"]) == (4, 4, 4, 4), eof_report

    blank_tab_eof = stage / "blank-tab-eof.xts"
    blank_tab_eof.write_bytes(b"fn main(): i32 {\n  return 0;\n}\n\t\n")
    tab_eof_lint, tab_eof_report = lint_json(compiler, blank_tab_eof)
    assert tab_eof_lint.returncode == 1, tab_eof_lint
    tab_eof_blank = [
        item for item in tab_eof_report["diagnostics"] if item["code"] == "lint/blank-line"
    ]
    assert len(tab_eof_blank) == 1, tab_eof_report
    assert (tab_eof_blank[0]["line"], tab_eof_blank[0]["column"],
            tab_eof_blank[0]["endLine"], tab_eof_blank[0]["endColumn"]) == (4, 2, 5, 1), tab_eof_report

    tab = stage / "tab.xts"
    tab.write_bytes(TAB_INDENT.encode())
    tab_lint, tab_report = lint_json(compiler, tab)
    assert tab_lint.returncode == 1, tab_lint
    tab_codes = {diagnostic["code"] for diagnostic in tab_report["diagnostics"]}
    assert "lint/indentation" in tab_codes, tab_report
    tab_formatted = run([compiler, "fmt", "--stdin"], TAB_INDENT.encode())
    assert tab_formatted.returncode == 0, tab_formatted
    assert tab_formatted.stdout == b"fn main(): i32 {\n  return 0;\n}\n", tab_formatted.stdout

    crlf = stage / "crlf.xts"
    crlf.write_bytes(CRLF.encode())
    crlf_lint, crlf_report = lint_json(compiler, crlf)
    assert crlf_lint.returncode == 1, crlf_lint
    crlf_codes = {diagnostic["code"] for diagnostic in crlf_report["diagnostics"]}
    assert "lint/line-ending" in crlf_codes, crlf_report
    crlf_formatted = run([compiler, "fmt", "--stdin"], CRLF.encode())
    assert crlf_formatted.returncode == 0, crlf_formatted
    assert crlf_formatted.stdout == b"fn main(): i32 {\n  return 0;\n}\n", crlf_formatted.stdout

    compound = stage / "compound.xts"
    compound.write_bytes(b" // first  \r\n // second  ")
    compound_lint, compound_report = lint_json(compiler, compound)
    assert compound_lint.returncode == 1 and not compound_lint.stderr, compound_lint
    assert [item["code"] for item in compound_report["diagnostics"]] == [
        "lint/indentation",
        "lint/trailing-whitespace",
        "lint/line-ending",
        "lint/final-newline",
        "lint/indentation",
        "lint/trailing-whitespace",
    ], compound_report

    line_comment_file = stage / "line-comment.xts"
    line_comment_file.write_bytes(LINE_COMMENT_MARKER.encode())
    marker_lint, marker_report = lint_json(compiler, line_comment_file)
    assert marker_lint.returncode == 1, marker_lint
    marker_codes = {diagnostic["code"] for diagnostic in marker_report["diagnostics"]}
    assert "lint/indentation" in marker_codes, marker_report

    bad = stage / "bad.xts"
    bad.write_bytes(BAD_SYNTAX.encode())
    bad_format = run([compiler, "fmt", "--stdin"], BAD_SYNTAX.encode())
    assert bad_format.returncode == 1, bad_format
    assert bad_format.stdout == b"", bad_format.stdout
    assert bad_format.stderr.startswith(b"<stdin>:1:9: error: expected parameter name\n"), bad_format.stderr

    bad_lint, bad_report = lint_json(compiler, bad)
    assert bad_lint.returncode == 1, bad_lint
    assert bad_report["version"] == 1, bad_report
    assert bad_report["success"] is False, bad_report
    assert len(bad_report["diagnostics"]) == 1, bad_report
    diagnostic = bad_report["diagnostics"][0]
    assert diagnostic["code"] == "parse", diagnostic
    assert diagnostic["severity"] == "error", diagnostic
    assert diagnostic["line"] == 1 and diagnostic["column"] == 9, diagnostic
    assert diagnostic["message"], diagnostic

    read_only = stage / "read-only.xts"
    read_only.write_bytes(TAB_INDENT.encode())
    read_only.chmod(0o444)
    if not os.access(read_only, os.W_OK):
        read_only_format = run([compiler, "fmt", read_only])
        assert read_only_format.returncode == 1, read_only_format
        assert read_only.read_text() == TAB_INDENT, read_only.read_text()
    read_only.chmod(0o640)

    stdin_conflict = run([compiler, "fmt", "--stdin", "--check"], b"")
    assert stdin_conflict.returncode == 2, stdin_conflict
    assert stdin_conflict.stderr == (
        b"usage: xtsc fmt [--check | --stdin] <input.xts>\n"
        b"`fmt --stdin` cannot be combined with `--check`\n"
    ), stdin_conflict.stderr

    print(f"Verified fmt/lint with {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--compiler", type=Path)
    source.add_argument("--bundle", type=Path, help="verify stage2 and stage3 from a bootstrap bundle")
    args = parser.parse_args()
    if args.compiler is None and args.bundle is None:
        parser.error("one of --compiler or --bundle is required")

    env = dict(os.environ)
    env.pop("XTSC_CACHE_DIR", None)
    with tempfile.TemporaryDirectory(prefix="xts-format-verify-") as temporary:
        directory = Path(temporary)
        env["TMPDIR"] = temporary
        if args.bundle:
            bundle = args.bundle.resolve()
            stage2, stage3 = bundle_compilers(bundle)
            verify(stage2, directory, "stage2")
            verify(stage3, directory, "stage3")
        else:
            verify(args.compiler.resolve(), directory, "compiler")


if __name__ == "__main__":
    main()
