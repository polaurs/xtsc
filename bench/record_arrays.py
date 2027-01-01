"""Compare branch and table lookups, plus parallel arrays and nullable value slots."""
import argparse
import json
from pathlib import Path
import re
import sys
import tempfile

from native_variants import measure_variants

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bootstrap"))
from self_host import bundle_compilers


FIELDS = ("title", "detail", "words", "page", "tab")
ENTRY = "type Entry = { title: string; detail: string; words: string; page: i32; tab: i32; };\n"
SCANS = 40000
UPDATES = 9 * 200000


def search_rows(path):
    """Use a synthetic fixture by default. No application files are modified."""
    if path is None:
        return [(f"Item {i}", f"Details {i*i}", "find " + "x" * (2 * i), i % 10, i % 7) for i in range(41)]
    source = path.read_text(encoding="utf-8")
    table = re.search(r'const entries: Array<Entry> = \[(.*?)\];', source, re.S)
    if table:
        # Field names are XTS identifiers. Decode string literals separately
        # so that punctuation in search terms stays part of the value.
        text = r'("(?:[^"\\]|\\.)*")'
        row = re.compile(r'\s*\{ title: ' + text + ', detail: ' + text + ', words: ' + text
                         + r', page: (\d+), tab: (\d+) \},?\s*')
        rows = []
        for line in table[1].strip().splitlines():
            match = row.fullmatch(line)
            if not match:
                raise ValueError(f"review search entry {len(rows)}")
            rows.append([json.loads(v) for v in match.groups()])
        if not rows:
            raise ValueError("the search table is empty")
        return rows
    body = source.split("fn entry(", 1)[1].split("\n}", 1)[0]
    by_id = {}
    for key, args in re.findall(r"(?:if \(id == (\d+)\) \{ )?return item\((.+)\);", body):
        index = int(key) if key else 19
        values = json.loads("[" + args + "]")
        if index in by_id or len(values) != len(FIELDS):
            raise ValueError((key, args))
        by_id[index] = values
    if sorted(by_id) != list(range(41)):
        raise ValueError("expected 40 explicit IDs and the fallback at 19")
    return [by_id[i] for i in range(41)]


def table_source(rows):
    def record(values):
        return "  { " + ", ".join(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in zip(FIELDS, values)) + " },\n"
    return "const rows: Array<Entry> = [\n" + "".join(map(record, rows)) + "];\n"


def branches(rows):
    fallback = min(19, len(rows) - 1)
    def item(i):
        return "item(" + ", ".join(json.dumps(v, ensure_ascii=False) for v in rows[i]) + ")"
    return '''fn item(title: string, detail: string, words: string, page: i32, tab: i32): Entry {
  return { title, detail, words, page, tab };
}
fn entry(id: i32): Entry {
''' + "".join(f"  if (id == {i}) {{ return {item(i)}; }}\n" for i in range(len(rows)) if i != fallback) + \
        "  return " + item(fallback) + ";\n}\n"


def lookup(rows, table, match=False):
    def units(s):
        return len(s.encode("utf-16-le")) // 2
    expected = sum(units(a) * 17 + units(b) * 11 + units(c) * 7 + d * 3 + e for a, b, c, d, e in rows)
    body = table_source(rows) if table else branches(rows)
    read = "rows[id]" if table else "entry(id as i32)"
    consume = """sum = sum + e.title.length * 17 + e.detail.length * 11 + e.words.length * 7
      + (e.page as usize) * 3 + (e.tab as usize);"""
    if match:
        if len({row[0] for row in rows}) != len(rows):
            raise ValueError("the exact-title control requires distinct titles")
        # Rotate the query after each complete scan. Both implementations
        # perform the same comparisons, including equal-length nonmatches.
        keys = ", ".join(json.dumps(row[0], ensure_ascii=False) for row in rows)
        body += "const titles: Array<string> = [" + keys + "];\n"
        consume = "if (e.title == titles[(i / SIZE) % SIZE]) { sum++; }"
        expected = 1
    return ENTRY + body + '''
fn main(): i32 {
  const offset = time.monotonicNanos() % SIZE;
  let sum: usize = 0;
  const start = time.monotonicNanos();
  for (let i: usize = 0; i < LOOKUPS; i++) {
    const id = (i + offset) % SIZE;
    const e = READ;
    CONSUME
  }
  const elapsed = time.monotonicNanos() - start;
  if (sum != EXPECTED) { return 1; }
  std.println(elapsed);
  return 0;
}
'''.replace("LOOKUPS", str(len(rows) * SCANS)).replace("READ", read).replace(
        "CONSUME", consume).replace("SIZE", str(len(rows))).replace("EXPECTED", str(expected * SCANS))


def slots(kind):
    definitions = '''type Pair = { window: usize; canvas: usize; };
type Window = { id: usize; };
type Canvas = { id: usize; owner: usize; };
type Slot = { win: Window; canvas: Canvas | null; };
'''
    if kind == "parallel":
        declarations = "let windows: Array<usize, 9>; let canvases: Array<usize, 9>;"
        update = '''const old = windows[index];
    if (old != 0 && canvases[index] != 0) { sum = sum + old + canvases[index] + old; }
    windows[index] = id;
    canvases[index] = id + 1;'''
    elif kind in ("pair", "optional"):
        optional = kind == "optional"
        declarations = "let pairs: Array<Pair" + (" | null" if optional else "") + ", 9>;"
        available = "prev != null" if optional else "prev.window != 0 && prev.canvas != 0"
        update = '''const prev = pairs[index];
    if (AVAILABLE) { sum = sum + prev.window + prev.canvas + prev.window; }
    pairs[index] = { window: id, canvas: id + 1 };'''.replace("AVAILABLE", available)
    else:
        declarations = "let slots: Array<Slot | null, 9>;"
        update = '''const prev = slots[index];
    if (prev != null) {
      const c = prev.canvas;
      if (c != null) { sum = sum + prev.win.id + c.id + c.owner; }
    }
    slots[index] = { win: { id: id }, canvas: { id: id + 1, owner: id } };'''
    n = UPDATES - 9
    return definitions + '''
fn main(): i32 {
  DECL
  const offset = time.monotonicNanos() % 9;
  let sum: usize = 0;
  const start = time.monotonicNanos();
  for (let i: usize = 0; i < COUNT; i++) {
    const index = (i + offset) % 9;
    const id = i + 1;
    UPDATE
  }
  const elapsed = time.monotonicNanos() - start;
  if (sum != EXPECTED) { return 1; }
  std.println(elapsed);
  return 0;
}
'''.replace("DECL", declarations).replace("COUNT", str(UPDATES)).replace("UPDATE", update).replace(
        "EXPECTED", str(3 * n * (n + 1) // 2 + n))


def measure(compiler, work, runs, search=None):
    rows = search_rows(search)
    variants = {}
    programs = {"branches": lookup(rows, False), "table": lookup(rows, True),
                "branches-match": lookup(rows, False, True), "table-match": lookup(rows, True, True)}
    programs.update({kind: slots(kind) for kind in ("parallel", "pair", "optional", "slots")})
    for name, text in programs.items():
        path = work / (name + ".xts")
        path.write_bytes(('import { time } from "std";\n' + text).encode())
        variants[name] = path
    return dict(fixture="application" if search else "generated", lookups=len(rows) * SCANS, updates=UPDATES,
                **measure_variants(compiler, work, runs, variants, no_alloc=set(variants)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--search", type=Path, help="optional XMediaBar src/prefs/search.xts")
    parser.add_argument("--runs", type=int, default=32)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    with tempfile.TemporaryDirectory(prefix="xts records ") as tmp:
        stage2 = bundle_compilers(args.bundle.resolve())[0]
        print(json.dumps(measure(stage2, Path(tmp).resolve(), args.runs, args.search), indent=2))
