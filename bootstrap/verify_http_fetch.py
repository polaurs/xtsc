#!/usr/bin/env python3
"""Verify HTTP fetch framing and event-loop progress against a local peer."""

import argparse
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time

from bootstrap import ROOT
from self_host import bundle_compilers


class Peer(ThreadingHTTPServer):
    def __init__(self):
        self.waiting_for_release = threading.Event()
        self.release = threading.Event()
        super().__init__(("127.0.0.1", 0), Handler)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        if self.path == "/gated":
            self.send_response(200)
            self.send_header("Content-Length", "12")
            self.end_headers()
            self.wfile.write(b"first-")
            self.wfile.flush()
            self.server.waiting_for_release.set()
            if self.server.release.wait(4):
                try:
                    self.wfile.write(b"second")
                except (BrokenPipeError, ConnectionResetError):
                    pass
            self.close_connection = True
            return

        if self.path == "/fast":
            # Start the timer in the client only after this request has
            # overlapped the held response from the other connection.
            if not self.server.waiting_for_release.wait(4):
                self.send_error(504)
                return
            self.reply(200, b"fast")
            return
        if self.path == "/release":
            self.server.release.set()
            self.reply(200, b"")
            return

        cases = {
            "/ok": (200, "你好，XTS！🙂\0".encode()),
            "/bad": (200, b"\xff"),
            "/empty": (204, b""),
            "/missing": (404, b"missing"),
            "/redirect": (302, b"redirect"),
        }
        if self.path == "/slow":
            time.sleep(0.4)
            self.close_connection = True
            return
        if self.path == "/oversize":
            self.send_response(200)
            self.send_header("Content-Length", str(1024 * 1024 + 1))
            self.end_headers()
            self.close_connection = True
            return
        self.reply(*cases[self.path])

    def reply(self, status, body):
        self.send_response(status)
        if status == 302:
            self.send_header("Location", "/ok")
        if status != 204:
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format, *_args):
        pass


@contextmanager
def http_peer():
    with Peer() as server:
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            yield server
        finally:
            server.release.set()
            server.shutdown()
            thread.join()


def run(command, work):
    result = subprocess.run(command, cwd=work, timeout=25, capture_output=True)
    assert result.returncode == 0 and not result.stderr, (command, result)
    return result.stdout


CASES = (
    ('url("/ok")', 2000),
    ('url("/missing")', 2000),
    ('url("/redirect")', 2000),
    ('url("/bad")', 2000),
    ('url("/oversize")', 2000),
    ('url("/slow")', 60),
    ('url("/ok")', 0),
    ('"file:///does-not-exist"', 2000),
    ('"http://test@localhost:@PORT@/ok"', 2000),
)
EXPECTED = "204\n200\n你好，XTS！🙂\0\n404\nmissing\n302\nredirect\n4\n3\n2\n1\n1\n1\n".encode()


def fixture(port, asynchronous):
    imports = 'import * as http from "http";\nimport { FetchResult } from "http";\nimport * as std from "std";\n'
    helpers = '''
fn url(path: string): string {
  return "http://localhost:@PORT@" + path;
}

fn show(response: FetchResult): void {
  if (response.ok) {
    std.println(response.status);
    std.println(response.body);
  } else { std.println(response.code); }
}
'''
    if asynchronous:
        imports += 'import { fetch } from "http";\nimport * as os from "os";\n'
        helpers += '''
async fn held(): Promise<void> {
  const result: FetchResult = await http.fetch(url("/gated"), 4000);
  await os.sleep(0);
  show(result);
}

async fn concurrent(): Promise<void> {
  const result = await fetch(url("/fast"), 3000);
  if (!result.ok || result.status != 200) { return; }
  std.println(result.body);
  await os.sleep(10);
  std.println("timer");
  await http.fetch(url("/release"), 3000);
}
'''
    else:
        helpers += '''
fn call(url: string, timeoutMs: u32): void {
  show(http.fetch(url, timeoutMs));
}
'''
    signature = "async fn main(): Promise<void>" if asynchronous else "fn main(): void"
    awaiting = "await " if asynchronous else ""
    source = [imports, helpers, f"{signature} {{",
              f'  const first = {awaiting}http.fetch(url("/empty"));',
              '  if (first.ok) { std.println(first.status); }']
    for index, (target, deadline) in enumerate(CASES):
        if asynchronous:
            source.append(f"  const response{index} = await http.fetch({target}, {deadline});")
            source.append(f"  show(response{index});")
        else:
            source.append(f"  call({target}, {deadline});")
    if asynchronous:
        source.append("  await os.join(held(), concurrent());")
    source.append("}")
    return "\n".join(source).replace("@PORT@", str(port)) + "\n"


def verify(compiler, work, server, flags, asynchronous):
    sample = work / "client.xts"
    sample.write_text(fixture(server.server_port, asynchronous), encoding="utf-8")
    expected = EXPECTED + (b"fast\ntimer\n200\nfirst-second\n" if asynchronous else b"")
    builds = (("--no-cache",), ("--incremental", "--cache-dir", work / "cache"))
    for build in builds:
        server.waiting_for_release.clear()
        server.release.clear()
        observed = run([compiler, "run", sample, *flags, "--release", *build], work)
        assert observed == expected, (build, observed)
        if asynchronous:
            assert server.waiting_for_release.is_set() and server.release.is_set()
    c_source = work / "client.c"
    run([compiler, sample, *flags, "--emit=c", "-o", c_source], work)
    code = c_source.read_bytes()
    assert b'include "runtime/http_fetch.c"' in code
    assert b'include "runtime/http_text.c"' not in code
    assert (b'include "runtime/async_loop.c"' in code) == asynchronous
    if asynchronous:
        assert b"xts_http_fetch_start(" in code
        invalid = work / "missing-await.xts"
        invalid.write_text('''import * as http from "http";
fn main(): void { http.fetch("http://127.0.0.1:1"); }
''', encoding="utf-8")
        checked = subprocess.run([compiler, invalid, *flags, "--check", "--json"],
                                 cwd=work, timeout=25, capture_output=True)
        assert checked.returncode == 1 and not checked.stderr, checked
        assert json.loads(checked.stdout)["diagnostics"][0]["code"] == "async_call_requires_await", checked


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--bundle", type=Path)
    mode.add_argument("--compiler", type=Path)
    args = parser.parse_args()
    cc = os.environ.get("XTSC_CC", "clang")
    if args.bundle:
        bundle = args.bundle.resolve()
        compilers = bundle_compilers(bundle)
        sources = bundle / "sources"
        flags = ("--cc", cc)
    else:
        compilers = (args.compiler.resolve(),)
        sources = ROOT
        flags = ("--cc", cc, "--std", ROOT / "stdlib/std.xts", "--runtime-dir", ROOT / "src")
    asynchronous = (sources / "src/runtime/http_fetch.h").is_file()
    with http_peer() as server:
        for compiler in compilers:
            with tempfile.TemporaryDirectory(prefix="xts-http-fetch-") as directory:
                verify(compiler, Path(directory).resolve(), server, flags, asynchronous)
            description = "HTTP fetch, concurrent I/O and timer progress" if asynchronous else "HTTP fetch semantics"
            print(f"{compiler.parent.name}: {description}, timeout, UTF-8 and both build modes passed")


if __name__ == "__main__":
    main()
