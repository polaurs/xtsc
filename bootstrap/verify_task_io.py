#!/usr/bin/env python3
"""Worker I/O through the owner loop, single-worker progress and cleanup."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from self_host import WINDOWS, bundle_compilers
from async_tcp_test import LINK_LIBS, check_format, native_flags, sanitizer_flags, toolchain

TCP = '''import { task, net, os } from "std";
import { TcpStream } from "net";
async fn waitForByte(s: TcpStream, ms: u32): Promise<i32> {
  let data: Array<u8, 1>;
  const part = await net.readAsync(s, data, ms);
  if (part.kind == "error") { return part.code as i32; }
  if (part.kind == "eof") { return 0; }
  return data[0] as i32;
}
async fn main(): Promise<i32> {
  const bound = net.listen(net.ipv4(127, 0, 0, 1, 0));
  if (!bound.ok) { return 1; }
  const client = net.connect(net.ipv4(127, 0, 0, 1, bound.listener.port));
  if (!client.ok) { return 2; }
  const server = net.accept(bound.listener);
  if (!server.ok || !net.close(bound.listener).ok) { return 3; }
  const deadline = task.spawn(waitForByte, server.stream, 5);
  const first = await deadline;
  const again = await deadline;
  if (first != 7 || again != 7) { return 4; }
  const closing = task.spawn(waitForByte, server.stream, 3000);
  await os.sleep(10);
  if (!net.close(server.stream).ok) { return 5; }
  const closed = await closing;
  if (closed != 9) { return 6; }
  const eof = task.spawn(waitForByte, client.stream, 3000);
  const end = await eof;
  if (end != 0 || !net.close(client.stream).ok) { return 7; }
  task.spawn(waitForByte, server.stream, 3000);
  return 0;
}
'''

# Delay the file syscall in a private copy of the runtime until the same
# compute worker has run another task AND the event loop has fired a timer.
FILE = '''import { fs, task, os } from "std";
import { FileStream } from "fs";
declare fn releaseFile(): void from "xts_probe_release";
declare fn started(): boolean from "xts_probe_started";
async fn transfer(s: FileStream): Promise<boolean> {
  let buf: Array<u8, 1>;
  const part = await fs.readAsync(s, buf);
  return part.ok && part.bytesRead == 1 && buf[0] == 42;
}
fn unblock(): void { unsafe(() => { releaseFile(); }); }
fn ready(): boolean { unsafe(() => { return started(); }); }
async fn main(): Promise<i32> {
  const f = fs.createReadableStream("source");
  if (!f.ok) { return 1; }
  const copy = task.spawn(transfer, f.stream);
  while (!ready()) { await os.sleep(1); }
  const busy = fs.close(f.stream);
  let other: Array<u8, 1>;
  const second = await fs.readAsync(f.stream, other);
  const release = task.spawn(unblock);
  await release;
  const copied = await copy;
  if (!copied || busy.ok || busy.code != 16 || second.ok || second.code != 16) { return 2; }
  if (!fs.close(f.stream).ok) { return 3; }
  const stale = await fs.readAsync(f.stream, other);
  if (stale.ok || stale.code != 15) { return 4; }
  const w = fs.createWritableStream("existing");
  if (!w.ok) { return 5; }
  const written = await fs.writeAsync(w.stream, other);
  if (!written.ok || written.bytesWritten != 1) { return 6; }
  const failed = await fs.writeAsync(w.stream, other, 2);
  if (failed.ok || failed.code != 1 || fs.commit(w.stream).ok) { return 7; }
  return 0;
}
'''

BARRIER = '''
static atomic_bool probe_started, probe_release;
void xts_probe_release(void) { atomic_store(&probe_release, true); }
bool xts_probe_started(void) { return atomic_load(&probe_started); }
static void probe_block(void) {
  atomic_store(&probe_started, true);
  for (unsigned attempt = 0; attempt < 5000; ++attempt) {
    if (atomic_load(&probe_release)) return;
    struct timespec delay = {.tv_nsec = 1000000};
    nanosleep(&delay, NULL);
  }
  abort();
}
'''

def verify(compiler, bundle, root, sanitize):
    program = root / "test.exe"
    temp = root / "test.xts"
    examples = bundle / "sources/examples"
    runtime = root / "src"
    shutil.copytree(bundle / "sources/src/runtime", runtime / "runtime")
    bridge = runtime / "runtime/parallel_io.c"
    original = bridge.read_text()
    wait = 'if (!loop->failure) parallel_start_io(loop, io);'
    assert original.count(wait) == 1
    (root / "source").write_bytes(b"*")
    (root / "existing").write_bytes(b"old")

    def run(*args, workers=1, status=0, **options):
        result = subprocess.run(args, cwd=root, env={**os.environ, "XTS_TASK_WORKERS": str(workers)},
                                timeout=60, capture_output=True, **options)
        assert result.returncode == status, (args, result.returncode, result.stdout[:500], result.stderr[:950])
        return result

    def build(source, flags, instrument=False):
        if not instrument and not sanitize:
            run(compiler, source, *flags, "--no-cache", "-o", program)
        else:
            generated = root / "program.c"
            run(compiler, source, "--emit=c", "--no-cache", "-o", generated)
            options = sanitizer_flags() if sanitize else native_flags()
            run(toolchain(bundle), *options, "-I", runtime, "-I", runtime / "runtime", generated,
                *LINK_LIBS, "-o", program)

    for name in ("task-io", "task-tcp"):
        check_format(compiler, examples / f"{name}.xts", root)
    for code, diagnostic in [
        ('fn main(): void { const f = std.fs.createReadableStream("a"); if (f.ok) { let x: Array<u8, 1>; '
         'std.fs.readAsync(f.stream, x); } }', 'async_call_requires_await'),
        ('async fn main(): Promise<void> { const f = std.fs.createReadableStream("a"); if (f.ok) { '
         'const x: Array<u8, 1> = [1]; const r = await std.fs.readAsync(f.stream, x); } }', 'invalid_async_file_buffer'),
        ('import { FileStream } from "fs"; fn work(f: FileStream): void {} async fn main(): Promise<void> { '
         'const f = std.fs.createReadableStream("a"); if (f.ok) { std.task.spawn(work, f.stream); } }', 'invalid_task_spawn_target'),
        ('import { FileStream } from "fs"; async fn work(f: FileStream): Promise<void> { let x: Array<u8, 1>; std.fs.readInto(f, x); } '
         'async fn main(): Promise<void> { const f = std.fs.createReadableStream("a"); '
         'if (f.ok) { const job = std.task.spawn(work, f.stream); await job; } }', 'invalid_task_worker_body'),
    ]:
        temp.write_bytes(code.encode())
        checked = json.loads(run(compiler, temp, "--check", "--json", status=1).stdout)
        assert checked["diagnostics"][0]["code"] == diagnostic, checked

    source = root / "大 文件.bin"
    output = root / "out.bin"
    for flags in ([[]] if sanitize else [[], ["--incremental"]]):
        build(examples / "task-tcp.xts", flags)
        for workers in (1, 4):
            for _ in range(4):
                assert run(program, workers=workers).stdout == b"pong\n"
        temp.write_bytes(TCP.encode())
        build(temp, flags)
        for workers in (1, 4):
            run(program, workers=workers)
        build(examples / "task-io.xts", flags)
        for workers, data in [(1, b""), (1, bytes(range(256)) * 65537 + b"tail"), (4, b"x" * 65536)]:
            source.write_bytes(data)
            output.write_bytes(b"previous")
            run(program, source, output, workers=workers)
            assert output.read_bytes() == data
        if not WINDOWS:
            import resource
            import signal

            def limit_file_size():
                signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
                resource.setrlimit(resource.RLIMIT_FSIZE, (4096, 4096))

            output.write_bytes(b"old")
            run(program, source, output, status=3, preexec_fn=limit_file_size)
            assert output.read_bytes() == b"old"
            assert not list(root.glob(".xts-*"))
        # The same function must be callable directly from the event loop.
        direct = (examples / "task-io.xts").read_text().replace(
            "const pending = task.spawn(copy, input.stream, output.stream);\n  const copied = await pending;",
            "const copied = await copy(input.stream, output.stream);")
        assert "task.spawn" not in direct
        temp.write_bytes(direct.encode())
        build(temp, flags)
        run(program, source, output)
        assert output.read_bytes() == source.read_bytes()

    # Inject loop failure with a live watch. A retained task must never
    # resume after shutdown or strand the pool waiting for the closed loop.
    bridge.write_text(original.replace(wait, wait + '\n    loop->failure = "probe shutdown";'))
    build(examples / "task-tcp.xts", [], True)
    assert b"probe shutdown" in run(program, status=70).stderr
    bridge.write_text(BARRIER + original.replace("req->code = stream_transfer", "probe_block(); req->code = stream_transfer"))
    probe = FILE
    if (bundle / "sources/stdlib/prof.xts").is_file():
        probe = probe.replace("const busy =", "const pending = std.prof.resources(); const busy =").replace(
            "if (!copied", "if (pending.pendingFileTransfers != 1 || std.prof.resources().pendingFileTransfers != 0) { return 8; }\n  if (!copied")
    temp.write_bytes(probe.encode())
    build(temp, [], True)
    run(program)
    assert (root / "existing").read_bytes() == b"old"
    assert not list(root.glob(".xts-*"))
    print(f"{compiler.parent.name}: TCP, file I/O, one-worker progress, deadlines, busy/closed handles and shutdown passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("requires Python assertions enabled")
    bundle = args.bundle.resolve(strict=True)
    for compiler in bundle_compilers(bundle):
        with tempfile.TemporaryDirectory(prefix="xts task io ") as folder:
            verify(compiler, bundle, Path(folder).resolve(), args.sanitize)
