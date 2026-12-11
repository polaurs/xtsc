#!/usr/bin/env python3
"""Exercise the public HTTP router with compiled servers and local HTTP clients."""

import argparse
from contextlib import closing
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from bootstrap import ROOT
from self_host import bundle_compilers
from verify_http_health import client, response_headers, run, running_server


TEXT = "text/plain; charset=utf-8"
JSON = "application/json"
HELLO = "你好，XTS！".encode()
HELLO_HEAD = "显式 HEAD".encode()


def exchange(connection, method, path, status, body=None, *, expected=b"", headers=None):
    connection.request(method, path, body=body, headers={} if headers is None else headers,
                       encode_chunked=headers is not None and "Transfer-Encoding" in headers)
    response = connection.getresponse()
    received = response.read()
    assert response.status == status, (method, path, response.status, received)
    assert received == expected, (method, path, received)
    return response


def request(port, *arguments, **options):
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as connection:
        return exchange(connection, *arguments, **options)


def verify_head(port, path, status, size, content_type):
    with client(port) as peer, peer.makefile("rb") as incoming:
        peer.sendall(f"HEAD {path} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n".encode("ascii"))
        packet = incoming.read(4097)
    head, separator, body = packet.partition(b"\r\n\r\n")
    assert separator and not body, packet
    headers = response_headers(head, status)
    assert headers.get(b"content-length") == [str(size).encode()], headers
    assert headers.get(b"content-type") == [content_type.encode()], headers


def verify_requests(port):
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as connection:
        health = exchange(connection, "GET", "/health?ready=1", 204)
        assert health.getheader("Content-Length") is None and health.getheader("Content-Type") is None
        peer = connection.sock
        hello = exchange(connection, "GET", "/hello", 200, expected=HELLO)
        assert hello.getheader("Content-Type") == TEXT
        assert hello.getheader("Content-Length") == str(len(HELLO))
        assert connection.sock is peer

        connection.request("GET", "/data")
        metadata = connection.getresponse()
        encoded = metadata.read()
        assert metadata.status == 200 and json.loads(encoded) == {"message": "上海 🌲", "ok": True}, encoded
        assert metadata.getheader("Content-Type") == JSON
        assert metadata.getheader("Content-Length") == str(len(encoded))
        assert connection.sock is peer

    verify_head(port, "/data", 200, len(encoded), JSON)
    verify_head(port, "/hello", 202, len(HELLO_HEAD), TEXT)
    request(port, "GET", "/items/alpha?key=ignored", 200, expected=b"alpha")
    request(port, "GET", "/items/%61", 200, expected=b"%61")
    request(port, "GET", "/items/latest", 200, expected=b"latest item")
    request(port, "POST", "/items/latest", 201, b"new", expected=b"latest:new")
    request(port, "DELETE", "/items/value", 204)

    payload = "山\x00🌲".encode()
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as connection:
        exchange(connection, "POST", "/items/value", 201, payload, expected=b"value:" + payload)
        peer = connection.sock
        exchange(connection, "POST", "/items/chunked", 201, (payload[:1], payload[1:]),
                 expected=b"chunked:" + payload, headers={"Transfer-Encoding": "chunked"})
        exchange(connection, "GET", "/items/end", 200, expected=b"end")
        assert connection.sock is peer
    request(port, "POST", "/items/value", 400, b"\xe5")

    for path in ("/missing", "/items/", "/items/alpha/extra", "/hello/"):
        assert request(port, "GET", path, 404).getheader("Allow") is None
    error = request(port, "PATCH", "/items/alpha?untouched=1", 405)
    assert error.getheader("Allow") == "GET, HEAD, POST, DELETE", error.headers
    error = request(port, "PUT", "/hello", 405, b"")
    assert error.getheader("Allow") == "GET, HEAD", error.headers


def verify_invalid_registration(compiler, source, work, resources, cc):
    valid = 'http.route(app, "GET", "/health", health)'
    invalid = 'http.route(app, "GET", "/health/:unused/extra", health)'
    example = source.read_text(encoding="utf-8")
    assert example.count(valid) == 1
    fixture = work / "invalid-router.xts"
    fixture.write_text(example.replace(valid, invalid), encoding="utf-8")
    executable = work / "invalid-router"
    run([compiler, fixture, "--cc", cc, *resources, "--no-cache", "-o", executable], work)
    result = subprocess.run([executable], cwd=work, capture_output=True, timeout=5)
    assert result.returncode == 3 and not result.stderr, result


def verify(compiler, sources, work, resources, cc):
    source = sources / "examples/http-router-server.xts"
    run([compiler, "fmt", "--check", source], work)
    for mode in ("whole", "incremental"):
        executable = work / mode
        command = [compiler, source, "--release", "--cc", cc, *resources, "-o", executable]
        if mode == "incremental":
            command.extend(("--incremental", "--cache-dir", work / "cache", "--verbose"))
        else:
            command.append("--no-cache")
        cold = run(command, work)
        if mode == "incremental":
            compiled = re.search(r"^xtsc: module objects: 0 hit, ([1-9][0-9]*) compiled$", cold.stderr, re.M)
            assert compiled, cold.stderr
            warm = run(command, work)
            assert f"xtsc: module objects: {compiled[1]} hit, 0 compiled" in warm.stderr, warm.stderr
        with running_server(executable, work) as port:
            verify_requests(port)
        print(f"{compiler.parent.name} {mode}: typed routes, path parameters, methods, and responses passed", flush=True)
    verify_invalid_registration(compiler, source, work, resources, cc)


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
        with tempfile.TemporaryDirectory(prefix="xts-http-router-") as directory:
            verify(compiler, sources, Path(directory).resolve(), resources, cc)


if __name__ == "__main__":
    main()
