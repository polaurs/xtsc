// Drive the real loop and socket registry in a controlled order. Loopback may
// connect immediately, so race tests start just after registering a pending fd.
#include "net.c"
#include "async_tcp.c"
#include <assert.h>
#include <stdio.h>

static xts_async_loop loop;
static xts_net_scope scope;
static xts_async_tcp_request request;
static unsigned completions;
static uint8_t expected;

static void resumed(xts_async_loop *owner, xts_async_job *job) {
  assert(owner == &loop && job == request.continuation);
  assert(!request.job.owner && !request.deadline.owner);
  assert(!loop.watch_count && !loop.timer_count);
  assert(!request.stream && request.code == expected);
  ++completions;
}

static xts_async_job continuation = {.resume = resumed};

static xts_descriptor pending(uint32_t timeout) {
  xts_descriptor fd;
  size_t handle;
  assert(xts_net_open(AF_INET, SOCK_STREAM, 0, &fd) == XTS_NET_OK);
  assert(xts_tcp_set_nonblocking(fd) == 0);
  assert(xts_net_register(fd, XTS_NET_TCP_CONNECTING, true, &handle) == XTS_NET_OK);
  completions = 0;
  async_tcp_connect(&loop, &request, &continuation, handle, fd, XTS_NET_WOULD_BLOCK, &timeout);
  assert(completions == 0 && !request.stream);
  assert(!xts_net_find(handle, XTS_NET_TCP_STREAM));
  return fd;
}

static void drain(uint8_t code) {
  expected = code;
  assert(xts_async_run(&loop) && completions == 1);
  assert(!xts_net_find(request.handle, XTS_NET_TCP_CONNECTING));
  assert(xts_async_run(&loop) && completions == 1);
}

static void expire(bool ready) {
  xts_descriptor fd = pending(10000);
  assert(loop.timer_count == 1 && loop.watch_count == 1);
  assert(loop.descriptors[0].events == POLLOUT);
  if (ready) xts_async_wake_fd(&loop, fd);
  // Expire the only timer before the next iteration. If readiness is already
  // queued, it must still see that the deadline is due and retire the slot.
  request.deadline.link.timer.deadline = 0;
  drain(XTS_NET_TIMED_OUT);
}

static void reuse_slot(void) {
  pending(10000);
  const size_t stale = request.handle;
  assert(xts_net_close(stale, XTS_NET_TCP_CONNECTING) == XTS_NET_OK);
  size_t listener;
  uint32_t port;
  assert(xts_tcp_listen(UINT32_C(0x7f000001), 0, 1, &listener, &port) == XTS_NET_OK);
  assert(stale != listener && (stale & XTS_NET_SLOT_MASK) == (listener & XTS_NET_SLOT_MASK));
  drain(XTS_NET_CLOSED);
  assert(xts_tcp_close(listener, true) == XTS_NET_OK);
}

int main(void) {
  xts_enter_net_scope(&scope);
  xts_async_tcp_attach(&loop, &scope);
  for (unsigned i = 0; i < 32; ++i) {
    pending(0);
    drain(XTS_NET_TIMED_OUT);
    expire(false);
    expire(true);
    reuse_slot();
  }
  assert(scope.count == 1 && !scope.slots[0].handle);

  // Fail deadline registration after a successful watch. Neither a watcher
  // nor an unpublished stream may survive the failed submission.
  loop.next_order = UINT64_MAX;
  pending(100);
  assert(loop.failure && !loop.watch_count && !loop.timer_count);
  assert(!scope.slots[0].handle && !continuation.owner && completions == 0);
  xts_async_dispose(&loop);
  xts_async_tcp_attach(NULL, &scope);
  xts_leave_net_scope(&scope);
  puts("connect races passed");
}
