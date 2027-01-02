#!/usr/bin/env python3
"""Verify expression and module ASTs, diagnostics, and parsing the bootstrap sources."""
import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

from bootstrap import ROOT, run
from self_host import WINDOWS, bundle_compilers


def shape(nodes, index):
    node = nodes[index]
    kind = node["kind"]
    if kind == "identifier":
        return node["name"]
    if kind in ("this", "null"):
        return kind
    if kind == "new":
        return (kind, shape(nodes, node["type"]), [shape(nodes, arg) for arg in node["arguments"]])
    if kind == "number":
        return node["value"]
    if kind in ("boolean", "string"):
        return (kind, node["value"])
    if kind in ("group", "nullable_type"):
        return (kind, shape(nodes, node["child"]))
    if kind == "call":
        return (kind, shape(nodes, node["callee"]), [shape(nodes, arg) for arg in node["arguments"]])
    if kind == "member":
        return (kind, shape(nodes, node["base"]), node["name"])
    if kind == "index":
        return (kind, shape(nodes, node["base"]), shape(nodes, node["index"]))
    if kind == "unary":
        return (kind, node["operator"], shape(nodes, node["operand"]))
    if kind == "non_null":
        return (kind, shape(nodes, node["operand"]))
    if kind == "binary":
        return (node["operator"], shape(nodes, node["left"]), shape(nodes, node["right"]))
    if kind == "conditional":
        return ("?:", *(shape(nodes, node[key]) for key in ("condition", "whenTrue", "whenFalse")))
    if kind == "type":
        name = node["name"]
        if "qualifier" in node:
            name = ("member", shape(nodes, node["qualifier"]), name)
        return (kind, name, [shape(nodes, arg) for arg in node["arguments"]])
    if kind == "cast":
        return (kind, shape(nodes, node["value"]), shape(nodes, node["type"]))
    if kind == "array":
        return (kind, [shape(nodes, item) for item in node["elements"]])
    if kind in ("record", "record_type"):
        return (kind, [(nodes[item]["name"], shape(nodes, nodes[item]["value"])) for item in node["fields"]])
    raise AssertionError(f"unexpected AST node {node}")


def verify_module_ast(ast, source):
    single_refs = {
        "group": "child", "nullable_type": "child", "unary": "operand", "non_null": "operand",
        "binary": "left right", "conditional": "condition whenTrue whenFalse", "call": "callee",
        "member": "base", "index": "base index", "cast": "value type", "field": "value", "new": "type",
        "type_alias": "target", "import": "path", "function_type": "returnType", "arrow": "body", "if": "condition then", "while": "condition body",
        "switch": "selector", "switch_case": "body",
        "for": "body", "unsafe": "body", "assignment": "target value", "inc_dec": "target",
        "expression_statement": "expression", "await": "expression",
    }
    optional_refs = {
        "import": "namespace", "function": "returnType body linkName", "binding": "type initializer",
        "constant": "type initializer", "parameter": "type", "arrow": "returnType",
        "if": "else", "switch_case": "label", "class_declaration": "constructor",
        "for": "initializer condition update", "return": "value",
    }
    list_refs = {
        "call": "arguments", "new": "arguments", "array": "elements", "record": "fields", "module": "items",
        "import": "bindings", "function": "parameters", "arrow": "parameters", "function_type": "parameters",
        "template": "parts", "type": "arguments",
        "type_declaration": "variants", "interface_declaration": "bases variants methods",
        "class_declaration": "fields methods",
        "record_type": "fields", "block": "statements", "switch": "cases",
    }
    leaf_kinds = {"identifier", "class_template", "null", "this", "number", "boolean", "string", "break", "continue"}
    node_kinds = single_refs.keys() | optional_refs.keys() | list_refs.keys() | leaf_kinds
    positions = {}
    offset, line, column = 0, 1, 1
    for char in source.decode("utf-8"):
        positions[offset] = (line, column)
        offset += len(char.encode("utf-8"))
        if char == "\n":
            line, column = line + 1, 1
        else:
            column += 1
    positions[offset] = (line, column)

    nodes = ast["nodes"]
    root = ast["root"]
    assert root == len(nodes) - 1 and nodes[root]["kind"] == "module", ast
    assert nodes[root]["end"] == len(source), nodes[root]
    parents = [0] * len(nodes)
    for index, node in enumerate(nodes):
        kind = node["kind"]
        assert kind in node_kinds, node
        assert node["start"] <= node["end"] and node["end"] in positions, node
        assert positions[node["start"]] == (node["line"], node["column"]), node
        if "nameSpan" in node:
            name = node["nameSpan"]
            assert node["start"] <= name["start"] < name["end"] <= node["end"], node
            assert source[name["start"]:name["end"]].decode("utf-8") == node["name"], node

        references = [node[key] for key in single_refs.get(kind, "").split()]
        if kind == "type" and "qualifier" in node:
            references.append(node["qualifier"])
        if kind == "field" and "initializer" in node:
            references.append(node["initializer"])
        if kind in ("class_declaration", "call"):
            references.extend(node.get("typeArguments", []))
        if kind in ("type_declaration", "function"):
            references.extend(node.get("typeParameters", []))
        references.extend(node[key] for key in optional_refs.get(kind, "").split() if node[key] is not None)
        lists = []
        if kind in list_refs:
            for key in list_refs[kind].split():
                items = node[key]
                assert isinstance(items, list), node
                references.extend(items)
                lists.append(items)
        for child in references:
            assert type(child) is int and 0 <= child < index, (node, child)
            item = nodes[child]
            assert node["start"] <= item["start"] <= item["end"] <= node["end"], (node, item)
            parents[child] += 1
        for items in lists:
            for first, second in zip(items, items[1:]):
                if kind == "module" and nodes[first]["kind"] == nodes[second]["kind"] == "class_declaration":
                    # Separate materializations keep the source span of the one bundled template.
                    args = nodes[first].get("typeArguments", [])
                    if args and "concrete" in nodes[args[0]] and nodes[first]["start"] == nodes[second]["start"]:
                        assert nodes[first]["end"] == nodes[second]["end"]
                        continue
                assert nodes[first]["end"] <= nodes[second]["start"], (node, first, second)
    assert parents == [1] * root + [0], "each non-root node must have exactly one parent"


def verify(parser, source, compiler, source_root=ROOT):
    count = 0

    def read_ast(path, status=0, module=False):
        nonlocal count
        flags = ["--module"] if module else []
        result = subprocess.run([parser, *flags, path], capture_output=True, encoding="utf-8", timeout=10)
        assert result.returncode == status, (path, result.returncode, result.stderr, result.stdout[:500])
        assert not result.stderr, result.stderr
        ast = json.loads(result.stdout)
        assert ast["version"] == 1 and ast["success"] == (status == 0), ast
        count += 1
        return ast

    def parse(text, status=0, module=False):
        source.write_bytes(text.encode("utf-8"))  # AST offsets refer to these exact bytes, including on Windows.
        return read_ast(source, status, module)

    cases = {
        "a || b ? (x) : c ? 0xAB_cd : 0b1_001": (
            "?:", ("||", "a", "b"), ("group", "x"), ("?:", "c", 43981, 9),
        ),
        "(a ? b ? c : d : e) + f": ("+", ("group", ("?:", "a", ("?:", "b", "c", "d"), "e")), "f"),
        "x!!": ("non_null", ("non_null", "x")),
        "!ready!": ("unary", "!", ("non_null", "ready")),
        "get(i)!.x[j]!": ("non_null", ("index", ("member",
            ("non_null", ("call", "get", ["i"])), "x"), "j")),
        "callback!(x)": ("call", ("non_null", "callback"), ["x"]),
        "a! == b || a!!=b || a!!==b": ("||", ("||", ("==", ("non_null", "a"), "b"),
            ("!=", ("non_null", "a"), "b")), ("!==", ("non_null", "a"), "b")),
        "1 + -(x * 3);": ("+", 1, ("unary", "-", ("group", ("*", "x", 3)))),
        "read()": ("call", "read", []),
        "new Point(1, 2).x": ("member", ("new", ("type", "Point", []), [1, 2]), "x"),
        "new Map<i32, i32>().size": ("member", ("new", ("type", "Map", [
            ("type", "i32", []), ("type", "i32", []),
        ]), []), "size"),
        "new collect.Set<string>()": (
            "new", ("type", ("member", "collect", "Set"), [("type", "string", [])]), []),
        "new std.collect.Map<string, i32>()": (
            "new", ("type", ("member", ("member", "std", "collect"), "Map"), [
                ("type", "string", []), ("type", "i32", []),
            ]), []),
        "f()(x)": ("call", ("call", "f", []), ["x"]),
        "ptrRead(ptrOffset(parser.tokens.data, parser.offset))": (
            "call", "ptrRead", [("call", "ptrOffset", [
                ("member", ("member", "parser", "tokens"), "data"), ("member", "parser", "offset"),
            ])],
        ),
        "-a.b(0)[i + 1] * 2": (
            "*", ("unary", "-", ("index", ("call", ("member", "a", "b"), [0]), ("+", "i", 1))), 2,
        ),
        "!a.ready() || x + 2 <= y * 3 && label === 'ready'": (
            "||", ("unary", "!", ("call", ("member", "a", "ready"), [])),
            ("&&", ("<=", ("+", "x", 2), ("*", "y", 3)), ("===", "label", ("string", "ready"))),
        ),
        "true || false || trueValue && falseValue": (
            "||", ("||", ("boolean", True), ("boolean", False)), ("&&", "trueValue", "falseValue"),
        ),
        "a > b != c < d && x !== y == z >= w": (
            "&&", ("!=", (">", "a", "b"), ("<", "c", "d")),
            ("==", ("!==", "x", "y"), (">=", "z", "w")),
        ),
        "a | b ^ c & d": (
            "|", "a", ("^", "b", ("&", "c", "d")),
        ),
        "a | b && c & d": (
            "&&", ("|", "a", "b"), ("&", "c", "d"),
        ),
        "a + b << c + d == e": (
            "==", ("<<", ("+", "a", "b"), ("+", "c", "d")), "e",
        ),
        "a >> b + c > d & mask": (
            "&", (">", (">>", "a", ("+", "b", "c")), "d"), "mask",
        ),
        "~a & b << c": (
            "&", ("unary", "~", "a"), ("<<", "b", "c"),
        ),
        "(1 as u8) << (4 as u8)": (
            "<<", ("group", ("cast", 1, ("type", "u8", []))),
            ("group", ("cast", 4, ("type", "u8", []))),
        ),
        r'''print("中文\n\0\"\\")''': ("call", "print", [("string", '中文\n\0"\\')]),
        "a + b as u32 < c && ptr as Ptr<Ptr<u8>> != other": (
            "&&", ("<", ("cast", ("+", "a", "b"), ("type", "u32", [])), "c"),
            ("!=", ("cast", "ptr", ("type", "Ptr", [("type", "Ptr", [("type", "u8", [])])])), "other"),
        ),
        "{ buffers: [[], [1, 2]], child: { value: 3, }, }": (
            "record", [("buffers", ("array", [("array", []), ("array", [1, 2])])),
                       ("child", ("record", [("value", 3)]))],
        ),
        "{ readonly: 1 }": ("record", [("readonly", 1)]),
        "item({ head, body: payload, tag, })": (
            "call", "item", [("record", [("head", "head"), ("body", "payload"), ("tag", "tag")])],
        ),
    }
    for expression, expected in cases.items():
        ast = parse(expression)
        assert shape(ast["nodes"], ast["root"]) == expected, ast

    ast = parse("{ head, body }")
    nodes = ast["nodes"]
    for index, bounds in zip(nodes[ast["root"]]["fields"], [(2, 6), (8, 12)]):
        field = nodes[index]
        value = nodes[field["value"]]
        assert (field["start"], field["end"]) == (value["start"], value["end"]) == bounds, ast

    prefix = "// 中文\n  "
    text = "p.next()[idx]"
    ast = parse(prefix + text)
    root = ast["nodes"][ast["root"]]
    base = len(prefix.encode("utf-8"))
    assert (root["start"], root["end"], root["line"], root["column"]) == (base, base + len(text), 2, 3)
    member = ast["nodes"][ast["nodes"][root["base"]]["callee"]]
    assert member["nameSpan"] == {"start": base + 2, "end": base + 6, "line": 2, "column": 5}

    # Nested calls insert their own links between successive arguments of the outer call.
    args = ",".join(f"g({index})" for index in range(300))
    ast = parse(f"f({args})")
    assert shape(ast["nodes"], ast["root"]) == ("call", "f", [("call", "g", [i]) for i in range(300)])
    chain_length = 2048
    chain = "x" + ".field" * chain_length
    ast = parse(chain)
    assert ast["root"] == chain_length and len(ast["nodes"]) == chain_length + 1
    assert ast["nodes"][ast["root"]]["end"] == len(chain)
    parse("f(" * 128 + "0" + ")" * 128)

    unterminated = f"f({args}, a[0"
    errors = [
        ("f(1", 3, "expected closing parenthesis"),
        ("f(1,)", 4, "expected an expression"),
        ("a[0", 3, "expected closing bracket"),
        ("a[]", 2, "expected an expression"),
        ("a.()", 2, "expected member name"),
        ("f(this.value)", 2, "this requires a supported instance method"),
        ("new Point", 9, "expected opening parenthesis"),
        ("{ true }", 7, "expected colon"),
        ("{ body? }", 6, "expected colon"),
        (unterminated, len(unterminated), "expected closing bracket"),
        ("f(" * 129 + "0" + ")" * 129, 258, "expression nesting exceeds 128 levels"),
    ]
    for expression, offset, message in errors:
        diagnostic, = parse(expression, status=1)["diagnostics"]
        assert (diagnostic["start"], diagnostic["message"]) == (offset, message), diagnostic

    program = '''// 中文
export fn choose(value: u32, enabled: boolean): string {
  let label: string = "off";
  const low = 'low';
  if (enabled && value >= 2) {
    label = format(value);
  } else if (enabled) label = low;
  return label;
}
fn format(value: u32): string { return "value:" + value; }
fn use() { choose(3, true); return; }
'''
    ast = parse(program, module=True)
    run([compiler, "--check", "--json", source])
    nodes = ast["nodes"]
    root = nodes[ast["root"]]
    assert root["kind"] == "module" and (root["line"], root["column"]) == (2, 1), root
    choose, formatter, use = [nodes[index] for index in root["items"]]
    assert [(fn["kind"], fn["name"], fn["exported"]) for fn in (choose, formatter, use)] == [
        ("function", "choose", True), ("function", "format", False), ("function", "use", False),
    ]
    parameters = [nodes[index] for index in choose["parameters"]]
    assert [(param["name"], nodes[param["type"]]["name"]) for param in parameters] == [
        ("value", "u32"), ("enabled", "boolean"),
    ]
    assert nodes[choose["returnType"]]["name"] == "string" and use["returnType"] is None
    assert choose["nameSpan"]["start"] == program.encode("utf-8").index(b"choose")
    label, low, branch, returned = [nodes[index] for index in nodes[choose["body"]]["statements"]]
    assert (label["kind"], label["name"], label["mutable"], nodes[label["type"]]["name"]) == (
        "binding", "label", True, "string",
    )
    assert low["name"] == "low" and not low["mutable"] and low["type"] is None
    assert shape(nodes, low["initializer"]) == ("string", "low")
    assert shape(nodes, branch["condition"]) == ("&&", "enabled", (">=", "value", 2))
    assignment = nodes[nodes[branch["then"]]["statements"][0]]
    assert assignment["kind"] == "assignment" and shape(nodes, assignment["target"]) == "label"
    assert shape(nodes, assignment["value"]) == ("call", "format", ["value"])
    alternative = nodes[branch["else"]]
    assert alternative["kind"] == "if" and alternative["else"] is None
    assert shape(nodes, nodes[alternative["then"]]["value"]) == "low"
    assert returned["kind"] == "return" and shape(nodes, returned["value"]) == "label"
    call, bare_return = [nodes[index] for index in nodes[use["body"]]["statements"]]
    assert call["kind"] == "expression_statement"
    assert shape(nodes, call["expression"]) == ("call", "choose", [3, ("boolean", True)])
    assert bare_return["kind"] == "return" and bare_return["value"] is None

    program = '''fn choose(ready: boolean, count: u32): u32 {
  if !ready || count < 2 {
    return 0;
  } else if count >= 3 && (ready || count > 4) {
    return 1;
  } else if (count == 2) return 2;
  else return 3;
}
'''
    ast = parse(program, module=True)
    verify_module_ast(ast, program.encode())
    nodes = ast["nodes"]
    choose = nodes[nodes[ast["root"]]["items"][0]]
    first = nodes[nodes[choose["body"]]["statements"][0]]
    second = nodes[first["else"]]
    third = nodes[second["else"]]
    assert shape(nodes, first["condition"]) == ("||", ("unary", "!", "ready"), ("<", "count", 2))
    assert shape(nodes, second["condition"]) == ("&&", (">=", "count", 3),
                                                  ("group", ("||", "ready", (">", "count", 4))))
    assert shape(nodes, third["condition"]) == ("==", "count", 2)
    assert [nodes[branch["then"]]["kind"] for branch in (first, second, third)] == ["block", "block", "return"]
    assert nodes[third["else"]]["kind"] == "return"

    program = '''type Result = { ok: boolean; value: u32; };
fn choose(r: Result): u32 {
  if (r).ok {
    return 1;
  } else if (r.ok) && r.value == 20 {
    return 2;
  } else if (r.ok) (fallback)();
  else if (r.ok) -r.value;
  return 0;
}
fn fallback(): void {}
'''
    ast = parse(program, module=True)
    verify_module_ast(ast, program.encode())
    nodes = ast["nodes"]
    choose = nodes[nodes[ast["root"]]["items"][1]]
    first = nodes[nodes[choose["body"]]["statements"][0]]
    second = nodes[first["else"]]
    third = nodes[second["else"]]
    fourth = nodes[third["else"]]
    assert shape(nodes, first["condition"]) == ("member", ("group", "r"), "ok")
    assert shape(nodes, second["condition"]) == ("&&", ("group", ("member", "r", "ok")),
                                                  ("==", ("member", "r", "value"), 20))
    assert shape(nodes, third["condition"]) == shape(nodes, fourth["condition"]) == ("member", "r", "ok")
    assert shape(nodes, nodes[third["then"]]["expression"]) == ("call", ("group", "fallback"), [])
    assert shape(nodes, nodes[fourth["then"]]["expression"]) == ("unary", "-", ("member", "r", "value"))

    program = '''import * as std from "std";
import { Index, read } from "./helper.xts";
export type Payload = { value: u8; next: Ptr<Ptr<u8>>, };
type State =
  | { kind: "ready"; value: u8 }
  | { kind: "empty" };
declare fn native(value: u8): u8 from "native_symbol";
declare fn unaliased(): void;
fn loops(): void {
  const values: Array<u8, 4> = [1, 2, 3, 4];
  let limit: usize = values.length;
  for (let i: usize = 0; i < limit; i++) {
    while (i > 0) {
      if (i < 2) continue;
      else unsafe(() => { break; });
    }
  }
  for (;;) break;
  for (limit = 2; limit > 0; limit--) continue;
  for (; limit > 0; limit = limit - 1) {}
}
'''
    ast = parse(program, module=True)
    helper = source.with_name("helper.xts")
    helper.write_text("export type Index = { value: usize; }; export fn read(): u8 { return 0; }\n",
                      encoding="utf-8")
    run([compiler, "--check", "--json", source])
    verify_module_ast(ast, program.encode("utf-8"))
    nodes = ast["nodes"]
    std, helper_import, payload, state, native, unaliased, loops = [nodes[i] for i in nodes[ast["root"]]["items"]]
    assert std["kind"] == helper_import["kind"] == "import"
    assert shape(nodes, std["namespace"]) == "std" and std["bindings"] == []
    assert shape(nodes, std["path"]) == ("string", "std")
    assert helper_import["namespace"] is None
    assert [shape(nodes, i) for i in helper_import["bindings"]] == ["Index", "read"]
    assert shape(nodes, helper_import["path"]) == ("string", "./helper.xts")
    assert (payload["name"], payload["exported"], state["name"], state["exported"]) == ("Payload", True, "State", False)
    assert [shape(nodes, i) for i in payload["variants"]] == [
        ("record_type", [("value", ("type", "u8", [])),
                         ("next", ("type", "Ptr", [("type", "Ptr", [("type", "u8", [])])]))]),
    ]
    assert [shape(nodes, i) for i in state["variants"]] == [
        ("record_type", [("kind", ("string", "ready")), ("value", ("type", "u8", []))]),
        ("record_type", [("kind", ("string", "empty"))]),
    ]
    assert native["body"] is None and shape(nodes, native["linkName"]) == ("string", "native_symbol")
    assert unaliased["body"] is unaliased["linkName"] is None
    values, _, classic, empty, assignment, no_initializer = [nodes[i] for i in nodes[loops["body"]]["statements"]]
    assert shape(nodes, values["type"]) == ("type", "Array", [("type", "u8", []), 4])
    assert classic["kind"] == empty["kind"] == assignment["kind"] == no_initializer["kind"] == "for"
    binding = nodes[classic["initializer"]]
    assert binding["kind"] == "binding" and binding["name"] == "i" and binding["mutable"]
    assert shape(nodes, classic["condition"]) == ("<", "i", "limit")
    increment = nodes[classic["update"]]
    assert increment["kind"] == "inc_dec" and increment["delta"] == 1 and shape(nodes, increment["target"]) == "i"
    inner, = [nodes[i] for i in nodes[classic["body"]]["statements"]]
    assert inner["kind"] == "while" and shape(nodes, inner["condition"]) == (">", "i", 0)
    branch, = [nodes[i] for i in nodes[inner["body"]]["statements"]]
    assert nodes[branch["then"]]["kind"] == "continue"
    unsafe = nodes[branch["else"]]
    assert unsafe["kind"] == "unsafe" and [nodes[i]["kind"] for i in nodes[unsafe["body"]]["statements"]] == ["break"]
    assert empty["initializer"] is empty["condition"] is empty["update"] is None
    assert nodes[empty["body"]]["kind"] == "break"
    assert nodes[assignment["initializer"]]["kind"] == "assignment"
    assert nodes[assignment["update"]]["delta"] == -1 and nodes[assignment["body"]]["kind"] == "continue"
    assert no_initializer["initializer"] is None and nodes[no_initializer["update"]]["kind"] == "assignment"

    ast = parse(";; // no declarations", module=True)
    assert ast["nodes"][ast["root"]]["items"] == []

    ast = parse(
        '''interface Base { value: u32; }
interface Other { extra: u32; }
interface Child extends Base, Other { done(): u32; }
''',
        module=True,
    )
    verify_module_ast(
        ast,
        b'interface Base { value: u32; }\ninterface Other { extra: u32; }\n'
        b'interface Child extends Base, Other { done(): u32; }\n',
    )
    nodes = ast["nodes"]
    child, = [nodes[index] for index in nodes[ast["root"]]["items"] if nodes[index]["name"] == "Child"]
    assert child["kind"] == "interface_declaration"
    assert [shape(nodes, base) for base in child["bases"]] == [
        ("type", "Base", []),
        ("type", "Other", []),
    ]
    assert [shape(nodes, variant) for variant in child["variants"]] == [("record_type", [])]
    assert len(child["methods"]) == 1
    method = nodes[child["methods"][0]]
    assert method["kind"] == "function" and method["name"] == "done" and method["receiver"] == 1, method

    ast = parse(
        '''type Pair = { readonly id: u32; readonly readonly: u32; mutable: u32; };
interface Readable {
  readonly id: u32;
  value: u32;
}
type Keyword = { readonly: u8; };
''',
        module=True,
    )
    nodes = ast["nodes"]
    pair, readable, keyword = [nodes[index] for index in nodes[ast["root"]]["items"]]
    pair_fields = [nodes[index] for index in nodes[pair["variants"][0]]["fields"]]
    assert [(field["name"], field["readonly"]) for field in pair_fields] == [
        ("id", True),
        ("readonly", True),
        ("mutable", False),
    ]
    readable_fields = [nodes[index] for index in nodes[readable["variants"][0]]["fields"]]
    assert [(field["name"], field["readonly"]) for field in readable_fields] == [
        ("id", True),
        ("value", False),
    ]
    keyword_field = nodes[nodes[keyword["variants"][0]]["fields"][0]]
    assert (keyword_field["name"], keyword_field["readonly"]) == ("readonly", False)

    long_body = "".join(f"f({index});" for index in range(300))
    ast = parse("fn stress() {" + long_body + "} fn next() {}", module=True)
    nodes = ast["nodes"]
    stress, following = [nodes[index] for index in nodes[ast["root"]]["items"]]
    assert "receiver" not in stress and "receiver" not in following
    statements = [nodes[index] for index in nodes[stress["body"]]["statements"]]
    assert [shape(nodes, stmt["expression"]) for stmt in statements] == [("call", "f", [i]) for i in range(300)]
    assert following["name"] == "next" and nodes[following["body"]]["statements"] == []

    nested = "fn f(){" + "{" * 128 + "return;" + "}" * 129
    module_errors = [
        ("@value class Box { id: u32; }", "@", "decorators are not supported"),
        ("export @value class Box { id: u32; }", "@", "decorators are not supported"),
        ("@value export class Box { id: u32; }", "@", "decorators are not supported"),
        ("@reflect([std.ecs]) class Box {}", "@", "decorators are not supported"),
        ("class Box extends Base {}", "extends", "expected opening brace"),
        ("class Box { constructor(): void {} }", ":", "constructors cannot declare a return type"),
        ("class Box { constructor() {} constructor(x: u32) {} }", "constructor(x", "duplicate class constructor"),
        ("class Box { tick() {} }", "{} }", "expected colon"),
        ("class Box { tick(): void {} } fn f() { return this; }", "this", "this requires a supported instance method"),
        ("let value = 1;", "let", "expected an import, type or 'fn' declaration"),
        ("const value = ;", ";", "expected an expression"),
        ("fn f(){ switch (1) { case 1: { break; } } }", "break", "break and continue require an enclosing loop"),
        ("function main(): void {}", "function", "expected an import, type or 'fn' declaration"),
        ("export declare function f(): i32;", "function", "expected 'fn' after 'declare'"),
        ("fn f(value) {}", ")", "expected colon"),
        ("fn f(value:) {}", ")", "expected type name"),
        ("fn this() {}", "this", "expected binding name"),
        ("fn f() return;", "return", "expected opening brace"),
        ("fn f(){ if true return; }", "return", "expected opening brace"),
        ("fn f(){ if (true) {} else if false return; }", "return", "expected opening brace"),
        ("fn f(){ while true {} }", "true", "expected opening parenthesis"),
        ("fn f(){ switch true {} }", "true", "expected opening parenthesis"),
        ("fn f(){ return 1 }", "}", "expected semicolon"),
        ("fn f(){ while (true); }", ";", "expected an expression"),
        ("fn f(){ break; }", "break", "break and continue require an enclosing loop"),
        ("fn f(){ unsafe(() => { continue; }); }", "continue", "break and continue require an enclosing loop"),
        ("fn f(){ for (;; i++;) break; }", ";)", "expected closing parenthesis"),
        ("fn f(){ unsafe(() { return; }); }", "{ return", "expected '=>' in unsafe block"),
        ("fn f(){", "", "unterminated block"),
        (nested, "return", "statement nesting exceeds 128 levels"),
        ('import "std";', '"std"', "expected '{' or '* as' after import"),
        ('import * std from "std";', "std", "expected 'as' after '*'"),
        ('import { read from "./helper.xts";', "from", "expected closing brace"),
        ('import { read } "./helper.xts";', '"./helper.xts"', "expected 'from' after import bindings"),
        ("import * as tools from missing;", "missing", "expected string literal"),
        ("type Data { item: u8; };", "{", "expected equals sign"),
        ("type Data = { item: u8", "", "expected closing brace"),
        ("type Data = { item: u8 next: u8 };", "next", "expected field separator or closing brace"),
        ('type State = | { kind: "ready" };', ";", "a discriminated union requires at least two variants"),
        ("type Data = { item: Ptr<> };", ">", "generic type arguments cannot be empty"),
        ("type Data = { item: Ptr<u8 };", "}", "expected closing angle bracket"),
        ("type Data = { first: Ptr<Ptr<u8>> second: u8 };", "second", "expected field separator or closing brace"),
        ("type Data = { item: Array<u8, 1.5> };", "1.5", "numeric type arguments must be non-negative integers"),
        ("type Data = { item: Array<u8, 1e999> };", "1e999", "numeric type arguments must be non-negative integers"),
        ("type Data = { readonly value; };", ";", "expected colon"),
        ("type Data = { readonly method(): u32; };", "(", "expected colon"),
        ("fn f(){ const value: u32 = { readonly field: 1 }; }", "field", "expected colon"),
        ("fn f(): " + "Ptr<" * 129 + "u8" + ">" * 129 + " {}", "u8", "type nesting exceeds 128 levels"),
        ("fn f(x?: i32, required: i32) {}", "required", "required parameter cannot follow an optional parameter"),
        ("class C { constructor(x?: i32, required: i32) {} }", "required", "required parameter cannot follow an optional parameter"),
        ("interface I { f(x?: i32, required: i32): void; }", "required", "required parameter cannot follow an optional parameter"),
        ("fn f(null: i32) {}", "null", "expected parameter name"),
        ("fn f() { let null = 0; }", "null", "expected binding name"),
        ("declare type Data = {};", "type", "expected 'fn' after 'declare'"),
    ]
    for text, token, message in module_errors:
        diagnostic, = parse(text, status=1, module=True)["diagnostics"]
        offset = text.index(token) if token else len(text)
        assert (diagnostic["start"], diagnostic["message"]) == (offset, message), diagnostic

    class_program = '''export class Counter {
  readonly seed: number = 1;
  value: number;
  constructor(value: number) { this.value = value; }
  tick(): number { return this.value; }
}
class Empty {}
'''
    ast = parse(class_program, module=True)
    verify_module_ast(ast, class_program.encode("utf-8"))
    nodes = ast["nodes"]
    counter, empty = [nodes[index] for index in nodes[ast["root"]]["items"]]
    assert (counter["kind"], counter["name"], counter["exported"]) == ("class_declaration", "Counter", True)
    seed, value = [nodes[index] for index in counter["fields"]]
    assert (seed["readonly"], shape(nodes, seed["initializer"]), value["name"]) == (True, 1, "value")
    ctor = nodes[counter["constructor"]]
    assert ctor["name"] == "constructor" and ctor["returnType"] is None
    assign, = [nodes[index] for index in nodes[ctor["body"]]["statements"]]
    assert shape(nodes, assign["target"]) == ("member", "this", "value")
    assert [nodes[index]["name"] for index in counter["methods"]] == ["tick"]
    assert empty["constructor"] is None and empty["methods"] == [] and empty["fields"] == []

    concrete = "export class Box<i32, u8> { value: i32 = 0; }"
    ast = parse(concrete, module=True)
    verify_module_ast(ast, concrete.encode("utf-8"))
    nodes = ast["nodes"]
    box, = [nodes[i] for i in nodes[ast["root"]]["items"]]
    assert [shape(nodes, i) for i in box["typeArguments"]] == [("type", "i32", []), ("type", "u8", [])]

    nullable = """type Record = { n: i32 | null; };
interface I { method(x?: string): i32 | null; }
class C { constructor(x?: string) {} method(x?: i32 | null): i32 | null { return null; } }
fn read(x: i32 | null, y?: string, z?: Record | null): Record | null { return null; }
"""
    ast = parse(nullable, module=True)
    verify_module_ast(ast, nullable.encode())

    nodes = ast["nodes"]
    read = nodes[nodes[ast["root"]]["items"][-1]]
    params = [nodes[param] for param in read["parameters"]]
    assert [param.get("optional", False) for param in params] == [False, True, True]
    assert [shape(nodes, param["type"]) for param in params] == [
        ("nullable_type", ("type", name, [])) for name in ("i32", "string", "Record")
    ]
    assert shape(nodes, read["returnType"]) == ("nullable_type", ("type", "Record", []))
    body, = nodes[read["body"]]["statements"]
    assert shape(nodes, nodes[body]["value"]) == "null"

    callback_program = '''fn main(): void {
  const cb: (value: i32) => i32 = value => value + 1;
  const block = (): void => {};
  cb(41);
  block();
}'''
    ast = parse(callback_program, module=True)
    verify_module_ast(ast, callback_program.encode())
    callbacks = [node for node in ast["nodes"] if node["kind"] == "arrow"]
    assert [node["expressionBody"] for node in callbacks] == [True, False], callbacks
    assert ast["nodes"][callbacks[0]["parameters"][0]]["type"] is None, callbacks[0]
    assert sum(node["kind"] == "function_type" for node in ast["nodes"]) == 1, ast
    # Pipes following a cast remain ordinary bitwise operators.
    ast = parse("x as i32 | y")
    assert shape(ast["nodes"], ast["root"])[0] == "|"

    scalar_program = '''export const Open: i32 = 1;
fn f(i: i32) {
  while (i > 0) {
    switch (i) { case Open: { break; } default: { continue; } }
  }
}'''
    ast = parse(scalar_program, module=True)
    verify_module_ast(ast, scalar_program.encode())
    nodes = ast["nodes"]
    key, fn = [nodes[i] for i in nodes[ast["root"]]["items"]]
    assert key["kind"] == "constant" and key["exported"] and key["name"] == "Open"
    assert nodes[key["type"]]["name"] == "i32" and nodes[key["initializer"]]["value"] == 1
    loop = nodes[nodes[fn["body"]]["statements"][0]]
    dispatch = nodes[nodes[loop["body"]]["statements"][0]]
    arms = [nodes[i] for i in dispatch["cases"]]
    assert nodes[arms[0]["label"]]["name"] == key["name"] and arms[1]["label"] is None
    assert [nodes[nodes[arm["body"]]["statements"][0]]["kind"] for arm in arms] == ["break", "continue"]

    switch_program = '''type Result =
  | { kind: "ok"; value: u32; }
  | { kind: "error"; code: u32; };
fn select(result: Result): u32 {
  switch (result.kind) {
    case "ok": {
      return result.value;
    }
    case "error": {
      return 0;
    }
  }
}
'''
    ast = parse(switch_program, module=True)
    verify_module_ast(ast, switch_program.encode("utf-8"))
    nodes = ast["nodes"]
    select = nodes[nodes[ast["root"]]["items"][1]]
    statement, = [nodes[index] for index in nodes[select["body"]]["statements"]]
    assert statement["kind"] == "switch"
    assert shape(nodes, statement["selector"]) == ("member", "result", "kind")
    cases = [nodes[index] for index in statement["cases"]]
    assert [(shape(nodes, case["label"]), nodes[case["body"]]["kind"]) for case in cases] == [
        (("string", "ok"), "block"),
        (("string", "error"), "block"),
    ]
    update = 'fn f(a: boolean) { let n: u32 = 0; n |= a ? 0xA : 0b11; n <<= 2; n = 0; }'
    ast = parse(update, module=True)
    verify_module_ast(ast, update.encode())
    assert [n.get("operator", "=") for n in ast["nodes"] if n["kind"] == "assignment"] == ["|=", "<<=", "="]
    grouped_case = 'fn f(value: boolean) { switch (value) { case (false): {} case ((true)): {} } }'
    ast = parse(grouped_case, module=True)
    verify_module_ast(ast, grouped_case.encode())
    nodes = ast["nodes"]
    function = nodes[nodes[ast["root"]]["items"][0]]
    statement = nodes[nodes[function["body"]]["statements"][0]]
    labels = [shape(nodes, nodes[case]["label"]) for case in statement["cases"]]
    assert labels == [("group", ("boolean", False)), ("group", ("group", ("boolean", True)))], labels

    # Candidate verification can replay pre-async source snapshots.
    if (source_root / "stdlib/os.xts").is_file():
        async_program = '''import * as os from "os";
async fn main(): Promise<i32> {
  await os.sleep(5);
  return 7;
}
'''
        ast = parse(async_program, module=True)
        verify_module_ast(ast, async_program.encode())
        nodes = ast["nodes"]
        function = nodes[nodes[ast["root"]]["items"][1]]
        assert function["asynchronous"] is True
        assert shape(nodes, function["returnType"]) == ("type", "i32", [])
        statement = nodes[nodes[function["body"]]["statements"][0]]
        assert statement["kind"] == "await"
        assert shape(nodes, statement["expression"]) == ("call", ("member", "os", "sleep"), [5])
        for invalid in (
            "async fn main() {}",
            "async fn main(): i32 {}",
            "async fn main(): Promise<i32, u32> {}",
            "declare async fn main(): Promise<void>;",
            "async fn main(): Promise<void>;",
        ):
            parse(invalid, status=1, module=True)
        awaited_result = "async fn task(): Promise<i32> { const n = await child(); return await(next(n)); }"
        if not (source_root / "examples/async-functions.xts").is_file():
            parse(awaited_result, status=1, module=True)
        else:
            ast = parse(awaited_result, module=True)
            verify_module_ast(ast, awaited_result.encode())
            nodes = ast["nodes"]
            function = nodes[nodes[ast["root"]]["items"][0]]
            binding, returned = [nodes[index] for index in nodes[function["body"]]["statements"]]
            assert nodes[binding["initializer"]]["kind"] == "await"
            assert nodes[returned["value"]]["kind"] == "await"

    compiler_dir = source_root / "compiler"
    sources = sorted(compiler_dir.rglob("*.xts"))
    assert compiler_dir / "parser.xts" in sources
    for path in sources:
        ast = read_ast(path, module=True)
        verify_module_ast(ast, path.read_bytes())
        assert ast["nodes"][ast["root"]]["items"], path
    return count, len(sources)


def build_tool(compiler, source, binary, sanitize, root=ROOT):
    host = [root / "src/runtime/windows_host.c"] if WINDOWS else []
    if sanitize:
        from async_tcp_test import LINK_LIBS, sanitizer_flags, toolchain

        generated = binary.with_suffix(".c")
        run([compiler, source, "--emit=c", "--no-cache", "-o", generated])
        cc = toolchain(root.parent) if root != ROOT else os.environ.get("XTSC_CC", "clang")
        run([cc, *sanitizer_flags(), "-g", "-fno-fast-math", "-ffp-contract=off",
             f"-I{root / 'src'}", generated, *host, *LINK_LIBS, "-lm", "-o", binary])
    else:
        links = ["--link", *host] if host else []
        run([compiler, source, "--release", "--no-cache", *links, "-o", binary])


def frontend_tools(name, description):
    cli = argparse.ArgumentParser(description=description)
    inputs = cli.add_mutually_exclusive_group()
    inputs.add_argument("--compiler", type=Path, default=ROOT / "target/release/xtsc")
    inputs.add_argument("--bundle", type=Path, help="test both stages against their frozen sources")
    cli.add_argument("--sanitize", action="store_true")
    args = cli.parse_args()
    root = args.bundle.resolve() / "sources" if args.bundle else ROOT
    compilers = bundle_compilers(root.parent) if args.bundle else [args.compiler.resolve()]
    for compiler in compilers:
        with tempfile.TemporaryDirectory(prefix=f"xts-{name}-verify-") as temporary:
            binary = Path(temporary) / ("xts-" + name + (".exe" if WINDOWS else ""))
            build_tool(compiler, root / "compiler" / (name + ".xts"), binary, args.sanitize, root)
            yield compiler, binary, root, args.sanitize


def main():
    for compiler, parser, root, sanitize in frontend_tools("parser", __doc__):
        count, modules = verify(parser, parser.parent / "input.xts", compiler, root)
        print(f"{compiler.parent.name}: Verified {count} parser cases including {modules} compiler modules, sanitizers={sanitize}")


if __name__ == "__main__":
    main()
