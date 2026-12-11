#!/usr/bin/env python3
"""Compile and run deterministic UTC time API checks."""

import argparse
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

from bootstrap import ROOT
from self_host import bundle_compilers


PROGRAM = '''import * as std from "std";
import * as time from "time";
import * as os from "os";
import { DateTime, UnixSecondsResult } from "time";

fn matches(
  date: DateTime,
  year: usize,
  month: u8,
  day: u8,
  hour: u8,
  minute: u8,
  second: u8,
  weekday: u8
): boolean {
  return date.year == year
    && date.month == month
    && date.day == day
    && date.hour == hour
    && date.minute == minute
    && date.second == second
    && date.weekday == weekday;
}

fn sameDate(left: DateTime, right: DateTime): boolean {
  return matches(
    left,
    right.year,
    right.month,
    right.day,
    right.hour,
    right.minute,
    right.second,
    right.weekday
  );
}

fn isOkSeconds(result: UnixSecondsResult, seconds: usize): boolean {
  return result.ok && result.seconds == seconds;
}

fn isErrorCode(result: UnixSecondsResult, code: u8): boolean {
  return !result.ok && result.code == code;
}

fn main(): i32 {
  const epoch = matches(time.utcFromUnixSeconds(0), 1970, 1, 1, 0, 0, 0, 4);
  const y2k = matches(time.utcFromUnixSeconds(946684800), 2000, 1, 1, 0, 0, 0, 6);
  const beforeLeapDay = matches(
    time.utcFromUnixSeconds(951782399),
    2000,
    2,
    28,
    23,
    59,
    59,
    1
  );
  const leapDay = matches(time.utcFromUnixSeconds(951782400), 2000, 2, 29, 0, 0, 0, 2);
  const fixed = matches(
    time.utcFromUnixSeconds(1700000000),
    2023,
    11,
    14,
    22,
    13,
    20,
    2
  );
  const y2038 = matches(
    time.utcFromUnixSeconds(2147483647),
    2038,
    1,
    19,
    3,
    14,
    7,
    2
  );
  const centuryNonLeap = matches(
    time.utcFromUnixSeconds(4107542400),
    2100,
    3,
    1,
    0,
    0,
    0,
    1
  );
  const wideSeconds = matches(
    time.utcFromUnixSeconds(1000000000000000000 as usize),
    31688740476,
    10,
    23,
    1,
    46,
    40,
    5
  );
  const maximumSeconds = (4294967295 as usize) * 4294967296 + 4294967295;
  const maximumUsize = matches(
    time.utcFromUnixSeconds(maximumSeconds),
    584554051223,
    11,
    9,
    7,
    0,
    15,
    4
  );
  const maximumMillis = matches(
    time.utcFromUnixMillis(maximumSeconds),
    584556019,
    4,
    3,
    14,
    25,
    51,
    3
  );
  const epochReverse = time.unixSecondsFromUtc(1970, 1, 1, 0, 0, 0);
  const leapDayReverse = time.unixSecondsFromUtc(2000, 2, 29, 0, 0, 0);
  const fixedReverse = time.unixSecondsFromUtc(2023, 11, 14, 22, 13, 20);
  const maximumReverse = time.unixSecondsFromUtc(584554051223, 11, 9, 7, 0, 15);
  const beforeEpochRejected = isErrorCode(
    time.unixSecondsFromUtc(1969, 1, 1, 0, 0, 0),
    1
  );
  const invalidMonth = isErrorCode(time.unixSecondsFromUtc(2023, 0, 1, 0, 0, 0), 2)
    && isErrorCode(time.unixSecondsFromUtc(2023, 13, 1, 0, 0, 0), 2);
  const invalidDay = isErrorCode(time.unixSecondsFromUtc(2023, 1, 0, 0, 0, 0), 3)
    && isErrorCode(time.unixSecondsFromUtc(2000, 2, 30, 0, 0, 0), 3)
    && isErrorCode(time.unixSecondsFromUtc(2100, 2, 29, 0, 0, 0), 3);
  const invalidTime = isErrorCode(time.unixSecondsFromUtc(2023, 1, 1, 24, 0, 0), 4)
    && isErrorCode(time.unixSecondsFromUtc(2023, 1, 1, 0, 60, 0), 4)
    && isErrorCode(time.unixSecondsFromUtc(2023, 1, 1, 0, 0, 60), 4);
  const rangeRejected = isErrorCode(
    time.unixSecondsFromUtc(584554051223, 11, 9, 7, 0, 16),
    5
  );
  const rangeBeforeFields = isErrorCode(
    time.unixSecondsFromUtc(584554051224, 13, 1, 0, 0, 0),
    5
  );
  const earlyDate: DateTime = {
    year: 7,
    month: 1,
    day: 2,
    hour: 3,
    minute: 4,
    second: 5,
    weekday: 0,
  };
  const lastFourDigitYear: DateTime = {
    year: 9999,
    month: 1,
    day: 2,
    hour: 3,
    minute: 4,
    second: 5,
    weekday: 0,
  };
  const expandedYear: DateTime = {
    year: 10000,
    month: 1,
    day: 2,
    hour: 3,
    minute: 4,
    second: 5,
    weekday: 0,
  };
  const formattedEarly = time.formatUtc(earlyDate);
  const formattedEpoch = time.formatUtc(time.utcFromUnixSeconds(0));
  const formattedFixed = time.formatUtc(time.utcFromUnixSeconds(1700000000));
  const formattedMaximum = time.formatUtc(time.utcFromUnixSeconds(maximumSeconds));
  const isoEarly = time.utcIso(earlyDate);
  const isoLastFourDigitYear = time.utcIso(lastFourDigitYear);
  const isoExpandedYear = time.utcIso(expandedYear);
  const isoEpoch = time.utcIso(time.utcFromUnixSeconds(0));
  const isoFixed = time.utcIso(time.utcFromUnixSeconds(1700000000));
  const isoMaximum = time.utcIso(time.utcFromUnixSeconds(maximumSeconds));
  const fixedSeconds = time.utcFromUnixSeconds(1700000000);
  const millis = sameDate(time.utcFromUnixMillis(1700000000123), fixedSeconds)
    && sameDate(time.utcFromUnixMillis(1700000000999), fixedSeconds);
  const millisCarry = matches(
    time.utcFromUnixMillis(86399999),
    1970,
    1,
    1,
    23,
    59,
    59,
    4
  ) && matches(
    time.utcFromUnixMillis(86400000),
    1970,
    1,
    2,
    0,
    0,
    0,
    5
  );

  const wallNow = time.unixMillis();
  const wallClock = wallNow >= __WALL_START_MS__ && wallNow <= __WALL_END_MS__;
  const monotonicStart = time.monotonicNanos();
  const monotonicMiddle = time.monotonicNanos();
  const monotonicEnd = time.monotonicNanos();
  const monotonic = monotonicStart <= monotonicMiddle && monotonicMiddle <= monotonicEnd;
  const clockKinds = monotonicStart < time.unixMillis() * 1000000;

  const sleepStart = time.monotonicNanos();
  os.sleepMillis(5);
  const sleep = time.monotonicNanos() - sleepStart >= 5000000;

  std.println(`epoch: ${epoch}`);
  std.println(`y2k: ${y2k}`);
  std.println(`before-leap-day: ${beforeLeapDay}`);
  std.println(`leap-day: ${leapDay}`);
  std.println(`fixed: ${fixed}`);
  std.println(`y2038: ${y2038}`);
  std.println(`century-non-leap: ${centuryNonLeap}`);
  std.println(`wide-seconds: ${wideSeconds}`);
  std.println(`maximum-usize-second: ${maximumUsize}`);
  std.println(`maximum-usize-millisecond: ${maximumMillis}`);
  std.println(`formatted-early: ${formattedEarly}`);
  std.println(`formatted-epoch: ${formattedEpoch}`);
  std.println(`formatted-fixed: ${formattedFixed}`);
  std.println(`formatted-maximum: ${formattedMaximum}`);
  std.println(`iso-early: ${isoEarly}`);
  std.println(`iso-last-four-digit-year: ${isoLastFourDigitYear}`);
  std.println(`iso-expanded-year: ${isoExpandedYear}`);
  std.println(`iso-epoch: ${isoEpoch}`);
  std.println(`iso-fixed: ${isoFixed}`);
  std.println(`iso-maximum: ${isoMaximum}`);
  std.println(`reverse-epoch: ${isOkSeconds(epochReverse, 0)}`);
  std.println(`reverse-leap-day: ${isOkSeconds(leapDayReverse, 951782400)}`);
  std.println(`reverse-fixed: ${isOkSeconds(fixedReverse, 1700000000)}`);
  std.println(`reverse-maximum: ${isOkSeconds(maximumReverse, maximumSeconds)}`);
  std.println(`reject-before-epoch: ${beforeEpochRejected}`);
  std.println(`reject-month: ${invalidMonth}`);
  std.println(`reject-day: ${invalidDay}`);
  std.println(`reject-time: ${invalidTime}`);
  std.println(`reject-range: ${rangeRejected}`);
  std.println(`reject-range-before-fields: ${rangeBeforeFields}`);
  std.println(`millisecond-truncation: ${millis}`);
  std.println(`millisecond-carry: ${millisCarry}`);
  std.println(`wall-clock: ${wallClock}`);
  std.println(`monotonic: ${monotonic}`);
  std.println(`clock-kinds: ${clockKinds}`);
  std.println(`sleep: ${sleep}`);

  if (!epoch || !y2k || !beforeLeapDay || !leapDay || !fixed || !y2038 || !centuryNonLeap
      || !wideSeconds || !maximumUsize || !maximumMillis
      || !isOkSeconds(epochReverse, 0)
      || !isOkSeconds(leapDayReverse, 951782400)
      || !isOkSeconds(fixedReverse, 1700000000)
      || !isOkSeconds(maximumReverse, maximumSeconds)
      || !beforeEpochRejected || !invalidMonth || !invalidDay || !invalidTime || !rangeRejected
      || !rangeBeforeFields
      || !millis || !millisCarry || !wallClock || !monotonic || !clockKinds || !sleep) {
    return 1;
  }
  return 0;
}
'''

EXPECTED = b'''epoch: true
y2k: true
before-leap-day: true
leap-day: true
fixed: true
y2038: true
century-non-leap: true
wide-seconds: true
maximum-usize-second: true
maximum-usize-millisecond: true
formatted-early: 0007-01-02 03:04:05 UTC
formatted-epoch: 1970-01-01 00:00:00 UTC
formatted-fixed: 2023-11-14 22:13:20 UTC
formatted-maximum: 584554051223-11-09 07:00:15 UTC
iso-early: 0007-01-02T03:04:05Z
iso-last-four-digit-year: 9999-01-02T03:04:05Z
iso-expanded-year: +10000-01-02T03:04:05Z
iso-epoch: 1970-01-01T00:00:00Z
iso-fixed: 2023-11-14T22:13:20Z
iso-maximum: +584554051223-11-09T07:00:15Z
reverse-epoch: true
reverse-leap-day: true
reverse-fixed: true
reverse-maximum: true
reject-before-epoch: true
reject-month: true
reject-day: true
reject-time: true
reject-range: true
reject-range-before-fields: true
millisecond-truncation: true
millisecond-carry: true
wall-clock: true
monotonic: true
clock-kinds: true
sleep: true
'''

PRE_EPOCH_SOURCE = '''import * as time from "time";

fn main(): i32 {
  time.unixMillis();
  return 0;
}
'''

# Replace libc's wall clock with a negative time_t. time.unixMillis reads the
# seconds field as usize and must trap before publishing a wrapped timestamp.
PRE_EPOCH_CLOCK_C = '''#include <time.h>

int clock_gettime(clockid_t clock, struct timespec *value) {
  (void)clock;
  value->tv_sec = -1;
  value->tv_nsec = 500000000;
  return 0;
}
'''

INTERRUPTED_SLEEP_SOURCE = '''import * as time from "time";
import * as os from "os";

declare fn armTimer(microseconds: u32): i32 from "xts_arm_timer";
declare fn interruptCount(): u32 from "xts_interrupt_count";

fn main(): i32 {
  unsafe(() => {
    const start = time.monotonicNanos();
    if (armTimer(10000) != 0) { return 2; }
    os.sleepMillis(100);
    const elapsed = time.monotonicNanos() - start;
    if (interruptCount() == 0) { return 3; }
    if (elapsed < 100000000) { return 4; }
  });
  return 0;
}
'''

INTERRUPTED_SLEEP_C = '''#include <signal.h>
#include <stdint.h>
#include <sys/time.h>

static volatile sig_atomic_t interrupts;

static void onTimer(int signalNumber) {
  (void)signalNumber;
  interrupts++;
}

int xts_arm_timer(uint32_t microseconds) {
  struct sigaction action = {0};
  action.sa_handler = onTimer;
  sigemptyset(&action.sa_mask);
  action.sa_flags = 0;
  if (sigaction(SIGALRM, &action, NULL) != 0) { return 1; }

  struct itimerval timer = {0};
  timer.it_value.tv_sec = microseconds / 1000000;
  timer.it_value.tv_usec = microseconds % 1000000;
  timer.it_interval.tv_sec = timer.it_value.tv_sec;
  timer.it_interval.tv_usec = timer.it_value.tv_usec;
  return setitimer(ITIMER_REAL, &timer, NULL);
}

uint32_t xts_interrupt_count(void) {
  return (uint32_t)interrupts;
}
'''

ALLOCATION_SOURCE = '''import * as time from "time";
import * as os from "os";
import { DateTime } from "time";

export fn wallMillis(): usize { return time.unixMillis(); }
export fn monotonic(): usize { return time.monotonicNanos(); }
export fn pause(): void { os.sleepMillis(0); }
export fn calendar(seconds: usize): DateTime { return time.utcFromUnixSeconds(seconds); }
export fn calendarMillis(milliseconds: usize): DateTime {
  return time.utcFromUnixMillis(milliseconds);
}
export fn reverseCode(): u8 {
  const result = time.unixSecondsFromUtc(2023, 11, 14, 22, 13, 20);
  if (!result.ok) { return result.code; }
  return 0;
}
'''

TIME_COMPLETIONS = {
    "monotonicNanos": ["monotonicNanos(): usize"],
    "unixMillis": ["unixMillis(): usize"],
    "formatUtc": ["formatUtc(date: DateTime): string"],
    "unixSecondsFromUtc": [
        "unixSecondsFromUtc(year: usize, month: u8, day: u8, hour: u8, minute: u8, second: u8): UnixSecondsResult"
    ],
    "utcIso": ["utcIso(date: DateTime): string"],
    "utcFromUnixMillis": ["utcFromUnixMillis(milliseconds: usize): DateTime"],
    "utcFromUnixSeconds": ["utcFromUnixSeconds(seconds: usize): DateTime"],
}
OS_COMPLETIONS = {
    "sleepMillis": ["sleepMillis(milliseconds: usize): void"],
    "sleep": ["sleep(milliseconds: u32): Promise<void>"],
    "runCommand": ["runCommand(tokens: Slice<u8>): ProcessResult"],
}


def run(command, env, stdin=None):
    return subprocess.run(
        command,
        input=stdin,
        cwd=ROOT,
        env=env,
        capture_output=True,
        timeout=60,
    )


def build(compiler, source, binary, helper, env, stdlib, runtime_dir):
    command = [
        compiler,
        source,
        "--std",
        stdlib,
        "--runtime-dir",
        runtime_dir,
        "--cc",
        os.environ.get("XTSC_CC", "clang"),
        "--no-cache",
    ]
    if helper is not None:
        command.extend(["--link", helper])
    command.extend(["-o", binary])
    built = run(command, env)
    assert built.returncode == 0 and built.stderr == b"", built


def verify(compiler, directory, name, env, stdlib, runtime_dir):
    source = directory / f"{name}.xts"
    now_ms = time.time_ns() // 1000000
    program = PROGRAM.replace("__WALL_START_MS__", str(now_ms - 300000))
    program = program.replace("__WALL_END_MS__", str(now_ms + 300000))
    source.write_text(program)

    checked = run(
        [compiler, source, "--check", "--json", "--std", stdlib],
        env,
    )
    assert checked.returncode == 0 and checked.stderr == b"", checked
    report = json.loads(checked.stdout)
    assert report["success"] is True and report["diagnostics"] == [], report

    completion_path = directory / f"{name}-completion.xts"
    for module in ("time", "os", "std"):
        completion = f'import * as api from "{module}"; api.'.encode()
        completed = run(
            [compiler, "--complete", str(len(completion)), "--json", completion_path, "--std", stdlib],
            env, completion,
        )
        assert completed.returncode == 0 and completed.stderr == b"", completed
        items = {item["name"]: item["signatures"] for item in json.loads(completed.stdout)["items"]}
        if module == "time":
            assert items == TIME_COMPLETIONS, items
        elif module == "os":
            assert OS_COMPLETIONS.items() <= items.items(), items
            assert not (TIME_COMPLETIONS.keys() | {"fileSize", "writeFile", "listDirectory"}) & items.keys(), items
        else:
            assert "println" in items and not (TIME_COMPLETIONS.keys() | OS_COMPLETIONS.keys() | {"fileSize"}) & items.keys(), items

    retired = directory / f"{name}-retired.xts"
    for module, api in (("std", "unixMillis()"), ("std", "sleepMillis(0)"),
                        ("std", "fileSize([0])"), ("time", "sleepMillis(0)"), ("os", "unixMillis()")):
        retired.write_text(f'import * as api from "{module}"; fn main(): void {{ api.{api}; }}\n')
        invalid = run([compiler, retired, "--check", "--json", "--std", stdlib], env)
        assert invalid.returncode == 1 and b"does not export a function" in invalid.stdout, invalid

    binary = directory / name
    build(compiler, source, binary, None, env, stdlib, runtime_dir)

    executed = run([binary], env)
    assert executed.returncode == 0 and executed.stderr == b"", executed
    assert executed.stdout == EXPECTED, executed.stdout

    pre_epoch = directory / f"{name}-pre-epoch.xts"
    pre_epoch.write_text(PRE_EPOCH_SOURCE)
    pre_epoch_helper = directory / f"{name}-pre-epoch.c"
    pre_epoch_helper.write_text(PRE_EPOCH_CLOCK_C)
    pre_epoch_binary = directory / f"{name}-pre-epoch"
    build(
        compiler,
        pre_epoch,
        pre_epoch_binary,
        pre_epoch_helper,
        env,
        stdlib,
        runtime_dir,
    )
    straddled = run([pre_epoch_binary], env)
    assert (
        straddled.returncode != 0
        and b"integer overflow" in straddled.stderr
        and not straddled.stdout
    ), straddled

    interrupted = directory / f"{name}-interrupted.xts"
    interrupted.write_text(INTERRUPTED_SLEEP_SOURCE)
    interrupted_helper = directory / f"{name}-interrupted.c"
    interrupted_helper.write_text(INTERRUPTED_SLEEP_C)
    interrupted_binary = directory / f"{name}-interrupted"
    build(
        compiler,
        interrupted,
        interrupted_binary,
        interrupted_helper,
        env,
        stdlib,
        runtime_dir,
    )
    resumed = run([interrupted_binary], env)
    assert resumed.returncode == 0 and not resumed.stdout and not resumed.stderr, resumed

    allocation_source = directory / f"{name}-allocation.xts"
    allocation_source.write_text(ALLOCATION_SOURCE)
    allocation_dylib = directory / f"{name}-allocation.dylib"
    for mode in ((), ("--incremental",)):
        allocation_built = run(
            [
                compiler,
                allocation_source,
                "--emit=dylib",
                "-O0",
                "--std",
                stdlib,
                "--runtime-dir",
                runtime_dir,
                "--cc",
                os.environ.get("XTSC_CC", "clang"),
                "--no-cache",
                *mode,
                "-o",
                allocation_dylib,
            ],
            env,
        )
        assert allocation_built.returncode == 0 and allocation_built.stderr == b"", allocation_built
        undefined = run(["nm", "-u", allocation_dylib], env)
        assert undefined.returncode == 0 and undefined.stderr == b"", undefined
        for allocator in (b"_malloc", b"_calloc", b"_realloc", b"_free"):
            assert allocator not in undefined.stdout, (mode, allocator, undefined.stdout)
        for unrelated in (b"_posix_spawn", b"_renameat", b"_readdir", b"_xts_async_"):
            assert unrelated not in undefined.stdout, (mode, unrelated, undefined.stdout)
        exported = run(["nm", "-gU", allocation_dylib], env)
        assert exported.returncode == 0 and not exported.stderr, exported
        assert len(exported.stdout.splitlines()) == 6, exported
    print(f"Verified UTC time API with {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--compiler", type=Path)
    source.add_argument(
        "--bundle",
        type=Path,
        help="verify stage2 and stage3 from a bootstrap bundle",
    )
    parser.add_argument(
        "--stdlib",
        type=Path,
        help="override the standard library used by both compilers",
    )
    parser.add_argument(
        "--runtime-dir",
        type=Path,
        help="override the C runtime used by both compilers",
    )
    args = parser.parse_args()
    if args.compiler is None and args.bundle is None:
        parser.error("one of --compiler or --bundle is required")

    env = dict(os.environ)
    env.pop("XTSC_CACHE_DIR", None)
    with tempfile.TemporaryDirectory(prefix="xts-time-verify-") as temporary:
        directory = Path(temporary)
        env["TMPDIR"] = temporary
        if args.bundle:
            bundle = args.bundle.resolve()
            stage2, stage3 = bundle_compilers(bundle)
            sources = bundle / "sources"
            stdlib = (args.stdlib or sources / "stdlib/std.xts").resolve()
            runtime_dir = (args.runtime_dir or sources / "src").resolve()
            verify(stage2, directory, "stage2", env, stdlib, runtime_dir)
            verify(stage3, directory, "stage3", env, stdlib, runtime_dir)
        else:
            compiler = args.compiler.resolve()
            stdlib = (args.stdlib or ROOT / "stdlib/std.xts").resolve()
            runtime_dir = (args.runtime_dir or ROOT / "src").resolve()
            verify(compiler, directory, "compiler", env, stdlib, runtime_dir)


if __name__ == "__main__":
    main()
