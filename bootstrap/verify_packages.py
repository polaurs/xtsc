"""Exercise the installed CLI, direct imports, active native links and editor reloads."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import sys

from native_stage_test import Stage, require, verify_stages
from verify_check_server import session, single


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def manifest(root, **fields):
    return write(root / "xts.json", json.dumps(fields, indent=2) + "\n")


def plan(t, src, *args):
    return json.loads(t.run("deps", src, "--json", *args).stdout)


def failure(t, entry, code, path=None):
    issue = t.check(entry, status=1)["diagnostics"][0]
    require(issue["code"] == code and issue["line"] > 0 and issue["column"] > 0, issue)
    if path:
        require(Path(issue["path"]) == path, issue)


def project(t):
    # JSON escapes in the path include a UTF-16 surrogate pair.
    app, lib, base = (t.work / name for name in ("客户端", "颜色 🌲", "base"))
    src = write(app / "src/main.xts", 'import * as color from "color/rgb";\n'
                'fn main(): void { std.println(color.answer()); }\n')
    dep = dict(path="../颜色 🌲", version="0.2.0-dev")
    home = manifest(app, dependencies={"color": dep, "idle": "../missing"})
    manifest(lib, name="color", version=dep["version"], dependencies={"base": "../base"},
             exports={"./rgb": "./src/rgb.xts", "./alias": "./src/rgb.xts"})
    color = write(lib / "src/rgb.xts", 'import { offset } from "./private";\n'
                  'import { numberValue } from "base";\n'
                  'export fn answer(): i32 { return numberValue() + offset(); }\n')
    private = write(lib / "src/private.xts", "export fn offset(): i32 { return 2; }\n")
    manifest(base, name="base", version="1", exports={".": "./index.xts"})
    write(base / "index.xts", "export fn numberValue(): i32 { return 40; }\n")
    resolved = plan(t, src)
    require([p["name"] for p in resolved["packages"]] == ["", "color", "base"], resolved)
    require([p["dependencies"] for p in resolved["packages"]] == [["color"], ["base"], []], resolved)
    require(not resolved["links"] and b"color@0.2.0-dev" in t.run("deps", src).stdout, resolved)
    t.output(src, "42\n", "--no-cache")
    t.output(src, "42\n", "--release", "--incremental", "--no-alloc")
    definition = t.query(src, "--definition", "color.ans")["definitions"]
    require(len(definition) == 1 and Path(definition[0]["path"]) == color, definition)
    items = t.query(src, "--complete", "color.")["items"]
    require("answer" in {row["name"] for row in items}, items)
    alias = write(app / "both.xts", 'import * as a from "color/rgb"; import * as b from "color/alias";\n'
                  'fn main(): void { std.println(a.answer() + b.answer()); }\n')
    t.output(alias, "84\n", "--release")
    # No dependency leaking from color to the root. No deep file imports.
    for name, code in [("base", "unknown_package"), ("color", "package_not_exported"),
                       ("color/src/private", "package_not_exported"), ("idle", "missing_package"),
                       ("color/../src", "invalid_package_import"), ("color//rgb", "invalid_package_import")]:
        bad = write(app / "bad.xts", f'import * as bad from "{name}"; fn main(): void {{}}\n')
        failure(t, bad, code, home if name == "idle" else bad)
    original = color.read_bytes()
    write(color, 'import { numberValue } from "../../base/index"; export fn answer(): i32 { return numberValue(); }\n')
    failure(t, src, "package_boundary", color)
    color.write_bytes(original)
    for other, code in [({**dep, "version": "0.3"}, "package_version_mismatch"),
                        ("../base", "package_name_mismatch")]:
        manifest(app, dependencies={"color": other})
        failure(t, src, code, home)
    manifest(app, dependencies={"color": dep})
    # Changing only a manifest must take effect in the same check-server process.
    write(lib / "src/alternate.xts", "export fn different(): void {}\n")
    saved = (lib / "xts.json").read_bytes()
    with session(t.compiler, t.work) as send:
        for seq in range(1, 6):
            if seq == 2:
                manifest(lib, name="color", version=dep["version"], exports={"./rgb": "./src/alternate.xts"})
            if seq == 3:
                write(lib / "xts.json", '{"name":')
            if seq == 4:
                (lib / "xts.json").write_bytes(saved)
            payload, _ = send("check", src, seq)
            require(payload == single(t.compiler, t.work, "check", src), payload[:300])
            require(json.loads(payload)["success"] == (seq not in (2, 3)), payload[:300])
    # File contents with an unchanged signature still invalidate the right object.
    cache = t.work / "module cache"
    t.output(src, "42\n", "--release", "--incremental", "--cache-dir", cache)
    write(private, "export fn offset(): i32 { return 3; }\n")
    t.output(src, "43\n", "--release", "--incremental", "--cache-dir", cache)
    # The loader uses a fresh registry for every invocation.
    for text in ('{"name":"hello", "name":"again"}', '{"name":"a",}', '{"dependencies":[]}',
                 '{"exports":{".":"../external.xts"}}', '{"name":"std"}', '{"dependencies":{"math":"../base"}}',
                 '{"dependencies":{"lib":"/root"}}', '{"dependencies":{"lib":"C:/absolute"}}',
                 '{"dependencies":{"lib":"../bad\\u0000name"}}', '{"dependencies":{"lib":"\\uD800"}}',
                 '{"native":{"windows":{"./lib.xts":["-Wl,foo"]}}}', '{"version":"^2"}', '{} garbage'):
        write(home, text)
        failure(t, src, "invalid_manifest", home)
    manifest(app, dependencies={"color": dep})
    # A different public module in the ancestor forms a package-only cycle.
    manifest(base, name="base", exports={".": "./index.xts"}, dependencies={"color": "../颜色 🌲"})
    manifest(lib, name="color", version=dep["version"], dependencies={"base": "../base"},
             exports={"./rgb": "./src/rgb.xts", "./alt": "./src/alternate.xts"})
    write(base / "index.xts", 'import * as alt from "color/alt"; export fn numberValue(): i32 { return 40; }\n')
    failure(t, src, "package_cycle")
    # Two imports of one name must agree even when the versions match.
    write(base / "index.xts", "export fn numberValue(): i32 { return 40; }\n")
    manifest(base, name="base", version="1", exports={".": "./index.xts"})
    parallel = t.work / "other"
    manifest(parallel, name="base", version="1", exports={".": "./index.xts"})
    write(parallel / "index.xts", "export fn numberValue(): i32 { return 0; }\n")
    manifest(app, dependencies={"color": dep, "base": "../other"})
    write(src, 'import * as c from "color/rgb"; import * as b from "base"; fn main(): void {}\n')
    failure(t, src, "package_conflict")
    vendor = app / "vendor/utils"
    manifest(vendor, name="utils", exports={".": "./index.xts"})
    write(vendor / "index.xts", "export fn helper(): i32 { return 9; }\n")
    write(vendor / "private.xts", "export fn hidden(): i32 { return 99; }\n")
    manifest(app, dependencies={"utils": "./vendor/utils"})
    write(src, 'import { hidden } from "../vendor/utils/private"; fn main(): void {}\n')
    failure(t, src, "package_boundary", src)
    write(src, 'import { helper } from "utils"; fn main(): void { std.println(helper()); }\n')
    t.output(src, "9\n", "--no-cache")


def native(t):
    app, lib = t.work / "consumer", t.work / "bridge"
    entry = write(app / "main.xts", 'import * as b from "bridge";\nfn main(): void { std.println(b.answer()); }\n')
    home = manifest(app, dependencies={"bridge": "../bridge"})
    backend = write(lib / "src/ffi.xts", "declare fn hostAnswer(): i32;\n"
                    "export fn answer(): i32 { unsafe(() => { return hostAnswer(); }); }\n")
    write(lib / "src/fallback.xts", "export fn answer(): i32 { return 7; }\n")
    write(lib / "src/index.xts", 'when (feature.plain) { import * as impl from "./fallback"; }\n'
          'else { import * as impl from "./ffi"; }\nexport fn answer(): i32 { return impl.answer(); }\n')
    target = "windows" if sys.platform == "win32" else "macos"
    unused = "linux"
    inputs = ["./src/host file.c", "./src/host file.c"]
    if target == "windows":
        inputs.extend(["lib:gdi32", "lib:gdi32"])
    rules = {target: {"./src/ffi.xts": inputs, "./src/unused.xts": ["./missing.c"]},
             unused: {"./src/ffi.xts": ["./missing.c"]}}
    desc = manifest(lib, name="bridge", exports={".": "./src/index.xts"}, native=rules)
    failure(t, entry, "invalid_native_input", desc)
    require(not plan(t, entry, "--feature", "plain")["links"], "unused backend was linked")
    t.output(entry, "7\n", "--feature", "plain", "--no-alloc")
    source = write(lib / "src/host file.c", "int hostAnswer(void) { return 42; }\n")
    links = plan(t, entry)["links"]
    require(Path(links[0]) == source and links[1:] == (["-lgdi32"] if target == "windows" else []), links)
    t.output(entry, "42\n", "--no-cache", "--link", source)
    flags = ["--incremental", "--verbose", "--release", "--cache-dir", t.work / "cache"]
    t.output(entry, "42\n", *flags)
    write(source, "int hostAnswer(void) { return 99; }\n")
    log = t.output(entry, "99\n", *flags)
    if target == "windows":
        require(b"hit, 0 compiled" in log, log)
    # The link plan can change without any XTS byte changing.
    alternate = write(lib / "src/other.c", "int hostAnswer(void) { return 24; }\n")
    rules[target]["./src/ffi.xts"] = ["./src/other.c"]
    manifest(lib, name="bridge", exports={".": "./src/index.xts"}, native=rules)
    log = t.output(entry, "24\n", *flags)
    if target == "windows":
        require(b"hit, 0 compiled" in log, log)
    for path in (home, desc, alternate, backend):
        before = path.read_bytes()
        result = t.run(entry, "-o", path, status=1)
        require(json.loads(result.stdout)["diagnostics"][0]["code"] == "output_conflict" and
                path.read_bytes() == before, path)
    t.check(entry, "--no-alloc", status=2)
    t.run("deps", entry, "--link", source, status=2)


def binary(t):
    if sys.platform != "win32":
        return
    # Build a real XTS ABI declaration and consume it as the package entry.
    # No implementation source is visible to the application.
    app, lib = t.work / "client", t.work / "numeric"
    impl = write(t.work / "build/api.xts", "export fn twice(x: i32): i32 { return x + x; }\n")
    api = lib / "api.d.xts"
    obj = lib / "api.obj"
    lib.mkdir()
    t.run(impl, "--emit=decl", "-o", api)
    t.run(impl, "--emit=obj", "--release", "-o", obj)
    manifest(app, dependencies={"numeric": "../numeric"})
    exe = write(app / "main.xts", 'import { twice } from "numeric";\n'
                'fn main(): i32 { unsafe(() => { return twice(21); }); }\n')
    cli = Stage(t.compiler, t.sources, app, False)
    tool = t.sources.parent / "toolchain/bin/llvm-ar.exe"
    archiver = tool if tool.is_file() else shutil.which("llvm-ar")
    require(archiver, "need llvm-ar for the Windows static library check")
    for suffix in ("obj", "lib", "a"):
        artifact = obj.with_suffix("." + suffix)
        if artifact != obj:
            t.native(archiver, "rcs", artifact, obj)
        manifest(lib, name="numeric", exports={".": "./api.d.xts"},
                 native={"windows": {"./api.d.xts": ["./" + artifact.name]}})
        if artifact == obj:
            cli.run("lock")
        require([Path(link) for link in plan(t, exe)["links"]] == [artifact], artifact)
        cli.run("run", exe, "--locked", "--release", "--no-cache", status=42)
        cli.run("run", exe, "--locked", "--release", "--incremental", "--cache-dir", app / "cache", status=42)


def redirects(t):
    app, lib, other = (t.work / p for p in ("redirect", "inside", "outside"))
    src = write(app / "main.xts", 'import * as m from "inside"; fn main(): void { std.println(m.n()); }\n')
    manifest(app, dependencies={"inside": "../inside"})
    desc = manifest(lib, name="inside", exports={".": "./alias.xts"})
    foreign = write(other / "private.xts", "export fn n(): i32 { return 9; }\n")
    try:
        (lib / "alias.xts").symlink_to(foreign)
    except OSError as error:
        if sys.platform != "win32" or error.winerror not in (5, 1314):
            raise
        print("symlink checks skipped: Windows requires symlink permission", flush=True)
        return
    failure(t, src, "invalid_package_export", desc)
    target = "windows" if sys.platform == "win32" else "macos"
    write(lib / "entry.xts", "export fn n(): i32 { return 3; }\n")
    for name, file in (("private", write(other / "foreign.c", "int foreign;\n")),
                       ("ext", write(lib / "text.txt", "unrecognized native file type"))):
        (lib / (name + ".c")).symlink_to(file)
        manifest(lib, name="inside", exports={".": "./entry.xts"},
                 native={target: {"./entry.xts": [f"./{name}.c"]}})
        failure(t, src, "invalid_native_input", desc)
    # A redirected project file must not cause a command to mutate a sibling.
    project = t.work / "redirected project"
    project.mkdir()
    (project / "xts.json").symlink_to(app / "xts.json")
    cli = Stage(t.compiler, t.sources, project, False)
    saved = (app / "xts.json").read_bytes()
    for command in (("remove", "inside"), ("add", "../inside"), ("lock",)):
        result = json.loads(cli.run(*command, status=1).stdout)
        require(result["diagnostics"][0]["code"] == "manifest_write", result)
    require((app / "xts.json").read_bytes() == saved and not (app / "xts.lock").exists(), saved)


def edits(t):
    app = t.work / "edit"
    app.mkdir()
    cli = Stage(t.compiler, t.sources, app, False)
    path = app / "xts.json"
    cli.run("remove", "absent", status=1)
    cli.run("add", "--unknown", status=2)
    cli.run("add", "../missing", status=1)
    require(not path.exists(), "failure created a manifest")
    for name in ("one", "two", "three", "four", "five"):
        lib = t.work / name
        manifest(lib, name=name, version="1.0.0", exports={".": "./index.xts"})
        write(lib / "index.xts", "export fn value(): i32 { return 1; }\n")
    cli.run("add", r"..\one" if sys.platform == "win32" else "../one")
    before = path.read_bytes()
    cli.run("add", "../one")
    require(path.read_bytes() == before, "repeated add modified manifest")
    require(json.loads(before)["dependencies"]["one"] == {"path": "../one", "version": "1.0.0"}, before)
    manifest(t.work / "other-one", name="one", version="2", exports={".": "./index.xts"})
    cli.run("add", "../other-one", status=1)
    require(path.read_bytes() == before, "add replaced an existing package")
    cli.run("add", "../two")
    cli.run("add", "../three")
    cli.run("remove", "two")
    require(list(json.loads(path.read_bytes())["dependencies"]) == ["one", "three"], path)
    cli.run("remove", "three")
    cli.run("remove", "one")
    require(json.loads(path.read_bytes())["dependencies"] == {}, "last removal")
    # Edit only the selected property. Preserve unrelated escapes and BOM.
    initial = b'\xef\xbb\xbf{\r\n  "name": "app",\r\n  "exports": {".":"./\\u0061.xts"}\r\n}\r\n'
    path.write_bytes(initial)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda name: cli.run("add", "../" + name), ("four", "five")))
    updated = path.read_bytes()
    require(updated.startswith(initial.split(b"\r\n}")[0]) and b"\n" not in updated.replace(b"\r\n", b"") and
            set(json.loads(updated)["dependencies"]) == {"four", "five"}, updated)
    cli.run("remove", "four")
    require(set(json.loads(path.read_bytes())["dependencies"]) == {"five"}, "first removal")
    invalid = b'{"dependencies":{"bad":""}}'
    path.write_bytes(invalid)
    cli.run("add", "../one", status=1)
    cli.run("remove", "bad", status=1)
    require(path.read_bytes() == invalid, "invalid manifest changed")


def locks(t):
    group = t.work / "lock test"
    app, lib, leaf, idle = (group / name for name in ("app", "z", "叶子 🌲", "idle"))
    src = write(app / "src/main.xts", 'import { value } from "z"; fn main(): void { std.println(value()); }\n')
    cli = Stage(t.compiler, t.sources, app, False)
    lock = app / "xts.lock"

    def rejects(code, *args):
        result = json.loads(cli.run(*args, status=1).stdout)
        require(result["diagnostics"][0]["code"] == code, result)

    rejects("missing_manifest", "lock")
    cli.run("lock", "--update", status=2)
    cli.run("deps", src, "--locked", status=2)
    rejects("missing_manifest", "--check", "--json", "--locked", write(app / "bare.xts", "fn main(): void {}\n"))
    manifest(app, dependencies={"z": "../z", "idle": "../idle"})
    manifest(lib, name="z", version="1.2", dependencies={"leaf": "../叶子 🌲"}, exports={".": "./a.xts"})
    write(lib / "a.xts", 'import { get } from "leaf"; export fn value(): i32 { return get(); }\n')
    manifest(leaf, name="leaf", version="a", exports={".": "./b.xts"})
    code = write(leaf / "b.xts", "export fn get(): i32 { return 7; }\n")
    # Ordinary builds only follow active imports. The lock covers inactive declarations as well.
    t.check(src)
    rejects("missing_package", "lock")
    manifest(idle, name="idle", exports={".": "./idle.xts"})
    rejects("missing_lock", "lock", "--check")
    rejects("missing_lock", "run", src, "--locked")
    require(not lock.exists(), "check mode wrote a file")
    cli.run("lock")
    initial = lock.read_bytes()
    expected = [{"name": "$root", "dependencies": {"idle": "../idle", "z": "../z"}},
                {"name": "idle", "dependencies": {}},
                {"name": "leaf", "version": "a", "dependencies": {}},
                {"name": "z", "version": "1.2", "dependencies": {"leaf": "../叶子 🌲"}}]
    require(json.loads(initial) == {"format": "xts-local-1", "packages": expected}, initial)
    manifest(app, dependencies={"idle": "../idle", "z": {"path": "../z", "version": "1.2"}})
    cli.run("lock", "--check")
    cli.run("lock")
    require(lock.read_bytes() == initial, "dependency order leaked into lock")
    t.output(src, "7\n", "--locked", "--release", "--incremental")
    write(code, "export fn get(): i32 { return 8; }\n")
    t.output(src, "8\n", "--locked", "--feature", "other")
    moved = shutil.copytree(group, t.work / "relocated")
    t.check(moved / "app/src/main.xts", "--locked")
    lock.write_bytes(initial.replace(b"\n", b"\r\n"))
    cli.run("lock", "--check")
    rejects("output_conflict", src, "--locked", "-o", lock)
    manifest(leaf, name="leaf", version="b", exports={".": "./b.xts"})
    rejects("stale_lock", "--check", "--json", "--locked", src)
    rejects("stale_lock", "lock", "--check")
    require(lock.read_bytes() == initial.replace(b"\n", b"\r\n"), "check rewrote stale lock")
    cli.run("lock")
    t.check(src, "--locked")
    saved = lock.read_bytes()
    manifest(idle, name="idle", dependencies={"z": "../z"})
    rejects("stale_lock", "lock", "--check")
    manifest(leaf, name="leaf", version="b", dependencies={"z": "../z"}, exports={".": "./b.xts"})
    rejects("package_cycle", "lock")
    require(lock.read_bytes() == saved, "failed resolution replaced lock")
    manifest(leaf, name="leaf", version="b", exports={".": "./b.xts"})
    lock.write_bytes(b'{"format": "different"}')
    rejects("invalid_lock", "lock")
    require(lock.read_bytes() == b'{"format": "different"}', "unknown lock format overwritten")


def verify(t):
    demo = t.sources / "examples/packages/demo/main.xts"
    t.output(demo, "42\n", "--release", "--incremental", "--locked", "--no-alloc")
    project(t)
    native(t)
    binary(t)
    redirects(t)
    edits(t)
    locks(t)


if __name__ == "__main__":
    verify_stages(verify, "local packages, native links, diagnostics, check-server, edits and locks")
