#!/usr/bin/env python3
"""Verify committed JSON snapshots with real process restarts and failed writes."""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import pty
import re
import resource
import select
import signal
import subprocess
import tempfile

from bootstrap import ROOT
from self_host import bundle_compilers
from verify_http_health import run
from verify_http_kv import VALUE_LIMIT, request


SNAPSHOT = "kv.json"
FILE_LIMIT = 1024
KEY = "/kv/second-key"
FIRST = "/kv/first-key"
UNCOMMITTED = "/kv/uncommitted"
TEXT = '上海 🌲\x00\n"\\'.encode()
FAILED_TEXT = b"a" * VALUE_LIMIT


def limit_file_writes():
    # EFBIG reaches the application's staging write instead of killing the server.
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (FILE_LIMIT, FILE_LIMIT))


@contextmanager
def run_server(executable, work, *arguments, limit_writes=False):
    # A terminal flushes the port announcement before the first HTTP request.
    reader, writer = pty.openpty()
    child = None
    try:
        try:
            child = subprocess.Popen([executable, *arguments], cwd=work, stdout=writer,
                                     stderr=subprocess.PIPE,
                                     preexec_fn=limit_file_writes if limit_writes else None)
        finally:
            os.close(writer)
        with os.fdopen(reader, "rb", closefd=False) as stdout:
            assert select.select([stdout], [], [], 10)[0], "server did not announce its port"
            line = stdout.readline().strip()
            assert line.isdigit(), (line, child.poll())
            port = int(line)
            assert 0 < port <= 65535, port
            yield port
            assert child.poll() is None, child.returncode
    finally:
        os.close(reader)
        if child is not None:
            if child.poll() is None:
                child.terminate()
            try:
                child.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.communicate()


def verify_restart(executable, work):
    snapshot = work / SNAPSHOT
    with run_server(executable, work, "--snapshot") as port:
        request(port, "GET", KEY, 404)
        assert not snapshot.exists()
        request(port, "PUT", KEY, 204, b"initial value")
        request(port, "PUT", FIRST, 204, b"")
        request(port, "PUT", KEY, 204, TEXT)
        request(port, "GET", KEY, 200, expect=TEXT)
        request(port, "GET", FIRST, 200)
        committed = snapshot.read_bytes()
        assert list(json.loads(committed).items()) == [("second-key", TEXT.decode()), ("first-key", "")]
        request(port, "PUT", KEY, 204, TEXT)
        assert snapshot.read_bytes() == committed
    assert len(committed) < FILE_LIMIT < len(FAILED_TEXT)

    with run_server(executable, work) as port:
        request(port, "GET", KEY, 404)
        request(port, "PUT", KEY, 204, b"transient")
        request(port, "GET", KEY, 200, expect=b"transient")
        assert snapshot.read_bytes() == committed

    with run_server(executable, work, "--snapshot", limit_writes=True) as port:
        request(port, "GET", KEY, 200, expect=TEXT)
        for route in (KEY, UNCOMMITTED):
            request(port, "PUT", route, 500, FAILED_TEXT)
            assert snapshot.read_bytes() == committed
            assert not list(work.glob(".xts-io.*"))
            request(port, "GET", KEY, 200, expect=TEXT)
            request(port, "GET", UNCOMMITTED, 404)
        request(port, "GET", FIRST, 200)

    with run_server(executable, work, "--snapshot") as port:
        request(port, "GET", KEY, 200, expect=TEXT)
        request(port, "GET", FIRST, 200)
        request(port, "GET", UNCOMMITTED, 404)
        request(port, "PUT", KEY, 204, TEXT)
        assert snapshot.read_bytes() == committed
        # The failed payload is valid and commits when the file limit is removed.
        request(port, "PUT", KEY, 204, FAILED_TEXT)
        request(port, "GET", KEY, 200, expect=FAILED_TEXT)
        assert json.loads(snapshot.read_bytes())["second-key"] == FAILED_TEXT.decode()
    with run_server(executable, work, "--snapshot") as port:
        request(port, "GET", KEY, 200, expect=FAILED_TEXT)
        request(port, "GET", FIRST, 200)


def verify_invalid_snapshots(executable, work):
    snapshot = work / SNAPSHOT
    examples = (
        ("malformed JSON", b'{"ok":"value"'),
        ("invalid UTF-8", b'{"bad":"\xff"}'),
        ("duplicate key", b'{"key":"first","key":"second"}'),
        ("duplicate decoded key", b'{"key":"first","\\u006bey":"second"}'),
        ("invalid key", b'{"bad.key":"value"}'),
        ("non-string value", b'{"key":0}'),
        ("invalid UTF-16 value", b'{"key":"\\ud800"}'),
        ("oversized value", b'{"key":"' + b"a" * (VALUE_LIMIT + 1) + b'"}'),
        ("too many keys", json.dumps({f"key-{index}": "" for index in range(65)}).encode()),
        ("oversized file", b" " * (256 * 1024) + b"{}"),
    )
    for description, contents in examples:
        snapshot.write_bytes(contents)
        result = subprocess.run([executable, "--snapshot"], cwd=work, capture_output=True, timeout=5)
        assert result.returncode > 0, (description, result)
        assert not any(line.strip().isdigit() for line in result.stdout.splitlines()), (description, result)
        assert snapshot.read_bytes() == contents, description


def verify_store_limits(executable, work):
    snapshot = work / SNAPSHOT
    full_index = {f"key-{index}": "" for index in range(64)}
    snapshot.write_text(json.dumps(full_index), encoding="utf-8")
    with run_server(executable, work, "--snapshot") as port:
        request(port, "PUT", "/kv/key-63", 204, b"updated")
        previous = snapshot.read_bytes()
        request(port, "PUT", "/kv/key-64", 500, b"extra")
        request(port, "GET", "/kv/key-64", 404)
        assert snapshot.read_bytes() == previous

    # Two escaped values fit. A third exceeds the snapshot byte limit while each
    # value remains a valid 16 KiB HTTP request body.
    full_text = "\x00" * VALUE_LIMIT
    snapshot.write_text(json.dumps({"first": full_text, "second": full_text}), encoding="utf-8")
    previous = snapshot.read_bytes()
    with run_server(executable, work, "--snapshot") as port:
        request(port, "PUT", "/kv/third", 500, full_text.encode())
        request(port, "GET", "/kv/third", 404)
        request(port, "GET", "/kv/first", 200, expect=full_text.encode())
        assert snapshot.read_bytes() == previous


def verify(compiler, sources, work, resources, cc):
    example = sources / "examples/http-kv-server.xts"
    for mode in ("whole", "incremental"):
        case = work / mode
        case.mkdir()
        executable = case / "server"
        compile_command = [compiler, example, "--cc", cc, "--release", *resources, "-o", executable]
        if mode == "incremental":
            compile_command.extend(("--incremental", "--cache-dir", case / "cache", "--verbose"))
        cold = run(compile_command, case)
        if mode == "incremental":
            compiled = re.search(r"^xtsc: module objects: 0 hit, ([1-9][0-9]*) compiled$", cold.stderr, re.M)
            assert compiled, cold.stderr
            warm = run(compile_command, case)
            assert f"xtsc: module objects: {compiled[1]} hit, 0 compiled" in warm.stderr, warm.stderr
        verify_restart(executable, case)
        verify_invalid_snapshots(executable, case)
        verify_store_limits(executable, case)
        print(f"{compiler.parent.name} {mode}: KV JSON snapshot, file write failure, and restart passed", flush=True)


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
        with tempfile.TemporaryDirectory(prefix="xts-http-kv-snapshot-") as directory:
            verify(compiler, sources, Path(directory).resolve(), resources, cc)


if __name__ == "__main__":
    main()
