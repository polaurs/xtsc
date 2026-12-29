#!/usr/bin/env python3
"""Check Set<u8> membership, effects, layout consistency and ordered fallback."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

from async_tcp_test import LINK_LIBS, check_format, sanitizer_flags, toolchain
from self_host import bundle_compilers


IMPORT = 'import { Set } from "collect";\nimport { println } from "std";\n'
ALL_KEYS = IMPORT + """fn main(): i32 {
  const s = new Set<u8>();
  const a = s;
  const independent = new Set<u8>();
  for (let i: usize = 0; i < 256; i++) {
    const k = ((i * 73 + 255) % 256) as u8;
    if (a.has(k) || a.delete(k)) { return 1; }
    a.add(k);
    s.add(k);
    if (!s.has(k) || a.size != i + 1 || independent.has(k)) { return 2; }
  }
  for (let j: usize = 0; j < 256; j++) {
    const key = j as u8;
    if (!s.delete(key) || a.delete(key) || s.has(key) || a.size != 255 - j) { return 3; }
  }
  println(s.size);
  return 0;
}
"""
FACTORY = IMPORT + """export fn make(): Set<u8> {
  const s = new Set<u8>();
  s.add(255);
  s.add(0);
  s.add(64);
  s.add(63);
  return s;
}
"""
USE = IMPORT + """import { make } from "./factory";
fn main(): void {
  const s = make();
  const alias = s;
  alias.delete(0);
  s.add(0);
  alias.add(255);
  println(s.size);
  println(s.has(0));
  // Keep global ordered collections enabled even when the byte set needs no links.
  const other = new Set<u32>();
  other.add(7);
  other.forEach((v) => { println(v); });
  @VISIT@
}
"""
VISIT = 's.forEach((k) => { println(k); });'
BITMAP = b'XTS_DEFINE_SET8(xts_set_u8, uint8_t)'
ORDERED = b'XTS_DEFINE_SET32(xts_set_u8, uint8_t)'


def verify(compiler, bundle, root, sanitize):
    src = root / "probe.xts"
    binary = root / "probe.exe"
    emitted = root / "probe.c"
    runtime = bundle / "sources/src"

    def run(*cmd, status=0):
        p = subprocess.run(cmd, cwd=root, capture_output=True, timeout=90)
        assert p.returncode == status, (cmd, p.returncode, p.stdout[:450], p.stderr[:450])
        return p

    def layout(path, marker, expected, *flags):
        run(compiler, path, "--emit=c", "--no-cache", "-o", emitted, *flags)
        code = emitted.read_bytes()
        assert marker in code and (BITMAP not in code or ORDERED not in code)
        if sanitize:
            run(toolchain(bundle), *sanitizer_flags(), "-I", runtime, "-I", runtime / "runtime",
                emitted, "-lm", *LINK_LIBS, "-o", binary)
            assert run(binary).stdout == expected

    example = bundle / "sources/examples/byte-set.xts"
    check_format(compiler, example, root)
    src.write_text(ALL_KEYS, encoding="utf8")
    for path, expected in [(example, b"5\n"), (src, b"0\n")]:
        layout(path, BITMAP, expected, "--no-alloc")
        assert b'cleanup(xts_release_scoped_collection)' not in emitted.read_bytes()
        sites = json.loads(run(compiler, path, "--explain-alloc", "--json").stdout)["sites"]
        rows = [x for x in sites if x["kind"] in ("collection", "collection-write")]
        assert {r["kind"] for r in rows} == {"collection", "collection-write"}
        assert all(r["allocation"] == "none" for r in rows)
        for flags in ((), ("--no-alloc", "--incremental")):
            result = run(compiler, "run", path, "--release", "--metrics", "--no-cache", *flags)
            assert result.stdout == expected
            memory = json.loads(result.stderr)["memory"]
            assert memory["allocatedBytes"] == memory["objectAllocations"] == 0

    # The factory's source never changes. Changing only the caller's visit
    # must invalidate layout-dependent objects in both directions.
    (root / "factory.xts").write_text(FACTORY, encoding="utf8")
    cache = root / "cache"
    for visit in ("", VISIT, ""):
        src.write_text(USE.replace("@VISIT@", visit), encoding="utf8")
        expected = b"4\ntrue\n7\n" + (b"255\n64\n63\n0\n" if visit else b"")
        layout(src, ORDERED if visit else BITMAP, expected)
        for _ in range(2):
            p = run(compiler, "run", src, "--release", "--incremental", "--cache-dir", cache)
            assert p.stdout == expected
    src.write_text(USE.replace("@VISIT@", "s.forEach((k) => { alias.delete(k); });"), encoding="utf8")
    p = subprocess.run([compiler, "run", src, "--release", "--no-cache"], cwd=root, capture_output=True, timeout=90)
    assert p.returncode != 0 and b"collection modified during forEach" in p.stderr

    # An inline field does not make an escaping Set object allocation-free.
    src.write_text(FACTORY + 'fn main(): void { const s = make(); println(s.size); }\n', encoding="utf8")
    violation = run(compiler, src, "--check", "--no-alloc", "--json", status=1)
    assert json.loads(violation.stdout)["diagnostics"][0]["code"] == "no_alloc_violation"
    print(compiler.parent.name, "byte set, aliases, effects, ordered fallback and cache transitions passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("requires Python assertions")
    bundle = args.bundle.resolve(strict=True)
    for compiler in bundle_compilers(bundle):
        with tempfile.TemporaryDirectory(prefix="xts-byte-set-") as folder:
            verify(compiler, bundle, Path(folder), args.sanitize)


if __name__ == "__main__":
    main()
