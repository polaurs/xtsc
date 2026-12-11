#!/usr/bin/env python3
"""Build two generations with the XTS native driver and exercise its CLI."""
import argparse
import ctypes
import hashlib
import json
import os
import re
import resource
import shutil
import signal
import struct
import subprocess
import tempfile
from functools import partial
from pathlib import Path

from bootstrap import ROOT
from self_host import bundle_compilers
from verify_parser import build_tool


DRIVER = ROOT / "compiler/driver.xts"


def invoke(driver, *args, cwd=ROOT, env=None, preexec_fn=None):
    if env is None:
        env = dict(os.environ)
        env.pop("XTSC_CACHE_DIR", None)
    return subprocess.run([driver, *args], cwd=cwd, env=env, preexec_fn=preexec_fn,
                          capture_output=True, timeout=60)


def succeeds(result):
    assert result.returncode == 0 and not result.stderr, result
    return result.stdout


def diagnostic(result, expected, status=1):
    assert result.returncode == status and result.stdout.startswith(b'{"version":'), result
    report = json.loads(result.stdout)
    assert not report["success"] and report["diagnostics"][0]["code"] == expected, report
    return report["diagnostics"][0]


def self_host(seed, directory, sanitize):
    stage1 = directory / "stage1"
    stage1.mkdir()
    driver = stage1 / "xtsc"
    build_tool(seed, DRIVER, driver, sanitize)
    compilers = [driver]
    for stage in ("stage2", "stage3"):
        folder = directory / stage
        folder.mkdir()
        binary = folder / "xtsc"
        source = folder / "driver.c"
        succeeds(invoke(driver, DRIVER, "--release", "--no-cache", "-o", binary))
        succeeds(invoke(driver, DRIVER, "--emit=c", "--no-cache", "-o", source))
        driver = binary
        compilers.append(driver)
    stage2, stage3 = compilers[1:]
    assert stage2.read_bytes() == stage3.read_bytes(), "native driver self-build changed binary bytes"
    assert (stage2.parent / "driver.c").read_bytes() == (stage3.parent / "driver.c").read_bytes()
    check = (DRIVER, "--check", "--json")
    check2 = succeeds(invoke(stage2, *check))
    assert check2 == succeeds(invoke(stage3, *check)) and json.loads(check2)["success"]
    print(f"Verified stage2/stage3 native driver parity ({stage2.stat().st_size:,} bytes per compiler)")
    return compilers


def limit_file_size():
    _, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (256, hard))
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)


def limit_open_files():
    _, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, hard))


def verify(driver, directory, *, source_root, invoke):
    directory.mkdir()
    env = dict(os.environ, TMPDIR=str(directory))
    env.pop("XTSC_CACHE_DIR", None)
    assert b"XTS bootstrap" in succeeds(invoke(driver, "--version"))

    entry = directory / "输入 file.xts"
    entry.write_text('''import * as std from "std";
fn main(): i32 {
  std.println("完成");
  unsafe(() => {
    if (argumentCount() == 2 && ptrRead(argument(1)) == 45) { return 35; }
  });
  return 42;
}
''')
    library = directory / "dep.xts"
    library.write_text("export fn num(): i32 { return 5; }\n")
    imported = directory / "import.xts"
    imported.write_text('import { num } from "./dep.xts"; fn main(): i32 { return num(); }')
    invalid = directory / "invalid.xts"
    invalid.write_text("fn main(): i32 { return true; }")

    # The default output follows the resolved source path and resource overrides work from another cwd.
    elsewhere = directory / "outside checkout"
    elsewhere.mkdir()
    cc = ("--cc", os.environ.get("XTSC_CC", "clang"))
    resources = ("--std", source_root / "stdlib/std.xts", "--runtime-dir", source_root / "src")
    succeeds(invoke(driver, entry, "--release", *cc, *resources, cwd=elsewhere))
    binary = entry.with_suffix("")
    real = invoke(binary)
    assert real.returncode == 42 and real.stdout == "完成\n".encode() and not real.stderr, real
    (elsewhere / "@runtime").symlink_to(source_root / "src", target_is_directory=True)
    (elsewhere / "@output").mkdir()
    succeeds(invoke(driver, entry, "-o", "@output/program", *cc, "--std", source_root / "stdlib/std.xts",
                    "--runtime-dir", "@runtime", cwd=elsewhere))
    assert invoke(elsewhere / "@output/program").returncode == 42

    # Forward '--' arguments literally and propagate the program exit status.
    called = invoke(driver, "run", entry, "--", "--not a driver flag", env=env)
    assert called.returncode == 35 and called.stdout == real.stdout and not called.stderr, called
    signaled = directory / "signal.xts"
    signaled.write_text("declare fn abort(): void; fn main() { unsafe(() => { abort(); }); }")
    result = invoke(driver, "run", signaled, env=env)
    assert result.returncode == 128 + signal.SIGABRT and not result.stdout, result

    emitted = entry.with_suffix(".c")
    succeeds(invoke(driver, entry, "--emit=c", "--cc", directory / "missing clang"))
    assert b"int main(int argc, char **argv)" in emitted.read_bytes()
    checked = json.loads(succeeds(invoke(driver, "--check", "--json", entry, "--cc", directory / "missing clang")))
    assert checked["success"] and not checked["diagnostics"]

    original = binary.read_bytes()
    diagnostic(invoke(driver, invalid, "-o", binary), "type_mismatch")
    bad_cc = dict(env, XTSC_CC=str(directory / "missing clang"))
    unavailable = diagnostic(invoke(driver, entry, "-o", binary, env=bad_cc), "clang_failed")
    assert unavailable["errno"] != 0, unavailable
    failed = diagnostic(invoke(driver, entry, "-o", binary, "--cc", "/usr/bin/false"), "clang_failed")
    assert failed["status"] == 1 and failed["errno"] == 0, failed
    assert original == binary.read_bytes()
    original_c = emitted.read_bytes()
    diagnostic(invoke(driver, entry, "--emit=c", preexec_fn=limit_file_size), "output_write")
    assert original_c == emitted.read_bytes()

    dep_text = library.read_bytes()
    diagnostic(invoke(driver, imported, "--output", library), "output_conflict")
    assert library.read_bytes() == dep_text
    diagnostic(invoke(driver, "run", imported, "-o", binary), "invalid_arguments", status=2)

    # Two successful builds may race at rename; the destination remains a complete executable.
    command = [driver, imported, "-o", binary]
    with subprocess.Popen(command, cwd=source_root, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as first:
        succeeds(invoke(*command, env=env))
        out, err = first.communicate(timeout=60)
        assert first.returncode == 0 and not out and not err, (first.returncode, out, err)
    result = invoke(binary)
    assert result.returncode == 5 and not result.stdout and not result.stderr, result
    assert not list(directory.rglob(".xtsc-build.*")), "staging directories leaked"


def verify_emission_cache(driver, directory, *, source_root, invoke):
    directory.mkdir()
    cache = directory / "nested" / "输入 cache"
    env = dict(os.environ, XTSC_CACHE_DIR=str(cache), TMPDIR=str(directory))
    for name in ("DYLD_INSERT_LIBRARIES", "DYLD_LIBRARY_PATH", "DYLD_FRAMEWORK_PATH"):
        env.pop(name, None)

    def cached(*args, state, status=0):
        result = invoke(driver, *args, "--verbose", env=env)
        first, *extra = result.stderr.splitlines()
        assert result.returncode == status and first == f"xtsc: C/ABI cache {state}".encode(), result
        assert extra in ([], [b"xtsc: object cache miss"], [b"xtsc: object cache hit"]), result
        return result

    def entries():
        return {path for path in cache.iterdir() if len(path.name) == 64}

    source = directory / "entry.xts"
    source.write_text('''import * as std from "std";
import * as first from "./first";
import * as second from "./second";
import { value } from "./alias";
export fn result(): i32 { return first.value() + second.value() + value(); }
fn main(): i32 { std.println("output"); return result(); }
''')
    first = directory / "first.xts"
    second = directory / "second.xts"
    alias = directory / "alias.xts"
    first.write_text("export fn value(): i32 { return 1; }\n")
    second.write_text("export fn value(): i32 { return 2; }\n")
    alias.symlink_to(first)
    artifact = source.with_suffix(".c")
    header = source.with_suffix(".h")
    emit = (source, "--emit=c")
    cached(*emit, state="miss")
    (entry,) = entries()
    assert not cache.stat().st_mode & 0o077
    original = (artifact.read_bytes(), header.read_bytes())
    stored = entry.read_bytes()
    for broken in (stored[:70], stored[:-1] + bytes([stored[-1] ^ 1]),
                   stored[:64] + struct.pack("<QQ", 2**64 - 1, 0) + stored[80:]):
        entry.write_bytes(broken)
        cached(*emit, state="miss")
        assert entry.read_bytes() == stored
        assert (artifact.read_bytes(), header.read_bytes()) == original
    redirected = directory / "redirected"
    redirected.write_bytes(stored)
    entry.unlink()
    entry.symlink_to(redirected)
    cached(*emit, state="miss")
    assert not entry.is_symlink() and redirected.read_bytes() == stored
    cached(*emit, "--release", state="hit")
    assert (artifact.read_bytes(), header.read_bytes()) == original
    succeeds(invoke(driver, *emit, "--verbose", "--no-cache", "--cache-dir", cache, env=env))

    first.write_text("export fn value(): i32 { return 3; }\n")
    cached(*emit, state="miss")
    assert artifact.read_bytes() != original[0] and entry in entries()
    first.write_text("export fn value(): i32 { return 1; }\n")
    cached(*emit, state="hit")
    before_alias_change = entries()
    alias.unlink()
    alias.symlink_to(second)
    cached(*emit, state="miss")
    assert artifact.read_bytes() != original[0]
    (alias_entry,) = entries() - before_alias_change
    alias_entry.write_bytes(stored)
    cached(*emit, state="miss")
    cached(*emit, state="hit")

    # Two writers of one uncached C/header pair can publish at the same time.
    alias_entry.unlink()
    other = directory / "other.c"
    with subprocess.Popen([driver, *emit, "-o", other], cwd=source_root, env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as producer:
        succeeds(invoke(driver, *emit, env=env))
        out, err = producer.communicate(timeout=60)
        assert producer.returncode == 0 and not out and not err, (producer.returncode, out, err)
    cached(*emit, state="hit")
    assert other.read_bytes() == artifact.read_bytes()
    assert other.with_suffix(".h").read_bytes() == header.read_bytes()

    # Emission hits must still compile against the current runtime and publish new native outputs.
    resources = directory / "resources"
    shutil.copytree(source_root / "src/runtime", resources / "runtime")
    program = directory / "program"
    build = (source, "--runtime-dir", resources, "-o", program)
    cached(*build, state="miss")
    executed = invoke(program)
    assert executed.returncode == 5 and executed.stdout == b"output\n", executed
    runtime = resources / "runtime/stdout.c"
    runtime.write_text(runtime.read_text().replace("bytes[used++] = '\\n';", "bytes[used++] = '!';"))
    cached(*build, state="hit")
    executed = invoke(program)
    assert executed.returncode == 5 and executed.stdout == b"output!", executed
    diagnostic(cached(*build, "--cc", "/usr/bin/false", state="hit", status=1), "clang_failed")
    for state in ("miss", "hit"):
        assert cached("run", source, "--runtime-dir", resources, state=state, status=5).stdout == b"output!"

    declared = directory / "declared.xts"
    declared.write_text("export fn value(): i32 { return 42; }\n")
    for kind, suffix in ("header", ".h"), ("decl", ".d.xts"):
        target = declared.with_suffix(suffix)
        cached(declared, f"--emit={kind}", state="miss")
        contents = target.read_bytes()
        target.unlink()
        cached(declared, f"--emit={kind}", state="hit")
        assert target.read_bytes() == contents

    declared.write_text("fn main(): i32 { return 42; }\n")
    target = declared.with_suffix(".h")
    contents = target.read_bytes()
    cached(declared, "--emit=c", state="miss")
    assert not target.exists()
    target.write_bytes(contents)
    cached(declared, "--emit=c", state="hit")
    assert not target.exists()

    bad = directory / "bad.xts"
    bad.write_text("fn main(): i32 { return false; }\n")
    before_failure = entries()
    diagnostic(cached(bad, "--emit=c", state="miss", status=1), "type_mismatch")
    assert entries() == before_failure

    public = directory / "untrusted cache"
    public.mkdir()
    public.chmod(0o777)
    cached(*emit, "--cache-dir", public, state="unavailable")
    assert not list(public.iterdir())
    assert not list(cache.glob(".write.*")) and not list(directory.rglob(".xtsc-build.*"))


def object_test_compiler():
    chosen = shutil.which(os.environ.get("XTSC_CC", "clang"))
    assert chosen, "Clang is required for native cache verification"
    compiler = Path(chosen).resolve()
    if compiler.name != "clang" and not (compiler.name.startswith("clang-") and compiler.name[6:].isdigit()):
        # Custom compiler wrappers keep the original invocation path.
        compiler = Path(subprocess.check_output(["/usr/bin/xcrun", "--find", "clang"], text=True).strip()).resolve()
    return compiler


def object_test_environment():
    env = dict(os.environ)
    for name in tuple(env):
        if name.startswith("DYLD_") or name in ("CCC_OVERRIDE_OPTIONS", "COMPILER_PATH", "MACOSX_DEPLOYMENT_TARGET"):
            env.pop(name)
    return env


def verify_object_cache(driver, directory, *, source_root, invoke):
    directory.mkdir()
    compiler = object_test_compiler()
    env = object_test_environment()
    cache = directory / "cache"
    source = directory / "main.xts"
    source.write_text('''import * as std from "std";
declare fn external(): i32 from "external_answer";
export fn answer(): i32 { unsafe(() => { return external(); }); }
fn main(): i32 { std.println("test"); return answer(); }
''')
    resources = directory / "resources"
    shutil.copytree(source_root / "src/runtime", resources / "runtime")
    link = directory / "link-input.o"
    native = directory / "link-input.c"

    def link_input(value):
        native.write_text(f"int external_answer(void) {{ return {value}; }}\n")
        succeeds(invoke(compiler, "-std=c11", "-mmacosx-version-min=11.0", "-c", native, "-o", link, env=env))

    common = (source, "--cc", compiler, "--runtime-dir", resources, "--release")
    program = directory / "位置 output" / "program"
    program.parent.mkdir()
    build = (*common, "--link", link, "-o", program)

    def cached(args, emission, object_state, extra_env=None, *, cache_dir=cache):
        result = invoke(driver, *args, "--cache-dir", cache_dir, "--verbose", env=env if extra_env is None else extra_env)
        expected = [f"xtsc: C/ABI cache {emission}".encode()]
        if object_state:
            expected.append(f"xtsc: object cache {object_state}".encode())
        assert result.returncode == 0 and result.stderr.splitlines() == expected, result

    def check_program(status, stdout):
        result = invoke(program)
        assert result.returncode == status and result.stdout == stdout and not result.stderr, result

    link_input(7)
    succeeds(invoke(driver, *build, "--no-cache", env=env))
    original = program.read_bytes()
    cached(build, "miss", "miss")
    check_program(7, b"test\n")
    first = program.read_bytes()
    cached(build, "hit", "hit")
    assert program.read_bytes() == first and first == original

    link_input(9)
    cached(build, "hit", "hit")
    check_program(9, b"test\n")
    runtime = resources / "runtime/stdout.c"
    previous = runtime.read_text()
    runtime.write_text(previous.replace("bytes[used++] = '\\n';", "bytes[used++] = '!';"))
    cached(build, "hit", "miss")
    check_program(9, b"test!")
    runtime.write_text(previous)
    cached(build, "hit", "hit")
    check_program(9, b"test\n")
    cached(build, "hit", "miss", dict(env, MACOSX_DEPLOYMENT_TARGET="15.0"))
    cached(build, "hit", "hit")

    object_path = directory / "api.o"
    build_obj = (*common, "-c", "-o", object_path)
    succeeds(invoke(driver, *build_obj, "--no-cache", env=env))
    original_object = object_path.read_bytes()
    original_mode = object_path.stat().st_mode
    previous_entries = set(cache.iterdir())
    cached(build_obj, "miss", "miss")
    (entry,) = (path for path in set(cache.iterdir()) - previous_entries if path.read_bytes()[80:84] == bytes.fromhex("cffaedfe"))
    cached(build_obj, "hit", "hit")
    assert object_path.read_bytes() == original_object and object_path.stat().st_mode == original_mode
    assert b"xts_api_answer_" in object_path.with_suffix(".h").read_bytes()
    payload = entry.read_bytes()
    entry.write_bytes(payload[:-1] + bytes([payload[-1] ^ 1]))
    cached(build_obj, "hit", "miss")
    assert entry.read_bytes() == payload

    dylib = directory / "abi.dylib"
    build_dylib = (*common, "--emit=dylib", "--link", link, "-o", dylib)
    succeeds(invoke(driver, *build_dylib, "--no-cache", env=env))
    original_dylib = dylib.read_bytes()
    # Darwin can use the same PIC object for an executable and a dylib.
    dylib_cache = directory / "dylib-cache"
    cached(build_dylib, "miss", "miss", cache_dir=dylib_cache)
    cached(build_dylib, "hit", "hit", cache_dir=dylib_cache)
    assert dylib.read_bytes() == original_dylib and b"@rpath/abi.dylib" in original_dylib

    wrapper = directory / "clang"
    wrapper.write_text("#!/bin/sh\nexec \"$XTSC_REAL_CLANG\" \"$@\"\n")
    wrapper.chmod(0o755)
    cached((*build, "--cc", wrapper), "hit", None, dict(env, XTSC_REAL_CLANG=str(compiler)))
    assert not list(cache.glob(".write.*")) and not list(dylib_cache.glob(".write.*"))
    assert not list(directory.rglob(".xtsc-build.*"))


def verify_split_modules(driver, directory, *, source_root, invoke):
    directory.mkdir()
    compiler = object_test_compiler()
    env = object_test_environment()
    env.pop("XTSC_CACHE_DIR", None)
    entry = directory / "main.xts"
    dep = directory / "dep.xts"
    sibling = directory / "sibling.xts"
    entry.write_text('''import * as std from "std";
import { Counter, result, formatted } from "./dep.xts";
import { extra } from "./sibling.xts";
export fn textLength(): i32 {
  const value = formatted();
  if (value.kind == "ready") { return value.text.length as i32; }
  return 0;
}
fn main(): i32 {
  const value = formatted();
  if (value.kind == "ready") { std.println(value.text); }
  let counter: Counter = { value: result(0) };
  counter.value = counter.value + extra();
  return counter.value;
}
''')
    sibling.write_text("export fn extra(): i32 { return 1; }\n")
    original = '''export type Text = { kind: "ready"; text: string; } | { kind: "empty"; };
fn seed(): i32 { return 7; }
export fn result(offset: i32): i32 { return seed() + (argumentCount() as i32) + (offset as i32); }
export fn formatted(): Text { return { kind: "ready", text: `value=${seed()}` }; }
export fn unused(value: i32): i32 { return value as i32; }
export type Counter = { value: i32; };
'''
    dep.write_text(original)
    cache = directory / "cache"
    binary = directory / '位置 "quoted"\\output' / "program"
    binary.parent.mkdir()
    resources = directory / "resources"
    shutil.copytree(source_root / "src/runtime", resources / "runtime")
    common = (entry, "--cc", compiler, "--release", "--runtime-dir", resources)
    split = ("--incremental", "--verbose")

    def build(*flags, hits, compiled, emission="hit", preexec_fn=None, child_env=env):
        result = invoke(driver, *common, *split, *flags, env=child_env, preexec_fn=preexec_fn)
        expected = f"xtsc: module objects: {hits} hit, {compiled} compiled\n".encode()
        if "--no-cache" not in flags:
            expected = f"xtsc: C/ABI cache {emission}\n".encode() + expected
        assert result.returncode == 0 and result.stderr == expected and not result.stdout, result

    def expect_program(status, stdout):
        result = invoke(binary)
        assert result.returncode == status and result.stdout == stdout and not result.stderr, result

    def expect_clean_match():
        reference = binary.read_bytes(), binary.with_suffix(".h").read_bytes()
        build(*cached, "--no-cache", hits=0, compiled=4)
        assert (binary.read_bytes(), binary.with_suffix(".h").read_bytes()) == reference

    cached = ("--cache-dir", cache, "-o", binary)
    build(*cached, hits=0, compiled=4, emission="miss")
    expect_program(9, b"value=7\n")
    build(*cached, hits=4, compiled=0)
    (emission_entry,) = (path for path in cache.iterdir()
                         if path.read_bytes()[80:].startswith(b"#define XTS_SPLIT_RUNTIME_STATE 1\n"))
    original_emission = emission_entry.read_bytes()
    emission_entry.write_bytes(original_emission[:-1] + bytes([original_emission[-1] ^ 1]))
    build(*cached, hits=4, compiled=0, emission="miss")
    assert emission_entry.read_bytes() == original_emission

    # A temporary executable shares the objects but has its own headerless C snapshot.
    for state in ("miss", "hit"):
        result = invoke(driver, "run", *common, *split, "--cache-dir", cache, env=dict(env, TMPDIR=str(directory)))
        assert result.returncode == 9 and result.stdout == b"value=7\n" and result.stderr.splitlines() == [
            f"xtsc: C/ABI cache {state}".encode(), b"xtsc: module objects: 4 hit, 0 compiled",
        ], result
    build(*cached, hits=4, compiled=0)

    # Runtime includes and their macros must be checked even with warm module objects.
    runtime = resources / "runtime/stdout.c"
    previous = runtime.read_text()
    runtime.write_text('#include <xts_test_override.h>\n' + previous.replace(
        "bytes[used++] = '\\n';", "bytes[used++] = XTS_TEST_NEWLINE;"))
    headers = directory / "headers"
    headers.mkdir()
    override = headers / "xts_test_override.h"
    include_env = dict(env, CPATH=str(headers))
    for token in (b"!", b"?"):
        override.write_bytes(b"#define XTS_TEST_NEWLINE '" + token + b"'\n")
        build(*cached, hits=0, compiled=4, child_env=include_env)
        expect_program(9, b"value=7" + token)
        build(*cached, hits=4, compiled=0, child_env=include_env)
    previous_binary = binary.read_bytes()
    previous_header = binary.with_suffix(".h").read_bytes()
    previous_cache = {path.name: path.read_bytes() for path in cache.iterdir()}
    override.unlink()
    failed = invoke(driver, *common, *split, *cached, env=include_env)
    diagnostic(failed, "clang_failed")
    assert b"xts_test_override.h" in failed.stderr
    assert binary.read_bytes() == previous_binary and binary.with_suffix(".h").read_bytes() == previous_header
    after_failure = {path.name: path.read_bytes() for path in cache.iterdir()}
    assert all(after_failure.get(name) == content for name, content in previous_cache.items())
    # Whole-program fallback can save generated C before native compilation fails.
    assert all(not after_failure[name].startswith(bytes.fromhex("cffaedfe"))
               for name in after_failure.keys() - previous_cache.keys())
    assert not list(directory.rglob(".xtsc-build.*"))
    runtime.write_text(previous)
    build(*cached, hits=4, compiled=0)
    expect_program(9, b"value=7\n")

    # An extra #line marker in a runtime include must not become a module boundary.
    runtime.write_text('#line 1 "xts-unit-57.c"\n' + previous)
    fallback = invoke(driver, *common, *split, "--no-cache", "-o", binary, env=env)
    assert fallback.returncode == 0 and not fallback.stdout and fallback.stderr.splitlines() == [
        b"xtsc: module objects unavailable; using whole-program build",
    ], fallback
    expect_program(9, b"value=7\n")
    runtime.write_text(previous)
    build(*cached, hits=4, compiled=0)

    before_edit = set(cache.iterdir())
    dep.write_text(original.replace("return 7;", "const next: i32 = 8; return next * 2;"))
    build(*cached, hits=3, compiled=1, emission="miss")
    expect_program(18, b"value=16\n")
    rebuilt = binary.read_bytes()
    (changed_entry,) = set(cache.iterdir()) - before_edit
    assert emission_entry.read_bytes() != original_emission
    content = changed_entry.read_bytes()
    assert content[:4] == bytes.fromhex("cffaedfe"), "module cache did not store a raw Mach-O object"
    changed_entry.write_bytes(content[:-1] + bytes([content[-1] ^ 1]))
    build(*cached, hits=3, compiled=1)
    assert changed_entry.read_bytes() == content and binary.read_bytes() == rebuilt
    build(*cached, hits=4, compiled=0, preexec_fn=limit_open_files)
    assert binary.read_bytes() == rebuilt

    # A raw object without its checksum must miss. The portable framed entry
    # also works on a filesystem that cannot attach the checksum as an xattr.
    replacement = directory / "replacement.o"
    replacement.write_bytes(content)
    replacement.replace(changed_entry)
    build(*cached, hits=3, compiled=1)
    frame = changed_entry.name.encode() + struct.pack("<QQ", len(content), 0) + content
    replacement.write_bytes(frame + hashlib.sha256(frame).digest())
    replacement.replace(changed_entry)
    build(*cached, hits=4, compiled=0)
    assert binary.read_bytes() == rebuilt
    expect_clean_match()

    library = directory / 'api "quoted"\\name.dylib'
    dylib = ("--emit=dylib", "-o", library, "--cache-dir", directory / "dylib-cache")
    build(*dylib, hits=0, compiled=4, emission="miss")
    clean_library = library.read_bytes()
    assert ("@rpath/" + library.name).encode() in clean_library
    build(*dylib, hits=4, compiled=0)
    assert library.read_bytes() == clean_library
    dynamic = ctypes.CDLL(str(library))
    header = library.with_suffix(".h").read_text()
    entry_symbol = re.search(r"\b(xts_api_textLength_[0-9a-f]+)\(", header)
    assert entry_symbol, header
    assert getattr(dynamic, entry_symbol[1])() == 8

    layout = original.replace('text: string;', 'text: string; count: i32;').replace(
        'text: `value=${seed()}`', 'text: `value=${seed()}`, count: 1')
    dep.write_text(layout)
    build(*cached, hits=2, compiled=2, emission="miss")
    expect_program(9, b"value=7\n")
    expect_clean_match()

    signature = layout.replace("result(offset: i32)", "result(offset: u32)")
    dep.write_text(signature)
    build(*cached, hits=2, compiled=2, emission="miss")
    expect_program(9, b"value=7\n")
    expect_clean_match()

    dep.write_text(signature.replace("unused(value: i32)", "unused(value: u32)"))
    build(*cached, hits=3, compiled=1, emission="miss")
    expect_program(9, b"value=7\n")
    expect_clean_match()

    wrapper = directory / "clang"
    wrapper.write_text('#!/bin/sh\nexec "$XTSC_REAL_CLANG" "$@"\n')
    wrapper.chmod(0o755)
    wrapped = invoke(driver, *common, *split, "--cc", wrapper, "--no-cache", "-o", binary,
                     env=dict(env, XTSC_REAL_CLANG=str(compiler)))
    assert wrapped.returncode == 0 and wrapped.stderr == b"xtsc: module objects unavailable; using whole-program build\n", wrapped
    expect_program(9, b"value=7\n")
    assert not list(directory.rglob(".xtsc-build.*"))

    # C translation units must agree on declarations for the same external symbol.
    native_entry = directory / "native.xts"
    native_entry.write_text('''import { left } from "./left";
import { right } from "./right";
declare fn linkValue(): i32 from "fixture_native_value";
fn main(): i32 { unsafe(() => { return left() + right() + linkValue(); }); }
''')
    native_left = directory / "left.xts"
    native_left.write_text('''declare fn leftAbs(value: i32): i32 from "abs";
export fn left(): i32 { unsafe(() => { return leftAbs(-3); }); }
''')
    native_right = directory / "right.xts"
    right = '''declare fn rightAbs(value: i32): i32 from "abs";
export fn right(): i32 { unsafe(() => { return rightAbs(4) as i32; }); }
'''
    native_right.write_text(right)
    native_binary = directory / "native"
    native_source = directory / "external.c"
    link_input = directory / "external.o"

    def build_link_input(symbol, value, *flags):
        native_source.write_text(f"int {symbol}(void) {{ return {value}; }}\n")
        succeeds(invoke(compiler, "-std=c11", "-mmacosx-version-min=11.0", *flags,
                        "-c", native_source, "-o", link_input, env=env))

    native = (native_entry, "--cc", compiler, "--incremental", "--cache-dir", directory / "native-cache",
              "--link", link_input, "--verbose", "-o", native_binary)
    build_link_input("fixture_native_value", 0)
    first = invoke(driver, *native, env=env)
    assert first.returncode == 0 and first.stderr.splitlines() == [
        b"xtsc: C/ABI cache miss", b"xtsc: module objects: 0 hit, 3 compiled",
    ], first
    assert invoke(native_binary).returncode == 7
    build_link_input("fixture_native_value", 11)
    linked = invoke(driver, *native, env=env)
    assert linked.returncode == 0 and linked.stderr.splitlines() == [
        b"xtsc: C/ABI cache hit", b"xtsc: module objects: 3 hit, 0 compiled",
    ], linked
    assert invoke(native_binary).returncode == 18

    # A source passed through --link gives Clang an additional compile job.
    # Keep that driver behavior when the two-job probe cannot describe the link.
    from_source = (*native, "--link", native_source, "-o", directory / "linked-source")
    native_source.write_text("int extra_translation_unit(void) { return 0; }\n")
    fallback = invoke(driver, *from_source, "--no-cache", env=env)
    assert fallback.returncode == 0 and fallback.stderr.splitlines() == [
        b"xtsc: link plan unavailable; using Clang driver", b"xtsc: module objects: 0 hit, 3 compiled",
    ], fallback
    assert invoke(directory / "linked-source").returncode == 18

    # Clang chooses the LTO plugin for native links that include external bitcode.
    build_link_input("fixture_native_value", 20, "-flto")
    assert link_input.read_bytes()[:4] in (b"\xde\xc0\x17\x0b", b"BC\xc0\xde")
    bitcode = invoke(driver, *native, env=env)
    assert bitcode.returncode == 0 and bitcode.stderr.splitlines() == [
        b"xtsc: C/ABI cache hit", b"xtsc: module objects: 3 hit, 0 compiled",
    ], bitcode
    assert invoke(native_binary).returncode == 27

    before_conflict = native_binary.read_bytes()
    build_link_input("different_symbol", 0)
    missing = invoke(driver, *native, env=env)
    diagnostic(missing, "clang_failed")
    assert missing.stderr.count(b"linker command failed") == 1 and b"fixture_native_value" in missing.stderr, missing
    assert b"direct link failed; retrying through Clang with staged module objects" in missing.stderr, missing
    assert native_binary.read_bytes() == before_conflict
    native_right.write_text(right.replace("value: i32): i32", "value: u32): u32"))
    issue = diagnostic(invoke(driver, *native, env=env), "conflicting_c_extern")
    assert Path(issue["path"]) == native_right.resolve(), issue
    assert native_binary.read_bytes() == before_conflict
    assert not list(directory.rglob(".xtsc-build.*"))


def verify_system_clang(driver, directory, *, source_root, invoke):
    directory.mkdir()
    env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LC_ALL": "C", "TMPDIR": str(directory)}
    if "DEVELOPER_DIR" in os.environ:
        env["DEVELOPER_DIR"] = os.environ["DEVELOPER_DIR"]
    entry = directory / "main.xts"
    dep = directory / "dep.xts"
    entry.write_text('import { value } from "./dep"; fn main(): i32 { return value(); }\n')
    body = "export fn value(): i32 { return %d; }\n"
    dep.write_text(body % 7)
    executable = directory / "program"
    cache = ("--cache-dir", directory / "cache", "--verbose")
    build = (entry, "--incremental", *cache, "-o", executable)

    def expects(result, emission, native):
        assert result.returncode == 0 and not result.stdout and result.stderr.splitlines() == [
            f"xtsc: C/ABI cache {emission}".encode(), f"xtsc: {native}".encode(),
        ], result

    expects(invoke(driver, *build, env=env), "miss", "module objects: 0 hit, 2 compiled")
    assert invoke(executable).returncode == 7
    expects(invoke(driver, *build, "--cc", "/usr/bin/clang", env=env), "hit", "module objects: 2 hit, 0 compiled")

    dep.write_text(body % 23)
    expects(invoke(driver, *build, env=env), "miss", "module objects: 1 hit, 1 compiled")
    assert invoke(executable).returncode == 23

    # An early type error must still drain the SDK discovery pipe and reap both queries.
    # The environment exceeds a Darwin pipe's buffer and cannot be collected by waiting first.
    dep.write_text('export fn value(): i32 { return "invalid"; }\n')
    previous = executable.read_bytes()
    invalid = invoke(driver, *build, env=dict(env, XTSC_TEST_ENV="x" * (128 * 1024)))
    diagnostic(invalid, "type_mismatch")
    assert executable.read_bytes() == previous and not list(directory.rglob(".xtsc-build.*"))
    dep.write_text(body % 23)

    sdk = succeeds(invoke("/usr/bin/xcrun", "--sdk", "macosx", "--show-sdk-path", env=env)).decode().strip()
    sdk_env = dict(env, SDKROOT=sdk, MACOSX_DEPLOYMENT_TARGET="15.0")
    expects(invoke(driver, *build, env=sdk_env), "hit", "module objects: 0 hit, 2 compiled")
    expects(invoke(driver, *build, env=sdk_env), "hit", "module objects: 2 hit, 0 compiled")
    assert invoke(executable).returncode == 23

    obj = (dep, "-c", *cache, "-o", directory / "dep.o")
    expects(invoke(driver, *obj, env=env), "miss", "object cache miss")
    expects(invoke(driver, *obj, env=env), "hit", "object cache hit")

    # Preserve Clang's include paths and allow embedded newlines in environment values.
    resources = directory / "resources"
    shutil.copytree(source_root / "src/runtime", resources / "runtime")
    runtime = resources / "runtime/stdout.c"
    runtime.write_text('#include <xts_test_override.h>\n' + runtime.read_text().replace(
        "bytes[used++] = '\\n';", "bytes[used++] = XTS_TEST_NEWLINE;"))
    headers = directory / "system headers"
    headers.mkdir()
    override = headers / "xts_test_override.h"
    entry.write_text('import * as std from "std"; fn main(): i32 { std.println("system"); return 0; }\n')
    include_env = dict(sdk_env, CPATH=str(headers), XTSC_TEST_ENV="first line\nsecond line")
    with_header = (*build, "--runtime-dir", resources)
    for token, emission in ((b"!", "miss"), (b"?", "hit")):
        override.write_bytes(b"#define XTS_TEST_NEWLINE '" + token + b"'\n")
        expects(invoke(driver, *with_header, env=include_env), emission, "module objects: 0 hit, 2 compiled")
        assert succeeds(invoke(executable)) == b"system" + token
        expects(invoke(driver, *with_header, env=include_env), "hit", "module objects: 2 hit, 0 compiled")
    clean = directory / "system clean"
    succeeds(invoke(driver, entry, "--runtime-dir", resources, "--no-cache", "-o", clean, env=include_env))
    assert succeeds(invoke(clean)) == succeeds(invoke(executable)) == b"system?"

    # Unsupported environment text is handled by the original xcrun invocation.
    binary_env = {os.fsencode(key): os.fsencode(value) for key, value in include_env.items()}
    binary_env[b"XTSC_TEST_ENV"] = b"\xff"
    expects(invoke(driver, *with_header, env=binary_env), "hit", "module objects: 2 hit, 0 compiled")
    assert succeeds(invoke(executable)) == b"system?"
    assert not list(directory.rglob(".xtsc-build.*"))


def verify_std_reachability(driver, directory, *, invoke):
    directory.mkdir()
    stdlib = directory / "std.xts"
    stdlib.write_text('''export fn count(value: u32): u32 { return step(value); }
fn step(value: u32): u32 {
  if (value == 0) { return 9; }
  return count(value - 1);
}
export fn format(value: u32): string { return decorate(value); }
fn decorate(value: u32): string { return `value=${value}`; }
''')
    entry = directory / "main.xts"
    entry.write_text('''import { count } from "std";
export fn answer(): u32 { return count(4); }
fn main(): i32 { return answer() as i32; }
''')
    base = (entry, "--std", stdlib, "--no-cache")
    c_file = directory / "program.c"
    succeeds(invoke(driver, *base, "--emit=c", "-o", c_file))
    assert b"runtime/strings.c" not in c_file.read_bytes()
    for mode in ((), ("--incremental",)):
        binary = directory / "program"
        succeeds(invoke(driver, *base, *mode, "-o", binary))
        assert invoke(binary).returncode == 9

    entry.write_text('''import { format } from "std";
fn main(): i32 { return format(9).length as i32; }
''')
    succeeds(invoke(driver, *base, "--emit=c", "-o", c_file))
    assert b"runtime/strings.c" in c_file.read_bytes()
    succeeds(invoke(driver, *base, "--incremental", "-o", binary))
    assert invoke(binary).returncode == 7

    stdlib.write_text(stdlib.read_text() + "export fn invalid(): i32 { return false; }\n")
    diagnostic(invoke(driver, *base, "--emit=c", "-o", c_file), "type_mismatch")


def verify_publish_signal_transaction(driver, directory, *, source_root, invoke):
    assert source_root.is_dir()
    directory.mkdir()
    compiler = object_test_compiler()
    env = object_test_environment()
    interposer = directory / "trigger.c"
    library = directory / "trigger.dylib"
    interposer.write_text(r'''
#define _DARWIN_C_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static int triggered;

static int trigger_sigmask(int how, const sigset_t *set, sigset_t *old) {
  if (strstr(getprogname(), "xtsc") != NULL) {
    const char *failure = getenv("XTSC_TEST_SIGMASK_FAIL");
    if (failure != NULL && atoi(failure) == how) { return EINVAL; }
  }
  return sigprocmask(how, set, old);
}

static int trigger_rename(const char *source, const char *target) {
  if (strstr(getprogname(), "xtsc") == NULL) {
    return renameat(AT_FDCWD, source, AT_FDCWD, target);
  }
  const char *selected = getenv("XTSC_TEST_RENAME_TARGET");
  int matched = !triggered && selected != NULL && strcmp(target, selected) == 0;
  int status = renameat(AT_FDCWD, source, AT_FDCWD, target);
  if (matched && status == 0) {
    triggered = 1;
    const char *signal_text = getenv("XTSC_TEST_SIGNAL");
    if (signal_text != NULL) { raise(atoi(signal_text)); }
  }
  return status;
}

#define DYLD_INTERPOSE(replacement, replacee) \
  __attribute__((used)) static struct { \
    const void *replacement; \
    const void *replacee; \
  } _interpose_##replacee __attribute__((section("__DATA,__interpose"))) = { \
    (const void *)(unsigned long)&replacement, \
    (const void *)(unsigned long)&replacee, \
  };

DYLD_INTERPOSE(trigger_rename, rename)
DYLD_INTERPOSE(trigger_sigmask, pthread_sigmask)
''')
    succeeds(invoke(compiler, "-dynamiclib", interposer, "-o", library, env=env))

    source = directory / "api.xts"
    output = directory / "api.o"
    header = output.with_suffix(".h")
    command = (source, "-c", "--no-cache", "-o", output)
    old = "export fn markerOld(value: u32): u32 { return value; }\n"
    new = "export fn markerNew(value: u32): u32 { return value + 1; }\n"

    def build(text):
        source.write_text(text)
        succeeds(invoke(driver, *command))

    def pair():
        return header.read_bytes(), output.read_bytes()

    def triggered_env(target, sig):
        return dict(env, DYLD_INSERT_LIBRARIES=str(library),
                    XTSC_TEST_RENAME_TARGET=str(target), XTSC_TEST_SIGNAL=str(int(sig)))

    build(new)
    clean_pair = pair()
    clean_symbols = subprocess.run(
        ["nm", "-gU", output], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    ).stdout
    assert b"markerNew" in clean_symbols and b"markerOld" not in clean_symbols, clean_symbols
    for sig in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
        build(old)
        source.write_text(new)
        interrupted = invoke(driver, *command, env=triggered_env(header, sig))
        assert interrupted.returncode == -sig, (sig, interrupted)
        actual_pair = pair()
        assert actual_pair == clean_pair, (
            sig, actual_pair[0] == clean_pair[0], actual_pair[1] == clean_pair[1],
            interrupted.stderr)

    stale_source = directory / "stale.xts"
    stale_output = directory / "stale.o"
    stale_header = stale_output.with_suffix(".h")
    stale_command = (stale_source, "-c", "--no-cache", "-o", stale_output)
    private = "fn markerPrivate(value: u32): u32 { return value + 1; }\n"

    def build_stale(text):
        stale_source.write_text(text)
        succeeds(invoke(driver, *stale_command))

    build_stale(private)
    clean_object = stale_output.read_bytes()
    assert not stale_header.exists()
    for sig in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
        build_stale(old)
        assert stale_header.exists()
        stale_source.write_text(private)
        interrupted = invoke(driver, *stale_command,
                             env=triggered_env(stale_output, sig))
        assert interrupted.returncode == -sig, (sig, interrupted)
        assert not stale_header.exists(), (sig, stale_header.read_bytes())
        assert stale_output.read_bytes() == clean_object, sig

    cached_output = directory / "cached.o"
    cached_header = cached_output.with_suffix(".h")
    cached_command = (source, "-c", "--cache-dir", directory / "cache", "-o", cached_output)

    def build_cached(text):
        source.write_text(text)
        succeeds(invoke(driver, *cached_command))

    build_cached(old)
    build_cached(private)
    clean_cached_object = cached_output.read_bytes()
    assert not cached_header.exists()
    for sig in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
        build_cached(old)
        assert cached_header.exists()
        source.write_text(private)
        interrupted = invoke(driver, *cached_command,
                             env=triggered_env(cached_output, sig))
        assert interrupted.returncode == -sig, (sig, interrupted)
        assert not cached_header.exists(), (sig, cached_header.read_bytes())
        assert cached_output.read_bytes() == clean_cached_object, sig

    if b"XTS bootstrap" in succeeds(invoke(driver, "--version")):
        build(old)
        before_failure = pair()
        blocked = invoke(driver, *command,
                         env=dict(env, DYLD_INSERT_LIBRARIES=str(library),
                                  XTSC_TEST_SIGMASK_FAIL="1"))
        diagnostic(blocked, "output_publish")
        assert pair() == before_failure

        source.write_text(new)
        restore_failed = invoke(driver, *command,
                                env=dict(env, DYLD_INSERT_LIBRARIES=str(library),
                                         XTSC_TEST_SIGMASK_FAIL="3"))
        diagnostic(restore_failed, "output_publish")
        assert pair() == clean_pair


def verify_stage(driver, directory, stage, source_root):
    stage_invoke = partial(invoke, cwd=source_root)
    for suite, name in (
        (verify, "cases"),
        (verify_emission_cache, "cache"),
        (verify_object_cache, "objects"),
        (verify_split_modules, "split"),
        (verify_system_clang, "system clang"),
        (verify_publish_signal_transaction, "publication signals"),
    ):
        suite(driver, directory / f"{stage} {name}", source_root=source_root, invoke=stage_invoke)
    verify_std_reachability(driver, directory / f"{stage} std reachability", invoke=stage_invoke)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    source = cli.add_mutually_exclusive_group()
    source.add_argument("--compiler", type=Path, default=ROOT / "target/release/xtsc")
    source.add_argument("--bundle", type=Path, help="exercise both compilers in a verified self-host bundle")
    cli.add_argument("--sanitize", action="store_true", help="instrument stage1 and exercise its CLI as well")
    args = cli.parse_args()
    if args.bundle and args.sanitize:
        cli.error("--sanitize requires building a new stage1")
    with tempfile.TemporaryDirectory(prefix="xts-native-driver-") as temporary:
        directory = Path(temporary)
        if args.bundle:
            bundle = args.bundle.resolve()
            stage2, stage3 = bundle_compilers(bundle)
            verify_stage(stage2, directory, "stage2", bundle / "sources")
            verify_stage(stage3, directory, "stage3", bundle / "sources")
            print("Verified native build, run, check, publication, and whole-program and module caches on both stages")
        else:
            stage1, _, stage3 = self_host(args.compiler.resolve(), directory, args.sanitize)
            verify_stage(stage3, directory, "stage3", ROOT)
            if args.sanitize:
                verify_stage(stage1, directory, "stage1", ROOT)
            else:
                verify_publish_signal_transaction(
                    stage1, directory / "stage1 publication signals", source_root=ROOT,
                    invoke=partial(invoke, cwd=ROOT))
            print(f"Verified native build, run, check, publication, and whole-program and module caches; stage1 sanitizers={args.sanitize}")


if __name__ == "__main__":
    main()
