#ifndef XTS_TASK_SCHEDULER_H
#define XTS_TASK_SCHEDULER_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdatomic.h>

typedef enum {
  XTS_TASK_DONE,
  XTS_TASK_YIELD,
  XTS_TASK_SLEEP,
#ifdef XTS_PARALLEL_IO
  XTS_TASK_IO,
#endif
} xts_task_action;

typedef struct {
  xts_task_action action;
  uint64_t milliseconds;
} xts_task_outcome;

typedef struct xts_task_frame xts_task_frame;
typedef struct xts_task_pool xts_task_pool;

// Zero-initialize the frame once, then set resume. All remaining fields belong
// to the scheduler. A resume may run on a different worker from the last one.
struct xts_task_frame {
  xts_task_outcome (*resume)(xts_task_frame *);
  atomic_bool claimed;
  xts_task_frame *ready_next;
  uint64_t deadline, timer_order;
  void (*complete)(xts_task_frame *, bool);
};

// Run a finite scope of distinct, caller-owned frames on a fixed worker pool.
// The array and frames must stay alive and unchanged by the caller until this
// returns. Callbacks may mutate their payload, but never keep pointers to a
// worker's stack across steps. No callbacks start unless all workers start.
// On an invalid callback outcome, any running steps finish before this returns
// false. Frames may be reused after return. Nested runs from a step are invalid.
#ifdef XTS_EMBED_TASK_SCHEDULER
#define XTS_TASK_INTERNAL static __attribute__((unused))
#else
#define XTS_TASK_INTERNAL
#endif

XTS_TASK_INTERNAL bool xts_task_scheduler_run(xts_task_frame **tasks, size_t task_count, size_t workers);

// The owning thread opens, submits to, and closes the pool. A frame can be
// submitted once. It may yield or sleep and resume on another thread, then
// receives one final callback, which may free it. The callback must not
// reenter the pool. Failed and abandoned steps report false. Rejected
// submissions stay caller-owned. Close joins workers and reports pool failure.
XTS_TASK_INTERNAL xts_task_pool *xts_task_pool_open(size_t workers);
XTS_TASK_INTERNAL bool xts_task_pool_submit(xts_task_pool *pool, xts_task_frame *frame,
                                          void (*complete)(xts_task_frame *, bool));
XTS_TASK_INTERNAL bool xts_task_pool_close(xts_task_pool *pool);

// Worker indices are local to a run. SIZE_MAX means outside an executing step.
XTS_TASK_INTERNAL size_t xts_task_worker_index(void);

#endif
