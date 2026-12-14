#!/usr/bin/env python3
"""Verify asynchronous TCP dialing on loopback, including deadline and close races."""
import argparse
import json
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile

from bootstrap import ROOT
from async_tcp_test import LINK_LIBS, check_format, sanitizer_flags, toolchain
from self_host import WINDOWS, bundle_compilers

IMPORTS = '''import * as net from "net";
import * as os from "os";
import * as std from "std";
'''
EXPECTED = b"IPv4 connected\nIPv6 connected\n"
NEGATIVES = (
    ("net.connectAsync(net.ipv4(127, 0, 0, 1, 0));", "async_call_requires_await"),
    ("const fnValue = net.connectAsync;", "async_call_requires_await"),
    ('await net.connectAsync(net.ipv6("::1", 0));', "async_connect_requires_binding"),
    ("const c = await net.connectAsync();", "argument_count"),
    ("const c = await net.connectAsync(42);", "no_overload"),
    ('const c = await net.connectAsync(net.ipv6("::1", 80), -1);', "no_overload"),
    ('const c = await net.connectAsync(net.ipv4(127, 0, 0, 1, 0), "bad");', "no_overload"),
)

# Keep the peer in the same process so the new stream also crosses existing
# synchronous I/O, close, stale-handle and nonblocking read paths.
CLIENT = IMPORTS + '''import { connectAsync, Ipv4Endpoint, Ipv6Endpoint } from "net";

fn target(port: u32): Ipv4Endpoint {
  std.println("endpoint");
  return net.ipv4(127, 0, 0, 1, port);
}

fn timeout(): u32 { std.println("deadline"); return 5000; }

async fn dial6(endpoint: Ipv6Endpoint): Promise<i32> {
  await os.sleep(0);
  const result = await net.connectAsync(endpoint, 5000);
  if (!result.ok) { return 1; }
  if (!net.close(result.stream).ok) { return 2; }
  return 0;
}

async fn main(): Promise<i32> {
  const a = net.listen(net.ipv4(127, 0, 0, 1, 0));
  if (!a.ok) { return 1; }
  const c = await (connectAsync)(target(a.listener.port), timeout());
  if (!c.ok) { return 2; }
  const peer = await net.acceptAsync(a.listener);
  if (!peer.ok) { return 3; }
  const data: Array<u8, 1> = [99];
  const sent = net.write(c.stream, data);
  if (!sent.ok || sent.bytesWritten != 1) { return 4; }
  let buffer: Array<u8, 1>;
  const got = await net.readAsync(peer.stream, buffer, 5000);
  if (got.kind != "ok" || buffer[0] != 99) { return 5; }
  net.close(peer.stream);
  const eof = await net.readAsync(c.stream, buffer, 5000);
  if (eof.kind != "eof" || !net.close(c.stream).ok) { return 6; }
  const again = await connectAsync(net.ipv4(127, 0, 0, 1, a.listener.port));
  if (!again.ok) { return 7; }
  const stale = await net.readAsync(c.stream, buffer, 0);
  if (stale.kind != "error" || stale.code != 9 || !net.close(again.stream).ok) { return 8; }
  net.close(a.listener);
  const b = net.listen(net.ipv6("::1", 0));
  if (!b.ok) { return 9; }
  const code = await dial6(net.ipv6("::1", b.listener.port));
  net.close(b.listener);
  return code;
}
'''

# Grow the slot, timer and watch arrays while other connects are outstanding.
# The listener and all clients share one event loop.
CONCURRENT = IMPORTS + '''import { TcpListener } from "net";

async fn serve(listener: TcpListener): Promise<void> {
  for (let i: u32 = 0; i < 32; i++) {
    const peer = await net.acceptAsync(listener);
    if (!peer.ok) { return; }
    const reply: Array<u8, 1> = [42];
    await net.writeAsync(peer.stream, reply, 0, 5000);
    net.close(peer.stream);
  }
}

async fn dial(listener: TcpListener): Promise<void> {
  const result = await net.connectAsync(net.ipv4(127, 0, 0, 1, listener.port), 5000);
  if (!result.ok) {
    net.close(listener);
    return;
  }
  let data: Array<u8, 1>;
  const read = await net.readAsync(result.stream, data, 5000);
  if (read.kind == "ok" && data[0] == 42) { std.println("ok"); }
  net.close(result.stream);
}

async fn clients(listener: TcpListener): Promise<void> {
  await os.workers(32, dial(listener));
}

async fn main(): Promise<i32> {
  const result = net.listen(net.ipv4(127, 0, 0, 1, 0), 64);
  if (!result.ok) { return 1; }
  await os.join(serve(result.listener), clients(result.listener));
  if (!net.close(result.listener).ok) { return 2; }
  return 0;
}
'''

ERRORS = IMPORTS + '''async fn refused4(): Promise<void> {
  const result = await net.connectAsync(net.ipv4(127, 0, 0, 1, @PORT4@), @MS4@);
  if (!result.ok) { std.println(result.code); }
}

async fn refused6(): Promise<void> {
  const result = await net.connectAsync(net.ipv6("::1", @PORT6@), @MS6@);
  if (!result.ok) { std.println(result.code); }
}

async fn main(): Promise<i32> {
  const badPort = await net.connectAsync(net.ipv4(127, 0, 0, 1, 65536));
  if (badPort.ok || badPort.code != 1) { return 1; }
  const badAddress = await net.connectAsync(net.ipv6("::ffff:127.0.0.1", 80));
  if (badAddress.ok || badAddress.code != 1) { return 2; }
  const zero = await net.connectAsync(net.ipv6("::1", 0), 0);
  if (zero.ok || zero.code != 1) { return 3; }
  await os.join(refused4(), refused6());
  return 0;
}
'''


def run(args, cwd, *, code=0, expected=None):
    result = subprocess.run(args, cwd=cwd, timeout=45, capture_output=True)
    if result.returncode != code or (expected is not None and result.stdout != expected):
        raise AssertionError((args, result.returncode, result.stdout[:400], result.stderr[:900]))
    return result


def check_invalid(compiler, sources, work):
    path = work / "invalid.xts"

    def reject(source, diagnostic, *options):
        path.write_bytes(source.encode())
        result = run([compiler, "--check", "--json", *options, path], work, code=1)
        report = json.loads(result.stdout)
        assert not report["success"] and report["diagnostics"][0]["code"] == diagnostic, report

    for body, expected in NEGATIVES:
        reject(IMPORTS + "async fn main(): Promise<void> { " + body + " }\n", expected)
    reject(IMPORTS + '''import * as jobs from "task";
async fn dial(): Promise<void> { const c = await net.connectAsync(net.ipv6("::1", 0)); }
async fn main(): Promise<void> { jobs.spawn(dial); }
''', "invalid_task_worker_body")
    library = work / "stdlib"
    shutil.copytree(sources / "stdlib", library)
    original = (library / "net.xts").read_text(encoding="utf8")
    for before, after in (("a: u8; b: u8;", "a: u8; wrong: u8;"),
                          ("connectAsync(endpoint: Ipv4Endpoint): StreamResult",
                           "connectAsync(endpoint: Ipv4Endpoint): CloseResult")):
        assert before in original
        (library / "net.xts").write_bytes(original.replace(before, after).encode())
        reject(IMPORTS + "async fn main(): Promise<void> { const c = await net.connectAsync(net.ipv4(127,0,0,1,0)); }",
               "invalid_async_tcp_signature", "--std", library / "std.xts")


def verify(compiler, sources, work):
    example = sources / "examples/net-async-connect.xts"
    check_format(compiler, example, work)
    run([compiler, "run", example, "--no-cache"], work, expected=EXPECTED)
    qualified = work / "qualified.xts"
    qualified.write_bytes(CLIENT.replace("await net.connectAsync(", "await std.net.connectAsync(").encode())
    run([compiler, "run", qualified, "--no-cache"], work, expected=b"endpoint\ndeadline\n")
    client = work / "client.xts"
    legacy = work / "legacy.xts"
    legacy.write_bytes(CLIENT.replace("Ipv4Endpoint", "IPv4Endpoint").replace("Ipv6Endpoint", "IPv6Endpoint").encode())
    run([compiler, "run", legacy, "--no-cache"], work, expected=b"endpoint\ndeadline\n")
    client.write_bytes(CLIENT.encode())
    args = [compiler, "run", client, "--release", "--incremental", "--cache-dir", work / "cache", "--verbose"]
    for trace in (b"0 hit,", b"0 compiled"):
        result = run(args, work, expected=b"endpoint\ndeadline\n")
        assert trace in result.stderr, result.stderr

    concurrent = work / "concurrent.xts"
    concurrent.write_bytes(CONCURRENT.encode())
    binary = work / ("concurrent.exe" if WINDOWS else "concurrent")
    run([compiler, concurrent, "--release", "--no-cache", "-o", binary], work)
    run([binary], work, expected=b"ok\n" * 32)

    # Reserve both ports during compilation. Darwin can stall on a bound
    # non-listening socket, so release them just before the refusal check.
    with socket.socket(socket.AF_INET) as v4, socket.socket(socket.AF_INET6) as v6:
        v4.bind(("127.0.0.1", 0))
        v6.bind(("::1", 0))
        text = ERRORS.replace("@PORT4@", str(v4.getsockname()[1])).replace("@PORT6@", str(v6.getsockname()[1]))
        path = work / "errors.xts"
        path.write_bytes(text.replace("@MS4@", "10000").replace("@MS6@", "10000").encode())
        refused = work / ("refused.exe" if WINDOWS else "refused")
        run([compiler, path, "--release", "--no-cache", "-o", refused], work)
        if not WINDOWS:
            v4.close()
            v6.close()
        run([refused], work, expected=b"5\n5\n")
        # Some kernels reject a loopback connection before the deadline can
        # expire. Both outcomes must retire the socket, never publish a stream.
        path.write_bytes(text.replace("@MS4@", "0").replace("@MS6@", "20").encode())
        result = run([compiler, "run", path, "--no-cache"], work)
        codes = result.stdout.splitlines()
        assert len(codes) == 2 and all(code in (b"5", b"7") for code in codes), codes
        print(f"{compiler.parent.name}: short deadlines, unordered codes {list(map(int, codes))}")
    check_invalid(compiler, sources, work)
    print(f"{compiler.parent.name}: IPv4/IPv6, 32 clients, overloads, incremental reuse, EOF, close, refusal and diagnostics passed")


def sanitize(bundle, compiler, work):
    sources = bundle / "sources"
    runtime = sources / "src/runtime"
    common = [toolchain(bundle), *sanitizer_flags(), "-I", sources / "src", "-I", runtime]
    binary = work / ("sanitized.exe" if WINDOWS else "sanitized")
    generated = work / "client.c"
    run([compiler, sources / "examples/net-async-connect.xts", "--emit=c", "-o", generated], work)
    run([*common, generated, *LINK_LIBS, "-o", binary], work)
    run([binary], work, expected=EXPECTED)
    run([*common, "-pedantic-errors", "-Wall", "-Wextra", "-Werror", ROOT / "bootstrap/async_connect_probe.c",
         runtime / "async_loop.c", *LINK_LIBS, "-o", binary], work)
    result = run([binary], work)
    assert result.stdout.splitlines() == [b"connect races passed"]
    print("ASan/UBSan: generated client, expiry, queued readiness, close/reuse and scheduling failure passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    args = parser.parse_args()
    bundle = args.bundle.resolve(strict=True)
    stages = bundle_compilers(bundle)
    for compiler in stages:
        with tempfile.TemporaryDirectory(prefix="xts-connect-") as temp:
            verify(compiler, bundle / "sources", Path(temp).resolve())
    with tempfile.TemporaryDirectory(prefix="xts-connect-") as temp:
        sanitize(bundle, stages[0], Path(temp).resolve())


if __name__ == "__main__":
    main()
