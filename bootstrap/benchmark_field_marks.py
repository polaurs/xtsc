"""Compare constructor-mark representations with the same compiler and input settings on macOS."""

import argparse
import hashlib
import itertools
import json
import math
import os
import platform
import random
import statistics
import subprocess
import tempfile
import time
from pathlib import Path


def sha(data):
    return hashlib.sha256(data).hexdigest()


def class_source(name, width):
    fields = [f"  f{i}: i32;" for i in range(width)]
    assignments = [f"    this.f{i} = {i};" for i in reversed(range(width))]
    return "\n".join([f"class {name} {{", *fields, "  constructor() {", *assignments, "  }", "}"])


def corpus(directory, sources):
    # Grow AST size independently of the number of tracked fields.
    body = "function padding(n: i32): i32 {\n  let x = n;\n" + "  x = x + 1;\n" * 16000 + "  return x;\n}"
    entry = "function main(): i32 { return 0; }"
    programs = {
        "few-fields-large-module": class_source("Small", 4) + "\n" + body,
        "many-small-classes": "\n".join(class_source(f"C{i}", 8) for i in range(300)),
        "one-wide-class": class_source("Wide", 1024),
        "no-class-control": body,
        "empty-classes": "\n".join(f"class C{i} {{}}" for i in range(256)),
    }
    files = {}
    for label, program in programs.items():
        path = directory / (label + ".xts")
        path.write_text(program + "\n" + entry + "\n")
        files[label] = path
    files["player-example"] = sources / "examples/player-position.xts"
    return files


def layout(parser, path):
    result = subprocess.run([parser, "--module", path], capture_output=True, check=True)
    nodes = json.loads(result.stdout)["nodes"]
    widths = [len(n["fields"]) for n in nodes if n["kind"] == "class_declaration"]
    count = len(nodes) if widths else 0
    return {
        "sourceSha256": sha(path.read_bytes()), "astNodes": len(nodes), "classes": len(widths),
        "totalFields": sum(widths), "widestClass": max(widths, default=0),
        # Requested heap payload only. Darwin malloc may round up. The dense
        # candidate also stores one usize capacity in the module checker.
        "markHeapBytes": {"base": count, "ast": (count + 7) // 8, "dense": (max(widths, default=0) + 7) // 8},
    }


def timed_check(argv, devnull, env):
    start = time.perf_counter_ns()
    pid = os.posix_spawn(str(argv[0]), list(map(str, argv)), env,
                         file_actions=[(os.POSIX_SPAWN_DUP2, devnull, 1)])
    _, status, usage = os.wait4(pid, 0)
    elapsed = (time.perf_counter_ns() - start) / 1e6
    if os.waitstatus_to_exitcode(status) != 0 or usage.ru_maxrss <= 0:
        raise RuntimeError(f"check status={status}, maxrss={usage.ru_maxrss}: {argv}")
    return {"ms": elapsed, "rssBytes": usage.ru_maxrss}


def describe(rows):
    times = sorted(r["ms"] for r in rows)
    return {
        "p50Ms": round(statistics.median(times), 3),
        "p95Ms": round(times[math.ceil(0.95 * len(times)) - 1], 3),
        "medianPeakRssBytes": statistics.median(r["rssBytes"] for r in rows),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("base", "ast", "dense", "parser", "sources", "output"):
        parser.add_argument("--" + flag, required=True, type=Path)
    parser.add_argument("--cycles", type=int, default=3, help="each cycle runs all six permutations")
    parser.add_argument("--seed", type=int, default=123)
    args = parser.parse_args()
    if platform.system() != "Darwin" or args.cycles < 1:
        parser.error("requires macOS and one or more cycles")
    sources = args.sources.resolve()
    compilers = {name: getattr(args, name).resolve() for name in ("base", "ast", "dense")}
    resources = ["--std", sources / "stdlib/std.xts", "--runtime-dir", sources / "src"]
    rng = random.Random(args.seed)
    env = dict(os.environ, LC_ALL="C")
    report = {"host": platform.platform(), "cycles": args.cycles, "seed": args.seed,
              "compilerSha256": {k: sha(v.read_bytes()) for k, v in compilers.items()}, "cases": {}}
    with tempfile.TemporaryDirectory() as tmp, open(os.devnull, "wb") as null:
        files = corpus(Path(tmp), sources)
        for name, path in files.items():
            item = layout(args.parser.resolve(), path)
            # All auxiliary std/json modules of the player example are class-free.
            outputs = [subprocess.run([cc, "--check", "--json", path, *resources], env=env,
                                      capture_output=True, check=True) for cc in compilers.values()]
            if any(p.stderr or p.stdout != outputs[0].stdout for p in outputs) or not json.loads(outputs[0].stdout)["success"]:
                raise ValueError(f"different check outputs for {name}")
            item["samples"] = {k: [] for k in compilers}
            report["cases"][name] = item
            for cc in compilers.values():
                timed_check([cc, "--check", "--json", path, *resources], null.fileno(), env)
        orders = list(itertools.permutations(compilers))
        for _ in range(args.cycles):
            rng.shuffle(orders)
            for order in orders:
                cases = list(files)
                rng.shuffle(cases)
                for name in cases:
                    for variant in order:
                        result = timed_check([compilers[variant], "--check", "--json", files[name], *resources],
                                             null.fileno(), env)
                        report["cases"][name]["samples"][variant].append(result)
    for name, item in report["cases"].items():
        item["summary"] = {k: describe(rows) for k, rows in item["samples"].items()}
        print(name, item["markHeapBytes"], item["summary"], flush=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
