#ifndef XTS_PARALLEL_TASK_H
#define XTS_PARALLEL_TASK_H

#include "async_loop.h"

#if defined(XTS_TASK_TCP) || defined(XTS_TASK_FILES)
#define XTS_PARALLEL_IO 1
typedef struct xts_parallel_io xts_parallel_io;
#endif

#define XTS_EMBED_TASK_SCHEDULER 1
#include "task_scheduler.h"
#undef XTS_EMBED_TASK_SCHEDULER

typedef struct xts_parallel_task xts_parallel_task;

// A generated task frame starts with this header and owns its scalar arguments.
// Workers exclusively write result. The waiting loop acquires it before resume.
struct xts_parallel_task {
  xts_task_frame frame;
  xts_async_result result;
  xts_parallel_scope *scope;
  xts_parallel_task **handle_link;
  xts_parallel_task *handle_next, *waiting_next;
  xts_async_job *waiter;
  atomic_uint state, owners;
#ifdef XTS_PARALLEL_IO
  xts_parallel_io *io;
#endif
};

#ifdef XTS_SPLIT_RUNTIME_STATE
#define XTS_PARALLEL_INTERNAL __attribute__((visibility("hidden")))
#else
#define XTS_PARALLEL_INTERNAL static __attribute__((unused))
#endif

// Only the loop thread may call these functions. Close joins all work,
// detaches the completion watch and records a pool failure in loop->failure
// before the caller disposes the async loop.
XTS_PARALLEL_INTERNAL bool xts_parallel_open(xts_async_loop *loop);
XTS_PARALLEL_INTERNAL void xts_parallel_close(xts_async_loop *loop);
XTS_PARALLEL_INTERNAL void *xts_parallel_allocate(xts_async_loop *loop, size_t size);
XTS_PARALLEL_INTERNAL bool xts_parallel_submit(xts_async_loop *loop, xts_parallel_task *task);
XTS_PARALLEL_INTERNAL bool xts_parallel_wait(xts_parallel_task *task, xts_async_loop *loop,
                                            xts_async_job *waiter);
// Release the local handle after its final use or scope exit. A submitted job
// keeps its own ownership until its completion callback finishes notifying.
XTS_PARALLEL_INTERNAL void xts_parallel_release(xts_parallel_task **slot);

#ifdef XTS_PARALLEL_IO
// Only tasks that await a transfer reserve this bridge, reused across awaits.
struct xts_parallel_io {
  xts_async_job done;
  xts_parallel_io *previous, *next;
  xts_parallel_task *task;
  void *request, *data;
  size_t handle, capacity, option;
  uint32_t timeout;
  bool file, writing, timed;
};

XTS_PARALLEL_INTERNAL xts_task_outcome xts_parallel_transfer(
  xts_parallel_task *task, xts_parallel_io *io, void *request, bool file,
  size_t handle, void *data, size_t capacity, bool writing, size_t option,
  bool timed, uint32_t timeout);
#endif

#ifdef XTS_TASK_FILES
#include "fs_stream.h"
typedef struct xts_async_file_request {
  xts_task_frame frame;
  struct xts_async_file_request *next;
  xts_parallel_scope *scope;
  xts_async_job *continuation;
  xts_file_stream *stream;
  void *data;
  size_t length, count;
  uint8_t code;
  atomic_bool done;
} xts_async_file_request;

XTS_PARALLEL_INTERNAL void xts_async_file_start(xts_async_loop *loop, xts_async_file_request *request,
  xts_async_job *continuation, size_t handle, void *data, size_t capacity, bool writing, size_t length);
#endif

#endif
