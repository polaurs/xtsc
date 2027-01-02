"""Compare Windows x64 host views, explicit XTS copies and copy string returns."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bootstrap"))
from benchmark import summary
from bootstrap import atomic_write, file_digest
from self_host import build_environment, bundle_compilers


HOST = r'''#include <windows.h>
#include <stdint.h>
#include <stddef.h>
typedef struct { const uint16_t *data; size_t len; } Text;

static uint16_t scratch[65];
static int32_t calls;
static LARGE_INTEGER frequency, start;
static Text make_text(int32_t i) {
    ++calls;
    scratch[0] = (uint16_t)(i & 127);
    return (Text){scratch, UNITS};
}
Text host_get(int32_t i) { return make_text(i); }
void host_out(int32_t i, Text *out) { *out = make_text(i); }
void host_start(void) {
    for (int n = 1; n < UNITS; ++n) scratch[n] = (uint16_t)n;
    QueryPerformanceFrequency(&frequency);
    QueryPerformanceCounter(&start);
}
double host_ms(void) {
    LARGE_INTEGER stop;
    QueryPerformanceCounter(&stop);
    return (double)(stop.QuadPart - start.QuadPart) * 1000 / frequency.QuadPart;
}
// Consume in a separate translation unit. LLVM cannot elide the copy by
// observing only the length. Each value must match the requested iteration.
int32_t host_read(Text s, int32_t i) {
    if (calls != i + 1 || s.len != UNITS || s.data[0] != (i & 127)
        || s.data[UNITS - 1] != UNITS - 1) return -1;
    return s.data[0];
}
'''

OUT = '''declare fn get(i: i32, out: Ptr<string>): void from "host_out";
fn label(i: i32): string {
  let s = "";
  unsafe(() => { get(i, addressOf(s)); });
  return s;
}
'''
COPY = '''declare fn get(i: i32): copy string from "host_get";
fn label(i: i32): string { unsafe(() => { return get(i); }); }
'''
MAIN = '''declare fn read(borrow s: string, i: i32): i32 from "host_read";
declare fn start(): void from "host_start";
declare fn elapsed(): number from "host_ms";
fn main(): i32 {
  let total: i32 = 0;
  unsafe(() => {
    start();
    for (let i: i32 = 0; i < COUNT; i++) {
      const value = read(label(i), i);
      if (value < 0) { return 1; }
      total += value;
    }
    std.println(elapsed());
  });
  std.println(total);
  return 0;
}
'''


def measure(root, baseline, bundle, runs, count, units, split):
    manual = OUT.replace("return s;", 'return s + "";')
    cases = {
        "outView": (baseline, OUT),
        "outCopy": (baseline, manual),
        "candidateView": (bundle, OUT),
        "candidateOutCopy": (bundle, manual),
        "copyResult": (bundle, COPY),
    }
    cycles, tail = divmod(count, 128)
    expected = cycles * sum(range(128)) + sum(range(tail))
    host = root / "host.c"
    host.write_text(HOST.replace("UNITS", str(units)), encoding="utf-8")
    env = build_environment()
    programs = {}
    for name, (compiler, reader) in cases.items():
        src = root / (name + ".xts")
        src.write_text(reader + MAIN.replace("COUNT", str(count)), encoding="utf-8")
        exe = root / (name + ".exe")
        cmd = [compiler, src, "--no-cache", "--release", "--metrics", "--link", host, "-o", exe]
        if split:
            cmd.append("--incremental")
        subprocess.run(cmd, cwd=root, env=env, check=True, timeout=120)
        programs[name] = exe

    samples = {key: [] for key in cases}
    memory = {}
    peaks = {key: [] for key in cases}
    for run in range(runs + 1):
        order = list(cases)
        order = order[run % len(order):] + order[:run % len(order)]
        for name in order:
            result = subprocess.run([programs[name]], cwd=root, capture_output=True, check=True, timeout=60)
            elapsed, checksum = result.stdout.splitlines()
            metrics = json.loads(result.stderr)
            stats = metrics["memory"]
            if int(checksum) != expected or float(elapsed) <= 0 or metrics["gc"]["cycles"]:
                raise ValueError((name, result.stdout, metrics))
            use = {k: stats[k] for k in ("allocatedBytes", "heapUsed", "heapCapacity", "objectAllocations")}
            if memory.setdefault(name, use) != use or use["heapUsed"] or use["heapCapacity"]:
                raise ValueError((name, metrics))
            amount = 0 if name in ("outView", "candidateView") or units <= 64 else count * units * 2
            if use["allocatedBytes"] != amount:
                raise ValueError((name, use, amount))
            if run:
                samples[name].append(float(elapsed))
                peaks[name].append(stats["peakRss"])
    return dict(mode="split" if split else "whole", count=count, units=units, checksum=expected,
                cases={k: {**summary(v), **memory[k], "maxPeakRss": max(peaks[k])} for k, v in samples.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=20)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if sys.platform != "win32" or args.runs < 1:
        parser.error("requires Windows and a positive run count")
    old, new = (bundle_compilers(root.resolve())[0] for root in (args.baseline, args.bundle))
    report = dict(baseline=file_digest(old), candidate=file_digest(new), runs=args.runs,
                  scope="Release with metrics. QPC inside each process, one warmup, rotating order. "
                        "The host uses static storage. outView is valid only until the next read.",
                  results=[])
    with tempfile.TemporaryDirectory(prefix="xts text bench ") as directory:
        for split in (False, True):
            for count, units in [(10000, 16), (1000000, 16), (100000, 64), (100000, 65)]:
                row = measure(Path(directory), old, new, args.runs, count, units, split)
                report["results"].append(row)
                print(row["mode"], count, units, {k: v["p50Ms"] for k, v in row["cases"].items()}, flush=True)
    if args.output:
        atomic_write(args.output, (json.dumps(report, indent=2) + "\n").encode())
