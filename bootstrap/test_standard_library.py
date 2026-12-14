"""Name checks and end-to-end tests for the self-hosted std namespace."""

import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

from self_host import ROOT, bundle_compilers
from verify_check_server import session, single


def declarations(source):
    # Exclude comments, wire spellings, text literals and native link symbols.
    code = re.sub(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\x60(?:\\.|[^\x60\\])*\x60', '', source, flags=re.S)
    for kind, name in re.findall(r'\b(fn|class|type|interface)\s+([\w$]+)', code):
        yield kind, name
    for name in re.findall(r'\b([\w$]+)\??\s*:', code):
        yield 'field or parameter', name
    for name in re.findall(r'^\s{2}([a-zA-Z_$]\w*)\([^\n]*\)\s*:', code, re.M):
        yield 'method', name


class Naming(unittest.TestCase):
    def test_host_api_parity(self):
        # These two modules are replaced at bootstrap. Compare public result
        # fields and every overload, including parameter names used by VS Code.
        def public_api(path):
            text = path.read_text(encoding="utf-8")
            items = re.findall(
                r"^export (?:declare )?fn [^{;]+|^export type [^\n]+(?:\n[ \t]*\|[^\n]+)*",
                text, re.M)
            self.assertEqual(len(items), len(re.findall(r"^export ", text, re.M)))
            return sorted(" ".join(item.split()) for item in items)

        for module in ("fs.xts", "os.xts"):
            with self.subTest(module=module):
                self.assertEqual(public_api(ROOT / "stdlib" / module),
                                 public_api(ROOT / "bootstrap/windows/stdlib" / module))

    def test_standard_sources(self):
        for base in (ROOT / "stdlib", ROOT / "bootstrap/windows/stdlib"):
            for path in sorted(base.glob("*.xts")):
                self.assertRegex(path.stem, r"^[a-z][a-z0-9]*$")
                for kind, name in declarations(path.read_text(encoding="utf-8")):
                    with self.subTest(file=path.name, kind=kind, name=name):
                        first = "[A-Z]" if kind in ("class", "type", "interface") else "[a-z]"
                        self.assertRegex(name, "^" + first + "[a-zA-Z0-9]*$")
                        self.assertNotRegex(name, "[A-Z]{2}", "use Utf8 or Ipv6 for acronyms")


BUNDLE = os.environ.get("XTSC_TEST_BUNDLE")


@unittest.skipUnless(BUNDLE, "set XTSC_TEST_BUNDLE to a self-hosted bundle")
class StandardLibrary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle = Path(BUNDLE).resolve(strict=True)
        cls.compilers = bundle_compilers(cls.bundle)
        cls.has_bytes = (cls.bundle / "sources/stdlib/bytes.xts").is_file()

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="xts std 测试 ")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()
        self.entry = self.work / "main.xts"

    def assert_definition(self, compiler, source, cursor, filename, name):
        offset = len(source[:cursor].encode())
        result = subprocess.run([compiler, "--definition", str(offset), "--json", self.entry],
                                input=source.encode(), capture_output=True, check=True, timeout=30)
        target, = json.loads(result.stdout)["definitions"]
        path = self.bundle / "sources/stdlib" / filename
        self.assertEqual(Path(target["path"]), path)
        self.assertEqual(path.read_bytes()[target["start"]:target["end"]], name.encode())
        return target["start"]

    def test_resolve(self):
        cases = [
            ('fn main(): void { std.println("ok"); }', None),
            ('import * as lib from "std"; fn main(): void { lib.println(lib.json.stringify(1)); }', None),
            ('import { json, net, http, fs, os, path, time, jwt, task, strings, collect, res, println } from "std"; '
             'fn main(): void { const keys = new collect.Set<i32>(); keys.add(3); '
             'const opt: res.Option<i32> = { kind: "some", value: 3 }; println(keys.has(3)); }', None),
            ('import { Ipv4Endpoint, IPv4Endpoint, IPv6Endpoint, IPv6Address, IPv6SocketAddress } from "net"; '
             'fn main(): void { const old: IPv4Endpoint = std.net.ipv4(1, 2, 3, 4, 80); '
             'const current: Ipv4Endpoint = old; std.println(current.port); }', None),
            ('import { net } from "std"; import { Ipv6Endpoint, IPv4Endpoint } from "net"; '
             'async fn dial(a: Ipv6Endpoint, b: IPv4Endpoint): Promise<void> { '
             'const first = await std.net.connectAsync(a); const second = await net.connectAsync(b, 100); } '
             'fn main(): void {}', None),
            ('import * as std from "./local"; fn main(): void { std.local(); }', None),
            ('fn main(): void { const std = 1; std.println(1); }', "invalid_member"),
            ('fn main(): void { std.JSON.parse("{}"); }', "namespace_member_not_exported"),
            ('fn main(): void { std.json.Parse("{}"); }', "namespace_member_not_exported"),
            ('fn main(): void { println(0); }', "unknown_function"),
            ('import { Json } from "std"; fn main(): void {}', "not_exported"),
            ('import { map } from "std"; fn main(): void {}', "not_exported"),
            *[(f'import {{ {name} }} from "std"; fn main(): void {{}}', "not_exported")
              for name in ("Map", "Set", "Result", "Option", "result", "Res", "Collect", "Path", "OS", "Bytes", "Buffer")],
            ('import * as paths from "Path"; fn main(): void {}', "unknown_package"),
            ('fn main(): void { std.Path.join("a", "b"); }', "namespace_member_not_exported"),
            ('import * as paths from "path"; fn main(): void { paths.Join("a", "b"); }', "namespace_member_not_exported"),
            ('import { path } from "std"; fn leaf(path: string): string { return path.basename(path); }', "invalid_member"),
            ('import { path } from "std"; fn leaf(path: string): string { return std.path.basename(path); }', None),
            ('import { res } from "std"; type Result = { value: i32; }; '
             'fn main(): void { const result: res.Result<i32,u8> = std.strings.parseInt("8"); '
             'const local: Result = { value: 9 }; }', None),
            ('import { collect } from "std"; fn main(): void { const Map: i32 = 4; '
             'const m: std.collect.Map<i32,i32> = new collect.Map<i32,i32>(); m.set(2, Map); }', None),
            ('fn main(): void { const res: i32 = 3; const result: std.res.Result<i32,u8> = { ok: true, value: res }; }', None),
            ('import * as lib from "std"; fn main(): void { const m = new lib.collect.Set<string>(); '
             'const x: lib.res.Option<i32> = { kind: "none" }; m.add("foo"); }', None),
            ('import { res } from "std"; fn bad(x: res.result<i32,u8>): void {}', "namespace_member_not_exported"),
            ('fn bad(x: std.result.Result<i32,u8>): void {}', "namespace_member_not_exported"),
            ('fn bad(x: std.res.i32): void {}', "namespace_member_not_exported"),
            ('fn bad(x: std.res.Result<i32>): void {}', "invalid_type_arguments"),
            ('fn main(): void { const map = new std.collect.map<i32,i32>(); }', "namespace_member_not_exported"),
            ('fn main(): void { const map = new std.collect.Map<boolean,i32>(); }', "invalid_type_arguments"),
            ('import { collect } from "std"; fn main(): void { const collect = 1; '
             'const m = new collect.Map<i32,i32>(); }', "unknown_namespace"),
            ('fn main(): void { const std = 1; const s = new std.collect.Set<i32>(); }', "unknown_namespace"),
            ('import * as data from "./local"; fn use(x: data.Exported): i32 { return x.value; }', None),
            ('import * as data from "./local"; fn use(x: data.Private): void {}', "namespace_member_not_exported"),
            ('import { IPV4Endpoint } from "net"; fn main(): void {}', "not_exported"),
            ('import { IPv4Endpoint } from "./local"; fn main(): void {}', "not_exported"),
            ('import { fs } from "std"; import * as fs from "fs"; fn main(): void {}', "duplicate_import"),
            ('import { json } from "std"; fn json(): void {}', "import_conflict"),
            ('import { json } from "std"; fn main(): void { std.println(json.parse("{}").ok); }', None),
        ]
        if self.has_bytes:
            cases.extend([
                ('import { bytes } from "std"; fn read(data: Slice<u8>): std.bytes.Buffer { return bytes.from(data); }', None),
                ('fn bad(b: std.bytes.buffer): void {}', "namespace_member_not_exported"),
                ('fn main(): void { std.bytes.fromUTF8("x"); }', "namespace_member_not_exported"),
                ('import { bytes } from "std"; fn main(): void { const bytes = 0; bytes.fromUtf8("x"); }', "invalid_member"),
                ('import { bytes } from "std"; fn main(): void { const bytes = 0; '
                 'const encoded: std.bytes.EncodeResult = std.bytes.fromUtf8("汉字"); }', None),
            ])
        fs_source = (self.bundle / "sources/stdlib/fs.xts").read_text(encoding="utf-8")
        if "export type DirectoryResult" in fs_source:
            cases.extend([
                ('import { fs, collect } from "std"; fn list(): void { '
                 'const d: fs.DirectoryResult = std.fs.listDirectory(".", 3); '
                 'if (d.ok) { const s: collect.Set<string> = d.names; std.println(s.size); } }', None),
                ('fn f(): void { const d = std.fs.listDirectory("."); std.println(d.names.size); }', "union_narrowing"),
                ('fn f(): void { const d = std.fs.listDirectory("."); if (d.ok) { d.names = d.names; } }', "invalid_assignment"),
                ('import { Map } from "collect"; type R = { ok: true; readonly data: Map<string, i32>; } '
                 '| { ok: false; };', None),
                ('import { Set } from "collect"; type R = { ok: true; data: Set<string>; } '
                 '| { ok: false; };', "invalid_union_declaration"),
                ('import { Set } from "collect"; type R = { ok: true; readonly data: Set<string> | null; } '
                 '| { ok: false; };', "invalid_union_declaration"),
                ('class Box { readonly x: i32 = 0; } type R = { ok: true; readonly data: Box; } '
                 '| { ok: false; };', "invalid_union_declaration"),
                ('declare fn native(): std.fs.DirectoryResult;', "unsupported_class_abi"),
                ('type Box = { list: std.fs.DirectoryResult; }; declare fn native(b: Box): void;', "unsupported_class_abi"),
                ('fn read(p: Ptr<std.fs.DirectoryResult>): void {}', "invalid_class_pointer"),
                ('fn f(): void { let d = std.fs.listDirectory("."); unsafe(() => { const p = addressOf(d); }); }',
                 "invalid_address_target"),
            ])
        if "export fn readBytes(" in fs_source:
            cases.extend([
                ('import { fs, bytes } from "std"; import { writeBytes } from "fs"; '
                 'fn copy(src: string, dst: string): void { const read: fs.BytesReadResult = std.fs.readBytes(src, 32); '
                 'if (read.ok) { const b: bytes.Buffer = read.data; const out: fs.FileWriteResult = writeBytes(dst, b); } }', None),
                ('fn main(): void { const s: string = std.fs.readBytes("a"); }', "type_mismatch"),
                ('fn main(): void { std.fs.ReadBytes("a"); }', "namespace_member_not_exported"),
            ])
        if self.has_bytes and "export fn readText(" in fs_source:
            cases.extend([
                ('import { fs } from "std"; import * as files from "fs"; '
                 'fn copy(src: string, dest: string): void { '
                 'const read: fs.TextReadResult = std.fs.readText(src, 4096); '
                 'if (read.ok) { const out: std.fs.FileWriteResult = files.writeText(dest, read.text); } }', None),
                ('fn main(): void { std.fs.ReadText("a"); }', "namespace_member_not_exported"),
                ('fn main(): void { const text: string = std.fs.readText("a"); }', "type_mismatch"),
            ])
        if "export fn argCount(" in (self.bundle / "sources/stdlib/os.xts").read_text(encoding="utf-8"):
            cases.extend([
                ('import { os, path } from "std"; import * as lib from "std"; '
                 'fn main(): void { const p = path.join(os.cwd(), "配置.json"); '
                 'const a: string | null = lib.os.arg(1); }', None),
                ('import * as proc from "os"; fn main(): void { proc.Env("XTS_TEST"); }', "namespace_member_not_exported"),
                ('import * as proc from "os"; fn main(): void { const v: string = proc.env("XTS_TEST"); }', "type_mismatch"),
                ('import { os } from "std"; fn main(): void { const os = 1; os.env("XTS_TEST"); }', "invalid_member"),
                ('import { os } from "std"; fn main(): void { const os = 1; '
                 'const v: string | null = std.os.env("XTS_TEST"); }', None),
            ])
        (self.work / "local.xts").write_text(
            "export fn local(): void {} export type Exported = { value: i32; }; type Private = { n: i32; };"
        )
        for compiler in self.compilers:
            with session(compiler, self.work) as send:
                for seq, (source, error) in enumerate(cases, 1):
                    with self.subTest(compiler=compiler, source=source):
                        self.entry.write_text(source, encoding="utf-8")
                        expected = single(compiler, self.work, "check", self.entry)
                        self.assertEqual(send("check", self.entry, seq)[0], expected)
                        response = json.loads(expected)
                        self.assertEqual(response["success"], error is None, response.get("diagnostics"))
                        if error:
                            self.assertEqual(response["diagnostics"][0]["code"], error)

    def test_system_namespace_identity(self):
        # Both modules export join. Swapping the aliases must not turn a path
        # operation into the scheduler's await-only os.join primitive.
        source = '''import * as os from "path";
import * as path from "os";
import { join } from "path";
fn main(): void {
  const a = os.join("配置", "a.json");
  const b = join("配置", "b.json");
  const c = std.path.join("配置", "c.json");
  path.sleepMillis(0);
  std.os.sleepMillis(0);
}
'''
        self.entry.write_bytes(source.encode())
        for compiler in self.compilers:
            for name, filename, count in (("join", "path.xts", 3), ("sleepMillis", "os.xts", 2)):
                offsets = [m.start() for m in re.finditer(name + r"\(", source)]
                self.assertEqual(len(offsets), count)
                starts = {self.assert_definition(compiler, source, cursor, filename, name) for cursor in offsets}
                self.assertEqual(len(starts), 1)
        self.assert_compiled_modules(source, 3)

    def test_bytes_namespace_identity(self):
        if not self.has_bytes:
            self.skipTest("bundle predates the bytes module")
        source = '''import { bytes } from "std";
import { Buffer } from "bytes";
import * as binary from "bytes";
fn main(): void {
  const encoded: binary.EncodeResult = bytes.fromUtf8("配置");
  if (!encoded.ok) { return; }
  const first: bytes.Buffer = encoded.value;
  const second: std.bytes.Buffer = first;
  const third: binary.Buffer = second;
  const last: Buffer = third;
  const decoded: bytes.DecodeResult = std.bytes.toUtf8(last);
}
'''
        self.entry.write_bytes(source.encode())
        for compiler in self.compilers:
            offsets = [m.start() for m in re.finditer(r"\bBuffer\b(?= =)", source)]
            self.assertEqual(len(offsets), 4)
            starts = {self.assert_definition(compiler, source, offset, "bytes.xts", "Buffer") for offset in offsets}
            self.assertEqual(len(starts), 1)
            for name in ("EncodeResult", "fromUtf8", "DecodeResult", "toUtf8"):
                self.assert_definition(compiler, source, source.index(name), "bytes.xts", name)
        self.assert_compiled_modules(source, 2)

    def test_qualified_types_and_identity(self):
        # Every form must bind the same declarations, including across a generic call.
        source = """import { collect, res, strings } from "std";
import { Map } from "collect";
import { Result } from "result";
import * as types from "res";
import * as sets from "collect";

fn identity<T>(x: T): T { return x; }
fn read(text: string): Result<i32, u8> { return strings.parseInt(text); }
fn main(): void {
  const result: res.Result<i32, u8> = identity<types.Result<i32, u8>>(read("42"));
  if (!result.ok) { return; }
  const m: Map<string, i32> = new std.collect.Map<string, i32>();
  const alias: collect.Map<string, i32> = m;
  const s: sets.Set<string> = new sets.Set<string>();
  s.add("answer");
  if (s.has("answer")) { alias.set("answer", result.value); }
  const opt: std.res.Option<i32> = { kind: "some", value: 3 };
  std.println(m.get("answer"));
}
"""
        self.entry.write_bytes(source.encode())
        for compiler in self.compilers:
            result = subprocess.run([compiler, "run", self.entry], cwd=self.work, capture_output=True, timeout=60)
            self.assertEqual(result.returncode, 0, (result.stdout[:512], result.stderr[:512]))
            self.assertEqual(result.stdout, b"42\n")
            for reference, filename in (("res.Result", "res.xts"), ("types.Result", "res.xts"),
                                        ("std.res.Option", "res.xts"), ("std.collect.Map", "collect.xts"),
                                        ("collect.Map<string, i32> = m", "collect.xts"), ("sets.Set", "collect.xts")):
                name = reference.split("<")[0].split(".")[-1]
                cursor = source.index(reference) + reference.index(name)
                self.assert_definition(compiler, source, cursor, filename, name)
        # Neither spelling of res should create a second module.
        self.assert_compiled_modules(source, 5)

    def test_legacy_result_directory(self):
        standard = self.work / "std.xts"
        standard.write_text("")
        old = self.work / "result.xts"
        old.write_bytes((self.bundle / "sources/stdlib/res.xts").read_bytes())
        self.entry.write_text('import { res } from "std"; import { Result } from "result"; '
                              'fn same(x: res.Result<i32,u8>): Result<i32,u8> { return x; } fn main(): void {}')
        for compiler in self.compilers:
            result = subprocess.run([compiler, "--std", standard, "--check", "--json", self.entry],
                                    cwd=self.work, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout[:512])
            self.assertTrue(json.loads(result.stdout)["success"])

    def test_qualified_await_and_spawn(self):
        self.entry.write_text("""fn answer(): i32 { return 42; }
async fn main(): Promise<void> {
  const task = std.task.spawn(answer);
  await std.os.sleep(1);
  const value = await task;
  std.println(value);
}
""")
        for compiler in self.compilers:
            result = subprocess.run([compiler, "run", self.entry], cwd=self.work, capture_output=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout[:512])
            self.assertEqual(result.stdout, b"42\n")

    def test_definitions_and_module_identity(self):
        source = ('import { json } from "std"; import { parse } from "json"; '
                  'fn main(): void { std.json.parse("{}"); json.parse("{}"); parse("{}"); }')
        self.entry.write_text(source)
        for compiler in self.compilers:
            for offset in [m.start() for m in re.finditer(r'parse\(', source)]:
                self.assert_definition(compiler, source, offset, "json.xts", "parse")
        # Only the entry and json.xts are needed, despite using all three spellings.
        self.assert_compiled_modules(source, 2)
        self.assert_compiled_modules('fn main(): void { std.json.parse("{}"); }', 2)
        self.assert_compiled_modules('fn main(): void { const std = 1; std.toString(); }', 1)
        self.assert_compiled_modules('fn main(): void { const s = new std.collect.Set<i32>(); s.add(1); }', 2)
        self.assert_compiled_modules('fn main(): void { const x: std.res.Option<i32> = { kind: "none" }; }', 2)

    def assert_compiled_modules(self, source, count):
        self.entry.write_bytes(source.encode())
        result = subprocess.run([self.compilers[0], self.entry, "--incremental", "--verbose", "--no-cache",
                                 "-o", self.work / "sample.exe"], capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, (result.stdout[:512], result.stderr[:512]))
        self.assertIn(f"0 hit, {count} compiled".encode(), result.stderr)


if __name__ == "__main__":
    unittest.main()
