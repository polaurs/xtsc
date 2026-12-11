#!/usr/bin/env python3
"""Verify native IPv4 datagrams on loopback, including C slice callers."""

import argparse
import os
from pathlib import Path
import re
import socket
import subprocess
import tempfile

from bootstrap import ROOT
from self_host import bundle_compilers


ERRORS = '''import * as net from "net";
import { UdpSocket, TcpStream } from "net";

fn main(): i32 {
  const invalid = net.bindUdp(net.ipv4(127, 0, 0, 1, 65536));
  if (invalid.ok || invalid.code != 1) { return 1; }
  const bound = net.bindUdp(net.ipv4(127, 0, 0, 1, 0));
  if (!bound.ok || bound.socket.localPort == 0) { return 2; }
  const active = bound.socket;
  const endpoint = net.ipv4(127, 0, 0, 1, active.localPort);
  const conflict = net.bindUdp(endpoint);
  if (conflict.ok || conflict.code != 3) { return 3; }
  const byte: Array<u8, 1> = [42];
  const zeroPort = net.sendTo(active, byte, net.ipv4(127, 0, 0, 1, 0));
  if (zeroPort.ok || zeroPort.code != 1) { return 4; }
  unsafe(() => {
    const invalidBuffer = net.receiveFrom(active, nullPtr(), 1);
    if (invalidBuffer.ok || invalidBuffer.code != 1) { return 5; }
  });
  const wrongStream: TcpStream = { handle: active.handle };
  if (net.close(wrongStream).ok) { return 6; }
  const listener = net.listen(net.ipv4(127, 0, 0, 1, 0));
  if (!listener.ok) { return 7; }
  const wrongDatagram: UdpSocket = { handle: listener.listener.handle, localPort: listener.listener.port };
  if (net.close(wrongDatagram).ok) { return 8; }
  if (!net.close({ handle: listener.listener.handle, port: listener.listener.port }).ok) { return 9; }
  if (!net.close(active).ok) { return 10; }
  const replacement = net.bindUdp(endpoint);
  if (!replacement.ok || replacement.socket.handle == active.handle) { return 11; }
  const stale = net.sendTo(active, byte, endpoint);
  if (stale.ok || stale.code != 9) { return 12; }
  if (!net.close(replacement.socket).ok) { return 13; }
  return 0;
}
'''

ENTRY = '''import * as net from "net";

export fn scoped(empty: Slice<u8>, destination: MutSlice<u8>): usize {
  const a = net.bindUdp(net.ipv4(127, 0, 0, 1, 0));
  if (!a.ok) { return 0; }
  const b = net.bindUdp(net.ipv4(127, 0, 0, 1, 0));
  if (!b.ok) { return 0; }
  const target = net.ipv4(127, 0, 0, 1, b.socket.localPort);
  const sent = net.sendTo(a.socket, empty, target);
  if (!sent.ok || sent.bytesWritten != 0) { return 0; }
  const data: Array<u8, 3> = [1, 2, 3];
  if (!net.sendTo(a.socket, data, target).ok) { return 0; }
  const zero = net.receiveFromInto(b.socket, destination);
  if (!zero.ok || zero.bytesRead != 0 || zero.truncated || zero.sender.port != a.socket.localPort) {
    return 0;
  }
  unsafe(() => {
    const discard = net.receiveFrom(b.socket, nullPtr(), 0);
    if (!discard.ok || discard.bytesRead != 0 || !discard.truncated ||
        discard.sender.port != a.socket.localPort) { return 0; }
  });
  const byte: Array<u8, 1> = [42];
  if (!net.sendTo(a.socket, byte, target).ok) { return 0; }
  const one = net.receiveFromInto(b.socket, destination);
  if (!one.ok || one.bytesRead != 1 || one.truncated) { return 0; }
  return b.socket.handle;
}
'''

EXTERNAL = '''import * as net from "net";
fn main(): i32 {
  const bound = net.bindUdp(net.ipv4(127, 0, 0, 1, 0));
  if (!bound.ok) { return 1; }
  const address = net.ipv4(127, 0, 0, 1, @PORT@);
  const signal: Array<u8, 1> = [7];
  if (!net.sendTo(bound.socket, signal, address).ok) { return 2; }
  let bytes: Array<u8, 2>;
  unsafe(() => {
    const first = net.receiveFrom(bound.socket, addressOf(bytes[0]), bytes.length);
    if (!first.ok || first.bytesRead != 2 || !first.truncated || first.sender.port != @PORT@ ||
        first.sender.a != 127 || first.sender.b != 0 || first.sender.c != 0 || first.sender.d != 1 ||
        bytes[0] != 1 || bytes[1] != 2) { return 3; }
    const second = net.receiveFrom(bound.socket, addressOf(bytes[0]), bytes.length);
    if (!second.ok || second.bytesRead != 2 || second.truncated || second.sender.port != @PORT@ ||
        bytes[0] != 42 || bytes[1] != 0) { return 4; }
  });
  return 0;
}
'''


def invoke(argv, cwd, expected=""):
    result = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=40)
    assert (result.returncode, result.stdout) == (0, expected), (argv, result)
    return result.stderr


def verify_entry(xtsc, work, sources, cc):
    entry = work / "entry.xts"
    entry.write_text(ENTRY)
    emitted = work / "entry.c"
    xtsc([entry, "--emit=c", "-o", emitted])
    header = emitted.with_suffix(".h").read_text()
    symbol, read_slice, write_slice = re.search(
        r"\b(xts_api_scoped_[0-9a-f]+)\((\w+), (\w+)\);", header,
    ).groups()
    assert "xts_api_bindUdp_" not in header
    caller = work / "caller.c"
    caller.write_text(f'''#include "entry.h"
#include <errno.h>
#include <fcntl.h>
static int count(void) {{
  int open = 0;
  for (int fd = 0; fd < 256; ++fd) if (fcntl(fd, F_GETFD) != -1 || errno != EBADF) ++open;
  return open;
}}
int main(void) {{
  const int initial = count();
  size_t previous = 0;
  for (int i = 0; i < 8; ++i) {{
    uint8_t buffer[2] = {{0, 17}};
    size_t handle = {symbol}(({read_slice}){{.data = NULL, .length = 0}},
                            ({write_slice}){{.data = buffer, .length = 2}});
    if (handle == 0 || handle == previous || count() != initial || buffer[0] != 42 || buffer[1] != 17)
      return 1;
    previous = handle;
  }}
  return 0;
}}
''')
    native = work / "caller"
    invoke([cc, "-std=c11", "-pedantic-errors", "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
            "-I", sources / "src", emitted, caller, "-o", native], work)
    invoke([native], work)


def verify_external(xtsc, work):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as peer:
        peer.bind(("127.0.0.1", 0))
        peer.settimeout(8)
        source = work / "external.xts"
        source.write_text(EXTERNAL.replace("@PORT@", str(peer.getsockname()[1])))
        client = work / "external"
        xtsc([source, "--release", "-o", client])
        with subprocess.Popen([client], cwd=work, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
            try:
                signal, sender = peer.recvfrom(8)
                assert signal == bytes([7]) and sender[0] == "127.0.0.1"
                assert peer.sendto(bytes([1, 2, 3, 4]), sender) == 4
                assert peer.sendto(bytes([42, 0]), sender) == 2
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

    example = sources / "examples/net-udp-loopback.xts"
    invoke([compiler, "fmt", "--check", example], work, f"formatted {example}\n")
    xtsc(["run", example], "UDP ping\n")
    split = ["run", example, "--release", "--incremental", "--verbose", "--cache-dir", work / "cache"]
    assert "0 hit, 3 compiled" in xtsc(split, "UDP ping\n")
    assert "3 hit, 0 compiled" in xtsc(split, "UDP ping\n")
    errors = work / "errors.xts"
    errors.write_text(ERRORS)
    xtsc(["run", errors, "--release"])
    verify_entry(xtsc, work, sources, cc)
    verify_external(xtsc, work)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--bundle", type=Path)
    mode.add_argument("--compiler", type=Path)
    options = parser.parse_args()
    bundle = options.bundle.resolve() if options.bundle else None
    cc = os.environ.get("XTSC_CC", "clang")
    for compiler in bundle_compilers(bundle) if bundle else (options.compiler.resolve(),):
        with tempfile.TemporaryDirectory(prefix="xts-udp-") as temporary:
            verify(compiler, bundle / "sources" if bundle else ROOT, Path(temporary).resolve(), cc)
        print(f"{compiler.parent.name}: UDP loopback, independent peer, datagram boundaries, C slices and cleanup passed")


if __name__ == "__main__":
    main()
