#!/usr/bin/env python3
"""Compare two ways to read the same HTTP query as an integer on macOS or Linux."""
import argparse
import hashlib
import json
from pathlib import Path
import resource
from statistics import median
import subprocess
import tempfile
from time import perf_counter_ns


PROGRAM = r'''import * as http from "http";
import { Request } from "http";
import * as strings from "strings";

fn lookup(req: Request<i32>, key: string): i32 {
@LOOKUP@
  return -1;
}

fn measure(req: Request<i32>): i32 {
  let sum: i32 = 0;
  for (let i: usize = 0; i < 100000; i++) {
    sum = sum + lookup(req, "a") + lookup(req, "b");
  }
  return sum;
}

fn main(): i32 {
  const wire = "GET /?a=%34%32&b=43 HTTP/1.1\r\nHost: localhost\r\n\r\n";
  let data: Array<u8, 128>;
  unsafe(() => {
    const encoded = strings.encodeUtf8Into(wire, addressOf(data[0]), data.length, 0);
    if (!encoded.ok) { return 1; }
    const head = http.parseRequestHead(data, encoded.bytesWritten);
    if (head.status != 200) { return 2; }
    std.println(measure({ data, head, body: 0, param: { present: false, start: 0, end: 0 } }));
  });
  return 0;
}
'''
LOOKUPS = {
    "text": '''  const text = http.query(req, key);
  if (text != null) {
    if const number = strings.parseInt(text); number.ok { return number.value; }
  }''',
    "direct": '''  if const number = http.queryInt(req, key); number.ok { return number.value; }''',
}


def cpu_seconds():
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime


def measure(binary):
    cpu = cpu_seconds()
    start = perf_counter_ns()
    result = subprocess.run([binary], capture_output=True, check=True, timeout=30)
    elapsed = perf_counter_ns() - start
    cpu_ms = (cpu_seconds() - cpu) * 1000
    if result.stdout != b"8500000\n":
        raise ValueError(f"{binary.name}: unexpected sum {result.stdout!r}")
    metrics = json.loads(result.stderr)
    return dict(cpuMs=round(cpu_ms, 3), wallMs=round(elapsed / 1e6, 3),
                allocatedBytes=metrics["memory"]["allocatedBytes"],
                heapUsed=metrics["memory"]["heapUsed"], gcCycles=metrics["gc"]["cycles"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=9)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("--rounds must be positive")
    compiler = (args.bundle / "stage2/xtsc").resolve(strict=True)
    flags = ["--release", "--metrics", "--no-cache"]
    samples = {name: [] for name in LOOKUPS}
    with tempfile.TemporaryDirectory(prefix="xts-http-fields-bench-") as root:
        work = Path(root)
        for name, lookup in LOOKUPS.items():
            source = work / (name + ".xts")
            source.write_text(PROGRAM.replace("@LOOKUP@", lookup))
            subprocess.run([compiler, source, *flags, "-o", work / name], cwd=work, check=True, timeout=90)
            measure(work / name)
        for i in range(args.rounds):
            for name in (list(LOOKUPS) if i % 2 == 0 else list(reversed(LOOKUPS))):
                samples[name].append(measure(work / name))
    medians = {name: {k: median(r[k] for r in rows) for k in rows[0]} for name, rows in samples.items()}
    print(json.dumps(dict(compiler=hashlib.sha256(compiler.read_bytes()).hexdigest(), flags=flags,
                          lookupsPerProcess=200000, rounds=args.rounds, sum=8500000, median=medians,
                          samples=samples), indent=2))


if __name__ == "__main__":
    main()
