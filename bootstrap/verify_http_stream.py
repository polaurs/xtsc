#!/usr/bin/env python3
"""Exercise HTTP body streaming, terminal callbacks and backpressure over loopback."""
import argparse
import json
from contextlib import contextmanager
import os
from pathlib import Path
import pty
import select
import socket
import struct
import subprocess
import tempfile
import time

from async_tcp_test import LINK_LIBS, check_format, sanitizer_flags, toolchain
from self_host import bundle_compilers
from verify_http_health import (CHUNKED, TEXT_TYPE, chunk_frame, client, framed_response,
                                post_head, response, run, running_server)


PAYLOAD = bytes(range(256)) * 128 + b"\0\r\nend"
UPLOAD = b"/upload"
FOLLOW = post_head(UPLOAD, length=3) + b"xyz"

# Use an independent consumer with a tiny limit. Report one trace per transition,
# not per read, since TCP may split writes differently on every run.
PROBE = '''import * as http from "http";
import { RequestHead, BodyConsumer, BodyEvent } from "http";
import * as net from "net";

fn openBody(data: Slice<u8>, head: RequestHead): BodyConsumer {
  std.println("open");
  const mode = data[head.targetStart + 1];
  let total: usize = 0;
  return (event: BodyEvent, chunk: Slice<u8>) => {
    if (event.kind != "data" && chunk.length != 0) { std.println("unexpected bytes"); }
    if (event.kind == "start") {
      std.println("start");
      if (mode == 116) { return http.bodyPause(60000); }
      if (mode == 115) { return http.bodyRespond(http.text("early start", 202)); }
    }
    if (event.kind == "data") {
      if (event.offset != total || chunk.length == 0) { std.println("bad offset"); }
      if (total == 0) { std.println("first"); }
      if (mode == 112 && total != 0) { std.println("resumed"); }
      total = total + chunk.length;
      if (mode == 100) { return http.bodyRespond(http.text("early data", 201)); }
      if (mode == 112 && event.offset == 0) { return http.bodyPause(900); }
    }
    if (event.kind == "end") {
      if (event.length != total) { std.println("bad end length"); }
      std.println(`end:${event.length}`);
      if (mode == 101) { return http.bodyNext(); }
      return http.bodyRespond(http.text(`done:${total}`));
    }
    if (event.kind == "abort") {
      if (event.length != total) { std.println("bad abort length"); }
      std.println(`abort:${event.length}:${event.status}`);
      return http.bodyRespond(http.text("ignored", 500));
    }
    return http.bodyNext();
  };
}

async fn main(): Promise<void> {
  const listening = net.listen(net.ipv4(127, 0, 0, 1, 0));
  if (!listening.ok) { return; }
  const listener = listening.listener;
  std.println(listener.port);
  await http.serveStream(listener, 2, 8, openBody);
  net.close(listener);
}
'''


def verify_uploads(port):
    fixed = post_head(UPLOAD, length=len(PAYLOAD), close=False)
    chunked = post_head(UPLOAD, extra=(CHUNKED,), close=False)
    first = chunk_frame(PAYLOAD[:513], b';part="one;two";flag')
    rest = chunk_frame(PAYLOAD[513:])
    trailers = b"0;done\r\nX-Trace: ok\r\n\r\n"
    expected = f"{len(PAYLOAD)}:{sum(PAYLOAD)}".encode()
    # Force partial reads of headers, data, chunk syntax and the terminal CRLF.
    # Both final packets include a complete subsequent request.
    for parts in (
        (fixed[:-1], fixed[-1:] + PAYLOAD[:7], PAYLOAD[7:-1], PAYLOAD[-1:]),
        (chunked[:-1], chunked[-1:] + first[:1], first[1:first.index(b"\n")],
         first[first.index(b"\n"):-1], first[-1:] + rest + trailers[:-1], trailers[-1:]),
    ):
        with client(port) as peer, peer.makefile("rb") as incoming:
            for part in parts[:-1]:
                peer.sendall(part)
                assert not select.select([peer], [], [], 0.025)[0], "response before body completion"
            peer.sendall(parts[-1] + FOLLOW)
            framed_response(incoming, 200, expected, TEXT_TYPE)
            framed_response(incoming, 200, b"3:363", TEXT_TYPE, connection=b"close")
            assert incoming.read(1) == b""
    with client(port) as peer:
        peer.sendall(post_head(UPLOAD, length=8388609))
        response(peer, 413)
    with client(port) as peer:
        peer.sendall(post_head(b"/missing", length=0))
        response(peer, 404)


@contextmanager
def traced_server(binary, work):
    # Like running_server, use a terminal for line-buffered XTS stdout. Here we
    # keep reading it to synchronize disconnects and check exact event order.
    reader, writer = pty.openpty()
    with os.fdopen(reader, "rb", buffering=0) as events, os.fdopen(writer, "wb") as output:
        child = subprocess.Popen([binary], cwd=work, stdout=output, stderr=subprocess.PIPE)
        output.close()

        def read():
            assert select.select([events], [], [], 6)[0], ("missing event", child.poll())
            return events.readline(128).strip().decode("ascii")

        def expect(*sequence):
            for wanted in sequence:
                actual = read()
                assert actual in (wanted if isinstance(wanted, tuple) else (wanted,)), (wanted, actual)

        try:
            port = int(read())
            assert 0 < port <= 65535
            yield port, expect
            assert child.poll() is None, child.returncode
            if select.select([events], [], [], 0.05)[0]:
                raise AssertionError(("unexpected event", read()))
        finally:
            if child.poll() is None:
                child.terminate()
            _, error = child.communicate(timeout=8)
            assert not error, error


def verify_terminals(port, expect):
    # Rejected fixed lengths must never open a consumer.
    with client(port) as peer:
        peer.sendall(post_head(b"/n", length=9, close=False))
        response(peer, 413)
    head = post_head(b"/n", extra=(CHUNKED,), close=False)
    for packet, length, connection in (
        (post_head(b"/n", length=0), 0, b"close"),
        (post_head(b"/n", length=8) + b"abcdefgh", 8, b"close"),
        (head + chunk_frame(b"abcd") + chunk_frame(b"efgh") + b"0\r\n\r\n", 8, b"keep-alive"),
    ):
        with client(port) as peer, peer.makefile("rb") as incoming:
            peer.sendall(packet)
            framed_response(incoming, 200, f"done:{length}".encode(), TEXT_TYPE, connection=connection)
        expect("open", "start")
        if length:
            expect("first")
        expect(f"end:{length}")

    for wire, length, status in (
        (b"Z\r\n", 0, 400),
        (b"1\r\naX", 1, 400),
        (chunk_frame(b"ab") + b"0\r\nHost: bad\r\n\r\n", 2, 400),
        (chunk_frame(b"abc") + b"6\r\n", 3, 413),
    ):
        with client(port) as peer:
            peer.sendall(head + wire)
            response(peer, status)
        expect("open", "start")
        if length:
            expect("first")
        expect(f"abort:{length}:{status}")

    # An invalid end action terminates the request, without a second terminal event.
    with client(port) as peer:
        peer.sendall(post_head(b"/e", length=0, close=False))
        response(peer, 500)
    expect("open", "start", "end:0")

    # The client withholds the rest of the chunk. Waiting for the trailer or
    # assembling the whole upload here would delay the early response until 408.
    with client(port) as peer:
        peer.sendall(post_head(b"/d", extra=(CHUNKED,), close=False) + b"8\r\nx")
        response(peer, 201, b"early data", TEXT_TYPE)
    expect("open", "start", "first", "abort:1:201")

    # A successful early reply must close even when a second request is buffered.
    for path, status, text, length in ((b"/s", 202, b"early start", 0), (b"/d", 201, b"early data", 1)):
        with client(port) as peer:
            peer.sendall(post_head(path, length=1, close=False) + b"x" + FOLLOW)
            response(peer, status, text, TEXT_TYPE)
        expect("open", "start")
        if length:
            expect("first")
        expect(f"abort:{length}:{status}")


def verify_disconnects(port, expect):
    with client(port) as peer:
        peer.sendall(post_head(b"/n", length=5) + b"abc")
        peer.shutdown(socket.SHUT_WR)
        response(peer, 400)
    expect("open", "start", "first", "abort:3:400")
    # Reset only after the consumer has acknowledged the first byte.
    with client(port) as peer:
        peer.sendall(post_head(b"/n", length=5) + b"x")
        expect("open", "start", "first")
        peer.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    expect(("abort:1:0", "abort:1:400"))
    with client(port) as peer:
        started = time.monotonic()
        peer.sendall(post_head(b"/n", extra=(CHUNKED,)) + b"3\r\na")
        expect("open", "start", "first")
        time.sleep(1.1)
        peer.sendall(b"b")
        response(peer, 408)
        elapsed = time.monotonic() - started
        assert 1.8 <= elapsed < 2.9, ("body read must share the request deadline", elapsed)
    expect("abort:2:408")


def verify_pause(port, expect):
    # A start pause applies even if the entire body is already buffered.
    # A much longer requested pause cannot extend the two-second deadline.
    with client(port) as peer:
        started = time.monotonic()
        peer.sendall(post_head(b"/t", length=2, close=False) + b"ab" + FOLLOW)
        response(peer, 408)
        assert 1.8 <= time.monotonic() - started < 3.5
    expect("open", "start", "abort:0:408")
    with client(port) as slow:
        slow.sendall(post_head(b"/p", length=2) + b"a")
        expect("open", "start", "first")
        paused = time.monotonic()
        slow.sendall(b"b")
        with client(port) as other:
            other.sendall(post_head(b"/n", length=1) + b"z")
            response(other, 200, b"done:1", TEXT_TYPE)
        expect("open", "start", "first", "end:1")
        assert not select.select([slow], [], [], 0)[0], "paused stream finished before the other worker"
        expect("resumed", "end:2")
        assert time.monotonic() - paused >= 0.75, "pause was not honored"
        response(slow, 200, b"done:2", TEXT_TYPE)


def verify(compiler, sources, work, sanitize):
    example = sources / "examples/http-stream-server.xts"
    check_format(compiler, example, work)
    probe = work / "probe.xts"
    probe.write_text(PROBE, encoding="utf-8")
    # Borrowed data cannot escape via the returned consumer or a nested closure.
    for capture in ("data", "chunk"):
        bad = work / "retain.xts"
        source = PROBE.replace("const mode = data[head.targetStart + 1];", "const mode: u8 = 0;")
        statement = ("std.println(data.length);" if capture == "data" else
                     "const later: () => usize = () => chunk.length;")
        bad.write_text(source.replace('std.println("start");', statement), encoding="utf-8")
        result = subprocess.run([compiler, bad, "--check", "--json"], cwd=work,
                                capture_output=True, text=True, timeout=30)
        assert result.returncode == 1 and not result.stderr, (result.returncode, result.stderr[:400])
        issue, = json.loads(result.stdout)["diagnostics"]
        assert issue["code"] == "unsupported_capture", issue
    cc = toolchain(sources.parent)
    runtime = sources / "src"
    modes = ("whole", "incremental", "sanitize") if sanitize else ("whole", "incremental")
    for mode in modes:
        for source in (example, probe):
            binary = work / source.stem
            if mode == "sanitize":
                c = work / "checked.c"
                run([compiler, source, "--emit=c", "--no-cache", "-o", c], work)
                run([cc, *sanitizer_flags(), "-I", runtime, "-I", runtime / "runtime", c, *LINK_LIBS, "-o", binary], work)
            else:
                flags = ["--no-cache"] if mode == "whole" else ["--incremental", "--cache-dir", work / "cache"]
                run([compiler, source, "--release", "--cc", cc, *flags, "-o", binary], work)
            if source == example:
                with running_server(binary, work) as port:
                    verify_uploads(port)
            else:
                with traced_server(binary, work) as (port, expect):
                    verify_terminals(port, expect)
                    verify_pause(port, expect)
                    verify_disconnects(port, expect)
        print(f"{compiler.parent.name} {mode}: HTTP streaming, backpressure and terminal events passed", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    bundle = args.bundle.resolve(strict=True)
    for compiler in bundle_compilers(bundle):
        with tempfile.TemporaryDirectory(prefix="xts-http-stream-") as directory:
            verify(compiler, bundle / "sources", Path(directory).resolve(), args.sanitize)


if __name__ == "__main__":
    main()
