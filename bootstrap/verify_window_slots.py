#!/usr/bin/env python3
"""Run nullable slots against a local XFrame package using hidden Win32 windows."""
import argparse
from pathlib import Path
import shutil
import sys
import tempfile

from native_stage_test import Stage, require
from self_host import bundle_compilers
from verify_packages import manifest, write


PROGRAM = '''import * as view from "xframe/window";
import * as g from "xframe/graphics";
type Slot = { window: view.Window; canvas: g.Canvas | null; };

fn draw(slot: Slot): boolean {
  const canvas = slot.canvas;
  if (canvas == null || canvas.owner != slot.window.id) { return false; }
  if (!view.wait(slot.window, 0) || !g.begin(canvas, g.rgb(20, 40, 60))) { return false; }
  const ok = g.fill(canvas, 1, 1, 20, 20, 3, g.rgb(100, 200, 255));
  return g.end(canvas) && ok;
}

fn exercise(failAt: usize): i32 {
  let slots: Array<Slot | null, 9>;
  let count: usize = 0;
  let failed = false;
  while (count < slots.length) {
    if (slots[count] != null) { return 1; }
    let width: u32 = 160;
    if (count == failAt) { width = 0; }
    const w = view.open("XTS slots", width, 96, false);
    if (w == null) { failed = true; break; }
    const c = g.create(w);
    if (c == null) { view.close(w); return 2; }
    slots[count] = { window: w, canvas: c };
    count++;
  }
  if (count != failAt || failed != (failAt < slots.length)) { return 3; }
  for (let i: usize = 0; i < count; i++) {
    const ready = slots[i];
    if (ready == null || !draw(ready)) { return 4; }
    const old = ready.canvas;
    if (old == null) { return 5; }
    g.close(old);
    slots[i] = { window: ready.window, canvas: null };
    if (g.begin(old, 0)) { return 6; }
    const dormant = slots[i];
    if (dormant == null || dormant.canvas != null) { return 7; }
    const replacement = g.create(dormant.window);
    if (replacement == null) { return 8; }
    slots[i] = { window: dormant.window, canvas: replacement };
    const restored = slots[i];
    if (restored == null || !draw(restored)) { return 9; }
  }
  while (count > 0) {
    count--;
    const s = slots[count];
    if (s == null) { return 10; }
    const c = s.canvas;
    if (c == null) { return 11; }
    g.close(c);
    view.close(s.window);
    slots[count] = null;
    if (slots[count] != null || view.wait(s.window, 0) || g.create(s.window) != null) { return 12; }
  }
  return 0;
}

fn main(): i32 {
  const partial = exercise(4);
  if (partial != 0) { return partial; }
  return exercise(9);
}
'''


def verify(bundle, frame):
    require(sys.platform == "win32", "the window slot smoke test requires Windows")
    with tempfile.TemporaryDirectory(prefix="xts window slots ") as tmp:
        root = Path(tmp).resolve()
        package, app = root / "xframe", root / "app"
        shutil.copytree(frame / "src", package / "src")
        shutil.copyfile(frame / "xts.json", package / "xts.json")
        manifest(app, dependencies={"xframe": {"path": "../xframe"}})
        main = write(app / "main.xts", PROGRAM)
        for compiler in bundle_compilers(bundle):
            t = Stage(compiler, bundle / "sources", app, False)
            t.run("lock")
            t.run("lock", "--check")
            for flags in ((), ("--incremental",)):
                t.output(main, "", "--locked", "--release", "--no-cache", *flags)
            print(f"{compiler.parent.name}: hidden XFrame slots, failed open, redraw and reverse close OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--xframe", type=Path, required=True)
    args = parser.parse_args()
    verify(args.bundle.resolve(), args.xframe.resolve())
