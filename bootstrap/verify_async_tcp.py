#!/usr/bin/env python3
"""Verify TCP readiness and timers share the native async scheduler."""

import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile

from bootstrap import ROOT
from self_host import bundle_compilers


EXPECTED = "waiting for ping\ntimer fired\nreceived ping\nreceived pong\n"

LAYOUT = '''import * as net from "net";
import * as os from "os";
import * as std from "std";
import { TcpStream } from "net";

fn argument(value: i32): i32 {
  std.println(value);
  return value + 1;
}

async fn first(stream: TcpStream, tag: i32): Promise<void> {
  std.println(tag);
  const alias = stream;
  let buffer: Array<u8, 3> = [1, 2, 3];
  {
    const buffer: Array<u8, 2> = [4, 5];
    std.println(buffer[1]);
  }
  const read = await (net.readAsync)((alias), ((buffer)));
  if (read.kind != "error" || read.code != 9 || buffer[2] != 3) { return; }
  await net.writeAsync(stream, ((buffer)));
  await os.sleep(0);
  std.println(buffer[0]);
}

async fn second(tag: i32): Promise<void> {
  std.println(tag);
  await os.sleep(0);
  std.println(7);
}

async fn main(): Promise<void> {
  const stream: TcpStream = { handle: 0 };
  await os.join((first(stream, argument(10))), (second(argument(20))));
  std.println(42);
}
'''

PEER = '''import * as net from "net";
import { readAsync } from "net";

async fn main(): Promise<i32> {
  const connected = net.connect(net.ipv4(127, 0, 0, 1, @PORT@));
  if (!connected.ok) { return 1; }
  const stream = connected.stream;
  let buffer: Array<u8, 4> = [0, 17, 17, 17];
  const piece = await readAsync(stream, buffer);
  if (piece.kind != "ok" || piece.bytesRead != 1 || buffer[0] != 42 || buffer[1] != 17) { return 2; }
  const end = await readAsync(stream, buffer);
  if (end.kind != "eof" || buffer[0] != 42 || buffer[1] != 17) { return 3; }
  if (!net.close(stream).ok) { return 4; }
  return 0;
}
'''

CLOSE_TASKS = '''async fn receiveClose(stream: TcpStream): Promise<void> {
  let buffer: Array<u8, 1> = [17];
  const read = await net.readAsync(stream, buffer);
  if (read.kind == "error" && read.code == 9 && buffer[0] == 17) { std.println("closed waiter"); }
}

async fn closeAfterTimer(stream: TcpStream): Promise<void> {
  await os.sleep(1);
  net.close(stream);
}

'''

IMPORTS = 'import * as net from "net";\nimport * as os from "os";\nimport { TcpStream } from "net";\n'
NEGATIVES = (
    ('fn main(): void { let data: Array<u8, 1>; net.readAsync({handle: 0}, data); }',
     "async_call_requires_await"),
    ('async fn main(): Promise<void> { const data: Array<u8, 1> = [0]; await net.readAsync({handle: 0}, data); }',
     "invalid_async_tcp_buffer"),
    ('async fn main(): Promise<void> { await net.writeAsync({handle: 0}, [1]); }',
     "invalid_async_tcp_buffer"),
    ('async fn child(): Promise<void> {} async fn main(): Promise<void> { await os.join(child()); }',
     "argument_count"),
    ('async fn child(): Promise<i32> { return 1; } async fn main(): Promise<void> { await os.join(child(), child()); }',
     "invalid_async_join_child"),
    ('async fn child(): Promise<void> {} async fn main(): Promise<void> { await os.join(os.sleep(0), child()); }',
     "invalid_async_join_child"),
)


def run(command, work, status=0):
    result = subprocess.run(command, cwd=work, capture_output=True, text=True, timeout=40)
    assert result.returncode == status, (command, result)
    return result


def verify_peer(xtsc, work):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(8)
        source = work / "peer.xts"
        source.write_text(PEER.replace("@PORT@", str(listener.getsockname()[1])), encoding="utf-8")
        binary = work / "peer"
        xtsc(source, "--release", "-o", binary)
        with subprocess.Popen([binary], cwd=work, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as child:
            try:
                peer, _ = listener.accept()
                with peer:
                    peer.sendall(b"\x2a")
                    peer.shutdown(socket.SHUT_WR)
                    stdout, stderr = child.communicate(timeout=8)
            finally:
                if child.poll() is None:
                    child.kill()
                    child.communicate()
            assert (child.returncode, stdout, stderr) == (0, "", ""), (child.returncode, stdout, stderr)


def verify(compiler, sources, work, bundled, cc):
    resources = ["--cc", cc]
    if not bundled:
        resources.extend(("--std", sources / "stdlib/std.xts", "--runtime-dir", sources / "src"))

    def xtsc(*args, status=0):
        return run([compiler, *args, *resources], work, status)

    example = sources / "examples/net-async-loopback.xts"
    text = example.read_text(encoding="utf-8")
    assert run([compiler, "fmt", "--check", example], work).stdout == f"formatted {example}\n"
    for flags in ((), ("--release",)):
        assert xtsc("run", example, *flags).stdout == EXPECTED
    runtime = sources / "src/runtime"
    timed_write = "xts_async_tcp_write_timeout_start" in (runtime / "async_tcp.h").read_text(encoding="utf-8")
    if timed_write:
        timed = work / "timed.xts"
        timed.write_text(text.replace("async fn serve(", """fn replyOffset(): usize { std.println("offset"); return 1; }
fn replyTimeout(): u32 { std.println("timeout"); return 0; }

async fn serve(""").replace(
            "const reply: Array<u8, 1> = [43];", "const reply: Array<u8, 2> = [17, 43];").replace(
            "writeAsync(stream, reply)", "writeAsync(stream, reply, replyOffset(), replyTimeout())"),
            encoding="utf-8")
        expected = EXPECTED.replace("received ping\n", "received ping\noffset\ntimeout\n")
        assert xtsc("run", timed, "--release").stdout == expected

    v6 = work / "v6.xts"
    grouped = text.replace("readAsync(stream, request)", "readAsync(stream, (request))")
    grouped = grouped.replace("join(serve(server), pingAfterTimer(client))", "join((serve(server)), (pingAfterTimer(client)))")
    v6.write_text(grouped.replace("net.ipv4(127, 0, 0, 1,", 'net.ipv6("::1",'), encoding="utf-8")
    assert xtsc("run", v6).stdout == EXPECTED

    helpers_start = text.index("async fn serve(")
    main_start = text.index("async fn main(")
    imports = text[:helpers_start]
    helpers = text[helpers_start:main_start].replace("async fn ", "export async fn ")
    (work / "tasks.xts").write_text(imports + helpers, encoding="utf-8")
    split = work / "split.xts"
    split.write_text(imports + 'import { serve, pingAfterTimer } from "./tasks";\n\n' + text[main_start:], encoding="utf-8")
    flags = ("run", split, "--release", "--incremental", "--cache-dir", work / "cache", "--verbose")
    cold, warm = xtsc(*flags), xtsc(*flags)
    assert cold.stdout == warm.stdout == EXPECTED
    assert "0 hit" in cold.stderr and "0 compiled" in warm.stderr, (cold.stderr, warm.stderr)

    closed = work / "closed.xts"
    main = text[main_start:]
    main = main.replace("serve(server), pingAfterTimer(client)", "receiveClose(server), closeAfterTimer(server)")
    main = main[:main.index("  const clientClosed")] + "  net.close(client);\n  return 0;\n}\n"
    closed.write_text(imports + CLOSE_TASKS + main, encoding="utf-8")
    assert xtsc("run", closed, "--release").stdout == "closed waiter\n"

    layout = work / "layout.xts"
    layout.write_text(LAYOUT, encoding="utf-8")
    steps = xtsc("run", layout).stdout.splitlines()
    assert steps[:4] == ["10", "20", "11", "5"] and steps[-1:] == ["42"], steps
    assert sorted(steps[4:-1]) == ["1", "21", "7"], steps

    c = work / "example.c"
    xtsc(example, "--emit=c", "-o", c)
    binary = work / "sanitized"
    run([cc, "-std=c11", "-pedantic-errors", "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
         "-I", sources / "src", c, "-o", binary], work)
    assert run([binary], work).stdout == EXPECTED
    pressure = work / "backpressure"
    timed_flags = ["-DXTS_TEST_TCP_WRITE_DEADLINE"] if timed_write else []
    run([cc, *timed_flags, "-std=c11", "-pedantic-errors", "-Wall", "-Wextra", "-Werror", "-O1",
         "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-I", runtime,
         ROOT / "bootstrap/async_tcp_backpressure_probe.c", runtime / "async_loop.c", runtime / "async_tcp.c",
         "-o", pressure], work)
    assert run([pressure], work).stdout == "TCP send backpressure waits for POLLOUT while a timer drains the peer\n"
    verify_peer(xtsc, work)

    invalid = work / "invalid.xts"
    for source, diagnostic in NEGATIVES:
        invalid.write_text(IMPORTS + source + "\n", encoding="utf-8")
        report = json.loads(xtsc(invalid, "--check", "--json", status=1).stdout)
        assert not report["success"] and report["diagnostics"][0]["code"] == diagnostic, (source, report)
    if timed_write:
        invalid.write_text(IMPORTS + '''async fn main(): Promise<void> {
  const data: Array<u8, 1> = [0];
  await net.writeAsync({handle: 0}, data, 0, -1);
}
''', encoding="utf-8")
        report = json.loads(xtsc(invalid, "--check", "--json", status=1).stdout)
        diagnostic = report["diagnostics"][0]
        assert diagnostic["code"] == "argument_type" and diagnostic["argument"] == 4, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--bundle", type=Path)
    mode.add_argument("--compiler", type=Path)
    args = parser.parse_args()
    bundle = args.bundle.resolve() if args.bundle else None
    cc = os.environ.get("XTSC_CC", "clang")
    for compiler in bundle_compilers(bundle) if bundle else (args.compiler.resolve(),):
        with tempfile.TemporaryDirectory(prefix="xts-async-tcp-") as folder:
            verify(compiler, bundle / "sources" if bundle else ROOT, Path(folder).resolve(), bundle is not None, cc)
        print(f"{compiler.parent.name}: async TCP, timers, cross-module joins, EOF and close wakeups passed", flush=True)


if __name__ == "__main__":
    main()
