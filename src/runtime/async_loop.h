#ifndef XTS_ASYNC_LOOP_H
#define XTS_ASYNC_LOOP_H

#include "descriptor.h"
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct xts_async_loop xts_async_loop;
typedef struct xts_async_job xts_async_job;
typedef void (*xts_async_resume)(xts_async_loop *, xts_async_job *);
typedef struct xts_async_task xts_async_task;
typedef struct xts_parallel_scope xts_parallel_scope;
struct pollfd;

// Generated code zero-initializes a job and sets resume. A linked job must stay
// at a stable address. All other fields are runtime-owned.
struct xts_async_job {
  xts_async_resume resume;
  xts_async_loop *owner;
  // Positive for timers, negative for watches and zero for the ready queue.
  ptrdiff_t queue_slot;
  short revents;
  union {
    struct { xts_async_job *previous, *next; } ready;
    struct { uint64_t deadline, order; } timer;
  } link;
};

// Generated frames start with this header. Each child writes to its own result
// slot. The last child to finish queues the caller. The root frame lives in main.
struct xts_async_task {
  xts_async_job job;
  xts_async_task *parent;
  void *result;
  size_t next;
  xts_async_task *live_previous, *live_next;
  size_t pending_children;
  size_t size;
};

typedef union {
  bool v2;
  double v3;
  uint8_t v5;
  uint32_t v6;
  int32_t v7;
  size_t v8;
} xts_async_result;

struct xts_async_loop {
  xts_async_job *ready_first, *ready_last;
  xts_async_job **timers;
  size_t timer_count, timer_capacity;
  uint64_t next_order;
  struct pollfd *descriptors;
  xts_async_job **watchers;
  size_t watch_count, watch_capacity;
  bool running;
  xts_async_task *children;
  struct xts_frame_buffer *buffers;
  xts_parallel_scope *parallel;
  void *http_state;
  void (*release_http)(xts_async_loop *);
  const char *failure;
};

// A loop is zero-initialized or initialized once before use. It must stay at a
// stable address while running or holding jobs. Each loop and its jobs are used
// by one thread at a time. Submission never calls resume inline.
void xts_async_init(xts_async_loop *loop);
bool xts_async_post(xts_async_loop *loop, xts_async_job *job);
bool xts_async_after(xts_async_loop *loop, xts_async_job *job, uint32_t delay_ms);

// A watch is one-shot. Readiness, hangup and errors queue the job for retry.
// Wake watches before a managed descriptor can be reused to let each job
// detect its closed handle. The descriptor remains owned by its caller.
bool xts_async_watch(xts_async_loop *loop, xts_async_job *job, xts_descriptor descriptor, bool write);
bool xts_async_watch_events(xts_async_loop *loop, xts_async_job *job, xts_descriptor descriptor, short events);
void xts_async_wake_fd(xts_async_loop *loop, xts_descriptor descriptor);

// Dispatch children through the loop so nested awaits do not grow the C stack.
// Register all children before returning to the loop to await them together.
void *xts_async_spawn(xts_async_loop *loop, xts_async_task *parent, void *result,
                      size_t size, xts_async_resume resume);
void xts_async_finish(xts_async_loop *loop, xts_async_task *task);

// Cancel detaches one pending job. Dispose detaches every pending job and frees
// loop storage and frames from xts_async_spawn. Neither calls resume or frees
// independently owned jobs. Dispose during run is ignored.
bool xts_async_cancel(xts_async_loop *loop, xts_async_job *job);
void xts_async_dispose(xts_async_loop *loop);

// Run until drained. Before dispatch, due timers join the back of the ready
// queue in deadline and submission order. Socket readiness shares that queue.
// A job detaches before resume, which may free or resubmit it. Reentrant run and
// clock/wait failures return false. Pending jobs remain linked for retry,
// cancellation or disposal.
bool xts_async_run(xts_async_loop *loop);

#endif
