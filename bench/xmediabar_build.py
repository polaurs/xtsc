"""Compare Windows XTS incremental builds using an isolated, previously built XMediaBar project."""
import argparse
import json
from pathlib import Path
import re
import shutil
from statistics import median
import subprocess
import sys
import tempfile
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bootstrap"))
from benchmark import summary
from bootstrap import atomic_write, file_digest
from self_host import build_environment, bundle_compilers


def snapshot(source, root):
    """Copy only compile inputs. Leave the application and its build directory untouched."""
    dep = json.loads((source / "xts.json").read_bytes())["dependencies"]["xframe"]
    if dep["path"] != "../xframe":
        raise ValueError("expected a sibling XFrame checkout at ../xframe")
    for name, directory in (("xmediabar", source), ("xframe", source.parent / "xframe")):
        shutil.copytree(directory / "src", root / name / "src")
        shutil.copyfile(directory / "xts.json", root / name / "xts.json")
    app = root / "xmediabar"
    (app / "build").mkdir()
    for path in ("xts.lock", "build/xmb_resource.obj", "build/xmbhost.lib"):
        shutil.copyfile(source / path, app / path)
    return app


def measure(app, bundles, runs, *, per_compiler=False):
    compilers = {name: bundle_compilers(bundle)[0] for name, bundle in bundles.items()}
    supports_image = {name: (bundle / "sources/src/runtime/windows_link_cache.h").is_file()
                      for name, bundle in bundles.items()}
    env = dict(build_environment(), XTSC_BUILD_TIMINGS="1")
    source = app / "src/ui.xts"
    original = source.read_bytes()
    literal = b'return "XMediaBar";'
    if original.count(literal) != 1:
        raise ValueError("review the XMediaBar title fallback in src/ui.xts")
    results = {"unchanged": [], "edit": []}

    def build(name, mode):
        output = app / "build" / (name + ".exe")
        flags = ["--no-cache"] if mode == "clean" else ["--cache-dir", app / "build" / name]
        command = [compilers[name], "src/main.xts", "--locked", "--release", "--incremental",
                   "--link", "build/xmb_resource.obj", "--link", "build/xmbhost.lib",
                   "--verbose", *flags, "-o", output]
        start = perf_counter_ns()
        result = subprocess.run(command, cwd=app, env=env, capture_output=True, timeout=120)
        ms = round((perf_counter_ns() - start) / 1e6, 3)
        trace = result.stderr.decode(errors="replace")
        match = re.search(r"module objects: (\d+) hit, (\d+) compiled", trace)
        if result.returncode or not match:
            raise ValueError(f"{mode} failed for {name}: {result.stdout[:500]!r} {trace[:500]}")
        hits, compiled = map(int, match.groups())
        images = re.findall(r"^xtsc: executable cache (\w+)", trace, re.M)
        expected = ["hit" if mode == "unchanged" else "miss"] if supports_image[name] and mode != "clean" else []
        if images != expected:
            raise ValueError(f"unexpected executable reuse for {name} {mode}: {trace}")
        if mode in results:
            if compiled != int(mode == "edit") or hits + compiled != modules:
                raise ValueError(f"unexpected module reuse for {name} {mode}: {trace}")
            if name == "candidate" and re.findall(r"native C object cache (\w+)", trace) != ["hit"]:
                raise ValueError(f"expected one native C hit: {trace}")
        phases = {k: int(v) / 1000 for k, v in re.findall(r"\b(\w+)=(\d+)", trace)}
        return dict(ms=ms, sha256=file_digest(output), hits=hits, compiled=compiled,
                    executableCache=images[0] if images else None, phasesMs=phases)

    def edit(index):
        replacement = f'return "X{index:08X}";'.encode()
        source.write_bytes(original.replace(literal, replacement))

    clean = build("candidate", "clean")
    modules = clean["compiled"]
    previous = {name: clean["sha256"] for name in compilers}
    if per_compiler:
        previous["baseline"] = build("baseline", "clean")["sha256"]
    for name in compilers:
        cold = build(name, "cold")
        if cold["compiled"] != modules or cold["sha256"] != previous[name]:
            raise ValueError(f"{name} cold build differs from the clean executable")
    for i in range(runs):
        for mode in results:
            if mode == "edit":
                edit(i)
            order = list(compilers)
            if (i + int(mode == "edit")) % 2:
                order.reverse()
            pair = {name: build(name, mode) for name in order}
            if not per_compiler and pair["candidate"]["sha256"] != pair["baseline"]["sha256"]:
                raise ValueError(f"executable mismatch between compilers for {mode} round {i + 1}")
            for name, result in pair.items():
                image = result["sha256"]
                if (image == previous[name]) != (mode == "unchanged"):
                    raise ValueError(f"unexpected {name} executable for {mode} round {i + 1}")
                previous[name] = image
            results[mode].append(pair)
    if per_compiler:
        # Changes to code generation can legitimately change the PE. Replay
        # every distinct edit without a cache after all timing samples.
        for i, pair in enumerate(results["edit"]):
            edit(i)
            for name in compilers:
                if build(name, "clean")["sha256"] != pair[name]["sha256"]:
                    raise ValueError(f"{name} edit {i + 1} differs from its clean rebuild")
    elif build("candidate", "clean")["sha256"] != previous["candidate"]:
        raise ValueError("last incremental edit differs from a clean rebuild")

    report = dict(compilerSha256={k: file_digest(v) for k, v in compilers.items()}, modules=modules,
                  verification="per-compiler clean rebuild of each edit" if per_compiler else "identical PE across compilers",
                  scope="Wall time in ms including startup, link or image restore, and publication. Alternate order after one cold build.",
                  results=results, summary={})
    for mode, rows in results.items():
        a, b = zip(*[(r["baseline"]["ms"], r["candidate"]["ms"]) for r in rows])
        report["summary"][mode] = dict(baseline=summary(a), candidate=summary(b),
                                       faster=sum(x > y for x, y in zip(a, b)),
                                       medianChangePercent=round(100 * median((y - x) / x for x, y in zip(a, b)), 2))
    return report


def measure_imports(app, bundles, runs):
    """Time the separate host step. It is outside the executable build above."""
    env = build_environment()
    baseline, candidate = (bundle_compilers(bundles[key])[0] for key in ("baseline", "candidate"))
    build = app / "build"
    header = build / "host.imports.h"
    emit = ["src/host.xts", "--release", "--locked", "--emit=import-header",
            "--import-prefix", "xmb_", "--verbose", "-o", header]
    # Hints and call targets contain absolute standard-library paths. Check
    # exactly the same graph so the complete JSON must match byte for byte.
    std = bundles["candidate"] / "sources/stdlib/std.xts"
    check = ["src/main.xts", "--release", "--locked", "--check", "--json", "--std", std]
    tasks = {
        "checkBaseline": [baseline, *check],
        "checkCandidate": [candidate, *check],
        "headerUncached": [candidate, *emit, "--no-cache"],
        "headerCached": [candidate, *emit, "--cache-dir", build / "headers"],
    }
    samples = {name: [] for name in tasks}
    expected = {}
    for i in range(runs + 1):
        order = list(tasks)
        if i % 2:
            order.reverse()
        for task in order:
            start = perf_counter_ns()
            result = subprocess.run(tasks[task], cwd=app, env=env, capture_output=True, timeout=60)
            elapsed = round((perf_counter_ns() - start) / 1e6, 3)
            if result.returncode:
                raise ValueError(f"{task} failed: {result.stdout[:500]!r} {result.stderr[:500]!r}")
            if task.startswith("check"):
                if not json.loads(result.stdout)["success"]:
                    raise ValueError(f"{task} reported errors")
                kind, value = "check", result.stdout
            else:
                if task == "headerCached" and b"C/ABI cache " + (b"hit" if i else b"miss") not in result.stderr:
                    raise ValueError(f"unexpected host cache state: {result.stderr[:500]!r}")
                kind, value = "header", header.read_bytes()
            if expected.setdefault(kind, value) != value:
                raise ValueError(f"inconsistent {kind} output")
            if i:
                samples[task].append(elapsed)
    names = re.findall(rb"^XTSC_IMPORT_API [^(]*? (\w+)\(", expected["header"], re.M)
    if not names or len(names) != len(set(names)) or not all(name.startswith(b"xmb_") for name in names):
        raise ValueError("expected distinct XMediaBar native imports")
    return dict(symbols=len(names), headerSha256=file_digest(header),
                scope="Independent processes, one warmup each, alternating order. Check main.xts and emit host.xts.",
                **{name: summary(values) for name, values in samples.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=10)
    parser.add_argument("--imports", action="store_true", help="also measure --check and v118 host header generation")
    parser.add_argument("--per-compiler", action="store_true",
                        help="for codegen changes, check each edit against each compiler's clean PE separately")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if sys.platform != "win32" or args.runs < 1:
        parser.error("requires Windows and a positive run count")
    with tempfile.TemporaryDirectory(prefix="xts app bench ") as directory:
        app = snapshot(args.app.resolve(), Path(directory).resolve())
        bundles = dict(baseline=args.baseline.resolve(), candidate=args.bundle.resolve())
        headers = measure_imports(app, bundles, args.runs) if args.imports else None
        report = measure(app, bundles, args.runs, per_compiler=args.per_compiler)
        if headers:
            report["imports"] = headers
    print(json.dumps(report["summary"], indent=2))
    if args.output:
        atomic_write(args.output, (json.dumps(report, indent=2) + "\n").encode())
