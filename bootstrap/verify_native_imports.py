#!/usr/bin/env python3
"""C imports must have the same diagnostics in the editor and native builds."""
import json
from pathlib import Path
import sys

from native_stage_test import require, verify_stages
from verify_check_server import session


def verify(t):
    main = t.write("入口.xts", '''import * as api from "./api";
export fn title(): string { return "ok"; }
fn main(): i32 { return api.probe(); }
''')
    valid = 'declare fn read(out: Ptr<string>): void from "read_text";'
    unused = 'declare fn read(): string from "read_text";'
    wrong_name = 'declare fn read(): i32 from "bad-name";'
    prefix = '// UTF-8 🍊\r\n'
    source = t.write("api.xts", "")

    def replace(declaration, body="return 0;"):
        source.write_bytes((prefix + declaration + "\r\nexport fn probe(): i32 { " + body + " }\r\n").encode())

    cases = [
        (valid, None),
        (unused, "unsupported_c_extern"),
        (wrong_name, "invalid_c_extern_symbol"),
        (wrong_name.replace("bad-name", "main"), "invalid_c_extern_symbol"),
        (wrong_name.replace("bad-name", ""), "invalid_c_extern_symbol"),
        ('declare fn read(a: i32 | null): i32;', "unsupported_nullable_abi"),
        (valid, None),
    ]
    output = t.work / "main.c"
    builds = [("--emit=c",), ("--emit=c", "--release")]
    if sys.platform != "linux":
        builds.append(("--release", "--incremental"))
    with session(t.compiler, t.work) as send:
        for seq, (declaration, code) in enumerate(cases):
            replace(declaration)
            one = t.check(main, status=1 if code else 0)
            for attempt in (1, 2):
                payload, _ = send("check", main, 2 * seq + attempt)
                require(json.loads(payload) == one, (declaration, attempt, payload[:500]))
            if code is None:
                t.run(main, "--emit=c", "--no-cache", "-o", output)
                continue
            issue = one["diagnostics"][0]
            require(issue["code"] == code and Path(issue["path"]).name == source.name, issue)
            if code != "unsupported_nullable_abi":
                require(issue["start"] == len(prefix.encode()) and issue["line"] == 2
                        and issue["column"] == 1, issue)
            for flags in [("--release",), ("--no-gc",), ("--no-alloc",)]:
                require(t.check(main, *flags, status=1)["diagnostics"] == [issue], (flags, issue))
            previous = output.read_bytes()
            for flags in builds:
                result = t.run(main, *flags, "--no-cache", "-o", output, status=1)
                actual = json.loads(result.stdout or result.stderr)["diagnostics"]
                require(actual == [issue], (flags, actual, issue))
                require(output.read_bytes() == previous, "invalid import overwrote existing output")

    replace(unused, "unsafe(() => { const s = read(); return s.length as i32; });")
    require(t.check(main, status=1)["diagnostics"][0]["code"] == "unsupported_c_extern", "used import")
    replace(valid, 'let text = ""; unsafe(() => { read(addressOf(text)); }); return text.length as i32;')
    t.check(main)
    t.run(main, "--emit=c", "--no-cache", "-o", output)
    replace("when (feature.broken) { " + unused + " }")
    t.check(main)
    require(t.check(main, "--feature", "broken", status=1)["diagnostics"][0]["code"]
            == "unsupported_c_extern", "active imports only")


if __name__ == "__main__":
    verify_stages(verify, "native import signatures, symbols, spans and check-server edits")
