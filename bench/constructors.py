"""Compare XTS record construction and literal fields on the same machine."""
import argparse
from hashlib import sha256
import json
from math import ceil
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
import tempfile
from time import perf_counter_ns

SOURCE = Path(__file__).with_suffix(".xts").resolve()
sys.path.insert(0, str(SOURCE.parents[1] / "bootstrap"))
from self_host import bundle_compilers, bundled_clang


def stats(values):
    ordered = sorted(values)
    return dict(median=round(median(ordered), 6), p95=round(ordered[ceil(.95 * len(ordered)) - 1], 6))


def run(program, *args, work, env):
    start = perf_counter_ns()
    proc = subprocess.run([program, *args], cwd=work, env=env, timeout=90, capture_output=True)
    elapsed = (perf_counter_ns() - start) / 1e6
    if proc.returncode:
        raise RuntimeError((program, proc.returncode, proc.stdout[:400], proc.stderr[:800]))
    return proc, elapsed


def build(row, env, resources):
    compiler, exe = row["compiler"], row["exe"]
    folder = exe.parent
    cache = folder / f"cache-{len(row['builds'])}"
    flags = ["--incremental", "--cache-dir", cache] if row["split"] else ["--no-cache"]
    cmd = [SOURCE, "--release", *resources, *flags, "--verbose", "-o", exe]
    proc, cold = run(compiler, *cmd, work=folder, env=env)
    data = exe.read_bytes()
    digest = sha256(data).hexdigest()
    if row.setdefault("sha256", digest) != digest:
        raise RuntimeError("repeated builds produced different executables")
    row["size"] = len(data)
    sample = {"buildMs": round(cold, 3)}
    if row["split"]:
        if b"module objects: 0 hit," not in proc.stderr:
            raise RuntimeError(f"expected a cold split build: {proc.stderr!r}")
        proc, warm = run(compiler, *cmd, work=folder, env=env)
        if b"hit, 0 compiled" not in proc.stderr or exe.read_bytes() != data:
            raise RuntimeError(f"warm object reuse failed: {proc.stderr!r}")
        sample["warmMs"] = round(warm, 3)
    row["builds"].append(sample)


def measure(args, root):
    # Share Clang, library and runtime paths so only the compiler changes.
    env = dict(os.environ)
    sources = args.bundle / "sources"
    resources = ["--std", sources / "stdlib/std.xts", "--runtime-dir", sources / "src"]
    cc = bundled_clang(args.bundle)
    if cc:
        env["XTSC_CC"] = str(cc)
        env["PATH"] = str(cc.parent) + os.pathsep + env["PATH"]
    variants = {}
    for version, bundle in [("baseline", args.baseline), ("candidate", args.bundle)]:
        if not bundle:
            continue
        compiler = bundle_compilers(bundle)[0]
        for split in (False, True):
            name = version + ("Split" if split else "Whole")
            folder = root / name
            folder.mkdir()
            variants[name] = dict(compiler=compiler, exe=folder / "fill.exe", split=split, builds=[], pairs=[],
                                  compilerSha256=sha256(compiler.read_bytes()).hexdigest())
    # Rotate both build and timing order, finishing all compilation before timing.
    names = list(variants)
    for _ in range(args.runs):
        for name in names:
            build(variants[name], env, resources)
        names = names[1:] + names[:1]
    for i in range(args.runs):
        for name in names:
            row = variants[name]
            proc, _ = run(row["exe"], work=root, env=env)
            ticks = list(map(int, proc.stdout.splitlines()))
            if len(ticks) != 240 or min(ticks) <= 0:
                raise ValueError(f"incomplete timing in {name}")
            row["pairs"].extend(zip(ticks[::2], ticks[1::2]))
        names = names[1:] + names[:1]
    for name, row in variants.items():
        del row["exe"], row["compiler"]
        pairs = row.pop("pairs")
        row.update(pairs=len(pairs), constructorUs=stats(a / 1000 for a, b in pairs),
                   fieldsUs=stats(b / 1000 for a, b in pairs), fieldsOverConstructor=stats(b / a for a, b in pairs))
        print(name, row["constructorUs"], row["fieldsUs"], row["fieldsOverConstructor"])
    return dict(instances=16384, bytesPerMatrix=64, warmup=12, runs=args.runs, sourceSha256=sha256(
        SOURCE.read_bytes()).hexdigest(), variants=variants)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--runs", type=int, default=4)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.runs < 1 or sys.platform != "win32":
        parser.error("requires Windows and a positive run count")
    args.bundle = args.bundle.resolve()
    if args.baseline:
        args.baseline = args.baseline.resolve()
    with tempfile.TemporaryDirectory(prefix="xts constructors ") as tmp:
        result = measure(args, Path(tmp))
    if args.output:
        args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
