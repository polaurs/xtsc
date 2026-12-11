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
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
RESOURCE_MARKER = "sources/.xtsc-bundle-resources-v1"


def file_digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_bundle(bundle):
    report_path = bundle / "report.json"
    compiler = bundle / "stage2/xtsc"
    if not (bundle / RESOURCE_MARKER).is_file():
        raise ValueError(f"bundle lacks resource marker: {bundle / RESOURCE_MARKER}")
    if not report_path.is_file() or not compiler.is_file():
        raise ValueError(f"bundle is incomplete: {bundle}")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    expected = report.get("artifacts", {}).get("stage2", {}).get("xtsc")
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


def replace_symlink(link, target):
    link.parent.mkdir(parents=True, exist_ok=True)
    temporary = link.with_name(f".{link.name}.install-{os.getpid()}")
    temporary.unlink(missing_ok=True)
    temporary.symlink_to(target)
    os.replace(temporary, link)


def install(bundle, prefix, bin_dir, name):
    report = load_bundle(bundle)
    version = version_name(bundle, report)
    versions = prefix / "versions"
    destination = versions / version
    versions.mkdir(parents=True, exist_ok=True)

    if destination.exists():
        existing = load_bundle(destination)
        if existing.get("sourceTreeSha256") != report.get("sourceTreeSha256"):
            raise ValueError(f"installed version has different sources: {destination}")
    else:
        staging = Path(tempfile.mkdtemp(prefix=f".{version}-", dir=versions))
        try:
            shutil.copytree(bundle, staging / "bundle")
            os.replace(staging / "bundle", destination)
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    replace_symlink(prefix / "current", Path("versions") / version)
    command = bin_dir / name
    replace_symlink(command, prefix / "current/stage2/xtsc")

    sample = prefix / "current/sources/examples/main.xts"
    checked = subprocess.run(
        [str(command), str(sample), "--check", "--json"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if checked.returncode != 0:
        raise ValueError(f"installed compiler failed its resource check: {checked.stdout}{checked.stderr}")
    protocol = json.loads(checked.stdout)
    if protocol.get("version") != 1 or protocol.get("success") is not True:
        raise ValueError(f"installed compiler returned an invalid check protocol: {checked.stdout}")
    collect_sample = prefix / "current/sources/examples/map.xts"
    collected = subprocess.run(
        [str(command), str(collect_sample), "--check", "--json"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if collected.returncode != 0:
        raise ValueError(f"installed compiler failed its collect resource check: {collected.stdout}{collected.stderr}")
    protocol = json.loads(collected.stdout)
    if protocol.get("version") != 1 or protocol.get("success") is not True:
        raise ValueError(f"installed compiler returned an invalid collect protocol: {collected.stdout}")
    return version, command, compiler_digest(report)


def compiler_digest(report):
    return report["artifacts"]["stage2"]["xtsc"]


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
    parser.add_argument("--name", default="xtsc", help="command name")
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
