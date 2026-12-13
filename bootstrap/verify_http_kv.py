#!/usr/bin/env python3
"""Verify HTTP request bodies and shared KV state on the native event loop."""

import argparse
from contextlib import closing
import http.client
import os
from pathlib import Path
import re
import select
import signal
import socket
import tempfile

from bootstrap import ROOT
from self_host import bundle_compilers
from verify_http_health import (
    CHUNKED, ECHO_TYPE, chunk_frame, client, framed_response, post_head, response, response_headers,
    run, running_server,
)


VALUE_LIMIT = 16_384
TEXT_TYPE = b"text/plain; charset=utf-8"
ROUTE = "/kv/test_key-1"
UNICODE = "上海 🌲\x00".encode()
BODY_ECHO_SERVER = """import * as http from "http";
import { RequestHead, ServerResponse } from "http";
import * as net from "net";
import * as std from "std";

fn route(data: Slice<u8>, head: RequestHead, body: Slice<u8>): ServerResponse {
  // The last path byte selects the expected length: 0, 4, or L (16 KiB).
  const testCase = data[head.targetEnd - 1];
  let expectedLength: usize = 0;
  if (testCase == 52) { expectedLength = 4; }
  if (testCase == 76) { expectedLength = 16384; }
  if (body.length != expectedLength) {
    return { status: 400, text: "", echo: false, allowPost: false };
  }
  if (body.length != 0 && (body[0] != 90 || body[body.length - 1] != 165)) {
    return { status: 400, text: "", echo: false, allowPost: false };
  }
  return { status: 200, text: "", echo: true, allowPost: false };
}

async fn main(): Promise<i32> {
  const listening = net.listen(net.ipv4(127, 0, 0, 1, 0));
  if (!listening.ok) { return 1; }
  const listener = listening.listener;
  std.println(listener.port);
  await http.createServerWithBody(listener, 2, route);
  return 0;
}
"""


def exchange(connection, method, path, status, body=None, *, expect=b""):
    connection.request(method, path, body=body)
    reply = connection.getresponse()
    received = reply.read()
    assert (reply.status, received) == (status, expect), (method, path, reply.status, received[:64])


def request(port, *args, **kwargs):
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as connection:
        exchange(connection, *args, **kwargs)


def put_head(path, *headers):
    lines = [f"PUT {path} HTTP/1.1", "Host: localhost", *headers, "", ""]
    return "\r\n".join(lines).encode("ascii")


def verify_pipeline(port):
    head = put_head(ROUTE, "Transfer-Encoding: chunked")
    split_value = UNICODE[:1], UNICODE[1:]
    chunks = b"".join(f"{len(part):X}\r\n".encode("ascii") + part + b"\r\n" for part in split_value)
    next_head = f"GET {ROUTE} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n".encode("ascii")
    with client(port) as peer, peer.makefile("rb") as incoming:
        peer.sendall(head + chunks[:4])
        assert not select.select([peer], [], [], 0.05)[0]
        peer.sendall(chunks[4:] + b"0\r\n\r\n" + next_head)
        # A 204 reply has no Content-Length field and consumes no body bytes.
        lines = []
        remaining = 4096
        while True:
            line = incoming.readline(remaining)
            assert line.endswith(b"\r\n"), line
            remaining -= len(line)
            if line == b"\r\n":
                break
            lines.append(line[:-2])
        headers = response_headers(b"\r\n".join(lines), 204)
        assert b"content-length" not in headers, headers
        assert headers.get(b"connection") == [b"keep-alive"], headers
        framed_response(incoming, 200, UNICODE, TEXT_TYPE, connection=b"close")
        assert incoming.read(1) == b""


def verify_requests(port, *, routed=False):
    request(port, "GET", ROUTE, 404)
    request(port, "PUT", ROUTE, 204, b"first value")
    request(port, "GET", ROUTE, 200, expect=b"first value")
    request(port, "GET", ROUTE, 400, b"unexpected body")
    request(port, "GET", ROUTE, 200, expect=b"first value")
    verify_pipeline(port)
    request(port, "GET", ROUTE, 200, expect=UNICODE)
    if routed:
        request(port, "GET", ROUTE + "?format=text/utf8", 200, expect=UNICODE)
    request(port, "PUT", ROUTE, 400, b"\xe4\xb8")
    request(port, "GET", ROUTE, 200, expect=UNICODE)
    request(port, "PUT", ROUTE, 204, b"")
    request(port, "GET", ROUTE, 200)
    request(port, "GET", "/kv/", 404)
    request(port, "GET", "/kv/a.b", 404)
    request(port, "GET", "/kv/" + "k" * 65, 404)
    if routed:
        request(port, "GET", ROUTE + "/child", 404)
        request(port, "GET", ROUTE.replace("-", "%2D"), 404)
        with client(port) as peer:
            peer.sendall(post_head(ROUTE.encode("ascii"), length=0))
            response(peer, 405, allow=b"GET, HEAD, PUT")
    else:
        request(port, "POST", ROUTE, 501, b"")

    maximum_route = "/kv/" + "k" * 64
    maximum = "界".encode() + b"v" * (VALUE_LIMIT - 3)
    request(port, "PUT", maximum_route, 204, maximum)
    request(port, "GET", maximum_route, 200, expect=maximum)
    with client(port) as peer:
        peer.sendall(put_head(maximum_route, f"Content-Length: {VALUE_LIMIT + 1}", "Connection: close"))
        response(peer, 413)
    with client(port) as peer:
        peer.sendall(put_head(maximum_route, "Transfer-Encoding: chunked", "Connection: close")
                     + f"{VALUE_LIMIT + 1:X}\r\n".encode("ascii"))
        response(peer, 413)
    with client(port) as peer:
        peer.sendall(put_head(maximum_route, "Content-Length: 8", "Connection: close") + b"partial")
        peer.shutdown(socket.SHUT_WR)
        response(peer, 400)
    # A partially delivered update must neither block another peer nor change the map.
    with client(port) as slow:
        slow.sendall(put_head(maximum_route, "Content-Length: 8", "Connection: close") + b"partial")
        assert not select.select([slow], [], [], 0.05)[0]
        request(port, "GET", maximum_route, 200, expect=maximum)
        assert not select.select([slow], [], [], 0)[0]
        response(slow, 408)
    request(port, "GET", maximum_route, 200, expect=maximum)


def verify_overwrites(port):
    block = b"XTS0123456789abc" * 255
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as connection:
        for number in range(8000):
            value = f"{number:04d} ".encode("ascii") + block
            exchange(connection, "PUT", ROUTE, 204, value)
            if number % 1000 == 0:
                exchange(connection, "GET", ROUTE, 200, expect=value)
        exchange(connection, "GET", ROUTE, 200, expect=value)


def verify_body_echo(compiler, work, resources, cc):
    source = work / "body-echo.xts"
    source.write_text(BODY_ECHO_SERVER, encoding="utf-8")
    executable = work / "body-echo"
    run([compiler, source, "--cc", cc, "--release", *resources, "-o", executable], work)
    maximum = b"Z" + bytes(range(256)) * 63 + bytes(range(254)) + b"\xa5"
    assert len(maximum) == VALUE_LIMIT
    with running_server(executable, work) as port:
        for path, body in ((b"/echo/0", b""), (b"/echo/4", b"Z\x00\xff\xa5"), (b"/echo/L", maximum)):
            content_type = ECHO_TYPE if body else None
            with client(port) as peer:
                peer.sendall(post_head(path, length=len(body)) + body)
                response(peer, 200, body, content_type)
            chunks = chunk_frame(body[:1]) + chunk_frame(body[1:]) if body else b""
            with client(port) as peer:
                peer.sendall(post_head(path, extra=(CHUNKED,)) + chunks + b"0\r\n\r\n")
                response(peer, 200, body, content_type)


def verify(compiler, sources, work, resources, cc):
    from verify_http_soak import MIB, start_server, stop_server

    example = sources / "examples/http-kv-server.xts"
    routed = (example.parent / "http-router-server.xts").is_file()
    run([compiler, "fmt", "--check", example], work)
    for mode in ("whole", "incremental"):
        executable = work / mode
        arguments = [compiler, example, "--cc", cc, "--release", *resources, "-o", executable]
        if mode == "incremental":
            arguments.extend(("--incremental", "--cache-dir", work / "cache", "--verbose"))
        cold = run(arguments, work)
        if mode == "incremental":
            compiled = re.search(r"^xtsc: module objects: 0 hit, ([1-9][0-9]*) compiled$", cold.stderr, re.M)
            assert compiled, cold.stderr
            warm = run(arguments, work)
            assert f"xtsc: module objects: {compiled[1]} hit, 0 compiled" in warm.stderr, warm.stderr
        child, port = start_server(executable, work)
        try:
            verify_requests(port, routed=routed)
            verify_overwrites(port)
        finally:
            peak = stop_server(child)
            _, errors = child.communicate(timeout=5)
        assert child.returncode == -signal.SIGTERM and not errors, (child.returncode, errors)
        assert peak is not None and peak <= 32 * MIB, (mode, peak)
        print(f"{compiler.parent.name} {mode}: HTTP KV passed with peak RSS {peak / MIB:.2f} MiB", flush=True)
    verify_body_echo(compiler, work, resources, cc)
    print(f"{compiler.parent.name}: body-aware echo passed", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--bundle", type=Path)
    source.add_argument("--compiler", type=Path)
    args = parser.parse_args()
    bundle = args.bundle.resolve(strict=True) if args.bundle else None
    compilers = bundle_compilers(bundle) if bundle else (args.compiler.resolve(strict=True),)
    sources = bundle / "sources" if bundle else ROOT
    resources = () if bundle else ("--std", sources / "stdlib/std.xts", "--runtime-dir", sources / "src")
    cc = os.environ.get("XTSC_CC", "clang")
    for compiler in compilers:
        with tempfile.TemporaryDirectory(prefix="xts-http-kv-") as directory:
            verify(compiler, sources, Path(directory).resolve(), resources, cc)


if __name__ == "__main__":
    main()
