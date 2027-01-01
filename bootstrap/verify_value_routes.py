#!/usr/bin/env python3
"""Check XMediaBar routes with a recording host, before or after the v116 migration."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import tempfile
import textwrap

from native_stage_test import Stage, require
from self_host import bundle_compilers
from verify_packages import write


def migrate_scenes(source):
    def lower(match):
        header, lines, fallback = match.groups()
        cases = re.findall(r'  if \(id == (\d+)\) \{ (.*) \}', lines)
        require([int(key) for key, _ in cases] == list(range(29)), header)
        arms = [f"    case {key}: {{ {body.removesuffix(' return;')} }}" for key, body in cases]
        return header + "\n  switch (id) {\n" + "\n".join(arms) + "\n    default: { " + fallback + " }\n  }\n}"

    result, count = re.subn(r'(export fn (?:name|draw)\([^\n]+)\n((?:  if \(id == .+\n)+)  (.+)\n}', lower, source)
    require(count == 2, "expected both name and draw")
    return result


def migrate_actions(source):
    # Grouped keys keep a shared body. Only move disjoint, literal-only
    # predicates ahead of them. The stateful fallback must remain last.
    before, rest = source.split("fn dispatch(", 1)
    header, rest = rest.split("\n", 1)
    branches, rest = rest.split(' else if (b.flag("hasPref"))', 1)
    tail, after = rest.split("\n}", 1)
    pattern = re.compile(r'\s*(?:else )?if \((same\(key, "[^"]+"\)(?: \|\| same\(key, "[^"]+"\))*)\) '
                         r'(\{[^\n]*}|\{\n.*?\n  })', re.S)
    offset, singles, shared, keys = 0, [], [], []
    while offset < len(branches):
        arm = pattern.match(branches, offset)
        require(arm is not None, branches[offset:offset + 70])
        test, body = arm.groups()
        labels = re.findall(r'same\(key, "([^"]+)"\)', test)
        keys.extend(labels)
        if len(labels) == 1:
            singles.append(f'  case "{labels[0]}": {body}')
        else:
            shared.append(f"if ({test}) {body}")
        offset = arm.end()
    require(len(keys) == len(set(keys)) == 51, "check the literal key set")
    fallback = " else ".join([*shared, 'if (b.flag("hasPref"))' + tail])
    body = textwrap.indent("\n".join(singles), "  ") + "\n    default: {\n"
    body += textwrap.indent("  " + fallback, "    ") + "\n    }"
    body = re.sub(r'same\(key, ("[^"]+")\)', r'key == \1', body)
    before = re.sub(r'import \{ strings } from "std";.*?\n}\n', '', before, flags=re.S)
    result = before + "fn dispatch(" + header + "\n  switch (key) {\n" + body + "\n  }\n}" + after
    require("same(" not in result, "unexpected use of the helper")
    return result, keys


def migration(src):
    scenes = (src / "scenes.xts").read_text(encoding="utf8")
    actions = (src / "actions.xts").read_text(encoding="utf8")
    if "switch (key)" in actions:
        dispatch = actions.split("fn dispatch(", 1)[1].split("\n}", 1)[0]
        keys = re.findall(r'case "([^"]+)":', dispatch)
        require(len(keys) == len(set(keys)) == 51, "check the literal key set")
        return None, (scenes, actions), keys
    migrated, keys = migrate_actions(actions)
    return (scenes, actions), (migrate_scenes(scenes), migrated), keys


HOST = '''export fn command(key: string, value: i32, view: i32): void {
  std.println("cmd"); std.println(key); std.println(value); std.println(view);
}
export fn set(key: string, value: i32): void { std.println("set"); std.println(key); std.println(value); }
export fn get(key: string): i32 { std.println("get"); std.println(key); return 3; }
export fn flag(key: string): boolean { std.println("flag"); std.println(key); return FLAG; }
export fn at(key: string, i: i32): i32 { std.println("at"); std.println(key); return i % 2; }
'''

SEARCH = '''export fn open(i: i32): void { std.println("open"); std.println(i); }
export fn navigate(i: i32, enter: boolean): void { std.println("navigate"); std.println(i); std.println(enter); }
'''

DRIVER = '''const inputs: Array<string> = KEYS;
const values: Array<i32> = [-10000, 0, 1, 2, 3, 4, 5, 7, 8];
fn main(): void {
  for (let i: i32 = -1; i < 30; i++) {
    std.println(name(i)); draw({ id: i }, i);
  }
  for (let i: usize = 0; i < inputs.length; i++) {
    for (let n: usize = 0; n < values.length; n++) {
      std.println("event"); dispatch(inputs[i], values[n], n as i32);
    }
  }
}
'''


def fixture(t, src, scenes, actions, keys):
    # Record the selected drawing function instead of invoking any platform APIs.
    start = "const names:" if "const names:" in scenes else "export fn name("
    draw = scenes[scenes.index(start):].replace("f.Field", "Field")
    draw, count = re.subn(r'(\w+\.\w+)\(field\);', r'std.println("\1");', draw)
    require(count == 30, count)
    draw = "type Field = { id: i32; };\n" + draw
    source = actions.split("export fn process()", 1)[0]
    driver = DRIVER.replace("KEYS", json.dumps(keys))
    if 'from "./scenes"' in source:
        # The migrated dispatcher reads the scene count and the actual slider
        # table. Preserve those module boundaries, including in split builds.
        t.write("prefs/ranges.xts", (src / "prefs/ranges.xts").read_text(encoding="utf8"))
        t.write("scenes.xts", draw)
        t.write("actions.xts", source.replace("fn dispatch(", "export fn dispatch(", 1))
        return 'import { dispatch } from "./actions";\nimport { name, draw } from "./scenes";\n' + driver
    return source + draw + driver


def verify(bundle, src):
    before, after, keys = migration(src)
    keys.extend(["", "unknown-action"])
    traces = {}
    pairs = (before, after) if before else (after,)
    if not before:
        # Use the pre-migration traces already recorded at v116 acceptance.
        report = Path(__file__).parent / "results/2027-01-01-windows-x64-v116.json"
        traces.update(json.loads(report.read_text(encoding="utf8"))["xmediabar"]["routing"]["traceSha256"])
    for compiler in bundle_compilers(bundle):
        with tempfile.TemporaryDirectory(prefix="xts routes ") as temp:
            t = Stage(compiler, bundle / "sources", Path(temp), False)
            write(t.work / "prefs/search.xts", SEARCH)
            for flag in ("true", "false"):
                t.write("host.xts", HOST.replace("FLAG", flag))
                for pair in pairs:
                    entry = t.write("main.xts", fixture(t, src, *pair, keys))
                    for flags in ((), ("--incremental",)):
                        result = t.run("run", entry, "--release", "--no-cache", "--metrics", *flags)
                        trace = result.stdout.replace(b"\r\n", b"\n")
                        memory = json.loads(result.stderr)["memory"]
                        require(memory["allocatedBytes"] == 0, memory)
                        require(trace.count(b"event\n") == len(keys) * 9, trace[:150])
                        digest = hashlib.sha256(trace).hexdigest()
                        require(traces.setdefault(flag, digest) == digest, (compiler, flags, digest))
    require(traces["true"] != traces["false"], traces)

    def sizes(pair):
        return [len(s.encode()) for s in pair]

    return dict(beforeBytes=sizes(before) if before else None, afterBytes=sizes(after), sceneInputs=31, actionKeys=len(keys) - 2,
                actionInputs=len(keys) * 9 * 2, traceSha256=traces, allocatedBytes=0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--src", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(verify(args.bundle.resolve(), args.src.resolve()), indent=2))
