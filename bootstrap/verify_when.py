#!/usr/bin/env python3
"""Check conditional compilation from the driver through the editor protocols."""
import sys

from native_stage_test import require, verify_stages
from verify_check_server import session

TRACE = ("--feature", "trace", "--feature", "_gpu2", "--feature", "trace")
SOURCE = """// 条件选择 🎨
when (target.PLATFORM && target.ARCH && !target.wasm32) {
  import * as api from "./real";
} else when (true) {
  import * as api from "./absent";
} else {
  import * as missing from "./missing";
}
when (feature.trace && (build.debug || false)) {
  fn selected(): u32 { return 3; }
} else when (feature._gpu2) {
  fn selected(): u32 { return 5; }
} else {
  fn selected(): u32 { return 7; }
}
fn when(value: u32): u32 { return value; }
fn main(): void {
  when (build.release) {
    std.println(11);
  } else {
    std.println(api.read());
  }
  when (false) {
    when (true) { ghost(); }
    std.println("never emitted");
  }
  when (true || false && false) {
    when (feature.trace) { when(123); }
    std.println(selected());
  }
}
"""


def verify(t):
    system, arch = {"win32": ("windows", "x64"), "darwin": ("macos", "arm64"),
                    "linux": ("linux", "x64")}[sys.platform]
    text = SOURCE.replace("PLATFORM", system).replace("ARCH", arch).replace("\n", "\r\n")
    t.write("real.xts", "export fn read(): u32 { return 42; }\n")
    main = t.write("条件.xts", text)
    data = main.read_bytes()
    flags = () if sys.platform == "linux" else ("--incremental", "--verbose", "--cache-dir", "cache")
    t.output(main, "42\n7\n", *flags)
    changed = t.output(main, "42\n3\n", *flags, *TRACE)
    if flags:
        require(b"1 compiled" in changed, changed)
        hot = t.output(main, "42\n3\n", *flags, *TRACE, "--feature", "unrelated")
        require(b"0 compiled" in hot or b"C/ABI cache hit" in hot, hot)
    t.output(main, "11\n5\n", *flags, *TRACE, "--release")
    t.output(main, "42\n3\n", *TRACE, "-O2", "-O0")
    t.output(main, "42\n7\n", "--", "--release", "--feature", "trace")
    t.output(main, "42\n7\n", "--feature", "TRACE")
    c = t.work / "out.c"
    t.run(main, "--emit=c", "-o", c)
    require(b"never emitted" not in c.read_bytes(), "excluded literal emitted")

    for opts, value in (((), 7), (TRACE, 3), (TRACE + ("--release",), 5)):
        ranges = t.check(main, *opts)["inactive"]
        spans = [data[span["start"]:span["end"]] for span in ranges]
        require(all(a["end"] <= b["start"] for a, b in zip(ranges, ranges[1:])), ranges)
        require(sum(b"ghost()" in span for span in spans) == 1, spans)
        require(all(f"return {value};".encode() not in span for span in spans), spans)
        definitions = t.query(main, "--definition", "std.println(sel", *opts)["definitions"]
        require(len(definitions) == 1 and definitions[0]["start"] ==
                data.index(f"selected(): u32 {{ return {value};".encode()), definitions)
        labels = lambda anchor: {item["name"] for item in t.query(main, "--complete", anchor, *opts)["items"]}
        require(labels("target.") == {"linux", "macos", "windows", "arm64", "x64", "wasm32"}, opts)
        require(labels("build.") == {"debug", "release", "noGc", "noAlloc"}, opts)
        require(labels("feature.") == ({"trace", "_gpu2"} if opts else set()), opts)
        require(labels("api.") == (set() if "--release" in opts else {"read"}), opts)
        with session(t.compiler, t.work, options=opts) as send:
            for i, mode in enumerate(("check", "check", "lint"), 1):
                expected = t.run("--check" if mode == "check" else "lint", "--json", main, *opts,
                                 status=1 if mode == "lint" else 0).stdout
                require(send(mode, main, i)[0] == expected, (mode, opts))

    t.write("alt.xts", 'when (feature.trace) { export fn trace(): void {} } else { export fn normal(): void {} }')
    user = t.write("alias.xts", 'import * as alt from "./alt"; fn main(): void { alt.normal(); }')
    for opts, name in (((), "normal"), (TRACE, "trace")):
        members = t.query(user, "--complete", "alt.", *opts)["items"]
        require([m["name"] for m in members] == [name], members)
    t.check(user)
    t.check(user, *TRACE, status=1)

    strict = t.write("strict.xts", """fn main(): void {
  when (build.noAlloc && build.noGc) { std.println(2); }
  else when (build.noGc) { std.println(1); }
  else { std.println(0); }
}""")
    for options, expected in (((), "0"), (("--no-gc",), "1"), (("--no-alloc",), "2")):
        t.output(strict, expected + "\n", *options)
    # A different import choice can also change the public ABI of a dependency.
    t.write("choice.xts", """when (feature.small) {
  export fn value(): f32 { return 1; }
} else {
  export fn value(): number { return 1; }
}
""")
    caller = t.write("layout.xts", 'import { value } from "./choice"; fn main(): void { std.println(sizeOf(value())); }')
    for mode in ((), flags) if flags else ((),):
        for extra, expected in (((), "8"), (("--feature", "small"), "4"), ((), "8")):
            t.output(caller, expected + "\n", *mode, *extra)
    hidden = t.write("scope.xts", "fn main(): void { when (true) { const x = 1; } std.println(x); }")
    t.check(hidden, status=1)
    for condition in ("target.invalid", "build.profile", "true || target.widows",
                      "feature.", "runtime()", "true == true", "", "!" * 150 + "false"):
        bad = t.write("bad.xts", f"when ({condition}) {{ }} fn main(): void {{}}")
        require(t.check(bad, status=1)["diagnostics"][0]["code"] == "parse_error", condition)
    for body in ("when (false) { fn broken(): void { const x = ; } }",
                 "when (true) { } else when (build.oops) { }",
                 "when (true) {" * 150 + "}" * 150):
        bad = t.write("syntax.xts", body + " fn main(): void {}")
        require(t.check(bad, status=1)["diagnostics"][0]["code"] == "parse_error", body[:30])
    for invalid in ("a-b", "1abc", "a.b", "中文", "--feature", ""):
        err = t.check(main, "--feature", invalid, status=2)
        require(err["diagnostics"][0]["code"] == "invalid_arguments", err)
    t.run(main, "--feature", status=2)
    unformatted = b"when(target.windows&&(!feature.mock||build.debug)){fn main():void{}}else{fn main():void{}}\n"
    formatted = t.run("fmt", "--stdin", data=unformatted).stdout
    require(b"when (target.windows && (!feature.mock || build.debug)) {" in formatted, formatted)
    require(t.run("fmt", "--stdin", *TRACE, data=formatted).stdout == formatted, formatted)
    require(formatted.count(b"fn main()") == 2 and b"} else {" in formatted, formatted)


if __name__ == "__main__":
    verify_stages(verify, "when selection, diagnostics, cache and editor protocols")
