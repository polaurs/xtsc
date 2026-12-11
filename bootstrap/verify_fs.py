#!/usr/bin/env python3
"""Compile and run the directory and filesystem mutation API on XTS stages and the Rust reference."""

import argparse
import json
import os
import platform
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from textwrap import dedent

from bootstrap import ROOT
from self_host import bundle_compilers
from verify_io import (
    Compiler, build_executable, build_object, check_source, exported_name, require_success, run,
)

if not __debug__:
    raise SystemExit("verify_fs.py requires assertions; do not run Python with -O")

DEFAULT_BUNDLE = ROOT / "target/self-host/work-3-v56-fs-candidate"
DEFAULT_REFERENCE = ROOT / "target/release/xtsc"
SUCCESS_BASE = 0x10000000
INVALID_PATH = 1
NOT_FOUND = 2
PERMISSION_DENIED = 3
NOT_DIRECTORY = 4
PATH_TOO_LONG = 5
IO_FAILURE = 7
CLOSE_FAILURE = 8
ALREADY_EXISTS = 9
NOT_EMPTY = 10
CROSS_DEVICE = 11

PROGRAM = dedent(
    '''
    import * as fs from "fs";
    import { DirEntryListResult, FsResult } from "fs";

    fn fsCode(result: FsResult): u32 {
      if (!result.ok) { return result.code as u32; }
      return 268435456;
    }

    export fn listProbe(path: Slice<u8>, destination: Ptr<u8>, capacity: usize): u32 {
      unsafe(() => {
        const result: DirEntryListResult = fs.listDirectory(path, destination, capacity);
        if (result.ok) {
          let value = 268435456 + (result.entryCount as u32) * 1000000 + (result.bytesWritten as u32) * 2;
          if (result.truncated) { value = value + 1; }
          return value;
        }
        return result.code as u32;
      });
    }

    export fn mkdirProbe(path: Slice<u8>): u32 {
      return fsCode(fs.makeDirectory(path));
    }

    export fn removeProbe(path: Slice<u8>): u32 {
      return fsCode(fs.removeFile(path));
    }

    export fn rmdirProbe(path: Slice<u8>): u32 {
      return fsCode(fs.removeDirectory(path));
    }

    export fn renameProbe(source: Slice<u8>, target: Slice<u8>): u32 {
      return fsCode(fs.renamePath(source, target));
    }

    export fn sizeProbe(path: Slice<u8>): u32 {
      const result = fs.fileSize(path);
      if (result.ok) { return 268435456 + (result.size as u32); }
      return result.code as u32;
    }
    '''
).strip() + "\n"

HARNESS_TEMPLATE = r'''
#include "probe.h"
#include <dirent.h>
#include <dlfcn.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static int environmentInteger(const char *name, int fallback) {
  const char *value = getenv(name);
  return value == NULL ? fallback : atoi(value);
}

static int (*realUnlinkat)(int, const char *, int);
static struct dirent *(*realReaddir)(DIR *);
static int (*realClosedir)(DIR *);
static long readdirCalls;
static int unlinkatTriggered;

int unlinkat(int directory, const char *path, int flags) {
  if (realUnlinkat == NULL) {
    *(void **)(&realUnlinkat) = dlsym(RTLD_NEXT, "unlinkat");
    if (realUnlinkat == NULL) {
      fprintf(stderr, "cannot resolve unlinkat: %s\n", dlerror());
      abort();
    }
  }
  const char *selected = getenv("XTS_FS_TEST_UNLINK_BASENAME");
  const char *marker = getenv("XTS_FS_TEST_UNLINK_MARKER");
  const char *release = getenv("XTS_FS_TEST_UNLINK_RELEASE");
  if (!unlinkatTriggered && selected != NULL && marker != NULL && release != NULL
      && strcmp(path, selected) == 0) {
    unlinkatTriggered = 1;
    FILE *signal = fopen(marker, "w");
    if (signal == NULL || fclose(signal) != 0) {
      fprintf(stderr, "cannot create unlinkat marker\n");
      abort();
    }
    for (int attempt = 0; attempt < 10000; ++attempt) {
      if (access(release, F_OK) == 0) break;
      usleep(1000);
    }
  }
  return realUnlinkat(directory, path, flags);
}

struct dirent *readdir(DIR *stream) {
  if (realReaddir == NULL) {
    *(void **)(&realReaddir) = dlsym(RTLD_NEXT, "readdir");
    if (realReaddir == NULL) {
      fprintf(stderr, "cannot resolve readdir: %s\n", dlerror());
      abort();
    }
  }
  readdirCalls++;
  const int failAfter = environmentInteger("XTS_FS_TEST_READDIR_FAIL_AFTER", 0);
  if (failAfter > 0 && readdirCalls == failAfter) {
    errno = environmentInteger("XTS_FS_TEST_READDIR_ERROR", EIO);
    return NULL;
  }
  return realReaddir(stream);
}

int closedir(DIR *stream) {
  if (realClosedir == NULL) {
    *(void **)(&realClosedir) = dlsym(RTLD_NEXT, "closedir");
    if (realClosedir == NULL) {
      fprintf(stderr, "cannot resolve closedir: %s\n", dlerror());
      abort();
    }
  }
  const int status = realClosedir(stream);
  if (getenv("XTS_FS_TEST_CLOSEDIR_ERROR") != NULL) {
    errno = environmentInteger("XTS_FS_TEST_CLOSEDIR_ERROR", EIO);
    return -1;
  }
  return status;
}

static __SLICE_TYPE__ viewOf(const char *text) {
  __SLICE_TYPE__ view = { (const uint8_t *)text, strlen(text) };
  return view;
}

static uint32_t listCall(__SLICE_TYPE__ path, uint8_t *buffer, size_t capacity) {
  return __LIST__(path, buffer, capacity);
}

static uint32_t mkdirCall(__SLICE_TYPE__ path) { return __MKDIR__(path); }
static uint32_t removeCall(__SLICE_TYPE__ path) { return __REMOVE__(path); }
static uint32_t rmdirCall(__SLICE_TYPE__ path) { return __RMDIR__(path); }
static uint32_t renameCall(__SLICE_TYPE__ source, __SLICE_TYPE__ target) { return __RENAME__(source, target); }
static uint32_t sizeCall(__SLICE_TYPE__ path) { return __SIZE__(path); }

static int runList(int argc, char **argv) {
  if (argc < 4) return 3;
  size_t capacity = (size_t)strtoull(argv[3], NULL, 10);
  uint8_t *buffer = capacity == 0 ? NULL : malloc(capacity);
  if (capacity != 0 && buffer == NULL) return 95;
  if (capacity != 0) memset(buffer, 0xa5, capacity);
  uint32_t result = listCall(viewOf(argv[2]), buffer, capacity);
  printf("%u ", result);
  if (capacity == 0) { putchar('-'); }
  for (size_t index = 0; index < capacity; ++index) printf("%02x", buffer[index]);
  putchar('\n');
  free(buffer);
  return 0;
}

int main(int argc, char **argv) {
  if (argc < 3) return 2;
  const char *verb = argv[1];
  if (strcmp(verb, "list") == 0) return runList(argc, argv);
  if (strcmp(verb, "mkdir") == 0) { printf("%u\n", mkdirCall(viewOf(argv[2]))); return 0; }
  if (strcmp(verb, "remove") == 0) { printf("%u\n", removeCall(viewOf(argv[2]))); return 0; }
  if (strcmp(verb, "rmdir") == 0) { printf("%u\n", rmdirCall(viewOf(argv[2]))); return 0; }
  if (strcmp(verb, "size") == 0) { printf("%u\n", sizeCall(viewOf(argv[2]))); return 0; }
  if (strcmp(verb, "rename") == 0 && argc >= 4) {
    printf("%u\n", renameCall(viewOf(argv[2]), viewOf(argv[3])));
    return 0;
  }
  return 100;
}
'''


def build_probe_harness(tool, directory, env, stdlib, runtime_dir, cc):
    source = directory / "probe.xts"
    source.write_text(PROGRAM)
    check_source(tool, source, env, directory, stdlib, runtime_dir, success=True)
    obj, header = build_object(tool, source, env, directory, stdlib, runtime_dir, cc)
    names = {
        "__LIST__": exported_name(header, "listProbe"),
        "__MKDIR__": exported_name(header, "mkdirProbe"),
        "__REMOVE__": exported_name(header, "removeProbe"),
        "__RMDIR__": exported_name(header, "rmdirProbe"),
        "__RENAME__": exported_name(header, "renameProbe"),
        "__SIZE__": exported_name(header, "sizeProbe"),
    }
    harness_source = HARNESS_TEMPLATE.replace(
        "__SLICE_TYPE__", "xts_api_slice_u8" if tool.uses_workspace_std else "xts_slice_u8"
    )
    for marker, name in names.items():
        harness_source = harness_source.replace(marker, name)
    harness_c = directory / "harness.c"
    harness_c.write_text(harness_source)
    harness = directory / "harness"
    result = run(
        [str(cc), "-std=c11", "-pedantic-errors", str(harness_c), str(obj), "-o", str(harness)],
        env,
        directory,
    )
    require_success(result, f"{tool.label} C harness")
    return harness


def invoke(harness, env, directory, *arguments):
    result = run([str(harness), *map(str, arguments)], env, directory)
    require_success(result, f"harness {arguments[0]}")
    return result.stdout.decode("ascii")


def one_number(harness, env, directory, *arguments):
    fields = invoke(harness, env, directory, *arguments).split()
    assert len(fields) == 1, fields
    return int(fields[0])


def list_result(harness, env, directory, path, capacity):
    fields = invoke(harness, env, directory, "list", path, capacity).split()
    assert len(fields) == 2, fields
    data = b"" if fields[1] == "-" else bytes.fromhex(fields[1])
    assert len(data) == capacity, (len(data), capacity)
    return int(fields[0]), data


def encode_list(count, written, truncated):
    return SUCCESS_BASE + count * 1000000 + written * 2 + int(truncated)


def encode_ok(size=0):
    return SUCCESS_BASE + size


def decode_list(value):
    assert value >= SUCCESS_BASE, value
    remaining = value - SUCCESS_BASE
    truncated = bool(remaining % 2)
    remaining //= 2
    return remaining // 500000, remaining % 500000, truncated


def verify_tool(tool, root, env, stdlib, runtime_dir, cc):
    directory = root / tool.label
    directory.mkdir()
    print(f"verifying {tool.label}: {tool.path}", flush=True)

    example = directory / "fs-example"
    build_executable(tool, ROOT / "examples/fs.xts", example, env, directory, stdlib, runtime_dir, cc)
    ran = run([str(example)], env, directory)
    require_success(ran, f"{tool.label} example")
    assert ran.stdout == b"fs-ok\n", ran.stdout
    assert not (directory / "fs-example-dir").exists()

    harness = build_probe_harness(tool, directory, env, stdlib, runtime_dir, cc)
    work = directory / "work"
    work.mkdir()

    empty = work / "empty"
    empty.mkdir()
    result, data = list_result(harness, env, directory, empty, 64)
    assert result == encode_list(0, 0, False), result
    assert data == b"\xa5" * 64, data

    solo = work / "solo"
    solo.mkdir()
    (solo / "abcde").write_text("x")
    result, data = list_result(harness, env, directory, solo, 5)
    assert result == encode_list(1, 5, False), result
    assert data == b"abcde", data

    trunc = work / "trunc"
    trunc.mkdir()
    (trunc / "longername.txt").write_text("x")
    result, data = list_result(harness, env, directory, trunc, 5)
    assert result == encode_list(0, 0, True), result
    assert data == b"\xa5" * 5, data
    result, data = list_result(harness, env, directory, trunc, 0)
    assert result == encode_list(0, 0, True), result
    assert data == b"", data

    listing = work / "listing"
    listing.mkdir()
    first = listing / "a.txt"
    second = listing / "b.txt"
    unicode = listing / "\u96ea.txt"
    first.write_text("first")
    second.write_text("second")
    unicode.write_text("unicode")
    expected = [b"a.txt", b"b.txt", "\u96ea.txt".encode()]
    result, data = list_result(harness, env, directory, listing, 64)
    count, written, truncated = decode_list(result)
    assert (count, written, truncated) == (3, sum(map(len, expected)) + 2, False), result
    names = data[:written].split(b"\x00")
    assert sorted(names) == sorted(expected), names
    assert b"." not in names and b".." not in names

    newline = work / "newline"
    newline.mkdir()
    (newline / "a\nb").write_text("newline")
    result, data = list_result(harness, env, directory, newline, 64)
    count, written, truncated = decode_list(result)
    assert (count, written, truncated) == (1, 3, False), result
    assert data[:written].split(b"\x00") == [b"a\nb"], data[:written]

    collision_a = work / "collision-a"
    collision_b = work / "collision-b"
    collision_a.mkdir()
    collision_b.mkdir()
    (collision_a / "x12").write_text("a")
    (collision_a / "y12\nz12").write_text("b")
    (collision_b / "x12\ny12").write_text("a")
    (collision_b / "z12").write_text("b")
    result_a, data_a = list_result(harness, env, directory, collision_a, 64)
    result_b, data_b = list_result(harness, env, directory, collision_b, 64)
    count_a, written_a, truncated_a = decode_list(result_a)
    count_b, written_b, truncated_b = decode_list(result_b)
    assert (count_a, written_a, truncated_a) == (2, 11, False), result_a
    assert (count_b, written_b, truncated_b) == (2, 11, False), result_b
    names_a = data_a[:written_a].split(b"\x00")
    names_b = data_b[:written_b].split(b"\x00")
    assert sorted(names_a) == [b"x12", b"y12\nz12"], names_a
    assert sorted(names_b) == [b"x12\ny12", b"z12"], names_b
    assert data_a[:written_a] != data_b[:written_b], (names_a, names_b)

    result, data = list_result(harness, env, directory, first, 64)
    assert result == NOT_DIRECTORY, result
    assert data == b"\xa5" * 64, data
    result, data = list_result(harness, env, directory, work / "absent", 64)
    assert result == NOT_FOUND, result
    if os.geteuid() != 0:
        blocked = work / "blocked"
        blocked.mkdir()
        blocked.chmod(0)
        try:
            result, data = list_result(harness, env, directory, blocked, 64)
            assert result == PERMISSION_DENIED, result
        finally:
            blocked.chmod(0o700)

    read_failure = dict(env)
    read_failure["XTS_FS_TEST_READDIR_FAIL_AFTER"] = "3"
    read_failure["XTS_FS_TEST_READDIR_ERROR"] = "5"  # EIO
    result, _ = list_result(harness, read_failure, directory, newline, 64)
    assert result == IO_FAILURE, result

    close_failure = dict(env)
    close_failure["XTS_FS_TEST_CLOSEDIR_ERROR"] = "5"  # EIO
    result, _ = list_result(harness, close_failure, directory, newline, 64)
    assert result == CLOSE_FAILURE, result

    assert one_number(harness, env, directory, "mkdir", work / "alpha") == encode_ok()
    assert (work / "alpha").is_dir()
    assert one_number(harness, env, directory, "mkdir", work / "alpha") == ALREADY_EXISTS
    assert one_number(harness, env, directory, "mkdir", work / "missing/child") == NOT_FOUND

    assert one_number(harness, env, directory, "remove", first) == encode_ok()
    assert not first.exists()
    assert one_number(harness, env, directory, "remove", first) == NOT_FOUND
    assert one_number(harness, env, directory, "remove", listing) == NOT_DIRECTORY
    assert listing.is_dir()
    assert one_number(harness, env, directory, "remove", f"{listing}/") == NOT_DIRECTORY
    assert one_number(harness, env, directory, "remove", "/") == NOT_DIRECTORY
    assert listing.is_dir()

    fifo = work / "special.fifo"
    os.mkfifo(fifo)
    assert one_number(harness, env, directory, "remove", fifo) == NOT_DIRECTORY
    assert stat.S_ISFIFO(os.lstat(fifo).st_mode)

    link_target = work / "link-target.txt"
    link_target.write_text("target")
    link = work / "link.txt"
    link.symlink_to(link_target)
    assert one_number(harness, env, directory, "remove", link) == encode_ok()
    assert not link.exists() and link_target.read_text() == "target"

    race = work / "remove-race"
    race_a = race / "a"
    race_b = race / "b"
    race_a.mkdir(parents=True)
    race_b.mkdir()
    (race_a / "victim").write_text("a")
    (race_b / "victim").write_text("b")
    parent_link = race / "parent"
    parent_link.symlink_to(race_a)
    marker = race / "unlinkat.marker"
    release = race / "unlinkat.release"
    race_env = dict(env)
    race_env["XTS_FS_TEST_UNLINK_BASENAME"] = "victim"
    race_env["XTS_FS_TEST_UNLINK_MARKER"] = str(marker)
    race_env["XTS_FS_TEST_UNLINK_RELEASE"] = str(release)
    process = subprocess.Popen(
        [str(harness), "remove", str(parent_link / "victim")],
        cwd=directory,
        env=race_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 10
        while not marker.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.01)
        assert marker.exists(), (
            f"{tool.label} remove did not reach unlinkat",
            process.poll(),
            process.stdout.read() if process.poll() is not None else "",
            process.stderr.read() if process.poll() is not None else "",
        )
        parent_link.unlink()
        parent_link.symlink_to(race_b)
        release.write_text("continue")
        stdout, stderr = process.communicate(timeout=15)
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
    assert process.returncode == 0, (process.returncode, stdout, stderr)
    assert stderr == "", stderr
    assert stdout.strip() == str(encode_ok()), stdout
    assert not (race_a / "victim").exists()
    assert (race_b / "victim").read_text() == "b"

    assert one_number(harness, env, directory, "rmdir", empty) == encode_ok()
    assert not empty.exists()
    assert one_number(harness, env, directory, "rmdir", work) == NOT_EMPTY
    assert one_number(harness, env, directory, "rmdir", link_target) == NOT_DIRECTORY

    replacement = work / "replacement.txt"
    replacement.write_text("old")
    assert one_number(harness, env, directory, "rename", second, replacement) == encode_ok()
    assert not second.exists() and replacement.read_text() == "second"
    assert one_number(harness, env, directory, "rename", second, work / "x.txt") == NOT_FOUND
    assert one_number(harness, env, directory, "rename", replacement, replacement) == encode_ok()

    cross_source = work / "cross-device-source"
    cross_source.write_text("cross")
    device_directory = Path("/dev")
    if device_directory.is_dir() and os.stat(device_directory).st_dev != os.stat(work).st_dev:
        cross_target = device_directory / f".xts-cross-device-{os.getpid()}-{tool.label}"
        assert not cross_target.exists()
        assert one_number(
            harness, env, directory, "rename", cross_source, cross_target
        ) == CROSS_DEVICE
        assert cross_source.read_text() == "cross"
        assert not cross_target.exists()
    else:
        print(f"{tool.label}: EXDEV probe skipped; no safe cross-device mount", flush=True)

    exact = work / "exact"
    exact.mkdir()
    long_name = "n" * 255
    (exact / long_name).write_text("x")
    result, data = list_result(harness, env, directory, exact, 255)
    assert result == encode_list(1, 255, False), result
    assert data == long_name.encode(), len(data)
    (exact / ("m" * 255)).write_text("y")
    result, data = list_result(harness, env, directory, exact, 255)
    assert result == encode_list(1, 255, True), result
    assert data in (long_name.encode(), b"m" * 255), len(data)

    assert one_number(harness, env, directory, "size", replacement) == encode_ok(len("second"))
    assert one_number(harness, env, directory, "size", work / "absent") == NOT_FOUND

    assert one_number(harness, env, directory, "mkdir", "") == INVALID_PATH
    assert one_number(harness, env, directory, "remove", "") == INVALID_PATH
    assert one_number(harness, env, directory, "rmdir", "") == INVALID_PATH
    long_path = "p" * 1024
    assert one_number(harness, env, directory, "mkdir", long_path) == PATH_TOO_LONG
    assert one_number(harness, env, directory, "remove", long_path) == PATH_TOO_LONG

    loop = work / "loop"
    for index in range(300):
        assert one_number(harness, env, directory, "mkdir", loop) == encode_ok(), index
        result, _ = list_result(harness, env, directory, loop, 32)
        assert result == encode_list(0, 0, False), (index, result)
        assert one_number(harness, env, directory, "rmdir", loop) == encode_ok(), index

    print(
        f"verified {tool.label}: reversible listing, mutation, injected failures, "
        "parent retargeting, EXDEV and resource loops",
        flush=True,
    )


def reference_supports_fs(reference, directory, env):
    directory.mkdir()
    probe = directory / "reference-fs-probe.xts"
    probe.write_text(PROGRAM)
    result = run([str(reference), str(probe), "--check", "--json"], env, directory)
    assert result.stderr == b"", result.stderr
    report = json.loads(result.stdout)
    assert report["version"] == 1, report
    if report["success"]:
        assert result.returncode == 0, result
        return True, ""
    assert result.returncode != 0, result
    messages = "; ".join(item["message"] for item in report["diagnostics"])
    names = ("DirEntryListResult", "FsResult", "listDirectory", "makeDirectory",
             "removeFile", "removeDirectory", "renamePath")
    if "unknown package `fs`" in messages or any(name in messages for name in names):
        return False, messages
    raise AssertionError(("reference probe failed for an unrelated reason", report))


def main():
    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise SystemExit("verify_fs.py currently accepts the directory API only on macOS arm64")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bundle", type=Path, default=DEFAULT_BUNDLE,
        help=f"verified self-host bundle (default: {DEFAULT_BUNDLE.relative_to(ROOT)})",
    )
    parser.add_argument(
        "--reference", type=Path, default=DEFAULT_REFERENCE,
        help=f"Rust reference compiler (default: {DEFAULT_REFERENCE.relative_to(ROOT)})",
    )
    parser.add_argument(
        "--stdlib", type=Path,
        help="standard library override (default: bundle sources/stdlib/std.xts)",
    )
    parser.add_argument(
        "--runtime-dir", type=Path,
        help="runtime override (default: bundle sources/src)",
    )
    parser.add_argument(
        "--allow-unsupported-reference", action="store_true",
        help="permit an older reference without the fs API",
    )
    args = parser.parse_args()

    bundle = args.bundle.resolve()
    stage2, stage3 = bundle_compilers(bundle)
    tools = [
        Compiler("stage2", stage2, True),
        Compiler("stage3", stage3, True),
    ]
    cc_name = os.environ.get("XTSC_CC", "clang")
    cc = shutil.which(cc_name)
    if cc is None:
        parser.error(f"cannot locate C compiler {cc_name!r}")
    cc = Path(cc).resolve()
    sources = bundle / "sources"
    stdlib = (args.stdlib or sources / "stdlib/std.xts").resolve()
    runtime_dir = (args.runtime_dir or sources / "src").resolve()
    assert stdlib.is_file() and runtime_dir.is_dir()

    env = dict(os.environ)
    env.pop("XTSC_CACHE_DIR", None)
    for name in (
        "XTS_FS_TEST_UNLINK_BASENAME",
        "XTS_FS_TEST_UNLINK_MARKER",
        "XTS_FS_TEST_UNLINK_RELEASE",
        "XTS_FS_TEST_READDIR_FAIL_AFTER",
        "XTS_FS_TEST_READDIR_ERROR",
        "XTS_FS_TEST_CLOSEDIR_ERROR",
    ):
        env.pop(name, None)
    env["LC_ALL"] = "C"
    with tempfile.TemporaryDirectory(prefix="xts-fs-verify-") as temporary:
        directory = Path(temporary).resolve()
        env["TMPDIR"] = str(directory)
        reference = args.reference.resolve()
        if not reference.is_file():
            raise SystemExit(f"reference compiler is missing: {reference}")
        supported, reason = reference_supports_fs(reference, directory / "reference-probe", env)
        if supported:
            tools.append(Compiler("reference", reference, False))
        elif args.allow_unsupported_reference:
            print(f"reference lacks the directory API; skipped: {reason}", flush=True)
        else:
            raise SystemExit(
                "reference compiler lacks the directory API; rebuild it with the current fs module or "
                "pass --allow-unsupported-reference: " + reason
            )
        for tool in tools:
            verify_tool(tool, directory, env, stdlib, runtime_dir, cc)
    print("Verified directory and filesystem mutation APIs for " + ", ".join(tool.label for tool in tools))


if __name__ == "__main__":
    main()
