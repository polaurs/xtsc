#!/usr/bin/env python3
"""Compare native text caching and rendered pixels with a temporary XFrame package on Windows."""
import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile

from native_stage_test import Stage, require
from self_host import bundle_compilers
from verify_packages import manifest, write


PROGRAM = '''import * as w from "xframe/window";
import * as g from "xframe/graphics";
declare fn inspect(id: usize): usize from "inspect_canvas";

fn render(c: g.Canvas): usize {
  if (!g.fontFamily(c, "Segoe " + "UI") || !g.begin(c, 0)) { return 0; }
  const ink = g.rgb(255, 255, 255);
  for (let i: i32 = 0; i < 128; i++) {
    const text = i.toString() + "%";
    const x = ((i % 8) * 64) as f32;
    const y = ((i / 8) * 28) as f32;
    if (g.measure(c, text, 14, 64) <= 0) { return 0; }
    if (!g.label(c, text, x, y, 64, 28, 14, 64, ink, 1, ink, 0, 0)) { return 0; }
  }
  if (!g.end(c)) { return 0; }
  // Force a second lookup after every original text binding went out of scope.
  for (let i: i32 = 64; i < 128; i++) {
    if (g.measure(c, i.toString() + "%", 14, 64) <= 0) { return 0; }
  }
  unsafe(() => { return inspect(c.id); });
}

fn main(): i32 {
  const window = w.open("Native text", 512, 448, false);
  if (window == null) { return 1; }
  const canvas = g.create(window);
  if (canvas == null) { w.close(window); return 2; }
  const pixels = render(canvas);
  g.close(canvas);
  w.close(window);
  if (pixels == 0) { return 3; }
  std.println(pixels);
  return 0;
}
'''

# Appended to the disposable backend so the check can observe the private cache.
INSPECT = r'''
#include <wchar.h>
size_t inspect_canvas(size_t id) {
    Canvas *c = find_canvas(id);
    if (!c || c->drawing || wcscmp(c->family, L"Segoe UI") ||
        LAYOUT_COUNT != 64 || c->replace_layout != 128) return 0;
    for (unsigned i = 0; i < LAYOUT_COUNT; ++i) {
        Layout *l = c->layouts + i;
        WCHAR expected[16];
        int n = swprintf(expected, 16, L"%u%%", i + 64);
        if (n <= 0 || !l->run || !l->text || l->len != (size_t)n ||
            memcmp(l->text, expected, l->len * sizeof(WCHAR))) return 0;
    }
    BITMAP bitmap;
    GdiFlush();
    if (!GetObjectW(c->bitmap, sizeof bitmap, &bitmap) || !bitmap.bmBits ||
        bitmap.bmBitsPixel != 32 || bitmap.bmWidth != c->width || bitmap.bmHeight != c->height) return 0;
    uint32_t sum = 0;
    for (int y = 0; y < c->height; ++y) {
        const uint32_t *row = (const uint32_t *)((const BYTE *)bitmap.bmBits + y * bitmap.bmWidthBytes);
        for (int x = 0; x < c->width; ++x) sum = sum * 31u + (row[x] & 0xffffffu);
    }
    return sum;
}
'''


def annotate(source):
    # These are the three calls audited in XFrame 09e71db. Fail on unexpected signatures.
    for name, param in [("fontFamily", "name"), ("measure", "value"), ("label", "value")]:
        head = f"export declare fn {name}(id: usize, "
        plain, marked = head + param + ": string", head + "borrow " + param + ": string"
        require(source.count(plain) == 1, name)
        source = source.replace(plain, marked)
    return source


def verify(bundle, frame):
    require(sys.platform == "win32", "requires a Windows desktop")
    with tempfile.TemporaryDirectory(prefix="xts native labels ") as temp:
        root = Path(temp).resolve()
        package, app = root / "xframe", root / "app"
        shutil.copytree(frame / "src", package / "src")
        shutil.copyfile(frame / "xts.json", package / "xts.json")
        backend = package / "src/win/graphics.xts"
        original = backend.read_text(encoding="utf8")
        with (backend.parent / "graphics.c").open("ab") as out:
            out.write(INSPECT.encode())
        manifest(app, dependencies={"xframe": {"path": "../xframe"}})
        main = write(app / "main.xts", PROGRAM)
        expected = None
        rows = []
        for compiler in bundle_compilers(bundle):
            t = Stage(compiler, bundle / "sources", app, False)
            for mode, source in [("ordinary", original), ("borrow", annotate(original))]:
                write(backend, source)
                t.run("lock")
                t.run("lock", "--check")
                plan = json.loads(t.run(main, "--release", "--locked", "--explain-alloc", "--json").stdout)
                storage = [s["storage"] for s in plan["sites"] if s["kind"] == "string-join"]
                require(storage == ["local" if mode == "borrow" else "managed"] * 3, storage)
                for flags in [(), ("--incremental",)]:
                    result = t.run("run", main, "--locked", "--release", "--metrics", "--no-cache", *flags)
                    pixels = int(result.stdout)
                    expected = expected or pixels
                    require(pixels == expected and pixels > 0, (pixels, expected))
                    memory = json.loads(result.stderr)["memory"]
                    amount = 0 if mode == "borrow" else 2 * (8 + 402 + 220)
                    require((memory["allocatedBytes"], memory["heapUsed"]) == (amount, amount), memory)
                    rows.append(dict(stage=compiler.parent.name, mode=mode, split=bool(flags), pixels=pixels,
                                     allocatedBytes=memory["allocatedBytes"], heapUsed=memory["heapUsed"]))
        return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--xframe", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(verify(args.bundle.resolve(), args.xframe.resolve()), indent=2))
