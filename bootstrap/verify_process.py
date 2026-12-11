#!/usr/bin/env python3
"""Compile and run the process execution API on XTS stages and the Rust reference."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from textwrap import dedent

from bootstrap import ROOT
from self_host import bundle_compilers
from verify_io import Compiler, build_executable, build_object, check_source, run

if not __debug__:
    raise SystemExit("verify_process.py requires assertions; do not run Python with -O")

DEFAULT_BUNDLE = ROOT / "target/self-host/work-1-v18-candidate-r2"
DEFAULT_REFERENCE = ROOT / "target/release/xtsc"
RUN_OK = 0x10000000
CAPTURE_OK = 0x20000000
INVALID_ARGUMENT = 1
NOT_FOUND = 2
PERMISSION_DENIED = 3
RESOURCE_LIMIT = 6
PROCESS_ERROR = 7

PROGRAM = dedent(
    '''
import * as os from "os";
    import { ProcessCaptureResult, ProcessResult } from "os";

    export fn runProbe(tokens: Slice<u8>): u32 {
      const result: ProcessResult = os.runCommand(tokens);
      if (result.ok) { return 268435456 + result.status as u32; }
      return result.code as u32;
    }

    export fn captureProbe(tokens: Slice<u8>, output: Ptr<u8>, capacity: usize): u32 {
      unsafe(() => {
        const result: ProcessCaptureResult = os.runCommandCapture(tokens, output, capacity);
        if (!result.ok) { return result.code as u32; }
        let value = 536870912 + (result.status as u32) * 1000000 + (result.bytesRead as u32) * 2;
        if (result.truncated) { value = value + 1; }
        return value;
      });
    }
    '''
).strip() + "\n"

HARNESS_TEMPLATE = r'''
#include "process-probe.h"
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>
#include <unistd.h>

static volatile sig_atomic_t interrupts;
static uint8_t *tokenStorage;

static void onAlarm(int signalNumber) {
  (void)signalNumber;
  interrupts++;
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

static __SLICE_TYPE__ viewOf(int argc, char **argv, int first) {
  if (first >= argc) {
    __SLICE_TYPE__ empty = {NULL, 0};
    return empty;
  }
  size_t length = (size_t)(argc - first - 1);
  for (int index = first; index < argc; ++index) length += strlen(argv[index]);
  free(tokenStorage);
  tokenStorage = length == 0 ? NULL : malloc(length);
  if (length != 0 && tokenStorage == NULL) exit(90);
  size_t offset = 0;
  for (int index = first; index < argc; ++index) {
    size_t size = strlen(argv[index]);
    if (size != 0) memcpy(tokenStorage + offset, argv[index], size);
    offset += size;
    if (index + 1 < argc) tokenStorage[offset++] = 0;
  }
  __SLICE_TYPE__ view = {tokenStorage, offset};
  return view;
}

static void printBytes(const uint8_t *data, size_t length) {
  if (length == 0) {
    putchar('-');
    return;
  }
  for (size_t index = 0; index < length; ++index) printf("%02x", data[index]);
}

static uint32_t capture(__SLICE_TYPE__ tokens, uint8_t **data, size_t capacity, int nullOutput) {
  uint8_t *buffer = NULL;
  if (!nullOutput) {
    buffer = malloc(capacity + 32);
    if (buffer == NULL) exit(91);
    memset(buffer, 0xa5, capacity + 32);
  }
  uint32_t result = __CAPTURE__(tokens, buffer, capacity);
  if (buffer != NULL) {
    for (size_t index = 0; index < 32; ++index) {
      if (buffer[capacity + index] != 0xa5) {
        free(buffer);
        return UINT32_MAX;
      }
    }
  }
  *data = buffer;
  return result;
}

static int countDescriptors(void) {
  int table = getdtablesize();
  int limit = table > 1024 ? 1024 : table;
  int count = 0;
  for (int descriptor = 0; descriptor < limit; ++descriptor) {
    if (fcntl(descriptor, F_GETFD) >= 0) count++;
  }
  return count;
}

static void printChildren(void) {
  errno = 0;
  int status = 0;
  int child = waitpid(-1, &status, WNOHANG);
  printf(" CHILDREN %d %d", child, errno);
}

int main(int argc, char **argv) {
  if (argc < 2) return 2;
  const char *verb = argv[1];

  if (strcmp(verb, "run") == 0) {
    __SLICE_TYPE__ tokens = viewOf(argc, argv, 2);
    printf("RESULT %u\n", __RUN__(tokens));
    return 0;
  }
  if (strcmp(verb, "run-signal") == 0) {
    __SLICE_TYPE__ tokens = viewOf(argc, argv, 2);
    if (armTimer() != 0) return 92;
    uint32_t result = __RUN__(tokens);
    disarmTimer();
    printf("RESULT %u INTERRUPTS %d\n", result, (int)interrupts);
    return 0;
  }
  if (strcmp(verb, "capture") == 0 || strcmp(verb, "capture-signal") == 0
      || strcmp(verb, "capture-null") == 0) {
    if (argc < 3) return 3;
    size_t capacity = (size_t)strtoull(argv[2], NULL, 10);
    __SLICE_TYPE__ tokens = viewOf(argc, argv, 3);
    uint8_t *data = NULL;
    uint32_t result = 0;
    int signals = strcmp(verb, "capture-signal") == 0;
    if (signals && armTimer() != 0) return 93;
    result = capture(tokens, &data, capacity, strcmp(verb, "capture-null") == 0);
    if (signals) disarmTimer();
    if (result == UINT32_MAX) {
      printf("RESULT guard-failed\n");
      return 94;
    }
    printf("RESULT %u GUARD %s DATA ", result,
           strcmp(verb, "capture-null") == 0 ? "null" : "ok");
    printBytes(data, strcmp(verb, "capture-null") == 0 ? 0 : capacity);
    if (signals) printf(" INTERRUPTS %d", (int)interrupts);
    putchar('\n');
    free(data);
    return 0;
  }
  if (strcmp(verb, "repeat-run") == 0 || strcmp(verb, "repeat-capture") == 0) {
    if (argc < 4) return 4;
    int count = atoi(argv[2]);
    __SLICE_TYPE__ tokens = viewOf(argc, argv, 3);
    int before = countDescriptors();
    uint32_t result = 0;
    for (int index = 0; index < count; ++index) {
      if (strcmp(verb, "repeat-run") == 0) result = __RUN__(tokens);
      else {
        uint8_t *data = NULL;
        result = capture(tokens, &data, 0, 1);
        free(data);
      }
    }
    int after = countDescriptors();
    printf("RESULT %u BEFORE %d AFTER %d", result, before, after);
    printChildren();
    putchar('\n');
    return 0;
  }
  return 100;
}
'''


def build_probe_harness(tool, directory, env, stdlib, runtime_dir, cc):
    source = directory / "process-probe.xts"
    source.write_text(PROGRAM)
    check_source(tool, source, env, directory, stdlib, runtime_dir, success=True)
    obj, header = build_object(tool, source, env, directory, stdlib, runtime_dir, cc)
    names = {
        "__RUN__": process_exported_name(header, "runProbe"),
        "__CAPTURE__": process_exported_name(header, "captureProbe"),
    }
    harness_source = HARNESS_TEMPLATE.replace(
        "__SLICE_TYPE__", "xts_api_slice_u8" if tool.uses_workspace_std else "xts_slice_u8"
    )
    for marker, name in names.items():
        harness_source = harness_source.replace(marker, name)
    harness_c = directory / "process-harness.c"
    harness_c.write_text(harness_source)
    harness = directory / "process-harness"
    result = run(
        [str(cc), "-std=c11", "-pedantic-errors", str(harness_c), str(obj), "-o", str(harness)],
        env,
        directory,
    )
    if result.returncode != 0 or result.stderr:
        raise AssertionError(("C harness", result.returncode, source, header, result.stdout, result.stderr))
    return harness


def process_exported_name(header, name):
    match = re.search(
        rf"uint32_t\s+(xts_[A-Za-z0-9_]*{re.escape(name)}_[0-9a-f]+)\s*\(",
        header.read_text(),
    )
    assert match is not None, (name, header.read_text())
    return match.group(1)


def execute(command, env, directory, timeout=20, input_data=None):
    try:
        result = subprocess.run(
            command,
            cwd=directory,
            env=env,
            input=input_data,
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as error:
        raise AssertionError(("process harness timed out", command, error.stdout, error.stderr)) from error
    assert result.returncode == 0, (command, result.returncode, result.stdout, result.stderr)
    return result


def marker(result):
    lines = [line for line in result.stdout.decode(errors="replace").splitlines()
             if line.startswith("RESULT ")]
    assert len(lines) == 1, (result.stdout, result.stderr)
    fields = lines[0].split()
    values = {}
    index = 1
    while index < len(fields):
        key = fields[index]
        index += 1
        if key in ("GUARD", "DATA", "INTERRUPTS", "BEFORE", "AFTER", "CHILDREN"):
            if key in ("INTERRUPTS", "BEFORE", "AFTER"):
                values[key] = int(fields[index])
                index += 1
            elif key == "CHILDREN":
                values["CHILD"] = int(fields[index])
                values["CHILD_ERRNO"] = int(fields[index + 1])
                index += 2
            else:
                values[key] = fields[index]
                index += 1
        else:
            values["RESULT"] = int(key)
    assert "RESULT" in values, fields
    return values


def run_call(harness, env, directory, *tokens, input_data=None):
    result = execute([str(harness), "run", *map(str, tokens)], env, directory, input_data=input_data)
    return marker(result), result


def capture_call(harness, env, directory, capacity, *tokens, signal=False, null_output=False,
                 timeout=20):
    verb = "capture-null" if null_output else ("capture-signal" if signal else "capture")
    result = execute(
        [str(harness), verb, str(capacity), *map(str, tokens)],
        env,
        directory,
        timeout=timeout,
    )
    values = marker(result)
    encoded = values.pop("DATA")
    data = b"" if encoded == "-" else bytes.fromhex(encoded)
    if not null_output:
        assert len(data) == capacity, (len(data), capacity)
    return values, data, result


def encode_capture(status, count, truncated):
    return CAPTURE_OK + status * 1000000 + count * 2 + int(truncated)


def verify_tool(tool, root, env, stdlib, runtime_dir, cc):
    directory = root / tool.label
    directory.mkdir()
    print(f"verifying {tool.label}: {tool.path}", flush=True)

    example = directory / "process-example"
    build_executable(tool, ROOT / "examples/process.xts", example, env, directory, stdlib, runtime_dir, cc)
    example_result = run([str(example)], env, directory)
    assert example_result.returncode == 0, (
        tool.label, example_result.returncode, example_result.stdout, example_result.stderr
    )
    assert example_result.stderr == b"", example_result.stderr
    assert example_result.stdout == b"process-ok\ncapture-ok\n", example_result.stdout

    harness = build_probe_harness(tool, directory, env, stdlib, runtime_dir, cc)
    work = directory / "work"
    work.mkdir()

    values, result = run_call(harness, env, work, "/bin/echo", "hello", "world")
    assert values["RESULT"] == RUN_OK, values
    assert result.stdout == b"hello world\nRESULT 268435456\n", result.stdout

    values, result = run_call(harness, env, work, "", "/bin/echo", "", "segments", "")
    assert values["RESULT"] == RUN_OK, values
    assert result.stdout == b"segments\nRESULT 268435456\n", result.stdout

    values, result = run_call(harness, env, work, "/bin/cat", input_data=b"stdin-inherited\n")
    assert values["RESULT"] == RUN_OK, values
    assert result.stdout == b"stdin-inherited\nRESULT 268435456\n", result.stdout

    for status in (0, 1, 7, 42, 255):
        values, _ = run_call(harness, env, work, "/bin/sh", "-c", f"exit {status}")
        assert values["RESULT"] == RUN_OK + status, (status, values)
    for signal, expected in (("TERM", 143), ("KILL", 137)):
        values, _ = run_call(harness, env, work, "/bin/sh", "-c", f"kill -{signal} $$")
        assert values["RESULT"] == RUN_OK + expected, (signal, values)

    values, _ = run_call(harness, env, work)
    assert values["RESULT"] == INVALID_ARGUMENT, values
    values, _ = run_call(harness, env, work, "", "", "")
    assert values["RESULT"] == INVALID_ARGUMENT, values
    values, _ = run_call(harness, env, work, "xts-no-such-command-6f5f85b8")
    assert values["RESULT"] == NOT_FOUND, values

    blocked = work / "not-executable"
    blocked.write_text("#!/bin/sh\nexit 0\n")
    blocked.chmod(0o644)
    values, _ = run_call(harness, env, work, str(blocked))
    assert values["RESULT"] == PERMISSION_DENIED, values

    values, _ = run_call(harness, env, work, "/usr/bin/true", *(["x"] * 15))
    assert values["RESULT"] == RUN_OK, values
    values, _ = run_call(harness, env, work, "/usr/bin/true", *(["x"] * 16))
    assert values["RESULT"] == RESOURCE_LIMIT, values
    values, _ = run_call(harness, env, work, "/usr/bin/true", "x" * 497)
    assert values["RESULT"] == RUN_OK, values
    values, _ = run_call(harness, env, work, "/usr/bin/true", "x" * 498)
    assert values["RESULT"] == RESOURCE_LIMIT, values

    values, data, _ = capture_call(harness, env, work, 16, "/bin/echo", "abc")
    assert values["RESULT"] == encode_capture(0, 4, False), values
    assert values["GUARD"] == "ok" and data == b"abc\n" + b"\xa5" * 12, data

    values, data, _ = capture_call(harness, env, work, 4, "/bin/echo", "abc")
    assert values["RESULT"] == encode_capture(0, 4, False), values
    assert data == b"abc\n", data

    values, data, _ = capture_call(harness, env, work, 3, "/bin/echo", "abc")
    assert values["RESULT"] == encode_capture(0, 3, True), values
    assert data == b"abc", data

    values, data, _ = capture_call(harness, env, work, 0, "/bin/echo", "abc")
    assert values["RESULT"] == encode_capture(0, 0, True), values
    assert data == b"", data

    values, data, _ = capture_call(harness, env, work, 4, "/usr/bin/true")
    assert values["RESULT"] == encode_capture(0, 0, False), values
    assert data == b"\xa5" * 4, data

    values, _, result = capture_call(
        harness, env, work, 16, "/bin/sh", "-c", "printf out; printf err >&2"
    )
    assert values["RESULT"] == encode_capture(0, 3, False), values
    assert result.stderr == b"err", result.stderr

    values, data, _ = capture_call(
        harness, env, work, 32, "/bin/sh", "-c", "printf %s \"$XTSC_PROCESS_PROBE\""
    )
    assert values["RESULT"] == encode_capture(0, 14, False), values
    assert data[:14] == b"process-env-ok", data

    values, data, _ = capture_call(harness, env, work, 1024, "/bin/pwd")
    assert values["RESULT"] == encode_capture(0, len(str(work).encode()) + 1, False), values
    assert data[:len(str(work).encode())] == str(work).encode(), data

    values, data, _ = capture_call(
        harness, env, work, 16, "/bin/sh", "-c", "yes x | head -c 100000", timeout=20
    )
    assert values["RESULT"] == encode_capture(0, 16, True), values
    assert data == b"x\n" * 8, data

    values, _, _ = capture_call(
        harness, env, work, 8, "/bin/echo", "abc", null_output=True
    )
    assert values["RESULT"] == INVALID_ARGUMENT and values["GUARD"] == "null", values
    values, _, _ = capture_call(harness, env, work, 0)
    assert values["RESULT"] == INVALID_ARGUMENT, values
    values, _, _ = capture_call(
        harness, env, work, 0, "/usr/bin/true", *(["x"] * 16)
    )
    assert values["RESULT"] == RESOURCE_LIMIT, values

    values, result = run_signal_call(
        harness, env, work, "/bin/sh", "-c", "sleep 0.05; exit 9"
    )
    assert values["RESULT"] == RUN_OK + 9, values
    assert values["INTERRUPTS"] > 0, values

    values, data, result = capture_signal_call(
        harness, env, work, 32, "/bin/sh", "-c", "sleep 0.05; printf delayed"
    )
    assert values["RESULT"] == encode_capture(0, 7, False), values
    assert values["INTERRUPTS"] > 0, values
    assert data[:7] == b"delayed", data

    for verb in ("repeat-run", "repeat-capture"):
        repeated = execute(
            [str(harness), verb, "128", "/usr/bin/true"], env, work, timeout=20
        )
        values = marker(repeated)
        assert values["RESULT"] == (RUN_OK if verb == "repeat-run" else CAPTURE_OK), values
        assert values["BEFORE"] == values["AFTER"], values
        assert values["CHILD"] == -1 and values["CHILD_ERRNO"] == 10, values

    print(
        f"verified {tool.label}: status, signals, limits, capture, inherited stdio, "
        "environment, cwd, EINTR and descriptor cleanup",
        flush=True,
    )


def run_signal_call(harness, env, directory, *tokens):
    result = execute([str(harness), "run-signal", *map(str, tokens)], env, directory)
    return marker(result), result


def capture_signal_call(harness, env, directory, capacity, *tokens):
    result = execute([str(harness), "capture-signal", str(capacity), *map(str, tokens)], env, directory)
    values = marker(result)
    data = b"" if values["DATA"] == "-" else bytes.fromhex(values["DATA"])
    assert len(data) == capacity, (len(data), capacity)
    return values, data, result


def reference_supports_process(reference, directory, env):
    directory.mkdir()
    probe = directory / "reference-process-probe.xts"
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
    names = ("ProcessCaptureResult", "ProcessResult", "runCommand", "runCommandCapture")
    if any(name in messages for name in names):
        return False, messages
    raise AssertionError(("reference probe failed for an unrelated reason", report))


def main():
    if sys.platform != "darwin":
        raise SystemExit("verify_process.py currently accepts the process API only on macOS")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bundle", type=Path, default=DEFAULT_BUNDLE,
        help=f"verified self-host bundle (default: {DEFAULT_BUNDLE.relative_to(ROOT)})",
    )
    parser.add_argument(
        "--reference", type=Path, default=DEFAULT_REFERENCE,
        help=f"Rust reference compiler (default: {DEFAULT_REFERENCE.relative_to(ROOT)})",
    )
    parser.add_argument("--stdlib", type=Path, default=ROOT / "stdlib/std.xts")
    parser.add_argument("--runtime-dir", type=Path, default=ROOT / "src")
    parser.add_argument(
        "--allow-unsupported-reference", action="store_true",
        help="permit a reference built with an older embedded std that lacks the process API",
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
    runtime_dir = args.runtime_dir.resolve()
    assert stdlib.is_file() and runtime_dir.is_dir()

    env = dict(os.environ)
    env.pop("XTSC_CACHE_DIR", None)
    env["LC_ALL"] = "C"
    env["XTSC_PROCESS_PROBE"] = "process-env-ok"
    with tempfile.TemporaryDirectory(prefix="xts-process-verify-") as temporary:
        directory = Path(temporary).resolve()
        env["TMPDIR"] = str(directory)
        reference = args.reference.resolve()
        if not reference.is_file():
            raise SystemExit(f"reference compiler is missing: {reference}")
        supported, reason = reference_supports_process(reference, directory / "reference-probe", env)
        if supported:
            tools.append(Compiler("reference", reference, False))
        elif args.allow_unsupported_reference:
            print(f"reference lacks the process API; skipped: {reason}", flush=True)
        else:
            raise SystemExit(
                "reference compiler lacks the process API; rebuild it from the current std or "
                "pass --allow-unsupported-reference: " + reason
            )
        for tool in tools:
            verify_tool(tool, directory, env, stdlib, runtime_dir, cc)
    print("Verified process execution APIs for " + ", ".join(tool.label for tool in tools))


if __name__ == "__main__":
    main()
