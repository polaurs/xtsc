"""Small native fixtures shared by the graphics and conditional compilation checks."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

from self_host import bundle_compilers


def require(ok, message):
    if not ok:
        raise AssertionError(message)


class Stage:
    def __init__(self, compiler, sources, work, sanitize):
        self.compiler = compiler
        self.sources = sources
        self.work = work
        self.sanitize = sanitize

    def write(self, path, text):
        file = self.work / path
        file.write_bytes(text.encode("utf-8"))
        return file

    def run(self, *args, data=None, status=0, timeout=60):
        result = subprocess.run([self.compiler, *args], input=data, cwd=self.work,
                                capture_output=True, timeout=timeout)
        require(result.returncode == status,
                f"{self.compiler.parent.name}: {args} returned {result.returncode} "
                f"(expected {status})\n{result.stdout[:700]!r}\n{result.stderr[:1600]!r}")
        return result

    def native(self, *args, timeout=60):
        result = subprocess.run(args, cwd=self.work, capture_output=True, timeout=timeout)
        require(result.returncode == 0, f"{args}: {result.returncode} {result.stdout[:500]!r} {result.stderr[:1800]!r}")
        return result

    def check(self, path, *flags, status=0):
        result = json.loads(self.run("--check", "--json", path, *flags, status=status).stdout)
        require(result["success"] == (not status), result)
        return result

    def query(self, path, kind, anchor, *flags, data=None):
        if data is None:
            data = path.read_bytes()
        offset = data.index(anchor.encode()) + len(anchor.encode())
        return json.loads(self.run(path, kind, str(offset), "--json", *flags, data=data).stdout)

    def output(self, path, expected, *flags):
        result = self.run("run", path, *flags)
        require(result.stdout.replace(b"\r\n", b"\n") == expected.encode(), (flags, result.stdout, result.stderr))
        return result.stderr


def verify_stages(check, description, *, sanitizers=False):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--bundle", type=Path, required=True)
    if sanitizers:
        parser.add_argument("--sanitize", action="store_true", help="also run emitted C under ASan and UBSan")
    args = parser.parse_args()
    root = args.bundle.resolve()
    for compiler in bundle_compilers(root):
        with tempfile.TemporaryDirectory(prefix="xts native ") as directory:
            work = Path(directory).resolve()
            check(Stage(compiler, root / "sources", work, getattr(args, "sanitize", False)))
            print(f"{compiler.parent.name}: {description} OK", flush=True)
