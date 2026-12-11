#!/usr/bin/env python3
"""Check JWT HS256 against independent JWS fixtures and a local HTTP guard."""

from __future__ import annotations

import argparse
import base64
from contextlib import closing
from dataclasses import dataclass
import hmac
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

from bootstrap import ROOT
from self_host import bundle_compilers
from verify_http_health import run, running_server


ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
KEY = bytes(range(32))
OTHER_KEY = b"\xff" * 32
ISSUER = "https://issuer.invalid/xts"
AUDIENCE = "xts-tests"
NOW = 1_700_000_000
CLAIMS = {"iss": ISSUER, "aud": AUDIENCE, "exp": NOW + 1, "nbf": NOW, "sub": "用户 😀", "scope": ["list"]}

# Published compact JWS known-answer vector, RFC 7515 Appendix A.1.
# https://www.rfc-editor.org/rfc/rfc7515.html#appendix-A.1
RFC_KEY = ("AyM1SysPpbyDfgZld3umj1qzKObwVMkoqQ-EstJQLr_T-1qS0gZH75"
           "aKtMN3Yj0iPS4hcgUuTwjAzZr1Z9CAow")
RFC_HEADER = b'{"typ":"JWT",\r\n "alg":"HS256"}'
RFC_CLAIMS = b'{"iss":"joe",\r\n "exp":1300819380,\r\n "http://example.com/is_root":true}'
RFC_MAC = bytes([116, 24, 223, 180, 151, 153, 224, 37, 79, 250, 96, 125, 216, 173, 187, 186,
                 22, 212, 37, 77, 105, 214, 191, 240, 91, 88, 5, 88, 83, 132, 141, 121])

FORMAT, KEY_LENGTH, POLICY, HEADER, SIGNATURE = range(1, 6)
INVALID_CLAIMS, ISSUER_MISMATCH, AUDIENCE_MISMATCH, EXPIRED, EARLY = range(6, 11)


def encode(data):
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def decode(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def json_octets(value):
    return json.dumps(value, allow_nan=False, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def signature(signing_input, key):
    return encode(hmac.digest(key, signing_input.encode("ascii"), "sha256"))


def sign_encoded(header, payload, key):
    signing_input = f"{header}.{payload}"
    return f"{signing_input}.{signature(signing_input, key)}"


def token(payload, *, header=b'{"alg":"HS256"}', key=KEY):
    payload = payload if isinstance(payload, bytes) else json_octets(payload)
    return sign_encoded(encode(header), encode(payload), key)


def noncanonical(segment):
    # Set an unused trailing sextet bit while preserving the decoded bytes.
    assert len(segment) % 4 in (2, 3)
    last = ALPHABET.index(segment[-1])
    assert last & 1 == 0
    changed = segment[:-1] + ALPHABET[last | 1]
    assert decode(changed) == decode(segment)
    return changed


@dataclass(frozen=True)
class Case:
    name: str
    compact: str
    expected: dict | int
    key: bytes = KEY
    issuer: str = ISSUER
    audience: str = AUDIENCE
    now: int | float = NOW


def cases():
    valid = token(CLAIMS)
    hdr, data, sig = valid.split(".")
    rfc_key = decode(RFC_KEY)
    rfc_input = f"{encode(RFC_HEADER)}.{encode(RFC_CLAIMS)}"
    rfc_sig = encode(RFC_MAC)
    assert signature(rfc_input, rfc_key) == rfc_sig
    rfc_claims = json.loads(RFC_CLAIMS)
    interoperable = {**rfc_claims, "aud": AUDIENCE}
    altered_signature = encode(bytes([decode(sig)[0] ^ 1]) + decode(sig)[1:])
    changed_payload = encode(json_octets({**CLAIMS, "sub": "updated"}))
    data_with_pad_bits = encode(json_octets(CLAIMS) + b" ")
    if len(data_with_pad_bits) % 4 == 0:
        data_with_pad_bits = encode(json_octets(CLAIMS) + b"  ")

    yield Case("signed claims and Unicode subject", valid, CLAIMS)
    optional = {**CLAIMS, "aud": ["another-service", AUDIENCE], "jti": "fixture-42"}
    del optional["nbf"]
    yield Case("audience array and optional nbf", token(optional), optional)
    yield Case("case-insensitive JWT type", token(CLAIMS, header=b'{"alg":"HS256","typ":"jwt"}'), CLAIMS)
    yield Case("full JWT media type", token(CLAIMS, header=b'{"alg":"HS256","typ":"Application/JwT"}'), CLAIMS)
    yield Case("audience-bearing RFC key and exact CRLF header",
               token(interoperable, header=RFC_HEADER, key=rfc_key), interoperable,
               key=rfc_key, issuer="joe", now=rfc_claims["exp"] - 1)
    yield Case("RFC JWS lacks required aud", f"{rfc_input}.{rfc_sig}", INVALID_CLAIMS,
               key=rfc_key, issuer="joe", now=rfc_claims["exp"] - 1)

    for name, compact in (
        ("missing segments", "one.two"),
        ("extra segment", valid + "."),
        ("empty header", f".{data}.{sig}"),
        ("empty payload", f"{hdr}..{sig}"),
        ("empty signature", f"{hdr}.{data}."),
        ("padding", valid + "="),
        ("non-base64url symbol", valid + "+"),
        ("non-ASCII token", valid + "文"),
        ("noncanonical signature", f"{hdr}.{data}.{noncanonical(sig)}"),
        ("noncanonical header", sign_encoded(noncanonical(encode(b'{"alg":"HS256"} ')), data, KEY)),
        ("noncanonical payload", sign_encoded(hdr, noncanonical(data_with_pad_bits), KEY)),
        ("invalid segment length", sign_encoded(hdr, "A", KEY)),
        ("wrong digest size", f"{hdr}.{data}.{encode(b'short')}"),
        ("invalid header UTF-8", token(CLAIMS, header=b'{"alg":"HS256","typ":"\xff"}')),
        ("invalid claims UTF-8", token(json_octets(CLAIMS)[:-1] + b',"unrelated":"\xff"}')),
    ):
        yield Case(name, compact, FORMAT)

    for name, header in (
        ("other algorithm", b'{"alg":"HS512"}'),
        ("unsecured algorithm", b'{"alg":"none"}'),
        ("lowercase algorithm", b'{"alg":"hs256"}'),
        ("missing algorithm", b'{"typ":"JWT"}'),
        ("unsupported critical parameter", b'{"alg":"HS256","crit":["test"],"test":true}'),
        ("unsupported unencoded payload flag", b'{"alg":"HS256","b64":false}'),
        ("duplicate escaped algorithm", rb'{"alg":"HS256","\u0061lg":"HS256"}'),
        ("unsupported typ profile", b'{"typ":"at+jwt","alg":"HS256"}'),
        ("non-object header", b'[]'),
    ):
        yield Case(name, token(CLAIMS, header=header), HEADER)

    yield Case("wrong key", valid, SIGNATURE, key=OTHER_KEY)
    yield Case("short key", valid, KEY_LENGTH, key=KEY[:-1])
    yield Case("key at maximum length", token(CLAIMS, key=KEY * 32), CLAIMS, key=KEY * 32)
    yield Case("key over maximum length", valid, KEY_LENGTH, key=KEY * 32 + b"x")
    yield Case("wrong digest", f"{hdr}.{data}.{altered_signature}", SIGNATURE)
    yield Case("changed payload", f"{hdr}.{changed_payload}.{sig}", SIGNATURE)
    yield Case("empty policy issuer", valid, POLICY, issuer="")
    yield Case("empty policy audience", valid, POLICY, audience="")
    yield Case("policy time out of range", valid, POLICY, now=2**53)

    yield Case("wrong issuer", token({**CLAIMS, "iss": "https://other.invalid"}), ISSUER_MISMATCH)
    yield Case("wrong audience", token({**CLAIMS, "aud": "other-service"}), AUDIENCE_MISMATCH)
    yield Case("no audience in array", token({**CLAIMS, "aud": ["other-service"]}), AUDIENCE_MISMATCH)

    for name, payload in (
        ("empty audience array", {**CLAIMS, "aud": []}),
        ("audience array with non-string element", {**CLAIMS, "aud": [AUDIENCE, 42]}),
        ("audience array too long", {**CLAIMS, "aud": [AUDIENCE] * 65}),
        ("string expiration", {**CLAIMS, "exp": str(NOW + 1)}),
        ("null nbf", {**CLAIMS, "nbf": None}),
        ("boolean iat", {**CLAIMS, "iat": True}),
        ("numeric subject", {**CLAIMS, "sub": 42}),
        ("null JWT ID", {**CLAIMS, "jti": None}),
        ("expiration above numeric date range", {**CLAIMS, "exp": 2**53}),
        ("nonfinite expiration", json_octets(CLAIMS).replace(str(NOW + 1).encode(), b"1e999")),
        ("duplicate escaped issuer", json_octets(CLAIMS)[:-1] + rb',"\u0069ss":"second"}'),
        ("duplicate other claim", json_octets(CLAIMS)[:-1] + b',"scope":[]}'),
        ("too many top-level claims", {**CLAIMS, **{f"extra{n}": n for n in range(65 - len(CLAIMS))}}),
        ("non-object claims", b'[]'),
    ):
        yield Case(name, token(payload), INVALID_CLAIMS)
    for claim in ("iss", "aud", "exp"):
        yield Case(f"required {claim}", token({name: value for name, value in CLAIMS.items() if name != claim}), INVALID_CLAIMS)
    yield Case("expiration equality", token({**CLAIMS, "exp": NOW}), EXPIRED)
    yield Case("expiration past", token({**CLAIMS, "exp": NOW - 1}), EXPIRED)
    yield Case("nbf one second in future", token({**CLAIMS, "nbf": NOW + 1}), EARLY)
    fractional = {**CLAIMS, "exp": NOW + 0.5, "nbf": NOW + 0.25}
    compact = token(fractional)
    yield Case("fractional numeric date equality at nbf", compact, fractional, now=NOW + 0.25)
    yield Case("fractional numeric date equality at exp", compact, EXPIRED, now=NOW + 0.5)

    # Fill a signed claim to exercise the compact token's exact supported limit.
    payload_bytes = (4096 - len(hdr) - len(sig) - 2) * 3 // 4
    size = payload_bytes - len(json_octets({**CLAIMS, "scope": ""}))
    bounded = {**CLAIMS, "scope": "x" * size}
    compact = token(bounded)
    assert len(compact) == 4096
    yield Case("token exactly 4 KiB", compact, bounded)
    yield Case("signed token just over size limit", token({**bounded, "scope": "x" * (size + 1)}), FORMAT)


PROGRAM = """import * as json from "json";
import * as jwt from "jwt";
import { VerifyPolicy } from "jwt";
import * as std from "std";

fn verify(token: string, key: Slice<u8>, policy: VerifyPolicy): void {
  const result = jwt.verifyHs256(token, key, policy);
  if result.ok {
    std.println(json.stringify(result.value.claims));
  } else {
    std.println(result.error.code);
  }
}

fn main(): void {
"""


def write_program(path, vectors):
    keys = dict.fromkeys(case.key for case in vectors)
    lines = [PROGRAM]
    for index, key in enumerate(keys):
        variable = f"key{index}"
        keys[key] = variable
        lines.append(f"  const {variable}: Array<u8, {len(key)}> = [{', '.join(map(str, key))}];\n")
    for case in vectors:
        policy = f"{{ issuer: {json.dumps(case.issuer)}, audience: {json.dumps(case.audience)}, now: {case.now} }}"
        lines.append(f"  verify({json.dumps(case.compact, ensure_ascii=False)}, {keys[case.key]}, {policy});\n")
    lines.append("}\n")
    path.write_text("".join(lines), encoding="utf-8")


def build(compiler, source, work, resources, cc, mode):
    executable = work / f"{source.stem}-{mode}"
    command = [compiler, source, "--release", "--cc", cc, *resources, "-o", executable]
    if mode == "whole":
        run([*command, "--no-cache"], work)
    else:
        command.extend(("--incremental", "--cache-dir", work / f"{source.stem}-cache", "--verbose"))
        cold = run(command, work)
        compiled = re.search(r"^xtsc: module objects: 0 hit, ([1-9][0-9]*) compiled$", cold.stderr, re.M)
        assert compiled, cold.stderr
        warm = run(command, work)
        assert f"module objects: {compiled[1]} hit, 0 compiled" in warm.stderr, warm.stderr
    return executable


def verify_vectors(executable, work, vectors):
    result = run([executable], work)
    lines = result.stdout.splitlines()
    assert len(lines) == len(vectors), result.stdout
    for case, line in zip(vectors, lines):
        assert json.loads(line) == case.expected, (case.name, line, case.expected)


def verify_public_wrapper(compiler, work, resources, cc):
    source = work / "auth-wrapper.xts"
    source.write_text(f'''import * as jwt from "jwt";

export fn verifyToken(token: string, key: Slice<u8>): boolean {{
  return jwt.verifyHs256(token, key, {{ issuer: "{ISSUER}", audience: "{AUDIENCE}", now: {NOW} }}).ok;
}}
''', encoding="utf-8")
    declaration = work / "auth-wrapper.d.xts"
    options = ["--cc", cc, *resources, "--no-cache"]
    run([compiler, source, "--emit=decl", *options, "-o", declaration], work)
    public = declaration.read_text(encoding="utf-8").splitlines()
    symbols = [line for line in public if not line.startswith("//") and line.strip()]
    public_signature, = symbols
    wrapper = re.fullmatch(r'export declare fn verifyToken\(token: string, key: Slice<u8>\): boolean'
                           r' from "(xts_api_verifyToken_[0-9a-f]+)";', public_signature)
    assert wrapper, public_signature

    dylib = work / "auth-wrapper.dylib"
    run([compiler, source, "--emit=dylib", "--release", *options, "-o", dylib], work)
    exports = run(["nm", "-gU", dylib], work).stdout
    assert [line.split()[-1] for line in exports.splitlines() if line.strip()] == [f"_{wrapper[1]}"], exports

    client = work / "auth-client.xts"
    client.write_text(f'''import {{ verifyToken }} from "./auth-wrapper.d.xts";

fn main(): i32 {{
  const key: Array<u8, {len(KEY)}> = [{", ".join(map(str, KEY))}];
  unsafe(() => {{
    if (!verifyToken("{token(CLAIMS)}", key) || verifyToken("malformed", key)) {{ return 1; }}
    return 0;
  }});
}}
''', encoding="utf-8")
    binary = work / "auth-client"
    run([compiler, client, "--link", dylib, *options, "-o", binary], work)
    executed = subprocess.run([binary], cwd=work, capture_output=True, timeout=5,
                              env={**os.environ, "DYLD_LIBRARY_PATH": str(work)})
    assert executed.returncode == 0 and not executed.stdout and not executed.stderr, executed


# Fixed bytes for the temporary loopback service.
HTTP_KEY = b"0123456789abcdef" * 4
HTTP_SCOPE = "items:read"


def verify_http(executable, work):
    key_file = work / "jwt.key"
    key_file.unlink(missing_ok=True)
    for invalid in (None, HTTP_KEY[:-1], HTTP_KEY + b"\n", HTTP_KEY[:-1] + b"\xff"):
        if invalid is not None:
            key_file.write_bytes(invalid)
        stopped = subprocess.run([executable], cwd=work, capture_output=True, timeout=5)
        assert stopped.returncode > 0 and not stopped.stdout, stopped
    key_file.write_bytes(HTTP_KEY)
    now = int(time.time())
    claims = {"iss": "xts-demo", "aud": "xts-http", "exp": now + 600, "scope": HTTP_SCOPE}
    accepted = token(claims, key=HTTP_KEY)
    expired = token({**claims, "exp": now - 600}, key=HTTP_KEY)
    denied = token({**claims, "scope": "items:write"}, key=HTTP_KEY)
    missing_scope = token({name: value for name, value in claims.items() if name != "scope"}, key=HTTP_KEY)
    wrong_audience = token({**claims, "aud": "another-service"}, key=HTTP_KEY)
    wrong_key = token(claims, key=OTHER_KEY)
    authorization = {"Authorization": f"Bearer {accepted}"}
    invalid_token = 'Bearer error="invalid_token"'
    cases = (
        ({}, 401, "Bearer"),
        ({"Authorization": "Bearer invalid"}, 401, invalid_token),
        ({"Authorization": f"Bearer\t{accepted}"}, 401, invalid_token),
        ({**authorization, "authorization": f"Bearer {accepted}"}, 401, "Bearer"),
        ({"Authorization": f"Bearer {expired}"}, 401, invalid_token),
        ({"Authorization": f"Bearer {wrong_audience}"}, 401, invalid_token),
        ({"Authorization": f"Bearer {wrong_key}"}, 401, invalid_token),
        ({"Authorization": f"Bearer {denied}"}, 403, 'Bearer error="insufficient_scope"'),
        ({"Authorization": f"Bearer {missing_scope}"}, 403, 'Bearer error="insufficient_scope"'),
        (authorization, 200, None),
        ({"Authorization": f"bEaReR   {accepted}"}, 200, None),
    )
    with running_server(executable, work) as port:
        for headers, status, challenge in cases:
            with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as connection:
                connection.request("GET", "/private", headers=headers)
                response = connection.getresponse()
                body = response.read()
                assert response.status == status, (status, response.status, body)
                assert response.getheader("WWW-Authenticate") == challenge, (challenge, response.headers)
                assert body == (b"authorized" if status == 200 else b""), body


def verify(compiler, sources, work, resources, cc, *, http):
    vectors = list(cases())
    fixture = work / "verify-hs256.xts"
    write_program(fixture, vectors)
    verify_public_wrapper(compiler, work, resources, cc)
    example = sources / "examples/http-jwt-server.xts"
    if http:
        run([compiler, "fmt", "--check", example], work)
    for mode in ("whole", "incremental"):
        executable = build(compiler, fixture, work, resources, cc, mode)
        verify_vectors(executable, work, vectors)
        if http:
            server = build(compiler, example, work, resources, cc, mode)
            verify_http(server, work)
        result = " and HTTP Bearer guard" if http else ""
        print(f"{compiler.parent.name} {mode}: {len(vectors)} HS256 vectors{result} passed", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--bundle", type=Path)
    source.add_argument("--compiler", type=Path)
    parser.add_argument("--no-http", action="store_true", help="run JWT vectors without opening a loopback socket")
    args = parser.parse_args()
    bundle = args.bundle.resolve(strict=True) if args.bundle else None
    compilers = bundle_compilers(bundle) if bundle else (args.compiler.resolve(strict=True),)
    sources = bundle / "sources" if bundle else ROOT
    resources = () if bundle else ("--std", sources / "stdlib/std.xts", "--runtime-dir", sources / "src")
    cc = os.environ.get("XTSC_CC", "clang")
    for compiler in compilers:
        with tempfile.TemporaryDirectory(prefix="xts-jwt-") as directory:
            verify(compiler, sources, Path(directory).resolve(), resources, cc, http=not args.no_http)


if __name__ == "__main__":
    main()
