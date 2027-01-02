#!/usr/bin/env python3
"""Verify local string replacement, aliases, capacity proofs and overflow cleanup."""
from contextlib import closing
import http.client
import random
import subprocess
import sys

from async_tcp_test import LINK_LIBS, sanitizer_flags, server_stdio, toolchain, traced_server
from native_stage_test import require, verify_stages
from verify_http_router import exchange
from verify_native_borrow import memory, sites

# The same two writes as the application probes, with a read across a module
# boundary. An astral character exercises two UTF-16 units even at the limit.
SIZE = 'export fn size(s: string): usize { return s.length; }\n'
SHORT = '''import { size } from "./helper";
fn main(): i32 {
  let total: usize = 0;
  let reused = "";
  for (let i: i32 = 0; i < 10000; i++) {
    let s = "a";
    s += i;
    let t: string = "a";
    t = (t) + i;
    reused = "a";
    reused += i;
    if (s != t || reused != t) { return 1; }
    total += size(s) + size(t);
  }
  if (total != 97780) { return 2; }
  let edge = "S62";
  edge += "🌲";
  let other = "S62";
  other = other + "🌲";
  if (edge.length != 64 || edge != other) { return 3; }
  return 0;
}
'''.replace("S62", "🌲" * 31)

UPDATES = r'''import { strings } from "std";
fn label(n: i32): string { return "v" + n; }
fn fail(): string { const n: i32 = 0; return (1 / n).toString(); }
fn main(): i32 {
  let s = "a" + 1;
  s = "[" + s + "/" + (s) + "]";
  if (s != "[a1/a1]") { return 1; }
  s += s;
  s = (s);
  s = s.length > 0 ? s.toString() : fail();
  if (s != "[a1/a1][a1/a1]") { return 2; }
  s = strings.substring(s, 1, 3);
  if (s != "a1") { return 3; }
  s = "  " + s + "  ";
  s = strings.trim(s);
  s += true;
  s = `<${s}>${s}`;
  if (s != "<a1true>a1true") { return 4; }
  s = "a\0b";
  s += "\0";
  if (s != "a\0b\0") { return 5; }
  s = "";
  for (let i: i32 = 0; i < 12; i++) {
    if (i == 0) { s = label(i); continue; }
    if (i == 5) { break; }
    if (i % 2 == 0) { s = "(" + s + ")"; }
    else { s += i; }
  }
  if (s != "((v01)3)") { return 6; }
  s = s.length > 0 ? "x" + s : fail();
  if (s != "x((v01)3)") { return 7; }
  switch (s) {
    case "x((v01)3)": { s = label(42); }
    default: { return 8; }
  }
  if (s != "v42") { return 9; }
  let i: i32 = 0;
  for (s = ""; i < 4; s += i) { i++; }
  if (s != "1234") { return 10; }
  let n: i32 = 12;
  s = n.toString();
  s += n + 1;
  if (s != "1213") { return 11; }
  return 0;
}
'''

# Reading the counters inside the loop distinguishes replacement from
# an arena that retains every old result until function exit.
LONG = '''import { prof, strings } from "std";
fn stop(): usize {
  let s = "S64" + "x";
  s = "!" + s + s;
  if (s.length == 131) { return prof.memory().heapUsed; }
  return 0;
}
fn main(): i32 {
  if (stop() != 262 || prof.memory().heapUsed != 0) { return 1; }
  let s = "S64";
  s += "a";
  if (s != "S64a" || prof.memory().heapUsed != 130) { return 2; }
  s = s.length == 65 ? s : "bad" + s;
  s += s.toString();
  if (s != "S64aS64a" || prof.memory().heapUsed != 260) { return 3; }
  s = strings.substring(s, 0, 64);
  if (s != "S64" || prof.memory().heapCapacity != 0) { return 4; }
  for (let i: i32 = 0; i < 1000; i++) {
    if (i % 2 == 0) { s = "S64" + "x"; }
    else { s = "S64" + "y"; }
    if (s.length != 65 || prof.memory().heapUsed != 130) { return 5; }
    if (i % 2 == 0) { continue; }
    if (s != "S64y") { return 6; }
  }
  s = "end";
  if (prof.memory().heapCapacity != 0 || s != "end") { return 7; }
  for (let i: i32 = 0; i < 3; i++) {
    let local = "S64";
    local += "x";
    if (local.length == 65 && i == 1) { break; }
    continue;
  }
  if (prof.memory().heapUsed != 0) { return 8; }
  return 0;
}
'''.replace("S64", "🌲" * 32)

ESCAPES = '''type Pair = { text: string; };
fn returned(): string { let a = "a"; a += 1; return a; }
fn saved(): () => string {
  let b = "b";
  const reader = () => b;
  b += 2;
  return reader;
}
fn keep(text: string): string { return text; }
fn main(): i32 {
  let s = "x";
  s += 1;
  const prior = ((s));
  s = "new-" + s;
  if (prior != "x1" || s != "new-x1") { return 1; }
  let long = "S64";
  long += "!";
  const old = long;
  long = long + "?";
  if (old != "S64!" || long != "S64!?") { return 2; }
  let r = "rec";
  r += 3;
  const record: Pair = { text: r };
  r = "changed";
  if (record.text != "rec3") { return 3; }
  let arg = "arg";
  arg += 4;
  const held = keep(arg);
  arg = "gone";
  if (held != "arg4") { return 4; }
  let ptr = "ptr";
  ptr += 5;
  unsafe(() => {
    const address = addressOf(ptr);
    const copy = ptrRead(address);
    ptr += 6;
    if (copy != "ptr5" || ptrRead(address) != "ptr56") { return 5; }
  });
  if (returned() != "a1" || saved()() != "b2") { return 6; }
  let left = "left";
  left += 7;
  let right = "right";
  right += 8;
  right = true ? left : right;
  left += 9;
  if (right != "left7" || left != "left79") { return 7; }
  return 0;
}
'''.replace("S64", "🌲" * 32)

ASYNC = '''import { os } from "std";
async fn main(): Promise<i32> {
  let text = "wait";
  text += 1;
  await os.sleep(1);
  return text == "wait1" ? 0 : 1;
}
'''

TRAP = '''fn main(): i32 {
  let s = "S64";
  s += "x";
  const i: i32 = 0;
  s += 1 / i;
  return s.length as i32;
}
'''.replace("S64", "x" * 64)

READER = '''#include <stdint.h>
#include <stddef.h>
typedef struct { const uint16_t *data; size_t len; } Text;
static Text saved;
void remember(Text s) { saved = s; }
int32_t check(Text s) {
  return s.len == 4 && s.data[0] == 'x' && s.data[1] == '1' &&
         s.data[2] == 0xd83c && s.data[3] == 0xdf32 &&
         saved.len == 2 && saved.data[0] == 'a' && saved.data[1] == '0';
}
'''
NATIVE = '''declare fn remember(s: string): void;
declare fn check(borrow s: string): i32;
fn main(): i32 {
  let escaped = "a";
  escaped += 0;
  unsafe(() => { remember(escaped); });
  escaped = "changed";
  let short = "x";
  short = short + 1;
  short += "🌲";
  unsafe(() => { return 1 - check(short); });
}
'''

GROUPS = '''fn repeated<T>(n: T): usize {
  let value: string = "val";
  value += n;
  return value.length;
}
fn main(): i32 {
  let s = "a";
  (s) += 1;
  (s) = "-" + ((s));
  if (s != "-a1") { return 1; }
  let other: string;
  other = "a" + 2;
  if (other != "a2") { return 2; }
  if (repeated(32) != 5 || repeated(true) != 7) { return 3; }
  return 0;
}
'''


def overflow_edges():
    # Replace in place, overlap the last input, grow beyond the default
    # arena page, then shrink. The reused block must never keep stale bytes.
    lines = ['import { prof } from "std";', 'fn main(): i32 {', '  let s = "";']
    expected = ""
    allocated = 0
    for index, length in enumerate((65, 79, 67, 0, 1024, 1025, 1100, 4096, 0, 68, 64, 65, 3), 1):
        if length:
            unit = chr(96 + index)
            expected = unit * length
            lines.append(f'  s = "{expected[:-1]}" + "{unit}";')
        else:
            expected = ":" + expected + expected
            lines.append('  s = ":" + s + s;')
        used = 2 * len(expected) if len(expected) > 64 else 0
        allocated += used
        capacity = max(2048, used) if used else 0
        lines.append(f'  if (s != "{expected}" || prof.memory().heapUsed != {used} || '
                     f'prof.memory().heapCapacity != {capacity}) {{ return {index}; }}')
    lines.extend(["  return 0;", "}", ""])
    return "\n".join(lines), allocated


def mixed_updates():
    # Compute every intermediate value independently. Keep the generated
    # strings ASCII here so Python indices are also UTF-16 offsets.
    rng = random.Random(119)
    lines = ['import { strings } from "std";', 'fn main(): i32 {', '  let s = "";']
    value = ""
    for step in range(1, 129):
        op = rng.randrange(6)
        if op == 0 or len(value) > 256:
            prefix = "v" * rng.choice([1, 32, 63, 64, 65, 127])
            statement = f's = "{prefix}" + {step};'
            value = prefix + str(step)
        elif op == 1:
            statement = f's += {step};'
            value += str(step)
        elif op == 2:
            statement = 's = "(" + s + ":" + s + ")";'
            value = f"({value}:{value})"
        elif op == 3:
            end = rng.randrange(len(value) + 1)
            statement = f's = strings.substring(s, 0, {end});'
            value = value[:end]
        elif op == 4:
            statement = 's = s.length % 2 == 0 ? s : "<" + s;'
            if len(value) % 2:
                value = "<" + value
        else:
            statement = 's += s.toString();'
            value *= 2
        lines.extend(["  " + statement, f'  if (s != "{value}") {{ return {step}; }}'])
    return "\n".join([*lines, "  return 0;", "}", ""])


def sanitized_binary(t, source, *link):
    runtime = t.sources / "src"
    libs = ("-lm", "-lpthread") if sys.platform == "linux" else LINK_LIBS
    binary = t.work / "checked.exe"
    t.native(toolchain(t.sources.parent), *sanitizer_flags(), "-I", runtime, "-I", runtime / "runtime",
             source, *link, *libs, "-o", binary)
    return binary


def request_arena(t, modes):
    # The first four writes fill the 2,048-unit request arena exactly.
    # Later writes own heap blocks. A reset must discard all overflow while
    # the request still owns the arena, and every request must start fresh.
    program = '''import { http, net, prof } from "std";
import { Request, Response } from "http";
fn inspect(req: Request<Slice<u8>>): Response {
  const before = prof.memory();
  let s = "";
  for (let i: i32 = 0; i < 6; i++) {
    s = "PREFIX" + i;
    if (s.length != 512) { return http.text("wrong length"); }
    if (i < 4 && prof.memory().allocatedBytes != before.allocatedBytes) { return http.text("early spill"); }
    if (i >= 4 && prof.memory().heapUsed != before.heapUsed + 1024) { return http.text("overflow"); }
  }
  s += s;
  if (s != "PREFIX5PREFIX5") { return http.text("overlap"); }
  s = "done";
  const after = prof.memory();
  if (after.heapUsed != before.heapUsed || after.heapCapacity != before.heapCapacity) {
    return http.text("retained overflow");
  }
  return http.text("ok");
}
async fn main(): Promise<i32> {
  const listening = net.listen(net.ipv4(127, 0, 0, 1, 0));
  if (!listening.ok) { return 1; }
  const listener = listening.listener;
  std.println(listener.port);
  const app = http.route(http.router(), "GET", "/text", inspect);
  const served = await http.serveRoutes(listener, 2, app);
  if (!net.close(listener).ok) { return 3; }
  return served ? 0 : 2;
}
'''.replace("PREFIX", "x" * 511)
    source = t.write("request.xts", program)
    binary = t.work / "request.exe"
    extra = server_stdio(t.work)
    links = ["--link", *extra] if extra else []

    def probe(executable):
        with traced_server(executable, t.work) as (port, _), \
                closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as client:
            client.connect()
            peer = client.sock
            for _ in range(8):
                exchange(client, "GET", "/text", 200, expected=b"ok")
                require(client.sock is peer, "expected a persistent connection")

    for mode in modes:
        t.run(source, "--release", "--no-cache", *mode, *links, "-o", binary)
        probe(binary)
    if t.sanitize:
        t.run(source, "--emit=c", "--no-cache", "-o", "request.c")
        probe(sanitized_binary(t, "request.c", *extra))


def cache_edits(t):
    if sys.platform == "linux":
        return
    source = t.write("use.xts", '''import { size } from "./helper";
fn main(): i32 {
  let text = "x";
  text += 2;
  return size(text) == 2 ? 0 : 1;
}
''')
    # Identical caller, changing only whether the imported function is
    # proven to borrow. Repeat each transition against a warm object cache.
    for body, allocated in [(SIZE, 0), (SIZE.replace("return s.length;", "let v = s; return v.length;"), 4),
                            (SIZE, 0)]:
        t.write("helper.xts", body)
        for _ in range(2):
            result = t.output(source, "", "--release", "--metrics", "--incremental", "--cache-dir", t.work / "cache")
            memory(result, allocated, allocated)


def verify(t):
    t.write("helper.xts", SIZE)
    native = t.write("read.c", READER)
    edges, cost = overflow_edges()
    modes = [()] if sys.platform == "linux" else [(), ("--incremental",)]
    example = t.sources / "examples/mutable-text.xts"
    t.check(example, "--no-alloc")
    for mode in modes:
        t.output(example, "Track 1\nTrack 2\nTrack 3\nVolume 80%\n", "--release", "--no-alloc", "--no-cache", *mode)
    for name, program, allocated, live in [
        ("short", SHORT, 0, 0), ("updates", UPDATES, 0, 0), ("groups", GROUPS, 0, 0),
        # 65 + 131 units at early return, 65 + 130 at the boundary, then
        # 1,000 loop updates and two local values dropped by continue/break.
        ("long", LONG, 2 * (65 + 131 + 65 + 130 + 1002 * 65), 0),
        ("capacity", edges, cost, 0), ("mixed", mixed_updates(), None, None),
        ("native", NATIVE, 4, 4), ("escape", ESCAPES, None, None),
    ]:
        file = t.write(name + ".xts", program)
        t.check(file)
        joins = [item for item in sites(t, file) if item["kind"] == "string-join"]
        plan = [item["storage"] for item in joins]
        require(plan, name)
        if name == "escape":
            # Only the destination of the final conditional stays local.
            local = [program.splitlines()[item["line"] - 1].strip() for item in joins if item["storage"] == "local"]
            require(local == ["right += 8;"], local)
            for item in joins:
                if program.splitlines()[item["line"] - 1].strip() in ("s += 1;", 's = "new-" + s;'):
                    use = item["unprovenUse"]
                    require("const prior" in program.splitlines()[use["line"] - 1], item)
        elif name == "native":
            require(plan == ["managed", "local", "local"], plan)
            require("remember(escaped)" in program.splitlines()[joins[0]["unprovenUse"]["line"] - 1], joins)
        else:
            require("managed" not in plan and "local" in plan, plan)
            t.check(file, "--no-gc")
        if name == "short":
            t.check(file, "--no-alloc")
        else:
            issue = t.check(file, "--no-alloc", status=1)["diagnostics"][0]
            require(issue["code"] == "no_alloc_violation", issue)
        link = ["--link", native] if name == "native" else []
        for mode in modes:
            result = t.output(file, "", "--release", "--metrics", "--no-cache", *link, *mode)
            if allocated is not None:
                memory(result, allocated, live)
            if name == "short":
                t.output(file, "", "--release", "--no-alloc", "--no-cache", *mode)
        t.run(file, "--metrics", "--emit=c", "--no-cache", "-o", "test.c")
        if t.sanitize:
            result = t.native(sanitized_binary(t, "test.c", *link[1:]))
            if allocated is not None:
                memory(result.stderr, allocated, live)

    request_arena(t, modes)
    cache_edits(t)
    # The declaration and its first write must be direct siblings. A write
    # in a loop can see a previous iteration instead of the initializer.
    for body in [
        'let s = "S64"; s += "x";',
        'let s = "S64"; s = s + "x";',
        'let s = "x"; for (let i: i32 = 0; i < 65; i++) { s += "x"; }',
        'let s = "x"; s = "S64"; s += "x";',
        'let s = "x"; s = s + "S64";',
    ]:
        source = "fn main(): i32 { " + body.replace("S64", "🌲" * 32) + " return s.length as i32; }\n"
        file = t.write("over.xts", source)
        t.check(file, "--no-gc")
        error = t.check(file, "--no-alloc", status=1)["diagnostics"][0]
        require(error["code"] == "no_alloc_violation", error)

    issue = t.check(t.write("waiting.xts", ASYNC), status=1)["diagnostics"][0]
    require(issue["code"] == "unsupported_async_local", issue)
    exe = t.work / "fail.exe"
    t.run(t.write("trap.xts", TRAP), "--release", "--no-cache", "-o", exe)
    result = subprocess.run([exe], cwd=t.work, capture_output=True, timeout=15)
    require(result.returncode and b"division by zero" in result.stderr and b"line 5" in result.stderr, result)


if __name__ == "__main__":
    verify_stages(verify, "mutable text slots, old values, strict bounds and cleanup", sanitizers=True)
