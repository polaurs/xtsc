"""Common host details for the native XTS verification scripts."""
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess

from self_host import WINDOWS, bundled_clang

LINK_LIBS = ("-lws2_32", "-lbcrypt", "-lwinpthread") if WINDOWS else ()


def toolchain(bundle):
    cc = bundled_clang(bundle) or os.environ.get("XTSC_CC", "clang")
    # Windows loads the ASan runtime from the toolchain's bin directory.
    if WINDOWS and Path(cc).is_absolute():
        os.environ["PATH"] = str(Path(cc).parent) + os.pathsep + os.environ["PATH"]
    return cc


def native_flags():
    # Match the Windows driver's API level even in unsanitized C probes.
    flags = ["-std=c11", "-O1"]
    if WINDOWS:
        flags.append("-D_WIN32_WINNT=0x0A00")
    return flags


def sanitizer_flags():
    return [*native_flags(), "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
            "-fno-omit-frame-pointer"]


def server_stdio(work):
    """Link only into Windows test servers so progress reaches the pipe immediately."""
    if not WINDOWS:
        return []
    helper = work / "unbuffered.c"
    helper.write_text("#include <stdio.h>\n"
                      "__attribute__((constructor)) static void flush_port(void) { setbuf(stdout, NULL); }\n",
                      encoding="ascii")
    return [helper]


@contextmanager
def traced_server(binary, work):
    if WINDOWS:
        reader, writer = os.pipe()
    else:
        import pty
        reader, writer = pty.openpty()
    with os.fdopen(reader, "rb") as events, ThreadPoolExecutor(1) as worker:
        try:
            child = subprocess.Popen([binary], cwd=work, stdout=writer, stderr=subprocess.PIPE)
        finally:
            os.close(writer)

        # Windows select() only accepts sockets. Keep the next read pending
        # so both a missing event and an extra terminal event fail the test.
        def read():
            nonlocal pending
            line = pending.result(timeout=6)
            assert line.endswith(b"\n"), ("incomplete event", line, child.poll())
            pending = worker.submit(events.readline, 128)
            return line.strip().decode("ascii")

        def expect(*sequence):
            for wanted in sequence:
                actual = read()
                assert actual in (wanted if isinstance(wanted, tuple) else (wanted,)), (wanted, actual)

        try:
            pending = worker.submit(events.readline, 128)
            port = int(read())
            assert 0 < port <= 65535
            yield port, expect
            assert child.poll() is None, child.returncode
            if wait([pending], timeout=0.05).done:
                raise AssertionError(("unexpected event", read()))
        finally:
            if child.poll() is None:
                child.terminate()
            try:
                _, error = child.communicate(timeout=8)
            except subprocess.TimeoutExpired:
                child.kill()
                child.communicate()
                raise
            assert not error, error


def cache_transitions(original, edited):
    # Windows keeps one entry per content key. Darwin replaces the previous
    # emission for this input, so reverting an edit requires another build.
    assert original != edited
    return [(original, "miss"), (original, "hit"), (edited, "miss"), (edited, "hit"),
            (original, "hit" if WINDOWS else "miss")]


def check_format(compiler, example, work):
    # The Windows checkout can contain CRLF. Verify canonical LF text without
    # rewriting the file in the verified source manifest.
    if WINDOWS:
        text = example.read_text(encoding="utf8").encode()
        result = subprocess.run([compiler, "fmt", "--stdin"], input=text, cwd=work,
                                check=True, capture_output=True, timeout=20)
        assert result.stdout == text, example
    else:
        result = subprocess.run([compiler, "fmt", "--check", example], cwd=work,
                                check=True, capture_output=True, text=True, timeout=20)
        assert result.stdout == f"formatted {example}\n"
