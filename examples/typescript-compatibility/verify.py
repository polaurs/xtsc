#!/usr/bin/env python3
"""Run the TypeScript compatibility examples against a self-hosted XTS compiler."""

import argparse
import ctypes
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path


EXAMPLES = Path(__file__).resolve().parent
CASES = {
    "numerics-and-control": "invalid_assignment",
    "relative-named-import": None,
    "tagged-union": None,
    "record-and-template": None,
    "fields-only-interface": None,
    "generic-function": "parse_error",
    "closure": "parse_error",
    "standard-array-map": "parse_error",
    "ordinary-class": "parse_error",
    "typescript-overloads": "parse_error",
    "async-await": "parse_error",
    "js-global-math": "unknown_value",
    "default-export": "parse_error",
    "type-only-import": "parse_error",
    "package-with-declaration": "unknown_package",
}
RUNTIME_CASES = (
    ("runtime/numeric-loop.ts", (6,), (42, 42)),
    ("cases/relative-named-import.ts", (), (42, 42)),
    ("runtime/record-aliasing.ts", (), (42, 1)),
)


def run(command, cwd, expected=0):
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=60)
    if result.returncode != expected or result.stderr:
        raise ValueError(f"{command} returned {result.returncode}, expected {expected}\n{result.stdout}{result.stderr}")
    return result.stdout


def check(compiler, source, project, status, code, *flags):
    report = json.loads(run([compiler, "--check", "--json", *flags, source], project, status))
    expected = [] if code is None else [code]
    actual = [diagnostic["code"] for diagnostic in report["diagnostics"]]
    if report["version"] != 1 or report["success"] is not (status == 0) or actual != expected:
        raise ValueError(f"{source.name}: expected diagnostics {expected}, got {report}")


def js_result(source, arguments, project):
    script = "const [file, ...args] = process.argv.slice(1); console.log(require(file).result(...args.map(Number)))"
    output = run(["node", "-e", script, source, *map(str, arguments)], project)
    return float(output)


def native_result(compiler, source, arguments, project):
    binary = source.with_suffix(".dylib")
    run([compiler, source, "--emit=dylib", "--release", "--no-cache", "-o", binary], project)
    header = binary.with_suffix(".h").read_text(encoding="utf-8")
    symbols = re.findall(r"^double\s+([A-Za-z0-9_]*result[A-Za-z0-9_]*)\(([^()]*)\);$", header, re.MULTILINE)
    if len(symbols) != 1:
        raise ValueError(f"{source.name}: expected one exported result function in {binary.with_suffix('.h')}")
    symbol, parameters = symbols[0]
    parameters = [] if parameters.strip() == "void" else [item.strip() for item in parameters.split(",")]
    if len(parameters) != len(arguments) or any(
        re.fullmatch(r"double(?:\s+[A-Za-z_][A-Za-z0-9_]*)?", parameter) is None for parameter in parameters
    ):
        raise ValueError(f"{source.name}: unexpected C ABI parameter list {parameters}")
    library = ctypes.CDLL(str(binary))
    function = getattr(library, symbol)
    function.argtypes = [ctypes.c_double] * len(arguments)
    function.restype = ctypes.c_double
    return function(*arguments)


def verify(compiler, project):
    (project / "package.json").write_text('{"private":true,"type":"commonjs"}\n', encoding="utf-8")
    cases = project / "cases"
    shutil.copytree(EXAMPLES / "cases", cases)
    shutil.copytree(EXAMPLES / "runtime", project / "runtime")
    dependency = cases / "dep.ts"
    if dependency.exists():
        raise ValueError("cases/dep.ts is reserved for the shared dependency fixture")
    shutil.copyfile(EXAMPLES / "fixtures/dep.ts", dependency)
    package = "xts-compat-fixture"
    shutil.copytree(EXAMPLES / "fixtures" / package, project / "node_modules" / package)

    sources = {source.stem for source in (EXAMPLES / "cases").glob("*.ts")}
    if sources != CASES.keys():
        raise ValueError(f"missing or unlisted compatibility examples: {sorted(sources ^ CASES.keys())}")
    runtime = {path.relative_to(project).as_posix() for path in (project / "runtime").glob("*.ts")}
    expected_runtime = {name for name, _, _ in RUNTIME_CASES if name.startswith("runtime/")}
    if runtime != expected_runtime:
        raise ValueError(f"missing or unlisted runtime examples: {sorted(runtime ^ expected_runtime)}")
    javascript = project / "js"
    source_files = sorted(cases.glob("*.ts")) + sorted((project / "runtime").glob("*.ts"))
    run(["tsc", "--strict", "--target", "ES2022", "--module", "NodeNext",
         "--rootDir", project, "--outDir", javascript, *source_files], project)
    print(f"{run(['tsc', '--version'], project).strip()}: all {len(CASES)} compatibility examples pass")
    for source in source_files:
        shutil.copyfile(source, source.with_suffix(".xts"))

    check(compiler, cases / "relative-named-import.ts", project, 2, "input_path")
    check(compiler, cases / "package-with-declaration.xts", project, 2, "invalid_arguments", "--npm=node")
    for name, code in CASES.items():
        check(compiler, cases / f"{name}.xts", project, 0 if code is None else 1, code)
        print(f"{name}: {code or 'accepted'}")
    accepted = sum(code is None for code in CASES.values())
    print(f"XTS after identical-content .xts copies: {accepted}/{len(CASES)} accepted")

    package_result = js_result(javascript / "cases/package-with-declaration.js", (), project)
    if package_result != 42:
        raise ValueError(f"unexpected Node fixture package result: {package_result}")
    for name, arguments, expected in RUNTIME_CASES:
        path = Path(name)
        js = js_result(javascript / path.with_suffix(".js"), arguments, project)
        native = native_result(compiler, project / path.with_suffix(".xts"), arguments, project)
        print(f"{name}: Node={js:g}, XTS={native:g}")
        if (js, native) != expected:
            raise ValueError(f"{name}: expected Node/XTS results {expected}, got {(js, native)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True, type=Path, help="path to the self-hosted xtsc executable")
    args = parser.parse_args()
    try:
        compiler = args.compiler.resolve(strict=True)
        with tempfile.TemporaryDirectory(prefix="xts-typescript-compatibility-") as folder:
            verify(compiler, Path(folder).resolve())
    except (KeyError, OSError, subprocess.SubprocessError, ValueError) as error:
        parser.exit(1, f"typescript compatibility: {error}\n")


if __name__ == "__main__":
    main()
