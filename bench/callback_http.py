#!/usr/bin/env python3
"""Compare one verified HTTP response stream across two macOS compiler bundles."""
import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import pty
import select
import statistics
import subprocess
import tempfile
import time

from ownership import compare, measured

PROBE = '''  if (number % 512 == 0) {
    const m = prof.memory();
    const g = prof.gc();
    std.println(number);
    std.println(m.heapUsed);
    std.println(m.allocatedBytes);
    std.println(g.cycles);
    std.println(g.pauseNanos);
    std.println(m.rss);
  }
'''
RETAIN = '''fn retain(): (data: Slice<u8>, head: RequestHead) => ServerResponse {
  let saved = "empty";
  return (data: Slice<u8>, head: RequestHead): ServerResponse => {
    const selected = route(data, head);
    const n = requestNumber(data, head);
    if (n == 0) { saved = selected.text; }
    if (n == 8192) { return response(200, saved, false, false); }
    return selected;
  };
}

'''
FIELDS = ("completed", "heapUsed", "allocatedBytes", "cycles", "pauseNanos", "rss")


def read_number(master):
    line = bytearray()
    while len(line) < 64:
        if not select.select([master], [], [], 10)[0]:
            raise TimeoutError("missing HTTP server counter")
        byte = os.read(master, 1)
        if byte == b"\n":
            return int(line)
        if not byte:
            break
        line.extend(byte)
    raise RuntimeError(f"invalid HTTP counter {line!r}")


def measure(binary, counters, retain=False):
    master, slave = pty.openpty()
    proc = subprocess.Popen([binary], stdout=slave, stderr=subprocess.PIPE, cwd=binary.parent)
    os.close(slave)
    snapshots = []
    try:
        port = read_number(master)
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        start = time.monotonic_ns()
        try:
            for i in range(8193):
                conn.request("GET", f"/alloc/{i}")
                response = conn.getresponse()
                data = response.read()
                expected = 0 if retain and i == 8192 else i
                if response.status != 200 or data != f"seq={expected} ".encode() + b"0123456789abcdef" * 64:
                    raise AssertionError((i, response.status, data[:64]))
                if counters and i % 512 == 0:
                    row = {field: read_number(master) for field in FIELDS}
                    if row["completed"] != i:
                        raise AssertionError(row)
                    snapshots.append(row)
            elapsed = (time.monotonic_ns() - start) / 1e6
        finally:
            conn.close()
    finally:
        if proc.poll() is None:
            proc.terminate()
            _, status, usage = os.wait4(proc.pid, 0)
            proc.returncode = os.waitstatus_to_exitcode(status)
        os.close(master)
        errors = proc.stderr.read()
        proc.stderr.close()
        if proc.returncode != -15 or errors:
            raise RuntimeError((proc.returncode, errors[:500]))
    if counters:
        return snapshots
    return dict(serverCpuMs=round((usage.ru_utime + usage.ru_stime) * 1000, 3),
                peakRss=usage.ru_maxrss, elapsedMs=round(elapsed, 3))


def callback_costs(builds, work, rounds):
    """Calibrate the cost of the ownership path without sockets or the client."""
    entry = work / "callback.xts"
    entry.write_bytes((builds["candidate"] / "sources/examples/callback-return.xts").read_bytes())
    samples = {}

    def run(label):
        values, stdout, stderr = measured([work / (label + "-callback")], work)
        if stdout != b"5388890\n" or stderr:
            raise AssertionError((label, stdout, stderr))
        return values

    for label, root in builds.items():
        cc = (root / "stage2/xtsc").resolve(strict=True)
        binary = work / (label + "-callback")
        flags = [cc, entry, "--release", "--no-cache"]
        subprocess.run([*flags, "-o", binary], check=True, cwd=work, timeout=120)
        metrics = work / (label + "-metrics")
        subprocess.run([*flags, "--metrics", "-o", metrics], check=True, cwd=work, timeout=120)
        result = subprocess.run([metrics], capture_output=True, cwd=work, check=True, timeout=30)
        if result.stdout != b"5388890\n":
            raise AssertionError(result.stdout)
        samples[label] = dict(binaryBytes=binary.stat().st_size, metrics=json.loads(result.stderr))
    for label, cost in compare(list(builds), rounds, run).items():
        samples[label].update(cost)
    return samples


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--previous", required=True, type=Path)
    ap.add_argument("--candidate", required=True, type=Path)
    ap.add_argument("--output", required=True, type=Path)
    ap.add_argument("--rounds", default=5, type=int)
    args = ap.parse_args()
    if os.uname().sysname != "Darwin" or args.rounds < 1:
        ap.error("requires macOS wait4 and positive rounds")
    source = (args.candidate / "sources/examples/http-alloc-server.xts").read_text()
    marker = "  return response(200, allocText((number as usize)), false, false);"
    if source.count(marker) != 1:
        raise ValueError("HTTP example has changed")
    instrumented = 'import { prof } from "std";\n' + source.replace(marker, PROBE + marker)
    retained = instrumented.replace("async fn main()", RETAIN + "async fn main()").replace(
        "http.createServer(listener, 2, route)", "http.createServer(listener, 1, retain())")
    if "1, retain())" not in retained:
        raise ValueError("unexpected HTTP handler")
    record = {"requestsPerRun": 8193, "sampleBeforeRequest": True, "rounds": args.rounds,
              "sourceSha256": hashlib.sha256(source.encode()).hexdigest()}
    with tempfile.TemporaryDirectory(prefix="xts-callback-http-") as temp:
        work = Path(temp)
        entry = work / "main.xts"
        builds = {"previous": args.previous, "candidate": args.candidate}
        record["callback"] = callback_costs(builds, work, args.rounds)
        for label, root in builds.items():
            cc = (root / "stage2/xtsc").resolve(strict=True)
            record[label] = dict(compiler=hashlib.sha256(cc.read_bytes()).hexdigest(), runs=[])
            for suffix, text in [("", source), ("-prof", instrumented), ("-retain", retained)]:
                entry.write_text(text)
                subprocess.run([cc, entry, "--release", "--no-cache", "-o", work / (label + suffix)],
                               check=True, cwd=work, timeout=120)
        for turn in range(args.rounds):
            for label in list(builds)[::1 if turn % 2 == 0 else -1]:
                record[label]["runs"].append(measure(work / label, False))
        for label in builds:
            data = record[label]
            data["median"] = {k: statistics.median(row[k] for row in data["runs"]) for k in data["runs"][0]}
            data["prof"] = measure(work / (label + "-prof"), True)
            # Save response 0, let other requests trigger collections, then
            # read the first response from the capture on a later connection.
            data["retention"] = measure(work / (label + "-retain"), True, retain=True)[-1]
            print(label, data["median"], data["prof"][-1], flush=True)
    args.output.write_text(json.dumps(record, indent=2) + "\n")


if __name__ == "__main__":
    main()
