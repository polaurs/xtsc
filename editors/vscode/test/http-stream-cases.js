"use strict";

exports.signatures = {
  serveStream: "serveStream(listener: TcpListener, workers: u32, maxBodyBytes: usize, open: (data: Slice<u8>, head: RequestHead) => BodyConsumer): Promise<void>",
  bodyNext: "bodyNext(): BodyAction",
  bodyPause: "bodyPause(milliseconds: u32): BodyAction",
  bodyRespond: "bodyRespond(response: Response): BodyAction",
};

exports.probe = `fn consumeBody(event: std.http.BodyEvent, chunk: Slice<u8>): std.http.BodyAction {
  if (event.kind == "data") {
    std.println(event.offset);
    std.println(chunk.length);
    return std.http.bodyPause(1);
  }
  if (event.kind == "abort") {
    std.println(event.length);
    std.println(event.status);
  }
  if (event.kind == "end") {
    std.println(event.length);
    return std.http.bodyRespond(std.http.empty(204));
  }
  return std.http.bodyNext();
}

fn openBody(data: Slice<u8>, head: std.http.RequestHead): std.http.BodyConsumer {
  return consumeBody;
}

async fn serveUploads(listener: std.net.TcpListener): Promise<void> {
  await std.http.serveStream(listener, 2, 1048576, openBody);
}`;
