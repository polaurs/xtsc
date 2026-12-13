#!/usr/bin/env python3
"""Offline seed identities, reproducible source archives and output goldens."""
import argparse
import gzip
import hashlib
import io
import json
import os
import platform
import struct
import subprocess
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BOOTSTRAP = ROOT / "bootstrap"
LOCK = BOOTSTRAP / "seed.lock"
CORPUS = BOOTSTRAP / "corpus"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_digest(path):
    return digest(path.read_bytes())


def run(command, **options):
    return subprocess.run(command, capture_output=True, text=True, check=True, **options)


def toolchain():
    rust = run(["rustc", "-vV"]).stdout.strip()
    cc = os.environ.get("XTSC_CC", "clang")
    return {
        "rustc": rust,
        "cargo": run(["cargo", "-V"]).stdout.strip(),
        "cc": cc,
        "clang": run([cc, "--version"]).stdout.strip(),
        "target": next(line[6:] for line in rust.splitlines() if line.startswith("host: ")),
        "os": platform.system(),
        "architecture": platform.machine(),
    }


def source_files(root):
    files = [root / "Cargo.toml", root / "Cargo.lock"]
    for directory in ("src", "tests", "examples", "compiler", "stdlib"):
        files.extend(path for path in (root / directory).rglob("*") if path.is_file())
    return sorted(files, key=lambda path: path.relative_to(root).as_posix())


def source_archive(root, *, paths=None):
    output = io.BytesIO()
    files = {}
    with gzip.GzipFile(fileobj=output, mode="wb", mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode="w") as archive:
            for path in source_files(root) if paths is None else paths:
                name = path.relative_to(root).as_posix()
                data = path.read_bytes()
                info = tarfile.TarInfo(name)
                info.size = len(data)
                info.mode = 0o644
                archive.addfile(info, io.BytesIO(data))
                files[name] = digest(data)
    return output.getvalue(), files


def read_lock():
    data = json.loads(LOCK.read_text())
    if data.get("version") != 1:
        raise ValueError("unsupported bootstrap lock version")
    return data


def atomic_write(path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=".seed-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
        os.chmod(name, mode)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def macho_identity_ranges(data):
    if len(data) < 32 or data[:4] != b"\xcf\xfa\xed\xfe":
        raise ValueError("bootstrap normalization requires a little-endian Mach-O 64 binary")
    offset = 32
    uuid_offset = None
    signature = None
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        if offset + 8 > len(data):
            raise ValueError("truncated Mach-O load command")
        command, size = struct.unpack_from("<II", data, offset)
        if size < 8 or offset + size > len(data):
            raise ValueError("invalid Mach-O load command")
        if command == 0x1B and size == 24:
            uuid_offset = offset + 8
        if command == 0x1D and size == 16:
            signature = struct.unpack_from("<II", data, offset + 8)
        offset += size
    if uuid_offset is None or signature is None:
        raise ValueError("Mach-O UUID or code signature is missing")
    start, size = signature
    if start < offset or size == 0 or start + size > len(data):
        raise ValueError("invalid Mach-O code signature range")
    return uuid_offset, start, size


def macho_without_link_identity(data):
    uuid_offset, start, size = macho_identity_ranges(data)
    return data[:uuid_offset] + bytes(16) + data[uuid_offset + 16:start] + bytes(size) + data[start + size:]


def normalize_binary(path):
    """Keep a deterministic Mach-O UUID and a valid, deterministic ad-hoc signature."""
    signing = ["codesign", "--force", "--sign", "-", "--identifier", "xtsc", "--timestamp=none", str(path)]
    # Stabilize the signature identity and size before computing the UUID.
    run(signing)
    data = bytearray(path.read_bytes())
    uuid_offset, _, _ = macho_identity_ranges(data)
    canonical = macho_without_link_identity(data)
    data[uuid_offset:uuid_offset + 16] = hashlib.sha256(canonical).digest()[:16]
    path.write_bytes(data)
    run(signing)
    run(["codesign", "--verify", "--strict", str(path)])
    run([str(path), "--version"])


def new_seed(name):
    if not name.startswith("seed-") or Path(name).name != name:
        raise ValueError("seed name must be a simple seed-* identifier")
    data = read_lock() if LOCK.exists() else {"version": 1, "seeds": {}}
    if name in data["seeds"]:
        raise ValueError(f"{name} is already pinned; use a new seed name")
    return data


def freeze(name, executable, source_root):
    data = new_seed(name)
    archive, files = source_archive(source_root)
    directory = BOOTSTRAP / "seeds" / name
    atomic_write(directory / "xtsc", executable.read_bytes(), 0o755)
    normalize_binary(directory / "xtsc")
    binary = (directory / "xtsc").read_bytes()
    atomic_write(directory / "source.tar.gz", archive)
    entry = {
        "binary": f"seeds/{name}/xtsc",
        "binarySha256": digest(binary),
        "source": f"seeds/{name}/source.tar.gz",
        "sourceSha256": digest(archive),
        "sourceFiles": files,
        "sourceTreeSha256": digest(json.dumps(files, sort_keys=True).encode()),
        "cargoLockSha256": files["Cargo.lock"],
        "runtimeContainerSha256": files["src/codegen.rs"],
        "version": run([str(executable), "--version"]).stdout.strip(),
        "toolchain": toolchain(),
        "buildArgs": ["cargo", "build", "--release", "--locked", "--offline"],
        "buildEnvironment": {},
        "normalization": "macho-uuid-adhoc-v1",
        "goldenInputSuffix": ".xts",
    }
    data["seeds"][name] = entry
    atomic_write(LOCK, (json.dumps(data, indent=2, sort_keys=True) + "\n").encode())
    print(f"Pinned {name}: {entry['binarySha256']}")


def checked_path(relative):
    path = (BOOTSTRAP / relative).resolve()
    if not path.is_relative_to(BOOTSTRAP.resolve()):
        raise ValueError("seed path escapes bootstrap directory")
    return path


def verify(name, check_tools=True, check_binary=True):
    entry = read_lock()["seeds"][name]
    for field in ("binary", "source"):
        if field == "binary" and not check_binary:
            continue
        path = checked_path(entry[field])
        if file_digest(path) != entry[field + "Sha256"]:
            raise ValueError(f"{name} {field} digest mismatch: {path}")
    if check_binary and not os.access(checked_path(entry["binary"]), os.X_OK):
        raise ValueError(f"{name} binary is not executable")
    with tarfile.open(checked_path(entry["source"]), "r:gz") as archive:
        files = {}
        for member in archive.getmembers():
            if not member.isfile() or member.name in files:
                raise ValueError("source archive contains a non-file or duplicate entry")
            stream = archive.extractfile(member)
            files[member.name] = digest(stream.read())
        if files != entry["sourceFiles"]:
            raise ValueError(f"{name} source file manifest mismatch")
    if (digest(json.dumps(files, sort_keys=True).encode()) != entry["sourceTreeSha256"]
            or files["Cargo.lock"] != entry["cargoLockSha256"]
            or files["src/codegen.rs"] != entry["runtimeContainerSha256"]):
        raise ValueError(f"{name} source metadata mismatch")
    if check_tools:
        if entry["toolchain"]["os"] == "Windows":
            import windows_seed
            windows_seed.verify_build_tools(entry)
        elif toolchain() != entry["toolchain"]:
            raise ValueError(f"{name} toolchain identity mismatch; use the pinned toolchain")
    return entry


def extract_source(entry, destination):
    data = checked_path(entry["source"]).read_bytes()
    if digest(data) != entry["sourceSha256"]:
        raise ValueError("seed source changed while being copied")
    unpack_source(data, destination)


def unpack_source(data, destination):
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        for member in archive.getmembers():
            path = (destination / member.name).resolve()
            if not member.isfile() or not path.is_relative_to(destination.resolve()):
                raise ValueError("unsafe source archive entry")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(archive.extractfile(member).read())


def rebuild(name, output):
    entry = verify(name, check_binary=False)
    if entry["toolchain"]["os"] == "Windows":
        import windows_seed
        windows_seed.rebuild(name, entry, output)
        return
    with tempfile.TemporaryDirectory(prefix="xtsc-rebuild-") as temporary:
        directory = Path(temporary)
        source = directory / "source"
        source.mkdir()
        extract_source(entry, source)
        command = entry["buildArgs"] + ["--target-dir", str(directory / "target")]
        environment = dict(os.environ, **entry.get("buildEnvironment", {}))
        result = run(command, cwd=source, env=environment)
        print(result.stderr.strip())
        binary = directory / "target/release/xtsc"
        normalize_binary(binary)
        if file_digest(binary) != entry["binarySha256"]:
            raise ValueError(f"rebuilt {name} binary differs from the pinned binary")
        atomic_write(output, binary.read_bytes(), 0o755)
    print(f"Rebuilt {name} with matching SHA-256: {output}")


def golden_outputs(entry, executable=None):
    executable = executable or checked_path(entry["binary"])
    suffix = entry.get("goldenInputSuffix", ".tsr")
    windows = entry["toolchain"]["os"] == "Windows"
    fixtures = {path.name: path for path in (CORPUS / "windows" if windows else CORPUS).glob("*.xts")}
    if windows:
        if {name: file_digest(path) for name, path in fixtures.items()} != entry["goldenInputs"]:
            raise ValueError("Windows golden corpus digest mismatch")
    elif "stdlib/std.xts" in entry["sourceFiles"]:
        fixtures.update((path.name, path) for path in (CORPUS / "std").glob("*.xts"))
    outputs = {}
    with tempfile.TemporaryDirectory(prefix="xtsc-goldens-") as temporary:
        directory = Path(temporary)
        corpus = directory / "corpus"
        corpus.mkdir()
        root = str(corpus.resolve())
        if windows:
            # Rust canonicalizes Windows file names with the extended path
            # prefix. JSON and C both escape its backslashes.
            root = "\\\\?\\UNC\\" + root[2:] if root.startswith("\\\\") else "\\\\?\\" + root
        escaped = json.dumps(root, ensure_ascii=False)[1:-1]
        for fixture in sorted(fixtures.values(), key=lambda path: path.name):
            source = corpus / fixture.with_suffix(suffix).name
            source.write_bytes(fixture.read_bytes())
            result = subprocess.run([str(executable), "--check", "--json", str(source)], capture_output=True,
                                    encoding="utf-8", cwd=directory, timeout=60)
            if result.returncode not in (0, 1) or result.stderr:
                raise ValueError(f"unexpected check exit for {source}: {result.stderr}")
            payload = json.loads(result.stdout)
            # Only the workspace root is normalized. Every other field is frozen.
            payload = json.loads(json.dumps(payload, ensure_ascii=False).replace(escaped, "<corpus>"))
            outputs[source.stem + ".check.json"] = (json.dumps({"exit": result.returncode, "result": payload}, indent=2, ensure_ascii=False) + "\n").encode()
            if result.returncode == 0:
                target = directory / (source.stem + ".c")
                run([str(executable), str(source), "--emit=c", "--no-cache", "-o", str(target)],
                    cwd=directory, encoding="utf-8", timeout=60)
                c_source = target.read_text(encoding="utf-8").replace(escaped, "<corpus>")
                outputs[source.stem + ".c"] = c_source.encode()
    return outputs


def goldens(name, create=False, *, entry=None, executable=None):
    if entry is None:
        entry = verify(name, check_tools=os.name != "nt")
    if entry["toolchain"]["os"] != platform.system():
        raise ValueError(f"{name} cannot run on this host")
    outputs = golden_outputs(entry, executable)
    directory = BOOTSTRAP / "goldens" / name
    if create:
        if directory.exists():
            raise ValueError("goldens already exist; use a new seed identity")
        for filename, data in outputs.items():
            atomic_write(directory / filename, data)
        lock = read_lock()
        lock["seeds"][name]["goldens"] = {filename: digest(data) for filename, data in outputs.items()}
        atomic_write(LOCK, (json.dumps(lock, indent=2, sort_keys=True) + "\n").encode())
    else:
        expected = entry["goldens"]
        if set(expected) != set(outputs):
            raise ValueError("golden corpus membership changed")
        for filename, data in outputs.items():
            if file_digest(directory / filename) != expected[filename] or digest(data) != expected[filename]:
                raise ValueError(f"golden mismatch: {name}/{filename}")
    print(f"Verified {len(outputs)} golden outputs for {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("freeze")
    command.add_argument("name")
    command.add_argument("--binary", type=Path, required=os.name != "nt", help="macOS Rust binary")
    if os.name == "nt":
        command.add_argument("--llvm-mingw", type=Path, required=True, help="verified x64 UCRT archive")
    command.add_argument("--source-root", type=Path, default=ROOT)
    for name in ("verify", "goldens"):
        command = commands.add_parser(name)
        command.add_argument("name")
        if name == "goldens":
            command.add_argument("--create", action="store_true")
    command = commands.add_parser("rebuild")
    command.add_argument("name")
    command.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "freeze" and os.name == "nt":
            if args.binary:
                raise ValueError("Windows freeze builds the executable from the archived Rust sources")
            import windows_seed
            windows_seed.freeze(args.name, args.source_root.resolve(), args.llvm_mingw)
        elif args.command == "freeze":
            freeze(args.name, args.binary.resolve(), args.source_root.resolve())
        elif args.command == "verify":
            goldens(args.name, False)
            print(f"Verified {args.name}")
        elif args.command == "goldens":
            goldens(args.name, args.create)
        else:
            rebuild(args.name, args.output.resolve())
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f"bootstrap: {error}\n")


if __name__ == "__main__":
    main()
