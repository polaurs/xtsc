#!/usr/bin/env python3
"""Exercise the Windows x64 self-hosted compiler outside the checkout."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from self_host import bundle_compilers, bundled_clang


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify(bundle, incremental=False, compare_cache=False):
    stage2, stage3 = bundle_compilers(bundle)
    examples = bundle / "sources/examples"
    env = dict(os.environ)
    env.pop("XTSC_BUILD_TIMINGS", None)
    if bundled_clang(bundle):
        env.pop("XTSC_CC", None)
    images = bundled_clang(bundle) and (bundle / "sources/src/runtime/windows_link_cache.h").is_file()
    if images and compare_cache:
        # Exercise the bundled link command even when launched in a VS shell.
        # verify_windows_cache.py separately checks caller-provided overrides.
        for variable in ("LIB", "LIBRARY_PATH", "LINK", "_LINK_", "CCC_ADD_ARGS", "LLD_REPRODUCE"):
            env.pop(variable, None)
    with tempfile.TemporaryDirectory(prefix="xts Windows 测试 ") as temporary:
        work = Path(temporary).resolve()
        env["TMPDIR"] = str(work)

        def run(*args, code=0, expect=None, environment=env):
            result = subprocess.run(args, cwd=work, env=environment, capture_output=True, timeout=60)
            require(result.returncode == code and not result.stderr and
                    (expect is None or result.stdout == expect),
                    f"{args} returned {result.returncode}, stdout={result.stdout[:500]!r}, stderr={result.stderr[:500]!r}")
            return result.stdout

        for stage in (stage2, stage3):
            if (examples / "http-views.xts").is_file():
                run(stage, "run", examples / "http-views.xts", expect=b"3\n7\n0\n")
            if (examples / "http-numbers.xts").is_file():
                run(stage, "run", examples / "http-views.xts", "--no-gc", expect=b"3\n7\n0\n")
                run(stage, "run", examples / "http-numbers.xts", "--no-gc", expect=b"42\n7\n-3\n")
            if (examples / "nogc-contract.xts").is_file():
                run(stage, "run", examples / "nogc-contract.xts", "--no-gc", expect=b"42\n")
            if (examples / "nogc-inference.xts").is_file():
                run(stage, "run", examples / "nogc-inference.xts", "--no-gc", expect=b"42\n")
            if (examples / "owned-text.xts").is_file():
                text = b"0123456789abcdef" * 4
                run(stage, "run", examples / "owned-text.xts", "--no-gc", expect=text + b"!\n" + text + b"?\n")
                issue = json.loads(run(stage, examples / "owned-text.xts", "--no-alloc", "--check", "--json", code=1))
                require(issue["diagnostics"][0]["code"] == "no_alloc_violation", "owned text needs dynamic storage")
            if (examples / "no-gc.xts").is_file():
                run(stage, "run", examples / "no-gc.xts", "--no-gc", expect=b"7890\n")
                issue = json.loads(run(stage, examples / "explain-alloc.xts", "--no-gc", "--check", "--json", code=1))
                require(issue["diagnostics"][0]["code"] == "no_gc_violation", "no-GC check")
            if (examples / "no-alloc.xts").is_file():
                run(stage, "run", examples / "no-alloc.xts", "--no-alloc", expect=b"xts\n10\n9\n3\n9\ntrue\n1\ntrue\ntrue\ntrue\ntrue\n0\n")
                issue = json.loads(run(stage, examples / "no-gc.xts", "--no-alloc", "--check", "--json", code=1))
                require(issue["diagnostics"][0]["code"] == "no_alloc_violation", "no-allocation check")
            if (examples / "no-alloc-bounded.xts").is_file():
                run(stage, "run", examples / "no-alloc-bounded.xts", "--no-alloc", expect=b"xitem-7\n2\n5\n4\n")
            if (examples / "explain-alloc.xts").is_file():
                report = json.loads(run(stage, "--explain-alloc", "--json", examples / "explain-alloc.xts"))
                require(report["success"] and any(site["kind"] == "buffer-result" and site["storage"] == "local"
                                                  for site in report["sites"]), "allocation report")
            if (examples / "native-return/main.xts").is_file():
                run(stage, "run", examples / "native-return/main.xts", "--release", "--link",
                    examples / "native-return/host.c", expect=b"Tab 1\nTab 2\n")
            valid = json.loads(run(stage, "--check", "--json", examples / "main.xts"))
            invalid = json.loads(run(stage, "--check", "--json", examples / "bounds.xts", code=1))
            require(valid["success"] and invalid["diagnostics"][0]["code"] == "invalid_index", "check diagnostics")
            run(stage, "run", examples / "main.xts", expect=b"sum=15\n")

        source = work / "参数 sample.xts"
        source.write_text('''declare fn puts(text: Ptr<u8>): i32;
fn main(): i32 {
  unsafe(() => {
    for (let i: usize = 1; i < argumentCount(); i++) { puts(argument(i)); }
  });
  return 37;
}
''', encoding="utf-8")
        run(stage2, "fmt", source)
        run(stage2, "fmt", "--check", source)
        run(stage2, "lint", "--json", source)
        values = ["", "spaces and 中文", 'a"b', "ends with \\", 'backslash\\"quote', "--release"]
        output = ("\n".join(values) + "\n").encode()
        run(stage2, "run", source, "--", *values, code=37, expect=output)
        run(stage2, source.name, "--release")
        program = source.with_suffix(".exe")
        run(program, *values, code=37, expect=output)
        before = program.read_bytes()
        error = json.loads(run(stage2, source, "--cc", work / "missing-clang.exe", code=1))
        require(error["diagnostics"][0]["code"] == "clang_failed" and program.read_bytes() == before,
                "failed compile replaced existing executable")
        require(not list(work.glob(".xtsc-build.*")), "staging directory leaked")
        print("Verified diagnostics, UTF-8 paths, arguments, formatting and failed publication", flush=True)

        api = work / "api.xts"
        shutil.copyfile(examples / api.name, api)
        for kind, suffix in (("obj", ".obj"), ("c", ".c"), ("decl", ".d.xts"), ("header", ".h"), ("dll", ".dll")):
            run(stage2, api, f"--emit={kind}")
            require(api.with_suffix(suffix).stat().st_size > 0, f"missing {suffix} file")
        symbol = re.search(r"\bxts_api_multiply_\w+", api.with_suffix(".h").read_text())
        require(symbol, "missing multiply export")
        caller = work / "caller.xts"
        caller.write_text('import { multiply } from "./api.d.xts";\n'
                          'fn main(): i32 { unsafe(() => { return multiply(6, 7) as i32; }); }\n',
                          encoding="utf-8")
        if b"--emit=import-header" in run(stage2, "--help"):
            run(stage3, caller, "--emit=import-header", "--import-prefix", "xts_api_")
            imports = caller.with_suffix(".imports.h").read_text()
            require(imports.count(symbol.group() + "(") == 1, "import header did not round-trip the DLL symbol")
        run(stage2, "run", caller, "--link", api.with_suffix(".obj"), code=42, expect=b"")
        # Release the loaded image before temporary directory cleanup on Windows.
        run(sys.executable, "-c", "import ctypes,sys; f=getattr(ctypes.WinDLL(sys.argv[1]),sys.argv[2]);"
            "sys.exit(0 if f(6,7)==42 else 1)", api.with_suffix(".dll"), symbol.group())
        print("Verified object, C, declaration, header and callable DLL export", flush=True)

        # Exercise the pointer overload and distinguish an exact fit from a short read.
        sample = work / "中文.bin"
        sample.write_bytes(b"previous contents")
        check = work / "file.xts"
        raw = sample.name.encode("utf-8")
        check.write_text('import * as fs from "fs";\nfn main(): i32 {\n'
                         f'  const path: Array<u8, {len(raw)}> = [{", ".join(map(str, raw))}];\n'
                         '''  const data: Array<u8, 3> = [0, 127, 255];
  const written = fs.writeFile(path, data);
  if !written.ok { return 1; }
  let buffer: Array<u8, 3>;
  unsafe(() => {
    const short = fs.readFileInto(path, addressOf(buffer[0]), 2);
    if !short.ok { return 2; }
    if (short.bytesRead != 2 || !short.truncated || buffer[1] != 127) { return 3; }
    const full = fs.readFileInto(path, addressOf(buffer[0]), 3);
    if !full.ok { return 4; }
    if (full.bytesRead != 3 || full.truncated || buffer[2] != 255) { return 5; }
    return 0;
  });
}
''', encoding="utf-8")
        run(stage2, "run", check, "--release", expect=b"")
        require(sample.read_bytes() == b"\0\x7f\xff", "file replacement failed")

        expected = {
            "main": b"sum=15\n", "fs": b"fs-ok\n", "io": b"written=6 size=6\n",
            "process": b"process-ok\ncapture-ok\n", "json": b'{"value":1}\n1\n',
            "async-functions": b"42\n", "async-timer": b"before timer\nafter timer: 42\n",
            "task-async": b"42\n", "task-spawn": b"500000500000\n",
            "net-loopback": b"ping / pong / EOF\n", "net-ipv6-loopback": b"IPv6 ping / pong / EOF\n",
            "net-udp-loopback": b"UDP ping\n", "net-udp-ipv6-loopback": b"IPv6 UDP ping / pong\n",
            "net-async-loopback": b"waiting for ping\ntimer fired\nreceived ping\nreceived pong\n",
            "http-fetch-async": b"timer fired while fetch waited\n200\nOK\n",
        }
        if (examples / "net-async-connect.xts").is_file():
            expected["net-async-connect"] = b"IPv4 connected\nIPv6 connected\n"
        if (examples / "task-tcp.xts").is_file():
            expected["task-tcp"] = b"pong\n"
        if (examples / "string-return.xts").is_file():
            expected["string-return"] = b"22888890\n"
        if (examples / "scoped-collections.xts").is_file():
            expected["scoped-collections"] = b"2048000\n"
        if (examples / "record-return.xts").is_file():
            expected["record-return"] = b"10777780\n"
        if (examples / "explain-alloc.xts").is_file():
            expected["explain-alloc"] = b"7\n"
        if (examples / "string-borrow.xts").is_file():
            expected["string-borrow"] = b"488890\n"
        if (examples / "async-lifetime.xts").is_file():
            expected["async-lifetime"] = b"42\n"
        if (examples / "callback-return.xts").is_file():
            expected["callback-return"] = b"5388890\n"
        if (examples / "borrowed-callback.xts").is_file():
            expected["borrowed-callback"] = b"249999500000\n"
            expected["last-use"] = b"4096\n4096\n0\n"
        if (examples / "local-closure.xts").is_file():
            expected["local-closure"] = b"124999750000\n"
        if (examples / "buffer-return.xts").is_file():
            expected["buffer-return"] = b"6500000\n"
        if (examples / "collection-order.xts").is_file():
            expected["collection-order"] = b"blue=4\nred=3\ntotal=7\n3\n0\n"
        if (examples / "map-json.xts").is_file():
            expected["map-json"] = b'{"blue":3,"red":2}\n{"red":2,"blue":4}\n'
        if (examples / "standard-library.xts").is_file():
            expected["standard-library"] = b'config\n{"port":8080}\n'
        if (examples / "bytes.xts").is_file():
            expected["bytes"] = "10\nXTS 你好\n".encode()
        if (examples / "no-alloc.xts").is_file():
            expected["no-alloc"] = b"xts\n10\n9\n3\n9\ntrue\n1\ntrue\ntrue\ntrue\ntrue\n0\n"
        if (examples / "no-alloc-bounded.xts").is_file():
            expected["no-alloc-bounded"] = b"xitem-7\n2\n5\n4\n"
        if (examples / "when.xts").is_file():
            expected["when"] = b"11\n"
        if (examples / "graphics-math.xts").is_file():
            expected["graphics-math"] = b"4\n12\n64\n5\n12\n3\n0\n"
        if (examples / "string-equality.xts").is_file():
            expected["string-equality"] = b"true\ntrue\nfalse\n"
        if (examples / "module-constants.xts").is_file():
            expected["module-constants"] = b"Views\n9\n42\n"
        if (examples / "record-arrays.xts").is_file():
            expected["record-arrays"] = b"3\ntrue\n"
        if (examples / "value-switch.xts").is_file():
            expected["value-switch"] = "歌词\n媒体\n主页\n".encode()
        if (examples / "expressions.xts").is_file():
            expected["expressions"] = b"128\n176\n0\nNow playing\nXTS\n"
        if (examples / "mutable-text.xts").is_file():
            expected["mutable-text"] = b"Track 1\nTrack 2\nTrack 3\nVolume 80%\n"
        if (examples / "readonly-pointer.xts").is_file():
            expected["readonly-pointer"] = b"128\n255\n"
        # window.xts is interactive. verify_window.py uses its smoke feature.
        built = ran = 0
        if compare_cache:
            (work / "cache").mkdir()
        programs = [*examples.glob("*.xts"), *examples.glob("windows/*.xts")]
        for path in sorted(programs):
            if path.stem in ("api", "abi", "bounds", "core", "http-kv-snapshot"):
                continue  # Library modules or an intentional type error.
            executable = work / (path.stem + ".exe")
            if incremental or compare_cache:
                result = subprocess.run([stage2, path, "--incremental", "--no-cache", "--verbose", "-o", executable],
                                        env=env, cwd=work, capture_output=True, timeout=90)
                clean = re.fullmatch(rb"xtsc: module objects: 0 hit, ([1-9][0-9]*) compiled\r?\n", result.stderr)
                require(not result.returncode and clean,
                    f"{path}: expected a clean module build, got {result.stdout[:300]!r} {result.stderr[:900]!r}")
                if compare_cache:
                    reference = executable.read_bytes()
                    count = int(clean[1])
                    for stage in (stage2, stage3):
                        # Each example has its own cache. The clean Clang link is
                        # the reference for both the cold and fully buffered link.
                        flags = ["--incremental", "--cache-dir", work / "cache" / path.stem, "--verbose"]
                        result = subprocess.run([stage, path, *flags, "-o", executable], env=env, cwd=work,
                                                capture_output=True, timeout=90)
                        state, hits, compiled = ("miss", 0, count) if stage == stage2 else ("hit", count, 0)
                        trace = [f"xtsc: C/ABI cache {state}", f"xtsc: module objects: {hits} hit, {compiled} compiled"]
                        if images:
                            trace.append(f"xtsc: executable cache {state}")
                        require(not result.returncode and result.stderr.decode().splitlines() == trace,
                                f"{path}: expected {trace!r}, got {result.stdout[:300]!r} {result.stderr[:900]!r}")
                        require(executable.read_bytes() == reference, f"{path}: {state} changed PE bytes")
            else:
                run(stage2, path, "-o", executable)
            built += 1
            if path.stem in expected:
                run(executable, expect=expected.pop(path.stem))
                ran += 1
            elif path.stem == "prof":
                allocated = 0 if (examples / "buffer-return.xts").is_file() else 4
                sample = rf"buffer bytes = 3\nallocated bytes = {allocated}\nrss = [1-9]\d*\ngc cycles = 0\nopen files = 0\n"
                require(re.fullmatch(sample.encode(), run(executable)), "incorrect prof sample")
                ran += 1
            elif path.stem == "time":
                clock = run(executable)
                require(b"elapsed>=5ms: true" in clock and b"wall-clock-ready: true" in clock, "clock failed")
                ran += 1
            elif path.stem in ("fs-stream", "task-io", "file"):
                src, dst = work / "输入 🌈.bin", work / "输出 🌈.bin"
                for data in (b"", bytes(range(256)) * 65537 + b"tail"):
                    src.write_bytes(data)
                    dst.write_bytes(b"old")
                    run(executable, src.name, dst.name, expect=b"")
                    require(dst.read_bytes() == data, f"{path.stem} copy failed")
                ran += 1
            elif path.stem == "fs-stat":
                folder = work / "文件信息 🌈"
                folder.mkdir()
                doc, subdir = folder / "消息.txt", folder / "目录"
                doc.write_bytes(b"abc")
                subdir.mkdir()
                entries = run(executable, folder.name).decode().splitlines()
                require(sorted(entries) == sorted([
                    f"file 3 {doc.stat().st_mtime_ns // 1_000_000} {doc.name}",
                    f"directory 0 {subdir.stat().st_mtime_ns // 1_000_000} {subdir.name}",
                ]), "incorrect file metadata")
                ran += 1
            elif path.stem == "list-directory":
                folder = work / "目录列表 🌈"
                run(executable, folder.name, code=2, expect=b"Cannot list directory (code 2)\n")
                folder.mkdir()
                run(executable, folder.name, expect=b"")
                (folder / "子目录").mkdir()
                (folder / "hello 世界 🌐.txt").touch()
                names = run(executable, folder.name).decode().splitlines()
                require(sorted(names) == sorted(p.name for p in folder.iterdir()), "incorrect directory listing")
                ran += 1
            elif path.stem == "file-ops":
                folder = work / "临时 目录 🌈"
                run(executable, folder.name, expect=b"bytes=12\n")
                require(not folder.exists(), "file operations left a directory behind")
                folder.mkdir()
                existing = folder / "草稿.txt"
                existing.write_bytes(b"previous")
                run(executable, folder.name, code=2, expect=b"Cannot create directory (code 9)\n")
                require(existing.read_bytes() == b"previous", "example modified an existing directory")
                ran += 1
            elif path.stem == "copy-bytes":
                source = work / "输入 文件.bin"
                destination = work / "复制 🌈.bin"
                payload = bytes(range(256)) * 4096 + b"\xff\x00\xfe"
                source.write_bytes(payload)
                destination.write_bytes(b"previous")
                run(executable, source.name, destination.name, expect=f"Copied {len(payload)} bytes\n".encode())
                require(destination.read_bytes() == payload, "binary copy changed bytes")
                run(executable, "missing.bin", destination.name, code=1, expect=b"Read failed (code 2)\n")
                require(destination.read_bytes() == payload, "failed copy overwrote the destination")
                ran += 1
            elif path.stem == "config-path":
                defaults = env.copy()
                defaults.pop("XTS_CONFIG", None)
                override = dict(defaults, XTS_CONFIG="设置 文件/../配置.json")
                run(executable, environment=defaults, expect=f"{work / 'config.json'}\n".encode())
                run(executable, environment=override, expect=f"{work / '配置.json'}\n".encode())
                run(executable, "./项目 🚀/dev.json", environment=override,
                    expect=f"{work / '项目 🚀' / 'dev.json'}\n".encode())
                run(executable, r"D:/data/../项目.json", environment=override, expect="D:\\项目.json\n".encode())
                for value in ("", "C:config.json"):
                    run(executable, value, environment=override, code=2,
                        expect=b"Expected a non-empty path without a relative drive prefix\n")
                if "fs.readText(" in path.read_text(encoding="utf-8"):
                    usage = b"Usage: config-path [--check | --copy destination] [file]\n"
                    run(executable, "a", "b", code=2, expect=usage)
                    run(executable, "--copy", code=2, expect=usage)
                    config = work / "配置.json"
                    dest = work / "已保存 🚀.json"
                    run(executable, "--check", code=3, environment=override, expect=b"Config file not found\n")
                    data = '{"title":"早安 🌄","port":8080}\r\n'.encode()
                    config.write_bytes(data)
                    run(executable, "--check", environment=override, expect=b"Valid JSON\n")
                    run(executable, "--copy", dest.name, config.name, environment=defaults,
                        expect=f"Verified {len(data)} bytes\n".encode())
                    require(dest.read_bytes() == data, "JSON copy changed bytes")
                    config.write_bytes(b"\xff")
                    run(executable, "--copy", dest.name, environment=override, code=3, expect=b"Invalid UTF-8\n")
                    config.write_bytes(b'{"missing":}')
                    error = run(executable, "--copy", dest.name, environment=override, code=4)
                    require(re.fullmatch(rb"Invalid JSON at offset [0-9]+\n", error), "missing JSON offset")
                    require(dest.read_bytes() == data, "invalid input replaced the last good copy")
                else:
                    run(executable, "a", "b", code=2, expect=b"Usage: config-path [file]\n")
                ran += 1
        require(not expected, f"missing examples {sorted(expected)}")
        if compare_cache:
            require(not list(work.rglob(".xtsc-*")), "cache comparison leaked staging files")
            print(f"Verified clean, cold and warm module PE parity for {built} examples")
        print(f"Built {built} examples, checked output of {ran} including file, process, JSON, task, TCP, UDP and HTTP")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--incremental", action="store_true", help="compile each example as separate module objects")
    parser.add_argument("--compare-cache", action="store_true", help="compare clean, cold and warm module builds")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("Windows x64 is required")
    try:
        verify(args.bundle.resolve(strict=True), args.incremental, args.compare_cache)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Windows check failed: {error}\n")
