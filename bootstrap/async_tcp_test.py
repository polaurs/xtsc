"""Common host details for the native TCP event-loop tests."""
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


def sanitizer_flags():
    flags = ["-std=c11", "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
             "-fno-omit-frame-pointer"]
    if WINDOWS:
        flags.append("-D_WIN32_WINNT=0x0A00")
    return flags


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
