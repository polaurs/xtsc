#!/usr/bin/env python3
"""Check owned byte buffers and strict UTF-8 in whole and incremental builds."""

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

from self_host import bundle_compilers


PROGRAM = '''import { bytes, strings, os } from "std";
import * as direct from "bytes";

fn matches(buffer: bytes.Buffer, index: usize, expected: u8): boolean {
  const value = bytes.at(buffer, index);
  return value != null && value == expected;
}

fn snapshot(): bytes.Buffer {
  let input: Array<u8, 5> = [0, 255, 128, 127, 65];
  const copy = direct.from(input);
  input[1] = 42;
  return copy;
}

fn run(): i32 {
  const copy = snapshot();
  if (copy.length != 5 || !matches(copy, 0, 0) || !matches(copy, 1, 255)) { return 1; }
  if (bytes.at(copy, 5) != null || bytes.at(copy, 100) != null) { return 2; }
  if (bytes.toUtf8(copy).ok) { return 3; }
  const overlong: Array<u8, 2> = [192, 128];
  const surrogate: Array<u8, 3> = [237, 160, 128];
  if (bytes.toUtf8(bytes.from(overlong)).ok || bytes.toUtf8(bytes.from(surrogate)).ok) { return 4; }
  if (bytes.fromUtf8(strings.substring("😀", 0, 1)).ok) { return 5; }
  if (bytes.fromUtf8(strings.substring("😀", 1, 2)).ok) { return 6; }

  const empty = bytes.fromUtf8("");
  if (!empty.ok) { return 7; }
  if (empty.value.length != 0 || bytes.at(empty.value, 0) != null) { return 8; }
  const none = bytes.toUtf8(bytes.concat(empty.value, bytes.slice(empty.value, 2, 1)));
  if (!none.ok || none.text.length != 0) { return 9; }
  if (bytes.slice(copy, 6, 100).length != 0 || bytes.slice(copy, 3, 2).length != 0) { return 10; }
  const nul = bytes.toUtf8(bytes.slice(copy, 0, 1));
  if (!nul.ok || nul.text.length != 1) { return 11; }

  const enc = std.bytes.fromUtf8("a世😀b");
  if (!enc.ok) { return 12; }
  const buf = enc.value;
  if (buf.length != 9 || !matches(buf, 1, 228) || !matches(buf, 8, 98)) { return 13; }
  const head = bytes.slice(buf, 0, 5);
  const tail = bytes.slice(buf, 5, 999);
  if (head.length != 5 || tail.length != 4) { return 14; }
  if (bytes.toUtf8(head).ok || bytes.toUtf8(tail).ok) { return 15; }
  const joined = bytes.concat(bytes.concat(empty.value, head), bytes.concat(tail, empty.value));

  // Force allocations past the async collector threshold while retaining earlier buffers.
  let many = copy;
  while (many.length < 8388608) { many = bytes.concat(many, many); }
  if (!matches(many, many.length - 1, 65) || !matches(copy, 2, 128)) { return 16; }
  const decoded = direct.toUtf8(joined);
  if (!decoded.ok) { return 17; }
  std.println(decoded.text);
  return 0;
}

async fn main(): Promise<i32> {
  await os.sleep(1);
  return run();
}
'''

FORGED = '''import * as bytes from "bytes";
fn main(): void {
  const invalid: bytes.Buffer = { storage: "", length: 2 };
  std.println(bytes.at(invalid, 0) == null);
}
'''

WINDOWS_TEXT = '''import { bytes, strings, fs } from "std";
fn main(): i32 {
  const encoded = bytes.fromUtf8("a世😀b");
  if (!encoded.ok) { return 1; }
  const decoded = bytes.toUtf8(encoded.value);
  if (!decoded.ok) { return 2; }
  const written = fs.writeText("字节.txt", decoded.text);
  if (!written.ok || written.bytesWritten != encoded.value.length) { return 3; }
  const read = fs.readText("字节.txt", encoded.value.length);
  if (!read.ok) { return 4; }
  unsafe(() => {
    let data: Array<u8, 9>;
    const copy = strings.encodeUtf8Into(read.text, addressOf(data[0]), data.length, 0);
    if (!copy.ok || copy.bytesWritten != data.length) { return 5; }
    const text = strings.decodeUtf8(data);
    if (!text.ok) { return 6; }
    std.println(text.text);
    return 0;
  });
}
'''


def verify(compiler, work, runtime):
    entry = work / "main.xts"
    program = work / ("bytes.exe" if os.name == "nt" else "bytes")
    command = [compiler, entry]
    if runtime:
        command.extend(["--runtime-dir", runtime])

    for mutation in ("length = 1", 'storage = "fake"'):
        entry.write_bytes(('import { bytes } from "std";\nfn main(): void {\n'
                           '  let buffer: bytes.Buffer = { storage: "", length: 0 };\n'
                           f'  buffer.{mutation};\n}}\n').encode())
        result = subprocess.run([*command, "--check", "--json"], cwd=work, capture_output=True, timeout=30)
        diagnostics = json.loads(result.stdout)["diagnostics"]
        assert result.returncode and diagnostics[0]["code"] == "readonly_field_assignment", diagnostics

    sources = [PROGRAM, FORGED]
    if os.name == "nt":
        sources.append(WINDOWS_TEXT)
    for source in sources:
        entry.write_bytes(source.encode())
        if source == FORGED:
            # Calling only at() must not pull in an allocator.
            emitted = work / "at.c"
            subprocess.run([*command, "--emit=c", "--no-cache", "-o", emitted], cwd=work, check=True, timeout=60)
            code = emitted.read_bytes()
            assert b'#include "runtime/bytes.c"' in code and b'#include "runtime/strings.c"' not in code
        for flags in ([], ["--incremental"]):
            subprocess.run([*command, *flags, "--no-cache", "-o", program], cwd=work, check=True, timeout=60)
            result = subprocess.run([program], cwd=work, capture_output=True, timeout=20)
            if source == FORGED:
                assert result.returncode and b"invalid bytes.Buffer length" in result.stderr, (flags, result)
            else:
                assert result.returncode == 0 and result.stdout == "a世😀b\n".encode(), (flags, result)
                if source == WINDOWS_TEXT:
                    assert (work / "字节.txt").read_bytes() == "a世😀b".encode()
    print(f"{compiler.parent.name}: bytes, malformed input, readonly fields and GC stress passed in both modes")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--compiler", type=Path)
    source.add_argument("--bundle", type=Path)
    parser.add_argument("--runtime-dir", type=Path, help="override the directory containing runtime/")
    args = parser.parse_args()
    compilers = bundle_compilers(args.bundle.resolve()) if args.bundle else (args.compiler.resolve(),)
    for compiler in compilers:
        with tempfile.TemporaryDirectory(prefix="xts bytes 字节 ") as temp:
            verify(compiler, Path(temp).resolve(), args.runtime_dir.resolve() if args.runtime_dir else None)


if __name__ == "__main__":
    main()
