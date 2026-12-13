#!/usr/bin/env python3
"""Verify async TCP admission, connection limits and per-read deadlines."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import os
from pathlib import Path
import select
import socket
import subprocess
import tempfile

from bootstrap import ROOT
from async_tcp_test import LINK_LIBS, check_format, sanitizer_flags, toolchain
from self_host import WINDOWS, bundle_compilers


LOOPS = '''import * as os from "os";

async fn add(value: u32): Promise<u32> {
  await os.sleep(0);
  return value + 1;
}

async fn main(): Promise<i32> {
  let total: u32 = 0;
  for (let i: u32 = 0; i < 5; i++) {
    if (i == 1) { continue; }
    if (i == 4) { return 1; }
    const result = await add(i);
    if (result == 4) { break; }
    total = total + result;
  }
  while (total < 8) {
    const step = await add(0);
    if (total == 6) { await os.sleep(0); }
    total = total + step;
  }
  return total as i32;
}
'''

WORKERS = '''import * as os from "os";
import * as std from "std";

fn once(): u32 {
  std.println("argument");
  return 42;
}

async fn task(value: u32): Promise<void> {
  await os.sleep(0);
  std.println(value);
}

async fn main(): Promise<void> {
  await os.workers(@COUNT@, task(once()));
  std.println("drained");
}
'''

IMPORTS = 'import * as net from "net";\nimport * as os from "os";\n'
NEGATIVES = (
    ('fn main(): void { net.acceptAsync({ handle: 0, port: 0 }); }', "async_call_requires_await"),
    ('async fn main(): Promise<void> { await net.acceptAsync({ handle: 0, port: 0 }); }',
     "async_accept_requires_binding"),
    ('async fn main(): Promise<void> { let data: Array<u8, 1>; await net.readAsync({ handle: 0 }, data, "soon"); }',
     "argument_type"),
    ('async fn work(): Promise<i32> { return 1; } async fn main(): Promise<void> { await os.workers(2, work()); }',
     "invalid_async_join_child"),
)


def run(command, work, status=0):
    result = subprocess.run(command, cwd=work, capture_output=True, text=True, timeout=40)
    assert result.returncode == status, (command, result)
    return result


def verify_clients(binary, work, host):
    if WINDOWS:
        reader, writer = os.pipe()
    else:
        import pty
        reader, writer = pty.openpty()
    with os.fdopen(reader, "rb") as output, ThreadPoolExecutor(1) as worker:
        try:
            child = subprocess.Popen([binary], cwd=work, stdout=writer, stderr=subprocess.PIPE)
        finally:
            os.close(writer)

        # Windows select() accepts sockets only. Keep one outstanding stdout
        # read so we can also detect a third admission before a worker is free.
        pending = worker.submit(output.readline)

        def line(timeout=8):
            nonlocal pending
            data = pending.result(timeout=timeout)
            assert data.endswith(b"\n"), (host, data, child.poll())
            pending = worker.submit(output.readline)
            return data.rstrip(b"\r\n").decode()

        try:
            port = int(line())
            assert 0 < port <= 65535, port
            with ExitStack() as sockets:
                def client():
                    return sockets.enter_context(socket.create_connection((host, port), timeout=6))

                idle = client()
                assert line() == "accepted"
                second = client()
                assert line() == "accepted"
                third = client()
                third.sendall(b"\x2a")
                assert not select.select([third], [], [], 0.1)[0] and not pending.done()
                second.sendall(b"\x2a")
                assert second.recv(1) == b"\x2b" and second.recv(1) == b""
                assert line() == "accepted"
                assert third.recv(1) == b"\x2b" and third.recv(1) == b""
                assert not select.select([idle], [], [], 0)[0], "idle client closed before the others completed"
                fourth = client()
                fourth.sendall(b"\x2a")
                assert line() == "read timeout" and idle.recv(1) == b""
                assert line() == "accepted"
                assert fourth.recv(1) == b"\x2b" and fourth.recv(1) == b""
            _, stderr = child.communicate(timeout=8)
            assert (child.returncode, stderr) == (0, b""), (child.returncode, stderr)
        finally:
            if child.poll() is None:
                child.kill()
                child.communicate()


def verify(compiler, sources, work, bundled, cc):
    resources = ["--cc", cc]
    if not bundled:
        resources.extend(("--std", sources / "stdlib/std.xts", "--runtime-dir", sources / "src"))

    def xtsc(*args, status=0):
        return run([compiler, *args, *resources], work, status)

    example = sources / "examples/net-async-server.xts"
    source = example.read_text(encoding="utf-8")
    check_format(compiler, example, work)
    executable = work / ("server.exe" if WINDOWS else "server")
    extra, links = [], []
    if WINDOWS:
        # Flush progress messages to the pipe without changing the shipped server.
        helper = work / "unbuffered.c"
        helper.write_text("#include <stdio.h>\n"
                          "__attribute__((constructor)) static void flush_port(void) { setbuf(stdout, NULL); }\n",
                          encoding="ascii")
        extra = [helper]
        links = ["--link", helper]
    xtsc(example, "--release", *links, "-o", executable)
    verify_clients(executable, work, "127.0.0.1")

    ipv6 = work / "server-v6.xts"
    ipv6.write_text(source.replace("net.ipv4(127, 0, 0, 1, 0)", 'net.ipv6("::1", 0)'), encoding="utf-8")
    split = (ipv6, "--incremental", "--cache-dir", work / "cache", "--verbose", *links, "-o", executable)
    assert "0 hit" in xtsc(*split).stderr
    assert "0 compiled" in xtsc(*split).stderr
    verify_clients(executable, work, "::1")

    emitted = work / "server.c"
    xtsc(example, "--emit=c", "-o", emitted)
    run([cc, *sanitizer_flags(), "-pedantic-errors", "-I", sources / "src", emitted, *extra, *LINK_LIBS,
         "-o", executable], work)
    verify_clients(executable, work, "127.0.0.1")

    loops = work / "loops.xts"
    loops.write_text(LOOPS, encoding="utf-8")
    assert not xtsc("run", loops, status=8).stdout
    assert not xtsc("run", loops, "--incremental", status=8).stdout

    workers = work / "workers.xts"
    workers.write_text(WORKERS.replace("@COUNT@", "3"), encoding="utf-8")
    assert xtsc("run", workers).stdout == "argument\n42\n42\n42\ndrained\n"
    for count in ("0", "1025"):
        workers.write_text(WORKERS.replace("@COUNT@", count), encoding="utf-8")
        result = xtsc("run", workers, status=70)
        assert result.stdout == "argument\n" and "worker count must be between 1 and 1024" in result.stderr, result

    invalid = work / "invalid.xts"
    for source, diagnostic in NEGATIVES:
        invalid.write_text(IMPORTS + source + "\n", encoding="utf-8")
        report = json.loads(xtsc(invalid, "--check", "--json", status=1).stdout)
        assert not report["success"] and report["diagnostics"][0]["code"] == diagnostic, (source, report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--bundle", type=Path)
    mode.add_argument("--compiler", type=Path)
    args = parser.parse_args()
    bundle = args.bundle.resolve() if args.bundle else None
    cc = toolchain(bundle)
    for compiler in bundle_compilers(bundle) if bundle else (args.compiler.resolve(),):
        with tempfile.TemporaryDirectory(prefix="xts-async-server-") as directory:
            verify(compiler, bundle / "sources" if bundle else ROOT, Path(directory).resolve(), bundle is not None, cc)
        print(f"{compiler.parent.name}: async accept, bounded workers, TCP idle timeout and loop awaits passed", flush=True)


if __name__ == "__main__":
    main()
