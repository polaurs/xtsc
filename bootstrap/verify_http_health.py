#!/usr/bin/env python3
"""Verify HTTP/1.1 routing, responses and persistence on native async TCP."""

import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import re
import select
import shutil
import socket
import subprocess
import tempfile
import time

from bootstrap import ROOT
from self_host import bundle_compilers


KEEP_REQUEST = b"GET /health HTTP/1.1\r\nHost: localhost\r\n\r\n"
REQUEST = KEEP_REQUEST[:-2] + b"Connection: close\r\n\r\n"
KEEP_HELLO_REQUEST = KEEP_REQUEST.replace(b"/health", b"/hello")
HELLO_REQUEST = REQUEST.replace(b"/health", b"/hello")
HELLO_BODY = "你好，XTS！\n".encode("utf-8")
TEXT_TYPE = b"text/plain; charset=utf-8"
ECHO_TYPE = b"application/octet-stream"
ECHO_BODY = bytes(range(256)) * 3 + b"\r\n\r\n" + HELLO_BODY
ECHO_LIMIT = 16_384
CHUNKED = b"Transfer-Encoding: chunked"
CHUNK_LINE_LIMIT = 4096
CHUNK_METADATA_LIMIT = 128 * 1024
WRITE_STRESS_LIMIT = 2 * 1024 * 1024
REQUEST_LIMIT = 16
SHORT_SEND = '''#include <sys/socket.h>
ssize_t xts_test_send(int socket, const void *buffer, size_t size, int flags) {
  return send(socket, buffer, size < 7 ? size : 7, flags);
}
'''
SMALL_SEND_BUFFER = '''#include <arpa/inet.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <unistd.h>

static void trace(const char *event, int fd) {
  struct sockaddr_in peer;
  socklen_t length = sizeof(peer);
  if (getpeername(fd, (struct sockaddr *)&peer, &length) != 0 ||
      length != sizeof(peer) || peer.sin_family != AF_INET) return;
  FILE *log = fopen("write-events.log", "a");
  if (log == NULL) abort();
  if (fprintf(log, "%s %u\\n", event, (unsigned)ntohs(peer.sin_port)) < 0 ||
      fclose(log) != 0) abort();
}

int xts_test_accept(int fd, struct sockaddr *address, socklen_t *length) {
  int accepted = accept(fd, address, length);
  const int size = 4096;
  if (accepted >= 0 && setsockopt(accepted, SOL_SOCKET, SO_SNDBUF, &size, sizeof(size)) != 0) abort();
  return accepted;
}

ssize_t xts_test_send(int fd, const void *buffer, size_t size, int flags) {
  const ssize_t sent = send(fd, buffer, size, flags);
  const int error = errno;
  if (sent < 0 && (error == EAGAIN || error == EWOULDBLOCK)) trace("blocked", fd);
  errno = error;
  return sent;
}

int xts_test_close(int fd) {
  trace("closed", fd);
  return close(fd);
}
'''


def run(command, work, *, text=True):
    result = subprocess.run(command, cwd=work, capture_output=True, text=text, timeout=40)
    assert result.returncode == 0, (command, result)
    return result


@contextmanager
def running_server(binary, work):
    import pty

    reader, writer = pty.openpty()
    try:
        child = subprocess.Popen([binary], cwd=work, stdout=writer, stderr=subprocess.PIPE)
    except BaseException:
        os.close(reader)
        raise
    finally:
        os.close(writer)
    try:
        with os.fdopen(reader, "rb", buffering=0) as stdout:
            assert select.select([stdout], [], [], 8)[0], child.poll()
            port = int(stdout.readline())
            assert 0 < port <= 65535, port
            yield port
            assert child.poll() is None, child.returncode
    finally:
        if child.poll() is None:
            child.terminate()
        _, error = child.communicate(timeout=8)
        assert not error, error


def client(port):
    return socket.create_connection(("127.0.0.1", port), timeout=5)


def response_headers(head, status):
    lines = head.split(b"\r\n")
    assert lines[0].split(b" ", 2)[:2] == [b"HTTP/1.1", str(status).encode()], head
    headers = {}
    for line in lines[1:]:
        name, colon, value = line.partition(b":")
        assert colon, head
        headers.setdefault(name.lower(), []).append(value.strip())
    return headers


def verify_headers(headers, expected_body, content_type, allow, connection):
    assert headers.get(b"content-length") == [str(len(expected_body)).encode()], headers
    assert headers.get(b"connection") == [connection], headers
    if content_type is not None:
        assert headers.get(b"content-type") == [content_type], headers
    if allow is not None:
        assert headers.get(b"allow") == [allow], headers


def verify_body(body, expected_body):
    assert body == expected_body, (len(body), len(expected_body), body[:64], expected_body[:64])


def verify_response(received, status, expected_body=b"", content_type=None, allow=None):
    head, end, body = received.partition(b"\r\n\r\n")
    assert end, received
    headers = response_headers(head, status)
    verify_headers(headers, expected_body, content_type, allow, b"close")
    verify_body(body, expected_body)


def framed_response(incoming, status, expected_body=b"", content_type=None, *, connection=b"keep-alive"):
    lines = []
    available = 4096
    while True:
        line = incoming.readline(available)
        assert line.endswith(b"\r\n"), line
        available -= len(line)
        if line == b"\r\n":
            break
        lines.append(line[:-2])
    headers = response_headers(b"\r\n".join(lines), status)
    verify_headers(headers, expected_body, content_type, None, connection)
    length = int(headers[b"content-length"][0])
    verify_body(incoming.read(length), expected_body)


def response(peer, status, expected_body=b"", content_type=None, allow=None):
    received = bytearray()
    while True:
        chunk = peer.recv(4096)
        if not chunk:
            break
        received.extend(chunk)
        assert len(received) <= 4096 + len(expected_body), received
    verify_response(bytes(received), status, expected_body, content_type, allow)


def curl_response(port, work, route, expected_body=b"", content_type=None, *, arguments=()):
    curl = ["/usr/bin/curl", "--noproxy", "*", "--http1.1", "--silent", "--show-error",
            "--max-time", "5", "--include", "--raw", "--header", "Connection: close",
            *arguments, f"http://127.0.0.1:{port}{route}"]
    verify_response(run(curl, work, text=False).stdout, 200, expected_body, content_type)


def fragmented(port, request, expected_body=b"", content_type=None):
    with client(port) as peer:
        for part in (request[:8], request[8:-2], request[-2:-1]):
            peer.sendall(part)
            assert not select.select([peer], [], [], 0.05)[0]
        peer.sendall(request[-1:])
        response(peer, 200, expected_body, content_type)


def verify_http(port, work):
    with client(port) as idle:
        curl_response(port, work, "/health")
        assert not select.select([idle], [], [], 0)[0], "idle request was completed before the other client"
        response(idle, 408)
    with client(port) as slow:
        start = time.monotonic()
        slow.sendall(b"GET /h")
        assert not select.select([slow], [], [], 0.05)[0]
        curl_response(port, work, "/hello", HELLO_BODY, TEXT_TYPE)
        assert not select.select([slow], [], [], 0)[0], "partial request was completed before /hello"
        time.sleep(max(0, 1.1 - (time.monotonic() - start)))
        slow.sendall(b"ealth")
        slow.settimeout(1.5)
        response(slow, 408)
    fragmented(port, HELLO_REQUEST, HELLO_BODY, TEXT_TYPE)

    cases = (
        (REQUEST.replace(b"/health", b"/unknown"), 404),
        (REQUEST.replace(b"GET ", b"HEAD "), 405),
        (HELLO_REQUEST.replace(b"GET ", b"HEAD "), 405),
        (REQUEST.replace(b"Host:", b"Host :"), 400),
        (REQUEST.replace(b"Host: localhost", b"Host: example:abc"), 400),
        (REQUEST.replace(b"Host: localhost", b"Host: ["), 400),
        (REQUEST.replace(b"Host: localhost\r\n", b""), 400),
        (REQUEST.replace(b"\r\n\r\n", b"\r\nContent-Length: 1\r\n\r\n"), 400),
    )
    for request, status in cases:
        with client(port) as peer:
            peer.sendall(request)
            response(peer, status, allow=b"GET" if status == 405 else None)
    prefix = HELLO_REQUEST[:-2] + b"X-Large: "
    with client(port) as peer:
        ending = b"\r\n\r\n"
        peer.sendall(prefix + b"x" * (4096 - len(prefix) - len(ending)) + ending)
        response(peer, 200, HELLO_BODY, TEXT_TYPE)
    with client(port) as peer:
        peer.sendall(prefix + b"x" * (4096 - len(prefix)))
        response(peer, 431)


def post_head(path=b"/echo", *, length=None, extra=(), close=True):
    lines = [b"POST " + path + b" HTTP/1.1", b"Host: localhost"]
    if length is not None:
        lines.append(b"Content-Length: " + str(length).encode("ascii"))
    if close:
        lines.append(b"Connection: close")
    return b"\r\n".join((*lines, *extra, b"", b""))


def fragmented_echo(port):
    head = post_head(length=len(ECHO_BODY))
    with client(port) as peer:
        for part in (head[:-1], head[-1:] + ECHO_BODY[:37], ECHO_BODY[37:540]):
            peer.sendall(part)
            assert not select.select([peer], [], [], 0.05)[0]
        peer.sendall(ECHO_BODY[540:])
        response(peer, 200, ECHO_BODY, ECHO_TYPE)


def verify_echo(port, work, *, has_chunked):
    data = work / "echo.bin"
    data.write_bytes(ECHO_BODY)
    curl_response(port, work, "/echo", ECHO_BODY, ECHO_TYPE,
                  arguments=("--data-binary", f"@{data}"))
    # The first write contains a complete head and the first bytes of the body.
    with client(port) as peer:
        peer.sendall(post_head(length=len(ECHO_BODY)) + ECHO_BODY)
        response(peer, 200, ECHO_BODY, ECHO_TYPE)
    fragmented_echo(port)
    with client(port) as peer:
        peer.sendall(post_head(length=0))
        response(peer, 200)
    with client(port) as peer:
        peer.sendall(post_head(extra=(b"cOnTeNt-LeNgTh:\t0001 \t",)) + b"\x00")
        response(peer, 200, b"\x00", ECHO_TYPE)
    with client(port) as peer:
        largest = bytes(range(256)) * (ECHO_LIMIT // 256)
        peer.sendall(post_head(length=ECHO_LIMIT) + largest)
        response(peer, 200, largest, ECHO_TYPE)
    with client(port) as peer:
        peer.sendall(post_head(length=5) + b"abc")
        peer.shutdown(socket.SHUT_WR)
        response(peer, 400)

    cases = (
        (post_head(), 411, None),
        (post_head(length=ECHO_LIMIT + 1), 413, None),
        (post_head(length="99999999999999999999999999999"), 413, None),
        (post_head(extra=(b"Content-Length: ",)), 400, None),
        (post_head(length="+1"), 400, None),
        (post_head(length="-1"), 400, None),
        (post_head(length="1, 1"), 400, None),
        (post_head(length="99999999999999999999999999999x"), 400, None),
        (post_head(length=0, extra=(b"content-length: 0",)), 400, None),
        (post_head(length=1, extra=(CHUNKED,)), 400, None),
        (post_head(length=8, extra=(b"Expect: 100-continue",)), 417, None),
        (post_head(length=8, extra=(b"eXpEcT: unexpected",)), 417, None),
        (REQUEST.replace(b"/health", b"/echo"), 405, b"POST"),
        (post_head(b"/health", length=0), 405, b"GET"),
        (post_head(b"/hello", length=0), 405, b"GET"),
    )
    if not has_chunked:
        cases += ((post_head(extra=(CHUNKED,)), 400, None),)
    for request, status, allow in cases:
        with client(port) as peer:
            peer.settimeout(1.5)
            peer.sendall(request)
            response(peer, status, allow=allow)

    with client(port) as slow:
        start = time.monotonic()
        head = post_head(length=4)
        slow.sendall(head[:-2])
        assert not select.select([slow], [], [], 0.05)[0]
        time.sleep(max(0, 1.1 - (time.monotonic() - start)))
        slow.sendall(head[-2:] + b"ab")
        assert not select.select([slow], [], [], 0.05)[0]
        curl_response(port, work, "/hello", HELLO_BODY, TEXT_TYPE)
        assert not select.select([slow], [], [], 0)[0], "partial body completed before /hello"
        # The 2-second budget started at the first header bytes, not at the body.
        deadline = start + 2.7
        remaining = deadline - time.monotonic()
        assert remaining > 0, "request deadline probe ran too slowly"
        slow.settimeout(remaining)
        response(slow, 408)
        assert time.monotonic() < deadline, "request body reset the read deadline"


def chunk_frame(body, extensions=b""):
    assert body
    return format(len(body), "X").encode("ascii") + extensions + b"\r\n" + body + b"\r\n"


def fragmented_chunked_echo(port):
    head = post_head(extra=(b"tRaNsFeR-EnCoDiNg:\t ChUnKeD\t",))
    first = chunk_frame(ECHO_BODY[:19], b' \t; name \t= "a;b\\\"c"; flag')
    second = chunk_frame(ECHO_BODY[19:])
    size_line_end = first.index(b"\r\n") + 2
    trailer = b"0;done\r\nX-Trace: checked\r\n\r\n"
    # Split the size digits, CRLF delimiters, second payload and final blank line.
    with client(port) as peer:
        for part in (head[:-1], head[-1:] + first[:1], first[1:size_line_end - 1],
                     first[size_line_end - 1:-1], first[-1:] + second[:500],
                     second[500:] + trailer[:-1]):
            peer.sendall(part)
            assert not select.select([peer], [], [], 0.03)[0], "echo before the terminal trailer CRLF"
        peer.sendall(trailer[-1:])
        response(peer, 200, ECHO_BODY, ECHO_TYPE)


def pipelined_chunked_echo(port):
    packet = (KEEP_REQUEST + post_head(extra=(CHUNKED,), close=False)
              + chunk_frame(ECHO_BODY[:11]) + chunk_frame(ECHO_BODY[11:])
              + b"0\r\nX-Trace: checked\r\n\r\n" + HELLO_REQUEST)
    with client(port) as peer, peer.makefile("rb") as incoming:
        peer.sendall(packet)
        framed_response(incoming, 200)
        framed_response(incoming, 200, ECHO_BODY, ECHO_TYPE)
        framed_response(incoming, 200, HELLO_BODY, TEXT_TYPE, connection=b"close")
        assert incoming.read(1) == b""


def verify_chunked_metadata(port, head):
    extension = b";x=" + b"a" * (CHUNK_LINE_LIMIT - len(b"1;x=\r\n"))
    frame = chunk_frame(b"x", extension)
    framing_length = len(frame) - 1  # One data byte does not count toward metadata.
    count = CHUNK_METADATA_LIMIT // framing_length
    terminal_prefix, terminal_end = b"0\r\nX-Trace: ", b"\r\n\r\n"
    value_length = CHUNK_METADATA_LIMIT - count * framing_length - len(terminal_prefix) - len(terminal_end)
    terminal = terminal_prefix + b"a" * value_length
    with client(port) as peer:
        peer.sendall(head + frame * count + terminal + terminal_end)
        response(peer, 200, b"x" * count, ECHO_TYPE)
    for encoded in (chunk_frame(b"x", extension + b"a") + b"0\r\n\r\n",
                    frame * count + terminal + b"a" + terminal_end):
        with client(port) as peer, peer.makefile("rb") as incoming:
            peer.sendall(head + encoded)
            framed_response(incoming, 400, connection=b"close")


def verify_chunked_echo(port, work):
    data = work / "chunked-echo.bin"
    data.write_bytes(ECHO_BODY)
    curl_response(port, work, "/echo", ECHO_BODY, ECHO_TYPE,
                  arguments=("--header", CHUNKED.decode("ascii"), "--data-binary", f"@{data}"))
    fragmented_chunked_echo(port)
    pipelined_chunked_echo(port)
    head = post_head(extra=(CHUNKED,))
    with client(port) as peer:
        peer.sendall(head + b"000\r\n\r\n")
        response(peer, 200)

    largest = bytes(range(256)) * (ECHO_LIMIT // 256)
    encoded = chunk_frame(largest[:4093]) + chunk_frame(largest[4093:])
    with client(port) as peer:
        peer.sendall(head + encoded + b"0\r\n\r\n")
        response(peer, 200, largest, ECHO_TYPE)
    with client(port) as peer:
        # A further nonempty chunk is already over budget from its size line.
        peer.sendall(head + encoded + b"1\r\n")
        response(peer, 413)

    invalid = (
        (post_head(extra=(CHUNKED, CHUNKED)), 400),
        (post_head(extra=(CHUNKED, b"Content-Length: 0")), 400),
        (post_head(length="99999999999999999999999999999", extra=(CHUNKED,)), 400),
        (post_head(extra=(b"Transfer-Encoding: gzip",)), 400),
        (post_head(extra=(b"Transfer-Encoding: gzip, chunked",)), 400),
        (post_head(extra=(b"Transfer-Encoding: chunked, chunked",)), 400),
        (post_head(extra=(b"Transfer-Encoding: chunked;x=1",)), 400),
        (head + b"-1\r\n", 400),
        (head + b"Z\r\n", 400),
        (head + b"\r\n", 400),
        (head + b"1\na\r\n0\r\n\r\n", 400),
        (head + b"1\r\na\rX", 400),
        (head + b'1;x="unclosed\r\n', 400),
        (head + b"5\r\nabc", 400),
        (head + b"0\r\nX-Trailer\r\n\r\n", 400),
        (head + b"0\r\nX-Trailer: value\r\n", 400),
        (head + b"100000000000000000000\r\n", 413),
    )
    for field in (b"Content-Length", b"Transfer-Encoding", b"Host", b"Connection"):
        invalid += ((head + b"0\r\n" + field + b": invalid\r\n\r\n", 400),)
    for packet, status in invalid:
        with client(port) as peer, peer.makefile("rb") as incoming:
            peer.sendall(packet)
            peer.shutdown(socket.SHUT_WR)
            framed_response(incoming, status, connection=b"close")

    verify_chunked_metadata(port, head)

    with client(port) as slow:
        start = time.monotonic()
        slow.sendall(head[:-2])
        assert not select.select([slow], [], [], 0.05)[0]
        time.sleep(max(0, 1.1 - (time.monotonic() - start)))
        slow.sendall(head[-2:] + b"4\r\nab")
        curl_response(port, work, "/hello", HELLO_BODY, TEXT_TYPE)
        assert not select.select([slow], [], [], 0)[0], "partial chunk completed before /hello"
        deadline = start + 2.7
        remaining = deadline - time.monotonic()
        assert remaining > 0, "request deadline probe ran too slowly"
        slow.settimeout(remaining)
        response(slow, 408)
        assert time.monotonic() < deadline, "chunked body reset the read deadline"


def pipelined(port, body):
    # One write crosses two message boundaries, and the body itself looks like
    # a head terminator. The next request starts only after Content-Length bytes.
    packet = KEEP_REQUEST + post_head(length=len(body), close=False) + body + HELLO_REQUEST
    with client(port) as peer, peer.makefile("rb") as incoming:
        peer.sendall(packet)
        framed_response(incoming, 200)
        framed_response(incoming, 200, body, ECHO_TYPE)
        framed_response(incoming, 200, HELLO_BODY, TEXT_TYPE, connection=b"close")
        assert incoming.read(1) == b""


def verify_persistence(port, work):
    with client(port) as peer, peer.makefile("rb") as incoming:
        peer.sendall(KEEP_REQUEST[:-2] + b"Connection: disclose, x-close\r\n\r\n")
        framed_response(incoming, 200)
        peer.sendall(KEEP_HELLO_REQUEST)
        framed_response(incoming, 200, HELLO_BODY, TEXT_TYPE)
        # An explicit close token wins over both list items and later fields.
        peer.sendall(KEEP_REQUEST[:-2] + b"cOnNeCtIoN: other,\tClOsE , keep-alive\r\n"
                     b"Connection: keep-alive\r\n\r\n")
        framed_response(incoming, 200, connection=b"close")
        assert incoming.read(1) == b""

    pipelined(port, b"\x00\xff\r\n\r\n" + HELLO_BODY)
    pipelined(port, ECHO_BODY)

    with client(port) as peer, peer.makefile("rb") as incoming:
        peer.sendall(KEEP_REQUEST * REQUEST_LIMIT)
        for _ in range(REQUEST_LIMIT - 1):
            framed_response(incoming, 200)
        framed_response(incoming, 200, connection=b"close")
        assert incoming.read(1) == b""

    with client(port) as peer, peer.makefile("rb") as incoming:
        peer.sendall(KEEP_REQUEST)
        framed_response(incoming, 200)
        peer.sendall(KEEP_REQUEST[:-2] + b"Connection: cl ose\r\n\r\n")
        framed_response(incoming, 400, connection=b"close")
        assert incoming.read(1) == b""

    with client(port) as idle, idle.makefile("rb") as incoming:
        idle.sendall(KEEP_REQUEST)
        framed_response(incoming, 200)
        curl_response(port, work, "/hello", HELLO_BODY, TEXT_TYPE)
        assert not select.select([idle], [], [], 0)[0], "keep-alive closed before the other client"
        idle.settimeout(3)
        assert incoming.read(1) == b"", "idle reused connection sent an unsolicited response"

    with client(port) as slow, slow.makefile("rb") as incoming:
        slow.sendall(KEEP_REQUEST)
        framed_response(incoming, 200)
        slow.sendall(b"GET /h")
        slow.settimeout(3)
        framed_response(incoming, 408, connection=b"close")
        assert incoming.read(1) == b""


@contextmanager
def slow_reader(port, packet):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as peer:
        peer.settimeout(3)
        # Set the advertised receive window before the TCP handshake.
        peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024)
        peer.connect(("127.0.0.1", port))
        peer.sendall(packet)
        yield peer.getsockname()[1]


def write_events(log):
    return set(log.read_text().splitlines()) if log.exists() else set()


def wait_for_block(log, peer):
    deadline = time.monotonic() + 1
    while f"blocked {peer}" not in write_events(log):
        assert time.monotonic() < deadline, (peer, "expected kernel write backpressure", write_events(log))
        time.sleep(0.005)
    return time.monotonic()


def verify_write_timeout(port, work):
    log = work / "write-events.log"
    payload = bytes(range(256)) * (WRITE_STRESS_LIMIT // 256)
    packet = post_head(length=len(payload)) + payload
    with slow_reader(port, packet) as first:
        blocked = wait_for_block(log, first)
        curl_response(port, work, "/hello", HELLO_BODY, TEXT_TYPE)
        assert f"closed {first}" not in write_events(log), "slow writer closed before the healthy client replied"
        with slow_reader(port, packet) as second:
            wait_for_block(log, second)
            with client(port) as queued:
                queued.settimeout(3.5)
                queued.sendall(HELLO_REQUEST)
                assert not select.select([queued], [], [], 0.1)[0], "both workers were not still busy"
                response(queued, 200, HELLO_BODY, TEXT_TYPE)
                elapsed = time.monotonic() - blocked
                assert 1.5 <= elapsed < 3.25, ("write deadline", elapsed, write_events(log))
                assert f"closed {first}" in write_events(log), "worker recovered without closing the blocked writer"


def verify(compiler, sources, work, bundled, cc):
    def xtsc(*args, std=None):
        resources = ["--cc", cc]
        if std is not None or not bundled:
            resources.extend(("--std", std if std is not None else sources / "stdlib/std.xts"))
        if not bundled:
            resources.extend(("--runtime-dir", sources / "src"))
        return run([compiler, *args, *resources], work)

    example = sources / "examples/http-health-server.xts"
    http = sources / "stdlib/http.xts"
    has_chunked = http.is_file() and "hasChunked: boolean" in http.read_text(encoding="utf-8")
    executable = work / "server"
    assert run([compiler, "fmt", "--check", example], work).stdout == f"formatted {example}\n"
    split = (example, "--release", "--incremental", "--cache-dir", work / "cache", "--verbose", "-o", executable)
    cold = xtsc(*split).stderr
    compiled = re.search(r"module objects: 0 hit, ([1-9][0-9]*) compiled", cold)
    assert compiled, cold
    warm = xtsc(*split).stderr
    assert f"module objects: {compiled[1]} hit, 0 compiled" in warm, warm
    with running_server(executable, work) as port:
        verify_http(port, work)
        verify_echo(port, work, has_chunked=has_chunked)
        if has_chunked:
            verify_chunked_echo(port, work)
        verify_persistence(port, work)

    c, shim = work / "server.c", work / "short-send.c"
    shim.write_text(SHORT_SEND, encoding="utf-8")
    xtsc(example, "--emit=c", "-o", c)
    native, limited = work / "native.o", work / "limited.o"
    flags = [cc, "-std=c11", "-pedantic-errors", "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
    run([*flags, "-I", sources / "src", "-Dsend=xts_test_send", "-c", c, "-o", native], work)
    run([*flags, "-c", shim, "-o", limited], work)
    run([*flags, native, limited, "-o", executable], work)
    with running_server(executable, work) as port:
        fragmented(port, REQUEST)
        fragmented(port, HELLO_REQUEST, HELLO_BODY, TEXT_TYPE)
        fragmented_echo(port)
        pipelined(port, ECHO_BODY)
        if has_chunked:
            fragmented_chunked_echo(port)
            pipelined_chunked_echo(port)

    # Darwin enlarges loopback receive windows. Widen only the test copy's
    # echo buffer so one response exceeds the window without inbound pipelining.
    echo_buffer = f"Array<u8, {ECHO_LIMIT}>"
    widened = f"Array<u8, {WRITE_STRESS_LIMIT}>"
    source = example.read_text(encoding="utf-8")
    if echo_buffer in source:
        # Older snapshots have the connection engine in the example.
        stress_source = work / "write-stress.xts"
        std_override = None
    else:
        stdlib = work / "stress-stdlib"
        shutil.copytree(sources / "stdlib", stdlib)
        std_override = stdlib / "std.xts"
        stress_source = stdlib / "http.xts"
        source = stress_source.read_text(encoding="utf-8")
    assert source.count(echo_buffer) == 1
    stress_source.write_text(source.replace(echo_buffer, widened), encoding="utf-8")
    xtsc(example if std_override is not None else stress_source, "--emit=c", "-o", c, std=std_override)
    shim.write_text(SMALL_SEND_BUFFER, encoding="utf-8")
    run([*flags, "-I", sources / "src", "-Daccept=xts_test_accept", "-Dsend=xts_test_send",
         "-Dclose=xts_test_close", "-c", c, "-o", native], work)
    run([*flags, "-c", shim, "-o", limited], work)
    run([*flags, native, limited, "-o", executable], work)
    with running_server(executable, work) as port:
        verify_write_timeout(port, work)
    return has_chunked


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--bundle", type=Path)
    mode.add_argument("--compiler", type=Path)
    args = parser.parse_args()
    bundle = args.bundle.resolve() if args.bundle else None
    cc = os.environ.get("XTSC_CC", "clang")
    for compiler in bundle_compilers(bundle) if bundle else (args.compiler.resolve(),):
        with tempfile.TemporaryDirectory(prefix="xts-http-health-") as directory:
            has_chunked = verify(compiler, bundle / "sources" if bundle else ROOT,
                                 Path(directory).resolve(), bundle is not None, cc)
        features = "HTTP routes, keep-alive, short writes and real write backpressure deadline"
        if has_chunked:
            features += ", plus chunked request bodies"
        print(f"{compiler.parent.name}: {features} passed", flush=True)


if __name__ == "__main__":
    main()
