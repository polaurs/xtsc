#!/usr/bin/env python3
"""v105: measure bounded u32 layouts against frozen XTS hash specializations."""
import argparse
from array import array
import json
import os
from pathlib import Path
import platform
import random
import shutil
import statistics
import struct
import subprocess
import tempfile

from ownership import digest, measured


WINDOWS = os.name == "nt"
EXE = ".exe" if WINDOWS else ""
LINK_LIBS = ["-lm", "-lwinpthread"] if WINDOWS else ["-lm"]
HERE = Path(__file__).resolve().parent
HARNESS = HERE / "dense_collections.c"
FLAGS = ["-std=c11", "-pedantic-errors", "-fno-fast-math", "-ffp-contract=off"]
if WINDOWS:
    FLAGS.append("-D_WIN32_WINNT=0x0A00")
FLAGS.append("-O2")
SAN_FLAGS = [*FLAGS[:-1], "-O1", "-fsanitize=address,undefined",
             "-fno-sanitize-recover=all", "-fno-omit-frame-pointer"]
# Identifier, C layout switch, whether XTS links must be maintained.
LAYOUTS = [
    ("map", 1, False), ("denseMap", 2, False), ("orderedMap", 1, True),
    ("set", 3, False), ("sparseSet", 4, False), ("bitSet", 5, False), ("orderedSet", 3, True),
]
CASES = [
    ("tiny", 64, 256),
    ("full", 16384, 16384),
    ("half", 16384, 32768),
    ("quarter", 16384, 65536),
    ("equalBytes", 16384, 95324),  # Partial bitmap word, same storage as compact Map.
    ("eighth", 16384, 131072),
    ("sixteenth", 16384, 262144),
    ("sparse", 16384, 1048576),
    ("scattered", 16384, 4194304),
    ("clustered", 16384, 4194304),
    ("threshold", 12288, 32768),
    ("grown", 12290, 32768),  # Just over 75% of the preceding hash capacity.
    ("large", 65536, 131072),
    ("wide", 16384, 1 << 32),
]
PROBE = """import { Map, Set } from "collect";

fn main(): void {
  const m = new Map<u32, u32>();
  const s = new Set<u32>();
  m.set(0, 42);
  s.add(0);
  std.println(m.get(0)!);
  std.println(s.has(0));
  std.println(m.delete(0));
  std.println(s.delete(0));
}
"""


def compile_all(bundle, root, cc, sanitize):
    compiler = bundle / ("stage2/xtsc" + EXE)
    src = root / "probe.xts"
    src.write_bytes(PROBE.encode())
    generated = root / "probe.c"
    subprocess.run([compiler, src, "--release", "--no-cache", "--emit=c", "-o", generated],
                   cwd=root, check=True, timeout=60)
    text = generated.read_text(encoding="utf8")
    for marker in ("XTS_DEFINE_MAP(xts_map_u32_u32,", "XTS_DEFINE_SET32(xts_set_u32,"):
        if text.count(marker) != 1:
            raise ValueError("expected v104 u32 specialization " + marker)
    flags = SAN_FLAGS if sanitize else FLAGS
    for name, kind, ordered in LAYOUTS:
        cmd = [cc, *flags, "-I", root, "-I", bundle / "sources/src", f"-DLAYOUT={kind}"]
        if ordered:
            cmd.append("-DXTS_ORDERED_COLLECTIONS=1")
        for mode in ("", "-bytes"):
            extra = ["-DTRACK_BYTES=1"] if mode else []
            subprocess.run([*cmd, *extra, HARNESS, *LINK_LIBS, "-o", root / (name + mode + EXE)],
                           cwd=root, check=True, timeout=90)
    return digest(generated)


def inputs(label, n, domain):
    # Include the two endpoints, notably the Set32 zero sentinel. A clustered
    # case has the same domain as scattered, but one outlier and a small hot span.
    rng = random.Random(105)
    if domain == n:
        initial = list(range(n))
        spare = list(initial)
    else:
        assert domain >= 2 * n
        end = 2 * n if label == "clustered" else domain - 1
        picked = rng.sample(range(1, end), 2 * n - 2)
        initial = [0, domain - 1, *picked[:n - 2]]
        spare = picked[n - 2:]
    rng.shuffle(initial)
    if domain == n:
        spare = initial.copy()
    hits = rng.sample(initial, n)
    mixed = hits.copy() if domain == n else hits[:n // 2] + spare[:n // 2]
    rng.shuffle(mixed)
    return initial, hits, mixed, spare


def oracle(data, loops, scans):
    keys, hits, mixed, spare = data
    mask = (1 << 32) - 1
    table = {k: (k * 2654435761 + 17) & mask for k in keys}
    members = set(keys)
    assert len(table) == len(keys) and len(set(spare)) == len(keys)
    assert keys == spare or members.isdisjoint(spare)
    expected = {}
    for name, kind, _ in LAYOUTS:
        if kind <= 2:
            sums = [sum(table[k] + 1 for k in seq if k in table) for seq in (hits, mixed)]
            visit = sum(k + v for k, v in table.items())
        else:
            sums = [sum(k in members for k in seq) for seq in (hits, mixed)]
            visit = sum(k + 1 for k in members)
        expected[name] = [sums[0] * loops, sums[1] * loops, visit * scans, len(keys) * loops]
    return expected


def memory_check(name, n, domain, counts):
    live, peak, cumulative, allocations = counts
    words = (domain + 63) // 64
    if name == "sparseSet":
        packed = min(domain, max(8, 1 << (n - 1).bit_length()))
        index = 4 * domain
        required = index + 4 * packed
    elif name in ("denseMap", "bitSet"):
        index = 8 * words
        required = index + (4 * domain if name == "denseMap" else 0)
    else:
        cap = 8
        while n > cap * 3 // 4:
            cap *= 2
        ordered = name.startswith("ordered")
        is_map = name in ("map", "orderedMap")
        index = 4 * (cap if is_map else cap + 1)
        required = index + (8 * cap if is_map else 0)
        if ordered:
            # The zero sentinel is already in index. Add its link and 4 bytes of padding.
            required += 16 * cap + (0 if is_map else 20)
    if live != required or not live <= peak <= cumulative or not allocations:
        raise ValueError((name, counts, required))
    return dict(liveBytes=live, indexBytes=index, peakBytes=peak,
                cumulativeBytes=cumulative, allocations=allocations)


def run_case(root, label, n, domain, rounds, sanitize):
    data = inputs(label, n, domain)
    path = root / "keys.bin"
    path.write_bytes(array("I", (k for seq in data for k in seq)).tobytes())
    # Even passes return the table to its original membership. Scan enough
    # complete tables to time the vectorized packed walk as well.
    loops = 2 if sanitize else 2 * max(1, (1 << 19) // n)
    scans = 1 if sanitize else max(2, (1 << 22) // n)
    checksums = oracle(data, loops, scans)
    samples = {}
    # fopen takes a narrow path. The probe runs in root on Windows, so a
    # relative filename also works under a non-ASCII temporary directory.
    args = [str(n), str(domain), str(loops), str(scans), path.name if WINDOWS else path]
    for name, kind, _ in LAYOUTS:
        if domain > (1 << 22) and kind not in (1, 3):
            rejected = subprocess.run([root / (name + EXE), *args], cwd=root, capture_output=True, timeout=30)
            if rejected.returncode != 2 or rejected.stdout or rejected.stderr:
                raise ValueError("unbounded index was not rejected")
            continue
        p = subprocess.run([root / (name + "-bytes" + EXE), *args], cwd=root, capture_output=True,
                           check=True, timeout=60)
        lines = p.stdout.splitlines()
        if p.stderr or list(map(int, lines[1].split())) != checksums[name]:
            raise ValueError((name, p.stdout, p.stderr))
        samples[name] = {"storage": memory_check(name, n, domain, list(map(int, lines[0].split()))),
                         "samples": []}
    names = list(samples)
    # One warmup then rotate and reverse the launch order in paired rounds.
    for r in range(-1, rounds):
        offset = (r // 2) % len(names)
        order = names[offset:] + names[:offset]
        for name in reversed(order) if r % 2 else order:
            usage, out, err = measured([root / (name + EXE), *args], root)
            lines = out.splitlines()
            if err or list(map(int, lines[0].split())) != checksums[name]:
                raise ValueError((name, out, err))
            if r < 0:
                continue
            init, build, hit, mixed, churn = map(int, lines[1].split())
            row = dict(initUs=init / 1000, buildUs=build / 1000, hitNs=hit / (loops * n),
                       churnPairNs=churn / (loops * n), cpuMs=usage["cpuMs"])
            if WINDOWS:
                row["peakWorkingSetMiB"] = usage["peakWorkingSetMiB"]
            else:
                row["rssMiB"] = usage["peakRssMiB"] * (1024 if platform.system() == "Linux" else 1)
            if domain > n:
                row["mixedNs"] = mixed / (loops * n)
            row["scanNs"] = int(lines[2]) / (scans * n)
            samples[name]["samples"].append({k: round(v, 6) for k, v in row.items()})
    for result in samples.values():
        rows = result["samples"]
        result["median"] = {k: round(statistics.median(row[k] for row in rows), 6) for k in rows[0]}
    return dict(keys=n, domain=domain, operations=n * loops, scanPasses=scans,
                inputSha256=digest(path), results=samples)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=12)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    if not __debug__ or args.rounds < 2 or args.rounds % 2:
        parser.error("use assertions and an even number of rounds >= 2")
    bundle = args.bundle.resolve(strict=True)
    bundled = bundle / "toolchain/bin/clang.exe"
    default_cc = str(bundled) if WINDOWS and bundled.is_file() else "clang"
    cc = shutil.which(os.environ.get("XTSC_CC", default_cc))
    if not cc or array("I").itemsize != 4 or struct.calcsize("P") != 8 or platform.system() not in ("Darwin", "Linux", "Windows"):
        parser.error("requires a 64-bit macOS, Linux or Windows host with Clang and 32-bit unsigned int")
    if WINDOWS:
        os.environ["PATH"] = str(Path(cc).parent) + os.pathsep + os.environ["PATH"]
    report = json.loads((bundle / "report.json").read_text(encoding="utf8"))
    for name, expected in report["sourceFiles"].items():
        if name.startswith("src/runtime/") and digest(bundle / "sources" / name) != expected:
            raise ValueError(f"runtime mismatch {name}")
    binary = digest(bundle / ("stage2/xtsc" + EXE))
    if binary != report["artifacts"]["stage2"]["xtsc" + EXE]:
        raise ValueError("stage2 binary mismatch")
    result = dict(host=platform.system(), arch=platform.machine(), compilerSha256=binary,
                  sourceTreeSha256=report["sourceTreeSha256"], runtimeSha256=report["runtimeSha256"],
                  cc=subprocess.check_output([cc, "--version"], text=True).splitlines()[0],
                  flags=SAN_FLAGS if args.sanitize else FLAGS, sanitized=args.sanitize, rounds=1 if args.sanitize else args.rounds,
                  files={p.name: digest(p) for p in (Path(__file__), HARNESS, HERE / "ownership.py")},
                  cases={})
    with tempfile.TemporaryDirectory(prefix="xts-dense-") as temp:
        root = Path(temp)
        result["probeSha256"] = compile_all(bundle, root, cc, args.sanitize)
        for label, n, domain in CASES:
            case = run_case(root, label, n, domain, result["rounds"], args.sanitize)
            result["cases"][label] = case
            print(label, n, domain, "verified", len(case["results"]), flush=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
