#!/usr/bin/env python3
"""Differential checks of the UTF-16 JSON scanner, materialization and lookup."""
import argparse
import json
import math
import os
from pathlib import Path
import random
import struct
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
HARNESS = r'''
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdbool.h>
#include <locale.h>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif
typedef struct { const uint16_t *data; size_t len; } xts_string;
static void xts_trap(const char *why, const char *src, int line) {
  fprintf(stderr, "%s:%d: %s\n", src, line, why);
  abort();
}
#if __has_include("runtime/gc.h")
#define XTS_GC_STATIC_STATE 1
#include "runtime/gc.h"
#endif
#include "runtime/strings.c"
#include "runtime/json_parse.c"

static void read_bytes(void *p, size_t len) {
  if (len && fread(p, 1, len, stdin) != len) exit(2);
}

static xts_string read_units(size_t count) {
  uint16_t *units = malloc((count + 1) * sizeof(*units));
  if (!units) exit(2);
  read_bytes(units, count * sizeof(*units));
  return (xts_string){units, count};
}

static void print_units(xts_string text) {
  for (size_t i = 0; i < text.len; ++i) printf("%04x", (unsigned)text.data[i]);
}

int main(int argc, char **argv) {
#ifdef _WIN32
  _setmode(_fileno(stdin), _O_BINARY);
#endif
  if (argc == 2 && !setlocale(LC_NUMERIC, argv[1])) return 3;
  for (;;) {
    uint32_t header[4];
    size_t len = fread(header, 1, sizeof(header), stdin);
    if (len == 0 && feof(stdin)) return 0;
    if (len != sizeof(header)) return 2;
    xts_string text = read_units(header[2]), key = read_units(header[3]);
    xts_string_scope scope = {0};
    xts_enter_string_scope(&scope);
    size_t pos = 0;
    double number = 0;
    xts_string payload = {0};
    uint32_t tag = xts_json_read(header[0], text, key, header[1], &pos, &number, &payload);
    uint64_t bits;
    memcpy(&bits, &number, sizeof(bits));
    printf("%u %zu %016llx ", (unsigned)tag, pos, (unsigned long long)bits);
    if (tag == XTS_JSON_ARRAY || tag == XTS_JSON_OBJECT)
      print_units(xts_json_container(payload, tag == XTS_JSON_ARRAY));
    else print_units(payload);
    putchar('\n');
    xts_leave_string_scope(&scope);
    free((void *)text.data); free((void *)key.data);
  }
}
'''


def units(text):
    return text.encode("utf-16le", "surrogatepass")


def tokens(text):
    return len(units(text)) // 2


def verify(cc, runtime_dir):
    cases = []
    def add(text, tag, value=None, *, mode=0, index=0, key="", position=0):
        cases.append((text, mode, index, key, tag, value, position))

    for text, tag, value in [
            ("null", 2, None), ("false", 3, None), ("true", 4, None),
            ("  -0\n", 5, -0.0), ("1e999", 5, math.inf), ("-1e-999", 5, -0.0),
            ("3.141592653589793", 5, math.pi), ("5e-324", 5, float("5e-324")),
            ("12" + "1" * 305, 5, float("12" + "1" * 305)),
            (r'"\uD800"', 6, "\ud800"), (r'"a\u0000b"', 6, "a\x00b"),
            ('"中😀"', 6, "中😀"), (r'"\b\f\n\r\t\/\\\""', 6, '\b\f\n\r\t/\\"')]:
        add(text, tag, value)
    for text, off in [
            ("", 0), ("   ", 3), ("00", 1), ("01", 1), ("-.1", 1),
            ("1.", 2), ("1e+", 3), ("truX", 3), ("null\x00", 4),
            ("[true,]", 6), ('{"a",1}', 4), ('{"a":1,}', 7),
            ("false true", 6), ('"\x00"', 1), (r'"\v"', 2), (r'"\u1xf0"', 4),
            ('"😀" x', 5), ("[\u00a0]", 1), ('{"unterminated', 14)]:
        add(text, 0, position=off)
    for text in ["Infinity", "NaN", "+1", "1.", "/*x*/1", "TRUE", "{a:1}", "[,]"]:
        add(text, 0, position=None)
    deep = "[" * 256 + "0" + "]" * 256
    add(deep, 7, deep, position=1)
    add("[" + deep + "]", 0, position=256)

    duplicate = r'{ "k":1, "\u006b":2, "":null, "a\u0000b":"😀" }'
    add(duplicate, 5, 2.0, mode=1, key="k")
    add(duplicate, 2, mode=1, key="")
    add(duplicate, 6, "😀", mode=1, key="a\x00b")
    add(duplicate, 1, mode=1, key="x")
    add(duplicate, 6, "k", mode=3, index=1)
    add(duplicate, 6, "", mode=3, index=2)
    add(duplicate, 1, mode=3, index=4)
    add(" [] ", 0, mode=1, key="k", position=1)
    add("  {} ", 0, mode=2, position=2)
    add("[null, false]", 2, mode=2)
    add("[null, false]", 3, mode=2, index=1)
    add("[0]", 1, mode=2, index=21)
    add('{"chosen":1, "broken":[1,]}', 0, mode=1, key="chosen", position=25)
    add('[ "\ud800" , "a b\\\" c", "😀" ]', 7,
        '["\\ud800","a b\\\" c","😀"]', position=3)

    rng = random.Random(20)
    keys = ["", "\x00", "with spaces", "\\", '"', "é", "😀", "this"]
    def generate(depth):
        kind = rng.randrange(6 if depth else 4)
        if kind == 0: return None
        if kind == 1: return bool(rng.randrange(2))
        if kind == 2: return rng.choice([-0.0, math.pi, 1 << 53, rng.random() * 1e80, 0.00003])
        if kind == 3: return rng.choice(keys)
        if kind == 4: return [generate(depth - 1) for _ in range(rng.randrange(5))]
        return {rng.choice(keys): generate(depth - 1) for _ in range(rng.randrange(6))}

    def expect(raw, value, **kwargs):
        if value is None: add(raw, 2, **kwargs)
        elif value is False: add(raw, 3, **kwargs)
        elif value is True: add(raw, 4, **kwargs)
        elif isinstance(value, (int, float)): add(raw, 5, float(value), **kwargs)
        elif isinstance(value, str): add(raw, 6, value, **kwargs)
        else:
            add(raw, 7 if isinstance(value, list) else 8,
                json.dumps(value, ensure_ascii=False, separators=(",", ":")),
                position=len(value), **kwargs)

    for _ in range(640):
        tree = generate(4)
        raw = json.dumps(tree, ensure_ascii=False, indent=2)
        expect(raw, tree)
        if isinstance(tree, dict):
            for index, (key, item) in enumerate(tree.items()):
                expect(raw, item, mode=1, key=key)
                expect(raw, key, mode=3, index=index)
        elif isinstance(tree, list):
            for index, item in enumerate(tree):
                expect(raw, item, mode=2, index=index)

    frames = bytearray()
    for text, mode, index, key, *_ in cases:
        frames.extend(struct.pack("=4I", mode, index, tokens(text), tokens(key)))
        frames.extend(units(text))
        frames.extend(units(key))

    with tempfile.TemporaryDirectory(prefix="xts-json-parse-") as temporary:
        directory = Path(temporary)
        src = directory / "reader.c"
        src.write_text(HARNESS)
        exe = directory / ("reader.exe" if os.name == "nt" else "reader")
        subprocess.run([cc, "-std=gnu11", "-O1", "-fsanitize=address,undefined",
                        "-fno-sanitize-recover=all", "-I", runtime_dir, src, "-o", exe], check=True)
        env = os.environ.copy()
        if os.name == "nt" and Path(cc).is_absolute():
            env["PATH"] = str(Path(cc).parent) + os.pathsep + env["PATH"]
        for locale in ("C", "fr_FR.UTF-8"):
            run = subprocess.run([exe, locale], input=frames, capture_output=True, timeout=45, env=env)
            if locale != "C" and run.returncode == 3:
                print(f"Optional numeric locale unavailable: {locale}")
                continue
            if run.returncode:
                raise RuntimeError(run.stderr.decode(errors="replace"))
            lines = run.stdout.decode().splitlines()
            assert len(lines) == len(cases)
            for case, line in zip(cases, lines):
                text, mode, index, key, tag, value, position = case
                actual, off, bits, raw = line.split(" ")
                assert int(actual) == tag, (case, line)
                if tag in (0, 7, 8) and position is not None:
                    assert int(off) == position, (case, line)
                if tag == 5:
                    assert int(bits, 16) == struct.unpack("=Q", struct.pack("=d", value))[0], (case, line)
                if tag in (6, 7, 8):
                    decoded = bytes.fromhex(raw).decode("utf-16be", "surrogatepass")
                    assert decoded == value, (case, decoded)
            print(f"Verified {len(cases)} JSON parse, lookup and UTF-16 cases under {locale}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default=os.environ.get("XTSC_CC", "clang"))
    parser.add_argument("--runtime-dir", type=Path, default=ROOT / "src")
    args = parser.parse_args()
    verify(args.cc, args.runtime_dir.resolve())
