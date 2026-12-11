#!/usr/bin/env python3
"""Verify synchronous IPv6 datagrams on loopback and at native entry boundaries."""

import argparse
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import tempfile

from bootstrap import ROOT
from self_host import bundle_compilers
from verify_udp import invoke


ERRORS = r'''import * as net from "net";
import { IPv6SocketAddress, Udp6Socket, UdpSocket } from "net";

fn rejectsAddress(active: Udp6Socket, address: string): boolean {
  const binding = net.bindUdp(net.ipv6(address, 0));
  if (binding.ok || binding.code != 1) { return false; }
  const byte: Array<u8, 1> = [42];
  const sending = net.sendTo(active, byte, net.ipv6(address, active.localPort));
  return !sending.ok && sending.code == 1;
}

fn main(): i32 {
  const invalid = net.bindUdp(net.ipv6("::1", 65536));
  if (invalid.ok || invalid.code != 1) { return 1; }
  const opened = net.bindUdp(net.ipv6("::1", 0));
  if (!opened.ok || opened.socket.localPort == 0 || opened.socket.family != 6) { return 2; }
  const active = opened.socket;
  const conflict = net.bindUdp(net.ipv6("0:0:0:0:0:0:0:1", active.localPort));
  if (conflict.ok || conflict.code != 3) { return 3; }
  const other = net.bindUdp(net.ipv4(127, 0, 0, 1, active.localPort));
  if (!other.ok) { return 4; }

  if (!rejectsAddress(active, "::1%1")) { return 5; }
  if (!rejectsAddress(active, "::1%lo0")) { return 6; }
  if (!rejectsAddress(active, "::ffff:127.0.0.1")) { return 7; }
  if (!rejectsAddress(active, "::1\0tail")) { return 8; }
  if (!rejectsAddress(active, "not-an-ip")) { return 9; }

  const byte: Array<u8, 1> = [42];
  const zeroPort = net.sendTo(active, byte, net.ipv6("::1", 0));
  if (zeroPort.ok || zeroPort.code != 1) { return 10; }
  const maxPort = net.sendTo(active, byte, net.ipv6("::1", 65536));
  if (maxPort.ok || maxPort.code != 1) { return 11; }
  const mapped: IPv6SocketAddress = { address: { word0: 0, word1: 0, word2: 65535, word3: 2130706433 }, port: active.localPort, scopeId: 0 };
  const binaryMapped = net.sendTo(active, byte, mapped);
  if (binaryMapped.ok || binaryMapped.code != 1) { return 12; }

  unsafe(() => {
    const invalidBuffer = net.receiveFrom(active, nullPtr(), 1);
    if (invalidBuffer.ok || invalidBuffer.code != 1) { return 13; }
  });
  const fakeV4: UdpSocket = { handle: active.handle, localPort: active.localPort };
  const fakeV6: Udp6Socket = { handle: other.socket.handle, localPort: other.socket.localPort, family: 6 };
  const wrongCloseV4 = net.close(fakeV4);
  if (wrongCloseV4.ok || wrongCloseV4.code != 9) { return 14; }
  const wrongCloseV6 = net.close(fakeV6);
  if (wrongCloseV6.ok || wrongCloseV6.code != 9) { return 15; }
  const target = net.ipv6("::1", active.localPort);
  const wrongSendV6 = net.sendTo(fakeV6, byte, target);
  if (wrongSendV6.ok || wrongSendV6.code != 9) { return 16; }
  const wrongSendV4 = net.sendTo(fakeV4, byte, net.ipv4(127, 0, 0, 1, other.socket.localPort));
  if (wrongSendV4.ok || wrongSendV4.code != 9) { return 17; }
  unsafe(() => {
    const wrongReadV6 = net.receiveFrom(fakeV6, nullPtr(), 0);
    if (wrongReadV6.ok || wrongReadV6.code != 9) { return 18; }
    const wrongReadV4 = net.receiveFrom(fakeV4, nullPtr(), 0);
    if (wrongReadV4.ok || wrongReadV4.code != 9) { return 19; }
  });

  if (!net.close({ handle: other.socket.handle, localPort: other.socket.localPort }).ok ||
      !net.close(active).ok) { return 20; }
  const reopened = net.bindUdp(target);
  if (!reopened.ok || reopened.socket.handle == active.handle) { return 21; }
  const staleSend = net.sendTo(active, byte, target);
  if (staleSend.ok || staleSend.code != 9) { return 22; }
  const staleClose = net.close(active);
  if (staleClose.ok || staleClose.code != 9) { return 23; }
  if (!net.close(reopened.socket).ok) { return 24; }
  return 0;
}
'''

ENTRY = '''import * as net from "net";

export fn scoped(empty: Slice<u8>, discardInto: MutSlice<u8>, destination: MutSlice<u8>): usize {
  const source = net.bindUdp(net.ipv6("::1", 0));
  if (!source.ok) { return 0; }
  const target = net.bindUdp(net.ipv6("::1", 0));
  if (!target.ok) { return 0; }
  const endpoint = net.ipv6("::1", target.socket.localPort);
  const sent = net.sendTo(source.socket, empty, endpoint);
  if (!sent.ok || sent.bytesWritten != 0) { return 0; }
  const discard: Array<u8, 3> = [1, 2, 3];
  if (!net.sendTo(source.socket, discard, endpoint).ok) { return 0; }
  const zero = net.receiveFromInto(target.socket, destination);
  if (!zero.ok || zero.bytesRead != 0 || zero.truncated || zero.sender.port != source.socket.localPort) { return 0; }
  const dropped = net.receiveFromInto(target.socket, discardInto);
  if (!dropped.ok || dropped.bytesRead != 0 || !dropped.truncated || dropped.sender.port != source.socket.localPort) { return 0; }
  const byte: Array<u8, 1> = [42];
  if (!net.sendTo(source.socket, byte, endpoint).ok) { return 0; }
  const one = net.receiveFromInto(target.socket, destination);
  if (!one.ok || one.bytesRead != 1 || one.truncated || one.sender.port != source.socket.localPort) { return 0; }
  return target.socket.handle;
}
'''

EXTERNAL = '''import * as net from "net";

fn main(): i32 {
  const bound = net.bindUdp(net.ipv6("::1", 0, 0));
  if (!bound.ok) { return 1; }
  const port: u32 = @PORT@;
  const ready: Array<u8, 1> = [7];
  if (!net.sendTo(bound.socket, ready, net.ipv6("::1", port)).ok) { return 2; }

  let bytes: Array<u8, 2>;
  unsafe(() => {
    const first = net.receiveFrom(bound.socket, addressOf(bytes[0]), bytes.length);
    if (!first.ok || first.bytesRead != 2 || !first.truncated || first.sender.port != port ||
        first.sender.scopeId != 0 || first.sender.address.word0 != 0 || first.sender.address.word1 != 0 ||
        first.sender.address.word2 != 0 || first.sender.address.word3 != 1 || bytes[0] != 1 || bytes[1] != 2) { return 3; }
    const second = net.receiveFrom(bound.socket, addressOf(bytes[0]), bytes.length);
    if (!second.ok || second.bytesRead != 2 || second.truncated || second.sender.port != port ||
        bytes[0] != 42 || bytes[1] != 0) { return 4; }
    const reply = net.sendTo(bound.socket, bytes, second.sender);
    if (!reply.ok || reply.bytesWritten != 2) { return 5; }
  });
  return 0;
}
'''


def verify_entry(xtsc, work, sources, cc):
    entry = work / "entry.xts"
    entry.write_text(ENTRY)
    emitted = work / "entry.c"
    xtsc([entry, "--emit=c", "-o", emitted])
    header = emitted.with_suffix(".h").read_text()
    symbol, read_slice, write_slice = re.search(
        r"\b(xts_api_scoped_[0-9a-f]+)\((\w+), (\w+), \3\);", header,
    ).groups()
    caller = work / "caller.c"
    caller.write_text(f'''#include "entry.h"
#include <errno.h>
#include <fcntl.h>
static int count_open(void) {{
  int open = 0;
  for (int fd = 0; fd < 256; ++fd) if (fcntl(fd, F_GETFD) != -1 || errno != EBADF) ++open;
  return open;
}}
int main(void) {{
  const int initial = count_open();
  size_t previous = 0;
  for (int i = 0; i < 8; ++i) {{
    uint8_t buffer[2] = {{0, 17}};
    size_t handle = {symbol}(({read_slice}){{.data = NULL, .length = 0}},
                            ({write_slice}){{.data = NULL, .length = 0}},
                            ({write_slice}){{.data = buffer, .length = 2}});
    if (handle == 0 || handle == previous || count_open() != initial || buffer[0] != 42 || buffer[1] != 17)
      return 1;
    previous = handle;
  }}
  return 0;
}}
''')
    executable = work / "caller"
    invoke([cc, "-std=c11", "-pedantic-errors", "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
            "-I", sources / "src", emitted, caller, "-o", executable], work)
    invoke([executable], work)


def verify_external(xtsc, work):
    with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as peer:
        peer.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        peer.bind(("::1", 0))
        peer.settimeout(8)
        source = work / "external.xts"
        source.write_text(EXTERNAL.replace("@PORT@", str(peer.getsockname()[1])))
        client = work / "external"
        xtsc([source, "--release", "-o", client])
        with subprocess.Popen([client], cwd=work, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
            try:
                signal, sender = peer.recvfrom(8)
                assert signal == bytes([7]) and sender[0] == "::1" and sender[1] > 0 and sender[3] == 0, (signal, sender)
                assert peer.sendto(bytes([1, 2, 3, 4]), sender) == 4
                assert peer.sendto(bytes([42, 0]), sender) == 2
                reply, responder = peer.recvfrom(8)
                assert (reply, responder) == (bytes([42, 0]), sender), (reply, responder)
                stdout, stderr = process.communicate(timeout=8)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
            assert (process.returncode, stdout, stderr) == (0, "", ""), (process.returncode, stdout, stderr)


def verify(compiler, sources, work, cc):
    options = ["--std", sources / "stdlib/std.xts", "--runtime-dir", sources / "src", "--cc", cc]

    def xtsc(args, expected=""):
        return invoke([compiler, *args, *options], work, expected)

    example = sources / "examples/net-udp-ipv6-loopback.xts"
    expected = "IPv6 UDP ping / pong\n"
    invoke([compiler, "fmt", "--check", example], work, f"formatted {example}\n")
    xtsc(["run", example], expected)
    split = ["run", example, "--release", "--incremental", "--verbose", "--cache-dir", work / "cache"]
    assert "0 hit, 3 compiled" in xtsc(split, expected)
    assert "3 hit, 0 compiled" in xtsc(split, expected)

    errors = work / "errors.xts"
    errors.write_text(ERRORS)
    xtsc(["run", errors, "--release"])

    for socket_type, endpoint in (("UdpSocket", 'net.ipv6("::1", 1)'), ("Udp6Socket", "net.ipv4(127, 0, 0, 1, 1)")):
        mismatch = work / f"mismatch-{socket_type}.xts"
        mismatch.write_text(f'''import * as net from "net";
import {{ {socket_type} }} from "net";
fn wrong(socket: {socket_type}, payload: Slice<u8>): void {{
  net.sendTo(socket, payload, {endpoint});
}}
fn main(): void {{}}
''')
        rejected = subprocess.run([compiler, "--check", "--json", mismatch, *options], cwd=work,
                                  capture_output=True, text=True, timeout=10)
        assert rejected.returncode == 1, rejected
        assert [item["code"] for item in json.loads(rejected.stdout)["diagnostics"]] == ["no_overload"], rejected
    verify_entry(xtsc, work, sources, cc)
    verify_external(xtsc, work)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--bundle", type=Path)
    mode.add_argument("--compiler", type=Path)
    args = parser.parse_args()
    bundle = args.bundle.resolve() if args.bundle else None
    cc = os.environ.get("XTSC_CC", "clang")
    for compiler in bundle_compilers(bundle) if bundle else (args.compiler.resolve(),):
        with tempfile.TemporaryDirectory(prefix="xts-udp-ipv6-") as temporary:
            verify(compiler, bundle / "sources" if bundle else ROOT, Path(temporary).resolve(), cc)
        print(f"{compiler.parent.name}: IPv6 UDP loopback, native peer, datagram boundaries, family isolation and cleanup passed", flush=True)


if __name__ == "__main__":
    main()
