#!/usr/bin/env python3
"""Compare a long-running XTS check server with the same compiler's one-shot commands."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

from benchmark import summary
from bootstrap import atomic_write, file_digest
from self_host import bundle_compilers

GREETING = b"XTS-CHECK-SERVER 2\n"
TRACE = re.compile(rb"check (\d+): parsed modules reused (\d+)/(\d+), functions reused (\d+), result (hit|miss)\n")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def single(compiler, cwd, mode, path):
    options = ["lint", "--json"] if mode == "lint" else ["--check", "--json"]
    result = subprocess.run([compiler, *options, path], cwd=cwd, capture_output=True, timeout=30)
    require(result.returncode in (0, 1, 2) and result.stdout, f"{path}: {result.stderr[:300]!r}")
    return result.stdout


@contextmanager
def session(compiler, cwd, *, debug=False, options=()):
    env = dict(os.environ, XTSC_CC=str(cwd / "no-compiler-needed.exe"), TEMP=str(cwd), TMP=str(cwd))
    env.pop("XTSC_CHECK_DEBUG", None)
    if debug:
        env["XTSC_CHECK_DEBUG"] = "1"
    with subprocess.Popen([compiler, "check-server", *options], cwd=cwd, env=env, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child, ThreadPoolExecutor(1) as worker:
        def exchange(mode, path, seq, raw=None, ending=b"\n"):
            encoded = str(path).encode().hex().encode() if raw is None else raw
            child.stdin.write(f"{mode} {seq} ".encode() + encoded + ending)
            child.stdin.flush()
            header = child.stdout.readline(96)
            match = re.fullmatch(rb"(\d+) (\d+)\n", header)
            require(match and int(match[1]) == seq, f"invalid header {header!r} for {seq}")
            length = int(match[2])
            require(0 < length < 128 * 1024 * 1024, f"invalid response size {length}")
            payload = child.stdout.read(length)
            require(len(payload) == length and child.stdout.read(1) == b"\n", f"bad frame {seq}")
            trace = None
            if debug and mode == "check" and raw is None:
                line = child.stderr.readline(512)
                trace = TRACE.fullmatch(line)
                require(trace and int(trace[1]) == seq, f"invalid trace {line!r}")
            return payload, trace

        def send(*args, **kwargs):
            return worker.submit(exchange, *args, **kwargs).result(timeout=30)

        try:
            require(worker.submit(child.stdout.readline, 96).result(timeout=5) == GREETING, "bad handshake")
            yield send
            child.stdin.close()
            require(child.wait(timeout=5) == 0, "unexpected exit on EOF")
            require(not child.stdout.read() and not child.stderr.read(), "unexpected trailing output")
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)
    require(not list(cwd.glob("xtsc-check-*")), "server response file survived process exit")


def verify(compiler, work, sources):
    main = work / "编辑 sample.xts"
    dep = work / "dep.xts"
    source = ('import { step } from "./dep";\n'
              'fn other(): i32 { const n = 7; return n as i32; }\n'
              'fn main(): i32 { const value = step(); return value + other(); }\n')
    original = "export fn step(): i32 { return 1; }\n"
    main.write_bytes(source.encode())
    dep.write_bytes(original.encode())
    seq = 0
    with session(compiler, work, debug=True) as send:
        def compare(path=main, mode="check", success=True, *, hit=False, reuse=None):
            nonlocal seq
            seq += 1
            payload, trace = send(mode, path, seq, ending=b"\r\n" if seq % 2 else b"\n")
            expected = single(compiler, work, mode, path)
            require(payload == expected, f"{seq} {mode} {path}: one-shot {expected[:300]!r} vs {payload[:300]!r}")
            value = json.loads(payload)
            if success is not None:
                require(value["success"] == success, f"{seq} {path}: {payload[:350]!r}")
            if trace:
                require((trace[5] == b"hit") == hit, f"{seq} unexpected result reuse: {trace[0]!r}")
                if reuse is not None:
                    require(tuple(int(trace[i]) for i in (2, 3, 4)) == reuse, f"{seq}: {trace[0]!r}, wanted {reuse}")
            return value

        compare(reuse=(0, 2, 0))
        compare(hit=True, reuse=(2, 2, 0))
        compare(mode="lint", success=None)
        modified = dep.stat().st_mtime_ns
        dep.write_bytes(original.replace("1", "2").encode())
        os.utime(dep, ns=(modified, modified))
        compare(reuse=(1, 2, 2))
        main.write_bytes(source.replace("7", "8").encode())
        compare(reuse=(1, 2, 2))
        main.write_bytes(("// 😀\r\n" + source).encode())
        shifted = compare(reuse=(1, 2, 0))
        require(shifted["hints"][0]["line"] == 3, "stale hint after a line shift")
        dep.write_bytes(b"export fn step(): boolean { return true; }\n")
        compare(success=False, reuse=(1, 2, 0))
        dep.write_bytes(original.replace("1", "2").encode())
        compare(hit=True)
        for bad in (b"export fn step() {", b"\xff", b"fn step(): i32 { return 1; }",
                    b'import { missing } from "./unknown";\n', b"export fn step(): i32 { return true; }"):
            dep.write_bytes(bad)
            compare(success=False)
        dep.rename(work / "moved.xts")
        compare(success=False)
        dep.write_bytes(original.encode())
        compare()
        alternate = work / "alt.xts"
        alternate.write_bytes(original.encode())
        main.write_bytes(source.replace("./dep", "./alt").encode())
        compare(reuse=(0, 2, 0))
        alternate.write_bytes(b"export fn step(n: i32): i32 { return n; }\n")
        compare(success=False, reuse=(1, 2, 0))
        main.write_bytes(source.replace("./dep", "./alt").replace("step()", "step(42)").encode())
        compare(reuse=(0, 2, 0))
        alternate.write_bytes(b"export fn step(n: i32): i32 { return n + 1; }\n")
        compare(reuse=(1, 2, 0))
        main.write_bytes(source.encode())
        compare(reuse=(0, 2, 0))
        main.write_bytes(b"fn main() {")
        compare(success=False)
        compare(mode="lint", success=False)
        main.write_bytes(b"fn main(){const local=42;}\r\n")
        compare(mode="lint", success=False)
        compare()
        # Switching from function-only code to types, aliases, generics and
        # collection templates must never carry stale bindings or instances.
        for code in (
            "type T = { first: i32; }; fn f(t: T): i32 { return t.first; }",
            "type T = { other: i32; }; fn f(t: T): i32 { return t.first; }",
            "fn identity<T>(value: T): T { return value; } fn main() { const n = identity<i32>(42); }",
            "fn identity<T>(value: T): T { return value; } fn main() { const n = identity<u32>(42); }",
            'import { Map } from "collect"; fn main() { const m = new Map<string, i32>(); m.set("a", 1); }',
            'import { Map } from "collect"; fn main() { const m = new Map<string, u32>(); m.set("b", 2); }',
        ):
            main.write_bytes(code.encode())
            valid = compare(success="other:" not in code)["success"]
            compare(success=valid, hit=valid)
        for bad_path in (b"", b"123", b"x1", b"ff", b"610062"):
            payload, _ = send("check", "", 18446744073709551615, raw=bad_path)
            error = json.loads(payload)
            require(not error["success"] and error["diagnostics"][0]["path"] == "<check-server>", "path error")
        payload, _ = send("lint", work / "missing.xts", 0)
        require(not json.loads(payload)["success"], "missing lint file accepted")
        compare(hit=True)
        # Exercise large UTF-8 responses and shrink the next response.
        driver = sources / "compiler/driver.xts"
        compare(driver)
        compare(driver, hit=True)
        compare(main.name)
        compare(main, mode="lint", success=None)

    usage = subprocess.run([compiler, "check-server", "extra"], input=b"", cwd=work, capture_output=True, timeout=8)
    require(usage.returncode == 2 and not usage.stdout and b"usage" in usage.stderr, "unexpected CLI usage")
    for invalid in (b"oops\n", b"run 0 aa\n", b"check abc aa\n", b"lint 18446744073709551616 aa\n",
                    b"check 1 aa bb\n"):
        result = subprocess.run([compiler, "check-server"], input=invalid, cwd=work, capture_output=True, timeout=8)
        require(result.returncode == 1 and result.stdout == GREETING and b"malformed" in result.stderr,
                f"invalid request accepted: {invalid!r} {result.stdout[:150]!r}")
    print(f"{compiler.parent.name}: {seq} byte-identical checks/lints, path errors, bad frames, recovery and EOF")


def benchmark(compiler, sources, work, count):
    shutil.copytree(sources / "compiler", work / "compiler")
    shutil.copytree(sources / "examples", work / "examples")
    functions = "".join(f"fn f{i}(): i32 {{ const n = {i}; return n as i32; }}\n" for i in range(500))
    (work / "functions.xts").write_bytes(functions.encode())
    results = {}
    seq = 0
    with session(compiler, work) as send:
        for case, entry in (("example", "examples/main.xts"), ("functions", "functions.xts"),
                            ("compiler", "compiler/driver.xts")):
            path = work / entry
            source = path.read_bytes()
            samples = {name: {mode: [] for mode in ("check", "lint", "both")} for name in ("oneShot", "server")}
            for i in range(count + 1):
                if case == "functions":
                    path.write_bytes(source.replace(b"n = 0;", f"n = {i % 10};".encode(), 1))
                else:
                    path.write_bytes(source + f"\n// edit {i}\n".encode())
                order = ("oneShot", "server") if i % 2 == 0 else ("server", "oneShot")
                replies = {}
                for name in order:
                    total = 0
                    for mode in ("check", "lint"):
                        seq += 1
                        start = time.perf_counter_ns()
                        reply = single(compiler, work, mode, path) if name == "oneShot" else send(mode, path, seq)[0]
                        elapsed = (time.perf_counter_ns() - start) / 1_000_000
                        total += elapsed
                        if i:
                            samples[name][mode].append(elapsed)
                        require(replies.setdefault(mode, reply) == reply, f"{case} {mode}: differing payloads")
                    if i:
                        samples[name]["both"].append(total)
                require(json.loads(replies["check"])["success"], f"{case} check failed")
            results[case] = {key: {mode: summary(values) for mode, values in group.items()}
                             for key, group in samples.items()}
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=21)
    parser.add_argument("--output", type=Path, help="also benchmark editing with a warmed stage2")
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("samples must be positive")
    bundle = args.bundle.resolve(strict=True)
    sources = bundle / "sources"
    stages = bundle_compilers(bundle)
    for compiler in stages:
        with tempfile.TemporaryDirectory(prefix="xts 检查 ") as temp:
            verify(compiler, Path(temp).resolve(), sources)
    if args.output:
        with tempfile.TemporaryDirectory(prefix="xts-server-") as temp:
            workloads = benchmark(stages[0], sources, Path(temp).resolve(), args.samples)
        report = {
            "compilerSha256": file_digest(stages[0]), "bundleReportSha256": file_digest(bundle / "report.json"),
            "generatorSha256": file_digest(Path(__file__)), "samples": args.samples,
            "workload": ("Alternate order, compare exact response bytes, exclude first pair. "
                         "Edit a trailing comment in example/compiler or a digit in the first of 500 functions."),
            "workloads": workloads,
        }
        atomic_write(args.output, (json.dumps(report, indent=2) + "\n").encode())
        print(f"Saved {args.output}")


if __name__ == "__main__":
    main()
