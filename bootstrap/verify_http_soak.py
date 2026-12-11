#!/usr/bin/env python3
"""Soak the allocating HTTP server and report resident memory growth.

RSS 口径:
1. 先尝试 `ps -o rss= -p PID`（输出单位为 KiB）。
2. ps 被沙箱拒绝时，用 libproc 的 proc_pidinfo(PROC_PIDTASKINFO) 读取
   pti_resident_size（字节）。它与 ps 使用同一数据源，因此仍可得到 RSS 曲线。
3. 服务退出时用 os.wait4 读取该子进程的 ru_maxrss 作为内核峰值。这是
   resource.getrusage(RUSAGE_CHILDREN) 的单子进程形式，避免同一次运行中
   编译器等其它子进程的峰值污染结果。当前沙箱还拒绝 /usr/bin/time -l
   （sysctl kern.clockrate），因此不使用它。macOS 的 ru_maxrss 单位为字节，
   Linux 为 KiB，脚本统一换算成字节。
"""

import argparse
import ctypes
import http.client
import json
import os
from pathlib import Path
import pty
import re
import shutil
import select
import signal
import subprocess
import sys
import tempfile
import threading
import time

from self_host import bundle_compilers

ROOT = Path(__file__).resolve().parent.parent
PROC_PIDTASKINFO = 4
TASK_INFO_BYTES = 256
BODY_BLOCK = b"0123456789abcdef" * 64
MIB = 1024 * 1024


def rss_from_ps(pid):
    command = ["ps", "-o", "rss=", "-p", str(pid)]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    try:
        value = int(result.stdout.strip())
    except ValueError:
        return None
    return value * 1024


def rss_reader(pid):
    """Return (source, read) where read() yields the current RSS in bytes."""
    value = rss_from_ps(pid)
    if value is not None:
        return "ps", lambda: rss_from_ps(pid)
    try:
        libproc = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
        libproc.proc_pidinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64,
                                         ctypes.c_void_p, ctypes.c_int]
        def read_proc_pidinfo():
            buffer = ctypes.create_string_buffer(TASK_INFO_BYTES)
            filled = libproc.proc_pidinfo(pid, PROC_PIDTASKINFO, 0, buffer, TASK_INFO_BYTES)
            if filled < 16:
                return None
            return int.from_bytes(buffer.raw[8:16], sys.byteorder)

        if read_proc_pidinfo() is not None:
            return "proc_pidinfo", read_proc_pidinfo
    except (OSError, AttributeError):
        pass
    return None, None


class Sampler:
    def __init__(self, pid, interval):
        self.source, self.read = rss_reader(pid)
        self.interval = interval
        self.samples = []
        self.stop_event = threading.Event()
        self.thread = None

    def sample(self):
        return self.read() if self.read is not None else None

    def start(self):
        if self.read is None:
            return
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        while not self.stop_event.wait(self.interval):
            value = self.read()
            if value is not None:
                self.samples.append((time.monotonic(), value))

    def stop(self):
        self.stop_event.set()
        if self.thread is not None:
            self.thread.join()


class Progress:
    def __init__(self, total, milestones):
        self.lock = threading.Lock()
        self.total = total
        self.next_number = 0
        self.done = 0
        self.milestones = set(milestones)
        self.samples = []
        self.errors = []
        self.stop = threading.Event()


def request_worker(port, progress, sampler, timeout):
    connection = None
    while not progress.stop.is_set():
        with progress.lock:
            if progress.next_number >= progress.total:
                return
            number = progress.next_number
            progress.next_number += 1
        body = None
        for attempt in range(3):
            try:
                if connection is None:
                    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
                connection.request("GET", f"/alloc/{number}")
                response = connection.getresponse()
                body = response.read()
                break
            except (OSError, http.client.HTTPException) as error:
                if connection is not None:
                    connection.close()
                    connection = None
                if attempt == 2:
                    with progress.lock:
                        progress.errors.append(f"/alloc/{number}: {error}")
                    progress.stop.set()
                    return
        if response.status != 200:
            raise RuntimeError(f"/alloc/{number}: status {response.status}")
        prefix = f"seq={number} ".encode("ascii")
        if body != prefix + BODY_BLOCK:
            with progress.lock:
                progress.errors.append(f"/alloc/{number}: unexpected body of {len(body)} bytes")
            progress.stop.set()
            return
        with progress.lock:
            progress.done += 1
            if progress.done in progress.milestones:
                progress.samples.append((progress.done, sampler.sample(), time.monotonic()))


def run_requests(port, progress, sampler, concurrency, timeout):
    def entry():
        try:
            request_worker(port, progress, sampler, timeout)
        except Exception as error:
            with progress.lock:
                progress.errors.append(f"{type(error).__name__}: {error}")
            progress.stop.set()

    threads = [threading.Thread(target=entry) for _ in range(concurrency)]
    started = time.monotonic()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return time.monotonic() - started


def build(compiler, example, work, mode):
    executable = work / "server"
    command = [str(compiler), str(example), "--cc", os.environ.get("XTSC_CC", "clang"),
               "--release", "--cache-dir", str(work / "cache"), "-o", str(executable)]
    if mode == "incremental":
        command.extend(("--incremental", "--verbose"))
    result = subprocess.run(command, cwd=work, capture_output=True, text=True, timeout=180)
    if result.returncode != 0 or not executable.exists():
        raise SystemExit(f"build failed ({' '.join(command)}):\n{result.stdout}{result.stderr}\n"
                         "hint: this example needs async support; pass a self-hosted compiler with --compiler")
    if mode == "incremental" and not re.search(
            r"^xtsc: module objects: 0 hit, [1-9][0-9]* compiled$", result.stderr, re.M):
        raise SystemExit(f"incremental build did not compile module objects:\n{result.stderr}")
    return executable


def start_server(executable, work):
    # A pty keeps stdout line buffered, so the port line is flushed immediately.
    reader, writer = pty.openpty()
    try:
        child = subprocess.Popen([str(executable)], cwd=work, stdout=writer, stderr=subprocess.PIPE)
    except BaseException:
        os.close(reader)
        raise
    finally:
        os.close(writer)
    try:
        with os.fdopen(reader, "rb", buffering=0) as stdout:
            if not select.select([stdout], [], [], 10)[0]:
                raise SystemExit("server did not print its port in time")
            line = stdout.readline()
            if not line:
                raise SystemExit("server exited before printing its port")
            port = int(line.strip())
            if not 0 < port <= 65535:
                raise SystemExit(f"server printed an invalid port: {line!r}")
    except BaseException:
        child.kill()
        child.communicate()
        raise
    return child, port


def wait_ready(port, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
            connection.request("GET", "/health")
            response = connection.getresponse()
            response.read()
            connection.close()
            if response.status == 200:
                return
        except (OSError, http.client.HTTPException):
            time.sleep(0.05)
    raise SystemExit("server did not answer /health in time")


def stop_server(child):
    try:
        child.terminate()
    except ProcessLookupError:
        return None
    deadline = time.monotonic() + 3.0
    while True:
        try:
            pid, status, usage = os.wait4(child.pid, os.WNOHANG)
        except ChildProcessError:
            return None
        if pid != 0:
            child.returncode = os.waitstatus_to_exitcode(status)
            return usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024)
        if time.monotonic() > deadline:
            child.kill()
            pid, status, usage = os.wait4(child.pid, 0)
            child.returncode = os.waitstatus_to_exitcode(status)
            return usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024)
        time.sleep(0.05)


def mib(value):
    return f"{value / MIB:.2f}" if value is not None else "n/a"


def print_report(args, compiler, example, sampler, progress, elapsed, peak_sampled, peak_kernel, passed):
    print(f"compiler: {compiler}")
    print(f"example: {example}")
    print(f"requests: {args.requests} after {args.warmup} warmup, concurrency: {args.concurrency}")
    print(f"RSS source: {sampler.source if sampler.source else 'unavailable'}")
    baseline = progress.samples[0][1] if progress.samples else None
    print(f"baseline: {args.warmup} requests, RSS {mib(baseline)} MiB")
    print()
    print(f"{'stage':<16}{'requests':>10}{'RSS MiB':>12}{'growth MiB':>13}")
    for count, value, _ in progress.samples:
        growth = f"{(value - baseline) / MIB:+.2f}" if value is not None and baseline is not None else "n/a"
        print(f"{'warmup' if count == args.warmup else f'{count}':<16}{count:>10}{mib(value):>12}{growth:>13}")
    if peak_sampled is not None:
        growth = (peak_sampled - baseline) / MIB if baseline is not None else None
        print(f"{'peak (sampled)':<16}{'-':>10}{mib(peak_sampled):>12}"
              f"{f'{growth:+.2f}' if growth is not None else 'n/a':>13}")
    if peak_kernel is not None:
        growth = (peak_kernel - baseline) / MIB if baseline is not None else None
        print(f"{'peak (kernel)':<16}{'-':>10}{mib(peak_kernel):>12}"
              f"{f'{growth:+.2f}' if growth is not None else 'n/a':>13}")
    print()
    print(f"elapsed: {elapsed:.2f} s, {args.requests / elapsed:.0f} requests/s")
    print(f"growth threshold: {args.max_growth_mib:.2f} MiB")
    print(f"result: {'PASS' if passed else 'FAIL'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--compiler", type=Path, help="XTS compiler used to build the example")
    source.add_argument("--bundle", type=Path, help="verified self-host bundle")
    parser.add_argument("--example", type=Path)
    parser.add_argument("--build-mode", choices=("whole", "incremental", "both"),
                        help="default: whole for a standalone compiler, both for a bundle")
    parser.add_argument("--requests", type=int, default=20000, help="measured requests after warmup")
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--warmup", type=int, default=500,
                        help="requests completed before the baseline sample")
    parser.add_argument("--max-growth-mib", type=float, default=8.0,
                        help="acceptable peak RSS growth above the baseline")
    parser.add_argument("--sample-interval", type=float, default=0.1,
                        help="seconds between background RSS samples")
    parser.add_argument("--timeout", type=float, default=5.0, help="per-request timeout in seconds")
    parser.add_argument("--work-dir", type=Path, help="build directory (default: /private/tmp)")
    parser.add_argument("--json", type=Path, help="write the RSS curve and result to this file")
    parser.add_argument("--keep", action="store_true", help="keep the build directory")
    args = parser.parse_args()
    if args.requests <= 0 or args.concurrency <= 0 or args.warmup < 1:
        parser.error("requests and concurrency must be positive and warmup must be at least 1")
    if args.bundle:
        bundle = args.bundle.resolve(strict=True)
        compiler, _ = bundle_compilers(bundle)
        sources = bundle / "sources"
    else:
        compiler = Path(args.compiler or shutil.which("xtsc") or ROOT / "target/release/xtsc").resolve()
        sources = ROOT
    example = (args.example or sources / "examples/http-alloc-server.xts").resolve(strict=True)
    mode = args.build_mode or ("both" if args.bundle else "whole")
    modes = ("whole", "incremental") if mode == "both" else (mode,)
    base = args.work_dir.resolve() if args.work_dir else Path(
        "/private/tmp" if sys.platform == "darwin" else tempfile.gettempdir())
    base.mkdir(parents=True, exist_ok=True)
    results = {build_mode: verify_mode(args, compiler, example, base, build_mode) for build_mode in modes}
    if args.json:
        report = {"builds": results} if mode == "both" else results[mode]
        args.json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0 if all(result["passed"] for result in results.values()) else 1


def verify_mode(args, compiler, example, base, mode):
    work = Path(tempfile.mkdtemp(prefix="xts-http-soak-", dir=base)).resolve()
    child = None
    sampler = None
    try:
        executable = build(compiler, example, work, mode)
        print(f"build mode: {mode}\nwork directory: {work}", flush=True)
        child, port = start_server(executable, work)
        wait_ready(port)
        sampler = Sampler(child.pid, args.sample_interval)
        sampler.start()
        total = args.warmup + args.requests
        milestones = {args.warmup} | {args.warmup + args.requests * part // 4 for part in (1, 2, 3)} | {total}
        progress = Progress(total, milestones)
        elapsed = run_requests(port, progress, sampler, args.concurrency, args.timeout)
        peak_kernel = stop_server(child)
        exit_code = child.returncode
        child = None
        sampler.stop()
        if progress.errors:
            raise SystemExit(f"request failed: {progress.errors[0]}")
        if progress.done != total:
            raise SystemExit(f"completed {progress.done} requests; expected {total}")
        if exit_code != -signal.SIGTERM:
            raise SystemExit(f"server did not stop on SIGTERM (exit status {exit_code})")
        baseline = progress.samples[0][1] if progress.samples else None
        milestone_values = [value for _, value, _ in progress.samples if value is not None]
        background_values = [value for _, value in sampler.samples if value is not None]
        peak_sampled = max([*milestone_values, *background_values], default=None)
        peak = max((value for value in (peak_sampled, peak_kernel) if value is not None), default=None)
        growth = (peak - baseline) / MIB if peak is not None and baseline is not None else None
        passed = growth is not None and growth <= args.max_growth_mib
        print_report(args, compiler, example, sampler, progress, elapsed, peak_sampled, peak_kernel, passed)
        if growth is None:
            raise SystemExit("no RSS source available; cannot evaluate the growth threshold")
        return {
            "compiler": str(compiler), "example": str(example), "buildMode": mode,
            "requests": args.requests, "warmup": args.warmup, "concurrency": args.concurrency,
            "rssSource": sampler.source, "baselineBytes": baseline, "peakBytes": peak,
            "peakSampledBytes": peak_sampled, "peakKernelBytes": peak_kernel, "growthMib": growth,
            "maxGrowthMib": args.max_growth_mib, "passed": passed,
            "curve": [{"requests": count, "rssBytes": value} for count, value, _ in progress.samples],
            "samples": [{"seconds": at - progress.samples[0][2], "rssBytes": value}
                        for at, value in sampler.samples],
        }
    finally:
        if sampler is not None:
            sampler.stop()
        if child is not None:
            child.kill()
            child.communicate()
        if args.keep:
            print(f"kept {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
