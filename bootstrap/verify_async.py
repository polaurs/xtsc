#!/usr/bin/env python3
"""Check and run native async functions in normal and incremental builds."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from bootstrap import ROOT
from self_host import bundle_compilers


ENTRY = '''import { sleep } from "os";
import * as std from "std";
import * as time from "time";

fn delay(): u32 {
  std.println("delay");
  return 5;
}

async fn main(): Promise<i32> {
  const start = time.monotonicNanos();
  let total: i32 = 19;
  await (sleep(delay()));
  let step: i32 = 2;
  while (step > 0) {
    const total: i32 = step;
    std.println(total);
    step = step - 1;
  }
  total = total + 4;
  await sleep(0);
  if (time.monotonicNanos() >= start + 5000000) { return total; }
  return 1;
}
'''

OS = 'import * as os from "os";\n'
NEGATIVES = (
    (OS + 'fn main(): void { await os.sleep(0); }', "unsupported_await"),
    (OS + 'async fn main(): Promise<void> { await os.sleep(-1); }', "argument_type"),
    (OS + 'async fn main(): Promise<void> { await os.sleep(0, 1); }', "argument_count"),
    (OS + 'fn main(): void { os.sleep(0); }', "os_sleep_requires_await"),
    (OS + 'fn main(): void { const sleep: (n: u32) => void = os.sleep; }', "os_sleep_requires_await"),
    (OS + 'async fn main(): Promise<void> { main(); }', "async_main_is_entry_only"),
    (OS + 'async fn main(): Promise<void> { const text = "value"; await os.sleep(0); }', "unsupported_async_local"),
    (OS + 'async fn main(): Promise<void> { unsafe(() => {}); await os.sleep(0); }', "unsupported_async_body"),
    (OS + 'async fn main(): Promise<void> { const os = 0; await os.sleep(0); }', "unsupported_await"),
)

FUNCTIONS = '''import * as tasks from "./tasks";
import * as std from "std";

fn argument(value: i32): i32 {
  std.println(value);
  return value;
}

async fn forward(value: i32): Promise<i32> {
  return await(tasks.sum(value, 20));
}

async fn main(): Promise<i32> {
  let result = await forward(argument(1) + argument(2));
  const flag = await tasks.ready();
  if (flag) { return result; }
  return 1;
}
'''

TASKS = OS + '''export async fn sum(a: i32, b: i32): Promise<i32> {
  await os.sleep(1);
  return a + b;
}

export async fn ready(): Promise<boolean> {
  return true;
}
'''

CALLBACK_TASKS = OS + '''import * as std from "std";

export fn next(seed: u32): (data: Slice<u8>) => u32 {
  let value = seed;
  return data => {
    value++;
    return value + (data[0] as u32);
  };
}

export async fn visit(handler: (data: Slice<u8>) => u32): Promise<void> {
  const callback = handler;
  await os.sleep(0);
  const input: Array<u8, 1> = [20];
  std.println(callback(input));
}
'''

CALLBACK_ENTRY = OS + '''import { next, visit } from "./tasks";

fn describe(data: Slice<u8>): u32 { return data[0] as u32; }

async fn main(): Promise<void> {
  const named = describe;
  await os.sleep(0);
  await visit(named);
  const captured = next(21);
  await os.workers(2, visit(captured));
}
'''

ASYNC_NEGATIVES = (
    ('async fn child(): Promise<void> {} fn main(): void { child(); }', "async_call_requires_await"),
    ('async fn child(): Promise<void> {} fn main(): void { const a: () => void = child; }', "async_call_requires_await"),
    ('fn child(): i32 { return 1; } async fn main(): Promise<i32> { return await child(); }', "unsupported_await"),
    ('async fn child(): Promise<u32> { return 1; } async fn main(): Promise<i32> { return await child(); }', "type_mismatch"),
    ('async fn child(n: string): Promise<void> {}', "unsupported_async_signature"),
    ('async fn child(): Promise<string> { return "text"; }', "unsupported_async_signature"),
)

CALLBACK_NEGATIVES = (
    ('fn sink(handler: (data: Slice<u8>) => () => usize): void {}\n'
     'fn main(): void { sink(data => () => data.length); }', "unsupported_capture"),
    ('fn sink(handler: (data: Slice<u8>) => Slice<u8>): void {}\n'
     'fn main(): void {}', "invalid_function_value_signature"),
    ('fn sink(handler: (data: MutSlice<u8>) => void): void {}\n'
     'fn main(): void {}', "invalid_function_value_signature"),
    ('async fn child(data: Slice<u8>): Promise<void> {}\n'
     'async fn main(): Promise<void> {}', "unsupported_async_signature"),
    ('async fn main(): Promise<void> { const handler = () => {}; }', "unsupported_async_body"),
)


def verify(compiler, source_root, work, bundled):
    resources = ["--cc", os.environ.get("XTSC_CC", "clang")]
    if not bundled:
        resources.extend((
            "--std", source_root / "stdlib/std.xts", "--runtime-dir", source_root / "src",
        ))

    def invoke(*args, status=0):
        process = subprocess.run(
            [compiler, *args, *resources], cwd=work, capture_output=True, text=True, timeout=45,
        )
        assert process.returncode == status, (args, process)
        return process

    example = source_root / "examples/async-timer.xts"
    assert invoke("run", example).stdout == "before timer\nafter timer: 42\n"
    entry = work / "entry.xts"
    entry.write_text(ENTRY, encoding="utf-8")
    assert json.loads(invoke(entry, "--check", "--json").stdout)["success"]
    assert invoke("run", entry, "--release", status=23).stdout == "delay\n2\n1\n"

    binary = work / "program"
    cache = work / "cache"
    flags = (entry, "--release", "--incremental", "--verbose", "--cache-dir", cache, "-o", binary)
    assert "0 hit" in invoke(*flags).stderr
    hit = invoke(*flags)
    assert "0 compiled" in hit.stderr, hit
    process = subprocess.run([binary], capture_output=True, text=True, timeout=5)
    assert (process.returncode, process.stdout) == (23, "delay\n2\n1\n"), process

    emitted = work / "entry.c"
    invoke(entry, "--emit=c", "-o", emitted)
    c = emitted.read_text(encoding="utf-8")
    assert "xts_async_resume_main" in c and "case 2:" in c
    invoke(source_root / "examples/main.xts", "--emit=c", "-o", emitted)
    assert "async_loop" not in emitted.read_text(encoding="utf-8")
    for mode, suffix in (("obj", ".o"), ("dylib", ".dylib"), ("header", ".h"), ("decl", ".d.xts")):
        output = work / f"invalid{suffix}"
        result = invoke(entry, f"--emit={mode}", "-o", output, status=1)
        assert json.loads(result.stdout)["diagnostics"][0]["code"] == "unsupported_async_artifact", result
        assert not output.exists()

    functions = source_root / "examples/async-functions.xts"
    if functions.is_file():
        assert invoke("run", functions).stdout == "42\n"
        entry.write_text(FUNCTIONS, encoding="utf-8")
        (work / "tasks.xts").write_text(TASKS, encoding="utf-8")
        assert invoke("run", entry, status=23).stdout == "1\n2\n"
        assert invoke("run", entry, "--incremental", status=23).stdout == "1\n2\n"
        assert "0 hit" in invoke(*flags).stderr
        assert "0 compiled" in invoke(*flags).stderr
        # No native stack growth while descending a chain of child tasks.
        entry.write_text('''async fn descend(depth: u32): Promise<i32> {
  if (depth == 0) { return 23; }
  return await descend(depth - 1);
}
async fn main(): Promise<i32> { return await descend(10000); }
''', encoding="utf-8")
        assert invoke("run", entry, status=23).stdout == ""
        entry.write_text('''fn await(value: i32): i32 { return value; }
fn main(): i32 { return await (23); }
''', encoding="utf-8")
        assert invoke("run", entry, status=23).stdout == ""
        negatives = NEGATIVES + ASYNC_NEGATIVES
    else:
        negatives = NEGATIVES + ((OS + 'async fn child(): Promise<void> { await os.sleep(0); }', "unsupported_async_function"),)

    if not (source_root / "examples/net-async-server.xts").is_file():
        negatives += ((OS + 'async fn main(): Promise<void> { if (true) { await os.sleep(0); } }', "unsupported_await"),)
        if functions.is_file():
            negatives += (('async fn child(): Promise<i32> { return 1; } async fn main(): Promise<void> {\n'
                           '  if (true) { const n = await child(); }\n}', "unsupported_await"),)

    checker = source_root / "compiler/typecheck.xts"
    if "fn functionParameterLegal(" in checker.read_text(encoding="utf-8"):
        entry.write_text(CALLBACK_ENTRY, encoding="utf-8")
        (work / "tasks.xts").write_text(CALLBACK_TASKS, encoding="utf-8")
        assert invoke("run", entry, "--release").stdout == "20\n42\n43\n"
        assert invoke("run", entry, "--release", "--incremental").stdout == "20\n42\n43\n"
        negatives += CALLBACK_NEGATIVES

    for source, code in negatives:
        entry.write_text(source + "\n", encoding="utf-8")
        checked = json.loads(invoke(entry, "--check", "--json", status=1).stdout)
        assert not checked["success"] and checked["diagnostics"][0]["code"] == code, (source, checked)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--bundle", type=Path)
    mode.add_argument("--compiler", type=Path)
    args = parser.parse_args()
    bundle = args.bundle.resolve() if args.bundle else None
    source = bundle / "sources" if bundle else ROOT
    for compiler in bundle_compilers(bundle) if bundle else (args.compiler.resolve(),):
        with tempfile.TemporaryDirectory(prefix="xts-native-async-") as folder:
            verify(compiler, source, Path(folder).resolve(), bundle is not None)
        print(f"{compiler.parent.name}: native async execution, incremental cache, and diagnostics passed")


if __name__ == "__main__":
    main()
