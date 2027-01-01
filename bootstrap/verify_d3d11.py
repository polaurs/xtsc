#!/usr/bin/env python3
"""Read actual D3D11 back buffers from the Windows XTS triangle example."""
import argparse
from datetime import date
import hashlib
import json
import math
from pathlib import Path
import platform
import struct
import tempfile
import zlib

from async_tcp_test import LINK_LIBS, native_flags, sanitizer_flags, toolchain
from native_stage_test import Stage, require
from self_host import WINDOWS, bundle_compilers, file_digest


ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / "examples/d3d11/main.xts"
BRIDGE = MAIN.with_name("bridge.c")
PROBE = ROOT / "bootstrap/windows/d3d11_probe.c"
POSITIONS = [(0, .8), (.78, -.56), (-.78, -.56)]
COLORS = [(.14, .94, .86), (1, .28, .57), (.26, .42, 1)]
FRAMES = [(960, 540, None, 0), (960, 540, 0, 0), (960, 540, 90, .25),
          (360, 540, -30, .125), (360, 540, 0, 0), (360, 540, 0, 0)]


def png(width, height, pixels):
    """Lossless RGBA dump of the original mapped texture, without row padding."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    rows = b"".join(b"\0" + pixels[i:i + width * 4] for i in range(0, len(pixels), width * 4))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows))
            + chunk(b"IEND", b""))


def validate(index, raw):
    width, height, degrees, shift = FRAMES[index]
    require(struct.unpack_from("<II", raw) == (width, height), f"frame {index} extent")
    pixels = raw[8:]
    count = width * height
    require(len(pixels) == 4 * count and pixels[3::4] == b"\xff" * count, "unexpected RGBA layout")
    background = pixels[:4]
    require(all(abs(x - y) <= 1 for x, y in zip(background, (10, 17, 31, 255))), "clear color")
    covered = count - pixels.count(background)
    if degrees is None:
        require(covered == 0, "clear pass contains geometry")
        return 0

    # Independently project vertices into top-left-origin pixel space. Check
    # coverage and barycentric RGB away from rasterization tie-breaks at edges.
    angle = math.radians(degrees)
    c, s = math.cos(angle), math.sin(angle)
    radius = min(width, height) / 2
    points = [(width * (1 + shift) / 2 + radius * (x * c - y * s), height / 2 - radius * (x * s + y * c))
              for x, y in POSITIONS]

    def edge(a, b, x, y):
        return (b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])

    a, b, d = points
    area = edge(a, b, *d)
    require(abs(2 * covered / area - 1) < .01, (index, covered, area / 2))
    for y in range(4, height, 11):
        for x in range(4, width, 11):
            u = edge(b, d, x + .5, y + .5) / area
            v = edge(d, a, x + .5, y + .5) / area
            weights = (u, v, 1 - u - v)
            if abs(min(weights)) < .01:
                continue
            pos = 4 * (y * width + x)
            rgb = pixels[pos:pos + 3]
            if min(weights) < 0:
                require(rgb == background[:3], (index, x, y, "outside triangle"))
            else:
                expected = [255 * sum(w * color[i] for w, color in zip(weights, COLORS)) for i in range(3)]
                require(all(abs(p - q) <= 2 for p, q in zip(rgb, expected)), (index, x, y, rgb, expected))
    return covered


def inspect(t, exe, driver, visible, capture_dir):
    # A failed pass must never reuse a previous process's captures.
    with tempfile.TemporaryDirectory(dir=t.work) as tmp:
        child = Stage(t.compiler, t.sources, Path(tmp), t.sanitize)
        result = child.native(exe)
        lines = result.stdout.decode("utf8").splitlines()
        require(not result.stderr and f"D3D11 {driver}" in lines and "triangle ok" in lines,
                (lines, result.stderr))
        kind = "software" if driver == "WARP" else "hardware"
        adapters = [line for line in lines if line.startswith(f"adapter {kind} ")]
        require(len(adapters) == 1, lines)
        occluded = lines.count("occluded")
        require(not visible or not occluded, "visible window did not present")
        frames = []
        for i, (width, height, _, _) in enumerate(FRAMES):
            raw = (child.work / f"frame{i}.rgba").read_bytes()
            covered = validate(i, raw)
            frames.append(dict(width=width, height=height, coveredPixels=covered,
                               rgbaSha256=hashlib.sha256(raw[8:]).hexdigest()))
            if capture_dir:
                folder = capture_dir / driver
                folder.mkdir(parents=True, exist_ok=True)
                (folder / f"frame{i}.png").write_bytes(png(width, height, raw[8:]))
        require(frames[4] == frames[5], "recreating the swap chain changed the image")
        return dict(adapter=adapters[0], visible=visible, occluded=occluded, frames=frames)


def controls(t):
    exe = t.work / "controls.exe"
    t.run(MAIN, "--release", "--feature", "readback", "--feature", "warp",
          "--no-cache", "--link", "probe.o", "-o", exe)
    result = t.native(exe, timeout=20)
    require(not result.stderr and b"adapter software " in result.stdout, result)
    frames = [(t.work / f"frame{i}.rgba").read_bytes() for i in range(6)]
    require(frames[0] != frames[1], "rotation did not advance")
    require(frames[1] == frames[2] == frames[3], "Space did not pause rotation")
    require(frames[4] != frames[5], "Space did not resume rotation")


def verify(t, cc, args):
    t.check(MAIN, "--release")
    t.run(MAIN, "--release", "--link", BRIDGE, "--no-cache", "-o", "interactive.exe")
    # Also compile and run the ordinary bridge without any readback hooks.
    smoke = t.run("run", MAIN, "--release", "--feature", "smoke", "--feature", "warp",
                  "--link", BRIDGE, "--no-cache")
    require(not smoke.stderr and b"triangle ok" in smoke.stdout, smoke)
    t.native(cc, *native_flags(), "-pedantic-errors", "-Wall", "-Wextra", "-Werror",
             "-c", PROBE, "-o", "probe.o")
    stage = t.compiler.parent.name
    mode = ["--no-cache"] if stage == "stage2" else ["--incremental", "--cache-dir", "cache"]
    flags = ["--release", "--feature", "smoke", "--feature", "readback"]
    runs = {}
    drivers = ["WARP", "hardware"] if args.hardware else ["WARP"]
    for driver in drivers:
        features = [] if driver == "hardware" else ["--feature", "warp"]
        exe = t.work / f"{driver}.exe"
        t.run(MAIN, *flags, *features, *mode, "--link", "probe.o", "-o", exe)
        runs[driver] = inspect(t, exe, driver, False, args.capture_dir if stage == "stage2" else None)
        if args.visible and stage == "stage2" and driver == drivers[-1]:
            t.run(MAIN, *flags, *features, "--feature", "visible", *mode, "--link", "probe.o", "-o", exe)
            runs["visible"] = inspect(t, exe, driver, True, None)
    if t.sanitize:
        t.run(MAIN, *flags, "--feature", "warp", "--emit=c", "--no-cache", "-o", "triangle.c")
        rt = t.sources / "src"
        exe = t.work / "checked.exe"
        t.native(cc, *sanitizer_flags(), "-I", rt, "-I", rt / "runtime", "triangle.c", PROBE,
                 *LINK_LIBS, "-o", exe)
        runs["sanitized"] = inspect(t, exe, "WARP", False, None)
    if args.visible and stage == "stage2":
        controls(t)
    return runs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--hardware", action="store_true", help="also require a hardware device, no fallback")
    parser.add_argument("--visible", action="store_true", help="also show, minimize and restore a real window")
    parser.add_argument("--sanitize", action="store_true", help="also run WARP under ASan and UBSan")
    parser.add_argument("--capture-dir", type=Path, help="save stage2 readbacks as PNGs")
    parser.add_argument("--output", type=Path, help="write a JSON verification record")
    args = parser.parse_args()
    if not WINDOWS:
        parser.error("requires Windows x64 and a desktop session")
    bundle = args.bundle.resolve(strict=True)
    cc = toolchain(bundle)
    report = dict(phase="v109 D3D11", date=date.today().isoformat(), osVersion=platform.version(),
                  stage2Sha256=file_digest(bundle / "stage2/xtsc.exe"),
                  sources={p.name: file_digest(p) for p in (MAIN, BRIDGE, PROBE, Path(__file__))},
                  interactiveKeys=args.visible, stages={})
    for compiler in bundle_compilers(bundle):
        with tempfile.TemporaryDirectory(prefix="xts d3d11 ") as tmp:
            t = Stage(compiler, bundle / "sources", Path(tmp).resolve(), args.sanitize)
            runs = verify(t, cc, args)
            report["stages"][compiler.parent.name] = runs
            for label, run in runs.items():
                print(compiler.parent.name, label, run["adapter"], "six frames OK", flush=True)
    for driver, run in report["stages"]["stage3"].items():
        require(run == report["stages"]["stage2"][driver], f"stage2/3 mismatch: {driver}")
    if args.output:
        args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
