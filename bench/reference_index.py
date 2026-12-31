"""Build a reverse call index from a frozen XTS compiler's own check results."""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import shutil
import statistics
import struct
import subprocess
import tempfile

from dense_collections import EXE, FLAGS, HERE, SAN_FLAGS, WINDOWS
from ownership import digest, measured


# Candidate coordinates, not a replacement parser. Require every actual
# definition to be represented, including its column, before measuring.
DECL = re.compile(rb"^(?:(?:export|async|declare|nogc|unsafe) )*fn [a-zA-Z_]")
LAYOUTS = ("map", "dense", "heads")
DOMAINS = ("declaration", "line", "byte")
LINK = ["-lm"] + (["-lws2_32", "-lbcrypt", "-lwinpthread"] if WINDOWS else [])


def corpus(bundle, stage):
    report = json.loads((bundle / "report.json").read_bytes())
    frozen = report["artifacts"][stage]
    compiler = bundle / stage / ("xtsc" + EXE)
    check = bundle / stage / "check.json"
    for path in (compiler, check):
        if digest(path) != frozen[path.name]:
            raise ValueError(f"bundle mismatch: {path.name}")
    for name, sha in report["sourceFiles"].items():
        if name.startswith(("src/runtime/", "stdlib/")) and digest(bundle / "sources" / name) != sha:
            raise ValueError(f"runtime or library mismatch: {name}")
    doc = json.loads(check.read_bytes())
    if doc["version"] != 1 or not doc["success"] or doc["diagnostics"] or not doc["calls"]:
        raise ValueError("need a successful self-host check with calls")
    calls = doc["calls"]
    paths = sorted({c["path"] for c in calls} | {c["targetPath"] for c in calls})
    declarations = {}
    lines = offset = 0
    for path in paths:
        prefix = "<sources>/"
        if not path.startswith(prefix):
            raise ValueError(f"non-canonical source: {path}")
        name = path[len(prefix):]
        src = bundle / "sources" / name
        if digest(src) != report["sourceFiles"][name]:
            raise ValueError(f"source mismatch: {name}")
        data = src.read_bytes()
        local = 0
        for line, text in enumerate(data.split(b"\n"), 1):
            if DECL.match(text):
                declarations[(path, line, 1)] = (len(declarations), lines, offset + local)
            lines += 1
            local += len(text) + 1
        offset += len(data)
    targets = [(c["targetPath"], c["targetLine"], c["targetColumn"]) for c in calls]
    if not set(targets) <= declarations.keys():
        raise ValueError("unmapped call target; inspect declaration coordinates")
    # Independent oracle: group call ordinals by complete target location.
    groups = {d: [] for d in declarations}
    for i, target in enumerate(targets, 1):
        groups[target].append(i)
    links = [0] * len(calls)
    heads = []
    for members in groups.values():
        heads.append(members[-1] if members else 0)
        for previous, current in zip(members, members[1:]):
            links[current - 1] = previous
    workloads = {}
    for j, (name, limit) in enumerate(zip(DOMAINS, (len(declarations), lines, offset))):
        keys = [v[j] for v in declarations.values()]
        assert len(set(keys)) == len(keys) and max(keys) < limit <= 1 << 22
        workload = [limit] + [declarations[t][j] for t in targets] + keys
        workloads[name] = struct.pack(f"<{len(workload)}I", *workload)
    meta = dict(stage=stage, compilerSha256=frozen[compiler.name], checkSha256=frozen["check.json"],
                sourceTreeSha256=report["sourceTreeSha256"], runtimeSha256=report["runtimeSha256"],
                files=len(paths), calls=len(links), declarations=len(heads), referenced=len(set(targets)))
    return compiler, meta, workloads, links, heads


# All three programs use identical XTS loops and output every list link in
# verification mode. One-based call IDs reserve zero for the end of a list.
PROGRAM = """import { bytes, fs, os, println, time } from "std";
@IMPORTS@

fn word(data: bytes.Buffer, i: usize): u32 {
  const p = i * 4;
  return (bytes.at(data, p)! as u32) | ((bytes.at(data, p + 1)! as u32) << 8)
    | ((bytes.at(data, p + 2)! as u32) << 16) | ((bytes.at(data, p + 3)! as u32) << 24);
}

fn indexCalls(input: bytes.Buffer, verify: boolean): i32 {
  let calls: Array<u32, @CALLS@>;
  let declarations: Array<u32, @DECLS@>;
  let links: Array<u32, @CALLS@>;
  const limit = word(input, 0) as usize;
  if (limit == 0 || limit > 4194304) { return 1; }
  for (let i: usize = 0; i < calls.length; i++) { calls[i] = word(input, i + 1); }
  for (let i: usize = 0; i < declarations.length; i++) {
    declarations[i] = word(input, calls.length + 1 + i);
  }
  unsafe(() => {
    @BEGIN@
    const start = time.monotonicNanos();
    @CREATE@
    for (let i: usize = 0; i < calls.length; i++) {
      const key = calls[i];
      @READ@
      links[i] = head;
      const id = (i + 1) as u32;
      @WRITE@
    }
    const built = time.monotonicNanos();
    let hits: usize = 0;
    for (let pass: usize = 0; pass < @PASSES@; pass++) {
      for (let i: usize = 0; i < calls.length; i++) {
        const key = calls[i];
        @READ@
        hits = hits + (head as usize);
      }
    }
    const queried = time.monotonicNanos();
    let total: usize = 0;
    for (let pass: usize = 0; pass < @PASSES@; pass++) {
      for (let i: usize = 0; i < declarations.length; i++) {
        const key = declarations[i];
        @READ@
        let node = head;
        while (node != 0) {
          total = total + (node as usize);
          node = links[(node as usize) - 1];
        }
      }
    }
    const scanned = time.monotonicNanos();
    @END@
    if (verify) {
      for (let i: usize = 0; i < links.length; i++) { println(links[i]); }
      for (let i: usize = 0; i < declarations.length; i++) {
        const key = declarations[i];
        @READ@
        println(head);
      }
    }
    @RELEASE@
    println(hits);
    println(total);
    println(built - start);
    println(queried - built);
    println(scanned - queried);
  });
  return 0;
}

fn main(): i32 {
  const path = os.arg(1);
  if (path == null) { return 2; }
  const data = fs.readBytes(path);
  if (!data.ok) { return 3; }
  if (data.data.length != @LENGTH@) { return 4; }
  const status = indexCalls(data.data, os.argCount() > 2);
  @FINISH@
  return status;
}
"""


def program(layout, meta, passes, track):
    nullable = """let head: u32 = 0;
      const found = @GET@;
      if (found != null) { head = found; }"""
    if layout == "map":
        imports = 'import { Map } from "collect";'
        create = "const table = new Map<u32, u32>();"
        read = nullable.replace("@GET@", "table.get(key)")
        write, release = "table.set(key, id);", ""
    elif layout == "dense":
        imports = 'import * as dense from "./dense_map.xts";'
        create = "const table = dense.create(limit); if (table.error != 0) { return 5; }"
        read = nullable.replace("@GET@", "dense.get(table, key)")
        write = "if (!dense.set(table, key, id)) { return 6; }"
        release = "dense.release(table);"
    elif layout == "heads":
        # This workload can reserve zero, unlike a general map.
        imports = """declare fn calloc(n: usize, width: usize): Ptr<u8>;
declare fn free(block: Ptr<u8>): void;"""
        create = "const table = calloc(limit, 4) as Ptr<u32>; if (ptrIsNull(table)) { return 5; }"
        read = """if ((key as usize) >= limit) { return 6; }
        const head = ptrRead(ptrOffset(table, key as usize));"""
        write = "ptrWrite(ptrOffset(table, key as usize), id);"
        release = "free(table as Ptr<u8>);"
    else:
        raise ValueError(layout)
    if track:
        imports += "\ndeclare fn benchBegin(): void;\ndeclare fn benchEnd(): void;\ndeclare fn benchFinish(): void;"
    fields = dict(IMPORTS=imports, CREATE=create, READ=read, WRITE=write, RELEASE=release,
                  CALLS=meta["calls"], DECLS=meta["declarations"], PASSES=passes,
                  LENGTH=(1 + meta["calls"] + meta["declarations"]) * 4,
                  BEGIN="benchBegin();" if track else "", END="benchEnd();" if track else "",
                  FINISH="unsafe(() => { benchFinish(); });" if track else "")
    text = PROGRAM
    for field, value in fields.items():
        text = text.replace(f"@{field}@", str(value))
    return text


FAILURE = """import * as dense from "./dense_map.xts";
declare fn benchBegin(): void;
declare fn benchEnd(): void;
declare fn benchFinish(): void;

fn main(): i32 {
  unsafe(() => {
    benchBegin();
    if (dense.create(0).error != 1 || dense.create(4194305).error != 1) { return 1; }
    const failed = dense.create(65);
    if (failed.error != 2 || failed.limit != 0) { return 2; }
    if (!ptrIsNull(failed.bits) || !ptrIsNull(failed.values)) { return 3; }
    if (dense.set(failed, 0, 1) || dense.remove(failed, 0) || dense.get(failed, 0) != null) { return 4; }
    dense.release(failed);
    benchEnd();
    benchFinish();
  });
  return 0;
}
"""


def instrument(text):
    return (text.replace("declare fn calloc(n: usize, width: usize): Ptr<u8>;",
                         'declare fn calloc(n: usize, width: usize): Ptr<u8> from "benchCalloc";')
            .replace("declare fn free(block: Ptr<u8>): void;",
                     'declare fn free(block: Ptr<u8>): void from "benchFree";'))


def build(compiler, root, cc, name, source, sanitize, track=False, fail=False):
    proto = (HERE / "dense_map.xts").read_text(encoding="utf8")
    if track:
        proto, source = instrument(proto), instrument(source)
        if "benchCalloc" not in proto or "benchFree" not in proto:
            raise ValueError("allocator hooks did not bind")
    (root / "dense_map.xts").write_bytes(proto.encode())
    src, c, binary = root / (name + ".xts"), root / (name + ".c"), root / (name + EXE)
    src.write_bytes(source.encode())
    subprocess.run([compiler, src, "--release", "--no-cache", "--emit=c", "-o", c],
                   cwd=root, check=True, timeout=60)
    runtime = compiler.parents[1] / "sources/src"
    extra = ["-include", HERE / "reference_alloc.h"] if track else []
    if fail:
        extra.append("-DFAIL_INDEX=1")
    subprocess.run([cc, *(SAN_FLAGS if sanitize else FLAGS), *extra, "-I", runtime, "-I", runtime / "runtime",
                    c, *LINK, "-o", binary], cwd=root, check=True, timeout=90)
    return binary


def checked(command, root):
    run = subprocess.run(command, cwd=root, capture_output=True, timeout=60)
    if run.returncode or run.stderr:
        raise ValueError((command, run.returncode, run.stderr[:400]))
    return list(map(int, run.stdout.split()))


def contracts(compiler, root, cc, sanitize):
    test = (HERE / "dense_map_test.xts").read_text(encoding="utf8")
    binary = build(compiler, root, cc, "contract", test, sanitize)
    assert checked([binary], root) == []
    failed = build(compiler, root, cc, "failure", FAILURE, sanitize, track=True, fail=True)
    assert checked([failed], root) == [0, 0, 1]


def storage(layout, domain, members, counts):
    live, peak, allocations = counts
    if layout == "map":
        capacity = 8
        while members > capacity * 3 // 4:
            capacity *= 2
        expected = (12 * capacity, (18 if capacity > 8 else 12) * capacity, capacity.bit_length() - 3)
    else:
        size = 4 * domain + (8 * ((domain + 63) // 64) if layout == "dense" else 0)
        expected = (size, size, 1)
    if tuple(counts) != expected:
        raise ValueError((layout, counts, expected))
    return dict(liveBytes=live, peakBytes=peak, allocations=allocations)


def compare(root, compiler, cc, meta, inputs, links, heads, rounds, passes, sanitize):
    # Each call queries its target's latest reference. Walk each linked list
    # separately so all references, including nonadjacent duplicates, contribute.
    hit_sum = 0
    for head in heads:
        node = head
        while node:
            hit_sum += head
            node = links[node - 1]
    sums = [hit_sum * passes, len(links) * (len(links) + 1) // 2 * passes]
    binaries = {}
    tracked = {}
    for layout in LAYOUTS:
        binaries[layout] = build(compiler, root, cc, layout, program(layout, meta, passes, False), sanitize)
        tracked[layout] = build(compiler, root, cc, layout + "_bytes",
                                program(layout, meta, passes, True), sanitize, track=True)

    cases = {}
    for name, data in inputs.items():
        path = root / (name + ".bin")
        path.write_bytes(data)
        domain = struct.unpack_from("<I", data)[0]
        results = {}
        for layout in LAYOUTS:
            # Check every predecessor and every head, not just a commutative sum.
            for binary, counted in ((binaries[layout], False), (tracked[layout], True)):
                output = checked([binary, path, "verify"], root)
                if counted:
                    counts = storage(layout, domain, meta["referenced"], output[:3])
                    output = output[3:]
                if output[:-3] != links + heads + sums:
                    raise ValueError((name, layout, "incorrect reverse index"))
            results[layout] = dict(storage=counts, samples=[])
        for r in range(-1, rounds):
            shift = (r // 2) % len(LAYOUTS)
            order = LAYOUTS[shift:] + LAYOUTS[:shift]
            for layout in reversed(order) if r % 2 else order:
                usage, stdout, stderr = measured([binaries[layout], path], root)
                output = list(map(int, stdout.split()))
                if stderr or output[:-3] != sums or min(output[-3:]) <= 0:
                    raise ValueError((name, layout, output, stderr[:400]))
                if r < 0:
                    continue
                build_ns, lookup_ns, walk_ns = output[-3:]
                sample = dict(buildUs=build_ns / 1000, lookupNs=lookup_ns / (passes * len(links)),
                              walkUs=walk_ns / (passes * 1000))
                if WINDOWS:
                    sample["peakWorkingSetMiB"] = usage["peakWorkingSetMiB"]
                else:
                    sample["rssMiB"] = usage["peakRssMiB"] * (1024 if platform.system() == "Linux" else 1)
                results[layout]["samples"].append({k: round(v, 6) for k, v in sample.items()})
        for entry in results.values():
            samples = entry["samples"]
            entry["median"] = {k: round(statistics.median(s[k] for s in samples), 6) for k in samples[0]}
        cases[name] = dict(domain=domain, inputSha256=digest(path), results=results)
        print(name, domain, "verified", flush=True)
    return dict(passes=passes, rounds=rounds, cases=cases)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--stage", choices=("stage2", "stage3"), default="stage2")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--sanitize", action="store_true")
    parser.add_argument("--rounds", type=int, default=12)
    parser.add_argument("--passes", type=int, default=128, help="lookup and index walks per timed sample")
    args = parser.parse_args()
    if args.passes < 1:
        parser.error("passes must be positive")
    if not __debug__ or struct.calcsize("P") != 8 or args.rounds < 1 or args.rounds % 6:
        parser.error("requires assertions, a 64-bit host and rounds in multiples of six")
    bundle = args.bundle.resolve(strict=True)
    bundled = bundle / "toolchain/bin/clang.exe"
    default = str(bundled) if WINDOWS and bundled.is_file() else "clang"
    cc = shutil.which(os.environ.get("XTSC_CC", default))
    if not cc:
        parser.error("set XTSC_CC to Clang")
    if WINDOWS:
        os.environ["PATH"] = str(Path(cc).parent) + os.pathsep + os.environ["PATH"]
    compiler, meta, inputs, links, heads = corpus(bundle, args.stage)
    files = ("reference_index.py", "dense_map.xts", "dense_map_test.xts", "reference_alloc.h",
             "dense_collections.py", "ownership.py")
    result = dict(host=platform.system(), arch=platform.machine(), corpus=meta,
                  cc=subprocess.check_output([cc, "--version"], text=True).splitlines()[0],
                  flags=SAN_FLAGS if args.sanitize else FLAGS, sanitized=args.sanitize,
                  files={n: digest(HERE / n) for n in files})
    with tempfile.TemporaryDirectory(prefix="xts-refs-") as temp:
        root = Path(temp).resolve()
        contracts(compiler, root, cc, args.sanitize)
        result.update(compare(root, compiler, cc, meta, inputs, links, heads,
                              1 if args.sanitize else args.rounds, 2 if args.sanitize else args.passes, args.sanitize))
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
