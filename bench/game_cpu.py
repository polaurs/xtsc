#!/usr/bin/env python3
"""v108.1: compare four Windows CPU implementations on byte-checked game workloads."""
import argparse
from array import array
from datetime import date
import json
import math
import os
from pathlib import Path
import platform
import random
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile
import zipfile

from ownership import digest, measured
from self_host import build_environment, bundled_clang, native_toolchain, verify_bundle


HERE = Path(__file__).resolve().parent / "game_cpu"
SEED = 1081
CASES = [
    ("cross", 1000000), ("transform", 1000000),
    ("move", 10000), ("move", 100000), ("move", 1000000),
    ("collide", 10000), ("collide", 100000), ("allocate", 1000000),
]
WARMUPS = 2
CPP_FLAGS = ["-std=c++17", "-O2", "-fno-fast-math", "-ffp-contract=off"]
TEMPLATE = "windows_release_x86_64.exe"
TEMPLATE_SHA256 = "16e0ec3cfd398b938f514de95ff2474b532b5061ada78f92226dba3f7584d55d"
GODOT_FILES = ("GameCpu.csproj", "GameCpu.sln", "Kernels.cs", "kernels.gd",
               "main.tscn", "project.godot", "export_presets.cfg")


def inputs(n):
    # Integer multiples of 1/128 keep all intermediates exact in binary32.
    # The first three pairs touch, overlap and miss respectively.
    a = array("f", [0] * 9)
    b = array("f", [1, 0, 0, 0, 0, 0, 1, 1, 1])
    values = [(i - 128) / 128 for i in range(256)]
    for seed, v in enumerate((a, b), SEED):
        v.extend(values[i] for i in random.Random(seed).randbytes(3 * n)[9:])
    return a, b


def oracle(kind, a, b):
    points = struct.iter_unpack("<3f", a)
    others = struct.iter_unpack("<3f", b)
    if kind == "allocate":
        return a.tobytes()
    if kind == "collide":
        return bytes((x - u)**2 + (y - v)**2 + (z - w)**2 <= 1
                     for (x, y, z), (u, v, w) in zip(points, others))
    if kind == "move":
        return array("f", (x + u / 64 for x, u in zip(a, b))).tobytes()
    out = array("f")
    if kind == "cross":
        for (x, y, z), (u, v, w) in zip(points, others):
            out.extend((y * w - z * v, z * u - x * w, x * v - y * u))
    elif kind == "transform":
        for x, y, z in points:
            out.extend(((4 * x + 2 * y - z) / 4 + 2, (-x + 4 * y + 2 * z) / 4 - 1,
                        (2 * x - y + 4 * z) / 4 + 0.25))
    else:
        raise ValueError(kind)
    return out.tobytes()


def fixture(root, kind, n):
    a, b = inputs(n)
    result = oracle(kind, a, b)
    hashes = {}
    for name, data in (("a", a), ("b", b), ("r", result)):
        path = root / (name + ".bin")
        path.write_bytes(data)
        hashes[name] = digest(path)
    return hashes


def build_native(root, bundle, sanitize):
    cc, identity = native_toolchain(build_environment(), bundled_clang(bundle))
    report, _ = verify_bundle(bundle, identity)
    os.environ["PATH"] = str(cc.parent) + os.pathsep + os.environ["PATH"]
    cxx = cc.with_name("clang++.exe")
    compiler = bundle / "stage2/xtsc.exe"
    xts, cpp = root / "xts.exe", root / "cpp.exe"
    command = [compiler, HERE / "kernels.xts", "--release", "--no-cache"]
    flags = CPP_FLAGS
    if sanitize:
        # The native driver has no sanitizer switch. Check its emitted C.
        san = ["-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
               "-fno-omit-frame-pointer", "-fno-fast-math", "-ffp-contract=off"]
        flags = ["-std=c++17", *san]
        src = root / "kernels.c"
        subprocess.run([*command, "--emit=c", "-o", src], cwd=root, timeout=60, check=True)
        rt = bundle / "sources/src"
        command = [cc, "-std=c11", "-D_WIN32_WINNT=0x0A00", *san, "-I", rt, "-I", rt / "runtime",
                   src, "-lm", "-lws2_32", "-lbcrypt", "-lwinpthread"]
    subprocess.run([*command, "-o", xts], cwd=root, timeout=90, check=True)
    subprocess.run([cxx, *flags, HERE / "kernels.cpp", "-o", cpp], cwd=root, timeout=90, check=True)
    return dict(xts=xts, cpp=cpp), dict(
        stage2Sha256=digest(compiler), sourceTreeSha256=report["sourceTreeSha256"],
        runtimeSha256=report["runtimeSha256"], clang=identity["clang"].splitlines()[0],
        clangDriverSha256=identity["clangDriverSha256"], cppFlags=flags, sanitized=sanitize)


def export_godot(root, godot, templates):
    # Isolate the editor's settings, import cache and export templates. Never
    # install into the user's Godot profile or import files in the checkout.
    editor = root / "editor"
    editor.mkdir()
    (editor / "_sc_").touch()
    exe = editor / "Godot.exe"
    shutil.copyfile(godot, exe)
    shutil.copytree(godot.parent / "GodotSharp", editor / "GodotSharp")
    version = subprocess.check_output([exe, "--headless", "--version"], timeout=15, text=True).strip()
    if not version.startswith("4.7.2.stable.mono."):
        raise ValueError(f"expected Godot 4.7.2 .NET, got {version}")
    template = root / TEMPLATE
    if templates.suffix.lower() == ".tpz":
        with zipfile.ZipFile(templates) as archive:
            with archive.open("templates/" + TEMPLATE) as src, template.open("wb") as dst:
                shutil.copyfileobj(src, dst)
    else:
        shutil.copyfile(templates, template)
    if digest(template) != TEMPLATE_SHA256:
        raise ValueError("expected the official 4.7.2 stable .NET Windows x86_64 release template")
    project = root / "project"
    project.mkdir()
    for name in GODOT_FILES:
        shutil.copyfile(HERE / "godot" / name, project / name)
    with (project / "export_presets.cfg").open("a", encoding="utf8") as cfg:
        cfg.write(f'\ncustom_template/release="{template.as_posix()}"\n')
    game = root / "GameCpu.exe"
    env = dict(os.environ, DOTNET_CLI_TELEMETRY_OPTOUT="1", MSBUILDDISABLENODEREUSE="1",
               UseSharedCompilation="false", DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE="1")
    result = subprocess.run([exe, "--headless", "--path", project, "--export-release",
                             "Windows Desktop", game], cwd=root, env=env,
                            capture_output=True, timeout=300)
    # Some .NET export failures still return status 0 with a partial .pck.
    data = root / "data_GameCpu_windows_x86_64"
    config = data / "GameCpu.runtimeconfig.json"
    artifacts = [game, game.with_suffix(".pck"), config, data / "GodotSharp.dll", data / "GameCpu.dll"]
    if result.returncode or not all(f.is_file() for f in artifacts) or b"completed with warnings" in result.stderr:
        raise RuntimeError(f"Godot export failed: {result.stderr.decode(errors='replace')[:3000]}")
    if result.stderr:
        print(result.stderr.decode(errors="replace").strip(), file=sys.stderr)
    if digest(game) != TEMPLATE_SHA256:
        raise ValueError("unexpected Godot release binary")
    runtime = json.loads(config.read_bytes())["runtimeOptions"]
    if runtime["configProperties"]["System.Runtime.TieredCompilation"]:
        raise ValueError("expected fully optimized JIT from the first invocation")
    os.environ["DOTNET_TieredCompilation"] = "0"
    return game, dict(version=version, releaseSha256=TEMPLATE_SHA256, headless=True,
                      dotnet=runtime["includedFrameworks"][0]["version"], tieredCompilation=False,
                      sdk=subprocess.check_output(["dotnet", "--version"], text=True, timeout=30).strip())


def command(root, exe, name, kind, n, passes):
    args = [kind, str(n), str(passes)]
    if name in ("gdscript", "csharp"):
        return [exe, "--headless", "--no-header", "--log-file", root / "game.log",
                "--quit-after", "2", "--", name, *args, root]
    return [exe, *args]


def timings(name, out, err, count, godot):
    lines = out.decode("utf8").splitlines()
    if name in ("gdscript", "csharp"):
        if not lines or not lines.pop(0).startswith("template_release 4.7.2-stable "):
            raise ValueError(f"{name} did not run in the release template: {out[:400]}")
        if name == "csharp" and (not lines or lines.pop(0) != "dotnet " + godot["dotnet"]):
            raise ValueError(f"unexpected .NET runtime: {out[:400]}")
    if err or len(lines) != count or not all(s.isdecimal() and int(s) > 0 for s in lines):
        raise ValueError((name, out[:400], err[:400]))
    return list(map(int, lines))


def reject_bad_oracle(root, programs, kind, n):
    # A correct-looking first element or prefix must never pass validation.
    with (root / "r.bin").open("r+b") as f:
        f.seek(-1, os.SEEK_END)
        last = f.read(1)[0]
        f.seek(-1, os.SEEK_END)
        f.write(bytes([last ^ 1]))
    for name, exe in programs.items():
        p = subprocess.run(command(root, exe, name, kind, n, 1), cwd=root, capture_output=True, timeout=60)
        if p.returncode != 5 or p.stderr or any(line.isdigit() for line in p.stdout.splitlines()):
            raise ValueError(f"{name} {kind} should reject a changed final byte: {p}")


def summary(batches):
    ns = sorted(t for batch in batches for t in batch["samplesNs"])
    peaks = [batch["peakWorkingSetMiB"] for batch in batches]
    return dict(medianMs=statistics.median(ns) / 1e6, p95Ms=ns[math.ceil(.95 * len(ns)) - 1] / 1e6,
                medianPeakWorkingSetMiB=round(statistics.median(peaks), 3), batches=batches)


def run_case(root, programs, kind, n, rounds, samples, godot, smoke):
    hashes = fixture(root, kind, n)
    names = list(programs)
    rows = {name: [] for name in names}
    for r in range(rounds):
        # Rotate between pairs and reverse every second launch order.
        offset = (r // 2) % len(names)
        order = names[offset:] + names[:offset]
        for name in reversed(order) if r % 2 else order:
            cmd = command(root, programs[name], name, kind, n, WARMUPS + samples)
            usage, out, err = measured(cmd, root)
            ns = timings(name, out, err, WARMUPS + samples, godot)
            rows[name].append(dict(samplesNs=ns[WARMUPS:], peakWorkingSetMiB=usage["peakWorkingSetMiB"]))
    if smoke:
        reject_bad_oracle(root, programs, kind, n)
        print(f"{kind} {n}: valid output accepted and corrupt output rejected", flush=True)
        return
    results = {name: summary(batches) for name, batches in rows.items()}
    print(f"{kind} {n}: " + ", ".join(f"{k} {v['medianMs']:.5f} ms" for k, v in results.items()),
          flush=True)
    return dict(kernel=kind, count=n, sha256=hashes, results=results)


def cpu_name():
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
        return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--godot", type=Path, help="Godot 4.7.2 .NET editor executable")
    parser.add_argument("--templates", type=Path, help=f"official .NET .tpz or extracted {TEMPLATE}")
    parser.add_argument("--native-only", action="store_true", help="explicitly skip both Godot variants")
    parser.add_argument("--smoke", action="store_true", help="positive and negative checks without a timing report")
    parser.add_argument("--sanitize", action="store_true", help="ASan + UBSan for native smoke checks")
    parser.add_argument("--output", type=Path, help="JSON report for a full run")
    args = parser.parse_args()
    if platform.system() != "Windows" or platform.machine() != "AMD64" or struct.calcsize("P") != 8:
        parser.error("requires Windows x64 and 64-bit Python")
    if args.native_only and (args.godot or args.templates):
        parser.error("do not combine --native-only with Godot options")
    if not args.native_only and not (args.godot and args.templates):
        parser.error("provide --godot and --templates, or explicitly choose --native-only")
    if args.godot and args.godot.name.lower().endswith("_console.exe"):
        parser.error("use the main Godot .NET executable, not the console wrapper")
    if args.sanitize and not args.smoke:
        parser.error("sanitizer timings are not release data, use --smoke")
    if args.smoke == bool(args.output):
        parser.error("choose exactly one of --smoke and --output FILE")
    rounds, samples = (1, 1) if args.smoke else (8, 5)
    cases = list(dict.fromkeys((kind, 10000) for kind, _ in CASES)) if args.smoke else CASES
    target = HERE.parents[1] / "target"
    target.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="game-cpu-", dir=target) as tmp:
        root = Path(tmp)
        programs, native = build_native(root, args.bundle.resolve(strict=True), args.sanitize)
        sources = [Path(__file__).resolve(), HERE / "kernels.cpp", HERE / "kernels.xts"]
        godot = None
        if not args.native_only:
            game, godot = export_godot(root, args.godot.resolve(strict=True), args.templates.resolve(strict=True))
            programs.update(gdscript=game, csharp=game)
            sources.extend(HERE / "godot" / name for name in GODOT_FILES)
        report = dict(phase="v108.1 game CPU", date=date.today().isoformat(), device=cpu_name(),
                      osVersion=platform.version(), arch=platform.machine(), python=platform.python_version(),
                      native=native, godot=godot, sourceSha256={p.name: digest(p) for p in sources},
                      protocol="One fresh process per implementation per round. Rotate and reverse order. "
                               "Time one pass over count elements, excluding input, reset, validation and I/O. "
                               "Every pass must match the complete Python oracle byte for byte. "
                               "Nearest-rank p95. Peak working set covers the entire process.",
                      inputSeeds=[SEED, SEED + 1], rounds=rounds, samplesPerRound=samples,
                      warmupsPerRound=WARMUPS, cases=[])
        for kind, n in cases:
            report["cases"].append(run_case(root, programs, kind, n, rounds, samples, godot, args.smoke))
    if args.output:
        args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
