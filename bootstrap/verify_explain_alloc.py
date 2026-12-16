#!/usr/bin/env python3
"""Check static reports against emitted C and independent runtime counters."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from self_host import bundle_compilers


def run(cc, root, *args, code=0, query=False):
    env = os.environ.copy()
    if query:
        env["XTSC_CC"] = str(root / "missing compiler")
        env["XTSC_CACHE_DIR"] = str(root / "forbidden cache")
    result = subprocess.run([cc, *args], cwd=root, env=env, timeout=60, capture_output=True)
    assert result.returncode == code and not result.stderr, (args, result.returncode, result.stderr[:300], result.stdout[:500])
    return result.stdout


def sites(cc, root, source):
    result = run(cc, root, source, "--explain-alloc", "--json", query=True)
    report = json.loads(result)
    assert report["version"] == 1 and report["success"] and report["scope"] == "user-modules"
    assert not report["diagnostics"]
    for item in report["sites"]:
        assert item["storage"] and item["reason"] and item["release"] and isinstance(item["worker"], bool)
        assert item["allocation"] in {"dynamic", "none", "conditional", "unknown"}
        data = Path(item["path"]).read_bytes()
        for span in [item] + ([item["unprovenUse"]] if "unprovenUse" in item else []):
            assert 0 <= span["start"] < span["end"] <= len(data)
            prefix = data[:span["start"]].decode()
            assert span["line"] == prefix.count("\n") + 1
            assert span["column"] == len(prefix.split("\n")[-1]) + 1
    return report["sites"]


def verify(cc, bundle, root):
    def sample(name):
        return bundle / "sources/examples" / (name + ".xts")

    def report(name):
        return sites(cc, root, sample(name))

    def snapshot():
        return {p.name: p.read_bytes() if p.is_file() else None for p in root.iterdir()}

    entry = root / '分配 样例.xts'
    entry.write_bytes(sample("explain-alloc").read_bytes())
    before = snapshot()
    assert b"--explain-alloc" in run(cc, root, "--help")
    text = run(cc, root, "--explain-alloc", entry, query=True)
    assert b"string-result -> managed" in text and b"Use at 9:34" in text
    rows = sites(cc, root, entry)
    assert rows == sites(cc, root, entry)
    assert {Path(row["path"]) for row in rows} == {entry}
    assert [(row["kind"], row["storage"]) for row in rows[:3]] == [
        ("string-join", "caller"), ("string-result", "managed"), ("buffer-result", "local")]
    origin = rows[1]["unprovenUse"]
    assert entry.read_bytes()[origin["start"]:origin["end"]] == b"name"
    assert rows[2]["allocation"] == "conditional"
    assert snapshot() == before

    # Reject modes which might otherwise run the program or overwrite the input.
    for args in [("--emit=c",), ("--emit=exe",), ("--check",), ("--metrics",), ("-o", entry),
                 ("--source=ts",), ("--complete", "0"), ("--definition", "0"), ("--incremental",), ("run",)]:
        result = run(cc, root, *args, entry, "--explain-alloc", "--json", code=2, query=True)
        assert json.loads(result)["diagnostics"][0]["code"] == "invalid_arguments"
    bad = run(cc, root, sample("bounds"), "--explain-alloc", "--json", code=1, query=True)
    assert json.loads(bad)["diagnostics"][0]["code"] == "invalid_index" and b'"sites"' not in bad
    assert snapshot() == before

    emitted = root / "plan.c"
    run(cc, root, entry, "--emit=c", "-o", emitted)
    code = emitted.read_text()
    assert "xts_join_strings_in(" in code and re.search(r"xts_string xts_t\d+ = xts_fn_1_\d+\(", code)
    assert re.search(r"xts_result_xts_fn_\d+_\d+\(&xts_text\d+,", code)

    def measure(target, expected):
        result = subprocess.run([cc, "run", target, "--release", "--no-cache", "--metrics"],
                                cwd=root, check=True, capture_output=True, timeout=60)
        assert result.stdout.splitlines() == [str(expected).encode()]
        return json.loads(result.stderr)["memory"]["allocatedBytes"]

    assert measure(entry, 7) == 14
    # The storage decision stays identical on both sides of the inline limit.
    for length in (128, 129):
        entry.write_text('import { bytes, println } from "std";\nfn main(): void {\n'
                         f'  let input: Array<u8, {length}>;\n'
                         '  const copy = bytes.from(input);\n  println(copy.length);\n}\n')
        copy, = [x for x in sites(cc, root, entry) if x["kind"] == "buffer-result"]
        assert (copy["storage"], copy["allocation"]) == ("local", "conditional")
        assert measure(entry, length) == (0 if length == 128 else 130)

    entry.write_text("fn main(): i32 { return 42; }\n")
    assert sites(cc, root, entry) == []
    assert b"does not prove zero allocations" in run(cc, root, entry, "--explain-alloc")
    helper = root / "helper.xts"
    helper.write_text('export fn build(n: i32): string { /* 🌲 */ return "item-" + n; }\n')
    entry.write_text('import { build } from "./helper.xts";\nfn main(): void { std.println(build(3).length); }\n')
    partner = sites(cc, root, entry)
    assert any(Path(s["path"]) == helper and s["kind"] == "string-join" for s in partner)
    assert any(Path(s["path"]) == entry and s["storage"] == "local" for s in partner)
    entry.write_text("declare fn external(): i32;\nfn main(): i32 { unsafe(() => { return external(); }); }\n")
    assert any(s["kind"] == "native-call" and s["allocation"] == "unknown" for s in sites(cc, root, entry))

    for name, kind, storage in [("local-closure", "closure", "stack"), ("local-closure", "capture", "stack"),
                                ("callback-return", "indirect-call", "unknown"), ("file", "file-read", "frame"),
                                ("record-return", "record-result", "local-fields"),
                                ("scoped-collections", "collection-write", "local")]:
        assert any(s["kind"] == kind and s["storage"] == storage for s in report(name)), (name, kind)
    # These sites belong to specialized generic bodies. Their node indices
    # are valid only while the checker owns the AST extension pages.
    pipeline = sample("http-typed-pipeline")
    lines = pipeline.read_text().splitlines()
    assert any(s["kind"] == "indirect-call" and "first(input)" in lines[s["line"] - 1]
               for s in report("http-typed-pipeline"))
    tasks = report("async-lifetime")
    assert {s["worker"] for s in tasks if s["storage"] == "reused-frame"} == {True, False}
    assert sum(s["kind"] == "task" and s["allocation"] == "dynamic" for s in tasks) == 2
    assert sum(s["kind"] == "task-wait" and s["allocation"] == "none" for s in tasks) == 3
    assert not (root / "forbidden cache").exists()
    print(f"{cc.parent.name}: text, JSON, spans, opaque calls, frame reuse, C output and runtime counters passed")
    return rows


def main():
    if not __debug__:
        raise SystemExit("requires assertions enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    bundle = parser.parse_args().bundle.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="xts allocation ") as temporary:
        root = Path(temporary).resolve()
        first, second = [verify(cc, bundle, root) for cc in bundle_compilers(bundle)]
        assert first == second


if __name__ == "__main__":
    main()
