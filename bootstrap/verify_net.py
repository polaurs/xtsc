#!/usr/bin/env python3
"""Verify native synchronous TCP on IPv4 loopback."""

import argparse
import json
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import tempfile

from bootstrap import ROOT
from self_host import bundle_compilers


ERRORS = r'''import * as net from "net";
import { TcpStream } from "net";

fn main(): i32 {
  const invalidPort = net.listen(net.ipv4(127, 0, 0, 1, 65536));
  if (invalidPort.ok || invalidPort.code != 1) { return 1; }
  const invalidBacklog = net.listen(net.ipv4(127, 0, 0, 1, 0), 0);
  if (invalidBacklog.ok || invalidBacklog.code != 1) { return 2; }
  const invalidConnect = net.connect(net.ipv4(127, 0, 0, 1, 0));
  if (invalidConnect.ok || invalidConnect.code != 1) { return 3; }
  const listen = net.listen(net.ipv4(127, 0, 0, 1, 0));
  if (!listen.ok || listen.listener.port == 0) { return 4; }
  const conflict = net.listen(net.ipv4(127, 0, 0, 1, listen.listener.port));
  if (conflict.ok || conflict.code != 3) { return 5; }
  const old = listen.listener;
  if (!net.close(old).ok) { return 6; }
  const fresh = net.listen(net.ipv4(127, 0, 0, 1, 0));
  if (!fresh.ok || fresh.listener.handle == old.handle) { return 7; }
  const duplicate = net.close(old);
  if (duplicate.ok || duplicate.code != 9) { return 8; }
  const staleAccept = net.accept(old);
  if (staleAccept.ok || staleAccept.code != 9) { return 9; }
  const badKind: TcpStream = { handle: fresh.listener.handle };
  const data: Array<u8, 1> = [42];
  const badWrite = net.write(badKind, data);
  if (badWrite.ok || badWrite.code != 9) { return 10; }
  if (!net.close(fresh.listener).ok) { return 11; }
  return 0;
}
'''

UNSAFE_READ = r'''import * as net from "net";
import { TcpStream } from "net";

fn rejected(stream: TcpStream, destination: Ptr<u8>): void {
  net.read(stream, destination, 1);
}
'''

ENTRY = r'''import * as net from "net";
import { TcpListener } from "net";

declare fn reenter(): u32 from "verify_net_reenter";

export fn openNested(): u32 {
  const nested = net.listen(net.ipv4(127, 0, 0, 1, 0));
  if (!nested.ok) { return 0; }
  return nested.listener.port;
}

export fn scoped(destination: MutSlice<u8>): usize {
  const listener = net.listen(net.ipv4(127, 0, 0, 1, 0));
  if (!listener.ok) { return 0; }
  unsafe(() => {
    const nestedPort = reenter();
    if (nestedPort == 0) { return 0; }
    const nested = net.connect(net.ipv4(127, 0, 0, 1, nestedPort));
    if (!nested.ok) { return 0; }
  });
  const remote = net.connect(net.ipv4(127, 0, 0, 1, listener.listener.port));
  if (!remote.ok) { return 0; }
  const peer = net.accept(listener.listener);
  if (!peer.ok) { return 0; }

  const bytes: Array<u8, 3> = [1, 2, 42];
  const invalid = net.write(remote.stream, bytes, 4);
  if (invalid.ok || invalid.code != 1) { return 0; }
  const empty = net.write(remote.stream, bytes, 3);
  if (!empty.ok || empty.bytesWritten != 0) { return 0; }
  unsafe(() => {
    const zeroRead = net.read(peer.stream, nullPtr(), 0);
    if (zeroRead.kind != "ok" || zeroRead.bytesRead != 0) { return 0; }
    const badRead = net.read(peer.stream, nullPtr(), 1);
    if (badRead.kind != "error" || badRead.code != 1) { return 0; }
  });
  const sent = net.write(remote.stream, bytes, 2);
  if (!sent.ok || sent.bytesWritten != 1) { return 0; }
  const received = net.readInto(peer.stream, destination);
  if (received.kind != "ok" || received.bytesRead != 1) { return 0; }
  return listener.listener.handle;
}

export fn checkClosed(handle: usize): i32 {
  const stale: TcpListener = { handle: handle, port: 0 };
  const rejected = net.close(stale);
  if (rejected.ok || rejected.code != 9) { return 1; }
  return 0;
}
'''

CLIENT = r'''import * as net from "net";
fn main(): i32 {
  const connected = net.connect(net.ipv4(127, 0, 0, 1, @PORT@));
  @BODY@
  return 0;
}
'''

REFUSED = r'''if (connected.ok || connected.code != 5) { return 1; }'''

AFTER_RESET = r'''if (!connected.ok) { return 1; }
  let input: Array<u8, 1>;
  unsafe(() => {
    const received = net.read(connected.stream, addressOf(input[0]), 1);
    if (received.kind != "error" || received.code != 6) { return 2; }
  });
  const byte: Array<u8, 1> = [42];
  const sent = net.write(connected.stream, byte);
  if (sent.ok || sent.code != 6) { return 3; }'''


def invoke(args, work, expected=""):
    process = subprocess.run(args, cwd=work, text=True, capture_output=True, timeout=60)
    assert (process.returncode, process.stdout) == (0, expected), (args, process)
    return process.stderr


def verify_entry(xtsc, sources, work, cc):
    entry = work / "entry.xts"
    entry.write_text(ENTRY)
    generated = work / "entry.c"
    xtsc([entry, "--emit=c", "-o", generated])
    header = generated.with_suffix(".h").read_text()
    scoped, slice_type = re.search(r"\b(xts_api_scoped_[\da-f]+)\((\w+)\);", header).groups()
    closed, = re.findall(r"\b(xts_api_checkClosed_[\da-f]+)\(", header)
    nested, = re.findall(r"\b(xts_api_openNested_[\da-f]+)\(", header)
    assert "xts_api_ipv4_" not in header, header
    callback = work / "callback.c"
    callback.write_text(f'''#include "entry.h"
__attribute__((visibility("hidden"))) uint32_t verify_net_reenter(void) {{ return {nested}(); }}
''')
    caller = work / "caller.c"
    caller.write_text(f'''#include "entry.h"
#include <errno.h>
#include <fcntl.h>

static int descriptor_count(void) {{
  int count = 0;
  for (int fd = 0; fd < 256; ++fd) if (fcntl(fd, F_GETFD) != -1 || errno != EBADF) ++count;
  return count;
}}

int main(void) {{
  const int baseline = descriptor_count();
  size_t previous = 0;
  for (int i = 0; i < 8; ++i) {{
    uint8_t value = 0;
    size_t handle = {scoped}(({slice_type}){{.data = &value, .length = 1}});
    if (value != 42 || handle == 0 || handle == previous || descriptor_count() != baseline) return 1;
    if ({closed}(handle) != 0) return 2;
    previous = handle;
  }}
  return 0;
}}
''')
    binary = work / "caller"
    invoke([cc, "-std=c11", "-pedantic-errors", "-O1", "-fsanitize=address,undefined",
            "-fno-sanitize-recover=all", "-I", sources / "src", generated, callback, caller, "-o", binary], work)
    invoke([binary], work)

    callback_obj = callback.with_suffix(".o")
    invoke([cc, "-std=c11", "-pedantic-errors", "-mmacosx-version-min=11.0", "-c", callback, "-o", callback_obj], work)
    dylib = work / "split-net.dylib"
    xtsc([entry, "--emit=dylib", "--release", "--incremental", "--cache-dir", work / "lib-cache",
          "--link", callback_obj, "-o", dylib])
    assert dylib.with_suffix(".h").read_text() == header
    split_caller = work / "split-caller"
    invoke([cc, "-std=c11", "-pedantic-errors", caller, dylib, "-Wl,-rpath,@loader_path", "-o", split_caller], work)
    invoke([split_caller], work)


def verify_peer(xtsc, work):
    source = work / "client.xts"
    binary = work / "client"
    # Hold the ephemeral port through compilation, then release it so the
    # kernel refuses the connection immediately. On Darwin, a socket that
    # stays bound without listening can instead stall the connection.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reserved:
        reserved.bind(("127.0.0.1", 0))
        port = str(reserved.getsockname()[1])
        source.write_text(CLIENT.replace("@PORT@", port).replace("@BODY@", REFUSED))
        xtsc([source, "--release", "-o", binary])
    invoke([binary], work)

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as peer:
        peer.bind(("127.0.0.1", 0))
        peer.listen(1)
        peer.settimeout(12)
        port = str(peer.getsockname()[1])
        source.write_text(CLIENT.replace("@PORT@", port).replace("@BODY@", AFTER_RESET))
        xtsc([source, "--release", "-o", binary])
        with subprocess.Popen([binary], cwd=work, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
            try:
                connection, _ = peer.accept()
                with connection:
                    connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                stdout, stderr = process.communicate(timeout=12)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
            assert (process.returncode, stdout, stderr) == (0, "", ""), (process.returncode, stdout, stderr)


def verify(compiler, sources, work, cc):
    flags = ["--std", sources / "stdlib/std.xts", "--runtime-dir", sources / "src", "--cc", cc]

    def xtsc(args, expected=""):
        return invoke([compiler, *args, *flags], work, expected)

    unsafe_read = work / "unsafe-read.xts"
    unsafe_read.write_text(UNSAFE_READ)
    rejected = subprocess.run([compiler, unsafe_read, "--check", "--json", *flags],
                              cwd=work, text=True, capture_output=True, timeout=60)
    assert (rejected.returncode, rejected.stderr) == (1, ""), rejected
    diagnosis = json.loads(rejected.stdout)
    assert diagnosis["success"] is False, diagnosis
    assert [item["code"] for item in diagnosis["diagnostics"]] == ["unsafe_required"], diagnosis

    example = sources / "examples/net-loopback.xts"
    expected = "ping / pong / EOF\n"
    invoke([compiler, "fmt", "--check", example], work, f"formatted {example}\n")
    xtsc(["run", example], expected)
    xtsc(["run", example, "--release"], expected)
    split = ["run", example, "--release", "--incremental", "--verbose", "--cache-dir", work / "cache"]
    assert "0 hit, 3 compiled" in xtsc(split, expected)
    assert "3 hit, 0 compiled" in xtsc(split, expected)
    errors = work / "errors.xts"
    errors.write_text(ERRORS)
    xtsc(["run", errors, "--release"])
    verify_entry(xtsc, sources, work, cc)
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
        with tempfile.TemporaryDirectory(prefix="xts-net-") as folder:
            verify(compiler, bundle / "sources" if bundle else ROOT, Path(folder).resolve(), cc)
        print(f"{compiler.parent.name}: TCP loopback, cache, errors, peer reset, C reentry and ASan/UBSan cleanup passed",
              flush=True)


if __name__ == "__main__":
    main()
