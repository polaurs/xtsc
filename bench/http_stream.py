#!/usr/bin/env python3
"""Measure receiver memory between HTTP start and end events on a loopback socket."""
import argparse
import http.client
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bootstrap"))
from verify_http_health import running_server


# Count only work after creation of the consumer and before encoding its reply.
PROGRAM = '''import * as http from "http";
import * as net from "net";
import * as prof from "prof";
import { RequestHead, BodyConsumer } from "http";

fn receive(data: Slice<u8>, head: RequestHead): BodyConsumer {
  let sum: usize = 0;
  let start: usize = 0;
  let count: usize = 0;
  let largest: usize = 0;
  let received: usize = 0;
  return (event, chunk) => {
    if (event.kind == "start") { start = prof.memory().allocatedBytes; }
    if (event.kind == "data") {
      if (event.offset != received) { return http.bodyRespond(http.empty(500)); }
      received = received + chunk.length;
      if (largest < chunk.length) { largest = chunk.length; }
      count++;
      for (let i: usize = 0; i < chunk.length; i++) { sum = sum + (chunk[i] as usize); }
    }
    if (event.kind == "end") {
      if (event.length != received) { return http.bodyRespond(http.empty(500)); }
      const sample = prof.memory();
      const allocated = sample.allocatedBytes - start;
      return http.bodyRespond(http.text(`${received} ${sum} ${count} ${largest} ${allocated} ${sample.heapUsed} ${sample.peakRss}`));
    }
    return http.bodyNext();
  };
}

async fn main(): Promise<i32> {
  const listening = net.listen(net.ipv4(127, 0, 0, 1, 0));
  if (!listening.ok) { return 1; }
  const listener = listening.listener;
  std.println(listener.port);
  await http.serveStream(listener, 1, 8388608, receive);
  if (!net.close(listener).ok) { return 2; }
  return 0;
}
'''
BLOCK = bytes(range(256)) * 64
FIELDS = ("bytes", "checksum", "calls", "maxChunk", "allocatedBytes", "heapUsed", "peakRss")


def payload(size):
    while size:
        yield BLOCK[:size]
        size -= min(size, len(BLOCK))


def sample(port, size, chunked):
    headers = {} if chunked else {"Content-Length": str(size)}
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=6)
    try:
        conn.request("POST", "/", payload(size), headers=headers, encode_chunked=chunked)
        response = conn.getresponse()
        body = response.read()
        if response.status != 200 or len(body.split()) != len(FIELDS):
            raise ValueError((size, chunked, response.status, body[:128]))
        data = dict(zip(FIELDS, map(int, body.split())))
        if data["bytes"] != size or data["checksum"] != sum(map(sum, payload(size))):
            raise ValueError(data)
        if not 0 < data["maxChunk"] <= 512 or data["calls"] * data["maxChunk"] < size:
            raise ValueError(data)
        return data
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--stage", choices=("stage2", "stage3"), default="stage2")
    args = parser.parse_args()
    compiler = (args.bundle / args.stage / "xtsc").resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="xts-http-stream-bench-") as folder:
        work = Path(folder)
        source, binary = work / "receive.xts", work / "receive"
        source.write_text(PROGRAM, encoding="utf-8")
        subprocess.run([compiler, source, "--release", "--no-cache", "-o", binary],
                       cwd=work, check=True, timeout=90)
        results = {}
        for kind in ("fixed", "chunked"):
            results[kind] = []
            for size in (1024, 16384, 1048576, 8388608):
                # A fresh process makes the RSS high-water mark independent of earlier sizes.
                with running_server(binary, work) as port:
                    results[kind].append(sample(port, size, kind == "chunked"))
        print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
