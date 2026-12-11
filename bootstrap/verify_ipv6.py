#!/usr/bin/env python3
"""Verify native synchronous TCP on IPv6 loopback."""

import argparse
import os
from pathlib import Path
import socket
import subprocess
import tempfile

from bootstrap import ROOT
from self_host import bundle_compilers


ERRORS = r'''import * as net from "net";

fn rejectsAddress(text: string): boolean {
  const listening = net.listen(net.ipv6(text, 0));
  if (listening.ok || listening.code != 1) { return false; }
  const connecting = net.connect(net.ipv6(text, 1));
  return !connecting.ok && connecting.code == 1;
}

fn main(): i32 {
  if (!rejectsAddress("")) { return 1; }
  if (!rejectsAddress("::1\0suffix")) { return 2; }
  if (!rejectsAddress("::１")) { return 3; }
  if (!rejectsAddress("1:::2")) { return 4; }
  if (!rejectsAddress("::ffff:127.0.0.1")) { return 5; }
  if (!rejectsAddress("::FFFF:7f00:1")) { return 6; }
  if (!rejectsAddress("0000000000000000000000000000000000000000000000")) { return 7; }
  if (!rejectsAddress("::1%1")) { return 19; }
  if (!rejectsAddress("::1%en0")) { return 20; }

  const invalidListen = net.listen(net.ipv6("::1", 65536));
  if (invalidListen.ok || invalidListen.code != 1) { return 8; }
  const invalidConnect = net.connect(net.ipv6("::1", 65536));
  if (invalidConnect.ok || invalidConnect.code != 1) { return 9; }
  const zeroConnect = net.connect(net.ipv6("::1", 0));
  if (zeroConnect.ok || zeroConnect.code != 1) { return 10; }
  const invalidBacklog = net.listen(net.ipv6("::1", 0), 0);
  if (invalidBacklog.ok || invalidBacklog.code != 1) { return 11; }

  const opened = net.listen(net.ipv6("0:0:0:0:0:0:0:1", 0, 0));
  if (!opened.ok || opened.listener.port == 0) { return 12; }
  const listener = opened.listener;
  const conflict = net.listen(net.ipv6("::1", listener.port));
  if (conflict.ok || conflict.code != 3) { return 13; }
  if (!net.close(listener).ok) { return 14; }
  const replacement = net.listen(net.ipv6("::1", 0));
  if (!replacement.ok || replacement.listener.handle == listener.handle) { return 15; }
  const duplicate = net.close(listener);
  if (duplicate.ok || duplicate.code != 9) { return 16; }
  const stale = net.accept(listener);
  if (stale.ok || stale.code != 9) { return 17; }
  if (!net.close(replacement.listener).ok) { return 18; }
  return 0;
}
'''

CLIENT = r'''import * as net from "net";

fn main(): i32 {
  const connected = net.connect(net.ipv6("::1", @PORT@, 0));
  if (!connected.ok) { return 1; }
  const stream = connected.stream;
  const ping: Array<u8, 4> = [112, 105, 110, 103];
  let sent: usize = 0;
  while (sent < ping.length) {
    const step = net.write(stream, ping, sent);
    if (!step.ok || step.bytesWritten == 0) { return 2; }
    sent = sent + step.bytesWritten;
  }

  let pong: Array<u8, 4>;
  unsafe(() => {
    let read: usize = 0;
    while (read < pong.length) {
      const step = net.read(stream, addressOf(pong[read]), pong.length - read);
      if (step.kind != "ok" || step.bytesRead == 0) { return 3; }
      read = read + step.bytesRead;
    }
    if (pong[0] != 112 || pong[1] != 111 || pong[2] != 110 || pong[3] != 103) { return 4; }
    if (net.read(stream, addressOf(pong[0]), 1).kind != "eof") { return 5; }
  });
  if (!net.close(stream).ok) { return 6; }
  return 0;
}
'''


def invoke(argv, cwd, expected="", timeout=30):
    result = subprocess.run(argv, cwd=cwd, text=True, capture_output=True, timeout=timeout)
    assert (result.returncode, result.stdout) == (0, expected), (argv, result)
    return result.stderr


def receive_exact(connection, length):
    data = bytearray()
    while len(data) < length:
        chunk = connection.recv(length - len(data))
        assert chunk, ("unexpected EOF", data)
        data.extend(chunk)
    return data


def verify_peer(xtsc, work):
    with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as listener:
        listener.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        listener.bind(("::1", 0))
        listener.listen(1)
        listener.settimeout(8)
        source = work / "client.xts"
        source.write_text(CLIENT.replace("@PORT@", str(listener.getsockname()[1])))
        binary = work / "client"
        xtsc([source, "--release", "-o", binary])
        with subprocess.Popen([binary], cwd=work, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as child:
            try:
                connection, address = listener.accept()
                with connection:
                    connection.settimeout(8)
                    assert connection.family == socket.AF_INET6 and address[0] == "::1" and address[1] != 0, address
                    assert receive_exact(connection, 4) == b"ping"
                    connection.sendall(b"po")
                    connection.sendall(b"ng")
                    connection.shutdown(socket.SHUT_WR)
                    assert connection.recv(1) == b""
                stdout, stderr = child.communicate(timeout=8)
            finally:
                if child.poll() is None:
                    child.kill()
                    child.communicate()
            assert (child.returncode, stdout, stderr) == (0, "", ""), (child.returncode, stdout, stderr)


def verify(compiler, sources, work, cc):
    options = ["--std", sources / "stdlib/std.xts", "--runtime-dir", sources / "src", "--cc", cc]

    def xtsc(args):
        return invoke([compiler, *args, *options], work)

    example = sources / "examples/net-ipv6-loopback.xts"
    expected = "IPv6 ping / pong / EOF\n"
    invoke([compiler, "fmt", "--check", example], work, f"formatted {example}\n")
    binary = work / "ipv6-loopback"
    for flags in ([], ["--release"]):
        xtsc([example, *flags, "-o", binary])
        invoke([binary], work, expected, timeout=8)
    split = [example, "--release", "--incremental", "--verbose", "--cache-dir", work / "cache", "-o", binary]
    assert "0 hit, 3 compiled" in xtsc(split)
    invoke([binary], work, expected, timeout=8)
    assert "3 hit, 0 compiled" in xtsc(split)
    invoke([binary], work, expected, timeout=8)

    errors = work / "errors.xts"
    errors.write_text(ERRORS, encoding="utf-8")
    rejection = work / "errors"
    xtsc([errors, "--release", "-o", rejection])
    invoke([rejection], work, timeout=8)
    verify_peer(xtsc, work)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--bundle", type=Path)
    mode.add_argument("--compiler", type=Path)
    args = parser.parse_args()
    bundle = args.bundle.resolve() if args.bundle else None
    cc = os.environ.get("XTSC_CC", "clang")
    for compiler in bundle_compilers(bundle) if bundle else (args.compiler.resolve(),):
        with tempfile.TemporaryDirectory(prefix="xts-ipv6-") as folder:
            verify(compiler, bundle / "sources" if bundle else ROOT, Path(folder).resolve(), cc)
        print(f"{compiler.parent.name}: IPv6 TCP loopback, cache, address errors, stale handles and independent peer passed",
              flush=True)


if __name__ == "__main__":
    main()
