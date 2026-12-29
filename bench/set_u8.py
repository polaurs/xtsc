#!/usr/bin/env python3
"""Compare Set<u8> layouts on identical Release programs (macOS or Linux)."""
import argparse
import json
from pathlib import Path
import platform
import subprocess
import tempfile

from ownership import compare, digest, measured


# The high byte of a full-period 16-bit LCG visits each key exactly 256
# times. Generate the input outside the timed region, with a runtime seed.
PROGRAM = """import { Set } from "collect";
import { argCount } from "os";
import { monotonicNanos } from "time";
import { println } from "std";

fn main(): void {
  let input: Array<u8, 65536>;
  let seed = argCount();
  for (let i: usize = 0; i < input.length; i++) {
    seed = (seed * 25173 + 13849) % 65536;
    input[i] = (seed / 256) as u8;
  }
  let total: usize = 0;
  @SETUP@
  const start = monotonicNanos();
  for (let i: usize = 0; i < @COUNT@; i++) {
    const k = input[i % input.length];
    @BODY@
  }
  const elapsed = monotonicNanos() - start;
  println(total);
  println(@SIZE@);
  println(elapsed);
}
"""


def program(keys, count, body):
    setup = "" if not keys else f"""const s = new Set<u8>();
  for (let n: usize = 0; n < {keys}; n++) {{ s.add(n as u8); }}"""
    return (PROGRAM.replace("@SETUP@", setup).replace("@COUNT@", str(count))
            .replace("@BODY@", body).replace("@SIZE@", "s.size" if keys else "0"))


def cases():
    lookups = 65536 * 256
    for keys in (4, 128, 224, 256):
        yield f"has{keys}", keys, lookups, "if (s.has(k)) { total++; }", lookups * keys // 256
    count = 65536 * 64
    yield "duplicateAdd", 256, count, """s.add(k);
    total = total + s.size;""", count * 256
    yield "deleteAdd", 256, count, """if (s.delete(k)) { total++; }
    s.add(k);""", count
    # Rotate four consecutive byte values. Check both a hit and a miss.
    count = 65536 * 8
    yield "shortLived", 0, count, """const small = new Set<u8>();
    const x = k as usize;
    small.add(k);
    small.add(((x + 1) % 256) as u8);
    small.add(((x + 2) % 256) as u8);
    small.add(((x + 3) % 256) as u8);
    if (small.has(k) && !small.has(((x + 4) % 256) as u8)) { total = total + small.size; }""", count * 4
    # Count distinct bytes in independent 1 KiB blocks. argCount() is one
    # (the executable); compute the expected cardinalities in Python.
    seed, data = 1, bytearray()
    for _ in range(65536):
        seed = (seed * 25173 + 13849) % 65536
        data.append(seed // 256)
    per_pass = sum(len(set(data[i:i + 1024])) for i in range(0, len(data), 1024))
    yield "distinctKiB", 0, 64 * 128, """const block = new Set<u8>();
    const startIndex = (i % 64) * 1024;
    for (let j: usize = 0; j < 1024; j++) { block.add(input[startIndex + j]); }
    total = total + block.size;""", per_pass * 128
    # Insertion order is observable. Both compilers must retain ordered storage.
    count = 65536 * 128
    yield "orderedControl", 128, count, """if (s.has(k)) { total++; }
    if (i == 0) { s.forEach((v) => { total = total + (v as usize); }); }""", count // 2 + sum(range(128))


def sample(root, bundles, name, keys, count, body, expected, rounds):
    src = root / "bench.xts"
    src.write_text(program(keys, count, body), encoding="utf-8")
    result = {}

    def check(out):
        total, size, elapsed = map(int, out.split())
        if (total, size) != (expected, keys) or elapsed <= 0:
            raise ValueError((name, out, expected, keys))
        return elapsed / 1e6

    for label, bundle in bundles.items():
        cmd = [bundle / "stage2/xtsc", src, "--no-cache", "--release",
               "--std", bundle / "sources/stdlib/std.xts", "--runtime-dir", bundle / "sources/src"]
        binary = root / label
        def build(*args):
            p = subprocess.run([*cmd, *args], cwd=root, capture_output=True, timeout=90)
            if p.returncode:
                raise RuntimeError((name, label, p.stdout[:400], p.stderr[:400]))
        build("-o", binary)
        generated = root / "program.c"
        build("--emit=c", "-o", generated)
        c = generated.read_bytes()
        bitmap = b"XTS_DEFINE_SET8(xts_set_u8," in c
        if not bitmap and b"XTS_DEFINE_SET32(xts_set_u8," not in c:
            raise ValueError("unexpected Set<u8> layout")
        # Never put counter updates in the timed binaries.
        probe = root / "metrics"
        build("--metrics", "-o", probe)
        p = subprocess.run([probe], cwd=root, capture_output=True, check=True, timeout=30)
        check(p.stdout)
        memory = json.loads(p.stderr)["memory"]
        result[label] = dict(layout="bitmap" if bitmap else "set32", binaryBytes=binary.stat().st_size,
                             allocatedBytes=memory["allocatedBytes"], heapUsed=memory["heapUsed"],
                             cSha256=digest(generated))

    times = {label: [] for label in bundles}

    def run(label):
        values, output, err = measured([root / label], root)
        if err:
            raise ValueError(err[:300])
        if platform.system() == "Linux":
            values["peakRssMiB"] *= 1024
        values["loopMs"] = check(output)
        times[label].append(values["loopMs"])
        return values

    for label, data in compare(list(bundles), rounds, run).items():
        result[label].update(data)
        result[label]["loopSamplesMs"] = times[label][1:]  # discard the warmup
    speedup = {k: round(result["previous"]["median"][k] / result["candidate"]["median"][k], 3)
               for k in ("loopMs", "cpuMs", "elapsedMs")}
    if [result[k]["layout"] for k in bundles] != ["set32", "set32" if name == "orderedControl" else "bitmap"]:
        raise ValueError(f"unexpected comparison for {name}")
    return dict(sourceSha256=digest(src), keys=keys, iterations=count, expected=expected,
                results=result, speedup=speedup)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=12)
    args = parser.parse_args()
    if args.rounds < 2:
        parser.error("at least two rounds are required for alternating order")
    bundles = dict(previous=args.previous.resolve(), candidate=args.candidate.resolve())
    report = dict(rounds=args.rounds, host=platform.system(), arch=platform.machine(),
                  compiler={k: digest(v / "stage2/xtsc") for k, v in bundles.items()}, cases={})
    with tempfile.TemporaryDirectory(prefix="xts-set-u8-") as tmp:
        for name, *case in cases():
            row = sample(Path(tmp), bundles, name, *case, args.rounds)
            print(name, row["speedup"], flush=True)
            report["cases"][name] = row
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
