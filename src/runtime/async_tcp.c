#include "async_tcp.h"

static void async_tcp_retire(void *context, int descriptor) {
  xts_async_wake_fd(context, descriptor);
}

void xts_async_tcp_attach(xts_async_loop *loop, xts_net_scope *scope) {
  scope->on_retire = loop == NULL ? NULL : async_tcp_retire;
  scope->retire_context = loop;
}

static void async_tcp_complete(xts_async_loop *loop, xts_async_tcp_request *request, uint8_t code) {
  xts_async_cancel(loop, &request->job);
  xts_async_cancel(loop, &request->deadline);
  request->code = code;
  if (!xts_async_post(loop, request->continuation))
    loop->failure = "could not resume TCP task";
}

static void async_tcp_expire(xts_async_loop *loop, xts_async_tcp_request *request) {
  async_tcp_complete(loop, request, xts_tcp_io_timeout_status(request->handle));
}

static void async_tcp_timeout(xts_async_loop *loop, xts_async_job *job) {
  xts_async_tcp_request *request = (xts_async_tcp_request *)((char *)job - offsetof(xts_async_tcp_request, deadline));
  async_tcp_expire(loop, request);
}

static void async_tcp_attempt(xts_async_loop *loop, xts_async_tcp_request *request, const uint32_t *timeout_ms) {
  // The event loop may observe readiness and expiry in one turn. Once the
  // deadline is due, avoid transferring bytes even if readiness queued first.
  if (request->deadline.owner == loop && request->deadline.queue_slot == 0) {
    async_tcp_expire(loop, request);
    return;
  }

  int descriptor;
  uint8_t code;
  if (request->accept) {
    code = xts_tcp_try_accept(request->handle, &request->accepted, &descriptor);
  } else if (request->write) {
    code = xts_tcp_try_write(request->handle, request->data, request->length, request->offset,
                             &request->count, &descriptor);
  } else {
    code = xts_tcp_try_io(request->handle, request->data, request->length, false, &request->count, &descriptor);
  }
  if (descriptor < 0) {
    async_tcp_complete(loop, request, code);
    return;
  }
  if (timeout_ms != NULL && *timeout_ms == 0) {
    async_tcp_expire(loop, request);
    return;
  }
  if (!xts_async_watch(loop, &request->job, descriptor, request->write)) {
    loop->failure = "could not wait for TCP readiness";
    return;
  }
  if (timeout_ms != NULL && !xts_async_after(loop, &request->deadline, *timeout_ms)) {
    xts_async_cancel(loop, &request->job);
    loop->failure = request->write ? "could not schedule TCP write timeout"
                                   : "could not schedule TCP read timeout";
  }
}

static void async_tcp_resume(xts_async_loop *loop, xts_async_job *job) {
  async_tcp_attempt(loop, (xts_async_tcp_request *)job, NULL);
}

static void async_tcp_start_io(xts_async_loop *loop, xts_async_tcp_request *request,
                               xts_async_job *continuation, size_t handle,
                               const void *data, size_t length, size_t offset, bool write,
                               const uint32_t *timeout_ms) {
  *request = (xts_async_tcp_request){
    .job = {.resume = async_tcp_resume}, .deadline = {.resume = async_tcp_timeout},
    .continuation = continuation,
    .data = data, .handle = handle, .length = length, .offset = offset, .write = write,
  };
  async_tcp_attempt(loop, request, timeout_ms);
}

void xts_async_tcp_start(xts_async_loop *loop, xts_async_tcp_request *request,
                         xts_async_job *continuation, size_t handle,
                         const void *data, size_t length, bool write) {
  async_tcp_start_io(loop, request, continuation, handle, data, length, 0, write, NULL);
}

void xts_async_tcp_write_start(xts_async_loop *loop, xts_async_tcp_request *request,
                               xts_async_job *continuation, size_t handle,
                               const void *data, size_t length, size_t offset) {
  async_tcp_start_io(loop, request, continuation, handle, data, length, offset, true, NULL);
}

void xts_async_tcp_write_timeout_start(xts_async_loop *loop, xts_async_tcp_request *request,
                                       xts_async_job *continuation, size_t handle,
                                       const void *data, size_t length, size_t offset, uint32_t timeout_ms) {
  async_tcp_start_io(loop, request, continuation, handle, data, length, offset, true, &timeout_ms);
}

void xts_async_tcp_accept_start(xts_async_loop *loop, xts_async_tcp_request *request,
                                xts_async_job *continuation, size_t listener) {
  *request = (xts_async_tcp_request){
    .job = {.resume = async_tcp_resume}, .continuation = continuation,
    .handle = listener, .accept = true,
  };
  async_tcp_resume(loop, &request->job);
}

void xts_async_tcp_read_start(xts_async_loop *loop, xts_async_tcp_request *request,
                              xts_async_job *continuation, size_t stream,
                              void *data, size_t length, uint32_t timeout_ms) {
  async_tcp_start_io(loop, request, continuation, stream, data, length, 0, false, &timeout_ms);
}
