#!/usr/bin/env python3
"""Native scalar, graphics math and cross-language ABI checks."""
from pathlib import Path
import re
import subprocess
import sys

from async_tcp_test import LINK_LIBS, native_flags, sanitizer_flags, toolchain
from native_stage_test import require, verify_stages

SCALARS = """fn twice(x: f32): f32 { return x * 2; }
fn widen(x: f32): number { return x * 2; }
fn roundThenWiden(x: f32): number { return x + 1; }
fn apply(f: (x: f32) => f32, x: f32): f32 { return f(x); }
fn choose(x: number): i32 { return 64; }
fn choose(x: f32): i32 { return 32; }
fn id<T>(v: T): T { return v; }
fn sum(values: Slice<f32>): f32 {
  let total: f32 = 0;
  for (let i: usize = 0; i < values.length; i++) { total = total + values[i]; }
  return total;
}
fn main(): void {
  const original: number = 16777217;
  const rounded: f32 = 16777217;
  const small: f32 = -1.25;
  const v = id(small);
  const nullable: f32 | null = v;
  const values: Array<f32, 3> = [1, -2.5, 3.25];
  let area: f32;
  unsafe(() => {
    const p = addressOf(area);
    ptrWrite(p, twice(3.25));
    std.println(ptrRead(p));
  });
  std.println(sizeOf(rounded));
  std.println(sizeOf(original));
  std.println(sizeOf(values[1]));
  std.println(original);
  std.println(rounded);
  std.println(original as f32);
  std.println((rounded + 1) - rounded);
  std.println(v as number);
  std.println(nullable);
  std.println(sum(values));
  std.println(id(7 as u32));
  std.println(choose(v));
  std.println(choose(0.1));
  std.println(-v >= 1.25);
  std.println(1 - v);
  std.println(widen(v));
  std.println(roundThenWiden(rounded));
  const negativeZero: f32 = -0;
  std.println(1 / negativeZero);
  std.println(area % 2);
  std.println((area * 2) as i32);
  std.println((13 as u32) as f32);
  std.println(v.toString());
  std.println(`n=${small}`);
  std.println(apply(twice, v));
}
"""
SCALAR_OUTPUT = """6.5
4
8
4
16777217
16777216
16777216
0
-1.25
-1.25
1.75
7
32
64
true
2.25
-2.5
16777216
-Infinity
0.5
13
13
-1.25
n=-1.25
-2.5
"""

LITERALS = """import { math, collect, json } from "std";
fn single(f: f32): f32 { return f; }
fn main(): void {
  const a: f32 = 1 / 60;
  const r: f32 = 16777216 + 1 - 16777216;
  const n: f32 | null = -(1 / 4);
  const x = math.vec3(3 / 2, -(2 + 3), 4 / (3 + 1));
  const y = x.x + (1 / 2);
  std.println(a > 0);
  std.println(r);
  std.println(n);
  std.println(x.x);
  std.println(x.y);
  std.println(x.z);
  std.println(y);
  std.println(single(1 / 2));
  std.println(json.stringify(x));
  const values = new collect.Map<string, f32>();
  values.set("a", 0.25);
  values.set("b", 0.5);
  std.println(values.get("b"));
  std.println(json.stringify(values));
  const more = new collect.Map<usize, f32>();
  more.set(3, 17.5);
  std.println(more.get(3));
  const decimal: f32 = 0.1;
  std.println(decimal);
  std.println(decimal.toString());
  values.set("a", decimal);
  std.println(json.stringify(values));
}
"""
LITERAL_OUTPUT = """true
0
-0.25
1.5
-5
1
2
0.5
{"x":1.5,"y":-5,"z":1}
0.5
{"a":0.25,"b":0.5}
17.5
0.10000000149011612
0.10000000149011612
{"a":0.10000000149011612,"b":0.5}
"""

VECTORS = """import { math } from "std";
import { Vec3, vec3, cross } from "math";

fn near(a: f32, b: f32): boolean { return math.abs(a - b) < 0.00001; }
fn same(v: Vec3, x: f32, y: f32, z: f32): boolean {
  return near(v.x, x) && near(v.y, y) && near(v.z, z);
}
fn main(): i32 {
  const x = vec3(1, 0, 0);
  const y = vec3(0, 1, 0);
  const z = cross(x, y);
  const zero = vec3(0, 0, 0);
  if (sizeOf(x) != 12 || sizeOf(math.identity4()) != 64) { return 1; }
  if (math.dot(x, y) != 0 || !same(z, 0, 0, 1) || math.dot(z, z) != 1) { return 2; }
  const v = math.vec2(3, 4);
  const w = math.vec4(1, 2, 3, 4);
  if (math.length(v) != 5 || math.dot(w, w) != 30) { return 3; }
  if (math.normalize(zero) != null) { return 4; }
  const tiny = math.normalize(vec3(0, 1e-35, 0));
  if (tiny == null) { return 5; }
  if (!same(tiny, 0, 1, 0)) { return 6; }
  const large = math.normalize(vec3(3e38, 0, 3e38));
  if (large == null) { return 7; }
  if (!near(math.length(large), 1) || !near(large.x, large.z)) { return 8; }
  const a = math.mat2(math.vec2(1, 2), math.vec2(3, 4));
  const b = math.mul(math.transpose(a), a);
  if (b.c0.x != 5 || b.c1.x != 11 || b.c1.y != 25) { return 9; }
  const c = math.mul(math.identity3(), math.mat3(z, x, y));
  if (!same(math.mul(c, vec3(1, 2, 3)), 2, 3, 1)) { return 10; }
  const turn = math.radians(90);
  if (!same(math.transformDirection(math.rotationX(turn), y), 0, 0, 1)) { return 11; }
  if (!same(math.transformDirection(math.rotationY(turn), x), 0, 0, -1)) { return 12; }
  if (!same(math.transformDirection(math.rotationZ(turn), x), 0, 1, 0)) { return 13; }
  const transform = math.mul(math.translation(vec3(10, 0, 0)), math.rotationZ(turn));
  if (!same(math.transformPoint(transform, x), 10, 1, 0)) { return 14; }
  if (!same(math.transformDirection(transform, x), 0, 1, 0)) { return 15; }
  if (math.lookAt(x, x, y) != null || math.lookAt(x, zero, x) != null) { return 16; }
  const view = math.lookAt(vec3(0, 0, 3), zero, y);
  if (view == null) { return 17; }
  if (!same(math.transformPoint(view, zero), 0, 0, -3)) { return 18; }
  if (math.perspective(0, 1, 1, 10) != null || math.perspective(turn, 1, 10, 1) != null) { return 19; }
  const perspective = math.perspective(turn, 2, 1, 10);
  if (perspective == null) { return 20; }
  if (math.projectPoint(perspective, zero) != null) { return 21; }
  const p = math.projectPoint(perspective, vec3(2, 1, -1));
  if (p == null) { return 22; }
  if (!same(p, 1, 1, 0)) { return 23; }
  const far = math.projectPoint(perspective, vec3(0, 0, -10));
  if (far == null) { return 24; }
  if (!same(far, 0, 0, 1)) { return 25; }
  const ortho = math.orthographic(4, 2, 0, 10);
  if (ortho == null) { return 26; }
  if (!same(math.transformPoint(ortho, vec3(-2, 1, -10)), -1, 1, 1)) { return 27; }
  if (math.orthographic(4, 0, 0, 10) != null) { return 28; }
  if (math.isFinite(1 / 0) || math.isFinite(0 / 0)) { return 29; }
  if (math.normalize(math.vec2(0 / 0, 1)) != null) { return 30; }
  if (math.normalize(math.vec4(1 / 0, 0, 1, 2)) != null) { return 31; }
  std.println("math ok");
  return 0;
}
"""

def abi(t, cc):
    api = t.write("api.xts", """export type Triple = { x: f32; y: f32; z: f32; };
export fn twice(value: f32): f32 { return value * 2; }
export fn shift(v: Triple): Triple { return { x: v.y, y: v.z, z: v.x }; }
export fn twice(value: number): number { return value * 2; }
""")
    obj = "api.obj" if sys.platform == "win32" else "api.o"
    for kind, name in (("obj", obj), ("header", "api.h"), ("decl", "api.d.xts")):
        t.run(api, "--emit=" + kind, "--no-cache", "-o", name)
    header = (t.work / "api.h").read_text(encoding="utf-8")
    decl = (t.work / "api.d.xts").read_text(encoding="utf-8")
    require("x: f32;" in decl and "twice(value: f32): f32" in decl, decl)
    record = re.search(r"} (xts_api_record_\w+);", header)[1]
    twice = re.search(r"float (xts_api_twice_\w+)\(float\);", header)[1]
    wide = re.search(r"double (xts_api_twice_\w+)\(double\);", header)[1]
    shift = re.search(rf"{record} (xts_api_shift_\w+)\({record}\);", header)[1]
    require(twice != wide, header)
    caller = t.write("caller.c", f"""#include "api.h"
_Static_assert(sizeof({record}) == 12, "unexpected record layout");
_Static_assert(offsetof({record}, f_z) == 8, "unexpected field offset");
int main(void) {{
    {record} v = {shift}(({record}){{1.25f, 2.5f, -3.0f}});
    if (v.f_x != 2.5f || v.f_y != -3.0f || v.f_z != 1.25f) return 1;
    return {twice}(v.f_x) == 5.0f && {wide}(0.25) == 0.5 ? 0 : 2;
}}
""")
    exe = t.work / "abi.exe"
    t.native(cc, *native_flags(), caller, obj, *libs(), "-o", exe)
    t.native(exe)
    client = t.write("client.xts", """import { twice } from "./api.d.xts";
fn main(): void {
  const x: f32 = 2.5;
  unsafe(() => {
    std.println(twice(x));
    std.println(twice(0.25));
  });
}
""")
    t.output(client, "5\n0.5\n", "--link", obj)


def libs():
    return LINK_LIBS if sys.platform != "linux" else ("-lm", "-lpthread")


def verify(t):
    cc = toolchain(t.sources.parent)
    optimized = ("--release", "--no-cache" if sys.platform == "linux" else "--incremental")
    literal = t.write("literals.xts", LITERALS)
    t.output(literal, LITERAL_OUTPUT, "--no-cache")
    t.output(literal, LITERAL_OUTPUT, *optimized)
    scalar = t.write("scalar.xts", SCALARS)
    hints = t.check(scalar)["hints"]
    require(any(h["label"] == ": f32" for h in hints), hints)
    t.output(scalar, SCALAR_OUTPUT, "--no-cache")
    t.output(scalar, SCALAR_OUTPUT, *optimized)
    strict = t.write("strict.xts", SCALARS[:SCALARS.index("  std.println(`")] + "}\n")
    t.output(strict, SCALAR_OUTPUT.split("n=")[0], "--no-alloc")
    vectors = t.write("vectors.xts", VECTORS)
    t.check(vectors, "--no-alloc")
    t.output(vectors, "math ok\n", "--no-alloc", "--no-cache")
    t.output(vectors, "math ok\n", "--no-alloc", *optimized)
    example = t.sources / "examples/graphics-math.xts"
    t.output(example, "4\n12\n64\n5\n12\n3\n0\n", "--no-alloc")
    dotted = t.write("implicit.xts", "fn main(): void { std.println(std.math.length(std.math.vec2(3, 4))); }\n")
    t.output(dotted, "5\n", "--no-alloc")
    members = t.query(dotted, "--complete", "std.math.")["items"]
    dot = next(item for item in members if item["name"] == "dot")
    require(len(dot["signatures"]) == 3 and all(sig.endswith(": f32") for sig in dot["signatures"]), dot)
    labels = t.query(vectors, "--definition", "math.identit")["definitions"]
    require(len(labels) == 1 and Path(labels[0]["path"]).name == "math.xts", labels)
    for text in ("const f: f32 = 4e38;", "const x: number = 1; const f: f32 = x;",
                 "const f: f32 = 1; const y = f & f;", "const f: f32 = 1; const y = f << 1;",
                 "const f: f32 = 1; const n: number = 2; const y = f + n;",
                 "const f: f32 = 1.5 + 4e38;", "const f: f32 = (1 as number) + 1;",
                 "const a = new std.collect.Map<f32, u32>();",
                 "const f: f32 = 1; const n: u32 = f;", "const f: f32 = true;"):
        bad = t.write("bad.xts", "fn main(): void { " + text + " }\n")
        t.check(bad, status=1)
    for expr in ("(0.5 as f32) as i32", "(0 - (1 as f32)) as u32", "4e38 as f32"):
        trap = t.write("trap.xts", "fn main(): void { std.println(" + expr + "); }\n")
        program = t.work / "trap.exe"
        t.run(trap, "-o", program)
        result = subprocess.run([program], cwd=t.work, capture_output=True, timeout=10)
        require(result.returncode != 0 and b"numeric conversion out of range" in result.stderr, result)
    abi(t, cc)
    if t.sanitize:
        runtime = t.sources / "src"
        exe = t.work / "test.exe"
        for entry, output in ((scalar, SCALAR_OUTPUT), (literal, LITERAL_OUTPUT), (vectors, "math ok\n")):
            t.run(entry, "--emit=c", "--no-cache", "-o", "test.c")
            t.native(cc, *sanitizer_flags(), "-I", runtime, "-I", runtime / "runtime",
                     "test.c", *libs(), "-o", exe)
            result = t.native(exe)
            require(result.stdout.replace(b"\r\n", b"\n") == output.encode() and not result.stderr, result)


if __name__ == "__main__":
    verify_stages(verify, "binary32, C ABI, vectors, transforms and camera", sanitizers=True)
