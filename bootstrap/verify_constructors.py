"""Check split constructor calls, stable callback ABI and object invalidation."""
import re
import shutil
import struct
import sys

from native_stage_test import require, verify_stages

POINTS = """export type Point = { x: i32; y: i32; };
fn unrelated(): i32 { return 9; }
fn pair(x: i32, y: i32): Point { return { x: x, y: y }; }
export fn make(x: i32, y: i32): Point { return pair(x, y); }
export fn flip(p: Point): Point { return { x: p.y, y: p.x }; }
fn log(x: i32): i32 { std.println(x); return x; }
export fn noisy(x: i32): Point { return pair(x, log(8)); }
export fn loop(x: i32): Point { return loop(x); }
"""

CALLBACK = """import * as p from "./points";
export fn viaCallback(): i32 {
  const f: (x: i32, y: i32) => p.Point = p.make;
  return f(4, 6).x;
}
"""

MAIN = """import * as p from "./points";
import { viaCallback } from "./callback";
fn take(x: i32): i32 { std.println(x); return x; }
fn main(): void {
  const v = p.make(take(7), take(3));
  std.println(v.x);
  std.println(p.flip(v).x);
  std.println(viaCallback());
  std.println(p.noisy(5).y);
  if (v.x == 99) { std.println(p.loop(0).x); }
}
"""

MATH = """import * as m from "math";
fn main(): void {
  const a = m.scaling(m.vec3(2, 0.125, -0));
  const b = m.vec4(a.c0.x, a.c1.y, a.c2.z, 1);
  std.println(b.x);
  std.println(b.y);
  std.println(1 / b.z);
}
"""


def math_calls(t, path, release):
    cache = t.work / ("opt" if release else "debug")
    t.output(path, "2\n0.125\n-Infinity\n", "--incremental", "--no-alloc",
             "--cache-dir", cache, "--release" if release else "-O0")
    if sys.platform != "win32":
        return
    # Read the actual cached COFF objects, not just generated helper names.
    reader = t.sources.parent / "toolchain/bin/llvm-objdump.exe"
    command = reader if reader.is_file() else shutil.which("llvm-objdump")
    require(command, "llvm-objdump is required to check machine code")
    calls = set()
    frames = list(cache.glob("win1-m-*"))
    require(len(frames) >= 2, frames)
    for frame in frames:
        data = frame.read_bytes()
        length, header = struct.unpack_from("<QQ", data, 32)
        require(length and not header and len(data) == 48 + length, frame)
        obj = t.work / "unit.obj"
        obj.write_bytes(data[48:])
        symbols = t.native(command, "-r", obj).stdout
        calls.update(re.findall(rb"IMAGE_REL_AMD64_REL32\s+xts_fn_\d+_e_(vec3|vec4|scaling)_", symbols))
    require(calls == (set() if release else {b"vec3", b"vec4", b"scaling"}), (release, calls))


def verify(t):
    if sys.platform == "linux":
        raise SystemExit("this test requires a split backend")
    src = t.write("main.xts", MAIN)
    t.write("callback.xts", CALLBACK)
    points = t.write("points.xts", POINTS)
    cache = t.work / "cache"
    exe = t.work / "points.exe"
    original = "7\n3\n7\n3\n4\n8\n8\n"
    changed = "7\n3\n3\n3\n6\n8\n8\n"
    t.output(src, original, "--release", "--no-cache")

    def build(output, compiled, *flags, fresh=False):
        opts = ["--no-cache"] if fresh else ["--cache-dir", cache]
        log = t.run(src, "--incremental", "--verbose", *opts, *flags, "-o", exe).stderr
        if sys.platform == "win32":
            require(f"xtsc: module objects: {4-compiled} hit, {compiled} compiled".encode() in log, log)
        require(t.native(exe).stdout.replace(b"\r\n", b"\n") == output.encode(), output)
        return exe.read_bytes()

    build(original, 4, "-O0")
    image = build(original, 4, "--release")
    require(image == build(original, 0, "--release"), "warm hit")
    # Moving the constructor's local AST indices must not invalidate either consumer.
    edit = POINTS.replace("return 9;", "const n: i32 = 8; return n;")
    points.write_text(edit)
    build(original, 1, "--release")
    # A private helper used by the inlined body invalidates make's direct caller,
    # but not the module that takes its address. Debug still calls the owner.
    points.write_text(edit.replace("x: x, y: y", "x: y, y: y"))
    current = build(changed, 2, "--release")
    require(current == build(changed, 4, "--release", fresh=True), "stale release object")
    build(changed, 1, "-O0")
    math = t.write("numbers.xts", MATH)
    for release in (False, True):
        math_calls(t, math, release)


if __name__ == "__main__":
    verify_stages(verify, "split record constructors, argument order, callbacks and edits")
