#!/usr/bin/env python3
"""Compile and run the system file I/O API on XTS stages and the Rust reference."""

import argparse
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from textwrap import dedent

from bootstrap import ROOT
from self_host import bundle_compilers


if not __debug__:
    raise SystemExit("verify_io.py requires assertions; do not run Python with -O")

DEFAULT_BUNDLE = ROOT / "target/self-host/work-3-v56-fs-candidate"
DEFAULT_REFERENCE = ROOT / "target/release/xtsc"
SUCCESS_BASE = 0x10000000
INVALID_PATH = 1
NOT_FOUND = 2
PERMISSION_DENIED = 3
NOT_REGULAR = 4
PATH_TOO_LONG = 5
IO_FAILURE = 7
PUBLISH_CONFLICT = 12

PROGRAM = dedent(
    '''
    import * as fs from "fs";
    import { FileReadResult, FileSizeResult, FileWriteResult } from "fs";

    export fn readProbe(path: Slice<u8>, destination: MutSlice<u8>): u32 {
      const result: FileReadResult = fs.readFileInto(path, destination);
      if (result.ok) {
        let value = 268435456 + (result.bytesRead as u32) * 2;
        if (result.truncated) { value = value + 1; }
        return value;
      }
      return result.code as u32;
    }

    export fn writeProbe(path: Slice<u8>, data: Slice<u8>): u32 {
      const result: FileWriteResult = fs.writeFile(path, data);
      if (result.ok) { return 268435456 + (result.bytesWritten as u32); }
      return result.code as u32;
    }

    export fn sizeProbe(path: Slice<u8>): u32 {
      const result: FileSizeResult = fs.fileSize(path);
      if (result.ok) { return 268435456 + (result.size as u32); }
      return result.code as u32;
    }
    '''
).strip() + "\n"

IMMUTABLE_SOURCE = dedent(
    '''
    import * as std from "std";
    import { FileWriteResult } from "fs";

    fn mutate(data: Slice<u8>) {
      data[0] = 1;
    }

    fn main(): i32 {
      return 0;
    }
    '''
).strip() + "\n"

PREFIX_WRITE = '''import * as fs from "fs";

fn main(): i32 {
  const path: Array<u8, 10> = [112, 114, 101, 102, 105, 120, 46, 98, 105, 110];
  const emptyPath: Array<u8, 9> = [101, 109, 112, 116, 121, 46, 116, 109, 112];
  const data: Array<u8, 5> = [65, 0, 255, 66, 67];
  const written = fs.writeFile(path, data, 3);
  if (!written.ok || written.bytesWritten != 3) { return 1; }
  const invalid = fs.writeFile(path, data, 6);
  if (invalid.ok || invalid.code != 1) { return 2; }
  const empty = fs.writeFile(emptyPath, data, 0);
  if (!empty.ok || empty.bytesWritten != 0) { return 3; }
  unsafe(() => {
    let readback: Array<u8, 4> = [255, 255, 255, 255];
    const read = fs.readFileInto(path, addressOf(readback[0]), readback.length);
    if (!read.ok || read.bytesRead != 3 || read.truncated) { return 4; }
    if (readback[0] != 65 || readback[1] != 0 || readback[2] != 255 || readback[3] != 255) { return 5; }
    const short = fs.readFileInto(path, addressOf(readback[0]), 2);
    if (!short.ok || short.bytesRead != 2 || !short.truncated) { return 6; }
    const invalidOutput = fs.readFileInto(path, nullPtr(), 1);
    if (invalidOutput.ok || invalidOutput.code != 1) { return 7; }
    const noSpace = fs.readFileInto(path, nullPtr(), 0);
    if (!noSpace.ok || noSpace.bytesRead != 0 || !noSpace.truncated) { return 8; }
    return 0;
  });
}
'''

HARNESS_TEMPLATE = r'''
#include "probe.h"
#include <signal.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/time.h>

static volatile sig_atomic_t interrupts;

static void onAlarm(int signalNumber) {
  (void)signalNumber;
  interrupts++;
}

static uint32_t readCall(const uint8_t *path, size_t pathLength, uint8_t *data, size_t length) {
  __SLICE_TYPE__ pathView = {path, pathLength};
  __MUTSLICE_TYPE__ destination = {data, length};
  return __READ__(pathView, destination);
}

static uint32_t writeCall(const uint8_t *path, size_t pathLength,
                          const uint8_t *data, size_t length) {
  __SLICE_TYPE__ pathView = {path, pathLength};
  __SLICE_TYPE__ dataView = {data, length};
  return __WRITE__(pathView, dataView);
}

static uint32_t sizeCall(const uint8_t *path, size_t pathLength) {
  __SLICE_TYPE__ pathView = {path, pathLength};
  return __SIZE__(pathView);
}

static uint8_t *readFile(const char *path, size_t *length) {
  FILE *file = fopen(path, "rb");
  if (file == NULL) { perror("source fopen"); exit(90); }
  if (fseek(file, 0, SEEK_END) != 0) exit(91);
  long size = ftell(file);
  if (size < 0 || fseek(file, 0, SEEK_SET) != 0) exit(91);
  *length = (size_t)size;
  uint8_t *data = *length == 0 ? NULL : malloc(*length);
  if (*length != 0 && data == NULL) exit(92);
  if (*length != 0 && fread(data, 1, *length, file) != *length) exit(93);
  if (fclose(file) != 0) exit(94);
  return data;
}

static void printBytes(const uint8_t *data, size_t length) {
  if (length == 0) {
    putchar('-');
    return;
  }
  for (size_t index = 0; index < length; ++index) printf("%02x", data[index]);
}

static uint64_t hashBytes(const uint8_t *data, size_t length) {
  uint64_t value = UINT64_C(1469598103934665603);
  for (size_t index = 0; index < length; ++index) {
    value ^= data[index];
    value *= UINT64_C(1099511628211);
  }
  return value;
}

static int armTimer(void) {
  struct sigaction action = {0};
  action.sa_handler = onAlarm;
  sigemptyset(&action.sa_mask);
  action.sa_flags = 0;
  if (sigaction(SIGALRM, &action, NULL) != 0) return 1;
  struct itimerval timer = {0};
  timer.it_value.tv_usec = 1000;
  timer.it_interval.tv_usec = 1000;
  return setitimer(ITIMER_REAL, &timer, NULL);
}

static void disarmTimer(void) {
  struct itimerval timer = {0};
  (void)setitimer(ITIMER_REAL, &timer, NULL);
}

int main(int argc, char **argv) {
  if (argc < 2) return 2;
  if (strcmp(argv[1], "layout") == 0) {
    printf("%zu %zu %zu %zu %zu %zu\n",
           sizeof(struct stat),
           offsetof(struct stat, st_dev),
           offsetof(struct stat, st_mode),
           offsetof(struct stat, st_uid),
           offsetof(struct stat, st_ino),
           offsetof(struct stat, st_size));
    return 0;
  }
  if (argc < 3) return 2;
  const uint8_t *path = (const uint8_t *)argv[2];
  size_t pathLength = strlen(argv[2]);

  if (strcmp(argv[1], "size") == 0) {
    printf("%u\n", sizeCall(path, pathLength));
    return 0;
  }
  if (strcmp(argv[1], "read") == 0 && argc >= 4) {
    size_t length = (size_t)strtoull(argv[3], NULL, 10);
    uint8_t *data = length == 0 ? NULL : malloc(length);
    if (length != 0 && data == NULL) return 95;
    memset(data, 0xa5, length);
    uint32_t result = readCall(path, pathLength, data, length);
    printf("%u ", result);
    printBytes(data, length);
    putchar('\n');
    free(data);
    return 0;
  }
  if (strcmp(argv[1], "read-hash") == 0 && argc >= 4) {
    size_t length = (size_t)strtoull(argv[3], NULL, 10);
    uint8_t *data = length == 0 ? NULL : malloc(length);
    if (length != 0 && data == NULL) return 95;
    memset(data, 0xa5, length);
    uint32_t result = readCall(path, pathLength, data, length);
    printf("%u %016llx\n", result, (unsigned long long)hashBytes(data, length));
    free(data);
    return 0;
  }
  if (strcmp(argv[1], "write") == 0 && argc >= 4) {
    size_t length = 0;
    uint8_t *data = readFile(argv[3], &length);
    uint32_t result = writeCall(path, pathLength, data, length);
    free(data);
    printf("%u\n", result);
    return 0;
  }
  if (strcmp(argv[1], "empty-path") == 0) {
    printf("%u\n", readCall(NULL, 0, NULL, 0));
    return 0;
  }
  if (strcmp(argv[1], "nul-path") == 0) {
    uint8_t *invalid = malloc(pathLength + 1);
    if (invalid == NULL) return 96;
    memcpy(invalid, path, pathLength);
    invalid[pathLength] = 0;
    printf("%u\n", sizeCall(invalid, pathLength + 1));
    free(invalid);
    return 0;
  }
  if (strcmp(argv[1], "long-path") == 0) {
    uint8_t *invalid = malloc(1024);
    if (invalid == NULL) return 96;
    memset(invalid, 'a', 1024);
    printf("%u\n", sizeCall(invalid, 1024));
    free(invalid);
    return 0;
  }
  if (strcmp(argv[1], "write-limited") == 0 && argc >= 5) {
    size_t length = 0;
    uint8_t *data = readFile(argv[3], &length);
    rlim_t limit = (rlim_t)strtoull(argv[4], NULL, 10);
    struct rlimit current = {limit, limit};
    signal(SIGXFSZ, SIG_IGN);
    if (setrlimit(RLIMIT_FSIZE, &current) != 0) {
      perror("setrlimit");
      free(data);
      return 97;
    }
    uint32_t result = writeCall(path, pathLength, data, length);
    free(data);
    printf("%u\n", result);
    return 0;
  }
  if (strcmp(argv[1], "write-fd-limit") == 0 && argc >= 5) {
    size_t length = 0;
    uint8_t *data = readFile(argv[3], &length);
    rlim_t limit = (rlim_t)strtoull(argv[4], NULL, 10);
    struct rlimit current = {limit, limit};
    if (setrlimit(RLIMIT_NOFILE, &current) != 0) {
      perror("setrlimit");
      free(data);
      return 97;
    }
    uint32_t result = writeCall(path, pathLength, data, length);
    free(data);
    printf("%u\n", result);
    return 0;
  }
  if (strcmp(argv[1], "repeat") == 0 && argc >= 6) {
    size_t count = (size_t)strtoull(argv[3], NULL, 10);
    int mode = atoi(argv[4]);
    uint32_t expected = (uint32_t)strtoull(argv[5], NULL, 10);
    uint8_t byte = 1;
    for (size_t index = 0; index < count; ++index) {
      uint32_t result = 0;
      if (mode == 0) result = sizeCall(path, pathLength);
      else if (mode == 1) result = readCall(path, pathLength, &byte, 1);
      else result = writeCall(path, pathLength, &byte, 1);
      if (result != expected) {
        fprintf(stderr, "repeat %zu returned %u, expected %u\n", index, result, expected);
        return 98;
      }
    }
    printf("ok %zu\n", count);
    return 0;
  }
  if (strcmp(argv[1], "signal-write") == 0 && argc >= 4) {
    size_t length = 0;
    uint8_t *data = readFile(argv[3], &length);
    if (armTimer() != 0) {
      free(data);
      return 99;
    }
    uint32_t result = writeCall(path, pathLength, data, length);
    disarmTimer();
    free(data);
    printf("%u %d\n", result, (int)interrupts);
    return 0;
  }
  if (strcmp(argv[1], "signal-read") == 0 && argc >= 4) {
    size_t length = (size_t)strtoull(argv[3], NULL, 10);
    uint8_t *data = length == 0 ? NULL : malloc(length);
    if (length != 0 && data == NULL) return 95;
    if (armTimer() != 0) {
      free(data);
      return 99;
    }
    uint32_t result = readCall(path, pathLength, data, length);
    disarmTimer();
    printf("%u %d %016llx\n", result, (int)interrupts,
           (unsigned long long)hashBytes(data, length));
    free(data);
    return 0;
  }
  return 100;
}
'''


class Compiler:
    def __init__(self, label, path, uses_workspace_std):
        self.label = label
        self.path = path
        self.uses_workspace_std = uses_workspace_std


def run(command, env, cwd, timeout=120):
    return subprocess.run(
        command,
        cwd=cwd,
        env=env,
        capture_output=True,
        timeout=timeout,
    )


def require_success(result, label):
    assert result.returncode == 0, (label, result.returncode, result.stdout, result.stderr)
    assert result.stderr == b"", (label, result.stderr)


def compiler_prefix(tool, stdlib, runtime_dir):
    command = [str(tool.path)]
    if tool.uses_workspace_std:
        command.extend(["--std", str(stdlib), "--runtime-dir", str(runtime_dir)])
    return command


def check_source(tool, source, env, directory, stdlib, runtime_dir, success=True):
    result = run(
        [*compiler_prefix(tool, stdlib, runtime_dir), str(source), "--check", "--json"],
        env,
        directory,
    )
    report = json.loads(result.stdout)
    assert report["version"] == 1 and report["success"] is success, report
    assert result.stderr == b"", result.stderr
    if success:
        assert report["diagnostics"] == [], report
        assert result.returncode == 0, result
    else:
        assert result.returncode != 0 and report["diagnostics"], report
    return report


def build_object(tool, source, env, directory, stdlib, runtime_dir, cc):
    obj = source.with_suffix(".o")
    result = run(
        [
            *compiler_prefix(tool, stdlib, runtime_dir),
            str(source),
            "-c",
            "--release",
            "--cc",
            str(cc),
            "--no-cache",
            "-o",
            str(obj),
        ],
        env,
        directory,
    )
    require_success(result, f"{tool.label} object")
    header = obj.with_suffix(".h")
    assert obj.is_file() and header.is_file(), (obj, header)
    return obj, header


def build_executable(tool, source, output, env, directory, stdlib, runtime_dir, cc):
    result = run(
        [
            *compiler_prefix(tool, stdlib, runtime_dir),
            str(source),
            "--release",
            "--cc",
            str(cc),
            "--no-cache",
            "-o",
            str(output),
        ],
        env,
        directory,
    )
    require_success(result, f"{tool.label} executable")


def exported_name(header, name):
    match = re.search(
        rf"uint32_t\s+(xts_[A-Za-z0-9_]+_{re.escape(name)}_[0-9a-f]+)\s*\(",
        header.read_text(),
    )
    assert match is not None, (name, header.read_text())
    return match.group(1)


def build_harness(tool, directory, env, stdlib, runtime_dir, cc):
    source = directory / "probe.xts"
    source.write_text(PROGRAM)
    check_source(tool, source, env, directory, stdlib, runtime_dir, success=True)
    obj, header = build_object(tool, source, env, directory, stdlib, runtime_dir, cc)
    names = {
        "__READ__": exported_name(header, "readProbe"),
        "__WRITE__": exported_name(header, "writeProbe"),
        "__SIZE__": exported_name(header, "sizeProbe"),
    }
    harness_source = HARNESS_TEMPLATE
    public_types = header.read_text()
    api_types = "} xts_api_slice_u8;" in public_types
    slice_type = "xts_api_slice_u8" if api_types else "xts_slice_u8"
    mutslice_type = "xts_api_mut_slice_u8" if api_types else "xts_mutslice_u8"
    harness_source = harness_source.replace(
        "__SLICE_TYPE__",
        slice_type,
    )
    harness_source = harness_source.replace(
        "__MUTSLICE_TYPE__",
        mutslice_type,
    )
    for marker, name in names.items():
        harness_source = harness_source.replace(marker, name)
    harness_c = directory / "harness.c"
    harness_c.write_text(harness_source)
    harness = directory / "harness"
    result = run(
        [str(cc), "-std=c11", "-pedantic-errors", str(harness_c), str(obj), "-lm", "-o", str(harness)],
        env,
        directory,
    )
    require_success(result, f"{tool.label} C harness")
    return harness


def harness_args(harness, *arguments):
    return [os.fsencode(str(harness)), *(os.fsencode(str(argument)) for argument in arguments)]


def invoke(harness, env, directory, *arguments):
    result = run(harness_args(harness, *arguments), env, directory)
    require_success(result, f"harness {arguments[0]}")
    return result.stdout


def one_number(harness, env, directory, *arguments):
    output = invoke(harness, env, directory, *arguments)
    fields = output.decode("ascii").split()
    assert len(fields) == 1, output
    return int(fields[0])


def read_result(harness, env, directory, path, capacity):
    output = invoke(harness, env, directory, "read", path, capacity)
    fields = output.decode("ascii").split()
    assert len(fields) == 2, output
    data = b"" if fields[1] == "-" else bytes.fromhex(fields[1])
    assert len(data) == capacity, (len(data), capacity)
    return int(fields[0]), data


def encode_read(count, truncated):
    return SUCCESS_BASE + count * 2 + int(truncated)


def encode_success(count):
    return SUCCESS_BASE + count


STAGE_PREFIX = ".xts-io."
PUBLICATION_PREFIX = "publish."


def assert_no_temporary_files(directory):
    found = []
    for root, directories, files in os.walk(directory):
        for name in (*directories, *files):
            if name.startswith(STAGE_PREFIX) or name.startswith(PUBLICATION_PREFIX):
                found.append(Path(root) / name)
    assert not found, found


def build_fstat_failure_library(cc, directory, env):
    source = directory / "fail-publish-fstat.c"
    source.write_text(r'''
#define _DARWIN_C_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

typedef int (*fstat_fn)(int, struct stat *);
typedef int (*fstatat_fn)(int, const char *, struct stat *, int);
static fstat_fn real_fstat;
static fstatat_fn real_fstatat;
static int publish_triggered;
static int stage_triggered;

static int publishFstatFailure(int descriptor, struct stat *metadata) {
  if (real_fstat == 0) real_fstat = fstat;
  if (!publish_triggered && getenv("XTSC_IO_TEST_FSTAT_PUBLISH") != NULL) {
    char path[PATH_MAX];
    if (fcntl(descriptor, F_GETPATH, path) == 0 && strstr(path, "/publish.") != NULL) {
      publish_triggered = 1;
      errno = EIO;
      return -1;
    }
  }
  return real_fstat(descriptor, metadata);
}

static int stageFstatatFailure(int directory, const char *path, struct stat *metadata, int flags) {
  if (real_fstatat == 0) real_fstatat = fstatat;
  if (!stage_triggered && getenv("XTSC_IO_TEST_FSTATAT_STAGE") != NULL
      && path != 0 && strncmp(path, ".xts-io.", 8) == 0) {
    stage_triggered = 1;
    errno = EIO;
    return -1;
  }
  return real_fstatat(directory, path, metadata, flags);
}

#define DYLD_INTERPOSE(replacement, replacee) \
  __attribute__((used)) static struct { \
    const void *replacement; \
    const void *replacee; \
  } _interpose_##replacee __attribute__((section("__DATA,__interpose"))) = { \
    (const void *)(unsigned long)&replacement, \
    (const void *)(unsigned long)&replacee, \
  };

DYLD_INTERPOSE(publishFstatFailure, fstat)
DYLD_INTERPOSE(stageFstatatFailure, fstatat)
''')
    library = directory / "fail-publish-fstat.dylib"
    result = run(
        [str(cc), "-dynamiclib", str(source), "-o", str(library)],
        env,
        directory,
    )
    require_success(result, "publish fstat failure interposer")
    return library


def wait_for_publication_file(parent, process, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            stdout, stderr = process.communicate()
            raise AssertionError(
                ("writer completed before its publication file appeared", process.returncode, stdout, stderr)
            )
        try:
            stage_entries = list(os.scandir(parent))
        except FileNotFoundError:
            stage_entries = []
        for stage_entry in stage_entries:
            if not stage_entry.name.startswith(STAGE_PREFIX):
                continue
            try:
                if not stage_entry.is_dir(follow_symlinks=False):
                    continue
                publication_entries = list(os.scandir(stage_entry.path))
            except FileNotFoundError:
                continue
            for publication_entry in publication_entries:
                if publication_entry.name.startswith(PUBLICATION_PREFIX):
                    return Path(stage_entry.path), Path(publication_entry.path)
        time.sleep(0.0005)
    raise AssertionError("writer did not create a publication file before the deadline")


def stop_process(process):
    os.kill(process.pid, signal.SIGSTOP)
    waited, status = os.waitpid(process.pid, os.WUNTRACED)
    assert waited == process.pid and os.WIFSTOPPED(status), (waited, status)


def start_paused_write(harness, env, directory, target, source, watch_directory):
    process = subprocess.Popen(
        harness_args(harness, "write", target, source),
        cwd=directory,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    stage, publication = wait_for_publication_file(watch_directory, process)
    stop_process(process)
    assert stat.S_IMODE(stage.stat().st_mode) == 0o700
    return process, stage, publication


def resume_writer(process):
    os.kill(process.pid, signal.SIGCONT)
    return process.communicate(timeout=120)


def verify_tool(tool, root, env, stdlib, baseline_stdlib, runtime_dir, cc):
    directory = root / tool.label
    directory.mkdir()
    print(f"verifying {tool.label}: {tool.path}", flush=True)

    example = directory / "io-example"
    build_executable(tool, ROOT / "examples/io.xts", example, env, directory, stdlib, runtime_dir, cc)
    executed = run([str(example)], env, directory)
    require_success(executed, f"{tool.label} example")
    assert executed.stdout == b"written=6 size=6\n", executed.stdout
    example_file = directory / "io-example.tmp"
    assert example_file.read_bytes() == b"\x00\x01\x7f\x80\xff\n"
    example_file.unlink()

    fs_source = stdlib.with_name("fs.xts")
    if tool.uses_workspace_std and "data: Slice<u8>, length: usize): FileWriteResult" in fs_source.read_text():
        source = directory / "prefix-write.xts"
        source.write_text(PREFIX_WRITE)
        binary = directory / "prefix-write"
        build_executable(tool, source, binary, env, directory, stdlib, runtime_dir, cc)
        executed = run([str(binary)], env, directory)
        require_success(executed, f"{tool.label} bounded write")
        assert (directory / "prefix.bin").read_bytes() == b"A\x00\xff"
        assert (directory / "empty.tmp").read_bytes() == b""

    bad = directory / "immutable.xts"
    bad.write_text(IMMUTABLE_SOURCE)
    report = check_source(tool, bad, env, directory, stdlib, runtime_dir, success=False)
    assert any(
        item.get("code") == "invalid_assignment"
        or "cannot write through a read-only" in item.get("message", "")
        for item in report["diagnostics"]
    ), report

    harness = build_harness(tool, directory, env, stdlib, runtime_dir, cc)
    assert invoke(harness, env, directory, "layout") == b"144 0 4 16 8 96\n"

    sources = directory / "sources"
    sources.mkdir()
    empty_source = sources / "empty.bin"
    empty_source.write_bytes(b"")
    empty_target = directory / "empty.bin"
    assert one_number(harness, env, directory, "write", empty_target, empty_source) == encode_success(0)
    assert empty_target.read_bytes() == b""
    assert one_number(harness, env, directory, "size", empty_target) == encode_success(0)
    assert read_result(harness, env, directory, empty_target, 8) == (encode_success(0), b"\xa5" * 8)

    exact = b"exact\x00bytes\xff"
    exact_source = sources / "exact.bin"
    exact_source.write_bytes(exact)
    exact_target = directory / "exact.bin"
    previous_umask = os.umask(0)
    try:
        assert one_number(harness, env, directory, "write", exact_target, exact_source) == encode_success(len(exact))
    finally:
        os.umask(previous_umask)
    assert exact_target.read_bytes() == exact
    assert exact_target.stat().st_mode & 0o777 == 0o600
    assert one_number(harness, env, directory, "size", exact_target) == encode_success(len(exact))
    assert read_result(harness, env, directory, exact_target, len(exact)) == (
        encode_read(len(exact), False), exact
    )
    assert read_result(harness, env, directory, exact_target, len(exact) + 5) == (
        encode_read(len(exact), False), exact + b"\xa5" * 5
    )
    assert read_result(harness, env, directory, exact_target, 3) == (
        encode_read(3, True), exact[:3]
    )
    assert read_result(harness, env, directory, exact_target, 0) == (
        encode_read(0, True), b""
    )

    nested = directory / "nested"
    nested.mkdir()
    for relative in ("nested/plain.bin", "nested/.hidden", "nested//double-slash.bin"):
        relative_target = directory / relative
        assert one_number(
            harness, env, directory, "write", relative, exact_source
        ) == encode_success(len(exact))
        assert relative_target.read_bytes() == exact
    assert one_number(
        harness, env, directory, "write", "nested/", exact_source
    ) == NOT_REGULAR

    large = bytes((index * 37 + 11) % 256 for index in range(9001))
    large_source = sources / "large.bin"
    large_source.write_bytes(large)
    large_target = directory / "large.bin"
    assert one_number(harness, env, directory, "write", large_target, large_source) == encode_success(len(large))
    assert one_number(harness, env, directory, "size", large_target) == encode_success(len(large))
    assert read_result(harness, env, directory, large_target, len(large)) == (
        encode_read(len(large), False), large
    )

    spaced_target = directory / "path with spaces.bin"
    assert one_number(harness, env, directory, "write", spaced_target, exact_source) == encode_success(len(exact))
    assert one_number(harness, env, directory, "size", spaced_target) == encode_success(len(exact))
    assert read_result(harness, env, directory, spaced_target, len(exact)) == (
        encode_read(len(exact), False), exact
    )

    unicode_target = directory / "é雪 io.bin"
    assert one_number(harness, env, directory, "write", unicode_target, exact_source) == encode_success(len(exact))
    assert one_number(harness, env, directory, "size", unicode_target) == encode_success(len(exact))
    assert read_result(harness, env, directory, unicode_target, len(exact)) == (
        encode_read(len(exact), False), exact
    )

    missing = directory / "missing.bin"
    assert read_result(harness, env, directory, missing, 8) == (NOT_FOUND, b"\xa5" * 8)
    assert one_number(harness, env, directory, "size", missing) == NOT_FOUND
    # A 1,011-byte parent leaves exactly 11 bytes for the final component. This
    # distinguishes the current private-staging-name implementation from the old
    # parent-prefix-plus-14-byte-suffix limit, which would reject this valid path.
    deep_parts = ["d" * 200, "d" * 200, "d" * 200, "d" * 200, "d" * 207]
    deep_prefix = "/".join(deep_parts)
    assert len(deep_prefix) == 1011, len(deep_prefix)
    deep_name_length = 1023 - len(deep_prefix) - 1
    assert deep_name_length == 11, deep_name_length
    assert deep_name_length <= 255, deep_name_length
    deep_name = "f" * (deep_name_length - 1) + "x"
    deep_target = deep_prefix + "/" + deep_name
    assert len(deep_target) == 1023, len(deep_target)
    too_long_name = "h" * (1024 - len(deep_prefix) - 1)
    too_long_target = deep_prefix + "/" + too_long_name
    assert len(too_long_target) == 1024, len(too_long_target)
    oversized_component = "/".join(deep_parts[:2]) + "/" + "k" * 256
    assert len(oversized_component) < 1024
    previous_directory = Path.cwd()
    os.chdir(directory)
    try:
        os.makedirs(deep_prefix)
        assert one_number(
            harness, env, directory, "write", deep_target, exact_source
        ) == encode_success(len(exact))
        assert one_number(
            harness, env, directory, "write", too_long_target, exact_source
        ) == PATH_TOO_LONG
        assert one_number(
            harness, env, directory, "write", oversized_component, exact_source
        ) == PATH_TOO_LONG
    finally:
        os.chdir(directory)
        if os.path.exists(deep_target):
            os.unlink(deep_target)
        if os.path.isdir(deep_prefix):
            os.removedirs(deep_prefix)
        os.chdir(previous_directory)

    fifo = directory / "blocked.fifo"
    os.mkfifo(fifo)
    try:
        try:
            sized = run(harness_args(harness, "size", fifo), env, directory, timeout=15)
            read = run(harness_args(harness, "read", fifo, 8), env, directory, timeout=15)
        except subprocess.TimeoutExpired:
            raise AssertionError("a FIFO replacement blocked a regular-file API") from None
        assert sized.returncode == 0 and sized.stdout.strip() == str(NOT_REGULAR).encode(), sized
        fields = read.stdout.split()
        assert read.returncode == 0 and fields and int(fields[0]) == NOT_REGULAR, read
    finally:
        fifo.unlink()

    assert one_number(
        harness, env, directory, "write", directory / "missing-parent/file.bin", exact_source
    ) == NOT_FOUND
    assert one_number(harness, env, directory, "size", directory) == NOT_REGULAR
    assert read_result(harness, env, directory, directory, 8) == (NOT_REGULAR, b"\xa5" * 8)
    assert one_number(harness, env, directory, "write", directory, exact_source) == NOT_REGULAR

    if os.geteuid() != 0:
        blocked = directory / "blocked.bin"
        blocked.write_bytes(b"blocked")
        blocked.chmod(0)
        try:
            assert read_result(harness, env, directory, blocked, 8) == (
                PERMISSION_DENIED, b"\xa5" * 8
            )
            assert one_number(harness, env, directory, "size", blocked) == PERMISSION_DENIED
        finally:
            blocked.chmod(0o600)

    assert one_number(harness, env, directory, "empty-path", "ignored") == INVALID_PATH
    assert one_number(harness, env, directory, "nul-path", exact_target) == INVALID_PATH
    assert one_number(harness, env, directory, "long-path", "ignored") == PATH_TOO_LONG
    assert one_number(harness, env, directory, "size", directory / ("x" * 300)) == PATH_TOO_LONG

    preserved = directory / "preserved.bin"
    preserved.write_bytes(b"old")
    preserved.chmod(0o751)
    assert one_number(harness, env, directory, "write", preserved, exact_source) == encode_success(len(exact))
    assert preserved.read_bytes() == exact
    assert preserved.stat().st_mode & 0o777 == 0o751

    # Some sandboxed test runners clear setuid and setgid on chmod. Run the check
    # whenever the host preserves the requested mode, and make that limitation visible.
    for special_mode in (0o4755, 0o2755):
        special = directory / f"preserved-{special_mode:o}.bin"
        special.write_bytes(b"old")
        special.chmod(special_mode)
        installed_mode = stat.S_IMODE(special.stat().st_mode)
        if installed_mode != special_mode:
            print(
                f"{tool.label}: skipped special mode {special_mode:o}; "
                f"host installed {installed_mode:o}",
                flush=True,
            )
            continue
        assert one_number(
            harness, env, directory, "write", special, exact_source
        ) == encode_success(len(exact))
        assert special.read_bytes() == exact
        assert stat.S_IMODE(special.stat().st_mode) == special_mode

    # A target owned by another group cannot keep its inherited SGID bit on a temporary
    # file created with the caller's group. The API must fail before replacing the old
    # target rather than silently downgrading the mode.
    other_gid = next((gid for gid in os.getgroups() if gid != os.getegid()), None)
    if other_gid is not None:
        cross_group = directory / "cross-group.bin"
        cross_group.write_bytes(b"old")
        try:
            os.chown(cross_group, -1, other_gid)
            cross_group.chmod(0o2755)
        except OSError:
            pass
        else:
            if (
                stat.S_IMODE(cross_group.stat().st_mode) == 0o2755
                and cross_group.stat().st_gid == other_gid
            ):
                assert one_number(
                    harness, env, directory, "write", cross_group, exact_source
                ) == encode_success(len(exact))
                assert cross_group.read_bytes() == exact
                updated = cross_group.stat()
                assert stat.S_IMODE(updated.st_mode) == 0o2755
                assert updated.st_uid == os.geteuid()
                assert updated.st_gid == os.getegid()
                assert updated.st_gid != other_gid
                assert_no_temporary_files(directory)

    symlink_target = directory / "symlink-target.bin"
    symlink_target.write_bytes(b"symlink target remains unchanged")
    symlink_target.chmod(0o640)
    symlink = directory / "symlink.bin"
    os.symlink(symlink_target.name, symlink)
    assert symlink.is_symlink()
    assert one_number(harness, env, directory, "write", symlink, exact_source) == encode_success(len(exact))
    assert not symlink.is_symlink()
    assert symlink.is_file()
    assert symlink.read_bytes() == exact
    assert symlink.stat().st_mode & 0o777 == 0o640
    assert symlink_target.read_bytes() == b"symlink target remains unchanged"

    dangling = directory / "dangling.bin"
    os.symlink("missing-symlink-target.bin", dangling)
    assert dangling.is_symlink()
    assert one_number(harness, env, directory, "write", dangling, exact_source) == encode_success(len(exact))
    assert not dangling.is_symlink()
    assert dangling.read_bytes() == exact
    assert dangling.stat().st_mode & 0o777 == 0o600
    assert not (directory / "missing-symlink-target.bin").exists()

    failed = directory / "failed-atomic.bin"
    failed.write_bytes(b"old-content")
    failed.chmod(0o640)
    assert one_number(
        harness, env, directory, "write-limited", failed, large_source, 1000
    ) == IO_FAILURE
    assert failed.read_bytes() == b"old-content"
    assert failed.stat().st_mode & 0o777 == 0o640
    assert_no_temporary_files(directory)

    stage_open_limit_target = directory / "stage-open-limit.bin"
    assert one_number(
        harness, env, directory, "write-fd-limit", stage_open_limit_target, exact_source, 4
    ) == IO_FAILURE
    assert not stage_open_limit_target.exists()
    assert_no_temporary_files(directory)

    temporary_open_limit_target = directory / "temporary-open-limit.bin"
    assert one_number(
        harness, env, directory, "write-fd-limit", temporary_open_limit_target, exact_source, 5
    ) == IO_FAILURE
    assert not temporary_open_limit_target.exists()
    assert_no_temporary_files(directory)

    fstat_failure_library = build_fstat_failure_library(cc, directory, env)
    fstat_failure_target = directory / "fstat-failure.bin"
    injected = run(
        harness_args(harness, "write", fstat_failure_target, exact_source),
        dict(env, DYLD_INSERT_LIBRARIES=str(fstat_failure_library),
             XTSC_IO_TEST_FSTAT_PUBLISH="1"),
        directory,
    )
    require_success(injected, f"{tool.label} publish fstat failure")
    assert int(injected.stdout.strip()) == IO_FAILURE, injected.stdout
    assert not fstat_failure_target.exists()
    assert_no_temporary_files(directory)

    stage_fstat_failure_target = directory / "stage-fstat-failure.bin"
    injected = run(
        harness_args(harness, "write", stage_fstat_failure_target, exact_source),
        dict(env, DYLD_INSERT_LIBRARIES=str(fstat_failure_library),
             XTSC_IO_TEST_FSTATAT_STAGE="1"),
        directory,
    )
    require_success(injected, f"{tool.label} stage fstatat failure")
    assert int(injected.stdout.strip()) == PUBLISH_CONFLICT, injected.stdout
    assert not stage_fstat_failure_target.exists()
    assert_no_temporary_files(directory)

    one_target = directory / "one-byte.bin"
    one_source = sources / "one-byte.bin"
    one_source.write_bytes(b"x")
    assert one_number(harness, env, directory, "write", one_target, one_source) == encode_success(1)
    assert invoke(harness, env, directory, "repeat", one_target, 300, 0, encode_success(1)) == b"ok 300\n"
    assert invoke(harness, env, directory, "repeat", one_target, 300, 1, encode_read(1, False)) == b"ok 300\n"
    assert invoke(harness, env, directory, "repeat", one_target, 300, 2, encode_success(1)) == b"ok 300\n"

    signal_payload = bytes((index * 17 + 3) % 256 for index in range(8_000_000))
    signal_source = sources / "signal.bin"
    signal_source.write_bytes(signal_payload)
    signal_target = directory / "signal.bin"
    fields = invoke(harness, env, directory, "signal-write", signal_target, signal_source).decode("ascii").split()
    assert len(fields) == 2 and int(fields[0]) == encode_success(len(signal_payload)), fields
    assert int(fields[1]) > 0, fields
    assert signal_target.read_bytes() == signal_payload
    fields = invoke(harness, env, directory, "signal-read", signal_target, len(signal_payload)).decode("ascii").split()
    assert len(fields) == 3 and int(fields[0]) == encode_read(len(signal_payload), False), fields
    assert int(fields[1]) > 0, fields
    expected_hash = 1469598103934665603
    for byte in signal_payload:
        expected_hash ^= byte
        expected_hash = (expected_hash * 1099511628211) & ((1 << 64) - 1)
    assert int(fields[2], 16) == expected_hash, (fields[2], expected_hash)
    assert_no_temporary_files(directory)

    concurrent_target = directory / "concurrent.bin"
    concurrent_target.write_bytes(b"original")
    concurrent_a = sources / "concurrent-a.bin"
    concurrent_b = sources / "concurrent-b.bin"
    payload_a = b"A" * 2_000_000
    payload_b = b"B" * 2_000_000
    concurrent_a.write_bytes(payload_a)
    concurrent_b.write_bytes(payload_b)
    first = subprocess.Popen(
        harness_args(harness, "write", concurrent_target, concurrent_a),
        cwd=directory,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    second = subprocess.Popen(
        harness_args(harness, "write", concurrent_target, concurrent_b),
        cwd=directory,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    allowed = {b"original", payload_a, payload_b}
    observed = set()
    deadline = time.monotonic() + 20
    while first.poll() is None or second.poll() is None:
        observed.add(concurrent_target.read_bytes())
        assert time.monotonic() < deadline, "concurrent writers did not finish"
        time.sleep(0.001)
    observed.add(concurrent_target.read_bytes())
    for process in (first, second):
        stdout, stderr = process.communicate(timeout=5)
        assert process.returncode == 0 and stderr == b"", (process.returncode, stdout, stderr)
        assert int(stdout.strip()) == encode_success(2_000_000), stdout
    assert observed <= allowed, [(len(value), value[:8]) for value in observed - allowed]
    assert concurrent_target.read_bytes() in {payload_a, payload_b}
    assert_no_temporary_files(directory)

    replaced_target = directory / "replaced-temp.bin"
    replaced_target.write_bytes(b"original-content")
    replaced_source = sources / "replaced-temp-source.bin"
    replaced_source.write_bytes(b"D" * 64_000_000)
    replacement = b"ATTACKER-REPLACED-TEMP\n"
    writer, stage, publication = start_paused_write(
        harness, env, directory, replaced_target, replaced_source, directory
    )
    publication.unlink()
    publication.write_bytes(replacement)
    stdout, stderr = resume_writer(writer)
    assert writer.returncode == 0 and stderr == b"", (writer.returncode, stdout, stderr)
    assert int(stdout.strip()) == PUBLISH_CONFLICT, stdout
    assert replaced_target.read_bytes() == b"original-content"
    assert publication.read_bytes() == replacement
    assert stage.is_dir()
    shutil.rmtree(stage)

    sentinel = directory / "replacement-sentinel.bin"
    sentinel.write_bytes(b"sentinel remains unchanged")
    writer, stage, publication = start_paused_write(
        harness, env, directory, replaced_target, replaced_source, directory
    )
    publication.unlink()
    os.symlink(sentinel, publication)
    stdout, stderr = resume_writer(writer)
    assert writer.returncode == 0 and stderr == b"", (writer.returncode, stdout, stderr)
    assert int(stdout.strip()) == PUBLISH_CONFLICT, stdout
    assert replaced_target.read_bytes() == b"original-content"
    assert publication.is_symlink()
    assert sentinel.read_bytes() == b"sentinel remains unchanged"
    shutil.rmtree(stage)

    writer, stage, publication = start_paused_write(
        harness, env, directory, replaced_target, replaced_source, directory
    )
    publication.unlink()
    stdout, stderr = resume_writer(writer)
    assert writer.returncode == 0 and stderr == b"", (writer.returncode, stdout, stderr)
    assert int(stdout.strip()) == PUBLISH_CONFLICT, stdout
    assert replaced_target.read_bytes() == b"original-content"
    assert not stage.exists()

    renamed_stage = directory / "renamed-staging"
    writer, stage, publication = start_paused_write(
        harness, env, directory, replaced_target, replaced_source, directory
    )
    stage.rename(renamed_stage)
    stage.mkdir()
    stdout, stderr = resume_writer(writer)
    assert writer.returncode == 0 and stderr == b"", (writer.returncode, stdout, stderr)
    assert int(stdout.strip()) == encode_success(64_000_000), stdout
    assert replaced_target.read_bytes() == b"D" * 64_000_000
    assert stage.is_dir() and not any(stage.iterdir())
    assert renamed_stage.is_dir() and not any(renamed_stage.iterdir())
    shutil.rmtree(stage)
    shutil.rmtree(renamed_stage)

    symlink_decoy_target = directory / "stage-link-sentinel"
    symlink_decoy_target.mkdir()
    second_renamed_stage = directory / "renamed-staging-second"
    writer, stage, publication = start_paused_write(
        harness, env, directory, replaced_target, replaced_source, directory
    )
    stage.rename(second_renamed_stage)
    os.symlink(symlink_decoy_target, stage)
    stdout, stderr = resume_writer(writer)
    assert writer.returncode == 0 and stderr == b"", (writer.returncode, stdout, stderr)
    assert int(stdout.strip()) == encode_success(64_000_000), stdout
    assert stage.is_symlink()
    assert symlink_decoy_target.is_dir()
    assert second_renamed_stage.is_dir() and not any(second_renamed_stage.iterdir())
    stage.unlink()
    symlink_decoy_target.rmdir()
    shutil.rmtree(second_renamed_stage)

    target_link_target = directory / "target-link-sentinel.bin"
    target_link_target.write_bytes(b"target link sentinel")
    writer, stage, publication = start_paused_write(
        harness, env, directory, replaced_target, replaced_source, directory
    )
    replaced_target.unlink()
    os.symlink(target_link_target, replaced_target)
    stdout, stderr = resume_writer(writer)
    assert writer.returncode == 0 and stderr == b"", (writer.returncode, stdout, stderr)
    assert int(stdout.strip()) == encode_success(64_000_000), stdout
    assert replaced_target.is_file() and not replaced_target.is_symlink()
    assert replaced_target.read_bytes() == b"D" * 64_000_000
    assert target_link_target.read_bytes() == b"target link sentinel"
    assert not stage.exists()

    directory_target = directory / "target-directory-race"
    writer, stage, publication = start_paused_write(
        harness, env, directory, directory_target, replaced_source, directory
    )
    directory_target.mkdir()
    stdout, stderr = resume_writer(writer)
    assert writer.returncode == 0 and stderr == b"", (writer.returncode, stdout, stderr)
    assert int(stdout.strip()) == NOT_REGULAR, stdout
    assert directory_target.is_dir() and not any(directory_target.iterdir())
    assert not stage.exists()
    directory_target.rmdir()

    race_parent = directory / "parent-race"
    race_parent.mkdir()
    race_target = race_parent / "target.bin"
    race_target.write_bytes(b"old parent target")
    writer, stage, publication = start_paused_write(
        harness, env, directory, race_target, replaced_source, race_parent
    )
    moved_parent = directory / "parent-raced-away"
    race_parent.rename(moved_parent)
    race_parent.mkdir()
    new_target = race_parent / "target.bin"
    new_target.write_bytes(b"new parent target")
    stdout, stderr = resume_writer(writer)
    assert writer.returncode == 0 and stderr == b"", (writer.returncode, stdout, stderr)
    assert int(stdout.strip()) == encode_success(64_000_000), stdout
    assert (moved_parent / "target.bin").read_bytes() == b"D" * 64_000_000
    assert new_target.read_bytes() == b"new parent target"
    assert not stage.exists()

    shared_parent = directory / "unprotected-parent"
    shared_parent.mkdir()
    shared_parent.chmod(0o777)
    shared_target = shared_parent / "target.bin"
    writer, stage, publication = start_paused_write(
        harness, env, directory, shared_target, replaced_source, shared_parent
    )
    unprotected_renamed_stage = shared_parent / "renamed-staging"
    stage.rename(unprotected_renamed_stage)
    stage.mkdir()
    stdout, stderr = resume_writer(writer)
    assert writer.returncode == 0 and stderr == b"", (writer.returncode, stdout, stderr)
    assert int(stdout.strip()) == encode_success(64_000_000), stdout
    assert shared_target.read_bytes() == b"D" * 64_000_000
    assert stage.is_dir() and not any(stage.iterdir())
    assert unprotected_renamed_stage.is_dir() and not any(unprotected_renamed_stage.iterdir())
    shutil.rmtree(stage)
    shutil.rmtree(unprotected_renamed_stage)

    assert_no_temporary_files(directory)

    baseline_main = directory / "main-baseline"
    current_main = directory / "main-current"
    build_executable(
        tool, ROOT / "examples/main.xts", baseline_main,
        env, directory, baseline_stdlib, runtime_dir, cc,
    )
    build_executable(
        tool, ROOT / "examples/main.xts", current_main,
        env, directory, stdlib, runtime_dir, cc,
    )
    if tool.uses_workspace_std:
        assert baseline_main.read_bytes() == current_main.read_bytes(), (
            "workspace std changed the executable for a caller that does not use file I/O"
        )
    print(f"verified {tool.label}: empty/exact/short/truncated, round trips, signal retries, atomic publish", flush=True)


def verify_embedded_fs(tool, directory, env, runtime_dir, cc):
    assert not tool.uses_workspace_std
    directory.mkdir()
    harness = build_harness(tool, directory, env, ROOT / "stdlib/std.xts", runtime_dir, cc)
    payload = b"embedded-fs"
    source = directory / "payload.bin"
    source.write_bytes(payload)
    target = directory / "round-trip.bin"
    assert one_number(harness, env, directory, "write", target, source) == encode_success(len(payload))
    assert read_result(harness, env, directory, target, len(payload)) == (
        encode_read(len(payload), False), payload
    )

    fifo = directory / "embedded-fs.fifo"
    os.mkfifo(fifo)
    try:
        try:
            sized = run(harness_args(harness, "size", fifo), env, directory, timeout=15)
            read = run(harness_args(harness, "read", fifo, 8), env, directory, timeout=15)
        except subprocess.TimeoutExpired:
            raise AssertionError("embedded fs blocked on a FIFO replacement") from None
        assert sized.returncode == 0 and sized.stdout.strip() == str(NOT_REGULAR).encode(), sized
        fields = read.stdout.split()
        assert read.returncode == 0 and fields and int(fields[0]) == NOT_REGULAR, read
    finally:
        fifo.unlink()
    print(f"verified {tool.label}: embedded fs regular-file checks", flush=True)


def reference_supports_io(reference, directory, env):
    directory.mkdir()
    probe = directory / "reference-io-probe.xts"
    probe.write_text(PROGRAM)
    result = run(
        [str(reference), str(probe), "--check", "--json"],
        env,
        directory,
    )
    assert result.stderr == b"", result.stderr
    report = json.loads(result.stdout)
    assert report["version"] == 1, report
    if report["success"]:
        assert result.returncode == 0, result
        return True, ""
    assert result.returncode != 0, result
    diagnostics = report["diagnostics"]
    messages = "; ".join(item["message"] for item in diagnostics)
    api_names = ("FileReadResult", "FileWriteResult", "FileSizeResult",
                 "readFileInto", "writeFile", "fileSize")
    if "unknown package `fs`" in messages or any(name in messages for name in api_names):
        return False, messages
    raise AssertionError(("reference probe failed for an unrelated reason", report))


def main():
    if sys.platform != "darwin":
        raise SystemExit("verify_io.py currently accepts the file I/O slice only on macOS")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bundle",
        type=Path,
        default=DEFAULT_BUNDLE,
        help=f"verified self-host bundle (default: {DEFAULT_BUNDLE.relative_to(ROOT)})",
    )
    parser.add_argument(
        "--reference",
        type=Path,
        default=DEFAULT_REFERENCE,
        help=f"Rust reference compiler (default: {DEFAULT_REFERENCE.relative_to(ROOT)})",
    )
    parser.add_argument("--stdlib", type=Path, default=ROOT / "stdlib/std.xts")
    parser.add_argument("--runtime-dir", type=Path, default=ROOT / "src")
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
    stdlib = args.stdlib.resolve()
    baseline_stdlib = (bundle / "sources/stdlib/std.xts").resolve()
    runtime_dir = args.runtime_dir.resolve()
    assert stdlib.is_file() and baseline_stdlib.is_file() and runtime_dir.is_dir()

    env = dict(os.environ)
    env.pop("XTSC_CACHE_DIR", None)
    env["LC_ALL"] = "C"
    with tempfile.TemporaryDirectory(prefix="xts-io-verify-") as temporary:
        directory = Path(temporary).resolve()
        env["TMPDIR"] = str(directory)
        reference = args.reference.resolve()
        if not reference.is_file():
            raise SystemExit(f"reference compiler is missing: {reference}")
        supported, reason = reference_supports_io(reference, directory / "reference-probe", env)
        if supported:
            tools.append(Compiler("reference", reference, False))
        elif args.allow_unsupported_reference:
            print(f"reference lacks the file I/O API; skipped: {reason}", flush=True)
        else:
            raise SystemExit(
                "reference compiler lacks the file I/O API; rebuild it with the current fs module or "
                "pass --allow-unsupported-reference: " + reason
            )
        embedded = [
            Compiler("stage2 embedded std", stage2, False),
            Compiler("stage3 embedded std", stage3, False),
        ]
        for tool in embedded:
            verify_embedded_fs(tool, directory / tool.label.replace(" ", "-"), env, runtime_dir, cc)
        for tool in tools:
            verify_tool(tool, directory, env, stdlib, baseline_stdlib, runtime_dir, cc)
    print("Verified system file I/O for " + ", ".join(tool.label for tool in tools))


if __name__ == "__main__":
    main()
