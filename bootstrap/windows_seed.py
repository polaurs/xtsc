"""Create and reproduce the Windows Rust seed. Normal bootstrap needs no Rust installation."""

import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile

import bootstrap as seeds


NAME = "seed-windows-x64-v1-r2"
BUILD_ARGS = ["cargo", "build", "--release", "--locked", "--offline", "--bin", "xtsc"]
V1_ENV = {"CARGO_INCREMENTAL": "0", "RUSTFLAGS": "-Clink-arg=/Brepro"}
BUILD_ENV = {"CARGO_INCREMENTAL": "0", "RUSTFLAGS": "-Ctarget-feature=+crt-static -Clink-arg=/Brepro"}


def rust_environment(directory, flags):
    # Never take the seed from the workspace's target/ or Cargo package cache.
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("CARGO_", "RUSTC_")) and k.upper() not in ("RUSTC", "LINK", "_LINK_")}
    return dict(env, CARGO_HOME=str(directory / "cargo"), **flags)


def build_tools():
    if platform.system() != "Windows" or platform.machine() != "AMD64":
        raise ValueError("rebuilding the Windows seed requires Windows x64")
    with tempfile.TemporaryDirectory(prefix="xtsc-link-probe-") as temporary:
        directory = Path(temporary)
        env = rust_environment(directory, BUILD_ENV)

        def probe(*args):
            return seeds.run(args, cwd=directory, env=env, input="fn main() {}", encoding="utf-8", timeout=60).stdout.strip()

        rust = probe("rustc", "-vV")
        target = next(line[6:] for line in rust.splitlines() if line.startswith("host: "))
        if target != "x86_64-pc-windows-msvc":
            raise ValueError(f"Windows seed requires x86_64-pc-windows-msvc, got {target}")
        # rustc locates MSVC even outside a Developer Command Prompt. Record
        # the actual linker, without locking the installation directory.
        args = probe("rustc", "--print", "link-args", "--crate-name", "probe", "-", "-o", "probe.exe")
        linker = Path(json.JSONDecoder().raw_decode(args)[0])
        if not linker.is_absolute() or linker.name.lower() != "link.exe":
            raise ValueError("cannot identify the MSVC linker used by rustc")
        return {"os": "Windows", "architecture": "x86_64", "target": target,
                "rustc": rust, "cargo": probe("cargo", "-V"), "linkerSha256": seeds.file_digest(linker)}


def verify_build_tools(entry):
    if (entry["buildArgs"] != BUILD_ARGS or entry["buildEnvironment"] not in (V1_ENV, BUILD_ENV) or
            entry["toolchain"] != build_tools()):
        raise ValueError("Windows Rust seed build tools or flags differ from seed.lock")


def compile_seed(source, directory, flags):
    command = [*BUILD_ARGS, "--target-dir", directory / "target"]
    result = subprocess.run(command, cwd=source, env=rust_environment(directory, flags), capture_output=True, timeout=240)
    if result.returncode:
        raise ValueError("Rust seed build failed: " + result.stderr.decode(errors="replace")[-2000:])
    return directory / "target/release/xtsc.exe"


def tree_digest(directory):
    # Pin the complete installed LLVM-MinGW tree, including its SDK, static
    # libraries and target configuration, for recovery without the original ZIP.
    files = {p.relative_to(directory).as_posix(): seeds.file_digest(p)
             for p in directory.rglob("*") if p.is_file()}
    return seeds.digest(json.dumps(files, sort_keys=True).encode())


def installed_clang(entry, env):
    selected = shutil.which(os.environ.get("XTSC_CC", "clang"), path=env["PATH"])
    if not selected:
        raise ValueError("provide --llvm-mingw with the pinned ZIP or set XTSC_CC to its extracted bin/clang.exe")
    compiler = Path(selected).resolve(strict=True)
    if (compiler.name.lower() != "clang.exe" or compiler.parent.name.lower() != "bin" or
            tree_digest(compiler.parent.parent) != entry["llvmMingw"]["treeSha256"]):
        raise ValueError("installed LLVM-MinGW tree differs from seed.lock; use --llvm-mingw with the pinned ZIP")
    return compiler


def freeze(name, root, llvm_mingw):
    from self_host import LLVM_MINGW, LLVM_MINGW_SHA256, build_environment, native_toolchain, unpack_llvm_mingw

    lock = seeds.new_seed(name)
    folder = seeds.BOOTSTRAP / "seeds" / name
    golden_dir = seeds.BOOTSTRAP / "goldens" / name
    if folder.exists() or golden_dir.exists():
        raise ValueError(f"existing Windows seed files for {name}; use a fresh identity")
    # Freeze the actual Rust build inputs, including the embedded C headers and
    # standard library. XTS compiler snapshots are separately bound by report.json.
    paths = [root / "Cargo.toml", root / "Cargo.lock"]
    for directory in ("src", "stdlib"):
        paths.extend(p for p in (root / directory).rglob("*") if p.is_file() and
                     p.suffix in (".rs", ".h", ".c", ".xts"))
    archive, files = seeds.source_archive(root, paths=sorted(paths, key=lambda p: p.relative_to(root).as_posix()))
    with tempfile.TemporaryDirectory(prefix="xtsc-freeze-") as temporary:
        directory = Path(temporary)
        cc = unpack_llvm_mingw(llvm_mingw, directory)
        _, native = native_toolchain(build_environment(), cc)
        source = directory / "source"
        seeds.unpack_source(archive, source)
        tools = build_tools()
        binary = compile_seed(source, directory, BUILD_ENV)
        entry = {
            "binary": f"seeds/{name}/xtsc.exe", "binarySha256": seeds.file_digest(binary),
            "source": f"seeds/{name}/source.tar.gz", "sourceSha256": seeds.digest(archive),
            "sourceFiles": files, "sourceTreeSha256": seeds.digest(json.dumps(files, sort_keys=True).encode()),
            "cargoLockSha256": files["Cargo.lock"], "runtimeContainerSha256": files["src/codegen.rs"],
            "version": seeds.run([binary, "--version"]).stdout.strip(),
            "toolchain": tools, "buildArgs": BUILD_ARGS, "buildEnvironment": BUILD_ENV,
            "llvmMingw": {"archive": LLVM_MINGW + ".zip", "archiveSha256": LLVM_MINGW_SHA256,
                          "treeSha256": tree_digest(directory / "toolchain"), "native": native},
            "goldenInputSuffix": ".xts",
            "goldenInputs": {p.name: seeds.file_digest(p) for p in (seeds.CORPUS / "windows").glob("*.xts")},
        }
        outputs = seeds.golden_outputs(entry, binary)
        if not outputs or not any(name.endswith(".c") for name in outputs):
            raise ValueError("Windows golden corpus must contain a valid program")
        entry["goldens"] = {filename: seeds.digest(data) for filename, data in outputs.items()}
        lock["seeds"][name] = entry
        seeds.atomic_write(folder / "xtsc.exe", binary.read_bytes(), 0o755)
        seeds.atomic_write(folder / "source.tar.gz", archive)
        for filename, data in outputs.items():
            seeds.atomic_write(golden_dir / filename, data)
        seeds.atomic_write(seeds.LOCK, (json.dumps(lock, indent=2, sort_keys=True) + "\n").encode())
    print(f"Pinned {name}: {entry['binarySha256']}")


def rebuild(name, entry, output):
    with tempfile.TemporaryDirectory(prefix="xtsc-rebuild-") as temporary:
        directory = Path(temporary)
        source = directory / "source"
        seeds.extract_source(entry, source)
        binary = compile_seed(source, directory, entry["buildEnvironment"])
        if seeds.file_digest(binary) != entry["binarySha256"]:
            raise ValueError(f"rebuilt {name} binary differs from the pinned binary")
        seeds.goldens(name, entry=entry, executable=binary)
        seeds.atomic_write(output, binary.read_bytes(), 0o755)
    print(f"Rebuilt {name} with matching SHA-256: {output}")
