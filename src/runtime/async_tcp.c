#include "async_tcp.h"

static void async_tcp_retire(void *context, xts_descriptor descriptor) {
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
  if (request->operation == XTS_TCP_CONNECT) {
    // Detach before retiring the descriptor so its close hook cannot wake us.
    xts_async_cancel(loop, &request->job);
    async_tcp_complete(loop, request, xts_tcp_finish_connect(request->handle, true));
  } else {
    async_tcp_complete(loop, request, xts_tcp_io_timeout_status(request->handle));
  }
}

static void async_tcp_timeout(xts_async_loop *loop, xts_async_job *job) {
  xts_async_tcp_request *request = (xts_async_tcp_request *)((char *)job - offsetof(xts_async_tcp_request, deadline));
  async_tcp_expire(loop, request);
}

static void async_tcp_wait(xts_async_loop *loop, xts_async_tcp_request *request,
                           xts_descriptor descriptor, const uint32_t *timeout_ms) {
  if (timeout_ms != NULL && *timeout_ms == 0) {
    async_tcp_expire(loop, request);
    return;
  }
  const bool connecting = request->operation == XTS_TCP_CONNECT;
  const bool writing = request->operation == XTS_TCP_WRITE;
  if (!xts_async_watch(loop, &request->job, descriptor, writing || connecting)) {
    loop->failure = "could not wait for TCP readiness";
  } else if (timeout_ms != NULL && !xts_async_after(loop, &request->deadline, *timeout_ms)) {
    xts_async_cancel(loop, &request->job);
    loop->failure = connecting ? "could not schedule TCP connect timeout" :
                    writing ? "could not schedule TCP write timeout" : "could not schedule TCP read timeout";
  } else {
    return;
  }
  if (connecting) xts_tcp_finish_connect(request->handle, true);
}

static void async_tcp_attempt(xts_async_loop *loop, xts_async_tcp_request *request, const uint32_t *timeout_ms) {
  // The event loop may observe readiness and expiry in one turn. Once the
  // deadline is due, avoid transferring bytes even if readiness queued first.
  if (request->deadline.owner == loop && request->deadline.queue_slot == 0) {
    async_tcp_expire(loop, request);
    return;
  }

  xts_descriptor descriptor;
  uint8_t code;
  if (request->operation == XTS_TCP_CONNECT) {
    code = xts_tcp_finish_connect(request->handle, false);
    if (code == 0) request->stream = request->handle;
    async_tcp_complete(loop, request, code);
    return;
  }
  if (request->operation == XTS_TCP_ACCEPT) {
    code = xts_tcp_try_accept(request->handle, &request->stream, &descriptor);
  } else if (request->operation == XTS_TCP_WRITE) {
    code = xts_tcp_try_write(request->handle, request->data, request->length, request->offset,
                             &request->count, &descriptor);
  } else {
    code = xts_tcp_try_io(request->handle, request->data, request->length, false, &request->count, &descriptor);
  }
  if (descriptor < 0) {
    async_tcp_complete(loop, request, code);
    return;
  }
  async_tcp_wait(loop, request, descriptor, timeout_ms);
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
    .data = data, .handle = handle, .length = length, .offset = offset,
    .operation = write ? XTS_TCP_WRITE : XTS_TCP_READ,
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
    .handle = listener, .operation = XTS_TCP_ACCEPT,
  };
  async_tcp_resume(loop, &request->job);
}

static void async_tcp_connect(xts_async_loop *loop, xts_async_tcp_request *request,
                              xts_async_job *continuation, size_t handle, xts_descriptor descriptor,
                              uint8_t code, const uint32_t *timeout_ms) {
  *request = (xts_async_tcp_request){
    .job = {.resume = async_tcp_resume}, .deadline = {.resume = async_tcp_timeout},
    .continuation = continuation, .handle = handle, .operation = XTS_TCP_CONNECT,
  };
  if (descriptor < 0) {
    if (code == 0) request->stream = handle;
    async_tcp_complete(loop, request, code);
  } else {
    async_tcp_wait(loop, request, descriptor, timeout_ms);
  }
}

void xts_async_tcp_connect_start(xts_async_loop *loop, xts_async_tcp_request *request,
                                 xts_async_job *continuation, uint8_t a, uint8_t b, uint8_t c,
                                 uint8_t d, uint32_t port, const uint32_t *timeout_ms) {
  const uint32_t address = ((uint32_t)a << 24) | ((uint32_t)b << 16) | ((uint32_t)c << 8) | d;
  size_t handle = 0;
  xts_descriptor descriptor;
  const uint8_t code = xts_tcp_try_connect(address, port, &handle, &descriptor);
  async_tcp_connect(loop, request, continuation, handle, descriptor, code, timeout_ms);
}

void xts_async_tcp_connect_v6_start(xts_async_loop *loop, xts_async_tcp_request *request,
                                    xts_async_job *continuation, const uint16_t *address, size_t length,
                                    uint32_t port, uint32_t scope_id, const uint32_t *timeout_ms) {
  size_t handle = 0;
  xts_descriptor descriptor;
  const uint8_t code = xts_tcp_try_connect_v6(address, length, port, scope_id, &handle, &descriptor);
  async_tcp_connect(loop, request, continuation, handle, descriptor, code, timeout_ms);
}

void xts_async_tcp_read_start(xts_async_loop *loop, xts_async_tcp_request *request,
                              xts_async_job *continuation, size_t stream,
                              void *data, size_t length, uint32_t timeout_ms) {
  async_tcp_start_io(loop, request, continuation, stream, data, length, 0, false, &timeout_ms);
}
