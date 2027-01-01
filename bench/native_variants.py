"""Time native XTS programs that print one elapsed nanosecond count and verify their result."""
import json
from math import ceil
from statistics import median
import subprocess
import sys


def measure_variants(compiler, work, runs, variants, *, no_alloc, link=()):
    def run(*args):
        result = subprocess.run(args, cwd=work, capture_output=True, timeout=60)
        if result.returncode:
            raise RuntimeError((args, result.returncode, result.stdout[:500], result.stderr[:800]))
        return result

    binaries = {}
    rows = {}
    modes = {"whole": []}
    if sys.platform != "linux":
        modes["split"] = ["--incremental"]
    for kind, source in variants.items():
        if kind in no_alloc:
            run(compiler, source, "--check", "--no-alloc", "--release")
        for mode, flags in modes.items():
            name = kind + "-" + mode
            exe = work / (name + ".exe")
            build = [compiler, source, "--release", "--no-cache", *flags, "-o", exe]
            for path in link:
                build.extend(("--link", path))
            run(*build, "--metrics")
            memory = json.loads(run(exe).stderr)["memory"]
            rows[name] = {k: memory[k] for k in ("allocatedBytes", "heapUsed")}
            if kind in no_alloc and (memory["allocatedBytes"] or memory["heapUsed"]):
                raise ValueError((name, memory))
            # Run the same workload again without profiling or a changed optimization mode.
            run(*build)
            binaries[name] = exe

    names = list(binaries)
    samples = {name: [] for name in names}
    for i in range(runs + 4):
        for name in names:
            nanos = int(run(binaries[name]).stdout)
            if nanos <= 0:
                raise ValueError((name, nanos))
            if i >= 4:
                samples[name].append(nanos / 1000)
        names = names[1:] + names[:1]
    for name, times in samples.items():
        rows[name].update(medianUs=round(median(times), 3), p95Us=round(sorted(times)[ceil(.95 * runs) - 1], 3))
    return dict(warmups=4, processesPerVariant=runs, results=rows)
