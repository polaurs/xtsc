#!/usr/bin/env python3
"""Exercise frame storage reuse and task releases across suspension and control flow."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from async_tcp_test import LINK_LIBS, check_format, sanitizer_flags, toolchain
from self_host import WINDOWS, bundle_compilers
from verify_task_spawn import instrument_runtime

LOOPS = """import { os, task } from "std";
async fn loop(n: usize): Promise<usize> {
  let outer: Array<u8, 16>;
  outer[0] = 42;
  let total: usize = 0;
  for (let i: usize = 0; i < n; i++) {
    total = total + (outer[0] as usize);
    let mid: Array<u8, 16>;
    mid[0] = 23;
    for (let j: usize = 0; j < 3; j++) {
      total = total + (mid[0] as usize);
      let inside: Array<u8, 16>;
      inside[0] = 5;
      if (j == 1) {
        await os.sleep(0);
        continue;
      }
      await os.sleep(0);
      total = total + (inside[0] as usize);
    }
  }
  let after: Array<u8, 16>;
  after[0] = 3;
  await os.sleep(0);
  return total + (after[0] as usize);
}
async fn main(): Promise<void> {
  const a = task.spawn(loop, 5);
  const b = await loop(4);
  const result = await a;
  std.println(b);
  std.println(result);
}
"""

# The array from the first phase overlaps both later arrays. Reusing
# the second array is safe, but the third must start zeroed on each entry.
OVERLAP = """import { os, task } from "std";
async fn work(n: u8): Promise<u8> {
  let keep: Array<u8, 65536>;
  keep[5] = n;
  let previous: Array<u8, 65536>;
  previous[5] = 7;
  await os.sleep(0);
  const saved = previous[5];
  let current: Array<u8, 65536>;
  if (current[5] != 0) { return 0; }
  current[5] = saved;
  await os.sleep(0);
  return keep[5] + current[5];
}
async fn main(): Promise<void> {
  const a = task.spawn(work, 4);
  const b = task.spawn(work, 5);
  const x = await a;
  const y = await b;
  const again = await ((a));
  std.println(x + y + again);
}
"""

BRANCH = """import { os, task } from "std";
async fn body(n: i32): Promise<i32> {
  const before = n + 2;
  let sum = before;
  if (n == 0) {
    const temporary = n + 1;
    sum = sum + temporary;
    await os.sleep(0);
  } else {
    await os.sleep(0);
    sum = sum + 2;
  }
  const after = sum + 3;
  return after;
}
async fn main(): Promise<void> {
  const h = task.spawn(body, 1);
  const x = await body(0);
  const y = await h;
  std.println(x + y);
}
"""

FILE = """import { fs, task } from "std";
import { FileStream } from "fs";
async fn copy(input: FileStream, output: FileStream): Promise<boolean> {
  let a: Array<u8, 256>;
  const first = await fs.readAsync(input, a);
  if (!first.ok || first.bytesRead != 256) { return false; }
  const write = await fs.writeAsync(output, a);
  if (!write.ok) { return false; }
  let b: Array<u8, 256>;
  const second = await fs.readAsync(input, b);
  if (!second.ok || second.bytesRead != 1 || b[255] != 0) { return false; }
  const last = await fs.writeAsync(output, b, second.bytesRead);
  return last.ok;
}
async fn main(): Promise<i32> {
  const input = fs.createReadableStream("source");
  const output = fs.createWritableStream("copy");
  if (!input.ok || !output.ok) { return 1; }
  const job = task.spawn(copy, input.stream, output.stream);
  const ok = await job;
  if (!fs.close(input.stream).ok || !ok) { return 2; }
  if (!fs.commit(output.stream).ok) { return 3; }
  return 0;
}
"""


def workload(source, count, batch):
    """Each job is awaited twice. In batch mode all jobs coexist before the first wait."""
    prefix, marker, _ = source.partition("async fn main()")
    assert marker and prefix.count("await os.sleep(1)") == 2
    lines = [prefix.replace("os.sleep(1)", "os.sleep(0)"), "async fn main(): Promise<void> {", "  let sum: usize = 0;"]
    pending = []
    for i in range(count):
        lines.append(f"  const job{i} = task.spawn(phases, 40);")
        group = [f"  const a{i} = await job{i};", f"  const b{i} = await ((job{i}));",
                 f"  sum = sum + (a{i} as usize) + (b{i} as usize);"]
        (pending if batch else lines).extend(group)
    return "\n".join(lines + pending + ["  std.println(sum);", "}", ""])


def probe(compiler, bundle, work, source, count, batch, workers=1):
    """A separate instrumented build observes actual allocation sizes and ownership."""
    runtime = instrument_runtime(bundle / "sources", work)
    path = runtime / "runtime/parallel_task.c"
    text = path.read_text()
    marker = "  ++probe_allocations;"
    assert text.count(marker) == 1
    path.write_text(text.replace(marker, '  if (!probe_allocations) fprintf(stderr, "%zu ", size);\n' + marker))
    entry = work / "probe.xts"
    entry.write_text(workload(source, count, batch))
    exe = work / "probe"
    subprocess.run([compiler, entry, "--release", "--no-cache", "--runtime-dir", runtime, "-o", exe],
                   cwd=work, capture_output=True, check=True, timeout=90)
    result = subprocess.run([exe], cwd=work, capture_output=True, check=True, timeout=30,
                            env=dict(os.environ, XTS_TASK_WORKERS=str(workers)))
    assert result.stdout == f"{82 * count}\n".encode(), result
    size, allocations, peak, left, _ = map(int, result.stderr.split())
    assert allocations == count and left == 0, result
    return dict(frameBytes=size, submissions=allocations, peakFrames=peak, finalFrames=left)


def verify(compiler, bundle, work, sanitize):
    def run(*args, workers=1):
        env = dict(os.environ, ASAN_OPTIONS="detect_stack_use_after_return=1", XTS_TASK_WORKERS=str(workers))
        r = subprocess.run(args, cwd=work, env=env, timeout=90, capture_output=True)
        assert r.returncode == 0, (args, r.returncode, r.stdout[:700], r.stderr[:1200])
        return r

    def check(expected, workers):
        output = run(exe, workers=workers)
        stats = json.loads(output.stderr)
        assert output.stdout == expected and not any(stats["resources"].values()), output
        if expected == b"":
            assert (work / "copy").read_bytes() == data
            (work / "copy").unlink()

    data = bytes(range(256)) + b"!"
    (work / "source").write_bytes(data)
    example = bundle / "sources/examples/async-lifetime.xts"
    check_format(compiler, example, work)
    code = example.read_text()
    entry, exe, emitted = work / "main.xts", work / "test.exe", work / "test.c"
    for name, source, output in [
        ("phases", code, b"42\n"), ("overlap", OVERLAP, b"34\n"),
        ("nested", LOOPS, b"487\n608\n"), ("branch", BRANCH, b"14\n"), ("file", FILE, b""),
    ]:
        entry.write_text(source)
        for flags in ([], ["--incremental"]):
            run(compiler, entry, "--release", "--no-cache", "--metrics", *flags, "-o", exe)
            for workers in (1, 4):
                check(output, workers)
        run(compiler, entry, "--metrics", "--emit=c", "-o", emitted)
        frames = re.findall(r"struct xts_(?:parallel_)?async_frame_xts_fn_1_\d+ \{(.*?)\n\};",
                            emitted.read_text(), re.S)
        assert len(frames) == 2, (name, frames)
        if name in ("phases", "overlap", "nested"):
            expected = {"phases": 1, "overlap": 2, "nested": 3}[name]
            assert all(len(re.findall(r"xts_type_\d+ xts_v\d+;", f)) == expected for f in frames), frames
        if name == "branch":
            # Only the parameter and the sum live in the frame.
            assert all(len(re.findall(r"int32_t xts_v\d+;", f)) == 2 for f in frames), frames
        if sanitize:
            src = bundle / "sources/src"
            run(toolchain(bundle), *sanitizer_flags(), "-I", src, "-I", src / "runtime",
                emitted, *LINK_LIBS, "-o", exe)
            check(output, 2)

    if not WINDOWS:
        for batch in (False, True):
            directory = work / ("batch" if batch else "serial")
            directory.mkdir()
            sample = probe(compiler, bundle, directory, code, 24, batch)
            assert 65536 <= sample["frameBytes"] < 2 * 65536, sample
            # One worker may still be dropping its reference after notifying the event loop.
            assert sample["peakFrames"] == 24 if batch else sample["peakFrames"] <= 2, sample
    print(f"{compiler.parent.name}: frame reuse, repeated waits, nested loops, I/O and task release passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("requires assertions enabled")
    bundle = args.bundle.resolve(strict=True)
    for compiler in bundle_compilers(bundle):
        with tempfile.TemporaryDirectory(prefix="xts async lifetime ") as folder:
            verify(compiler, bundle, Path(folder).resolve(), args.sanitize)
