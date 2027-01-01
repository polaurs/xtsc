#!/usr/bin/env python3
"""Use actual Win32 windows. Deliver input only to the current test's own HWNDs."""
import json
import os
import sys
from pathlib import Path

from async_tcp_test import LINK_LIBS, native_flags, sanitizer_flags, toolchain
from native_stage_test import require, verify_stages
from self_host import WINDOWS


def verify(t):
    omitted = t.write("no-window.xts", """when (feature.gui) {
  import * as window from "window";
  fn main(): void { std.println(window.available()); }
} else {
  fn main(): void {}
}
""")
    t.run(omitted, "--emit=c", "-o", "plain.c")
    require(b"runtime/window.c" not in (t.work / "plain.c").read_bytes(), "window runtime leaked")
    t.output(omitted, "true\n" if WINDOWS else "false\n", "--feature", "gui")
    if not WINDOWS:
        stub = t.write("unavailable.xts", """import { window } from "std";
fn main(): void { std.println(window.open("test", 320, 240) == null); }
""")
        t.output(stub, "true\n")
        return

    example = t.sources / "examples/window.xts"
    t.check(example, "--feature", "smoke")
    for flag, code in (("--no-alloc", "no_alloc_violation"), ("--no-gc", "no_gc_violation")):
        restricted = t.check(example, "--feature", "smoke", flag, status=1)
        require(restricted["diagnostics"][0]["code"] == code, restricted)
    cases = Path(__file__).resolve().parent / "windows"
    events = cases / "window_test.xts"
    helper = cases / "window_messages.c"
    t.check(events)
    definitions = t.query(events, "--definition", "window.nativeHand")["definitions"]
    require(len(definitions) == 1 and Path(definitions[0]["path"]).name == "window.xts", definitions)
    result = t.query(events, "--complete", "window.mouse")["items"]
    require({m["name"] for m in result} == {"mouseX", "mouseY", "mouseDown", "mousePressed", "mouseReleased"}, result)

    for flags in (("--no-cache",), ("--incremental", "--release", "--cache-dir", "cache")):
        sample = t.run("run", example, "--feature", "smoke", *flags)
        require(sample.stdout.endswith(b"window ok\n"), sample.stdout)
        t.output(events, "window input ok\n", *flags, "--link", helper)
    if os.environ.get("XTSC_TEST_VISIBLE") == "1":
        t.output(events, "window input ok\n", "--feature", "visible", "--link", helper)
        print("Verified non-activating show and hide with IsWindowVisible", flush=True)
    hot = t.output(events, "window input ok\n", "--incremental", "--release", "--cache-dir", "cache",
                   "--verbose", "--link", helper)
    require(b"0 compiled" in hot, hot)
    # Win32 declarations must survive preprocessing when the window module
    # shares a program with another Win32 service (metrics or fs).
    split = ("--incremental", "--release", "--cache-dir", "shared")
    mixed = t.write("window-fs.xts", """import { window, fs } from "std";
fn main(): i32 {
  const entry = fs.stat(".");
  if (!entry.ok) { return 1; }
  std.println(window.available() && entry.isDirectory);
  return 0;
}
""")
    t.output(mixed, "true\n", *split)
    for attempt in range(2):
        build = t.run(example, "--feature", "smoke", *split, "--metrics", "--verbose", "-o", "measured.exe")
        if attempt:
            require(b"0 compiled" in build.stderr, build.stderr)
        measured = t.native(t.work / "measured.exe")
        require(measured.stdout.endswith(b"window ok\n"), measured)
        metrics = json.loads(measured.stderr)
        require(metrics["memory"]["rss"] > 0 and not any(metrics["resources"].values()), metrics)
    # Sharing the host unit with Winsock must not export native window helpers
    # as part of an application's DLL interface.
    library = t.write("window-net.xts", """import { window, net } from "std";
export fn hasWindow(): boolean { return window.available(); }
""")
    t.run(library, *split, "--emit=dll", "-o", "window-net.dll")
    t.native(sys.executable, "-c", "import ctypes,sys; dll = ctypes.WinDLL(sys.argv[1]); "
             "sys.exit(int(hasattr(dll, 'xts_window_open')))", t.work / "window-net.dll")
    t.run(events, "--emit=c", "--no-cache", "-o", "events.c")
    require((t.work / "events.c").read_bytes().count(b"runtime/window.c") == 1, "window runtime missing")
    # Include the same host runtime so the fixture can also check thread isolation.
    runtime = t.sources / "src"
    cc = toolchain(t.sources.parent)
    flags = sanitizer_flags() if t.sanitize else native_flags()
    thread = cases / "window_threads.c"
    for source, expected in ((thread, b""), ("events.c", b"window input ok\n")):
        if not t.sanitize and source == "events.c":
            continue  # Already exercised by both native build modes.
        exe = t.work / "test.exe"
        t.native(cc, *flags, "-I", t.work, "-I", runtime, "-I", runtime / "runtime",
                 source, helper, *LINK_LIBS, "-o", exe)
        run = t.native(exe)
        require(run.stdout == expected and not run.stderr, run)


if __name__ == "__main__":
    verify_stages(verify, "native window lifecycle, frame state and event queue", sanitizers=True)
