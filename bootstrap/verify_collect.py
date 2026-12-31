#!/usr/bin/env python3
"""Exercise the native collect module through the checker, driver and generated C."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from bootstrap import ROOT
from self_host import bundle_compilers


IMPORT = 'import { Map } from "collect";\n'
SET_IMPORT = 'import { Set } from "collect";\n'
HELPERS = IMPORT + """export fn make(): Map<i32, i32> { return new Map<i32, i32>(); }
export fn pass(m: Map<i32, i32>): Map<i32, i32> { return m; }
export fn find(m: Map<i32, i32>, k: i32): i32 | null { return m.get(k); }
export fn length(m: Map<i32, i32>): usize { return m.size; }
"""
PROGRAM = IMPORT + """import { make, pass, find, length } from "./helpers";
class Sequence {
  step: i32 = 0;
  next(): i32 { this.step++; return this.step; }
}
fn receiver(s: Sequence, m: Map<i32, i32>): Map<i32, i32> { s.next(); return m; }
fn matches(item: i32 | null, value: i32): boolean {
  if (item != null) { return item == value; }
  return false;
}
fn main(): i32 {
  const m = make();
  const alias = pass(m);
  const independent = make();
  if (length(m) != 0 || m.has(0) || m.delete(0)) { return 1; }
  const absent = find(alias, 0);
  if (absent != null) { return 2; }
  // Exercise deletion and reinsertion while other keys remain resident.
  m.set(0, 0);
  m.set(18, 7);
  m.set(1, -31);
  const old = find(m, 18);
  if (!alias.delete(0) || alias.delete(0) || !m.has(1)) { return 3; }
  alias.set(18, 42);
  if (m.size != 2 || !matches(old, 7) || !matches(find(m, 18), 42)) { return 4; }
  m.set(0, 0);
  if (!matches(alias.get(0), 0) || independent.has(0) || independent.size != 0) { return 5; }

  const s = new Sequence();
  receiver(s, m).set(s.next(), s.next());
  if (!matches(receiver(s, alias).get(s.next() - 3), 3)) { return 6; }
  if (!receiver(s, m).has(s.next() - 5) || !receiver(s, m).delete(s.next() - 7)) { return 7; }
  if (receiver(s, alias).size != 3 || s.step != 10) { return 8; }

  const table = new Map<i32, i32>();
  const view = pass(table);
  for (let i: i32 = 0; i < 4096; i++) { table.set(i * 31 - 60000, i * 3); }
  for (let i: i32 = 0; i < 4096; i++) {
    const k = i * 31 - 60000;
    if (!matches(find(view, k), i * 3)) { return 9; }
    if (i % 3 == 0) { if (!view.delete(k) || view.delete(k)) { return 10; } }
  }
  if (length(table) != 2730) { return 11; }
  for (let i: i32 = 4095; i >= 0; i--) {
    const k = i * 31 - 60000;
    if (i % 3 == 0) {
      if (view.has(k)) { return 12; }
      table.set(k, 0 - i);
    }
  }
  if (length(view) != 4096) { return 13; }
  for (let i: i32 = 0; i < 4096; i++) {
    let expected = i * 3;
    if (i % 3 == 0) { expected = 0 - i; }
    if (!matches(view.get(i * 31 - 60000), expected)) { return 14; }
  }
  return 0;
}
"""

CHURN = IMPORT + """export fn churn(rounds: i32): i32 {
  const table = new Map<i32, i32>();
  for (let r: i32 = 0; r < rounds; r++) {
    for (let i: i32 = 0; i < 4096; i++) { table.set(i, r); }
    for (let i: i32 = 0; i < 4096; i++) {
      const found = table.get(i);
      if (found == null) { return 1; }
      if (found != r || !table.delete(i)) { return 2; }
    }
    if (table.size != 0) { return 3; }
  }
  return 0;
}
declare fn reenter(): i32;
export fn outer(): i32 {
  const held = new Map<i32, i32>();
  held.set(17, 99);
  let status: i32 = 0;
  unsafe(() => { status = reenter(); });
  if (status != 0) { return 4; }
  const saved = held.get(17);
  if (saved == null) { return 5; }
  if (saved != 99 || !held.delete(17)) { return 6; }
  return 0;
}
"""

# Count allocations made by the generated C, including the object arena and
# the map's backing buffers. Re-enter the same exported function from C.
TRACK_ALLOCATIONS = r"""#include <stdio.h>
#include <stdlib.h>
size_t live, peak;
static void added(void *p) {
  if (p && ++live > peak) peak = live;
}
static void *tracked_malloc(size_t n) { void *p = malloc(n); added(p); return p; }
static void *tracked_calloc(size_t n, size_t width) { void *p = calloc(n, width); added(p); return p; }
static void *tracked_realloc(void *old, size_t n) {
  if (n == 0) abort();
  int fresh = old == NULL;
  void *p = realloc(old, n);
  if (fresh) added(p);
  return p;
}
static void tracked_free(void *p) { if (p) { if (!live) abort(); live--; } free(p); }
#define malloc tracked_malloc
#define calloc tracked_calloc
#define realloc tracked_realloc
#define free tracked_free
#include "churn.c"
"""
CHECK_LIFECYCLE = r"""#include "churn.h"
#include <stdio.h>
extern size_t live, peak;
int32_t reenter(void) { return ENTRY(2); }
int main(void) {
  if (ENTRY(1) || live || !peak) return 1;
  size_t first = peak;
  for (unsigned i = 0; i != 4; i++) {
    peak = 0;
    if (ENTRY(6) || live || peak > first * 2 + 2) return 2;
    if (OUTER() || live) return 3;
  }
  printf("peak=%zu live=%zu\n", peak, live);
  return 0;
}
"""


KEYS = {"i32": "-2147483648", "u32": "4294967295", "u8": "255", "usize": "65537",
        "string": '"item-" + "界"'}
# Include false, zero and an empty string to distinguish valid values from a missing entry.
VALUES = {"boolean": ("false", "true"), "number": ("0.125", "-4.25"), "string": ('""', '"new-" + "值"'),
          "u8": ("0", "255"), "u32": ("0", "4294967295"), "i32": ("0", "-2147483648"),
          "usize": ("0", "65537")}


def map_values(sources):
    # Keep historical bundle verification independent of the workspace version.
    if (sources / "examples/graphics-math.xts").is_file():
        return {**VALUES, "f32": ("0.25", "-3.5")}
    return VALUES


def map_matrix(values):
    source = [IMPORT, 'import * as std from "std";', 'fn main(): i32 {']
    output = []
    for key, key_expr in KEYS.items():
        lookup = '"item-界"' if key == "string" else key_expr
        for value, (initial, updated) in values.items():
            source.append(f"""
  {{
    const m = new Map<{key}, {value}>();
    const key: {key} = {key_expr};
    if (m.has(key) || m.get(key) != null || m.delete(key)) {{ return 1; }}
    m.set(key, {initial});
    const first = m.get({lookup});
    if (first == null || !m.has({lookup})) {{ return 2; }}
    std.println(first);
    m.set({lookup}, {updated});
    const next = m.get(key);
    if (next == null || m.size != 1) {{ return 3; }}
    std.println(next);
    if (!m.delete(key) || m.size != 0 || m.get({lookup}) != null) {{ return 4; }}
  }}""")
            output.extend(("", "new-值") if value == "string" else (initial, updated))
    source.append('  return 0;\n}')
    return "\n".join(source), "\n".join(output) + "\n"


def edge_keys_program():
    wide_keys = ""
    if sys.maxsize > 2**32:
        wide_keys = """
  const wide = new Map<usize, string>();
  wide.set(1, "low");
  wide.set(4294967297, "high");
  const high = wide.get(4294967297);
  if (high == null || wide.size != 2 || !wide.delete(1) || !wide.has(4294967297)) { return 4; }
  std.println(high);
"""
    return IMPORT + 'import * as std from "std";\n' + """fn main(): i32 {
  const map = new Map<string, i32>();
  map.set("costarring", 12);
  map.set("liquid", 34);
  map.set("", 56);
  const first = map.get("costarring");
  if (first == null || map.size != 3 || !map.delete("costarring")) { return 1; }
  const survivor = map.get("liquid");
  const empty = map.get("");
  if (survivor == null || empty == null || map.has("costarring") || map.size != 2) { return 2; }
  std.println(first);
  std.println(survivor);
  std.println(empty);
""" + wide_keys + "  return 0;\n}\n"


def emitted_maps(source):
    return re.findall(r"^XTS_DEFINE_(?:TEXT_)?MAP\(xts_map_([a-z0-9]+)_([a-z0-9]+),", source, re.M)


def emitted_sets(source):
    return re.findall(r"^XTS_DEFINE_(SET(?:8|32)?)\(xts_set_([a-z0-9]+),", source, re.M)


def set_matrix():
    source = ['import { Map, Set } from "collect";',
              'import { make } from "./set-helpers";',
              'fn main(): i32 {',
              '  const words = new Set<string>();',
              '  words.add("costarring");',
              '  words.add("liquid");',
              '  words.add("");',
              '  if (words.size != 3 || !words.delete("costarring") || !words.has("liquid") || !words.has("")) { return 5; }',
              '  const map = new Map<i32, i32>();',
              '  const numbers = make();',
              '  const alias = numbers;',
              '  map.set(0, 99);',
              '  for (let i: i32 = 0; i < 4096; i++) { numbers.add(i); }',
              '  for (let i: i32 = 0; i < 4096; i++) {',
              '    if (!alias.has(i) || !alias.delete(i) || numbers.has(i)) { return 6; }',
              '  }',
              '  alias.add(0);',
              '  if (numbers.size != 1 || !numbers.has(0) || map.get(0)! != 99) { return 7; }',
              '  numbers.add(-2147483648);',
              '  if (!alias.has(-2147483648) || !alias.delete(-2147483648) || alias.has(-2147483648)) { return 9; }',
              '  const unsigned = new Set<u32>();',
              '  unsigned.add(4294967295);',
              '  if (!unsigned.has(4294967295) || unsigned.has(4294967294)) { return 10; }',
              '  const bytes = new Set<u8>();',
              '  for (let i: u32 = 0; i < 256; i++) { bytes.add(i as u8); }',
              '  if (bytes.size != 256) { return 11; }',
              '  for (let i: u32 = 0; i < 256; i++) {',
              '    if (!bytes.has(i as u8) || !bytes.delete(i as u8) || bytes.has(i as u8)) { return 12; }',
              '  }',
              '  if (bytes.size != 0) { return 13; }']
    for key, key_expr in KEYS.items():
        lookup = '"item-界"' if key == "string" else key_expr
        source.append(f"""
  {{
    const items = new Set<{key}>();
    const key: {key} = {key_expr};
    if (items.size != 0 || items.has(key) || items.delete(key)) {{ return 1; }}
    items.add(key);
    items.add({lookup});
    if (items.size != 1 || !items.has({lookup}) || !items.delete({lookup})) {{ return 2; }}
    if (items.size != 0 || items.has(key) || items.delete(key)) {{ return 3; }}
    items.add({lookup});
    if (items.size != 1 || !items.has(key)) {{ return 4; }}
  }}""")
    if sys.maxsize > 2**32:
        source.extend(['  const wide = new Set<usize>();',
                       '  wide.add(1);',
                       '  wide.add(4294967297);',
                       '  if (wide.size != 2 || !wide.delete(1) || !wide.has(4294967297)) { return 8; }'])
    source.extend(['  return 0;', '}', ''])
    return "\n".join(source)


COLLECTION_PROBE_TEST = r"""#include <assert.h>
#define main xts_set_matrix_main
#include "set-matrix.c"
#undef main

static uint32_t collision_hash(uint32_t key) {
  (void)key;
  return UINT32_MAX;
}

XTS_DEFINE_SET(collision_set, uint32_t, collision_hash, XTS_MAP_EQUAL, XTS_COLLECTION_KEEP)
XTS_DEFINE_MAP(collision_map, uint32_t, uint32_t, collision_hash, XTS_MAP_EQUAL, XTS_COLLECTION_KEEP, XTS_COLLECTION_KEEP)
XTS_DEFINE_TEXT_MAP(text_map, uint32_t, XTS_COLLECTION_KEEP)

static void verify_inline_text_keys(void) {
  text_map map = {0};
  xts_scoped_collection scope = {.table = &map};
  const uint16_t prefix[] = {0, 0xd800, 0xdfff, 0xffff, 0x1234};
  enum { PREFIX = sizeof(prefix) / sizeof(*prefix), EXTRA = 800 };
  for (size_t len = 0; len <= PREFIX; ++len) {
    uint16_t *source = len ? malloc(len * sizeof(*source)) : NULL;
    if (len) {
      assert(source);
      memcpy(source, prefix, len * sizeof(*source));
    }
    text_map_set_in(&map, (xts_string){source, len}, (uint32_t)len, &scope, false, __FILE__, __LINE__);
    free(source);
    assert((scope.strings.block == NULL) == (len <= XTS_MAP_INLINE_KEY_UNITS));
  }

  // Fill past the scalar probe threshold and move mixed key forms on resize.
  for (uint32_t i = 1; i <= EXTRA; ++i) {
    uint16_t units[] = {(uint16_t)i, 0, 0xd800, 0xdfff};
    text_map_set_in(&map, (xts_string){units, 4}, i, &scope, false, __FILE__, __LINE__);
  }
  assert(map.size == PREFIX + 1 + EXTRA && map.capacity > XTS_MAP_SCALAR_CAPACITY);
  for (uint32_t i = 1; i <= EXTRA; ++i) {
    uint16_t units[] = {(uint16_t)i, 0, 0xd800, 0xdfff};
    const xts_string key = {units, 4};
    uint32_t value = 0;
    assert(text_map_find(&map, key, &value) && value == i);
    if (i % 3 == 0) assert(text_map_delete(&map, key));
  }
  for (uint32_t i = 1; i <= EXTRA; ++i) {
    uint16_t units[] = {(uint16_t)i, 0, 0xd800, 0xdfff};
    assert((text_map_lookup(&map, (xts_string){units, 4}) != NULL) == (i % 3 != 0));
  }
  for (size_t len = 0; len <= PREFIX; ++len) {
    const xts_string key = {prefix, len};
    uint32_t value = UINT32_MAX;
    assert(text_map_find(&map, key, &value) && value == len);
    text_map_set_in(&map, key, (uint32_t)len + 100, &scope, false, __FILE__, __LINE__);
    assert(text_map_find(&map, key, &value) && value == len + 100);
  }
  assert(map.size == PREFIX + 1 + EXTRA - EXTRA / 3);
  xts_release_scoped_collection(&scope);
}

static void verify_set32_wrap(void) {
  xts_object_scope objects = {0};
  xts_enter_object_scope(&objects);
  xts_set_u32 words = {0};
  xts_set_u32_add(&words, 0, __FILE__, __LINE__);
  for (uint32_t key = 1; key <= 896; ++key) xts_set_u32_add(&words, key, __FILE__, __LINE__);
  assert(words.capacity > XTS_MAP_SCALAR_CAPACITY && words.size == 897);
  assert(xts_set_u32_has(&words, 0));
  for (uint32_t key = 1; key <= 896; ++key) assert(xts_set_u32_delete(&words, key));
  assert(words.size == 1 && xts_set_u32_has(&words, 0));

  // Force a chain that starts in the last group and wraps into the first.
  enum { CHAIN = 13 };
  uint32_t keys[CHAIN];
  size_t count = 0;
  for (uint32_t key = 1; count < CHAIN; ++key) {
    if (xts_set32_home(key, words.capacity) == words.capacity - XTS_MAP_GROUP_SIZE) keys[count++] = key;
  }
  for (size_t i = 0; i < CHAIN - 1; ++i) xts_set_u32_add(&words, keys[i], __FILE__, __LINE__);
  xts_set_u32_add(&words, keys[4], __FILE__, __LINE__);
  assert(words.size == CHAIN && !xts_set_u32_has(&words, keys[CHAIN - 1]));
  assert(xts_set_u32_delete(&words, keys[0]));
  assert(xts_set_u32_delete(&words, keys[4]));
  assert(!xts_set_u32_has(&words, keys[0]) && !xts_set_u32_delete(&words, keys[4]));
  for (size_t i = 1; i < CHAIN - 1; ++i) assert(xts_set_u32_has(&words, keys[i]) == (i != 4));
  assert(xts_set_u32_delete(&words, 0) && !xts_set_u32_has(&words, 0));
  xts_set_u32_add(&words, keys[4], __FILE__, __LINE__);
  xts_set_u32_add(&words, 0, __FILE__, __LINE__);
  assert(words.size == CHAIN - 1 && xts_set_u32_has(&words, keys[4]) && xts_set_u32_has(&words, 0));
#ifdef XTS_ORDERED_COLLECTIONS
  const uint32_t *buckets = words.storage.data;
  size_t cursor = words.first;
  for (size_t i = 1; i < CHAIN - 1; ++i) {
    if (i == 4) continue;
    assert(cursor && buckets[cursor - 1] == keys[i]);
    cursor = words.order[cursor - 1].next;
  }
  assert(cursor && buckets[cursor - 1] == keys[4]);
  assert(words.order[cursor - 1].next == words.last && words.last == words.capacity + 1);
#endif
  xts_leave_object_scope(&objects);
}

int main(int argc, char **argv) {
  if (xts_set_matrix_main(argc, argv)) return 1;
  verify_set32_wrap();
  verify_inline_text_keys();
  xts_object_scope objects = {0};
  xts_string_scope strings = {0};
  xts_enter_object_scope(&objects);
  xts_enter_string_scope(&strings);

  // All keys land at the last slot of each capacity, so the probe must cross
  // group boundaries and wrap around. Growth and backward-shift deletion keep
  // that chain intact.
  enum { COUNT = 896 };
  collision_set keys = {0};
  collision_map values = {0};
  for (uint32_t i = 0; i < COUNT; ++i) {
    collision_set_add(&keys, i, __FILE__, __LINE__);
    collision_map_set(&values, i, i * 2, __FILE__, __LINE__);
  }
  assert(keys.capacity > XTS_MAP_SCALAR_CAPACITY && values.capacity > XTS_MAP_SCALAR_CAPACITY);
  for (uint32_t i = 0; i < COUNT; i += 3) {
    assert(collision_set_delete(&keys, i));
    assert(collision_map_delete(&values, i));
    assert(!collision_set_delete(&keys, i));
  }
  for (uint32_t i = 0; i < COUNT; ++i) {
    uint32_t value = 0;
    bool present = i % 3 != 0;
    assert(collision_set_has(&keys, i) == present);
    assert(collision_map_find(&values, i, &value) == present);
    if (present) assert(value == i * 2);
    collision_set_add(&keys, i, __FILE__, __LINE__);
  }
  assert(keys.size == COUNT && values.size == COUNT - (COUNT + 2) / 3);
  assert(!collision_set_has(&keys, COUNT));
#ifdef XTS_ORDERED_COLLECTIONS
  const collision_map_slot *slots = (const void *)xts_map_slots(values.storage.data, values.capacity);
  size_t cursor = values.first, previous = 0;
  for (uint32_t i = 0; i < COUNT; ++i) {
    if (i % 3 == 0) continue;
    assert(cursor && slots[cursor - 1].key == i && slots[cursor - 1].value == i * 2);
    assert(values.order[cursor - 1].previous == previous);
    previous = cursor;
    cursor = values.order[cursor - 1].next;
  }
  assert(!cursor && previous == values.last);
#endif

  // Exercise short, exact-width, and partially overlapping word loads with
  // exact-size UTF-16 allocations, including NUL and surrogate code units.
  xts_set_string text = {0};
  uint16_t query[40] = {0, 0xd800, 0xdfff, 0xffff};
  for (size_t length = 0; length <= sizeof(query) / sizeof(*query); ++length) {
    uint16_t *borrow = length ? malloc(length * sizeof(*borrow)) : NULL;
    if (length) {
      assert(borrow);
      memcpy(borrow, query, length * sizeof(*borrow));
    }
    xts_set_string_add(&text, (xts_string){borrow, length}, __FILE__, __LINE__);
    free(borrow);
    assert(xts_set_string_has(&text, (xts_string){query, length}));
    if (length) {
      query[length - 1] ^= 1;
      assert(!xts_set_string_has(&text, (xts_string){query, length}));
      query[length - 1] ^= 1;
    }
  }
  assert(text.size == 41);
  xts_leave_string_scope(&strings);
  xts_leave_object_scope(&objects);
  return 0;
}
"""


def verify_sets(compiler, xtsc, fixture, directory, sources, cc):
    example = sources / "examples/set.xts"
    expected = "1\ntrue\ntrue\nfalse\n"
    assert xtsc("run", example, "--cc", cc).stdout == expected
    invoke([compiler, "fmt", "--check", example], directory)

    fixture("set-helpers.xts", SET_IMPORT + "export fn make(): Set<i32> { return new Set<i32>(); }")
    matrix = fixture("set-matrix.xts", set_matrix())
    split = ("--release", "--incremental", "--cache-dir", directory / "set-cache")
    for flags in ((), ("--release",), split, split):
        assert xtsc("run", matrix, "--cc", cc, *flags).stdout == ""

    generated = directory / "set-matrix.c"
    xtsc(matrix, "--emit=c", "-o", generated)
    emitted = generated.read_text()
    assert emitted.count('#include "runtime/map.c"') == 1
    assert emitted_maps(emitted) == [("i32", "i32")]
    narrow = "SET8" if (sources / "examples/byte-set.xts").is_file() else "SET32"
    expected_sets = [(narrow, "u8"), ("SET32", "u32"), ("SET32", "i32"), ("SET", "usize"), ("SET", "string")]
    assert sorted(emitted_sets(emitted)) == sorted(expected_sets)
    probe = fixture("collection-probe.c", COLLECTION_PROBE_TEST)
    invoke([cc, "-std=c11", "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
            "-I", sources / "src", probe, "-lm", "-o", "set-matrix-san"], directory)
    invoke([directory / "set-matrix-san"], directory)

    integers = fixture("integer-set.xts", SET_IMPORT +
                       "fn main(): void { const s = new Set<i32>(); s.add(1); }")
    xtsc(integers, "--emit=c", "-o", generated)
    emitted = generated.read_text()
    assert '#include "runtime/map.c"' in emitted and '#include "runtime/strings.c"' not in emitted
    assert not emitted_maps(emitted)
    assert emitted_sets(emitted) == [("SET32", "i32")]

    annotation = fixture("only-set-type.xts", SET_IMPORT +
                         "fn ignore(s: Set<string>): void {} fn main(): void {}")
    xtsc(annotation, "--emit=c", "-o", generated)
    assert '#include "runtime/map.c"' not in generated.read_text()

    fixture("user-set.xts", "export class Set<i32> { id: i32 = 42; }")
    user = fixture("use-local-set.xts", 'import { Set } from "./user-set";\n'
                   'fn main(): i32 { return new Set<i32>().id - 42; }')
    xtsc("run", user, "--cc", cc)
    xtsc(user, "--emit=c", "-o", generated)
    assert '#include "runtime/map.c"' not in generated.read_text()

    for expression, code in [
        ("new Set()", "invalid_type_arguments"),
        ("new Set<boolean>()", "invalid_type_arguments"),
        ("new Set<i32, i32>()", "invalid_type_arguments"),
        ("new Set<i32>(0)", "argument_count"),
        ('new Set<i32>().add("bad")', "argument_type"),
        ("new Set<string>().size = 0", "readonly_field_assignment"),
        ("setAdd(new Set<i32>(), 1)", "unknown_function"),
    ]:
        invalid = fixture("invalid-set.xts", SET_IMPORT + f"fn main(): void {{ {expression}; }}")
        checked = json.loads(xtsc("--check", "--json", invalid, status=1).stdout)
        diagnostic, = checked["diagnostics"]
        assert diagnostic["path"] == str(invalid) and diagnostic["code"] == code, diagnostic
    for body, code in [
        ("fn convert(s: Set<i32>): Set<u32> { return s; }", "type_mismatch"),
        ("declare fn leak(): Set<i32>;", "unsupported_class_abi"),
        ('''import * as json from "json";
fn serialize(s: Set<string>): string { return json.stringify(s); }''', "unsupported_json_type"),
    ]:
        invalid = fixture("invalid-set.xts", SET_IMPORT + body)
        checked = json.loads(xtsc("--check", "--json", invalid, status=1).stdout)
        diagnostic, = checked["diagnostics"]
        assert diagnostic["path"] == str(invalid) and diagnostic["code"] == code, diagnostic


def invoke(command, cwd, *, status=0):
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=60)
    assert result.returncode == status, (command, result.returncode, result.stdout, result.stderr)
    return result


def verify_numeric_set_keys(xtsc, fixture, directory, sources, cc):
    fixture("fill-keys.xts", SET_IMPORT + '''export fn fill(s: Set<string>): void {
  for (let i: i32 = 0; i < 2048; i++) { s.add((i.toString())); s.add(i.toString()); }
  s.add((4294967295 as u32).toString());
  s.add((1.0 / 0.0).toString());
  s.add((0.0 / 0.0).toString());
  s.add((-0.0).toString());
}
''')
    program = fixture("temporary-keys.xts", SET_IMPORT + '''import { fill } from "./fill-keys";
import * as std from "std";
fn receiver(s: Set<string>): Set<string> { std.println("receiver"); return s; }
fn key(): number { std.println("key"); return 120000; }
fn saved(n: number): string { return n.toString(); }
fn main(): i32 {
  const s = new Set<string>();
  fill(s);
  receiver(s).add(key().toString());
  for (let i: i32 = 0; i < 2048; i++) { if (!s.has(i.toString())) { return 1; } }
  if (s.size != 2052 || !s.has("4294967295") || !s.has("Infinity") || !s.has("NaN") || !s.has(saved(120000))) { return 2; }
  return 0;
}
''')
    expected = "receiver\nkey\n"
    split = ("--release", "--incremental", "--cache-dir", directory / "temporary-keys-cache")
    for flags in ((), ("--release",), split, split):
        assert xtsc("run", program, "--cc", cc, *flags).stdout == expected
    emitted = directory / "temporary-keys.c"
    xtsc(program, "--emit=c", "-o", emitted)
    c = emitted.read_text()
    assert "= xts_i32_text(" in c and "= xts_number_text(" in c and "= xts_own_string(xts_number_text(" in c
    binary = directory / "temporary-keys-san"
    invoke([cc, "-std=c11", "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
            "-fsanitize-address-use-after-scope", "-I", sources / "src", emitted, "-lm", "-o", binary], directory)
    assert invoke(["/usr/bin/env", "ASAN_OPTIONS=detect_stack_use_after_return=1", binary], directory).stdout == expected

    alternate = directory / "custom-keys"
    alternate.mkdir()
    standard = alternate / "std.xts"
    standard.write_bytes((sources / "stdlib/std.xts").read_bytes())
    collect = alternate / "collect.xts"
    canonical = (sources / "stdlib/collect.xts").read_text()
    sample = fixture("custom-keys.xts", SET_IMPORT + '''fn main(): void {
  const table = new Set<string>();
  table.add((42 as number).toString());
}
''')
    # A replacement can keep the signature and add observable behavior.
    collect.write_text(canonical)
    assert xtsc("run", sample, "--cc", cc, *split, std=standard).stdout == ""
    collect.write_text('import * as std from "std";\n' +
                       canonical.replace("setAdd(this, key);", "std.println(key); setAdd(this, key);"))
    assert xtsc("run", sample, "--cc", cc, *split, std=standard).stdout == "42\n"
    xtsc(sample, "--emit=c", "-o", emitted, std=standard)
    fallback = emitted.read_text()
    assert "= xts_own_string(xts_number_text(" in fallback
    assert "cleanup(xts_release_scoped_collection)" not in fallback


def verify_scope_allocations(fixture, generated, directory, sources, cc, peak_limit):
    counter = fixture(generated.stem + "-counter.c", r'''#include <assert.h>
#include <stdlib.h>
static size_t live, peak;
static void *count_allocation(void *p) {
  if (p && ++live > peak) peak = live;
  return p;
}
static void *count_malloc(size_t n) { return count_allocation(malloc(n)); }
static void *count_calloc(size_t n, size_t width) { return count_allocation(calloc(n, width)); }
static void count_free(void *p) { if (p) { assert(live); --live; } free(p); }
#define malloc count_malloc
#define calloc count_calloc
#define free count_free
#define main xts_scopes_main
#include "@GENERATED@"
#undef main
int main(int argc, char **argv) {
  assert(xts_scopes_main(argc, argv) == 0);
  assert(live == 0 && peak >= 2 && peak <= @LIMIT@);
  return 0;
}
'''.replace("@GENERATED@", generated.name).replace("@LIMIT@", str(peak_limit)))
    binary = directory / (generated.stem + "-san")
    invoke([cc, "-std=c11", "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
            "-fsanitize-address-use-after-scope", "-I", sources / "src", counter, "-lm", "-o", binary], directory)
    invoke(["/usr/bin/env", "ASAN_OPTIONS=detect_stack_use_after_return=1", binary], directory)


def verify_scoped_sets(xtsc, fixture, directory, sources, cc):
    source = fixture("scoped-sets.xts", SET_IMPORT + '''fn once(n: i32): usize {
  const inner = new Set<string>();
  inner.add(n.toString());
  return inner.size;
}
fn main(): i32 {
  let total: usize = 0;
  for (let i: i32 = 0; i < 4096; i++) {
    const table: Set<string> = new Set<string>();
    table.add((42 as i32).toString());
    if (i == 0) { continue; }
    if (i == 4095) { break; }
    const needle: number = 42;
    if (!table.has((needle.toString())) || !table.delete(needle.toString()) || table.size != 0) { return 1; }
    table.add("where");
    total = total + once(i);
  }
  if (total != 4094) { return 2; }
  return 0;
}
''')
    split = ("--release", "--incremental", "--cache-dir", directory / "scoped-sets-cache")
    for flags in ((), ("--release",), split, split):
        assert xtsc("run", source, "--cc", cc, *flags).stdout == ""
    generated = directory / "scoped-sets.c"
    xtsc(source, "--emit=c", "-o", generated)
    assert generated.read_text().count("cleanup(xts_release_scoped_collection)") == 2
    # Every early exit releases the current scope. Under nested use there
    # can be at most two live tables and their two owned string buffers.
    verify_scope_allocations(fixture, generated, directory, sources, cc, 4)
    binary = directory / "scoped-sets-san"

    source = fixture("escaping-sets.xts", SET_IMPORT + '''fn make(n: number): Set<string> {
  const result = new Set<string>();
  result.add(n.toString());
  return ((result));
}
fn touch(s: Set<string>): void { s.add("passed"); }
fn main(): i32 {
  const returned = make(42);
  const passed = new Set<string>();
  touch((passed));
  const original = new Set<string>();
  const alias = (original);
  alias.add("alias");
  if (!returned.has("42") || !passed.has("passed") || !original.has("alias")) { return 1; }
  return 0;
}
''')
    for flags in (("--release",), split):
        assert xtsc("run", source, "--cc", cc, *flags).stdout == ""
    xtsc(source, "--emit=c", "-o", generated)
    # Only the third set is confined to this scope, via an immutable alias.
    expected_owners = int((sources / "examples/scoped-collections.xts").is_file())
    assert generated.read_text().count("cleanup(xts_release_scoped_collection)") == expected_owners

    invalid = fixture("address-of-set-size.xts", SET_IMPORT + '''fn main(): void {
  const local = new Set<string>();
  unsafe(() => { const field = addressOf(local.size); });
}
''')
    checked = json.loads(xtsc(invalid, "--check", "--json", status=1).stdout)
    diagnostic, = checked["diagnostics"]
    assert diagnostic["code"] == "readonly_field_assignment", diagnostic

    source = fixture("separate-ownership.xts", SET_IMPORT + '''fn text(n: number): string {
  const local = new Set<string>();
  local.add(n.toString());
  return (n + 1).toString();
}
fn main(): i32 {
  const retained = new Set<string>();
  retained.add(text(41));
  if (!retained.has("42")) { return 1; }
  return 0;
}
''')
    xtsc(source, "--emit=c", "-o", generated)
    assert generated.read_text().count("cleanup(xts_release_scoped_collection)") == 2
    invoke([cc, "-std=c11", "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
            "-I", sources / "src", generated, "-lm", "-o", binary], directory)
    invoke([binary], directory)


def verify_scoped_maps(xtsc, fixture, directory, sources, cc):
    importing = 'import { Map } from "collect";\n'
    source = fixture("scoped-maps.xts", importing + '''fn grouped(value: number): boolean {
  const table = new Map<string, string>();
  for (let j: i32 = 0; j < 200; j++) {
    table.set((j.toString()), value.toString());
  }
  const key: i32 = 12;
  return table.size == 200 && table.has(key.toString()) && table.delete(key.toString()) && table.size == 199;
}

fn main(): i32 {
  for (let i: i32 = 0; i < 1000; i++) {
    if (!grouped(i as number)) { return 1; }
    const table: Map<i32, i32> = new Map<i32, i32>();
    table.set(i, i + 1);
    if (i == 0) { continue; }
    if (i == 999) { break; }
    if (table.get(i)! != i + 1) { return 2; }
  }
  return 0;
}
''')
    split = ("--release", "--incremental", "--cache-dir", directory / "scoped-maps-cache")
    for flags in ((), ("--release",), split, split):
        assert xtsc("run", source, "--cc", cc, *flags).stdout == ""
    generated = directory / "scoped-maps.c"
    xtsc(source, "--emit=c", "-o", generated)
    c = generated.read_text()
    assert c.count("cleanup(xts_release_scoped_collection)") == 2
    assert "xts_map_string_string_set_in(&" in c and "xts_map_i32_i32_set_in(&" in c
    assert "= xts_number_text(" in c and "xts_own_string(xts_number_text(" not in c
    verify_scope_allocations(fixture, generated, directory, sources, cc, 4)

    escaping = fixture("map-string-lifetime.xts", importing + '''import * as std from "std";
fn announced(value: i32): i32 { std.print(value); return value; }
fn text(): string {
  const table = new Map<string, string>();
  table.set((announced(4).toString()), announced(2).toString());
  const previous = table.get("4")!;
  table.set("4", "replacement");
  table.delete("4");
  return previous;
}
fn make(key: i32, value: number): Map<string, string> {
  const table = new Map<string, string>();
  table.set(key.toString(), value.toString());
  return table;
}
fn main(): void {
  const previous = text();
  std.println(previous);
  const table = make(5, 41);
  const alias = table;
  alias.set("x", "shared");
  std.println(table.get("5")!);
  std.println(table.get("x")!);
}
''')
    expected = "422\n41\nshared\n"
    for flags in (("--release",), split):
        assert xtsc("run", escaping, "--cc", cc, *flags).stdout == expected
    xtsc(escaping, "--emit=c", "-o", generated)
    assert generated.read_text().count("cleanup(xts_release_scoped_collection)") == 1
    binary = directory / "map-string-lifetime-san"
    invoke([cc, "-std=c11", "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
            "-fsanitize-address-use-after-scope", "-I", sources / "src", generated, "-lm", "-o", binary], directory)
    assert invoke(["/usr/bin/env", "ASAN_OPTIONS=detect_stack_use_after_return=1", binary], directory).stdout == expected

    alternate = directory / "custom-map"
    alternate.mkdir()
    standard = alternate / "std.xts"
    standard.write_bytes((sources / "stdlib/std.xts").read_bytes())
    collect = alternate / "collect.xts"
    canonical = (sources / "stdlib/collect.xts").read_text()
    sample = fixture("custom-map.xts", importing + '''fn main(): void {
  const table = new Map<string, string>();
  table.set((42 as number).toString(), (41 as number).toString());
}
''')
    collect.write_text('import * as std from "std";\n' + canonical.replace(
        "mapSet(this, key, value);", "std.println(key); std.println(value); mapSet(this, key, value);"))
    assert xtsc("run", sample, "--cc", cc, *split, std=standard).stdout == "42\n41\n"
    xtsc(sample, "--emit=c", "-o", generated, std=standard)
    c = generated.read_text()
    assert "cleanup(xts_release_scoped_collection)" not in c
    assert c.count("= xts_own_string(xts_number_text(") == 2

    collect.write_text('import * as std from "std";\n' + canonical.replace(
        "readonly size: usize = 0;", 'readonly size: usize = 0;\n  constructor() { std.println("constructed"); }', 1))
    assert xtsc("run", sample, "--cc", cc, *split, std=standard).stdout == "constructed\n"
    xtsc(sample, "--emit=c", "-o", generated, std=standard)
    assert "cleanup(xts_release_scoped_collection)" not in generated.read_text()


def verify_borrowed_strings(xtsc, fixture, directory, sources, cc):
    # C owns three transient buffers. The second key has equal code units in
    # independent storage. Both the key and previously read value must survive
    # release of C memory, overwrites, table growth and backward-shift deletion.
    program = fixture("borrowed.xts", 'import { Map, Set } from "collect";\n' + '''declare fn releaseInput(): void;
declare fn verifyUnits(value: string): i32;
export fn capture(key: string, equalKey: string, value: string): i32 {
  const table = new Map<string, string>();
  table.set(key, value);
  unsafe(() => { releaseInput(); });
  if (!table.has(equalKey)) { return 1; }
  const saved = table.get(equalKey);
  if (saved == null) { return 2; }
  table.set(equalKey, "");
  for (let i: i32 = 0; i < 128; i++) { table.set(`key${i}`, "grow"); }
  if (table.size != 129) { return 3; }
  const replaced = table.get(equalKey);
  if (replaced == null) { return 4; }
  if (replaced.length != 0 || !table.delete(equalKey) || table.has(equalKey)) { return 5; }
  unsafe(() => { return verifyUnits(saved); });
}
export fn captureSet(key: string, equalKey: string, prefix: string): i32 {
  const table = new Set<string>();
  table.add(key);
  table.add(equalKey);
  unsafe(() => { releaseInput(); });
  if (table.size != 1 || !table.has(equalKey) || table.has(prefix)) { return 1; }
  for (let i: i32 = 0; i < 128; i++) { table.add(`set${i}`); }
  if (table.size != 129 || !table.delete(equalKey) || table.has(equalKey)) { return 2; }
  return 0;
}
''')
    generated = directory / "borrowed.c"
    xtsc(program, "--emit=c", "-o", generated)
    header = generated.with_suffix(".h").read_text()
    entry, = re.findall(r"\b(xts_api_capture_[0-9a-f]+)\(", header)
    set_entry, = re.findall(r"\b(xts_api_captureSet_[0-9a-f]+)\(", header)
    fixture("map_callback.c", '''#include "borrowed.h"
#include <stdlib.h>
#include <string.h>
static const uint16_t k[] = {0xd800,0,0x61,0xdfff};
static const uint16_t v[] = {0x78,0,0xd83d,0xde00,0xd800};
static uint16_t *key, *value;
void releaseInput(void) { free(key); free(value); }
int32_t verifyUnits(xts_string s) {
  return s.len != sizeof(v)/sizeof(*v) || memcmp(s.data, v, sizeof(v)) != 0;
}
int main(void) {
  for (unsigned i = 0; i < 4; ++i) {
    key = malloc(sizeof(k)); value = malloc(sizeof(v));
    if (!key || !value) abort();
    memcpy(key, k, sizeof(k)); memcpy(value, v, sizeof(v));
    if (MAP_ENTRY((xts_string){key,4}, (xts_string){k,4}, (xts_string){value,5})) return 1;
    key = malloc(sizeof(k));
    if (!key) abort();
    memcpy(key, k, sizeof(k));
    value = NULL;
    if (SET_ENTRY((xts_string){key,4}, (xts_string){k,4}, (xts_string){k,3})) return 2;
  }
  return 0;
}
'''.replace("MAP_ENTRY", entry).replace("SET_ENTRY", set_entry))
    binary = directory / "map-callback"
    invoke([cc, "-std=gnu11", "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
            "-I", sources / "src", generated, "map_callback.c", "-o", binary], directory)
    invoke([binary], directory)


def verify(compiler, sources, directory, cc):
    standard = sources / "stdlib/std.xts"

    def xtsc(*args, status=0, std=standard):
        return invoke([compiler, *args, "--std", std, "--runtime-dir", sources / "src"],
                      directory, status=status)

    def fixture(name, content):
        path = directory / name
        path.write_text(content, encoding="utf-8")
        return path

    verify_sets(compiler, xtsc, fixture, directory, sources, cc)
    verify_numeric_set_keys(xtsc, fixture, directory, sources, cc)
    verify_scoped_sets(xtsc, fixture, directory, sources, cc)
    verify_scoped_maps(xtsc, fixture, directory, sources, cc)

    example = sources / "examples/map.xts"
    expected = "stored zero = 0\nmissing\nsize = 257\nreinserted = -7\n"
    assert xtsc("run", example, "--cc", cc).stdout == expected
    invoke([compiler, "fmt", "--check", example], directory)
    fixture("helpers.xts", HELPERS)
    main = fixture("main.xts", PROGRAM)
    cache = directory / "cache"
    for flags in ([], ["--release"], ["--release", "--incremental", "--cache-dir", cache]):
        assert xtsc("run", main, "--cc", cc, *flags).stdout == ""

    verify_borrowed_strings(xtsc, fixture, directory, sources, cc)

    collisions = fixture("edge-keys.xts", edge_keys_program())
    invoke([compiler, "fmt", collisions], directory)
    invoke([compiler, "fmt", "--check", collisions], directory)
    expected = "12\n34\n56\n" + ("high\n" if sys.maxsize > 2**32 else "")
    assert xtsc("run", collisions, "--cc", cc).stdout == expected

    values = map_values(sources)
    matrix_source, expected = map_matrix(values)
    matrix = fixture("matrix.xts", matrix_source)
    assert xtsc("run", matrix, "--cc", cc, "--release").stdout == expected
    matrix_c = directory / "matrix.c"
    xtsc(matrix, "--emit=c", "-o", matrix_c)
    emitted = matrix_c.read_text()
    assert emitted.count('#include "runtime/map.c"') == 1
    assert sorted(emitted_maps(emitted)) == sorted((k, v) for k in KEYS for v in values)
    assert emitted.count("XTS_DEFINE_TEXT_MAP(") == len(values)
    assert not emitted_sets(emitted)
    invoke([cc, "-std=gnu11", "-O1", "-fno-omit-frame-pointer", "-fsanitize=address,undefined",
            "-fno-sanitize-recover=all", "-I", sources / "src", matrix_c, "-lm", "-o", "matrix-san"], directory)
    checked = invoke([directory / "matrix-san"], directory)
    assert checked.stdout == expected and not checked.stderr, checked

    native = fixture("churn.xts", CHURN)
    generated = directory / "churn.c"
    xtsc(native, "--emit=c", "-o", generated)
    assert emitted_maps(generated.read_text()) == [("i32", "i32")]
    header = generated.with_suffix(".h").read_text()
    entry, = re.findall(r"\b(xts_api_churn_[0-9a-f]+)\(", header)
    outer, = re.findall(r"\b(xts_api_outer_[0-9a-f]+)\(", header)
    fixture("instrumented.c", TRACK_ALLOCATIONS)
    fixture("lifecycle.c", CHECK_LIFECYCLE.replace("ENTRY", entry).replace("OUTER", outer))
    invoke([cc, "-std=gnu11", "-O1", "-fno-omit-frame-pointer", "-fsanitize=address,undefined",
            "-fno-sanitize-recover=all", "-I", sources / "src", "instrumented.c", "lifecycle.c",
            "-o", "lifecycle"], directory)
    stats = invoke([directory / "lifecycle"], directory)
    assert re.fullmatch(r"peak=[1-9][0-9]* live=0\n", stats.stdout) and not stats.stderr, stats

    plain_c = directory / "plain.c"
    for text in ("fn main(): i32 { return 0; }\n",
                 IMPORT + "fn plain(m: Map<string, number>): void {} fn main(): void {}",
                 IMPORT + 'fn empty(): i32 | null { return null; }\n'
                 'fn main(): i32 { const x = empty(); if (x != null) { return x; } return 0; }'):
        plain = fixture("plain.xts", text)
        xtsc(plain, "--emit=c", "-o", plain_c)
        emitted = plain_c.read_text()
        assert '#include "runtime/map.c"' not in emitted and not emitted_maps(emitted)

    # Only the bundled declaration acquires hash table storage.
    fixture("lookalike.xts", "export class Map { fresh: i32 = 27; }\n")
    lookalike = 'import { Map } from "./lookalike";\n'
    local = fixture("ordinary.xts", lookalike + "fn main(): i32 { return new Map().fresh - 27; }")
    xtsc("run", local, "--cc", cc)
    invalid = [
        ("", "fn main(): void { const m = new Map<i32, i32>(); }", "unknown_generic_type"),
        (lookalike, "fn main(): void { const m = new Map<i32, i32>(); }", "unknown_generic_type"),
        (IMPORT, "fn f(): void { const m = new Map(); }", "invalid_type_arguments"),
        (IMPORT, "fn f(): void { const m = new Map<i32>(); }", "invalid_type_arguments"),
        (IMPORT, "fn f(): void { const m = new Map<number, i32>(); }", "invalid_type_arguments"),
        (IMPORT, "fn f(): void { const m = new Map<boolean, string>(); }", "invalid_type_arguments"),
        (IMPORT, "fn f(): void { const m = new Map<i32, void>(); }", "invalid_type_arguments"),
        (IMPORT, "fn f(m: Map<i32, string>): Map<u32, string> { return m; }", "type_mismatch"),
        (IMPORT, "fn f(m: Map<string, boolean>): void { m.set(1, false); }", "argument_type"),
        (IMPORT, 'fn f(m: Map<string, boolean>): void { m.set("k", 1); }', "argument_type"),
        (IMPORT, 'fn f(m: Map<string, boolean>): void { mapGet(m, "key"); }', "unknown_function"),
        (IMPORT, 'fn f(m: Map<string, boolean>): void { mapSet(m, "key", false); }', "unknown_function"),
        (IMPORT, "fn f(): void { const m = new Map<i32, i32>(1); }", "argument_count"),
        (IMPORT, 'fn f(m: Map<i32, i32>): void { m.set("k", 1); }', "argument_type"),
        (IMPORT, "fn f(m: Map<i32, i32>): i32 { return m.set(1, 2); }", "type_mismatch"),
        (IMPORT, "fn f(m: Map<i32, i32>): i32 { return m.get(1); }", "type_mismatch"),
        (IMPORT, "fn f(m: Map<i32, i32>): void { m.size = 0; }", "readonly_field_assignment"),
        (IMPORT, "declare fn leak(): Map<i32, i32>;", "unsupported_class_abi"),
        (IMPORT, "fn leak(p: Ptr<Map<i32, i32>>): void {}", "invalid_class_pointer"),
        (IMPORT + 'import * as json from "json";\n',
         "fn encode(m: Map<i32, i32>): string { return json.stringify(m); }", "unsupported_json_type"),
    ]
    for imports, body, code in invalid:
        source = fixture("invalid.xts", imports + body)
        result = xtsc("--check", "--json", source, status=1)
        error = json.loads(result.stdout)
        diagnostic, = error["diagnostics"]
        assert not result.stderr and not error["success"] and diagnostic["path"] == str(source), error
        assert diagnostic["line"] == 1 + imports.count("\n") and diagnostic["code"] == code, error

    retired = fixture("retired.xts", 'import { Map } from "collections";\n'
                       "fn main(): void { const m = new Map<i32, i32>(); }\n")
    error = json.loads(xtsc("--check", "--json", retired, status=1).stdout)
    diagnostic, = error["diagnostics"]
    assert diagnostic["code"] == "unknown_package" and diagnostic["line"] == 1, error

    # All graph files stay at identical paths and retain identical bytes.
    # Only --std changes whether the imported class owns native map storage.
    shadow = directory / "shadow"
    shadow.mkdir()
    alternate = shadow / "std.xts"
    alternate.write_bytes(standard.read_bytes())
    impostor = shadow / "collect.xts"
    impostor.write_bytes((sources / "stdlib/collect.xts").read_bytes())
    relative = fixture("relative.xts", 'import { Map } from "./shadow/collect";\n'
                       'fn main(): i32 { const m = new Map<i32, i32>(); m.set(0, 42);'
                       ' if (m.has(0) && m.size == 1) { return 0; } return 1; }')
    flags = ("run", relative, "--cc", cc, "--incremental", "--cache-dir", cache)
    xtsc(*flags, std=alternate)
    forged = json.loads(xtsc(*flags, status=1).stdout)
    diagnostic, = forged["diagnostics"]
    assert not forged["success"] and diagnostic["path"] == str(impostor) and diagnostic["code"] == "invalid_type_arguments", forged
    xtsc(*flags, std=alternate)

    # A custom standard root cannot change the contracts assumed by native wrappers.
    template = impostor.read_text()
    map_template, set_template = template.split("export class Set", 1)
    consumer = fixture("contract.xts", IMPORT + "fn f(): void { new Map<string, i32>(); }")
    mutations = [
        ("readonly size: usize = 0;", "size: usize = 0;", "invalid_native_map_layout"),
        ("get(key: K): V | null", "get(key: K): boolean", "invalid_native_map_signature"),
        ("set(key: K, value: V)", "set(key: K, value?: V)", "invalid_native_map_signature"),
        ("has(key: K)", "missing(key: K)", "invalid_native_map_signature"),
        ("mapSet(this, key, value)", "mapSet(this, value, value)", "type_mismatch"),
        ("mapGet(this, key)", "mapGet(this, 3)", "type_mismatch"),
    ]
    for old, new, expected_code in mutations:
        assert map_template.count(old) == 1, old
        impostor.write_text(map_template.replace(old, new) + "export class Set" + set_template)
        error = json.loads(xtsc("--check", "--json", consumer, std=alternate, status=1).stdout)
        diagnostic, = error["diagnostics"]
        assert diagnostic["path"] == str(impostor) and diagnostic["code"] == expected_code, diagnostic
    consumer = fixture("set-contract.xts", SET_IMPORT + "fn f(): void { new Set<string>(); }")
    for old, new, code in [
        ("readonly size:", "size:", "invalid_native_set_layout"),
        ("add(key: K)", "add(key?: K)", "invalid_native_set_signature"),
        ("setAdd(this, key)", "mapHas(this, key)", "unknown_function"),
    ]:
        assert set_template.count(old) == 1, old
        impostor.write_text(map_template + "export class Set" + set_template.replace(old, new))
        error = json.loads(xtsc("--check", "--json", consumer, std=alternate, status=1).stdout)
        diagnostic, = error["diagnostics"]
        assert diagnostic["path"] == str(impostor) and diagnostic["code"] == code, diagnostic
    return stats.stdout.strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--compiler", type=Path)
    group.add_argument("--bundle", type=Path)
    args = parser.parse_args()
    sources = args.bundle.resolve() / "sources" if args.bundle else ROOT
    stages = bundle_compilers(args.bundle.resolve()) if args.bundle else [args.compiler.resolve()]
    for compiler in stages:
        with tempfile.TemporaryDirectory(prefix="xts-map-") as tmp:
            stats = verify(compiler, sources, Path(tmp).resolve(), os.environ.get("XTSC_CC", "clang"))
            print(f"{compiler.parent.name}: {len(KEYS) * len(map_values(sources))} Map and {len(KEYS)} Set specializations, diagnostics, cache, C re-entry and sanitizer checks passed ({stats})")


if __name__ == "__main__":
    main()
