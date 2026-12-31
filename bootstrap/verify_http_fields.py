#!/usr/bin/env python3
"""Verify borrowed HTTP fields, decimal decoding, effects and real router offsets."""
import argparse
from contextlib import closing
import http.client
import json
from pathlib import Path
import subprocess
import tempfile

from async_tcp_test import LINK_LIBS, check_format, sanitizer_flags, server_stdio, toolchain, traced_server
from self_host import WINDOWS, bundle_compilers
from verify_http_health import run
from verify_http_router import exchange


WIRE = (b"GET /items/-2147483648?%6E=%2b%30%37&max=2147483647&min=%2D2147483648"
        b"&large=2147483648&small=-2147483649&bare&empty=&sign=%2B&plus=+1&dup=1&%64up=1"
        b"&space+tag=%34%32&zero=-000&bad=%FF&double=%2531&sep=1%262&huge=99999999999999999999999999"
        b"&nul=1%002&route=/8 HTTP/1.1\r\nHost: localhost\r\nX-N:\t +0042 \t\r\nX-Empty: \t\r\nX-Sign: -\r\n"
        b"X-Max: 2147483647\r\nX-Min: -2147483648\r\nX-Large: +2147483648\r\nX-Small: -2147483649\r\n"
        b"X-Dup: 3\r\nx-dUP: 3\r\nX-Bad: 1 2\r\n\r\n")

# Expected errors are tagged separately so a successful value cannot mask an error.
HEADERS = {"x-N": 42, "X-Max": 2147483647, "X-Min": -2147483648, "X-Empty": "E1",
           "X-Sign": "E1", "X-Bad": "E2", "X-Large": "E3", "X-Small": "E3",
           "X-Dup": "E4", "Missing": "E4", "Bad Name": "E4"}
QUERIES = {"n": 7, "max": 2147483647, "min": -2147483648, "space tag": 42, "zero": 0,
           "empty": "E1", "bare": "E1", "sign": "E1", "plus": "E2", "bad": "E2",
           "double": "E2", "sep": "E2", "nul": "E2", "large": "E3", "small": "E3", "huge": "E3",
           "dup": "E4", "N": "E4", "missing": "E4"}

IMPORTS = '''import * as http from "http";
import { Request } from "http";
'''
PROBE = IMPORTS + '''import { Result } from "res";

fn report(result: Result<i32, u8>): void {
  if (result.ok) { std.println(result.value); }
  else { std.print("E"); std.println(result.error); }
}

fn show(value: Slice<u8>): void {
  for (let i: usize = 0; i < value.length; i++) { std.println(value[i]); }
}

nogc fn checked(value: Slice<u8>): void { show(value); }

fn visitQuery(req: Request<i32>, visit: nogc (value: Slice<u8>) => void): boolean {
  return http.queryView(req, "n", visit);
}

fn invalid(req: Request<i32>): boolean {
  const number = http.paramInt(req);
  return !number.ok && number.error == 4 && !http.paramView(req, show);
}

fn invalidHead(req: Request<i32>): i32 {
  if (!invalid(req)) { return 6; }
  report(http.headerInt(req, "x-n"));
  report(http.queryInt(req, "n"));
  return 0;
}

fn inspect(req: Request<i32>): i32 {
  if (req.head.status != 200) { return 1; }
  @NUMBERS@
  report(http.paramInt(req));
  if (!http.headerView(req, "x-n", show)) { return 2; }
  if (!visitQuery(req, checked)) { return 3; }
  if (!http.paramView(req, (value) => { show(value); })) { return 4; }
  @INVALID@
  let head = req.head;
  head.headerEnd = req.data.length + 1;
  return invalidHead({ data: req.data, head, body: 0, param: req.param });
}
'''
MAIN = '''
fn main(): i32 {
  let data: Array<u8, @LEN@> = [@DATA@];
  const head = http.parseRequestHead(data, data.length);
  const rc = inspect({ data, head, body: 0, param: { present: true, start: @START@, end: @END@ } });
  @FINISH@
}
'''
STALE_HEAD = '''if (rc != 0) { return rc; }
  // Reuse parsed offsets after corrupting a percent escape.
  data[@HEX@] = 90;
  return invalidHead({ data, head, body: 0, param: { present: true, start: @START@, end: @END@ } });'''


def probe():
    start, end = WIRE.index(b"-2147483648"), WIRE.index(b"?")
    main = (MAIN.replace("@LEN@", str(len(WIRE))).replace("@DATA@", ", ".join(map(str, WIRE)))
            .replace("@START@", str(start)).replace("@END@", str(end)))
    stale = (STALE_HEAD.replace("@HEX@", str(WIRE.index(b"%30") + 2))
             .replace("@START@", str(start)).replace("@END@", str(end)))
    fields = [f'report(http.{kind}Int(req, "{name}"));' for kind, table in
              (("header", HEADERS), ("query", QUERIES)) for name in table]
    # Absent, empty, prefix segment, cross-segment, suffix, truncation, query and out of bounds.
    target_end = WIRE.index(b" HTTP/")
    invalid = [(False, start, end), (True, start, start), (True, 5, start - 1), (True, 5, end),
               (True, start + 1, end), (True, start, end - 1), (True, start, end + 4),
               (True, end, start), (True, start, len(WIRE) + 1), (True, target_end - 1, target_end)]
    checks = [
        'if (!invalid({ data: req.data, head: req.head, body: 0, param: { '
        f'present: {str(present).lower()}, start: {left}, end: {right}'
        ' } })) { return 5; }' for present, left, right in invalid
    ]
    expected = [*HEADERS.values(), *QUERIES.values(), -2147483648, *b"+0042%2b%30%37-2147483648", *["E4"] * 4]
    body = PROBE.replace("@NUMBERS@", "\n  ".join(fields)).replace("@INVALID@", "\n  ".join(checks))
    return (body + main.replace("@FINISH@", stale), "\n".join(map(str, expected)) + "\n",
            main.replace("@FINISH@", "return rc;"))


SERVER = '''import * as http from "http";
import * as net from "net";
import { Request, Response } from "http";

fn inspect(req: Request<Slice<u8>>): Response {
  const h = http.headerInt(req, "x-n");
  if (!h.ok) { return http.text(`h${h.error}`, 400); }
  const q = http.queryInt(req, "n");
  if (!q.ok) { return http.text(`q${q.error}`, 400); }
  let length: usize = 0;
  if (!http.paramView(req, (bytes) => { length = bytes.length; })) { return http.empty(404); }
  const p = http.paramInt(req);
  if (!p.ok) { return http.text(`p${p.error}:${length}`, 400); }
  return http.text(`${h.value}:${q.value}:${p.value}:${length}`);
}

async fn main(): Promise<i32> {
  const listening = net.listen(net.ipv4(127, 0, 0, 1, 0));
  if (!listening.ok) { return 1; }
  const listener = listening.listener;
  const app = http.route(http.router(), "GET", "/items/:id", inspect);
  std.println(listener.port);
  const served = await http.serveRoutes(listener, 2, app);
  if (!net.close(listener).ok) { return 2; }
  if (!served) { return 3; }
  return 0;
}
'''


def verify_router(binary, work):
    with traced_server(binary, work) as (port, _), closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as conn:
        conn.connect()
        peer = conn.sock
        assert peer is not None
        headers = {"X-N": "\t +42 \t"}
        for target, expected in [
            ("-3?%6e=%2B7", b"42:7:-3:2"), ("+4?n=-1", b"42:-1:4:2"),
            ("2147483647?n=0", b"42:0:2147483647:10"), ("-2147483648?n=0", b"42:0:-2147483648:11"),
        ]:
            exchange(conn, "GET", "/items/" + target, 200, headers=headers, expected=expected)
            assert conn.sock is peer
        # The server closes the connection on every 400 response.
        for target, expected in [
            ("-?n=0", b"p1:1"), ("%31?n=0", b"p2:3"), ("2147483648?n=0", b"p3:10"),
            ("-2147483649?n=0", b"p3:11"), ("1?n=1&%6E=1", b"q4"), ("1?n=+7", b"q2"),
        ]:
            exchange(conn, "GET", "/items/" + target, 400, headers=headers, expected=expected)
        exchange(conn, "GET", "/items/1?n=0", 400, expected=b"h4")


def verify_rejections(compiler, work, main):
    source = work / "callbacks.xts"

    def check(strict, error=None):
        flags = ["--no-gc"] if strict else []
        result = subprocess.run([compiler, source, "--check", "--json", *flags], cwd=work,
                                capture_output=True, text=True, timeout=40)
        response = json.loads(result.stdout)
        assert result.returncode == int(bool(error)), (strict, error, response["diagnostics"], result.stderr)
        assert response["success"] == (error is None), response
        if error:
            assert response["diagnostics"][0]["code"] == error, response["diagnostics"]

    callback = IMPORTS + '''
declare fn opaque(n: usize): void;
fn unsafeVisit(value: Slice<u8>): void { unsafe(() => { opaque(value.length); }); }
fn read(value: Slice<u8>): void { std.println(value.length); }
fn inspect(req: Request<i32>): i32 {
  let unknown = read;
  // An earlier proven call to this same generic instance cannot bless later calls.
  if (!@SAFE@) { return 2; }
  if (@CALL@) { return 0; }
  return 1;
}
''' + main
    for field in ('headerView(req, "x-n", ', 'queryView(req, "n", ', 'paramView(req, '):
        mixed = callback.replace("@SAFE@", "http." + field + "read)")
        for value in ("unknown", "unsafeVisit", "(item) => { unsafeVisit(item); }"):
            source.write_text(mixed.replace("@CALL@", "http." + field + value + ")"))
            check(False)
            check(True, "no_gc_violation")
    for statement, error in (("item[0] = 65;", "invalid_assignment"),
                             ("const later: () => usize = () => item.length;", "unsupported_capture")):
        source.write_text(callback.replace("@SAFE@", "http.paramView(req, read)")
                          .replace("@CALL@", "http.paramView(req, (item) => { " + statement + " })"))
        check(False, error)
        check(True, error)


def verify(compiler, sources, work, sanitize):
    cc = toolchain(sources.parent)
    runtime = sources / "src"
    suffix = ".exe" if WINDOWS else ""
    extra = server_stdio(work)

    def instrument(source, flags):
        c, binary = work / "checked.c", work / ("checked" + suffix)
        run([compiler, source, "--emit=c", "--no-cache", *flags, "-o", c], work)
        run([cc, *sanitizer_flags(), "-I", runtime, "-I", runtime / "runtime", c,
             *extra, *LINK_LIBS, "-o", binary], work)
        return binary

    text, numbers, main = probe()
    entry = work / "fields.xts"
    entry.write_text(text)
    for source, expected in [(entry, numbers), (sources / "examples/http-views.xts", "3\n7\n0\n"),
                             (sources / "examples/http-numbers.xts", "42\n7\n-3\n")]:
        if source != entry:
            check_format(compiler, source, work)
        for flags in ((), ("--no-gc",)):
            result = run([compiler, "run", source, "--release", "--metrics", "--no-cache", "--cc", cc, *flags], work)
            assert result.stdout == expected, (source, flags, result.stdout, expected)
            metrics = json.loads(result.stderr)
            assert all(metrics["memory"][key] == 0 for key in ("allocatedBytes", "heapUsed", "objectAllocations")), metrics
            assert not any(metrics["gc"].values()), metrics
            if sanitize and source == entry:
                checked = run([instrument(source, flags)], work)
                assert checked.stdout == expected and not checked.stderr, checked

    verify_rejections(compiler, work, main)
    server = work / "router.xts"
    server.write_text(SERVER)
    binary = work / ("router" + suffix)
    links = ["--link", *extra] if extra else []
    run([compiler, server, "--release", "--incremental", "--cache-dir", work / "cache", "--cc", cc,
         *links, "-o", binary], work)
    verify_router(binary, work)
    if sanitize:
        verify_router(instrument(server, ()), work)
    print(f"{compiler.parent.name}: HTTP views, integers, zero allocations, effects and loopback passed", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    bundle = args.bundle.resolve(strict=True)
    for compiler in bundle_compilers(bundle):
        with tempfile.TemporaryDirectory(prefix="xts-http-fields-") as directory:
            verify(compiler, bundle / "sources", Path(directory).resolve(), args.sanitize)


if __name__ == "__main__":
    main()
