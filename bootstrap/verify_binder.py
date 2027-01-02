#!/usr/bin/env python3
"""Check the XTS module binder against its own project and focused binding fixtures."""
import json
import subprocess

from bootstrap import ROOT
from verify_loader import verify_graph
from verify_parser import frontend_tools


def verify_bindings(project):
    seen = set()
    modules = project["modules"]
    for binding in project["bindings"]:
        module, node, target = (binding[key] for key in ("module", "node", "target"))
        assert 0 <= module < len(modules) and 0 <= target < len(modules), binding
        assert 0 <= node < len(modules[module]["nodes"]), binding
        assert (module, node) not in seen, binding
        seen.add((module, node))
        use = modules[module]["nodes"][node]
        declarations = binding["declarations"]
        kind = binding["kind"]
        if kind == "type_parameter":
            assert use["kind"] == "type" and "qualifier" not in use, binding
            assert target == module and declarations == [], binding
            position = binding["parameter"] - 1
            nodes = modules[module]["nodes"]
            assert any(owner["start"] <= use["start"] < owner["end"]
                       and 0 <= position < len(owner.get("typeParameters", []))
                       and nodes[owner["typeParameters"][position]]["name"] == use["name"] for owner in nodes), binding
            continue
        if kind == "namespace":
            assert use["kind"] == "identifier" and declarations == [], binding
            continue
        assert kind in ("type", "function", "constant") and declarations == sorted(set(declarations)), binding
        expected = ("type_declaration", "type_alias", "interface_declaration", "class_declaration", "class_template") if kind == "type" else (kind,)
        assert declarations, binding
        if kind == "type" and use["kind"] == "type":
            assert len(declarations) == 1, binding
        assert use["kind"] in ("identifier", "type", "call", "member"), (binding, use)
        for item in declarations:
            assert 0 <= item < len(modules[target]["nodes"]), binding
            declaration = modules[target]["nodes"][item]
            assert declaration["kind"] in expected, (binding, declaration)
            assert target == module or declaration["exported"], (binding, declaration)
            if use["kind"] in ("identifier", "type", "member"):
                assert use["name"] == declaration["name"], (binding, declaration)


def verify(binder, compiler, directory, root=ROOT):
    count = 0

    def invoke(path, *, status=0, std=None, cwd=root):
        nonlocal count
        flags = ["--std", std] if std is not None else []
        result = subprocess.run([binder, *flags, path], cwd=cwd, capture_output=True, encoding="utf-8", timeout=20)
        assert result.returncode == status and not result.stderr, (path, result.returncode, result.stderr, result.stdout[:600])
        project = json.loads(result.stdout)
        assert project["version"] == 1 and project["success"] == (status == 0), project
        count += 1
        return project

    def write(filename, text):
        path = directory / filename
        path.write_bytes(text.encode("utf-8"))
        return path

    def check_seed(path, status):
        result = subprocess.run([compiler, "--check", "--json", path], capture_output=True, text=True, timeout=20)
        assert result.returncode == status, (path, result.returncode, result.stderr)

    def failure(path, code, name, range_text=None):
        document = invoke(path, status=1)
        assert set(document) == {"version", "success", "diagnostics", "hints"} and document["hints"] == [], document
        diagnostic, = document["diagnostics"]
        assert (diagnostic["code"], diagnostic["name"], diagnostic["path"]) == (code, name, str(path.resolve())), diagnostic
        source = path.read_text(encoding="utf-8")
        span_text = range_text or name
        start = source.rindex(span_text)
        prefix = source[:start]
        assert (diagnostic["start"], diagnostic["end"]) == (
            len(prefix.encode("utf-8")), len((prefix + span_text).encode("utf-8")),
        ), diagnostic
        assert (diagnostic["line"], diagnostic["column"]) == (prefix.count("\n") + 1, len(prefix.rsplit("\n", 1)[-1]) + 1), diagnostic
        check_seed(path, 1)

    entry = root / "compiler/binder.xts"
    standard = root / "stdlib/std.xts"
    check_seed(entry, 0)
    own = invoke(entry)
    paths, edges = verify_graph(own)
    own_sources = {(root / "compiler" / f"{name}.xts").resolve()
                   for name in ("binder", "loader", "standard", "parser", "lexer", "buffer", "host", "platform",
                                "type_ids", "conditions", "target", "module_files", "manifest", "packages", "package_schema")}
    assert paths[0] == entry.resolve() and set(paths) == own_sources | {standard.resolve()}, paths
    assert own == invoke(entry, cwd=directory, std=standard)
    verify_bindings(own)

    write("labels.xts", 'export const Open = "open";')
    route = write("route.xts", '''import * as labels from "./labels";
fn action(key: string): i32 {
  switch (key) { case labels.Open: { return 1; } default: { return 0; } }
}''')
    project = invoke(route)
    verify_bindings(project)
    nodes = project["modules"][0]["nodes"]
    label, = [node["label"] for node in nodes if node["kind"] == "switch_case" and node["label"] is not None]
    binding, = [b for b in project["bindings"] if b["module"] == 0 and b["node"] == label]
    assert binding["kind"] == "constant" and binding["target"] == 1 and nodes[label]["name"] == "Open"

    lib = write("lib.xts", '''export type Data = { value: u8; };
type Hidden = { value: u8; };
export fn pick(value: u8): u8 { return value; }
fn pick(value: boolean): u8 { return 0; }
export fn pick(value: u32): u8 { return 1; }
fn hidden(): void {}
export declare fn nativeRead(value: Ptr<Data>): u8 from "native_read";
''')
    positive = write("good.xts", '''import { Data, pick, nativeRead } from "./lib";
import * as api from "./lib.xts";
export type Wrapper = { entry: Data; };
export interface Base { value: u8; }
export interface Extra { marker: u8; }
export interface Child extends Base, Extra { extra: u8; }
type Forward = { item: Later; };
type Later = { item: u8; };
fn calls(input: Data): Data {
  const numbers: Array<u8, 2> = [1, 2];
  let a = pick(numbers[0]);
  let b = api.pick(numbers[1]);
  return { value: (a + b) as u8 };
}
fn shadowed(api: u8): string { return api.toString(); }
fn scopes(): void {
  {
    const api = (api).pick(0 as u8);
    api.toString();
    { const api = 2; api.toString(); }
    api.toString();
  }
  for (let api: u8 = 0; api < 2; api++) { api.toString(); }
  if (true) let api: u8 = 0;
  api.pick(0 as u8);
}
''')
    check_seed(positive, 0)
    project = invoke(positive)
    paths, _ = verify_graph(project)
    verify_bindings(project)
    assert paths == [positive.resolve(), lib.resolve()]
    nodes, target_nodes = (module["nodes"] for module in project["modules"])
    assert sum(nodes[binding["node"]]["kind"] == "call" for binding in project["bindings"] if binding["module"] == 0) == 4
    for binding in project["bindings"]:
        if binding["module"] != 0 or binding["kind"] != "function":
            continue
        decls = [target_nodes[index] for index in binding["declarations"]]
        if decls[0]["name"] == "pick":
            assert len(decls) == 2 and all(decl["exported"] for decl in decls), binding
        else:
            assert len(decls) == 1 and decls[0]["name"] == "nativeRead" and decls[0]["body"] is None
    assert any(binding["module"] == binding["target"] == 0 and nodes[binding["node"]].get("name") == "Later"
               for binding in project["bindings"])

    write("counter.xts", '''export class Counter {
  value: number = seed();
  constructor(value: number) { this.value = normalize(value); }
  tick(): number { return normalize(this.value); }
}
fn seed(): number { return 3; }
fn normalize(n: number): number { return n; }
''')
    main = write("use-counter.xts", '''import { Counter } from "./counter";
fn make(): Counter { return new Counter(initial()); }
fn initial(): number { return 1; }
''')
    classes = invoke(main)
    verify_bindings(classes)
    for module, expected_calls in enumerate([["initial"], ["normalize", "normalize", "seed"]]):
        found = [
            classes["modules"][binding["target"]]["nodes"][binding["declarations"][0]]["name"]
            for binding in classes["bindings"] if binding["module"] == module and binding["kind"] == "function"
        ]
        assert sorted(found) == expected_calls, found
    type_uses = [binding for binding in classes["bindings"] if binding["module"] == 0 and binding["kind"] == "type" and binding["target"] == 1]
    assert len(type_uses) == 3  # import, annotation and new expression
    shadow = write("shadow-constructor.xts", '''import { Counter } from "./counter";
fn make(Counter: number): void { new Counter(1); }
''')
    failure(shadow, "shadowed_constructor", "Counter")

    shadowed_type = write("shadowed-type.xts", '''type Item = { value: u8; };
fn local(): void { const Item = 1; Item(); }
fn parameter(Item: u8): void { Item(); }
''')
    project = invoke(shadowed_type)
    verify_bindings(project)
    assert project["bindings"] == [], project

    write("bridge.xts", 'import { Data, pick } from "./lib";')
    cases = [
        ('import { hidden } from "./lib";', "not_exported", "hidden", None),
        ('import { Hidden } from "./lib";', "not_exported", "Hidden", None),
        ('import { missing } from "./lib";', "not_exported", "missing", None),
        ('import { Data } from "./bridge";', "not_exported", "Data", None),
        ('import { pick } from "./bridge";', "not_exported", "pick", None),
        ('import { pick, pick } from "./lib";', "duplicate_import", "pick", None),
        ('import { pick } from "./lib"; import * as pick from "./lib";', "duplicate_import", "pick", None),
        ('fn clash() {} import * as clash from "./lib";', "import_conflict", "clash", None),
        ('type Data = { a: u8; }; import { Data } from "./lib";', "import_conflict", "Data", None),
        ('import * as api from "./lib"; fn f() { api.hidden(); }', "namespace_member_not_exported", "hidden", None),
        ('import * as api from "./lib"; fn f() { api.Data(); }', "type_not_callable", "Data", None),
        ('import { Data } from "./lib"; fn f() { Data(); }', "type_not_callable", "Data", None),
        ('import * as api from "./bridge"; fn f() { api.pick(); }', "namespace_member_not_exported", "pick", None),
        ("type Item = { a: u8; }; type Item = { b: u8; };", "duplicate_type", "Item", None),
        ("fn Item() {} type Item = { a: u8; };", "declaration_conflict", "Item", None),
        ("type Ptr = { value: u8; };", "builtin_type_conflict", "Ptr", None),
        ("fn f(value: u8): u8 { return value; } fn f(other: u8): u32 { return 0; }", "duplicate_overload", "f", "f"),
        ("fn f(): Missing {}", "unknown_type", "Missing", None),
        ('import { pick } from "./lib"; fn f(value: pick) {}', "unknown_type", "pick", None),
        ("fn f(value: Box<u8>) {}", "unknown_generic_type", "Box", None),
        ("fn f(value: void | null) {}", "invalid_nullable_type", "void", "void | null"),
        ("fn f(value?: Ptr<u8>) {}", "invalid_nullable_type", "Ptr", "Ptr<u8>"),
        ("fn f(value: Slice<u8> | null) {}", "invalid_nullable_type", "Slice", "Slice<u8> | null"),
        ("fn f(value: MutSlice<u8> | null) {}", "invalid_nullable_type", "MutSlice", "MutSlice<u8> | null"),
        ("fn f(value: Array<u8, 2> | null) {}", "invalid_nullable_type", "Array", "Array<u8, 2> | null"),
        ("fn f(value: Ptr) {}", "invalid_type_arguments", "Ptr", None),
        ("fn f(value: Ptr<Slice<u8>>) {}", "invalid_type_arguments", "Ptr", "Ptr<Slice<u8>>"),
        ("fn f(value: ReadonlyPtr<Slice<u8>>) {}", "invalid_type_arguments", "ReadonlyPtr", "ReadonlyPtr<Slice<u8>>"),
        ("fn f(value: Ptr<4>) {}", "invalid_type_arguments", "Ptr", "Ptr<4>"),
        ("fn f(value: Slice<Ptr<u8>>) {}", "invalid_type_arguments", "Slice", "Slice<Ptr<u8>>"),
        ("fn f() { const x: Array<u8, 0> = []; }", "invalid_type_arguments", "Array", "Array<u8, 0>"),
        ("fn f() { let x: Array<Slice<u8>, 2>; }", "invalid_type_arguments", "Array", "Array<Slice<u8>, 2>"),
    ]
    for source, code, name, span in cases:
        failure(write("bad.xts", "// 中文\n" + source), code, name, span)

    nullable = write("nullable.xts", """import { Data } from "./lib";
fn read(x: Data): i32 { return 0; }
fn read(x?: Data): i32 { return 1; }
fn call(x: Data | null): i32 { return read(x); }
""")
    project = invoke(nullable)
    verify_bindings(project)
    assert len([entry for entry in project["bindings"]
                if entry["module"] == 0 and entry["kind"] == "type" and entry["target"] == 1
                and project["modules"][0]["nodes"][entry["node"]]["kind"] == "type"]) == 3
    failure(write("duplicate.xts", "fn f(x?: i32) {} fn f(x: i32 | null) {}"),
            "duplicate_overload", "f", "f")
    failure(write("unknown.xts", "fn f(x?: MissingType) {}"),
            "unknown_type", "MissingType", "MissingType")

    write("boxes.xts", """export class Box<i32> { signed: i32 = -1; }
class Box<boolean> { private: boolean = true; }
export class Box<string> { name: string = ""; }
fn local(x: Box<boolean>): Box<boolean> { return x; }
""")
    choices = invoke(write("choose.xts", """import { Box } from "./boxes";
fn first(a: Box<i32>): Box<string> { return new Box<string>(); }
fn first(a: Box<string>): Box<i32> { return new Box<i32>(); }
"""))
    verify_bindings(choices)
    for binding in choices["bindings"]:
        if binding["kind"] != "type" or binding["target"] != 1:
            continue
        nodes = choices["modules"][binding["module"]]["nodes"]
        use = nodes[binding["node"]]
        owners = choices["modules"][1]["nodes"]
        declared = [owners[owners[idx]["typeArguments"][0]]["name"] for idx in binding["declarations"]]
        if use["kind"] == "type":
            assert declared == [nodes[use["arguments"][0]]["name"]], (binding, declared, use)
        else:
            assert declared == ["i32", "string"], declared
    # A named import exposes only the exported concrete declarations.
    failure(write("hidden-box.xts", 'import { Box } from "./boxes"; fn f(): Box<boolean> {}'),
            "invalid_type_arguments", "Box", "Box<boolean>")
    for definitions in ("class Box<string> {} class Box<string> {}", "class Box {} class Box<i32> {}",
                        "class Box<i32> {} type Box = {};"):
        failure(write("duplicate-box.xts", definitions), "duplicate_type", "Box", None)

    package = directory / "test-stdlib"
    package.mkdir()
    standard = write("test-stdlib/std.xts", "")
    write("test-stdlib/util.xts", "export fn marker() {}")
    write("test-stdlib/collect.xts", """export class Map<K,V> {
  key(value: K): K { return value; }
  read(value?: V): V | null { let local: V | null = value; return local; }
  spelling(K: string): string { return K; }
}
import { marker } from "./util";
export fn after() { marker(); }
""")
    (directory / "collection-alias.xts").symlink_to(package / "collect.xts")
    write("map-shadow.xts", "export class Map<boolean, boolean> {} fn make(): Map<boolean, boolean> {}")
    write("map-bridge.xts", """import { Map } from "./collection-alias";
export fn fromBridge(): Map<string, i32> { return new Map<string, i32>(); }""")
    source = write("use-map.xts", """import { Map } from "collect";
import { fromBridge } from "./map-bridge";
import {} from "./map-shadow";
fn f(): Map<u32, string> { return new Map<u32, string>(); }""")
    project = invoke(source, std=standard)
    verify_graph(project)
    verify_bindings(project)
    lib = project["modules"][1]
    declarations = [node for node in lib["nodes"] if node["kind"] == "class_declaration"]
    def arguments(decl):
        return tuple(lib["nodes"][n]["concrete"] for n in decl["typeArguments"])
    assert set(map(arguments, declarations)) == {("u32", "string"), ("string", "i32")}
    for decl in declarations:
        key, value = arguments(decl)
        methods = [lib["nodes"][idx] for idx in decl["methods"]]
        assert lib["nodes"][methods[0]["returnType"]]["concrete"] == key
        result = lib["nodes"][methods[1]["returnType"]]
        assert result["kind"] == "nullable_type" and lib["nodes"][result["child"]]["concrete"] == value
        assert lib["nodes"][methods[2]["parameters"][0]]["name"] == "K"
    unused = invoke(write("unused-map.xts", 'import { Map } from "collect";'), std=standard)
    verify_graph(unused)
    verify_bindings(unused)
    assert [node["kind"] for node in unused["modules"][1]["nodes"] if node.get("name") == "Map"] == ["class_template"]
    for args in ("", "<boolean, i32>", "<number, string>", "<string, string | null>", "<i32>", "<void, i32>"):
        bad = invoke(write("bad-map.xts", f'import {{ Map }} from "collect"; fn use(x: Map{args}) {{}}'),
                     std=standard, status=1)
        assert bad["diagnostics"][0]["code"] == "invalid_type_arguments", bad
    fake = write("user-map-template.xts", "export class Map<K,V> {}")
    assert invoke(fake, status=1)["diagnostics"][0]["code"] == "invalid_type_arguments"

    template = package / "collect.xts"
    template.write_text("""export class Map<K,V> {
  normalize(x: Map<K, number>): Map<K, number> { return x; }
}
export fn factory(): Map<string, i32> { return new Map<string, i32>(); }""")
    catalog = invoke(template, std=standard)
    verify_graph(catalog)
    verify_bindings(catalog)
    lib = catalog["modules"][0]
    assert set(arguments(n) for n in lib["nodes"] if n["kind"] == "class_declaration") == {
        ("string", "i32"), ("string", "number")}
    template.write_text("export class Map<K,V> {}\nexport class Map<K,V> {}")
    duplicate = invoke(template, std=standard, status=1)["diagnostics"][0]
    assert duplicate["line"] == 2 and duplicate["message"] == "duplicate Map template declaration", duplicate

    # Both templates materialize only requested concrete types, including
    # references introduced by the bodies of other requested templates.
    template.write_text("""export class Set<K> {
  fromMap(value: Map<K, boolean>): Map<K, boolean> { return value; }
}
import { marker } from "./util";
export class Map<K, V> {
  fromSet(value: Set<K>): Set<K> { return value; }
}
export fn after() { marker(); }
""")
    write("set-bridge.xts", """import { Set } from "./collection-alias";
export fn fromBridge(): Set<usize> { return new Set<usize>(); }""")
    source = write("use-collect.xts", """import { Map, Set } from "collect";
import { fromBridge } from "./set-bridge";
fn fromMap(): Map<string, i32> { return new Map<string, i32>(); }
fn fromSet(): Set<u32> { return new Set<u32>(); }
""")
    project = invoke(source, std=standard)
    verify_graph(project)
    verify_bindings(project)
    lib = project["modules"][1]
    declarations = [node for node in lib["nodes"] if node["kind"] == "class_declaration"]
    assert {(node["name"], arguments(node)) for node in declarations} == {
        ("Map", ("string", "i32")),
        ("Map", ("string", "boolean")),
        ("Map", ("u32", "boolean")),
        ("Map", ("usize", "boolean")),
        ("Set", ("string",)),
        ("Set", ("u32",)),
        ("Set", ("usize",)),
    }
    unused = invoke(write("unused-set.xts", 'import { Set } from "collect";'), std=standard)
    verify_graph(unused)
    verify_bindings(unused)
    assert {node["name"] for node in unused["modules"][1]["nodes"] if node["kind"] == "class_template"} == {"Map", "Set"}
    for args in ("", "<boolean>", "<number>", "<void>", "<string, i32>", "<u8 | null>"):
        bad = invoke(write("bad-set.xts", f'import {{ Set }} from "collect"; fn use(x: Set{args}) {{}}'),
                     std=standard, status=1)
        assert bad["diagnostics"][0]["code"] == "invalid_type_arguments", bad
    ordinary = invoke(write("local-set.xts", """import { Map } from "collect";
class Set<u32> {}
fn make(): Set<u32> { return new Set<u32>(); }
"""), std=standard)
    verify_bindings(ordinary)
    assert [n["kind"] for n in ordinary["modules"][1]["nodes"] if n.get("name") == "Set"] == ["class_template"]
    fake = write("user-set-template.xts", "export class Set<K> {}")
    failure(fake, "invalid_type_arguments", "K", "K")
    template.write_text("export class Set<K> {}\nexport class Set<K> {}")
    duplicate = invoke(template, std=standard, status=1)["diagnostics"][0]
    assert duplicate["line"] == 2 and duplicate["message"] == "duplicate Set template declaration", duplicate

    many = 160
    names = [f"T{index}" for index in range(many)]
    write("many.xts", "\n".join(f"export type {name} = {{ value: u8; }};" for name in names))
    imports = ", ".join(names)
    declarations = "\n".join(f"type Use{index} = {{ value: {name}; }};" for index, name in enumerate(names))
    bulk = write("bulk.xts", f'import {{ {imports} }} from "./many";\n{declarations}')
    check_seed(bulk, 0)
    project = invoke(bulk)
    verify_bindings(project)
    assert len(project["bindings"]) == many * 2

    nested = 40
    blocks = "{ const api = 0; " * nested + "api.toString();" + "}" * nested
    expression = " + ".join("0" for _ in range(4096))
    stress = write("stress.xts", f'''import * as api from "./lib";
fn f(): u8 {{ {blocks} const value = {expression}; return api.pick(0 as u8); }}''')
    project = invoke(stress)
    verify_bindings(project)
    assert sum(binding["kind"] == "function" for binding in project["bindings"]) == 1

    circular = write("circular.xts", 'import {} from "./circular";')
    assert invoke(circular, status=1)["diagnostics"][0]["code"] == "module_cycle"
    return count, len(own["modules"]), len(edges), len(own["bindings"])


def main():
    for compiler, binder, root, sanitize in frontend_tools("binder", __doc__):
        count, modules, edges, bindings = verify(binder, compiler, binder.parent, root)
        print(f"{compiler.parent.name}: Verified {count} binder cases, self-project has {modules} modules, "
              f"{edges} edges and {bindings} bindings, sanitizers={sanitize}")


if __name__ == "__main__":
    main()
