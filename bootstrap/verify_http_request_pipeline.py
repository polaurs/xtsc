#!/usr/bin/env python3
"""Verify the typed HTTP request pipeline through a local HTTP server."""

import argparse
from contextlib import closing
import http.client
import os
from pathlib import Path
import re
import tempfile

from bootstrap import ROOT
from self_host import bundle_compilers
from verify_http_health import run, running_server
from verify_http_router import TEXT, exchange, request


ROUTE = "/guarded-count"
VALID = "/guarded-count?limit=50"
KEY = {"X-API-Key": "demo-key"}
ACCEPTED = b"accepted 42 for demo (limit 50)"
BAD_LIMIT = b"expected a single limit between 1 and 1000"

ACCESSOR_INPUT = (b"GET /?bare&empty=&value=raw+space%2Bplus&other=different HTTP/1.1\r\n"
                  b"Host: localhost\r\nX-Empty: \t\r\n\r\n")
ACCESSOR_PROBE = """import * as http from "http";
import { Request } from "http";
import * as strings from "strings";

fn equal(value: string | null, expected: string): boolean {
  return value != null && value.length == expected.length && strings.startsWith(value, expected);
}

fn rejects(req: Request<i32>): boolean {
  return http.header(req, "host") == null && http.query(req, "value") == null;
}

fn verify(req: Request<i32>): i32 {
  if (req.head.status != 200 || req.body != 42) { return 1; }
  if (!equal(http.header(req, "X-EmPtY"), "") || http.header(req, "missing") != null) { return 2; }
  if (!equal(http.query(req, "empty"), "") || !equal(http.query(req, "bare"), "")) { return 3; }
  if (http.query(req, "missing") != null) { return 4; }
  const kept = http.query(req, "value");
  if (!equal(http.query(req, "other"), "different")) { return 5; }
  if (!equal(kept, "raw space+plus")) { return 6; }
  let invalid = req.head;
  invalid.headerEnd = req.data.length + 1;
  if (!rejects({ data: req.data, head: invalid, body: 42, param: req.param })) { return 7; }
  invalid = req.head;
  invalid.targetStart = req.data.length + 1;
  if (!rejects({ data: req.data, head: invalid, body: 42, param: req.param })) { return 8; }
  return 0;
}

fn main(): i32 {
  const data: Array<u8, @LENGTH@> = [@BYTES@];
  const head = http.parseRequestHead(data, data.length);
  return verify({ data, head, body: 42, param: { present: false, start: 0, end: 0 } });
}
"""


def verify_accessors(compiler, work, resources, cc):
    source = work / "accessors.xts"
    program = ACCESSOR_PROBE.replace("@LENGTH@", str(len(ACCESSOR_INPUT)))
    source.write_text(program.replace("@BYTES@", ", ".join(map(str, ACCESSOR_INPUT))), encoding="utf-8")
    run([compiler, "run", source, "--release", "--no-cache", "--cc", cc, *resources], work)


def verify_requests(port):
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as connection:
        first = exchange(connection, "POST", VALID, 201, b"42", expected=ACCEPTED,
                         headers={"x-ApI-kEy": "\tdemo-key \t"})
        assert first.getheader("Content-Type") == TEXT
        peer = connection.sock
        assert peer is not None
        query = f"{ROUTE}?other=one%26limit%3D10&li%6Dit=5%30&next=done"
        exchange(connection, "POST", query, 201, (b"4", b"2"), expected=ACCEPTED,
                 headers={**KEY, "Transfer-Encoding": "chunked"})
        assert connection.sock is peer

        # Guard failure takes priority over an invalid query and body.
        denied = exchange(connection, "POST", f"{ROUTE}?limit=not-an-integer", 403, b"\xff",
                          expected=b"forbidden")
        assert denied.getheader("Connection") == "close" and connection.sock is None
        exchange(connection, "POST", VALID, 201, b"42", expected=ACCEPTED, headers=KEY)

    for headers in ({"X-API-Key": "wrong"},
                    {"X-API-Key": "demo-key", "x-api-key": "demo-key"},
                    {"X-API-Key": ""},
                    {"X-API-Key": "\xff"}):
        request(port, "POST", VALID, 403, b"42", expected=b"forbidden", headers=headers)

    # A verified key lets the query stage report errors before body validation.
    for query in ("", "?limit", "?limit=", "?Limit=50", "?unrelatedlimit=50", "?limit=4x",
                  "?limit=0", "?limit=1001", "?limit=2147483648", "?limit=+50",
                  "?limit=50&limit=50", "?limit=50&%6cimit=50", "?limit=%FF"):
        request(port, "POST", ROUTE + query, 400, b"\xff", expected=BAD_LIMIT, headers=KEY)
    request(port, "POST", f"{ROUTE}?limit=%4", 400, b"42", headers=KEY)
    request(port, "POST", f"{ROUTE}?limit=%2B50", 201, b"42", expected=ACCEPTED, headers=KEY)

    for body, error in ((b"\xff", b"invalid UTF-8"),
                        (b"4x", b"expected a decimal integer"),
                        (b"1001", b"count must be between 1 and 1000"),
                        (b"51", b"count exceeds limit")):
        request(port, "POST", VALID, 400, body, expected=error, headers=KEY)
    request(port, "POST", f"{ROUTE}?limit=1", 201, b"1",
            expected=b"accepted 1 for demo (limit 1)", headers=KEY)
    request(port, "POST", f"{ROUTE}?limit=1000", 201, b"1000",
            expected=b"accepted 1000 for demo (limit 1000)", headers=KEY)

    error = request(port, "GET", VALID, 405)
    assert error.getheader("Allow") == "POST", error.headers
    request(port, "POST", "/count", 201, b"42", expected=b"accepted 42")


def verify(compiler, sources, work, resources, cc):
    verify_accessors(compiler, work, resources, cc)
    example = sources / "examples/http-typed-pipeline.xts"
    run([compiler, "fmt", "--check", example], work)
    for mode in ("whole", "incremental"):
        executable = work / mode
        command = [compiler, example, "--release", "--cc", cc, *resources, "-o", executable]
        if mode == "incremental":
            command.extend(("--incremental", "--cache-dir", work / "cache", "--verbose"))
        else:
            command.append("--no-cache")
        cold = run(command, work)
        if mode == "incremental":
            compiled = re.search(r"^xtsc: module objects: 0 hit, ([1-9][0-9]*) compiled$", cold.stderr, re.M)
            assert compiled, cold.stderr
            warm = run(command, work)
            assert f"module objects: {compiled[1]} hit, 0 compiled" in warm.stderr, warm.stderr
        with running_server(executable, work) as port:
            verify_requests(port)
        print(f"{compiler.parent.name} {mode}: HTTP headers, query, guard, and typed body passed", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser_source = parser.add_mutually_exclusive_group(required=True)
    parser_source.add_argument("--bundle", type=Path)
    parser_source.add_argument("--compiler", type=Path)
    args = parser.parse_args()
    bundle = args.bundle.resolve(strict=True) if args.bundle else None
    compilers = bundle_compilers(bundle) if bundle else (args.compiler.resolve(strict=True),)
    sources = bundle / "sources" if bundle else ROOT
    resources = () if bundle else ("--std", sources / "stdlib/std.xts", "--runtime-dir", sources / "src")
    cc = os.environ.get("XTSC_CC", "clang")
    for compiler in compilers:
        with tempfile.TemporaryDirectory(prefix="xts-http-request-pipeline-") as directory:
            verify(compiler, sources, Path(directory).resolve(), resources, cc)


if __name__ == "__main__":
    main()
