#!/usr/bin/env python3
"""Compare deterministic XTS outputs across repeated builds of a verified bundle."""

import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from bootstrap import digest, file_digest
from self_host import build_environment, bundle_compilers, check_output, json_bytes, native_toolchain


REPETITIONS = 9
LOCALES = ("C", "en_US.UTF-8")
FIXTURES = {
    "api.xts": """export type Pair = { left: u32; right: u32; };
export fn sum(pair: Pair): u32 { return pair.left + pair.right; }
""",
    "main.xts": """import * as std from "std";
import { Pair, sum } from "./api";

export fn evaluate(value: u32): u32 {
  const pair: Pair = { right: 3, left: value };
  const total = sum(pair);
  return total;
}

fn main(): i32 {
  const answer = evaluate(39);
  if (answer != 42) { return 1; }
  std.println(answer);
  return 42;
}
""",
    "invalid.xts": """import { Pair, sum } from "./api";

fn fail(): u32 {
  const pair: Pair = { left: 1, right: 2 };
  const total = sum(pair);
  const wrong: u32 = "wrong";
  return total + wrong;
}
""",
}


def invoke(command, *, cwd, env, expected, label):
    process = subprocess.run(command, cwd=cwd, env=env, capture_output=True, timeout=60)
    if process.returncode != expected:
        details = (process.stderr or process.stdout)[-2000:].decode(errors="replace").strip()
        raise ValueError(f"{label} returned {process.returncode}, expected {expected}\n{details}")
    if process.stderr:
        details = process.stderr[-2000:].decode(errors="replace").strip()
        raise ValueError(f"{label} produced unexpected stderr\n{details}")
    return process.stdout


def normalized_check(output, source, success):
    normalized = check_output(output, source, success)
    result = json.loads(normalized)
    if success:
        targets = {
            call["targetPath"]
            for call in result["calls"]
            if call["path"] == "<sources>/main.xts"
        }
        imported = {"<sources>/api.xts", "<sources>/stdlib/std.xts"}
        if result["diagnostics"] or not result["hints"] or not imported <= targets:
            raise ValueError("the valid fixture must exercise hints, a source import and std without diagnostics")
    else:
        issues = [(issue["path"], issue["code"]) for issue in result["diagnostics"]]
        if issues != [("<sources>/invalid.xts", "type_mismatch")]:
            raise ValueError(f"the invalid fixture must report one type_mismatch in invalid.xts, got {issues}")
    return normalized


def capture(compiler, source, output, clang, env, label):
    command = [compiler, "--no-cache", "--std", source / "stdlib/std.xts",
               "--runtime-dir", source / "src"]
    observed = {}
    for name, filename, success in (
        ("validCheck", "main.xts", True),
        ("invalidCheck", "invalid.xts", False),
    ):
        stdout = invoke(
            [*command, source / filename, "--check", "--json"],
            cwd=source, env=env, expected=0 if success else 1, label=f"{label} {name}",
        )
        observed[name] = normalized_check(stdout, source, success)

    for name, filename, options in (
        ("cSource", "main.c", ["--emit=c"]),
        ("xtsDeclaration", "main.d.xts", ["--emit=decl"]),
        ("releaseExecutable", "program", ["--release", "--cc", clang]),
    ):
        target = output / filename
        invoke([*command, source / "main.xts", *options, "-o", target],
               cwd=source, env=env, expected=0, label=f"{label} {name}")
        observed[name] = target.read_bytes()
        if not observed[name]:
            raise ValueError(f"{label} produced an empty {name}")
    stdout = invoke([output / "program"], cwd=source, env=env, expected=42, label=f"{label} program")
    if stdout != b"42\n":
        raise ValueError(f"{label} program produced unexpected stdout {stdout[:200]!r}")
    return observed


def verify(bundle):
    compilers = bundle_compilers(bundle)
    environment = build_environment()
    clang, toolchain = native_toolchain(environment)
    resources = bundle / "sources"
    baseline = None
    counts = [
        {
            "sourceRoot": root + 1,
            "locale": locale,
            "temporaryRoot": temporary_root + 1,
            "observationsPerStage": 0,
        }
        for root in range(2)
        for temporary_root, locale in enumerate(LOCALES)
    ]
    with tempfile.TemporaryDirectory(prefix="xts-determinism-") as temporary:
        scratch = Path(temporary).resolve()
        sources = (scratch / "first checkout", scratch / "另一个 checkout" / "source")
        for source in sources:
            source.mkdir(parents=True)
            for filename, text in FIXTURES.items():
                (source / filename).write_bytes(text.encode())
            (source / "stdlib").mkdir()
            shutil.copyfile(resources / "stdlib/std.xts", source / "stdlib/std.xts")
            shutil.copytree(resources / "src/runtime", source / "src/runtime")
        tmpdirs = (scratch / "tmp one", scratch / "tmp-two")
        for path in tmpdirs:
            path.mkdir()

        for repeat in range(REPETITIONS):
            root = (repeat // len(LOCALES)) % len(sources)
            locale = repeat % len(LOCALES)
            env = dict(environment, LC_ALL=LOCALES[locale], TMPDIR=str(tmpdirs[locale]))
            counts[root * len(LOCALES) + locale]["observationsPerStage"] += 1
            for compiler in compilers:
                stage = compiler.parent.name
                output = scratch / "outputs" / stage / str(repeat + 1)
                output.mkdir(parents=True)
                label = f"{stage} repeat {repeat + 1}, root {root + 1}, LC_ALL={LOCALES[locale]}"
                observed = capture(compiler, sources[root], output, clang, env, label)
                if baseline is None:
                    baseline = observed
                for name, data in observed.items():
                    if data != baseline[name]:
                        raise ValueError(
                            f"{label} changed {name}: {digest(data)}, expected {digest(baseline[name])}"
                        )

    return {
        "version": 1,
        "compilerSha256": {compiler.parent.name: file_digest(compiler) for compiler in compilers},
        "clangSha256": toolchain["clangSha256"],
        "repetitionsPerStage": REPETITIONS,
        "observations": REPETITIONS * len(compilers),
        "conditions": counts,
        "sha256": {name: digest(data) for name, data in baseline.items()},
        "exitCodes": {"emissions": 0, "validCheck": 0, "invalidCheck": 1, "program": 42},
        "programStdout": "42\n",
        "relocatedResources": ["stdlib/std.xts", "src/runtime"],
        "checkComparison": "canonical-json-with-relative-source-paths",
        "nativeComparison": "raw",
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--bundle", type=Path, required=True, help="verified bootstrap bundle")
    args = cli.parse_args()
    try:
        report = verify(args.bundle.resolve(strict=True))
    except (KeyError, OSError, ValueError, subprocess.SubprocessError) as error:
        cli.exit(1, f"determinism: {error}\n")
    print(json_bytes(report).decode(), end="")


if __name__ == "__main__":
    main()
