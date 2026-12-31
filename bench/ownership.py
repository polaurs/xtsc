#!/usr/bin/env python3
"""Compare frozen macOS XTS compilers with identical sources and verified outputs."""
import argparse
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import platform
import signal
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))

VERSIONS = {
    "v41": "work-1-v41-closures-candidate",
    "v82": "work-2-v82-r1-candidate",
    "v87": "work-2-v87-r1-candidate",
    "v88": "work-2-v88-r2-candidate",
}
KERNEL = """import * as std from "std";
fn main(): void {
  let value: usize = 17;
  for (let i: usize = 0; i < 8000000; i++) {
    value = (value * 31 + i) % 131071;
  }
  std.println(value);
}
"""


def kernel_output():
    # Compute the recurrence independently of the tested compilers.
    n = 17
    for i in range(8000000):
        n = (n * 31 + i) % 131071
    return f"{n}\n".encode()


def chunk_source():
    # Read the same 4 MiB file four times in one scope. Each view ends
    # before the next read. Check content in addition to the logical length.
    text = 'import { fs, bytes, println } from "std";\nasync fn main(): Promise<i32> {\n'
    for i in range(4):
        text += f"""  const file{i} = fs.createReadableStream("chunk.bin");
  if (!file{i}.ok) {{ return 1; }}
  const part{i} = await file{i}.stream.readAll();
  if (!part{i}.ok) {{ return 2; }}
  const view{i} = part{i}.data;
  if (bytes.at(view{i}, 4194303)! != 255) {{ return 3; }}
  println(view{i}.length);
"""
    return text + "  return 0;\n}\n"


def read_checkpoints(work, cc, versions):
    """Probe outstanding heap separately, outside all timed samples."""
    source = chunk_source().replace("fs, bytes, println", "fs, bytes, println, prof")
    for i in range(4):
        statement = f"println(view{i}.length);"
        source = source.replace(statement, statement + "\n  println(prof.memory().heapUsed);")
    program = work / "read-checkpoints.xts"
    program.write_text(source)
    exe = work / "read-checkpoints"
    results = {}
    for v in versions:
        subprocess.run([cc[v], program, "--release", "--no-cache", "-o", exe], cwd=work, check=True)
        lines = subprocess.check_output([exe], cwd=work, text=True, timeout=30).splitlines()
        assert lines[::2] == ["4194304"] * 4 and len(lines) == 8
        results[v] = list(map(int, lines[1::2]))
    return results


def digest(path):
    with path.open("rb") as f:
        h = hashlib.sha256()
        for block in iter(lambda: f.read(1048576), b""):
            h.update(block)
        return h.hexdigest()


def costs(usage, duration):
    return dict(cpuMs=(usage.ru_utime + usage.ru_stime) * 1000,
                userMs=usage.ru_utime * 1000, systemMs=usage.ru_stime * 1000,
                elapsedMs=duration * 1000, peakRssMiB=usage.ru_maxrss / 1048576)


def windows_measured(argv, work):
    import ctypes
    from ctypes import wintypes
    from benchmark import windows_peak_bytes

    # Query the child before Popen releases its Windows handle. The counter
    # covers this process only, as does wait4 for the standalone layout probes.
    start = time.perf_counter()
    with subprocess.Popen(argv, cwd=work, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        try:
            out, err = child.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            child.kill()
            child.communicate()
            raise
        if child.returncode:
            raise RuntimeError((argv, child.returncode, out[:400], err[:400]))
        handle = wintypes.HANDLE(int(child._handle))
        created, exited, kernel, user_time = (ctypes.c_uint64() for _ in range(4))
        if not ctypes.windll.kernel32.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(exited),
                                                     ctypes.byref(kernel), ctypes.byref(user_time)):
            raise ctypes.WinError()
        # Convert FILETIME from 100-nanosecond ticks to milliseconds.
        system, user = kernel.value / 10000, user_time.value / 10000
        return dict(cpuMs=user + system, userMs=user, systemMs=system,
                    elapsedMs=(time.perf_counter() - start) * 1000,
                    peakWorkingSetMiB=windows_peak_bytes(child) / 1048576), out, err


def measured(argv, work):
    if os.name == "nt":
        return windows_measured(argv, work)
    args = list(map(str, argv))
    with (work / "out").open("wb") as out, (work / "err").open("wb") as err:
        start = time.perf_counter()
        pid = os.posix_spawn(args[0], args, os.environ, file_actions=[
            (os.POSIX_SPAWN_DUP2, out.fileno(), 1), (os.POSIX_SPAWN_DUP2, err.fileno(), 2)])
        _, status, usage = os.wait4(pid, 0)
        duration = time.perf_counter() - start
    stdout, stderr = (work / "out").read_bytes(), (work / "err").read_bytes()
    if status:
        raise RuntimeError((args, status, stdout[:400], stderr[:400]))
    return costs(usage, duration), stdout, stderr


def server(executable, work, requests):
    from verify_http_soak import BODY_BLOCK, start_server
    child, port = start_server(executable, work)
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    times = []
    try:
        for i in range(requests + 128):
            before = time.perf_counter()
            conn.request("GET", f"/alloc/{i}")
            response = conn.getresponse()
            body = response.read()
            after = time.perf_counter()
            assert response.status == 200 and body == f"seq={i} ".encode() + BODY_BLOCK
            if i >= 128:
                times.append((after - before) * 1000)
            if i == 127:
                start = time.perf_counter()
        duration = time.perf_counter() - start
    finally:
        conn.close()
        child.terminate()
        _, status, usage = os.wait4(child.pid, 0)
        child.returncode = os.waitstatus_to_exitcode(status)
        child.stderr.close()
    assert child.returncode == -signal.SIGTERM
    return dict(costs(usage, duration), requestsPerSec=requests / duration,
                p50Ms=statistics.median(times), p99Ms=sorted(times)[math.ceil(.99 * requests) - 1])


def compare(versions, rounds, run):
    samples = {v: [] for v in versions}
    for i in range(rounds + 1):
        # One warm-up per version, then rotate order to distribute thermal effects.
        offset = i % len(versions)
        for v in versions[offset:] + versions[:offset]:
            values = run(v)
            if i:
                samples[v].append(values)
    result = {}
    for v, group in samples.items():
        med = {k: round(statistics.median(x[k] for x in group), 5) for k in group[0]}
        spread = {k: [round(min(x[k] for x in group), 5), round(max(x[k] for x in group), 5)]
                  for k in ("cpuMs", "elapsedMs", "peakRssMiB")}
        result[v] = dict(median=med, range=spread)
    return result


def run_suite(args, work):
    roots = {v: (args.bundles / n).resolve() for v, n in VERSIONS.items()}
    cc = {v: p / "stage2/xtsc" for v, p in roots.items()}
    versions = list(roots)
    recent = versions[1:]
    report = dict(platform=platform.platform(), clang=subprocess.check_output(
        [os.environ.get("XTSC_CC", "clang"), "--version"], text=True).splitlines()[0],
        rounds=args.rounds, taskWorkers=1, bundles={}, cases={},
        method="One warmup then rotated process order. Per-field medians. wait4 CPU and RSS. Release, no metrics for timed runs. Separate instrumented run per non-HTTP workload from v82. Time includes startup and exit except HTTP. File input uses warm OS cache.")
    for v, p in roots.items():
        r = json.loads((p / "report.json").read_text())
        assert r["artifacts"]["stage2"]["xtsc"] == digest(cc[v])
        assert all(digest(p / "sources" / k) == val for k, val in r["sourceFiles"].items())
        report["bundles"][v] = dict(name=p.name, sha256=digest(cc[v]), compilerBytes=cc[v].stat().st_size)
    examples = roots["v88"] / "sources/examples"
    def example(name):
        return (examples / (name + ".xts")).read_text()
    def classic(name):
        return 'import * as std from "std";\n' + example(name)
    local = classic("local-closure")
    escaped = local.replace("fn work", "fn make(x: usize): () => usize { return () => x; }\nfn work").replace(
        "const read = () => value;", "const read = make(value);")
    workloads = [
        ("cpu", KERNEL, kernel_output(), versions),
        ("local", local, b"124999750000\n", versions),
        ("callback", classic("borrowed-callback"), b"249999500000\n", versions),
        ("returned", escaped, b"124999750000\n", versions),
        ("string", classic("string-return"), b"22888890\n", versions),
        ("asyncCallback", classic("borrowed-callback").replace("fn main(): void", "async fn main(): Promise<void>"),
         b"249999500000\n", recent),
        ("record", example("record-return"), b"10777780\n", recent),
        ("buffer", example("buffer-return"), b"6500000\n", recent),
        ("collections", example("scoped-collections"), b"2048000\n", recent),
        ("sequentialReads", chunk_source(), b"4194304\n" * 4, recent),
        ("copy32MiB", example("file"), b"", recent),
    ]
    if args.http:
        workloads.append(("http", example("http-alloc-server"), None, recent))
        report["http"] = dict(requests=args.requests, warmup=128, concurrency=1,
                              method="Loopback GET, keep alive. Check every response. Latency and RPS exclude warmup. Server CPU and peak RSS include startup and warmup, excluding the Python client.")
    payload = bytes(range(256)) * 16384
    (work / "chunk.bin").write_bytes(payload)
    src, dst = work / "input.bin", work / "output.bin"
    with src.open("wb") as f:
        for _ in range(8):
            f.write(payload)
    checksum = digest(src)
    for name, source, expected, active in workloads:
        program = work / (name + ".xts")
        program.write_text(source)
        case = {"sourceSha256": digest(program)}
        report["cases"][name] = case
        binaries = {v: work / f"{name}-{v}" for v in active}
        params = ["--release", "--no-cache"]
        for v in active:
            subprocess.run([cc[v], program, *params, "-o", binaries[v]], check=True, cwd=work)
        case["executableBytes"] = {v: p.stat().st_size for v, p in binaries.items()}

        def run(binary, prof=False):
            if name == "http":
                return server(binary, work, args.requests)
            copying = name == "copy32MiB"
            metrics, stdout, stderr = measured([binary, src, dst] if copying else [binary], work)
            assert stdout == expected, (name, stdout[:120])
            if copying:
                assert digest(dst) == checksum
                dst.unlink()
                metrics["MiBPerSec"] = 32000 / metrics["elapsedMs"]
            if prof:
                stats = json.loads(stderr)
                assert not any(stats["resources"].values())
                return dict(allocatedBytes=stats["memory"]["allocatedBytes"],
                            objects=stats["memory"]["objectAllocations"],
                            gcCycles=stats["gc"]["cycles"], pauseNs=stats["gc"]["pauseNanos"])
            assert not stderr, stderr[:220]
            return metrics

        if not args.compile_only:
            case["runs"] = compare(active, args.rounds, lambda v: run(binaries[v]))
        if name != "http":
            case["counters"] = {}
            for v in recent:
                exe = work / "instrumented"
                subprocess.run([cc[v], program, *params, "--metrics", "-o", exe], check=True, cwd=work)
                if not args.compile_only:
                    case["counters"][v] = run(exe, True)
        print(name, {v: round(x["median"]["cpuMs"], 2) for v, x in case.get("runs", {}).items()}, flush=True)

    # Use the oldest common driver tree, including its own standard library.
    source = roots["v82"] / "sources"
    driver = source / "compiler/driver.xts"
    for mode in ("check", "emitC"):
        def build(v):
            flags = ["--check", "--json"] if mode == "check" else ["--release", "--no-cache", "--emit=c", "-o", work / "driver.c"]
            metrics, stdout, _ = measured([cc[v], driver, "--std", source / "stdlib/std.xts", *flags], work)
            if mode == "check":
                assert json.loads(stdout)["success"]
            else:
                assert (work / "driver.c").stat().st_size > 100000
            return metrics
        if args.compile_only:
            for v in recent:
                build(v)
        else:
            report["cases"][mode] = dict(source="v82 driver and standard library", runs=compare(recent, args.rounds, build))
    # Same short CLI for both full native builds and warm module reuse.
    build_input = work / "callback.xts"
    for mode in ("nativeBuild", "warmBuild"):
        def native(v):
            options = (["--no-cache"] if mode == "nativeBuild" else
                       ["--incremental", "--cache-dir", work / (v + "-cache"), "--verbose"])
            target = work / (v + "-cli")
            metrics, _, stderr = measured([cc[v], build_input, "--release", *options, "-o", target], work)
            if mode == "warmBuild":
                assert b"0 compiled" in stderr and b"cache hit" in stderr, stderr
            assert subprocess.check_output([target], timeout=10) == b"249999500000\n"
            return metrics

        if not args.compile_only:
            if mode == "warmBuild":
                for v in recent:
                    subprocess.run([cc[v], build_input, "--release", "--incremental", "--cache-dir",
                                    work / (v + "-cache"), "-o", work / (v + "-cli")], check=True)
            report["cases"][mode] = dict(source="callback CLI, including toolchain children", runs=compare(recent, args.rounds, native))
    if not args.compile_only:
        report["cases"]["sequentialReads"]["heapAfterEachReadBytes"] = read_checkpoints(work, cc, recent)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundles", type=Path, default=ROOT / "target/self-host")
    parser.add_argument("--rounds", type=int, default=7)
    parser.add_argument("--http", action="store_true")
    parser.add_argument("--requests", type=int, default=2048)
    parser.add_argument("--compile-only", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if sys.platform != "darwin" or not __debug__ or min(args.rounds, args.requests) < 1:
        parser.error("requires macOS, assertions enabled and positive counts")
    if not args.compile_only and args.output is None:
        parser.error("--output is required for measurements")
    os.environ["XTS_TASK_WORKERS"] = "1"
    args.bundles = args.bundles.resolve()
    if args.output:
        args.output = args.output.resolve()
    with tempfile.TemporaryDirectory(prefix="xts-bench-") as tmp:
        os.chdir(tmp)
        result = run_suite(args, Path(tmp))
        if not args.compile_only:
            args.output.write_text(json.dumps(result, indent=2) + "\n")
