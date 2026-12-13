#!/usr/bin/env python3
"""Build the XTS loader and verify its own project, path resolution and cycle diagnostics."""
import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

from bootstrap import ROOT, run
from verify_parser import build_tool, verify_module_ast


def verify_graph(graph):
    modules = graph["modules"]
    paths = [Path(module["path"]) for module in modules]
    assert graph["root"] == 0 and len(set(paths)) == len(paths), paths
    assert paths == [path.resolve() for path in paths], paths
    assert graph["diagnostics"] == [], graph["diagnostics"]

    imports = {}
    for index, (module, path) in enumerate(zip(modules, paths)):
        verify_module_ast(module, path.read_bytes())
        nodes = module["nodes"]
        for item in nodes[module["root"]]["items"]:
            if nodes[item]["kind"] == "import":
                name = nodes[nodes[item]["path"]]["value"]
                if name == "std" and nodes[item]["bindings"]:
                    for binding in nodes[item]["bindings"]:
                        imports[index, binding] = name
                else:
                    imports[index, item] = name

    resolved = {}
    for edge in graph["edges"]:
        importer, item, target = (edge[field] for field in ("importer", "node", "target"))
        if (importer, item) not in imports:
            assert modules[importer]["nodes"][item]["kind"] == "member", edge
            imports[importer, item] = "std"
        assert (importer, item) not in resolved, edge
        assert type(target) is int and 0 <= target < len(paths), edge
        resolved[importer, item] = (paths[importer], imports[importer, item], paths[target])
    assert resolved.keys() == imports.keys(), "missing dependency for an import or grouped binding"
    return paths, list(resolved.values())


def verify(loader, directory):
    count = 0

    def invoke(entry, *, status=0, cwd=ROOT, std=None):
        nonlocal count
        flags = ["--std", std] if std is not None else []
        result = subprocess.run([loader, *flags, entry], cwd=cwd, capture_output=True, text=True, timeout=15)
        assert result.returncode == status, (entry, result.returncode, result.stderr, result.stdout[:500])
        assert not result.stderr, result.stderr
        document = json.loads(result.stdout)
        assert document["version"] == 1 and document["success"] == (status == 0), document
        count += 1
        return document

    def failure(entry, code, *, status=1, **options):
        document = invoke(entry, status=status, **options)
        assert "modules" not in document and "edges" not in document, document
        diagnostic, = document["diagnostics"]
        assert diagnostic["code"] == code, diagnostic
        return diagnostic

    def write(name, data):
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data, encoding="utf-8")
        return path

    def check_site(diagnostic, path, specifier):
        # These fixtures place the closing import on the last line.
        text = path.read_text(encoding="utf-8")
        literal = '"' + specifier + '"'
        start = text.rindex(literal)
        end = start + len(literal)
        assert diagnostic["path"] == str(path.resolve()), diagnostic
        assert diagnostic["start"] == len(text[:start].encode("utf-8")), diagnostic
        assert diagnostic["end"] == len(text[:end].encode("utf-8")), diagnostic
        assert diagnostic["line"] == text[:start].count("\n") + 1, diagnostic
        assert diagnostic["column"] == start - text.rfind("\n", 0, start), diagnostic

    std_source = ROOT / "stdlib/std.xts"
    own_entry = ROOT / "compiler/loader.xts"
    own = invoke(Path("compiler/loader.xts"))
    paths, edges = verify_graph(own)
    own_modules = {(ROOT / "compiler" / f"{name}.xts").resolve()
                   for name in ("loader", "standard", "parser", "lexer", "buffer", "host", "platform")}
    assert paths[0] == own_entry.resolve() and set(paths) == own_modules | {std_source.resolve()}, paths
    assert own == invoke(own_entry, cwd=directory, std=std_source)
    for importer, specifier, target in edges:
        expected = std_source if specifier == "std" else importer.parent / specifier
        if not expected.suffix:
            file = expected.with_suffix(".xts")
            expected = file if file.is_file() else expected / "index.xts"
        assert target == expected.resolve(), (importer, specifier, target)

    entry = write("app.xts", '''import { left } from "./nested/left";
fn main() {}
import * as right from "./right";
import {} from "./shared-alias.xts";
import {} from "./nested/../shared.xts";
import {} from "./choice";
''')
    left = write("nested/left.xts", 'import {} from "../shared";')
    shared = write("shared.xts", "export type Shared = { value: u8; };")
    right = write("right/index.xts", 'import {} from "../shared.xts";')
    (directory / "right.xts").mkdir()
    choice = write("choice.xts", "fn selected() {}")
    write("choice/index.xts", "unreachable and invalid")
    leaf_alias = directory / "shared-alias.xts"
    leaf_alias.symlink_to(shared)
    paths, edges = verify_graph(invoke("app", cwd=directory))
    assert paths == [path.resolve() for path in (entry, left, shared, right, choice)], paths
    assert [target for _, _, target in edges] == [
        left.resolve(), shared.resolve(), right.resolve(), shared.resolve(), shared.resolve(), shared.resolve(), choice.resolve(),
    ], edges
    assert verify_graph(invoke(directory / "right"))[0] == [right.resolve(), shared.resolve()]

    std_app = write("std-app.xts", 'import * as std from "std"; import {} from "./标准库.xts";')
    custom_std = write("标准库.xts", 'import {} from "./shared.xts";')
    paths, edges = verify_graph(invoke(std_app, cwd=directory, std=custom_std.name))
    assert paths == [path.resolve() for path in (std_app, custom_std, shared)], paths
    assert [target for _, _, target in edges] == [custom_std.resolve(), shared.resolve(), custom_std.resolve()]

    collect_app = write("collect-app.xts", 'import {} from "std"; import { value } from "collect"; fn main(): i32 { return value(); }')
    collect_std = write("collect-stdlib/std.xts", "")
    collect_module = write("collect-stdlib/collect.xts", "export fn value(): i32 { return 7; }")
    paths, edges = verify_graph(invoke(collect_app, cwd=directory, std=collect_std))
    assert paths == [path.resolve() for path in (collect_app, collect_std, collect_module)], paths
    assert [target for _, _, target in edges] == [collect_std.resolve(), collect_module.resolve()]
    retired = write("retired-package.xts", 'import {} from "collections";')
    check_site(failure(retired, "unknown_package"), retired, "collections")
    missing_collect = write("empty-stdlib/std.xts", "")
    diagnostic = failure(collect_app, "unresolved_import", std=missing_collect)
    check_site(diagnostic, collect_app, "collect")
    (directory / "collect-stdlib/collect.xts").rename(directory / "collect-stdlib/collections.xts")
    check_site(failure(collect_app, "unresolved_import", std=collect_std), collect_app, "collect")

    net_std = write("net-stdlib/std.xts", "")
    net_module = write("net-stdlib/net.xts", "export fn ready(): boolean { return true; }")
    net_app = write("net-app.xts", 'import {} from "./net-stdlib/net.xts";\nimport * as tcp from "net";')
    paths, edges = verify_graph(invoke(net_app, cwd=directory, std=net_std))
    assert paths == [net_app.resolve(), net_module.resolve()], paths
    assert [target for _, _, target in edges] == [net_module.resolve(), net_module.resolve()], edges
    check_site(failure(net_app, "unresolved_import", std=missing_collect), net_app, "net")

    # An ordinary project must not read the standard-library body when its size
    # already rules out the root-copy fallback. A root-owned process cannot make
    # an unreadable-file probe meaningful, so this observation is POSIX-user only.
    if os.geteuid() != 0:
        ordinary = write("ordinary.xts", "fn main() {}\n")
        blocked_std = write("blocked-std.xts", std_source.read_text(encoding="utf-8"))
        os.chmod(blocked_std, 0)
        try:
            paths, edges = verify_graph(invoke(ordinary, cwd=directory, std=blocked_std))
        finally:
            os.chmod(blocked_std, 0o600)
        assert paths == [ordinary.resolve()] and edges == [], (paths, edges)

    fail = write("cycle/self.xts", '// 中文\nimport {} from "./self";\nimport {} from "./would-fail";')
    diagnostic = failure(fail, "module_cycle")
    check_site(diagnostic, fail, "./self")
    assert diagnostic["cycle"] == [str(fail.resolve())] * 2, diagnostic

    before = write("cycle/start.xts", 'import {} from "./a";')
    a = write("cycle/a.xts", 'import {} from "./b";')
    b = write("cycle/b.xts", 'import {} from "./c";')
    c = write("cycle/c.xts", '// closing edge\nimport {} from "./a-alias.xts";')
    (c.parent / "a-alias.xts").symlink_to(a)
    diagnostic = failure(before, "module_cycle")
    check_site(diagnostic, c, "./a-alias.xts")
    assert diagnostic["cycle"] == [str(path.resolve()) for path in (a, b, c, a)], diagnostic

    bad = write("bad.xts", '// 中文\nimport {} from "./missing";')
    diagnostic = failure(bad, "unresolved_import")
    assert diagnostic["specifier"] == "./missing", diagnostic
    check_site(diagnostic, bad, "./missing")
    bad = write("bad.xts", 'import * as pkg from "some-package";')
    check_site(failure(bad, "unknown_package"), bad, "some-package")
    bad = write("bad.xts", 'import {} from "std";')
    check_site(failure(bad, "unresolved_import", std=directory / "missing-std.xts"), bad, "std")
    write("legacy.ts", "fn main() {}")
    bad = write("bad.xts", 'import {} from "./legacy.ts";')
    check_site(failure(bad, "unresolved_import"), bad, "./legacy.ts")
    failure(directory / "legacy.ts", "input_path", status=2)
    os.mkfifo(directory / "stream.xts")
    bad = write("bad.xts", 'import {} from "./stream.xts";')
    check_site(failure(bad, "unresolved_import"), bad, "./stream.xts")
    bad = write("bad.xts", r'import {} from "./shared.xts\0extra";')
    diagnostic = failure(bad, "unresolved_import")
    assert diagnostic["specifier"] == "./shared.xts\x00extra", diagnostic

    broken = write("broken.xts", '// 中文\nfn broken() { return 1 }')
    leaf = write("leaf.xts", 'import {} from "./broken";')
    diagnostic = failure(leaf, "parse_error")
    assert diagnostic["path"] == str(broken.resolve()), diagnostic
    assert diagnostic["start"] == broken.read_bytes().index(b"}") and diagnostic["line"] == 2, diagnostic
    broken.write_text("#", encoding="utf-8")
    diagnostic = failure(leaf, "lex_error")
    assert diagnostic["path"] == str(broken.resolve()) and diagnostic["start"] == 0, diagnostic
    broken.write_bytes(b"\xff")
    diagnostic = failure(leaf, "source_read")
    assert diagnostic["targetPath"] == str(broken.resolve()), diagnostic
    check_site(diagnostic, leaf, "./broken")

    # Force each arena and the path table to grow while traversing active ancestors.
    depth = 256
    for index in range(depth - 1):
        write(f"deep/m{index}.xts", f'import {{}} from "./m{index + 1}";')
    last = write(f"deep/m{depth - 1}.xts", "fn last() {}")
    first = directory / "deep/m0.xts"
    paths, edges = verify_graph(invoke(first))
    assert len(paths) == depth and len(edges) == depth - 1 and paths[-1] == last.resolve()
    last.write_text('import {} from "./m64";', encoding="utf-8")
    diagnostic = failure(first, "module_cycle")
    assert diagnostic["cycle"] == [str(path) for path in [*paths[64:], paths[64]]], diagnostic
    check_site(diagnostic, last, "./m64")
    return count, len(own["modules"]), len(own["edges"])


def verify_file_reads(compiler, directory):
    """Observe whether the loader opens and reads the standard library body."""
    generated = directory / "loader.c"
    traced = directory / "loader-traced"
    wrapper = directory / "trace.c"
    trace = directory / "trace.txt"
    run([str(compiler), str(ROOT / "compiler/loader.xts"), "--emit=c", "--no-cache", "-o", str(generated)])
    wrapper.write_text(r'''
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static const char *target_path;
static const char *trace_path;
static FILE *target_stream;
static unsigned long long opens;
static unsigned long long bytes;
static FILE *(*real_fopen)(const char *, const char *);
static size_t (*real_fread)(void *, size_t, size_t, FILE *);

static void resolve(void) {
  if (real_fopen == NULL) { real_fopen = (FILE *(*)(const char *, const char *))dlsym(RTLD_NEXT, "fopen"); }
  if (real_fread == NULL) { real_fread = (size_t (*)(void *, size_t, size_t, FILE *))dlsym(RTLD_NEXT, "fread"); }
}

__attribute__((constructor)) static void initialize(void) {
  target_path = getenv("XTS_TRACE_STD");
  trace_path = getenv("XTS_TRACE_OUT");
}

FILE *fopen(const char *path, const char *mode) {
  resolve();
  FILE *stream = real_fopen(path, mode);
  if (stream != NULL && target_path != NULL && strcmp(path, target_path) == 0) {
    opens++;
    target_stream = stream;
  }
  return stream;
}

size_t fread(void *data, size_t size, size_t count, FILE *stream) {
  resolve();
  size_t result = real_fread(data, size, count, stream);
  if (stream != NULL && stream == target_stream) { bytes += result; }
  return result;
}

__attribute__((destructor)) static void report(void) {
  resolve();
  if (trace_path != NULL && real_fopen != NULL) {
    FILE *output = real_fopen(trace_path, "w");
    if (output != NULL) {
      fprintf(output, "%llu %llu\n", opens, bytes);
      fclose(output);
    }
  }
}
''', encoding="utf-8")
    run([
        os.environ.get("XTSC_CC", "clang"), "-std=c11", "-O2", "-fno-fast-math", "-ffp-contract=off",
        "-I", str(ROOT / "src"), str(generated), str(wrapper), "-lm", "-o", str(traced),
    ])

    standard = (ROOT / "stdlib/std.xts").resolve()
    plain = write_source(directory / "plain.xts", "fn main(): void {}\n")
    importing = write_source(directory / "importing.xts", 'import * as std from "std"; fn main(): void {}\n')
    missing = write_source(directory / "missing.xts", 'import {} from "./does-not-exist";\n')
    copied = directory / "copied.xts"
    copied.write_bytes(standard.read_bytes())

    def observe(entry, expected_status, name):
        if trace.exists():
            trace.unlink()
        env = os.environ.copy()
        env["XTS_TRACE_STD"] = str(standard)
        env["XTS_TRACE_OUT"] = str(trace)
        result = subprocess.run(
            [str(traced), "--std", str(standard), str(entry)],
            capture_output=True, text=True, timeout=20, env=env,
        )
        assert result.returncode == expected_status, (name, result.returncode, result.stdout[:500], result.stderr)
        assert trace.is_file(), (name, "trace was not written")
        opens, bytes = (int(value) for value in trace.read_text().split())
        return opens, bytes

    plain_reads = observe(plain, 0, "plain")
    assert plain_reads == (0, 0), plain_reads
    imported_reads = observe(importing, 0, "importing")
    assert imported_reads == (1, standard.stat().st_size), imported_reads
    missing_reads = observe(missing, 1, "missing")
    assert missing_reads == (0, 0), missing_reads
    copied_reads = observe(copied, 0, "copied")
    assert copied_reads == (1, standard.stat().st_size), copied_reads


def write_source(path, text):
    path.write_text(text, encoding="utf-8")
    return path


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--compiler", type=Path, default=ROOT / "target/release/xtsc")
    cli.add_argument("--sanitize", action="store_true")
    args = cli.parse_args()
    with tempfile.TemporaryDirectory(prefix="xts-loader-verify-") as temporary:
        directory = Path(temporary)
        loader = directory / "xts-loader"
        build_tool(args.compiler.resolve(), ROOT / "compiler/loader.xts", loader, args.sanitize)
        count, modules, edges = verify(loader, directory)
        if not args.sanitize:
            verify_file_reads(args.compiler.resolve(), directory)
    print(f"Verified {count} loader cases, bootstrap graph has {modules} modules and {edges} edges; sanitizers={args.sanitize}")


if __name__ == "__main__":
    main()
