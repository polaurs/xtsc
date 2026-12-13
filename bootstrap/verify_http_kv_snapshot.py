#!/usr/bin/env python3
"""Verify committed JSON snapshots with real process restarts and failed writes."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
import json
import os
from pathlib import Path
import re
import select
import signal
import subprocess
import tempfile

from bootstrap import ROOT
from self_host import WINDOWS, bundle_compilers, bundled_clang, source_manifest
from verify_http_health import run
from verify_http_kv import VALUE_LIMIT, request

if not __debug__:
    raise SystemExit("verify_http_kv_snapshot.py requires assertions")


SNAPSHOT = "kv.json"
FILE_LIMIT = 1024
KEY = "/kv/second-key"
FIRST = "/kv/first-key"
UNCOMMITTED = "/kv/uncommitted"
TEXT = '上海 🌲\x00\n"\\'.encode()
FAILED_TEXT = b"a" * VALUE_LIMIT


def limit_file_writes():
    import resource

    # EFBIG reaches the application's staging write instead of killing the server.
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (FILE_LIMIT, FILE_LIMIT))


@contextmanager
def windows_server(executable, work, arguments, limit_writes):
    with subprocess.Popen([executable, *arguments], cwd=work, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as child, ThreadPoolExecutor(max_workers=1) as reader:
        try:
            # Windows select() accepts sockets only. Bound the wait on the port announcement.
            line = reader.submit(child.stdout.readline).result(timeout=10).strip()
            assert line.isdigit() and 0 < int(line) <= 65535, (line, child.poll())
            # A Windows reader without FILE_SHARE_DELETE prevents replacement of
            # the current file. The new content can still be written to staging.
            with ((work / SNAPSHOT).open("rb") if limit_writes else nullcontext()):
                yield int(line)
            assert child.poll() is None, child.returncode
        finally:
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=5)


@contextmanager
def run_server(executable, work, *arguments, limit_writes=False):
    if WINDOWS:
        with windows_server(executable, work, arguments, limit_writes) as port:
            yield port
        return
    import pty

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
            assert not list(work.glob(".xts-*" if WINDOWS else ".xts-io.*"))
            request(port, "GET", KEY, 200, expect=TEXT)
            request(port, "GET", UNCOMMITTED, 404)
        request(port, "GET", FIRST, 200)

    with run_server(executable, work, "--snapshot") as port:
        request(port, "GET", KEY, 200, expect=TEXT)
        request(port, "GET", FIRST, 200)
        request(port, "GET", UNCOMMITTED, 404)
        request(port, "PUT", KEY, 204, TEXT)
        assert snapshot.read_bytes() == committed
        # The failed payload is valid and commits when the write restriction is removed.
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

    # Exactly 256 KiB including the LF fits. One extra byte must not be published.
    entries = {f"item-{i}": "x" * VALUE_LIMIT for i in range(15)}
    entries["last"] = ""

    def encoded():
        return (json.dumps(entries, separators=(",", ":")) + "\n").encode()

    remaining = 256 * 1024 - len(encoded())
    assert 0 < remaining < VALUE_LIMIT
    entries["last"] = "x" * remaining
    exact = encoded()
    snapshot.write_bytes(exact)
    with run_server(executable, work, "--snapshot") as port:
        request(port, "PUT", "/kv/last", 204, b"x" * remaining)
        assert snapshot.read_bytes() == exact
        request(port, "PUT", "/kv/last", 500, b"x" * (remaining + 1))
        request(port, "GET", "/kv/last", 200, expect=b"x" * remaining)
        assert snapshot.read_bytes() == exact
        # Keep old keys and values alive across repeated replacements of a
        # full snapshot. A captured map or short-lived string must not dangle.
        for iteration in range(24):
            entries["last"] = f"{iteration:02}" + "x" * (remaining - 2)
            request(port, "PUT", "/kv/last", 204, entries["last"].encode())
            assert snapshot.read_bytes() == encoded()
        request(port, "GET", "/kv/item-0", 200, expect=entries["item-0"].encode())
    with run_server(executable, work, "--snapshot") as port:
        request(port, "GET", "/kv/last", 200, expect=entries["last"].encode())


def server_command(compiler, sources, resources, cc, executable):
    compile_command = [compiler, sources / "examples/http-kv-server.xts", "--release", *resources, "-o", executable]
    if cc:
        compile_command.extend(("--cc", cc))
    if WINDOWS:
        # Use an unbuffered stdout pipe in place of the POSIX pseudo-terminal.
        # The shipped HTTP and snapshot sources are compiled unchanged.
        output = executable.with_suffix(".c")
        output.write_text("#include <stdio.h>\n"
                          "__attribute__((constructor)) static void flush_port(void) { setbuf(stdout, NULL); }\n",
                          encoding="ascii")
        compile_command.extend(("--link", output))
    return compile_command


def verify_compatibility(previous, candidate, work):
    work.mkdir()
    snapshot = work / SNAPSHOT
    with run_server(previous, work, "--snapshot") as port:
        request(port, "PUT", KEY, 204, TEXT)
        request(port, "PUT", FIRST, 204, b"")
    legacy = snapshot.read_bytes()
    with run_server(candidate, work, "--snapshot") as port:
        request(port, "GET", KEY, 200, expect=TEXT)
        request(port, "GET", FIRST, 200)
        request(port, "PUT", KEY, 204, TEXT)
        assert snapshot.read_bytes() == legacy
        request(port, "PUT", FIRST, 204, TEXT)
        request(port, "PUT", "/kv/third", 204, b"new")
    current = snapshot.read_bytes()
    with run_server(previous, work, "--snapshot") as port:
        request(port, "GET", FIRST, 200, expect=TEXT)
        request(port, "GET", "/kv/third", 200, expect=b"new")
        request(port, "PUT", FIRST, 204, TEXT)
        assert snapshot.read_bytes() == current


def verify(compiler, sources, work, resources, cc, previous=None):
    split = not WINDOWS or (sources / "src/runtime/windows_split.h").is_file()
    modes = ("whole", "incremental") if split else ("whole",)
    old = None
    if previous:
        old = work / ("previous.exe" if WINDOWS else "previous")
        stage2, _ = bundle_compilers(previous)
        run(server_command(stage2, previous / "sources", (), bundled_clang(previous) or cc, old), work)
    for mode in modes:
        case = work / mode
        case.mkdir()
        executable = case / ("server.exe" if WINDOWS else "server")
        compile_command = server_command(compiler, sources, resources, cc, executable)
        if mode == "incremental":
            compile_command.extend(("--incremental", "--cache-dir", case / "cache", "--verbose"))
        cold = run(compile_command, case)
        if mode == "incremental":
            compiled = re.search(r"^xtsc: module objects: 0 hit, ([1-9][0-9]*) compiled$", cold.stderr, re.M)
            assert compiled, cold.stderr
            warm = run(compile_command, case)
            assert f"xtsc: module objects: {compiled[1]} hit, 0 compiled" in warm.stderr, warm.stderr
        if old:
            verify_compatibility(old, executable, case / "compatibility")
            print(f"{compiler.parent.name} {mode}: previous and current snapshots read both ways and match byte-for-byte")
        verify_restart(executable, case)
        verify_invalid_snapshots(executable, case)
        verify_store_limits(executable, case)
        print(f"{compiler.parent.name} {mode}: KV JSON snapshot, file write failure, and restart passed", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--bundle", type=Path)
    source.add_argument("--compiler", type=Path)
    parser.add_argument("--previous-bundle", type=Path, help="compare read/write compatibility with a prior service")
    args = parser.parse_args()
    previous = args.previous_bundle.resolve(strict=True) if args.previous_bundle else None
    bundle = args.bundle.resolve(strict=True) if args.bundle else None
    compilers = bundle_compilers(bundle) if bundle else (args.compiler.resolve(strict=True),)
    cc = os.environ.get("XTSC_CC") or bundled_clang(bundle)
    for compiler in compilers:
        with tempfile.TemporaryDirectory(prefix="xts-http-kv-snapshot-") as directory:
            work = Path(directory).resolve()
            sources = bundle / "sources" if bundle else ROOT
            if WINDOWS and not bundle:
                sources = work / "sources"
                source_manifest(ROOT, sources)
            resources = () if bundle else ("--std", sources / "stdlib/std.xts", "--runtime-dir", sources / "src")
            verify(compiler, sources, work, resources, cc, previous)


if __name__ == "__main__":
    main()
