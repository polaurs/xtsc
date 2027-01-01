#!/usr/bin/env python3
"""Install a verified self-host bundle and expose its stage2 compiler on PATH."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
RESOURCE_MARKER = "sources/.xtsc-bundle-resources-v1"
EXE = "xtsc.exe" if os.name == "nt" else "xtsc"


def file_digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_bundle(bundle):
    report_path = bundle / "report.json"
    compiler = bundle / "stage2" / EXE
    if not (bundle / RESOURCE_MARKER).is_file():
        raise ValueError(f"bundle lacks resource marker: {bundle / RESOURCE_MARKER}")
    if not report_path.is_file() or not compiler.is_file():
        raise ValueError(f"bundle is incomplete: {bundle}")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    expected = report.get("artifacts", {}).get("stage2", {}).get(EXE)
    actual = file_digest(compiler)
    if expected != actual:
        raise ValueError("stage2 compiler digest does not match report.json")
    if not os.access(compiler, os.X_OK):
        raise ValueError(f"stage2 compiler is not executable: {compiler}")
    return report


def version_name(bundle, report):
    source_tree = report.get("sourceTreeSha256", "")
    if not re.fullmatch(r"[0-9a-f]{64}", source_tree):
        raise ValueError("report.json lacks a valid sourceTreeSha256")
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "-", bundle.name).strip("-")
    return f"{safe_name}-{source_tree[:12]}"


def check_resources(command, bundle):
    examples = bundle / "sources/examples"
    checks = [("main.xts", []), ("map.xts", [])]
    # Bundles predating local packages have neither this demo nor --locked.
    if (examples / "packages").is_dir():
        checks.append(("packages/demo/main.xts", ["--locked"]))
    for example, flags in checks:
        sample = examples / example
        checked = subprocess.run(
            [str(command), str(sample), "--check", "--json", *flags],
            capture_output=True, encoding="utf-8", timeout=30,
        )
        if checked.returncode != 0:
            raise ValueError(f"installed compiler failed {example}: {checked.stdout}{checked.stderr}")
        protocol = json.loads(checked.stdout)
        if protocol.get("version") != 1 or protocol.get("success") is not True:
            raise ValueError(f"installed compiler returned an invalid check protocol: {checked.stdout}")


def replace_symlink(link, target, *, verify_bundle=None):
    link.parent.mkdir(parents=True, exist_ok=True)
    if link.exists() and not link.is_symlink():
        raise ValueError(f"refusing to replace a non-symlink: {link}")
    with tempfile.TemporaryDirectory(prefix=".xtsc-install-", dir=link.parent) as temp:
        temporary = Path(temp) / link.name
        temporary.symlink_to(target)
        if verify_bundle is not None:
            check_resources(temporary, verify_bundle)
        os.replace(temporary, link)


def publish_version(staging, destination):
    # A Windows indexer or file scanner may briefly hold a freshly copied
    # toolchain file open without delete sharing. Never replace another version.
    delays = (0.05, 0.1, 0.2, 0.4, 0.8, 1.6, 3.2) if os.name == "nt" else ()
    for delay in delays:
        try:
            staging.rename(destination)
            return
        except PermissionError as error:
            if error.winerror not in (5, 32, 33) or destination.exists():
                raise
            time.sleep(delay)
    staging.rename(destination)


def install(bundle, prefix, bin_dir, name):
    if not name or Path(name).name != name or name in (".", ".."):
        raise ValueError("--name must be a single command name")
    if os.name == "nt" and not name.lower().endswith(".exe"):
        name += ".exe"
    command = bin_dir / name
    if command.exists() and not command.is_symlink():
        raise ValueError(f"refusing to replace a non-symlink: {command}")
    report = load_bundle(bundle)
    version = version_name(bundle, report)
    versions = prefix / "versions"
    destination = versions / version
    versions.mkdir(parents=True, exist_ok=True)

    if destination.exists():
        existing = load_bundle(destination)
        if (existing.get("sourceTreeSha256") != report.get("sourceTreeSha256")
                or compiler_digest(existing) != compiler_digest(report)):
            raise ValueError(f"installed version has different sources: {destination}")
    else:
        staging = Path(tempfile.mkdtemp(prefix=f".{version}-", dir=versions))
        try:
            shutil.copytree(bundle, staging, dirs_exist_ok=True)
            publish_version(staging, destination)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise

    # Windows publishes one file link and resolves resources relative to
    # the actual executable. Validate that path before replacing the command.
    if os.name == "nt":
        replace_symlink(command, destination / "stage2" / EXE, verify_bundle=destination)
    else:
        active = prefix / "current"
        check_resources(destination / "stage2" / EXE, destination)
        replace_symlink(active, Path("versions") / version)
        replace_symlink(command, active / "stage2" / EXE)
        check_resources(command, active)
    return version, command, compiler_digest(report)


def compiler_digest(report):
    return report["artifacts"]["stage2"][EXE]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True, help="verified self-host bundle")
    parser.add_argument(
        "--prefix",
        type=Path,
        default=Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "xtsc",
        help="versioned installation root",
    )
    parser.add_argument(
        "--bin-dir",
        type=Path,
        default=Path.home() / ".local/bin",
        help="directory for the xtsc command symlink",
    )
    parser.add_argument("--name", default=EXE, help="command name")
    args = parser.parse_args()
    try:
        version, command, digest = install(
            args.bundle.resolve(strict=True),
            args.prefix.expanduser().resolve(),
            args.bin_dir.expanduser().resolve(),
            args.name,
        )
    except (OSError, ValueError, json.JSONDecodeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"install-xtsc: {error}\n")
    print(f"Installed {version}")
    print(f"Command: {command}")
    print(f"stage2 SHA-256: {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
