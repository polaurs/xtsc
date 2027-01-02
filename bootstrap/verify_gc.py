#!/usr/bin/env python3
"""Check memory bounds and preserved values in native async and synchronous builds."""

import argparse
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from async_tcp_test import LINK_LIBS, sanitizer_flags, toolchain
from benchmark import windows_peak_bytes
from self_host import WINDOWS, bundle_compilers


MIB = 1024 * 1024
STD_IMPORT = 'import * as std from "std";\n'
MAP_IMPORT = 'import { Map } from "collect";\n'

# Store a live result across iterations to exercise the collector even when
# directly consumed record fields can use caller storage.
CROSS_MODULE = '''type Held = { value: string; };
fn render(index: i32): Held {
  return { value: `request-temporary-allocated-from-helper-${index}` };
}

export fn work(limit: i32): usize {
  let length: usize = 0;
  let previous = render(0);
  for (let index: i32 = 0; index < limit; index++) {
    if (index > 0) { length = length + previous.value.length; }
    previous = render(index);
  }
  if (limit > 0) { length = length + previous.value.length; }
  return length;
}
'''

CROSS_MODULE_MAIN = STD_IMPORT + '''import * as os from "os";
import { work } from "./helper";

fn hold(index: i32): () => string {
  const value = `still-live-${index}`;
  return () => value;
}

async fn retain(): Promise<void> {
  const saved = hold(42);
  await os.sleep(1);
  std.println(saved());
}

async fn churn(): Promise<void> {
  std.println(work(1000000));
}

async fn main(): Promise<void> {
  await os.join(retain(), churn());
}
'''

MAKE_MAP = '''fn make(value: i32): Map<i32, i32> {
  const map = new Map<i32, i32>();
  map.set(value, value);
  return map;
}
'''

DISCARDED_MAPS = STD_IMPORT + MAP_IMPORT + MAKE_MAP + '''
fn mapWithText(index: i32): Map<string, string> {
  const map = new Map<string, string>();
  map.set(`long-key-${index}`, `long-value-${index}`);
  return map;
}

fn work(): i32 {
  const live = mapWithText(38);
  let size: usize = 0;
  for (let index: i32 = 0; index < 500000; index++) {
    const map = make(index);
    if (map.get(index)! != index) { return 1; }
    size = size + map.size;
  }
  std.println(size);
  std.println(live.get("long-key-38")!);
  return 0;
}

async fn main(): Promise<i32> {
  return work();
}
'''

SET_BUCKETS = STD_IMPORT + '''import { Set } from "collect";

fn make(): Set<i32> {
  const keys = new Set<i32>();
  for (let index: i32 = 0; index < 14000; index++) { keys.add(index); }
  return keys;
}

async fn main(): Promise<i32> {
  let size: usize = 0;
  for (let index: i32 = 0; index < 560; index++) {
    const keys = make();
    if (!keys.has(0) || !keys.has(13999)) { return 1; }
    size = size + keys.size;
  }
  std.println(size);
  return 0;
}
'''

SYNC_MAPS = STD_IMPORT + MAP_IMPORT + MAKE_MAP + '''
fn main(): i32 {
  let size: usize = 0;
  for (let index: i32 = 0; index < 10000; index++) {
    size = size + make(index).size;
  }
  for (let index: i32 = 0; index < 10000; index++) {
    const map = new Map<i32, i32>();
    map.set(index, index);
    size = size + map.size;
  }
  std.println(size);
  return 0;
}
'''


def build(compiler, cc, directory, source, name, *, incremental=False, emit_c=False):
    output = directory / (name + ".exe" if WINDOWS and not emit_c else name)
    command = [compiler, source, "--cc", cc, "--release", "-o", output]
    if incremental:
        command.extend(("--incremental", "--verbose", "--cache-dir", directory / "cache"))
    else:
        command.append("--no-cache")
    if emit_c:
        command.append("--emit=c")
    compiled = subprocess.run(command, cwd=directory, capture_output=True, timeout=90)
    assert compiled.returncode == 0, compiled
    if incremental:
        modules = re.search(rb"^xtsc: module objects: 0 hit, (\d+) compiled\r?$", compiled.stderr, re.M)
        assert modules and int(modules[1]) >= 2, compiled
    return output


def wait_peak_bytes(child, timeout):
    if WINDOWS:
        child.wait(timeout=timeout)
        return windows_peak_bytes(child)
    deadline = time.monotonic() + timeout
    while True:
        pid, status, usage = os.wait4(child.pid, os.WNOHANG)
        if pid:
            child.returncode = os.waitstatus_to_exitcode(status)
            return usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024)
        if time.monotonic() >= deadline:
            raise subprocess.TimeoutExpired(child.args, timeout)
        time.sleep(0.01)


def run_with_rss(executable, expected, limit_mib=None, *, env=None):
    with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        with subprocess.Popen([executable], cwd=executable.parent, env=env, stdout=stdout, stderr=stderr) as child:
            try:
                peak_bytes = wait_peak_bytes(child, 60)
            except subprocess.TimeoutExpired:
                child.kill()
                raise
        stdout.seek(0)
        stderr.seek(0)
        output, errors = stdout.read().replace(b"\r\n", b"\n"), stderr.read()
    assert (child.returncode, output, errors) == (0, expected, b""), (executable, child.returncode, output, errors)
    peak_mib = peak_bytes / MIB
    print(f"{executable.name}: peak RSS {peak_mib:.2f} MiB", flush=True)
    if limit_mib is not None:
        assert peak_mib <= limit_mib, f"{executable.name} exceeded {limit_mib} MiB peak RSS"


def verify(compiler, cc, directory, sanitize):
    directory.mkdir()
    (directory / "helper.xts").write_text(CROSS_MODULE)
    cross_module = directory / "cross-module.xts"
    cross_module.write_text(CROSS_MODULE_MAIN)
    # Validate both the allocation loop and a closure held by a suspended task.
    length = sum(len(f"request-temporary-allocated-from-helper-{i}") for i in range(1000000))
    expected = f"{length}\nstill-live-42\n".encode()
    for mode in ("whole", "incremental"):
        native = build(compiler, cc, directory, cross_module, f"cross-module-{mode}",
                       incremental=mode == "incremental")
        run_with_rss(native, expected, limit_mib=48)

    # The sets allocate more than 64 MiB of buckets but only a few arena pages.
    for name, program, output in (
        ("discarded-maps", DISCARDED_MAPS, b"500000\nlong-value-38\n"),
        ("set-buckets", SET_BUCKETS, b"7840000\n"),
    ):
        source = directory / f"{name}.xts"
        source.write_text(program)
        run_with_rss(build(compiler, cc, directory, source, name), output, limit_mib=48)

    sync = directory / "sync-maps.xts"
    sync.write_text(SYNC_MAPS)
    emitted = build(compiler, cc, directory, sync, "sync-maps.c", emit_c=True).read_text()
    # Verify that the fixture uses scoped Maps and excludes the collector from
    # synchronous allocation paths. A wall-clock cutoff would depend on the host.
    assert re.search(r"\bxts_scoped_collection xts_scoped_collection_\d+", emitted)
    assert "#define XTS_GC_COLLECTOR" not in emitted
    run_with_rss(build(compiler, cc, directory, sync, "sync-maps"), b"20000\n")

    if sanitize:
        emitted = build(compiler, cc, directory, cross_module, "cross-module.c", emit_c=True)
        executable = directory / ("cross-module-sanitized.exe" if WINDOWS else "cross-module-sanitized")
        runtime = compiler.parent.parent / "sources/src"
        subprocess.run([cc, *sanitizer_flags(), "-fsanitize-address-use-after-return=never",
                        "-I", runtime, "-I", runtime / "runtime", emitted, *LINK_LIBS,
                        "-o", executable], check=True, timeout=90)
        # A small sanitizer quarantine exposes unreclaimed blocks in peak RSS.
        checked_env = dict(os.environ, ASAN_OPTIONS="quarantine_size_mb=1")
        run_with_rss(executable, expected, limit_mib=80, env=checked_env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    args = parser.parse_args()
    compilers = bundle_compilers(args.bundle.resolve(strict=True))
    cc = toolchain(args.bundle.resolve())
    with tempfile.TemporaryDirectory(prefix="xts-gc-") as temporary:
        for compiler in compilers:
            stage = compiler.parent.name
            print(f"Checking GC with {stage}", flush=True)
            verify(compiler, cc, Path(temporary) / stage, sanitize=stage == "stage2")


if __name__ == "__main__":
    main()
