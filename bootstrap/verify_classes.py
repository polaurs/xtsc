#!/usr/bin/env python3
"""Exercise native reference classes through the public XTS driver."""
import argparse
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from bootstrap import ROOT
from self_host import bundle_compilers


COUNTER = """export class Counter {
  readonly initial: number;
  readonly step: number = 1;
  value: number;
  constructor(start: number) { this.initial = start; this.value = this.initial; }
  tick(): number { this.value = this.value + this.step; return this.value; }
}
export fn make(n: number): Counter { return new Counter(n); }
"""
MODULE_MAIN = """import { Counter, make } from "./counter";
fn main(): i32 {
  const a = make(10);
  const b = a;
  const other = new Counter(10);
  if (b.tick() != 11 || a.value != 11 || other.value != 10 || b.initial != 10 || a.step != 1) { return 1; }
  return 0;
}
"""
ORDER = """class State {
  value: number;
  constructor(n: number) { this.value = n; }
  next(): number { this.value = this.value + 1; return this.value; }
  combine(a: number, b: number): number { return this.value * 100 + a * 10 + b; }
}
fn receiver(s: State): State { s.next(); return s; }
class Pair {
  first: number;
  second: number;
  constructor(x: number, y: number) { this.first = x; this.second = y; }
}
fn main(): i32 {
  const s = new State(0);
  const pair = new Pair(s.next(), s.next());
  if (pair.first != 1 || pair.second != 2) { return 1; }
  if (receiver(s).combine(s.next(), s.next()) != 545) { return 2; }
  return 0;
}
"""
PEAK = """class Item {
  value: number;
  constructor(n: number) { this.value = n; }
}
fn observe(item: Item): number { return item.value; }
fn main(): i32 {
  const first = new Item(41);
  for (let i: u32 = 0; i < 8192; i++) {
    const next = new Item(i as number);
    if (observe(next) != (i as number)) { return 1; }
  }
  if (first.value != 41) { return 2; }
  return 0;
}
"""

PLAYERS = '''export class Player {
  name: string;
  readonly label: string = "玩家";
  constructor(name: string) { this.name = name; }
  rename(name: string): void { this.name = name; }
}
export fn makePlayer(n: number): Player { return new Player(`player-${n}`); }
'''
STRING_FIELDS = r'''import { Player, makePlayer } from "./players";
import * as json from "json";
import * as std from "std";
fn main(): i32 {
  const first = makePlayer(42);
  const second = makePlayer(73);
  const alias = first;
  const saved = first.name;
  std.println(json.stringify(first));
  std.println(json.stringify(second));
  alias.rename("a\n\0😀");
  std.println(json.stringify(first.name));
  std.println(json.stringify(saved));
  second.name = first.name;
  first.name = "";
  std.println(json.stringify(second));
  return 0;
}
'''

SHAPE = """export type Point = { x: i32; y: u8; };
export type Pose = { at: Point; ready: boolean; };
export fn origin(): Pose { return { at: { x: 10, y: 7 }, ready: true }; }
"""
ACTOR = """import { Pose } from "./shape";
export class Actor {
  position: Pose;
  calls: i32 = 0;
  constructor(p: Pose) { this.position = p; }
  next(): Actor { this.calls++; return this; }
  tick(): i32 { this.calls++; return this.calls; }
}
"""
INLINE_MAIN = """import { origin } from "./shape";
import { Actor } from "./actor";
import * as json from "json";
import * as std from "std";
fn main(): i32 {
  let input = origin();
  const actor = new Actor(input);
  const alias = actor;
  input.at.x = 20;
  let snapshot = actor.position;
  snapshot.at.x = 22;
  if (actor.position.at.x != 10 || input.at.x != 20) { return 1; }
  alias.position.at.x = 12;
  if (actor.position.at.x != 12 || snapshot.at.x != 22) { return 2; }
  actor.next().position.at.x = actor.tick();
  actor.next().position.at.x++;
  if (actor.calls != 3 || alias.position.at.x != 3) { return 3; }
  std.println(json.stringify(actor));
  actor.position = input;
  input.at.x++;
  if (alias.position.at.x != 20 || input.at.x != 21) { return 4; }
  return 0;
}
"""
INLINE_ABI = """import { Pose } from "./shape";
class Cell {
  pose: Pose;
  constructor(p: Pose) { this.pose = p; }
}
export fn advance(p: Pose): Pose {
  const c = new Cell(p);
  c.pose.at.x++;
  return c.pose;
}
"""

# The callback argument is a synchronous C borrow. Save a descriptor read from
# the field in the outer XTS entry, release the C buffer, then consume it there.
REENTRY = r'''declare fn supply(first: Ptr<u8>, second: Ptr<u8>): void;
declare fn checkUnits(slot: Ptr<u8>): i32;
declare fn sameBuffer(left: Ptr<u8>, right: Ptr<u8>): boolean;
class Box {
  text: string;
  constructor(text: string) { this.text = text; }
}
export fn capture(first: Ptr<u8>, second: Ptr<u8>, text: string): void {
  const a = new Box(text);
  const b = new Box("");
  b.text = text;
  unsafe(() => {
    ptrWrite(first as Ptr<string>, a.text);
    ptrWrite(second as Ptr<string>, b.text);
  });
}
export fn outer(): i32 {
  let first: string = "";
  let second: string = "";
  unsafe(() => {
    supply(addressOf(first) as Ptr<u8>, addressOf(second) as Ptr<u8>);
    if (checkUnits(addressOf(first) as Ptr<u8>) + checkUnits(addressOf(second) as Ptr<u8>) != 0) { return 1; }
  });
  let joined = first + "!";
  const saved = new Box(joined);
  let fromField = saved.text;
  unsafe(() => {
    if (!sameBuffer(addressOf(joined) as Ptr<u8>, addressOf(fromField) as Ptr<u8>)) { return 2; }
  });
  return 0;
}
'''

# Count only allocations made by the generated unit. The sanitizer continues to
# see the real allocation calls. Re-enter from C to catch missing scope resets.
ALLOCATION_COUNTERS = """#include <stdio.h>
#include <stdlib.h>
static size_t live, peak;
static void *tracked_malloc(size_t n) {
  void *p = malloc(n);
  if (p && ++live > peak) peak = live;
  return p;
}
static void *tracked_calloc(size_t n, size_t width) {
  void *p = calloc(n, width);
  if (p && ++live > peak) peak = live;
  return p;
}
static void tracked_free(void *p) {
  if (p) --live;
  free(p);
}
#define malloc tracked_malloc
#define calloc tracked_calloc
#define free tracked_free
"""

ALLOCATIONS = ALLOCATION_COUNTERS + """
#define main program_entry
#include "peak.c"
#undef main
int main(int argc, char **argv) {
  for (int invocation = 0; invocation < 3; ++invocation) {
    if (program_entry(argc, argv) || live || peak < 2) return 1;
  }
  printf("peak_blocks=%zu live_blocks=%zu\\n", peak, live);
  return 0;
}
"""

LOCAL_LIFETIMES = '''import * as std from "std";
import { Map } from "collect";

class Cell {
  value: i32 = 0;
  constructor(value?: i32) {
    if (value != null) { this.value = value; }
  }
  increment(): i32 { (this).value++; return this.value; }
}

class Escaping {
  value: i32;
  constructor(value: i32) { this.value = value; }
  same(): Escaping { return (this); }
}

fn escapedObject(): Escaping {
  const object = new Escaping(17);
  return object.same();
}

fn returnedText(n: i32): string {
  const text = n.toString();
  return text;
}

fn outerText(n: i32): string {
  let outer: string = "";
  {
    const text = `outside${n}`;
    outer = text;
  }
  return outer;
}

fn copiedText(n: i32): string {
  const map = new Map<string, string>();
  {
    const digits = n.toString();
    const text = `map${digits}😀`;
    (map).set((digits), (text));
  }
  return map.get("42")!;
}

fn lengths(): usize {
  let sum: usize = 0;
  for (let i: i32 = 0; i < 500; i++) {
    let cell = (new Cell(i));
    const digits = ((cell).increment().toString());
    const text = ("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa😀" + (digits));
    sum = sum + (text).length;
    if (i % 2 == 0) { continue; }
    if (i == 255) { break; }
  }
  return sum;
}

fn earlyReturn(n: i32): usize {
  const text = `aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa😀${n.toString()}`;
  return text.length;
}

fn main(): void {
  const saved = escapedObject();
  const digits = returnedText(-21);
  const text = outerText(27);
  std.println(lengths());
  std.println(earlyReturn(28));
  std.println(saved.value);
  std.println(digits);
  std.println(text);
  std.println(copiedText(42));
}
'''

LOCAL_ALLOCATIONS = ALLOCATION_COUNTERS + """
#define main program_entry
#include "local.c"
#undef main
int main(int argc, char **argv) {
  for (int invocation = 0; invocation < 3; ++invocation) {
    if (program_entry(argc, argv) || live || peak < 2 || peak > 5) return 1;
  }
  printf("local_peak_blocks=%zu local_live_blocks=%zu\\n", peak, live);
  return 0;
}
"""


def invoke(args, directory, status=0, env=None):
    result = subprocess.run(args, cwd=directory, capture_output=True, text=True, timeout=60, env=env)
    assert result.returncode == status, (args, result.returncode, result.stdout, result.stderr)
    return result.stdout


def verify_local_storage(xtsc, compiler, sources, directory, cc):
    runtime = sources / "src"
    example = sources / "examples/local-storage.xts"
    assert xtsc("run", example, "--cc", cc) == "local=42\nsaved=42\n"
    invoke([compiler, "fmt", "--check", example], directory)

    source = directory / "local.xts"
    source.write_text(LOCAL_LIFETIMES)
    expected = f"{sum(82 + len(str(i)) for i in range(1, 257))}\n84\n17\n-21\noutside27\nmap42😀\n"
    split = ["--release", "--incremental", "--cache-dir", directory / "local-cache"]
    for flags in ([], ["--release"], split, split):
        assert xtsc("run", source, "--cc", cc, *flags) == expected

    generated = directory / "local.c"
    xtsc(source, "--emit=c", "-o", generated)
    code = generated.read_text()
    assert len(re.findall(r"struct xts_object_\d+ xts_stack_object_\d+ =", code)) == 1
    assert code.count("xts_alloc_object(") == 1  # same() publishes the receiver
    assert code.count("xts_own_string(") == 1  # returnedText's value escapes
    assert code.count("xts_join_strings_in(") == 3  # including long buffers
    assert code.count("xts_join_strings(") == 1  # outerText assigns outside its block

    flags = [cc, "-std=gnu11", "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-I", runtime]
    env = dict(os.environ, ASAN_OPTIONS="detect_stack_use_after_return=1")
    harness = directory / "local-lifetime.c"
    harness.write_text(LOCAL_ALLOCATIONS)
    binary = directory / "local-lifetime"
    invoke([*flags, harness, "-o", binary], directory)
    result = invoke([binary], directory, env=env)
    assert result.startswith(expected * 3), result
    print(result.splitlines()[-1], flush=True)

    # A selected std module may retain a string passed to a function named println.
    custom_std = directory / "custom-std.xts"
    custom_std.write_text('''declare fn retain(value: string): void;
export fn println(value: string): void { unsafe(() => { retain(value); }); }
''')
    custom = directory / "custom.xts"
    custom.write_text('''import * as std from "std";
declare fn readRetained(): i32;
fn printValue(n: i32): void {
  const text = `keep${n}`;
  std.println(text);
}
fn main(): i32 {
  printValue(42);
  unsafe(() => { return readRetained(); });
}
''')
    generated = directory / "custom.c"
    invoke([compiler, custom, "--std", custom_std, "--runtime-dir", runtime, "--emit=c", "-o", generated], directory)
    assert "xts_join_strings_in(" not in generated.read_text()
    harness = directory / "custom-caller.c"
    harness.write_text('''#include "custom.c"
static xts_string retained;
void retain(xts_string value) { retained = value; }
int32_t readRetained(void) {
  return retained.len != 6 || retained.data[0] != 'k' || retained.data[5] != '2';
}
''')
    binary = directory / "custom-caller"
    invoke([*flags, harness, "-o", binary], directory)
    invoke([binary], directory, env=env)


def verify_borrowed_strings(xtsc, directory, runtime, cc):
    source = directory / "callback.xts"
    source.write_text(REENTRY)
    generated = directory / "callback.c"
    xtsc(source, "--emit=c", "-o", generated)
    header = generated.with_suffix(".h").read_text()
    capture, = re.findall(r"\b(xts_api_capture_[0-9a-f]+)\(", header)
    outer, = re.findall(r"\b(xts_api_outer_[0-9a-f]+)\(", header)
    caller = directory / "caller.c"
    caller.write_text(f'''#include "callback.h"
#include <stdlib.h>
#include <string.h>
static const uint16_t original[] = {{'a', 0, 0xd83d, 0xde00}};
bool sameBuffer(uint8_t *left, uint8_t *right) {{
  const xts_string *a = (const xts_string *)left, *b = (const xts_string *)right;
  return a->data == b->data && a->len == b->len;
}}
int32_t checkUnits(uint8_t *slot) {{
  const xts_string *s = (const xts_string *)slot;
  return s->len != 4 || memcmp(s->data, original, sizeof(original)) != 0;
}}
void supply(uint8_t *first, uint8_t *second) {{
  uint16_t *buffer = malloc(sizeof(original));
  if (!buffer) abort();
  memcpy(buffer, original, sizeof(original));
  {capture}(first, second, (xts_string){{buffer, 4}});
  free(buffer);
}}
int main(void) {{
  for (int i = 0; i < 4; ++i) if ({outer}()) return 1;
  return 0;
}}
''')
    binary = directory / "callback-test"
    invoke([cc, "-std=gnu11", "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
            "-I", runtime, generated, caller, "-o", binary], directory)
    invoke([binary], directory)


def verify_inline_records(xtsc, directory, runtime, cc):
    shape = directory / "shape.xts"
    shape.write_text(SHAPE)
    (directory / "actor.xts").write_text(ACTOR)
    main = directory / "inline.xts"
    main.write_text(INLINE_MAIN)
    split = ["--release", "--incremental", "--cache-dir", directory / "inline-cache"]
    first = '{"position":{"at":{"x":3,"y":7},"ready":true},"calls":3}\n'
    for flags in ([], ["--release"], split):
        assert xtsc("run", main, "--cc", cc, *flags) == first

    # Only the transitive dependency changes. The class layout, getters and
    # JSON writer refer to its record, so a stale consumer must be detected.
    shape.write_text(SHAPE.replace("x: i32; y: u8;", "y: u8; z: usize; x: i32;")
                     .replace("x: 10, y: 7", "x: 10, y: 7, z: 99"))
    evolved = '{"position":{"at":{"y":7,"z":99,"x":3},"ready":true},"calls":3}\n'
    assert xtsc("run", main, "--cc", cc, *split) == evolved
    assert xtsc("run", main, "--cc", cc, "--release", "--no-cache") == evolved

    # A native function can pass the public record through a private class
    # while preserving the record ABI and the caller's original value.
    api = directory / "inline-api.xts"
    api.write_text(INLINE_ABI)
    obj = directory / "inline-api.o"
    xtsc(api, "-c", "-o", obj, "--cc", cc)
    header = obj.with_suffix(".h").read_text()
    (pose, advance), = re.findall(r"^(\w+) (xts_api_advance_[0-9a-f]+)\(", header, re.M)
    assert "xts_object_" not in header
    caller = directory / "inline-caller.c"
    caller.write_text(f'''#include "inline-api.h"
int main(void) {{
  {pose} p = {{.f_at = {{.f_x = 18, .f_y = 2, .f_z = 29}}, .f_ready = true}};
  {pose} updated = {advance}(p);
  return !(p.f_at.f_x == 18 && updated.f_at.f_x == 19 && updated.f_at.f_y == 2
           && updated.f_at.f_z == 29 && updated.f_ready);
}}
''')
    binary = directory / "inline-caller"
    invoke([cc, "-std=c11", "-pedantic-errors", caller, obj, "-lm", "-o", binary], directory)
    invoke([binary], directory)

    # Check physical containment too. A separate heap allocation followed by a
    # deep copy could preserve the JSON and alias semantics above.
    generated = directory / "inline-layout.c"
    xtsc(api, "--emit=c", "-o", generated)
    layout = generated.read_text()
    tag, = re.findall(r"^typedef struct (xts_object_\w+) \{", layout, re.M)
    with generated.open("a") as out:
        out.write(f'\n_Static_assert(sizeof(((struct {tag} *)0)->f_pose.f_at.f_x) == sizeof(int32_t), '
                  '"point must be embedded directly in the class");\n')
    invoke([cc, "-std=gnu11", "-I", runtime, "-fsyntax-only", generated], directory)


def verify(compiler, sources, directory):
    cc = os.environ.get("XTSC_CC", "clang")
    def xtsc(*args, status=0):
        return invoke([compiler, *args, "--std", sources / "stdlib/std.xts",
                       "--runtime-dir", sources / "src"], directory, status)

    def fixture(name, source):
        p = directory / name
        p.write_text(source)
        return p

    example = sources / "examples/Counter.xts"
    player = sources / "examples/Player.xts"
    for flags in ([], ["--release"]):
        assert xtsc("run", example, "--cc", cc, *flags) == "42\n41\n"
        assert xtsc("run", player, "--cc", cc, *flags) == '{"name":"player-42"}\n{"name":"player-73"}\nAda\n'
    invoke([compiler, "fmt", "--check", example], directory)
    invoke([compiler, "fmt", "--check", player], directory)
    composed = sources / "examples/player-position.xts"
    assert xtsc("run", composed, "--cc", cc) == '{"position":{"x":7,"y":7}}\n'
    invoke([compiler, "fmt", "--check", composed], directory)
    verify_inline_records(xtsc, directory, sources / "src", cc)
    verify_local_storage(xtsc, compiler, sources, directory, cc)

    library = fixture("counter.xts", COUNTER)
    main = fixture("main.xts", MODULE_MAIN)
    for program in (main, fixture("order.xts", ORDER)):
        for flags in ([], ["--release"], ["--incremental", "--cache-dir", directory / "cache"]):
            assert xtsc("run", program, "--cc", cc, *flags) == ""

    fixture("players.xts", PLAYERS)
    string_fields = fixture("names.xts", STRING_FIELDS)
    expected = [{"name": "player-42", "label": "玩家"}, {"name": "player-73", "label": "玩家"},
                "a\n\0😀", "player-42", {"name": "a\n\0😀", "label": "玩家"}]
    for flags in ([], ["--release"], ["--incremental", "--release", "--cache-dir", directory / "cache"]):
        lines = xtsc("run", string_fields, "--cc", cc, *flags).splitlines()
        assert [json.loads(line) for line in lines] == expected, lines
    verify_borrowed_strings(xtsc, directory, sources / "src", cc)

    # Reuse the split cache after inserting a field and changing the method body.
    library.write_text(COUNTER.replace("value: number;", "padding: number = 19; value: number;")
                       .replace("this.value + this.step", "this.value + this.padding - 18"))
    xtsc("run", main, "--cc", cc, "--incremental", "--cache-dir", directory / "cache")

    readonly = 'import { make } from "./counter";\nfn wrong(): void { const original = make(10); const alias = original; '
    readonly_failures = {
        "readonly-before-ready": "class C { readonly id: i32; x: i32; "
                                 "constructor() { this.id = 1; this.id = 2; this.x = 0; } }",
        "readonly-after-ready": "class C { readonly id: i32; constructor() { this.id = 1; this.id = 2; } }",
        "readonly-default": "class C { readonly id: i32 = 1; constructor() { this.id = 2; } }",
        "readonly-alias": readonly + "alias.initial = 4; }",
        "readonly-increment": readonly + "alias.initial++; }",
        "readonly-decrement": readonly + "(alias.initial)--; }",
        "readonly-address": readonly + "unsafe(() => { addressOf(alias.initial); }); }",
    }
    for label, sample in readonly_failures.items():
        source = fixture(label + ".xts", sample)
        result = json.loads(xtsc("--check", "--json", source, status=1))
        diagnostic, = result["diagnostics"]
        assert not result["success"] and diagnostic["code"] == "readonly_field_assignment", (label, result)
        assert Path(diagnostic["path"]).resolve() == source, (label, result)

    for label, sample in {
        "missing": "class C { n: number; constructor() {} }",
        "uninitialized": "class C { n: number; constructor() { this.n = this.n; } }",
        "escape": "class C { n: number; constructor() { leak(this); this.n = 1; } } fn leak(c: C): void {}",
        "nominal": "class C {} class D {} fn wrong(c: C): D { return c; }",
        "pointer": "class C {} fn wrong(c: C): void { unsafe(() => { const p = addressOf(c); }); }",
        "conversion": "class C { n: number = 0; } interface I { n: number; } fn wrong(c: C): I { return c; }",
        "extern": "class C {} declare fn foreign(c: C): void;",
        "args": "class C { constructor(n: number) {} } fn bad(): void { new C(true); }",
        "retired": "@value class C {}",
    }.items():
        source = fixture(label + ".xts", sample)
        result = json.loads(xtsc("--check", "--json", source, status=1))
        assert not result["success"] and result["diagnostics"], (label, result)
        assert Path(result["diagnostics"][0]["path"]).resolve() == source, (label, result)

    decl = directory / "public.d.xts"
    result = json.loads(xtsc(library, "--emit=decl", "-o", decl, status=1))
    assert result["diagnostics"][0]["code"] == "unsupported_c_class_export" and not decl.exists(), result
    peak = fixture("peak.xts", PEAK)
    xtsc(peak, "--emit=c", "-o", directory / "peak.c")
    harness = fixture("lifetime.c", ALLOCATIONS)
    invoke([cc, "-std=gnu11", "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
            "-I", sources / "src", harness, "-o", directory / "lifetime"], directory)
    print(invoke([directory / "lifetime"], directory).strip(), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--bundle", type=Path)
    group.add_argument("--compiler", type=Path)
    args = parser.parse_args()
    stages = bundle_compilers(args.bundle.resolve()) if args.bundle else [args.compiler.resolve()]
    sources = args.bundle.resolve() / "sources" if args.bundle else ROOT
    for stage in stages:
        with tempfile.TemporaryDirectory(prefix="xts-classes-") as temp:
            verify(stage, sources, Path(temp).resolve())
    print("Verified native classes, readonly and string fields, local storage, nested C borrows, module calls, diagnostics and arena cleanup.")


if __name__ == "__main__":
    main()
