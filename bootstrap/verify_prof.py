#!/usr/bin/env python3
"""Check prof snapshots and --metrics against real native allocations and handles."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile

from async_tcp_test import LINK_LIBS, check_format, sanitizer_flags, toolchain
from self_host import bundle_compilers

PLAIN = '''import { os } from "std";
fn main(): i32 {
  const text = os.arg(1);
  if (text == null) { return 1; }
  std.println(text);
  return 37;
}
'''

HELPER = '''import { Map } from "collect";
import * as stats from "prof";

type Held = { value: string; };
fn render(i: i32): Held { return { value: `allocated-in-another-module-and-not-retained-${i}` }; }
fn make(): Map<i32, i32> { return new Map<i32, i32>(); }
export fn churn(): boolean {
  let total: usize = 0;
  // Retain a record across each loop edge to force real allocation pressure.
  let previous = render(0);
  for (let i: i32 = 1; i < 150000; i++) {
    total = total + previous.value.length;
    previous = render(i);
  }
  total = total + previous.value.length;
  const start = stats.memory();
  const m = make();
  for (let i: i32 = 0; i < 40000; i++) { m.set(i, i); }
  const end = stats.memory();
  return total > 6000000 && m.size == 40000 && end.objectAllocations == start.objectAllocations + 1
      && end.allocatedBytes > start.allocatedBytes && end.heapUsed <= end.heapCapacity;
}
'''

PROBE = '''import { prof, os, fs, net } from "std";
import { churn } from "./helper";

fn automatic(): boolean {
  const f = fs.createReadableStream("input");
  if (!f.ok) { return false; }
  const alias = f.stream;
  return prof.resources().openFiles == 1;
}

async fn main(): Promise<i32> {
  const initial: prof.MemoryStats = prof.memory();
  const start = std.prof.gc();
  if (initial.rss == 0 || initial.peakRss < initial.rss || start.cycles != 0) { return 1; }
  if (!automatic() || prof.resources().openFiles != 0) { return 2; }
  const f = fs.createReadableStream("input");
  if (!f.ok || prof.resources().openFiles != 1) { return 3; }
  const stream = f.stream;
  const chunk = await stream.read(3);
  if (!chunk.ok || chunk.data.length != 3 || prof.resources().pendingFileTransfers != 0) { return 4; }
  if (!fs.close(stream).ok || prof.resources().openFiles != 0) { return 5; }
  const bound = net.listen(net.ipv4(127, 0, 0, 1, 0));
  if (!bound.ok || prof.resources().openSockets != 1) { return 6; }
  if (!net.close(bound.listener).ok || prof.resources().openSockets != 0) { return 7; }
  if (!churn()) { return 8; }
  const after = prof.gc();
  const memory = prof.memory();
  await os.sleep(1);
  if (after.cycles == 0 || after.reclaimedBytes == 0 || after.pauseNanos == 0) { return 9; }
  if (memory.allocatedBytes < 12000000 || memory.heapUsed > memory.heapCapacity) { return 10; }
  std.println(memory.allocatedBytes);
  std.println(after.cycles);
  std.println(after.reclaimedBytes);
  std.println(after.pauseNanos);
  return 0;
}
'''

SCOPED = '''fn main(): i32 {
  const before = std.prof.memory();
  for (let i: i32 = 0; i < 100; i++) {
    const map = new std.collect.Map<i32, i32>();
    for (let j: i32 = 0; j < 1000; j++) { map.set(j, j); }
    if (map.size != 1000) { return 1; }
  }
  const after = std.prof.memory();
  if (before.heapUsed != after.heapUsed || before.heapCapacity != after.heapCapacity) { return 2; }
  if (after.allocatedBytes <= before.allocatedBytes || after.objectAllocations != 0) { return 3; }
  return 0;
}
'''

ZERO_GC = dict(cycles=0, reclaimedBytes=0, pauseNanos=0)
ZERO_RESOURCES = dict(openFiles=0, openSockets=0, pendingFileTransfers=0)


def verify(compiler, bundle, root, sanitize):
    def run(*args, status=0):
        result = subprocess.run(args, cwd=root, capture_output=True, timeout=90)
        assert result.returncode == status, (args, result.returncode, result.stdout[:500], result.stderr[:1200])
        return result

    def metrics(result):
        assert len(result.stderr.splitlines()) == 1, result.stderr[:500]
        report = json.loads(result.stderr)
        assert set(report) == {"memory", "gc", "resources"}
        memory = report["memory"]
        assert 0 < memory["rss"] <= memory["peakRss"]
        assert 0 <= memory["heapUsed"] <= memory["heapCapacity"]
        assert report["resources"] == ZERO_RESOURCES
        return report

    example = bundle / "sources/examples/prof.xts"
    check_format(compiler, example, root)
    demo = run(compiler, "run", example)
    assert not demo.stderr
    # v85 inlines this nonescaping 3-byte Buffer. Older bundles allocate
    # two UTF-16 storage units, including the padding byte.
    allocated = 0 if example.with_name("buffer-return.xts").is_file() else 4
    expected = rf"buffer bytes = 3\nallocated bytes = {allocated}\nrss = [1-9]\d*\ngc cycles = 0\nopen files = 0\n"
    assert re.fullmatch(expected.encode(), demo.stdout), demo.stdout
    entry, exe, generated = root / "entry.xts", root / "program.exe", root / "entry.c"
    (root / "input").write_bytes(b"abc")
    (root / "helper.xts").write_text(HELPER)
    entry.write_text(PLAIN)
    for flags in ([], ["--incremental"]):
        cache = root / ("split" if flags else "whole")
        for enabled, state in [(False, "miss"), (True, "miss"), (True, "hit"), (False, "hit")]:
            options = ["--metrics"] if enabled else []
            build = run(compiler, entry, *flags, *options, "--cache-dir", cache, "--verbose", "-o", exe)
            assert f"C/ABI cache {state}".encode() in build.stderr, build.stderr
            result = run(exe, "--metrics", status=37)
            assert result.stdout == b"--metrics\n"
            if enabled:
                assert metrics(result)["gc"] == ZERO_GC
            else:
                assert not result.stderr
    result = run(compiler, "run", entry, "--metrics", "--", "from run", status=37)
    assert result.stdout == b"from run\n" and metrics(result)["gc"] == ZERO_GC
    assert not run(compiler, "run", entry, "--", "--metrics", status=37).stderr
    for flags in (["--check", "--json"], ["--emit=header"], ["--emit=obj"], ["--emit=dylib"]):
        invalid = run(compiler, entry, "--metrics", *flags, status=2)
        assert b"invalid_arguments" in invalid.stdout
    entry.write_text('import { prof } from "std";\n' + PLAIN)
    run(compiler, entry, "--emit=c", "-o", generated)
    assert "runtime/prof." not in generated.read_text()
    entry.write_text("fn main(): void { const m = std.prof.memory(); m.rss = 1; }")
    invalid = run(compiler, entry, "--check", "--json", status=1)
    assert json.loads(invalid.stdout)["diagnostics"][0]["code"] == "invalid_assignment"
    entry.write_text(SCOPED)
    report = metrics(run(compiler, "run", entry, "--metrics"))
    assert report["gc"] == ZERO_GC and report["memory"]["heapCapacity"] == 0
    entry.write_text(PROBE)
    for flags in ([], ["--incremental"]):
        run(compiler, entry, *flags, "--release", "--metrics", "-o", exe)
        result = run(exe)
        report = metrics(result)
        allocated, cycles, reclaimed, pause = map(int, result.stdout.splitlines())
        assert report["memory"]["allocatedBytes"] == allocated
        assert report["gc"] == dict(cycles=cycles, reclaimedBytes=reclaimed, pauseNanos=pause)
    if sanitize:
        # The conservative stack scanner deliberately skips ASan fake stacks.
        native = bundle / "sources/src"
        for source in (SCOPED, PROBE.replace("if (after.cycles == 0 || after.reclaimedBytes == 0 || after.pauseNanos == 0) { return 9; }", "")):
            entry.write_text(source)
            run(compiler, entry, "--metrics", "--emit=c", "-o", generated)
            run(toolchain(bundle), *sanitizer_flags(), "-I", native, "-I", native / "runtime",
                generated, *LINK_LIBS, "-o", exe)
            metrics(run(exe))
    print(f"{compiler.parent.name}: prof, scoped collections, GC, resources, metrics and cache isolation passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("requires Python assertions enabled")
    bundle = args.bundle.resolve(strict=True)
    for compiler in bundle_compilers(bundle):
        with tempfile.TemporaryDirectory(prefix="xts prof ") as directory:
            verify(compiler, bundle, Path(directory).resolve(), args.sanitize)
