#!/usr/bin/env python3
"""Verify whole-program and module cache hits, clean PE parity, ABI and relinking."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from self_host import build_environment, bundle_compilers, bundled_clang, native_toolchain
from verify_windows import require


def verify_modules(stage2, stage3, root, clang, env, api, private_clang):
    root.mkdir()
    cache = root / "模块缓存"
    source = root / "entry.xts"
    imported = root / "value.xts"
    exe = root / "test.exe"
    source.write_text('import { get } from "./value";\nfn main(): i32 { return get(); }\n')
    imported.write_text("export fn get(): i32 { return 7; }\n")
    runtime_sources = api.parents[1] / "src"
    archive = (bundled_clang(stage2.parents[1]) == clang and
               b"xtsc_split_link_root" in (runtime_sources / "runtime/windows_split.h").read_bytes())

    def build(emission, hits, compiled, *args, compiler=stage2, entry=source, output=exe, fail=False,
              environment=env, cc=clang, linker=None, directory=cache):
        flags = ["--no-cache"] if emission is None else ["--cache-dir", directory]
        command = [compiler, entry, "--cc", cc, "-o", output, "--incremental", "--verbose", *flags, *args]
        trace = [f"xtsc: module objects: {hits} hit, {compiled} compiled"]
        if emission:
            trace.insert(0, f"xtsc: C/ABI cache {emission}")
        if archive and linker:
            environment = dict(environment, XTSC_BUILD_TIMINGS="1")
        result = subprocess.run(command, cwd=root, env=environment, capture_output=True, timeout=90)
        lines = result.stderr.decode(errors="replace").splitlines()
        if archive and linker:
            require(lines and lines[-1].endswith(f" linker={linker}"), f"expected {linker}, got {lines[:5]}")
            lines.pop()
        if fail:
            require(result.returncode == 1 and lines[:len(trace)] == trace and
                    json.loads(result.stdout)["diagnostics"][0]["code"] == "clang_failed",
                    f"unexpected link failure: {result.stdout[:300]!r} {lines[:5]!r}")
        else:
            require(not result.returncode and lines == trace, f"{command}: expected {trace}, "
                    f"got {result.returncode} {result.stdout[:300]!r} {lines[:5]!r}")
        return output.read_bytes()

    def run(code):
        result = subprocess.run([exe], cwd=root, env=env, capture_output=True, timeout=20)
        require(result.returncode == code and not result.stdout and not result.stderr, f"bad program: {result}")

    clean = build(None, 0, 2, linker="clang")
    require(not cache.exists(), "disabled module cache created files")
    require(build("miss", 0, 2, linker="lld-archive") == clean ==
            build("hit", 2, 0, compiler=stage3, linker="lld-archive"), "cross-stage PE parity")
    if archive:
        # A copy in the portable layout with a different driver configuration
        # must use Clang. Changing a comment at fixed size and modification time
        # must invalidate both module keys even when Clang emits identical C.
        config = private_clang.with_name("mingw32-common.cfg")
        with config.open("a", encoding="utf8") as stream:
            stream.write(f'\n--sysroot="{clang.parent.parent.as_posix()}"\n# test 1\n')
        custom = dict(cc=private_clang, linker="clang", directory=root / "private cache")
        require(build("miss", 0, 2, **custom) == clean == build("hit", 2, 0, **custom), "custom driver")
        stat = config.stat()
        config.write_bytes(config.read_bytes().replace(b"# test 1", b"# test 2"))
        os.utime(config, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        require(build("hit", 0, 2, **custom) == clean, "module cache ignored driver configuration")
        require(build("hit", 2, 0, environment=dict(env, LIBRARY_PATH=str(root)), linker="clang") == clean,
                "library path override should retain object hits and use the Clang driver")
        # Compile both sets of declarations together, including the encoding
        # constants, so an ABI change is caught before testing argument forwarding.
        probe = root / "entry.c"
        probe.write_text('#include <stdlib.h>\n#include "runtime/windows_entry.h"\n'
                         '#include <windows.h>\n#include <shellapi.h>\n'
                         '_Static_assert(xts_utf8 == CP_UTF8 && xts_reject_invalid == WC_ERR_INVALID_CHARS, '
                         '"UTF-8 constants changed");\n')
        subprocess.run([clang, "-std=c11", "-D_WIN32_WINNT=0x0A00", "-Werror", "-pedantic-errors", "-I",
                        runtime_sources, "-fsyntax-only", probe], cwd=root, env=env, timeout=30, check=True)
        # Start from an empty shared cache with independent output files.
        # A link must only consume the frames validated by its own build.
        shared = root / "shared modules"
        outputs = [root / f"concurrent-{i}.exe" for i in range(3)]

        def concurrent_build(output):
            subprocess.run([stage2, source, "--cc", clang, "--incremental", "--cache-dir", shared, "-o", output],
                           cwd=root, env=env, timeout=90, check=True)
            return output.read_bytes()

        with ThreadPoolExecutor(max_workers=len(outputs)) as workers:
            require(all(image == clean for image in workers.map(concurrent_build, outputs)), "racing module writers")
        require(build("hit", 2, 0, directory=shared, linker="lld-archive") == clean, "concurrent module publication")
        print("Verified Windows entry declarations, archive linker selection and library path override")
    run(7)
    frames = list(cache.glob("win1-m-*"))
    require(len(frames) == 2, "expected two independent module objects")
    frames[0].write_bytes(b"damaged")
    require(build("hit", 1, 1) == clean == build("hit", 2, 0), "damaged module was not repaired")
    imported.write_text("export fn get(): i32 { return 8; }\n")
    require(build("miss", 1, 1) == build(None, 0, 2) != clean, "private edit changed an unrelated module")
    run(8)
    release = build("hit", 0, 2, "--release")
    require(build("hit", 2, 0, "--release") == release == build(None, 0, 2, "--release"), "profile parity")
    # Deliberately make the toolchain identity ambiguous. An ordinary build
    # still works and the driver must not claim module reuse.
    fallback = subprocess.run([stage2, source, "--cc", clang, "-o", exe, "--incremental", "--verbose",
                               "--cache-dir", cache], cwd=root, env=dict(env, COMPILER_PATH=str(clang.parent)),
                              capture_output=True, timeout=90)
    require(not fallback.returncode and b"module objects unavailable; using whole-program build" in fallback.stderr
            and b"module objects:" not in fallback.stderr, f"unexpected fallback: {fallback.stderr[:500]!r}")
    run(8)

    # Fail during preprocessing, then during parallel object generation.
    # In both cases the driver must reap its child processes before cleanup.
    runtime = root / "runtime"
    shutil.copytree(api.parents[1] / "src/runtime", runtime)
    header = runtime / "windows_entry.h"
    original = header.read_bytes()
    before = exe.read_bytes()
    for error in (b"#error forced_preprocess_failure", b"typedef missing_type forced_compile_failure;"):
        header.write_bytes(original + b"\n" + error + b"\n")
        for mode in (["--no-cache"], ["--cache-dir", cache]):
            result = subprocess.run([stage2, source, "--cc", clang, "-o", exe, "--incremental", *mode,
                                     "--runtime-dir", root], cwd=root, env=env, capture_output=True, timeout=90)
            require(result.returncode == 1 and json.loads(result.stdout)["diagnostics"][0]["code"] == "clang_failed"
                    and b"forced_" in result.stderr, f"unexpected error: {result.stdout[:300]!r} {result.stderr[:500]!r}")
            require(exe.read_bytes() == before and not list(root.glob(".xtsc-*")), "failed compile left stale files")
    # Only the entry module includes windows_entry.h. Relocating, then
    # editing it must not invalidate the independent value module.
    header.write_bytes(original)
    build("hit", 1, 1, "--runtime-dir", root)
    run(8)
    header.write_bytes(original.replace(b"return args;", b"exit(41); return args;"))
    changed = build("hit", 1, 1, "--runtime-dir", root)
    require(changed == build("hit", 2, 0, "--runtime-dir", root) == build(None, 0, 2, "--runtime-dir", root),
            "runtime invalidation produced a stale object")
    run(41)

    dll = root / "api.dll"
    header = dll.with_suffix(".h")
    opts = dict(entry=api, output=dll)
    reference = build(None, 0, 1, "--emit=dll", **opts)
    abi = header.read_bytes()
    require(build("miss", 0, 1, "--emit=dll", linker="clang", **opts) == reference, "cold DLL parity")
    header.write_bytes(b"stale")
    require(build("hit", 1, 0, "--emit=dll", **opts) == reference and header.read_bytes() == abi, "DLL ABI")
    symbol = re.search(rb"\bxts_api_multiply_\w+", abi).group().decode()
    subprocess.run([sys.executable, "-c", "import ctypes,sys; f=getattr(ctypes.WinDLL(sys.argv[1]),sys.argv[2]);"
                    "sys.exit(0 if f(6,7)==42 else 1)", dll, symbol], cwd=root, env=env, timeout=20, check=True)

    source.write_text("declare fn external(): i32;\nfn main(): i32 { unsafe(() => { return external(); }); }\n")
    linked = root / "link input.c"
    for code, expected in ((21, ("miss", 0, 1)), (42, ("hit", 1, 0))):
        linked.write_text(f"int external(void) {{ return {code}; }}\n")
        build(*expected, "--link", linked, linker="clang")
        run(code)
    before = exe.read_bytes()
    require(build("hit", 1, 0, fail=True) == before, "unresolved archive reference replaced output")
    linked.write_text("int unrelated(void) { return 0; }\n")
    require(build("hit", 1, 0, "--link", linked, fail=True) == before, "failed module relink replaced output")
    run(42)
    print("Verified module hits, selective repair, private edits, profiles, fallback, DLL ABI and relinking")


def verify(bundle):
    stage2, stage3 = bundle_compilers(bundle)
    env = build_environment()
    clang, _ = native_toolchain(env, bundled_clang(bundle))
    examples = bundle / "sources/examples"
    with tempfile.TemporaryDirectory(prefix="xts cache 测试 ") as directory:
        root = Path(directory).resolve()
        cache = root / "缓存"
        source = root / "main.xts"
        imported = root / "core.xts"
        exe = root / "app.exe"
        for path in (source, imported):
            shutil.copyfile(examples / path.name, path)

        def build(expected, *args, compiler=stage2, entry=source, output=exe, cc=clang,
                  environment=env, directory=cache):
            flags = [] if directory is None else ["--cache-dir", directory]
            command = [compiler, entry, "--cc", cc, "-o", output, "--verbose", *flags, *args]
            result = subprocess.run(command, cwd=root, env=environment, capture_output=True, timeout=90)
            trace = [f"xtsc: {kind} cache {mode}" for kind, mode in zip(("C/ABI", "object"), expected)]
            require(result.returncode == 0 and result.stderr.decode().splitlines() == trace,
                    f"{command}: expected {trace}, exit={result.returncode}, "
                    f"stdout={result.stdout[:300]!r}, stderr={result.stderr[:500]!r}")
            return output.read_bytes()

        def run(code=0, stdout=b""):
            result = subprocess.run([exe], cwd=root, env=env, capture_output=True, timeout=20)
            require(result.returncode == code and result.stdout == stdout and not result.stderr,
                    f"wrong executable: {result.returncode} {result.stdout!r} {result.stderr!r}")

        cold, warm = ("miss", "miss"), ("hit", "hit")
        clean = build((), "--no-cache")
        require(not cache.exists(), "disabled cache created files")
        require(build(cold) == clean and build(warm, compiler=stage3) == clean, "cache changed the PE")
        child_env = dict(env, XTSC_CACHE_DIR=str(cache))
        other = root / "another directory"
        other.mkdir()
        require(build(warm, directory=None, environment=child_env, output=other / exe.name) == clean,
                "environment cache or output relocation changed the PE")
        require(build((), "--no-cache", directory=None, environment=child_env) == clean, "no-cache override")
        require(build(("unavailable",), directory=source) == clean, "unavailable directory fallback")
        run(stdout=b"sum=15\n")

        for kind, expected in (("c", ("miss", "hit")), ("o", ("hit", "miss"))):
            frame, = cache.glob(f"win1-{kind}-*")
            damaged = bytearray(frame.read_bytes())
            damaged[-1] ^= 1
            frame.write_bytes(damaged)
            require(build(expected) == clean and build(warm) == clean, "corrupt entry was reused")
        release = build((), "--release", "--no-cache")
        require(build(("hit", "miss"), "--release") == release, "profile")
        require(build(warm, "--release") == release, "release cache hit")
        original = imported.read_bytes()
        imported.write_bytes(original.replace(b"return total;", b"return total + 1;"))
        require(build(cold) != clean, "import edit ignored")
        run(stdout=b"sum=16\n")
        imported.write_bytes(original)
        require(build(warm) == clean, "restored input not reusable")
        source.write_bytes(source.read_bytes().replace(b"sum=", b"new="))
        require(build(cold) != clean, "entry edit ignored")
        run(stdout=b"new=15\n")
        shutil.copyfile(examples / source.name, source)

        runtime = root / "runtime"
        shutil.copytree(bundle / "sources/src/runtime", runtime)
        build(("hit", "miss"), "--runtime-dir", root)
        build(warm, "--runtime-dir", root)
        header = runtime / "windows_entry.h"
        header.write_bytes(header.read_bytes().replace(b"return args;", b'exit(41); return args;'))
        changed = build(("hit", "miss"), "--runtime-dir", root)
        require(changed == build((), "--runtime-dir", root, "--no-cache") and changed != clean, "runtime edit")
        run(41)
        print("Verified profiles, graph and runtime edits, relocation, corruption, overrides and clean PE parity")

        api = examples / "api.xts"
        for kind, suffix in (("obj", "obj"), ("dll", "dll"), ("c", "c"), ("decl", "d.xts"), ("header", "h")):
            output = root / f"export-{kind}.{suffix}"
            abi = output.with_suffix(".h")
            opts = dict(entry=api, output=output)
            modes = 2 if kind in ("obj", "dll") else 1
            flag = f"--emit={kind}"
            reference = build((), flag, "--no-cache", **opts)
            attached = abi.read_bytes() if kind in ("obj", "dll", "c") else None
            require(build(cold[:modes], flag, **opts) == reference, f"{kind} cold")
            if attached:
                abi.write_bytes(b"stale")
            require(build(warm[:modes], flag, **opts) == reference, f"{kind} hit")
            require(not attached or abi.read_bytes() == attached, f"{kind} stale ABI")

        # A private copy allows real config changes without modifying the bundle.
        tools = root / "private bin/toolchain/bin"
        tools.mkdir(parents=True)
        for name in ("clang.exe", "clang-23.exe", "ld.lld.exe", "x86_64-w64-windows-gnu.cfg", "mingw32-common.cfg",
                     "libLLVM-23.dll", "libclang-cpp.dll", "libc++.dll", "libunwind.dll", "libwinpthread-1.dll"):
            shutil.copyfile(clang.with_name(name), tools / name)
        config = tools / "mingw32-common.cfg"
        prefix = clang.parent.parent.as_posix()
        with config.open("a", encoding="utf8") as stream:
            stream.write(f'\n-resource-dir "{prefix}/lib/clang/23"\n-isystem "{prefix}/include"\n')
        opts = dict(cc=tools / "clang.exe", entry=api, output=root / "private.obj")
        build(("hit", "miss"), "--emit=obj", **opts)
        build(warm, "--emit=obj", **opts)
        with config.open("a", encoding="utf8") as stream:
            stream.write("\n# Toolchain config changes without altering preprocessed C\n")
        build(("hit", "miss"), "--emit=obj", **opts)
        print("Verified C, header, declaration, object, DLL, attached ABI and toolchain invalidation")

        source.write_text("declare fn external(): i32;\nfn main(): i32 { unsafe(() => { return external(); }); }\n")
        linked = root / "external.c"
        for code, modes in ((21, cold), (42, warm)):
            linked.write_text(f"int external(void) {{ return {code}; }}\n")
            build(modes, "--link", linked)
            run(code)
        before = exe.read_bytes()
        # Keep the file resolvable so this reaches the linker after the cache hit.
        linked.write_text("int unrelated(void) { return 0; }\n")
        failure = subprocess.run([stage2, source, "--cc", clang, "-o", exe, "--cache-dir", cache, "--verbose",
                                  "--link", linked], capture_output=True, cwd=root, env=env, timeout=90)
        require(failure.returncode == 1 and b"xtsc: object cache hit" in failure.stderr
                and json.loads(failure.stdout)["diagnostics"][0]["code"] == "clang_failed",
                f"expected failed relink after a hit: {failure.stdout!r} {failure.stderr[:400]!r}")
        require(exe.read_bytes() == before, "failed relink replaced the executable")
        shutil.copyfile(examples / source.name, source)
        shared = root / "concurrent"
        with ThreadPoolExecutor(max_workers=3) as workers:
            # Accept either outcome during the race, check exact hits afterwards.
            jobs = [[stage2, source, "--cc", clang, "-o", root / f"job{i}.exe", "--cache-dir", shared]
                    for i in range(3)]
            for i, result in enumerate(workers.map(lambda cmd: subprocess.run(
                    cmd, cwd=root, env=env, capture_output=True, timeout=90), jobs)):
                require(not result.returncode and (root / f"job{i}.exe").read_bytes() == clean, "racing writers")
        require(build(warm, directory=shared) == clean, "concurrent cache publication")
        if (bundle / "sources/src/runtime/windows_split.h").is_file():
            verify_modules(stage2, stage3, root / "split", clang, env, api, tools / "clang.exe")
        require(not list(root.rglob(".xtsc-*")), "staging files leaked")
        print("Verified relinking on hit, failed publication, concurrent readers and writers, staging cleanup")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    if os.name != "nt":
        parser.error("Windows x64 is required")
    verify(parser.parse_args().bundle.resolve(strict=True))
