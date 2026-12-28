#!/usr/bin/env python3
"""Smoke-test the Linux native XTS bundle without fixed ports."""

import argparse
import ctypes
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import select
import socket
import subprocess
import tempfile


TCP_READ = '''import { net, task } from "std";
import { TcpStream } from "net";

async fn readByte(stream: TcpStream, timeout: u32): Promise<i32> {
  let data: Array<u8, 1>;
  const result = await net.readAsync(stream, data, timeout);
  if (result.kind == "error") { return 0 - (result.code as i32); }
  if (result.kind == "eof") { return 0; }
  return data[0] as i32;
}

fn announce(): void { std.println("worker-free"); }

async fn main(): Promise<i32> {
  const bound = net.listen(net.ipv4(127, 0, 0, 1, 0));
  if (!bound.ok) { return 1; }
  std.println(bound.listener.port);
  const client = await net.acceptAsync(bound.listener);
  if (!client.ok || !net.close(bound.listener).ok) { return 2; }
  const deadline = task.spawn(readByte, client.stream, 30);
  const timedOut = await deadline;
  const again = await deadline;
  if (timedOut != -7 || again != -7) { return 3; }
  std.println("timeout=7");
  const pending = task.spawn(readByte, client.stream, 3000);
  const available = task.spawn(announce);
  await available;
  const byte = await pending;
  if (!net.close(client.stream).ok || byte != 42) { return 4; }
  std.println(byte);
  return 0;
}
'''


def run(*command, cwd, expected=0, input=None):
    result = subprocess.run(command, cwd=cwd, input=input, capture_output=True, timeout=120)
    assert result.returncode == expected, (command, result.returncode, result.stdout[:1000], result.stderr[:3000])
    return result.stdout


def line(process):
    assert select.select([process.stdout], [], [], 8)[0], "timed out waiting for program output"
    result = process.stdout.readline()
    assert result, process.stderr.read() if process.poll() is not None else "unexpected EOF"
    return result.rstrip()


def verify(bundle, compiler, work):
    sources = bundle / "sources"
    examples = sources / "examples"
    check = json.loads(run(compiler, examples / "main.xts", "--check", "--json", cwd=work))
    assert check["success"] and not check["diagnostics"], check
    assert run(compiler, "run", examples / "main.xts", "--release", cwd=work) == b"sum=15\n"
    run(compiler, "run", examples / "codegen.xts", "--release", cwd=work, expected=42)
    assert run(compiler, "run", examples / "composition.xts", "--release", cwd=work) == b"3\n"
    assert run(compiler, "run", examples / "task-tcp.xts", "--release", cwd=work) == b"pong\n"
    assert run(compiler, "run", examples / "no-alloc-bounded.xts", "--no-alloc", cwd=work) == b"xitem-7\n2\n5\n4\n"

    main = examples / "main.xts"
    path = str(main).encode().hex()
    requests = f"check 1 {path}\ncheck 2 {path}\n".encode()
    response = run(compiler, "check-server", input=requests, cwd=work)
    greeting, frames = response.split(b"\n", 1)
    assert greeting == b"XTS-CHECK-SERVER 2", greeting
    for seq in (1, 2):
        header, payload = frames.split(b"\n", 1)
        request_id, count = map(int, header.split())
        assert request_id == seq and json.loads(payload[:count]) == check, header
        assert payload[count:count + 1] == b"\n", header
        frames = payload[count + 1:]
    assert not frames, frames[:100]

    library = work / "answer.xts"
    library.write_text("export fn answer(): i32 { return 42; }\n", encoding="utf8")
    run(compiler, library, "--emit=dylib", "--release", cwd=work)
    header = library.with_suffix(".h").read_text(encoding="utf8")
    symbol = re.search(r"\bint32_t (xts_api_answer_[0-9a-f]+)\(void\);", header)
    assert symbol, header
    answer = getattr(ctypes.CDLL(str(library.with_suffix(".so"))), symbol[1])
    assert answer() == 42

    format_input = work / "format.xts"
    format_input.write_text("fn main(): void {\nstd.println(1);\n}\n", encoding="utf8")
    format_input.chmod(0o640)
    run(compiler, "fmt", format_input, cwd=work)
    assert format_input.stat().st_mode & 0o777 == 0o640
    assert "  std.println(1);" in format_input.read_text(encoding="utf8")

    fixture = work / "tcp.xts"
    fixture.write_text(TCP_READ, encoding="utf8")
    binary = work / "tcp"
    run(compiler, fixture, "--release", "-o", binary, cwd=work)
    with subprocess.Popen(["stdbuf", "-oL", binary], cwd=work, env={**os.environ, "XTS_TASK_WORKERS": "1"},
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0) as process:
        try:
            with socket.create_connection(("127.0.0.1", int(line(process))), timeout=5) as peer:
                assert line(process) == b"timeout=7"
                assert line(process) == b"worker-free"
                peer.sendall(b"*")
                assert line(process) == b"42"
            assert process.wait(timeout=5) == 0, process.stderr.read()
        finally:
            if process.poll() is None:
                process.kill()

    http = work / "http"
    run(compiler, examples / "http-health-server.xts", "--release", "-o", http, cwd=work)
    with subprocess.Popen(["stdbuf", "-oL", http], cwd=work, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          bufsize=0) as process:
        try:
            connection = HTTPConnection("127.0.0.1", int(line(process)), timeout=5)
            try:
                for path, body in (("/health", b""), ("/hello", "你好，XTS！\n".encode())):
                    connection.request("GET", path)
                    response = connection.getresponse()
                    assert response.status == 200 and response.read() == body, (path, response.status)
            finally:
                connection.close()
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
    print(f"{compiler.parent.name}: check/server, fmt, no-alloc, ELF shared library, TCP and HTTP passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    args = parser.parse_args()
    bundle = args.bundle.resolve(strict=True)
    if not __debug__:
        parser.error("requires Python assertions enabled")
    for stage in ("stage2", "stage3"):
        with tempfile.TemporaryDirectory(prefix="xts-linux-") as scratch:
            verify(bundle, bundle / stage / "xtsc", Path(scratch))
