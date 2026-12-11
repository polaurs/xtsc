#ifndef XTS_ASYNC_TCP_H
#define XTS_ASYNC_TCP_H

#include "async_loop.h"
#include "net_scope.h"

// Embed one zero-initialized request per task with a TCP await. The task and
// buffer must stay alive and at stable addresses until the await resumes.
typedef struct {
  xts_async_job job;
  xts_async_job deadline;
  xts_async_job *continuation;
  const void *data;
  size_t handle;
  size_t length;
  size_t offset;
  size_t count;
  size_t accepted;
  uint8_t code;
  bool write;
  bool accept;
} xts_async_tcp_request;

// Pass NULL to detach the hook before the loop leaves scope.
XTS_NET_INTERNAL void xts_async_tcp_attach(xts_async_loop *loop, xts_net_scope *scope);
XTS_NET_INTERNAL void xts_async_tcp_start(xts_async_loop *loop, xts_async_tcp_request *request,
                                         xts_async_job *continuation, size_t handle,
                                         const void *data, size_t length, bool write);
// The resulting count is relative to offset. Offset equal to length writes
// no bytes, and an offset beyond the buffer is an invalid argument.
XTS_NET_INTERNAL void xts_async_tcp_write_start(xts_async_loop *loop, xts_async_tcp_request *request,
                                               xts_async_job *continuation, size_t handle,
                                               const void *data, size_t length, size_t offset);
// A pending write shares one deadline across all readiness retries. A timeout
// of zero still makes one nonblocking attempt.
XTS_NET_INTERNAL void xts_async_tcp_write_timeout_start(xts_async_loop *loop, xts_async_tcp_request *request,
                                                       xts_async_job *continuation, size_t handle,
                                                       const void *data, size_t length, size_t offset,
                                                       uint32_t timeout_ms);
XTS_NET_INTERNAL void xts_async_tcp_accept_start(xts_async_loop *loop, xts_async_tcp_request *request,
                                                xts_async_job *continuation, size_t listener);
// A timeout of zero still makes one nonblocking attempt. A pending read
// shares one deadline across all readiness retries.
XTS_NET_INTERNAL void xts_async_tcp_read_start(xts_async_loop *loop, xts_async_tcp_request *request,
                                              xts_async_job *continuation, size_t stream,
                                              void *data, size_t length, uint32_t timeout_ms);

#endif
