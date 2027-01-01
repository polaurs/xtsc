"""Compare equivalent relative and local-package projects in the Windows CLI."""
import argparse
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
from statistics import median
import subprocess
import sys
import tempfile
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bootstrap"))
from self_host import bundle_compilers

MODES = ("relative", "packages", "locked")


def project(root, count, packages):
    names = [f"lib{i:03}" for i in range(1, count + 1)]
    prefix = "" if packages else "./"
    imports = [f'import * as {name} from "{prefix}{name}";' for name in names]
    add = " + ".join(f"{name}.value()" for name in names)
    for i, name in enumerate(names, 1):
        folder = root / name
        folder.mkdir(parents=True)
        (folder / "index.xts").write_text(f"export fn value(): i32 {{ return {i}; }}\n")
        if packages:
            (folder / "xts.json").write_text(json.dumps(
                dict(name=name, version="1.0", exports={".": "./index.xts"})))
    if packages:
        (root / "xts.json").write_text(json.dumps(dict(dependencies={k: "./" + k for k in names})))
    (root / "main.xts").write_text("\n".join(imports) + "\nfn main(): void { std.println(" + add + "); }\n")


def sample(compiler, work, count, runs):
    relative, packages = work / "relative", work / "packages"
    project(relative, count, False)
    project(packages, count, True)
    subprocess.run([compiler, "lock"], cwd=packages, capture_output=True, check=True, timeout=30)
    measurements = {mode: [] for mode in MODES}
    images = {}
    for mode in MODES:
        cwd = relative if mode == "relative" else packages
        flags = ["--locked"] if mode == "locked" else []
        exe = work / (mode + ".exe")
        subprocess.run([compiler, "main.xts", "--release", "--incremental", "--no-cache", *flags, "-o", exe],
                       cwd=cwd, check=True, timeout=120)
        expected = count * (count + 1) // 2
        if int(subprocess.check_output([exe], timeout=10)) != expected:
            raise ValueError((count, mode, expected))
        images[mode] = sha256(exe.read_bytes()).hexdigest()
    if len(set(images.values())) != 1:
        raise ValueError(f"different executable bytes for {count} modules: {images}")

    # The CLI timings include process startup and serializing the check result.
    # Warm the filesystem cache, then rotate modes in a balanced order.
    warmup = 3
    for i in range(runs + warmup):
        shift = i % len(MODES)
        for mode in MODES[shift:] + MODES[:shift]:
            cwd = relative if mode == "relative" else packages
            flags = ["--locked"] if mode == "locked" else []
            start = perf_counter_ns()
            result = subprocess.run([compiler, "--check", "--json", "main.xts", *flags], cwd=cwd,
                                    capture_output=True, check=True, timeout=30)
            delta = (perf_counter_ns() - start) / 1e6
            if not json.loads(result.stdout)["success"]:
                raise ValueError(mode)
            if i >= warmup:
                measurements[mode].append(delta)
    stats = {key: dict(median=round(median(row), 3), p95=round(sorted(row)[ceil(.95 * runs) - 1], 3))
             for key, row in measurements.items()}
    return dict(dependencies=count, exeSha256=images["relative"], checkMs=stats)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=30)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.runs < 1 or sys.platform != "win32":
        parser.error("requires Windows and a positive run count")
    compiler = bundle_compilers(args.bundle.resolve())[0]
    report = dict(compilerSha256=sha256(compiler.read_bytes()).hexdigest(), runs=args.runs, warmup=3, cases=[])
    for n in (1, 16, 64):
        with tempfile.TemporaryDirectory(prefix="xts package bench ") as folder:
            row = sample(compiler, Path(folder), n, args.runs)
            report["cases"].append(row)
            print(n, row["checkMs"], flush=True)
    if args.output:
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
