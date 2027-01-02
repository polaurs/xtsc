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


def verify_modules(stage2, stage3, root, clang, env, api, private_clang, native_cache):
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
    images = archive and (runtime_sources / "runtime/windows_link_cache.h").is_file()

    def build(emission, hits, compiled, *args, compiler=stage2, entry=source, output=exe, fail=False,
              environment=env, cc=clang, linker=None, directory=cache, native=None, image=None):
        flags = ["--no-cache"] if emission is None else ["--cache-dir", directory]
        command = [compiler, entry, "--cc", cc, "-o", output, "--incremental", "--verbose", *flags, *args]
        trace = [f"xtsc: module objects: {hits} hit, {compiled} compiled"]
        if emission:
            trace.insert(0, f"xtsc: C/ABI cache {emission}")
        if native_cache and native:
            trace.append(f"xtsc: native C object cache {native}")
        if archive and linker:
            environment = dict(environment, XTSC_BUILD_TIMINGS="1")
        result = subprocess.run(command, cwd=root, env=environment, capture_output=True, timeout=90)
        lines = result.stderr.decode(errors="replace").splitlines()
        if archive and linker:
            require(lines and lines[-1].endswith(f" linker={linker}"), f"expected {linker}, got {lines[:5]}")
            lines.pop()
        if images and image:
            trace.append(f"xtsc: executable cache {image}")
        elif images and emission and cc == clang and "--emit=dll" not in args and linker != "clang":
            require(lines[len(trace):len(trace)+1] in (["xtsc: executable cache hit"], ["xtsc: executable cache miss"]),
                    f"expected an executable cache lookup, got {lines[:5]}")
            trace.append(lines[len(trace)])
        if fail:
            require(result.returncode == 1 and lines[:len(trace)] == trace and
                    json.loads(result.stdout)["diagnostics"][0]["code"] == "clang_failed",
                    f"unexpected link failure: {result.stdout[:300]!r} {lines[:5]!r}")
        else:
            require(not result.returncode and lines == trace, f"{command}: expected {trace}, "
                    f"got {result.returncode} {result.stdout[:300]!r} {lines[:5]!r}")
        return (root / output).read_bytes()

    def run(code):
        result = subprocess.run([exe], cwd=root, env=env, capture_output=True, timeout=20)
        require(result.returncode == code and not result.stdout and not result.stderr, f"bad program: {result}")

    clean = build(None, 0, 2, linker="clang")
    require(not cache.exists(), "disabled module cache created files")
    require(build("miss", 0, 2, linker="lld-archive", image="miss") == clean ==
            build("hit", 2, 0, compiler=stage3, linker="lld-archive", image="hit"), "cross-stage PE parity")
    if images:
        frame, = cache.glob("win1-e-*")
        damaged = bytearray(frame.read_bytes())
        damaged[-1] ^= 1
        frame.write_bytes(damaged)
        require(build("hit", 2, 0, image="miss") == clean, "did not repair corrupt executable frame")
        exe.write_bytes(b"not a PE")
        require(build("hit", 2, 0, image="hit") == clean, "trusted a changed published executable")
        exe.unlink()
        require(build("hit", 2, 0, image="hit") == clean, "did not restore a missing executable")
        if b"xtsc_publish_artifact" in (runtime_sources / "runtime/windows_link_cache.h").read_bytes():
            # A healthy destination survives a hit, with no timestamp change.
            # A same-length edit with that exact timestamp must be repaired.
            stamp = 946684800000000000
            os.utime(exe, ns=(stamp, stamp))
            require(build("hit", 2, 0, image="hit") == clean and exe.stat().st_mtime_ns == stamp,
                    "unchanged executable was rewritten")
            exe.write_bytes(clean[:-1] + bytes([clean[-1] ^ 1]))
            os.utime(exe, ns=(stamp, stamp))
            require(build("hit", 2, 0, image="hit") == clean, "accepted a same-size, same-time PE edit")
            verify_image_publication(stage2, stage3, root / "publication", clang, env)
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
        if images:
            require(build("hit", 2, 0, environment=dict(env, LIB=str(root)), linker="clang") == clean,
                    "MSVC library path should disable direct linking")
            require(build("hit", 2, 0, linker="lld-archive", image="hit") == clean,
                    "custom search paths displaced the last eligible executable")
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
        build(*expected, "--link", linked, linker="lld-archive" if images else "clang", native="miss", image="miss")
        if images:
            build("hit", 1, 0, "--link", linked, native="hit", image="hit")
        run(code)
    before = exe.read_bytes()
    require(build("hit", 1, 0, fail=True) == before, "unresolved archive reference replaced output")
    linked.write_text("int unrelated(void) { return 0; }\n")
    require(build("hit", 1, 0, "--link", linked, fail=True, native="miss") == before,
            "failed module relink replaced output")
    run(42)
    if images:
        linked.write_text("int external(void) { return 42; }\n")
        require(build("hit", 1, 0, "--link", linked, native="hit", image="hit") == before,
                "failed link evicted the last good executable")
        relative = root / "output"
        relative.mkdir()
        for path in ("./output/test.exe", "output/other.exe"):
            require(build("hit", 1, 0, "--link", linked, output=path, native="hit", image="hit") == before,
                    "relative output broke private path normalization")
            require(not list(relative.glob(".xtsc-*")), "relative output leaked private staging files")
        # The two libraries provide the same symbol. Link order must be part
        # of the key even when XTS code and the set of paths are unchanged.
        ar = clang.with_name("llvm-ar.exe")
        obj = root / "value.obj"
        a, b = root / "first.lib", root / "second.a"

        def library(path, value, thin=False):
            linked.write_text(f"int external(void) {{ return {value}; }}\n")
            subprocess.run([clang, "-c", linked, "-o", obj], cwd=root, env=env, timeout=30, check=True)
            subprocess.run([ar, "rcsT" if thin else "rcs", path.name, obj.name], cwd=root, env=env,
                           timeout=30, check=True)

        def pair(x, y, state, code):
            flags = ("--link", x, "--link", y)
            cached = build("hit", 1, 0, *flags, image=state)
            run(code)
            require(cached == build(None, 0, 1, *flags), "cached archive link differs from clean Clang")

        library(a, 17)
        library(b, 19)
        pair(a, b, "miss", 17)
        pair(a, b, "hit", 17)
        pair(b, a, "miss", 19)
        stat = b.stat()
        library(b, 20)
        os.utime(b, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        require(b.stat().st_size == stat.st_size, "library fixture changed length")
        pair(b, a, "miss", 20)
        pair(b, a, "hit", 20)
        # The cache resolves -lNAME only when libNAME.a is in the first
        # search directory. Verify the pinned linker's suffix precedence.
        shutil.copyfile(b, root / "libsample.a")
        for filename in ("sample.lib", "libsample.dll.a", "libsample.lib", "sample.a"):
            shutil.copyfile(a, root / filename)
        bare = root / "bare.exe"
        subprocess.run([clang.with_name("ld.lld.exe"), "-m", "i386pep", "-Bstatic", "--entry=external",
                        "-L", ".", "-lsample", "-o", bare], cwd=root, env=env, check=True, timeout=30)
        require(subprocess.run([bare], cwd=root, env=env, timeout=20).returncode == 20,
                "static library lookup no longer prefers libNAME.a")
        thin = root / "thin.a"
        library(thin, 22, thin=True)
        build("hit", 1, 0, "--link", thin, image="unavailable")
        run(22)
        # The thin archive references the current object by name.
        library(a, 23)
        build("hit", 1, 0, "--link", thin, image="unavailable")
        run(23)
        directive = root / "implicit.s"
        directive.write_text('.section .drectve,"yn"\n.ascii " -include:external"\n')
        subprocess.run([clang, "-c", directive, "-o", obj], cwd=root, env=env, timeout=30, check=True)
        build("hit", 1, 0, "--link", obj, "--link", b, image="unavailable")
        run(20)
        print("Verified executable recovery, library order, content invalidation and indirect input fallback")
    print("Verified module hits, selective repair, private edits, profiles, fallback, DLL ABI and relinking")


def verify_image_publication(stage2, stage3, root, clang, env):
    """Exercise the output lock and attached ABI while restoring cached images."""
    root.mkdir()
    target, header = root / "program.exe", root / "program.h"
    entries = [root / "one.xts", root / "two.xts"]

    def publish(entry, state="hit", fail=False):
        args = [stage2 if state == "miss" else stage3, entry, "--cc", clang, "--incremental",
                "--cache-dir", root / "cache", "--verbose", "-o", target]
        r = subprocess.run(args, cwd=root, env=env, capture_output=True, timeout=60)
        require(f"executable cache {state}".encode() in r.stderr, f"wrong image path: {r.stderr[:360]!r}")
        if fail:
            require(r.returncode == 1 and json.loads(r.stdout)["diagnostics"][0]["code"] == "output_publish",
                    f"failed to exercise publication rollback: {r.stdout[:300]!r}")
        else:
            require(not r.returncode, f"publication failed: {r.stdout[:300]!r}")

    pairs = []
    for number, entry in enumerate(entries, 1):
        entry.write_text(f"export fn value{number}(): i32 {{ return {number}; }}\n"
                         f"fn main(): i32 {{ return value{number}(); }}\n")
        publish(entry, "miss")
        pairs.append((target.read_bytes(), header.read_bytes()))
    require(pairs[0][0] != pairs[1][0] and pairs[0][1] != pairs[1][1], "identical publication fixtures")
    header.write_bytes(b"stale")
    publish(entries[1])
    require(header.read_bytes() == pairs[1][1], "unchanged image skipped attached header repair")
    target.unlink()
    target.mkdir()
    publish(entries[0], fail=True)
    require(target.is_dir() and header.read_bytes() == pairs[1][1], "failed cache hit left the wrong header")
    target.rmdir()
    with ThreadPoolExecutor(max_workers=2) as workers:
        list(workers.map(publish, entries * 2))
    require((target.read_bytes(), header.read_bytes()) in pairs, "concurrent publishers mixed an EXE with another ABI")
    require(not list(root.glob(".xtsc-build.*")), "cached publication leaked staged files")
    print("Verified unchanged executable, attached ABI repair, rollback and concurrent publication")


def verify_native(stage2, stage3, root, clang, env):
    """Both modes share native objects but still observe current headers, macros and link inputs."""
    root.mkdir()
    app, lib = root / "应用", root / "原生 lib"
    app.mkdir()
    lib.mkdir()
    (app / "xts.json").write_text(json.dumps({"dependencies": {"sample": "../原生 lib"}}))
    (lib / "xts.json").write_text(json.dumps({
        "name": "sample", "version": "1", "exports": {".": "./index.xts"},
        "native": {"windows": {"./index.xts": ["./package source.c"]}},
    }))
    (lib / "index.xts").write_text("export declare fn external(): i32;\n")
    entry, extra = app / "main.xts", app / "direct 输入.c"
    entry.write_text('import { external } from "sample";\nfn main(): i32 { unsafe(() => { return external(); }); }\n')
    extra.write_text('int offset(void) { return 2; }\n')
    header = lib / "value.h"
    header.write_bytes(b"#define VALUE 40\n")
    (lib / "package source.c").write_bytes(
        b'#include "wrap.h"\nint offset(void);\nint external(void) { return VALUE + offset(); }\n')
    (lib / "wrap.h").write_bytes(b'#include "value.h"\n')
    exe, cache = app / "test.exe", root / "cache"
    subprocess.run([stage2, "lock"], cwd=app, env=env, check=True, capture_output=True, timeout=20)

    def build(*expected, split=False, flags=(), compiler=stage2, target=exe, directory=cache, fail=False,
              environment=env):
        opts = ["--incremental"] if split else []
        cache_flags = ["--cache-dir", directory] if directory else ["--no-cache"]
        cmd = [compiler, entry, "--cc", clang, "--link", extra, "--locked", "--verbose", "-o", target,
               *opts, *flags, *cache_flags]
        result = subprocess.run(cmd, cwd=app, env=environment, capture_output=True, timeout=90)
        if fail:
            require(result.returncode == 1 and json.loads(result.stdout)["diagnostics"][0]["code"] == "clang_failed",
                    f"expected native error: {result.stdout[:300]!r} {result.stderr[:500]!r}")
        else:
            require(not result.returncode, f"native build failed: {result.stdout[:400]!r} {result.stderr[:600]!r}")
        actual = re.findall(rb"^xtsc: native C object cache (\w+)", result.stderr, re.M)
        if expected or not directory:
            require([s.decode() for s in actual] == list(expected), f"expected {expected}, got {result.stderr[:500]!r}")
        return target.read_bytes()

    def run(code):
        result = subprocess.run([exe], cwd=app, env=env, timeout=20, capture_output=True)
        require(result.returncode == code, f"wrong native result: {result}")

    reference = build(directory=None)
    require(not cache.exists(), "disabled native cache wrote entries")
    require(build("miss", "miss") == reference == build("hit", "hit", compiler=stage3), "native warm PE parity")
    run(42)
    split = build(split=True, directory=None)
    require(build("hit", "hit", split=True) == split, "cross-mode native reuse changed PE")
    entry.write_bytes(entry.read_bytes().replace(b"external();", b"external() + 1;"))
    build("hit", "hit", split=True)
    run(43)

    # Timestamp-only detection would miss both changes.
    stamp = header.stat().st_mtime_ns
    header.write_bytes(b"#define VALUE 41\n")
    os.utime(header, ns=(stamp, stamp))
    changed = build("hit", "miss", split=True)
    require(changed == build(split=True, directory=None), "header change produced a stale PE")
    run(44)
    stamp = extra.stat().st_mtime_ns
    extra.write_bytes(extra.read_bytes().replace(b"return 2", b"return 3"))
    os.utime(extra, ns=(stamp, stamp))
    build("miss", "hit")
    run(45)
    release = ("--release",)
    reference = build(flags=release, directory=None)
    require(build("miss", "miss", flags=release) == reference, "wrong optimized native objects")
    require(build("hit", "hit", flags=release) == reference, "release native hit")
    for frame in cache.glob("win1-n-*"):
        data = bytearray(frame.read_bytes())
        data[-1] ^= 1
        frame.write_bytes(data)
    require(build("miss", "miss", flags=release) == reference, "corrupt native frames accepted")
    require(build("hit", "hit", flags=release) == reference, "failed to repair corrupt native frames")
    for error in (b'#error forced_preprocess_error\n', b'#define VALUE missing_symbol\n'):
        header.write_bytes(error)
        require(build(split=True, fail=True) == reference, "native failure replaced the old executable")
        require(not list(app.glob(".xtsc-*")), "native failure leaked staged files")
        run(45)
    header.write_bytes(b"#define VALUE 41\n")
    # A newly present file is absent from the old -MD dependency list.
    # __has_include must still see it, even when every old input is intact.
    direct_source = extra.read_bytes()
    extra.write_bytes(b'#if __has_include("responsive.h")\n#define VALUE 9\n#else\n#define VALUE 3\n#endif\n'
                      b'int offset(void) { return VALUE; }\n')
    build("miss", "hit", split=True, flags=release)
    run(45)
    feature = app / "responsive.h"
    feature.touch()
    build("miss", "hit", split=True, flags=release)
    run(51)
    feature.unlink()
    build("hit", "hit", split=True, flags=release)
    run(45)
    # An SDK macro can form a time-dependent token without mentioning it
    # in user source. Hashing the files named by -MD would miss this change.
    extra.write_bytes(b'#include <_mingw_mac.h>\n'
                      b'int offset(void) { return __MINGW64_PASTE2(__TIME,__)[7] - 48; }\n')
    for seconds, expected in ((0, "miss"), (1, "miss"), (0, "hit")):
        build(expected, "hit", split=True, flags=release, environment=dict(env, SOURCE_DATE_EPOCH=str(seconds)))
        run(42 + seconds)
    extra.write_bytes(direct_source)
    shared = root / "shared"
    with ThreadPoolExecutor(max_workers=3) as workers:
        jobs = [workers.submit(build, flags=release, target=app / f"job{i}.exe", directory=shared) for i in range(3)]
        require(all(job.result() == reference for job in jobs), "native cache race changed PE")
    require(build("hit", "hit", flags=release, directory=shared) == reference, "concurrent native publication")
    # A changed include search path can select a different header even though
    # no file named on the command line has changed.
    extra.write_bytes(b'#include <offset.h>\nint offset(void) { return OFFSET; }\n')
    for number in (4, 5):
        includes = root / f"inc{number}"
        includes.mkdir()
        (includes / "offset.h").write_text(f"#define OFFSET {number}\n")
        include_env = dict(env, CPATH=str(includes))
        build("miss", "hit", flags=release, environment=include_env)
        run(42 + number)
    # A native C hit still needs to pick up a replaced, separately compiled object.
    saved = extra.read_bytes()
    extra.write_bytes(b'int bump(void);\nint offset(void) { return bump(); }\n')
    source, obj = app / "bump.c", app / "current.obj"
    for number, expected in ((6, "miss"), (7, "hit")):
        source.write_text(f"int bump(void) {{ return {number}; }}\n")
        subprocess.run([clang, "-c", source, "-o", obj], cwd=app, env=env, check=True, timeout=30)
        flags = ("--release", "--link", obj)
        linked = build(expected, "hit", flags=flags, split=True)
        require(linked == build(flags=flags, split=True, directory=None), "stale linked object")
        run(42 + number)
    extra.write_bytes(saved)
    entry.write_bytes(entry.read_bytes().replace(b"fn main()", b"export fn answer()"))
    dll = app / "native.dll"
    opts = dict(target=dll, flags=("--release", "--emit=dll"), split=True, environment=include_env)
    clean = build(directory=None, **opts)
    require(build("miss", "miss", **opts) == clean == build("hit", "hit", compiler=stage3, **opts),
            "native DLL cache does not match a clean build")
    symbol = re.search(rb"\bxts_api_answer_\w+", dll.with_suffix(".h").read_bytes()).group().decode()
    subprocess.run([sys.executable, "-c", "import ctypes,sys; f=getattr(ctypes.WinDLL(sys.argv[1]),sys.argv[2]);"
                    "sys.exit(0 if f()==47 else 1)", dll, symbol], cwd=root, env=env, timeout=20, check=True)
    print("Verified mixed package/CLI native C inputs, exact snapshots, profiles, PE parity, failures and races")


def verify(bundle):
    stage2, stage3 = bundle_compilers(bundle)
    env = build_environment()
    clang, _ = native_toolchain(env, bundled_clang(bundle))
    examples = bundle / "sources/examples"
    with tempfile.TemporaryDirectory(prefix="xts cache 测试 ") as directory:
        root = Path(directory).resolve()
        native_cache = b"xtsc_cache_native(" in (bundle / "sources/src/runtime/windows_cache.h").read_bytes()
        cache = root / "缓存"
        source = root / "main.xts"
        imported = root / "core.xts"
        exe = root / "app.exe"
        for path in (source, imported):
            shutil.copyfile(examples / path.name, path)

        def build(expected, *args, compiler=stage2, entry=source, output=exe, cc=clang,
                  environment=env, directory=cache, native=None):
            flags = [] if directory is None else ["--cache-dir", directory]
            command = [compiler, entry, "--cc", cc, "-o", output, "--verbose", *flags, *args]
            result = subprocess.run(command, cwd=root, env=environment, capture_output=True, timeout=90)
            trace = [f"xtsc: {kind} cache {mode}" for kind, mode in zip(("C/ABI", "object"), expected)]
            if native_cache and native:
                trace.append(f"xtsc: native C object cache {native}")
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
            build(modes, "--link", linked, native="miss")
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
            verify_modules(stage2, stage3, root / "split", clang, env, api, tools / "clang.exe", native_cache)
        if native_cache:
            verify_native(stage2, stage3, root / "native", clang, env)
        require(not list(root.rglob(".xtsc-*")), "staging files leaked")
        print("Verified relinking on hit, failed publication, concurrent readers and writers, staging cleanup")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    if os.name != "nt":
        parser.error("Windows x64 is required")
    verify(parser.parse_args().bundle.resolve(strict=True))
