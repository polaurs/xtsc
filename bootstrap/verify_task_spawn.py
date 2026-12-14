#!/usr/bin/env python3
"""Verify language-level task submission and asynchronous waits."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from bootstrap import ROOT
from self_host import bundle_compilers


WORKER = """fn box(value: u32): v_object {
  const label = `worker=${value}`;
  return { value: value, label: label };
}

export fn compute(first: u32, second: u32): u32 {
  const boxed = box(first);
  if (boxed.label as string).length == 0 { return 0; }
  return ((boxed.value as number) as u32) * 10 + second;
}
"""

ENTRY = """import * as os from "os";
import * as std from "std";
import * as run from "task";
import * as worker from "./worker";

fn argument(value: u32): u32 {
  std.println(value);
  return value;
}

async fn forward(): Promise<u32> {
  const first = (run.spawn((worker.compute), argument(1), argument(2)));
  let result: u32 = 0;
  if true {
    await os.sleep(0);
    const inside = await(first);
    result = inside;
  }
  const repeated = await first;
  if repeated != result { return 0; }
  return repeated;
}

async fn main(): Promise<i32> {
  const second = run.spawn(worker.compute, argument(3), argument(4));
  const first = await forward();
  const result = await second;
  std.println(first + result);
  if first != 12 || result != 34 { return 1; }
  return 0;
}
"""

PARALLEL = """import * as os from "os";
import * as std from "std";
import { spawn } from "task";

declare fn nativeArm(): void from "task_probe_arm";
declare fn nativeArrive(value: i32): i32 from "task_probe_arrive";
declare fn nativeReady(): boolean from "task_probe_ready";
declare fn nativeRelease(): void from "task_probe_release";
declare fn nativeDrain(): void from "task_probe_drain";

fn arm(): void { unsafe(() => { nativeArm(); }); }
fn arrive(value: i32): i32 { unsafe(() => { return nativeArrive(value); }); }
fn ready(): boolean { unsafe(() => { return nativeReady(); }); }
fn release(): void { unsafe(() => { nativeRelease(); }); }
fn drain(): void { unsafe(() => { nativeDrain(); }); }

async fn main(): Promise<i32> {
  arm();
  const a = spawn(arrive, 19);
  const b = spawn(arrive, 23);
  while (!ready()) { await os.sleep(1); }
  await os.sleep(1);
  release();
  const left = await a;
  const right = await b;
  std.println(left + right);
  spawn(drain);
  if left != 19 || right != 23 { return 1; }
  return 0;
}
"""

# Neither worker can return until the original event loop advances a timer.
# Checking real pthread identities makes scheduler aliases insufficient.
PARALLEL_NATIVE = r"""#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t changed = PTHREAD_COND_INITIALIZER;
static pthread_t loop_thread, first_worker;
static unsigned arrivals;
static bool released;
static atomic_bool drained;

static void verify_drain(void) {
  assert(atomic_load_explicit(&drained, memory_order_relaxed));
  puts("drained");
}

void task_probe_arm(void) {
  loop_thread = pthread_self();
  assert(atexit(verify_drain) == 0);
}

int32_t task_probe_arrive(int32_t value) {
  assert(!pthread_equal(loop_thread, pthread_self()));
  assert(pthread_mutex_lock(&lock) == 0);
  if (arrivals == 0) first_worker = pthread_self();
  else assert(arrivals == 1 && !pthread_equal(first_worker, pthread_self()));
  ++arrivals;
  struct timespec deadline;
  assert(clock_gettime(CLOCK_REALTIME, &deadline) == 0);
  deadline.tv_sec += 10;
  while (!released) assert(pthread_cond_timedwait(&changed, &lock, &deadline) == 0);
  assert(arrivals == 2);
  assert(pthread_mutex_unlock(&lock) == 0);
  return value;
}

bool task_probe_ready(void) {
  assert(pthread_equal(loop_thread, pthread_self()));
  assert(pthread_mutex_lock(&lock) == 0);
  const bool ready = arrivals == 2;
  assert(pthread_mutex_unlock(&lock) == 0);
  return ready;
}

void task_probe_release(void) {
  assert(pthread_equal(loop_thread, pthread_self()));
  assert(pthread_mutex_lock(&lock) == 0);
  assert(arrivals == 2);
  released = true;
  assert(pthread_cond_broadcast(&changed) == 0);
  assert(pthread_mutex_unlock(&lock) == 0);
}

void task_probe_drain(void) {
  struct timespec remain = {.tv_nsec = 25000000};
  while (nanosleep(&remain, &remain) != 0) assert(errno == EINTR);
  atomic_store_explicit(&drained, true, memory_order_relaxed);
}
"""


MIGRATION_WORKER = """import { sleep } from "os";

declare fn nativeBefore(): void from "task_timer_before";
declare fn nativeAfter(): void from "task_timer_after";
declare fn nativeGate(): void from "task_timer_gate";
declare fn nativeOccupy(): void from "task_timer_occupy";
declare fn nativeQueued(): void from "task_timer_queued";
declare fn nativeDrained(): void from "task_timer_drained";

fn before(): void { unsafe(() => { nativeBefore(); }); }
fn after(): void { unsafe(() => { nativeAfter(); }); }
fn drained(): void { unsafe(() => { nativeDrained(); }); }
export fn gate(): void { unsafe(() => { nativeGate(); }); }
export fn occupy(): void { unsafe(() => { nativeOccupy(); }); }
export fn queued(): void { unsafe(() => { nativeQueued(); }); }

fn useLocalText(value: i32): i32 {
  const text = `worker=${value}`;
  if text.length == 0 { return 0; }
  return value;
}

export async fn migrate(value: i32): Promise<i32> {
  let total = useLocalText(value);
  before();
  await sleep(20);
  after();
  for (let i: u32 = 0; i < 2; i++) {
    await sleep(0);
    total = total + useLocalText(1);
  }
  return total;
}

export async fn delayed(value: i32): Promise<i32> {
  await sleep(1);
  return value;
}

export async fn detach(): Promise<void> {
  await sleep(2);
  drained();
}
"""

MIGRATION_ENTRY = """import * as std from "std";
import { spawn } from "task";
import * as worker from "./timer-worker";

async fn main(): Promise<i32> {
  const migration = spawn(worker.migrate, 40);
  const gate = spawn(worker.gate);
  (spawn(worker.occupy));
  worker.queued();
  const result = await migration;
  const again = await migration;
  await gate;
  const overlapping = spawn(worker.delayed, 40);
  const direct = await worker.delayed(2);
  const fromPool = await overlapping;
  spawn(worker.detach);
  std.println(result);
  if again != 42 || result != 42 || fromPool + direct != 42 { return 1; }
  return 0;
}
"""

# One pthread enters the task's first step while the other stays in the gate.
# The first pthread must take the queued blocker before the timer can resume.
MIGRATION_NATIVE = r"""#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <time.h>

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t changed = PTHREAD_COND_INITIALIZER;
static pthread_t former;
static bool entered, queued, gate_ready, occupied, migrated, drained;
static uint64_t started;

static uint64_t monotonic_ns(void) {
  struct timespec t;
  assert(clock_gettime(CLOCK_MONOTONIC, &t) == 0);
  return (uint64_t)t.tv_sec * UINT64_C(1000000000) + (uint64_t)t.tv_nsec;
}

static void notify(void) { assert(pthread_cond_broadcast(&changed) == 0); }

static void wait_for(const bool *ready) {
  struct timespec limit;
  assert(clock_gettime(CLOCK_REALTIME, &limit) == 0);
  limit.tv_sec += 10;
  while (!*ready) assert(pthread_cond_timedwait(&changed, &lock, &limit) == 0);
}

static void verify_end(void) { assert(migrated && drained); }

void task_timer_queued(void) {
  assert(atexit(verify_end) == 0);
  assert(pthread_mutex_lock(&lock) == 0);
  queued = true;
  notify();
  assert(pthread_mutex_unlock(&lock) == 0);
}

void task_timer_before(void) {
  assert(pthread_mutex_lock(&lock) == 0);
  assert(!entered);
  former = pthread_self();
  entered = true;
  notify();
  wait_for(&queued);
  wait_for(&gate_ready);
  started = monotonic_ns();
  assert(pthread_mutex_unlock(&lock) == 0);
}

void task_timer_gate(void) {
  assert(pthread_mutex_lock(&lock) == 0);
  wait_for(&entered);
  assert(!pthread_equal(pthread_self(), former));
  gate_ready = true;
  notify();
  wait_for(&occupied);
  assert(pthread_mutex_unlock(&lock) == 0);
}

void task_timer_occupy(void) {
  assert(pthread_mutex_lock(&lock) == 0);
  assert(pthread_equal(pthread_self(), former));
  occupied = true;
  notify();
  wait_for(&migrated);
  assert(pthread_mutex_unlock(&lock) == 0);
}

void task_timer_after(void) {
  assert(pthread_mutex_lock(&lock) == 0);
  assert(occupied && !migrated && !pthread_equal(pthread_self(), former));
  assert(monotonic_ns() - started >= UINT64_C(20000000));
  migrated = true;
  notify();
  assert(pthread_mutex_unlock(&lock) == 0);
}

void task_timer_drained(void) { drained = true; }
"""


SCOPES = """import * as os from "os";
import * as std from "std";
import { spawn } from "task";

type Choice = { skip: true; } | { skip: false; };

fn echo(value: u32): u32 { return value; }

async fn exercise(): Promise<u32> {
  const job = spawn(echo, 7);
  const before = await job;
  if before != 7 { return 1; }
  for (let i: u32 = 0; i < 4; i++) {
    const tick = spawn(echo, i);
    if i == 0 {
      const job = spawn(echo, 11);
      await os.sleep(0);
      const inner = await job;
      if inner != 11 { return 2; }
      continue;
    } else {
      const sibling = spawn(echo, 13);
      const inner = await sibling;
      if inner != 13 { return 3; }
    }
    if i == 1 {
      const choice: Choice = { skip: true };
      switch (choice.skip) {
        case true: {
          const skip = spawn(echo, 14);
        }
        case false: {}
      }
      continue;
    }
    const index = await tick;
    if index != i { return 4; }
    if i == 2 {
      const stop = spawn(echo, 15);
      const signal = await stop;
      if signal != 15 { return 5; }
      break;
    }
  }
  if const fast = spawn(echo, 17); before == 7 {
    const number = await fast;
    if number != 17 { return 6; }
  }
  let repeat: u32 = 0;
  for (const init = spawn(echo, 18); repeat < 2; repeat++) {
    const value = await init;
    if value != 18 { return 8; }
    if repeat == 0 { continue; }
    break;
  }
  const ignored = spawn(echo, 19);
  spawn(echo, 21);
  return await job;
}

async fn main(): Promise<i32> {
  for (let i: u32 = 0; i < 128; i++) {
    const result = await exercise();
    if result != 7 { return 1; }
  }
  std.println(42);
  return 0;
}
"""

SOAK = """import * as std from "std";
import { spawn } from "task";

fn plusOne(value: usize): usize { return value + 1; }

async fn main(): Promise<i32> {
  let total: usize = 0;
  for (let i: usize = 0; i < __SUBMISSIONS__; i = i + 4) {
    const a = spawn(plusOne, i);
    const b = spawn(plusOne, i + 1);
    const c = spawn(plusOne, i + 2);
    const d = spawn(plusOne, i + 3);
    const first = await a;
    const second = await b;
    const third = await c;
    const fourth = await d;
    const again = await a;
    if again != first { return 1; }
    total = total + first + second + third + fourth;
  }
  std.println(total);
  return 0;
}
"""

# These counters are compiled only into a temporary copy of the runtime. They
# track frames even after the loop drops its handle while a worker still owns it.
FRAME_COUNTERS = r"""
#include <stdio.h>
#include <sys/resource.h>

static atomic_size_t probe_live, probe_peak;
static size_t probe_allocations;

static void probe_report(void) {
  struct rusage usage;
  if (getrusage(RUSAGE_SELF, &usage) != 0) abort();
  fprintf(stderr, "%zu %zu %zu %ld\n", probe_allocations, atomic_load(&probe_peak),
          atomic_load(&probe_live), usage.ru_maxrss);
}

static void *probe_allocate(size_t size) {
  if (probe_allocations == 0 && atexit(probe_report) != 0) abort();
  const char *fail = getenv("XTS_TEST_TASK_ALLOC_FAIL_AT");
  if (fail != NULL && probe_allocations + 1 == strtoul(fail, NULL, 10)) return NULL;
  void *pointer = calloc(1, size);
  if (pointer == NULL) return NULL;
  ++probe_allocations;
  const size_t live = atomic_fetch_add(&probe_live, 1) + 1;
  if (atomic_load(&probe_peak) < live) atomic_store(&probe_peak, live);
  return pointer;
}

static void probe_free(void *pointer) {
  if (atomic_fetch_sub(&probe_live, 1) == 0) abort();
  free(pointer);
}
"""


TASK = 'import { spawn } from "task";\n'
SCALAR = "fn compute(value: u32): u32 { return value; } "


def async_main(body):
    return f"async fn main(): Promise<void> {{ {body} }}\n"


NEGATIVES = (
    (SCALAR + "fn main(): void { const h = spawn(compute, 1); }", "invalid_task_spawn_context"),
    (SCALAR + async_main("let h = spawn(compute, 1);"), "invalid_task_spawn_context"),
    (SCALAR + async_main("await spawn(compute, 1);"), "invalid_task_spawn_context"),
    (SCALAR + async_main("const h = spawn(compute, 1); const alias = h;"),
     "invalid_task_handle_usage"),
    (SCALAR + "fn id<T>(value: T): T { return value; } " +
     async_main("const h = spawn(compute, 1); id(h);"), "invalid_task_handle_usage"),
    (SCALAR + async_main("const f = compute; const h = spawn(f, 1);"), "invalid_task_spawn_target"),
    ("fn compute<T>(value: T): T { return value; } " + async_main("spawn(compute, 1);"),
     "invalid_task_spawn_target"),
    ("declare fn compute(value: u32): u32; " + async_main("spawn(compute, 1);"),
     "invalid_task_spawn_target"),
    ("fn compute(value: string): void {} " + async_main('spawn(compute, "text");'),
     "invalid_task_spawn_target"),
    ("fn compute(data: Slice<u8>): void {} " + async_main("spawn(compute, [1]);"),
     "invalid_task_spawn_target"),
    ("fn compute(): string { return \"text\"; } " + async_main("spawn(compute);"),
     "invalid_task_spawn_target"),
    (SCALAR + async_main("spawn(compute, false);"), "argument_type"),
    (SCALAR + async_main("spawn(compute);"), "argument_count"),
    (SCALAR + async_main("const value: u32 = 1; await value;"), "unsupported_await"),
)

TIMER_NEGATIVES = (
    ('async fn helper(): Promise<void> {} async fn worker(): Promise<void> { await helper(); } '
     + async_main("spawn(worker);"), "invalid_task_worker_body"),
    ('fn sync(): void {} async fn worker(): Promise<void> { spawn(sync); } '
     + async_main("spawn(worker);"), "invalid_task_worker_body"),
    (async_main("spawn(main);"), "invalid_task_spawn_target"),
)


def instrument_runtime(source_root, work):
    runtime = work / "instrumented"
    shutil.copytree(source_root / "src/runtime", runtime / "runtime")
    file = runtime / "runtime/parallel_task.c"
    c = file.read_text(encoding="utf-8")
    for old, new in (
        ('#include <unistd.h>\n', '#include <unistd.h>\n' + FRAME_COUNTERS),
        ('xts_parallel_task *task = calloc(1, size);', 'xts_parallel_task *task = probe_allocate(size);'),
        ('free(task);', 'probe_free(task);'),
    ):
        assert c.count(old) == 1, old
        c = c.replace(old, new)
    file.write_text(c, encoding="utf-8")
    return runtime


def verify_lifetime(invoke, work, source_root, retained):
    runtime = instrument_runtime(source_root, work)
    entry, executable = work / "lifetime.xts", work / "lifetime"

    def build(source, incremental=False):
        entry.write_text(source, encoding="utf-8")
        mode = ("--incremental", "--verbose", "--cache-dir", work / "lifetime-cache") if incremental else ("--no-cache",)
        compiled = invoke(entry, "--release", "--runtime-dir", runtime, "-o", executable, *mode)
        if incremental:
            assert "0 hit" in compiled.stderr and "compiled" in compiled.stderr, compiled

    def measure(workers, expected, *, fail_at=None):
        env = {**os.environ, "XTS_TASK_WORKERS": str(workers)}
        env.pop("XTS_TEST_TASK_ALLOC_FAIL_AT", None)
        if fail_at is not None:
            env["XTS_TEST_TASK_ALLOC_FAIL_AT"] = str(fail_at)
        result = subprocess.run([executable], cwd=work, env=env, capture_output=True, text=True, timeout=90)
        assert (result.returncode, result.stdout) == (70 if fail_at is not None else 0, expected), result
        lines = result.stderr.splitlines()
        if fail_at is not None:
            assert lines[:-1] == ["xts async: could not allocate task frame"], result
        else:
            assert len(lines) == 1, result
        allocations, peak, remaining, rss = map(int, lines[-1].split())
        assert remaining == 0, result
        return {"submissions": allocations, "peakFrames": peak,
                "peakRssBytes": rss * (1 if sys.platform == "darwin" else 1024)}

    build(SCOPES, incremental=True)
    scope = measure(1, "42\n")
    assert scope["submissions"] == 128 * 13, scope
    if not retained:
        assert scope["peakFrames"] <= 12, scope
    failed = measure(1, "", fail_at=4)
    assert failed["submissions"] == 3, failed

    samples = []
    for count in (100_000, 1_000_000):
        build(SOAK.replace("__SUBMISSIONS__", str(count)))
        sample = measure(4, f"{count * (count + 1) // 2}\n")
        assert sample["submissions"] == count, sample
        if retained:
            assert sample["peakFrames"] == count, sample
        else:
            # Four handles in this batch and up to four callbacks finishing a
            # previous batch after publishing its results.
            assert 4 <= sample["peakFrames"] <= 8, sample
        samples.append(sample)
    if not retained:
        assert samples[1]["peakRssBytes"] <= samples[0]["peakRssBytes"] + 8 * 1024 * 1024, samples
    for sample in samples:
        print(f"{sample['submissions']:,} submissions, four workers: {sample['peakFrames']} peak frames, "
              f"{sample['peakRssBytes'] / (1024 * 1024):.2f} MiB peak RSS", flush=True)
    return {"scope": scope, "allocationFailure": failed, "fourWorkers": samples}


def verify(compiler, source_root, work, bundled, compare_retained):
    cc = os.environ.get("XTSC_CC", "clang")
    resources = ["--cc", cc]
    if not bundled:
        resources.extend(("--std", source_root / "stdlib/std.xts", "--runtime-dir", source_root / "src"))

    def invoke(*args, status=0):
        process = subprocess.run(
            [compiler, *resources, *args], cwd=work, capture_output=True, text=True, timeout=45,
        )
        assert process.returncode == status, (args, process)
        return process

    def execute(binary, workers, expected, status=0):
        result = subprocess.run(
            [binary], cwd=work, env={**os.environ, "XTS_TASK_WORKERS": str(workers)},
            capture_output=True, text=True, timeout=15,
        )
        assert (result.returncode, result.stdout) == (status, expected), result
        if status == 0:
            assert result.stderr == "", result
        return result

    entry = work / "main.xts"
    (work / "worker.xts").write_text(WORKER, encoding="utf-8")
    entry.write_text(ENTRY, encoding="utf-8")
    check = json.loads(invoke(entry, "--check", "--json").stdout)
    assert check["success"] and ": Task<u32>" in {hint["label"] for hint in check["hints"]}, check
    binary = work / "tasks"
    invoke(entry, "--release", "--no-cache", "-o", binary)
    for workers in (1, 2):
        execute(binary, workers, "3\n4\n1\n2\n46\n")
    assert "could not initialize task scope" in execute(binary, 0, "", status=70).stderr

    flags = ("--release", "--incremental", "--verbose", "--cache-dir", work / "cache", "-o", binary)
    assert "0 hit" in invoke(entry, *flags).stderr
    execute(binary, 2, "3\n4\n1\n2\n46\n")
    assert "0 compiled" in invoke(entry, *flags).stderr

    native_source = work / "barrier.c"
    native_object = work / "barrier.o"
    native_source.write_text(PARALLEL_NATIVE, encoding="utf-8")
    subprocess.run(
        [cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic", "-O2",
         "-pthread", "-c", native_source, "-o", native_object],
        cwd=work, check=True, timeout=30,
    )
    entry.write_text(PARALLEL, encoding="utf-8")
    invoke(entry, "--release", "--no-cache", "--link", native_object, "-o", binary)
    execute(binary, 2, "42\ndrained\n")

    timer_example = source_root / "examples/task-async.xts"
    negatives = NEGATIVES + (TIMER_NEGATIVES if timer_example.is_file() else (
        ("async fn compute(): Promise<void> {} " + async_main("spawn(compute);"), "invalid_task_spawn_target"),
    ))
    if timer_example.is_file() and not (source_root / "examples/task-io.xts").is_file():
        negatives += (('async fn worker(): Promise<void> { const bytes: Array<u8, 1> = [0]; } '
                       + async_main("spawn(worker);"), "invalid_task_worker_body"),)
    for source, code in negatives:
        entry.write_text(TASK + source + "\n", encoding="utf-8")
        result = json.loads(invoke(entry, "--check", "--json", status=1).stdout)
        assert not result["success"] and result["diagnostics"][0]["code"] == code, (source, result)

    if timer_example.is_file():
        invoke(timer_example, "--release", "--no-cache", "-o", binary)
        execute(binary, 1, "42\n")
        (work / "timer-worker.xts").write_text(MIGRATION_WORKER, encoding="utf-8")
        entry.write_text(MIGRATION_ENTRY, encoding="utf-8")
        native_source.write_text(MIGRATION_NATIVE, encoding="utf-8")
        subprocess.run(
            [cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic", "-O2",
             "-pthread", "-c", native_source, "-o", native_object],
            cwd=work, check=True, timeout=30,
        )
        invoke(entry, "--release", "--no-cache", "--link", native_object, "-o", binary)
        execute(binary, 2, "42\n")
        migration_flags = ("--release", "--incremental", "--verbose", "--cache-dir", work / "timer-cache",
                           "--link", native_object, "-o", binary)
        assert "0 hit" in invoke(entry, *migration_flags).stderr
        execute(binary, 2, "42\n")
        assert "0 compiled" in invoke(entry, *migration_flags).stderr
        print(f"{compiler.parent.name}: XTS timer frames released their worker and resumed on a different pthread",
              flush=True)

        # A failure after a detached worker suspends must reach the root, even
        # if the root body and its event loop have already returned.
        runtime = work / "failed-timers"
        shutil.copytree(source_root / "src/runtime", runtime / "runtime")
        scheduler = runtime / "runtime/task_scheduler.c"
        original = scheduler.read_text(encoding="utf-8")
        allocation = "realloc(scheduler->timers, capacity * sizeof(*heap))"
        assert original.count(allocation) == 1, allocation
        scheduler.write_text(original.replace(allocation, "NULL"), encoding="utf-8")
        entry.write_text(TASK + 'import { sleep } from "os";\n'
                         + "async fn worker(): Promise<void> { await sleep(1); }\n"
                         + async_main("spawn(worker);"), encoding="utf-8")
        invoke(entry, "--release", "--no-cache", "--runtime-dir", runtime, "-o", binary)
        failure = execute(binary, 2, "", status=70)
        assert failure.stderr == "xts async: task scheduler failed\n", failure

    header = (source_root / "src/runtime/parallel_task.h").read_text(encoding="utf-8")
    if compare_retained or "xts_parallel_release" in header:
        return verify_lifetime(invoke, work, source_root, compare_retained)
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--bundle", type=Path)
    mode.add_argument("--compiler", type=Path)
    parser.add_argument("--compare-retained", action="store_true", help="measure the retained-frame baseline")
    parser.add_argument("--output", type=Path, help="write allocation and RSS metrics as JSON")
    args = parser.parse_args()
    bundle = args.bundle.resolve() if args.bundle else None
    source_root = bundle / "sources" if bundle else ROOT
    compilers = bundle_compilers(bundle) if bundle else (args.compiler.resolve(),)
    results = {}
    for compiler in compilers:
        with tempfile.TemporaryDirectory(prefix="xts-task-spawn-") as directory:
            results[compiler.parent.name] = verify(
                compiler, source_root, Path(directory).resolve(), bundle is not None, args.compare_retained,
            )
        print(f"{compiler.parent.name}: task handles, two pthread workers, responsive timer, and drain passed")
    if args.output:
        args.output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
