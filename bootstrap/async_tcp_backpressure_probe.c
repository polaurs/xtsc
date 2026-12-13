#include "async_tcp.h"
#include "net.c"

#include <assert.h>
#include <stdio.h>
#include <time.h>

// Older macOS bundles use int directly for socket descriptors.
#ifndef XTS_DESCRIPTOR_H
typedef int xts_descriptor;
#endif

static struct {
  xts_async_loop loop;
  xts_net_scope sockets;
  xts_async_tcp_request writer;
  xts_async_job timer, continuation;
  size_t peer, queued_bytes;
  bool timer_fired, resumed;
} state;

static const uint8_t payload[65536] = {0};

static void write_complete(xts_async_loop *loop, xts_async_job *job) {
  assert(loop == &state.loop && job == &state.continuation);
  assert(state.timer_fired);
  assert(state.writer.code == XTS_NET_OK);
  assert(state.writer.count > 0 && state.writer.count <= sizeof(payload));
  state.resumed = true;
}

static void drain_peer(xts_async_loop *loop, xts_async_job *job) {
  assert(loop == &state.loop && job == &state.timer);
  assert(state.writer.job.owner == loop && !state.resumed);
  state.timer_fired = true;
  const size_t before = state.queued_bytes;
  uint8_t buffer[8192];
  while (state.queued_bytes != 0) {
    const size_t capacity = state.queued_bytes < sizeof(buffer) ? state.queued_bytes : sizeof(buffer);
    size_t received;
    xts_descriptor descriptor;
    const uint8_t status = xts_tcp_try_io(state.peer, buffer, capacity, false, &received, &descriptor);
    if (status == XTS_NET_WOULD_BLOCK) break;
    assert(status == XTS_NET_OK && received > 0);
    state.queued_bytes -= received;
  }
  assert(state.queued_bytes < before);
}

#ifdef XTS_TEST_TCP_WRITE_DEADLINE
static void timeout_complete(xts_async_loop *loop, xts_async_job *job) {
  assert(job->owner == NULL && loop->watch_count == 0 && loop->timer_count == 0);
  assert(state.writer.code == XTS_NET_TIMED_OUT && state.writer.count == 0);
  assert(!state.resumed);
  state.resumed = true;
}

static void verify_timeout(size_t stream, uint32_t milliseconds) {
  xts_async_job resumed = {.resume = timeout_complete};
  xts_async_tcp_write_timeout_start(&state.loop, &state.writer, &resumed, stream,
                                    payload, sizeof(payload), 3, milliseconds);
  if (milliseconds == 0) {
    assert(state.writer.job.owner == NULL && state.writer.deadline.owner == NULL);
  } else {
    assert(state.writer.job.owner == &state.loop && state.writer.deadline.owner == &state.loop);
  }
  assert(!state.resumed && xts_async_run(&state.loop) && state.resumed);
  state.resumed = false;
}
#endif

int main(void) {
#ifndef _WIN32
  alarm(8);
#endif
  xts_enter_net_scope(&state.sockets);
  xts_async_tcp_attach(&state.loop, &state.sockets);
  const uint32_t loopback = UINT32_C(0x7f000001);
  uint32_t port;
  size_t listener, writer;
  assert(xts_tcp_listen(loopback, 0, 8, &listener, &port) == XTS_NET_OK);
  assert(xts_tcp_connect(loopback, port, &writer) == XTS_NET_OK);
  assert(xts_tcp_accept(listener, &state.peer) == XTS_NET_OK);
  const xts_descriptor writer_fd = xts_net_find(writer, XTS_NET_TCP_STREAM)->descriptor;
  const xts_descriptor peer_fd = xts_net_find(state.peer, XTS_NET_TCP_STREAM)->descriptor;
#ifdef _WIN32
  assert(!xts_net_find(writer, XTS_NET_TCP_STREAM)->nonblocking);
#else
  assert((fcntl(writer_fd, F_GETFL) & O_NONBLOCK) == 0);
#endif
  const int buffer_size = 4096;
  assert(setsockopt(writer_fd, SOL_SOCKET, SO_SNDBUF, (const char *)&buffer_size, sizeof(buffer_size)) == 0);
  assert(setsockopt(peer_fd, SOL_SOCKET, SO_RCVBUF, (const char *)&buffer_size, sizeof(buffer_size)) == 0);

  // A transient full send buffer can clear when an ACK arrives, even though
  // the receiving application has not read. Require sustained backpressure.
  enum { consecutive_waits = 30 };
  unsigned blocked = 0;
  xts_descriptor descriptor = -1;
  for (size_t attempt = 0; attempt < 2000; ++attempt) {
    size_t sent;
    const uint8_t status = xts_tcp_try_io(writer, payload, sizeof(payload), true, &sent, &descriptor);
    if (status == XTS_NET_WOULD_BLOCK) {
      if (++blocked == consecutive_waits) break;
      const struct timespec wait = {.tv_nsec = 15000000};
      assert(nanosleep(&wait, NULL) == 0);
    } else {
      assert(status == XTS_NET_OK && sent > 0 && descriptor == -1);
      state.queued_bytes += sent;
      blocked = 0;
    }
  }
  assert(blocked == consecutive_waits && state.queued_bytes > 0 && descriptor == writer_fd);
#ifdef _WIN32
  assert(xts_net_find(writer, XTS_NET_TCP_STREAM)->nonblocking);
#else
  assert((fcntl(writer_fd, F_GETFL) & O_NONBLOCK) != 0);
#endif

#ifdef XTS_TEST_TCP_WRITE_DEADLINE
  verify_timeout(writer, 0);
  verify_timeout(writer, 30);
#endif

  state.timer.resume = drain_peer;
  state.continuation.resume = write_complete;
  xts_async_tcp_start(&state.loop, &state.writer, &state.continuation, writer, payload, sizeof(payload), true);
  assert(state.writer.job.owner == &state.loop && state.continuation.owner == NULL);
  assert(xts_async_after(&state.loop, &state.timer, 5));
  assert(xts_async_run(&state.loop));
  assert(state.timer_fired && state.resumed);

  xts_async_dispose(&state.loop);
  xts_async_tcp_attach(NULL, &state.sockets);
  xts_leave_net_scope(&state.sockets);
  puts("TCP send backpressure waits for POLLOUT while a timer drains the peer");
}
