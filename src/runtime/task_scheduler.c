#ifndef _POSIX_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#endif
#ifdef __APPLE__
#ifndef _DARWIN_C_SOURCE
#define _DARWIN_C_SOURCE 1
#endif
#endif

#include "task_scheduler.h"

#include <errno.h>
#include <pthread.h>
#include <stdlib.h>
#include <time.h>

enum {
  XTS_TASK_NANOS_PER_SECOND = 1000000000,
  XTS_TASK_NANOS_PER_MILLISECOND = 1000000,
};

typedef struct {
  pthread_mutex_t lock;
  pthread_cond_t changed;
  xts_task_frame *ready_first;
  xts_task_frame *ready_last;
  xts_task_frame **timers;
  size_t timer_count, timer_capacity;
  uint64_t next_timer_order;
  size_t pending;
#ifdef XTS_PARALLEL_IO
  void (*park_io)(xts_task_frame *);
#endif
  bool persistent;
  bool closing;
  bool failed;
} xts_task_scheduler;

typedef struct {
  pthread_t thread;
  xts_task_scheduler *scheduler;
  size_t index;
} xts_task_worker;

struct xts_task_pool {
  xts_task_scheduler scheduler;
  xts_task_worker *workers;
  size_t count;
};

static _Thread_local size_t xts_current_worker = SIZE_MAX;

XTS_TASK_INTERNAL size_t xts_task_worker_index(void) {
  return xts_current_worker;
}

static bool task_now(uint64_t *result) {
  struct timespec now;
  if (clock_gettime(CLOCK_MONOTONIC, &now) != 0 || now.tv_sec < 0) return false;
  const uint64_t seconds = (uint64_t)now.tv_sec;
  const uint64_t nanoseconds = (uint64_t)now.tv_nsec;
  if (seconds > (UINT64_MAX - nanoseconds) / XTS_TASK_NANOS_PER_SECOND) return false;
  *result = seconds * XTS_TASK_NANOS_PER_SECOND + nanoseconds;
  return true;
}

// Queue and timer operations run under the scheduler lock once workers start.
static void task_ready(xts_task_scheduler *scheduler, xts_task_frame *frame) {
  frame->ready_next = NULL;
  if (scheduler->ready_last != NULL) scheduler->ready_last->ready_next = frame;
  else scheduler->ready_first = frame;
  scheduler->ready_last = frame;
}

static xts_task_frame *task_take_ready(xts_task_scheduler *scheduler) {
  xts_task_frame *frame = scheduler->ready_first;
  scheduler->ready_first = frame->ready_next;
  if (scheduler->ready_first == NULL) scheduler->ready_last = NULL;
  frame->ready_next = NULL;
  return frame;
}

static bool task_timer_precedes(const xts_task_frame *left, const xts_task_frame *right) {
  if (left->deadline != right->deadline) return left->deadline < right->deadline;
  return left->timer_order < right->timer_order;
}

static bool task_reserve_timer(xts_task_scheduler *scheduler) {
  if (scheduler->timer_count < scheduler->timer_capacity) return true;
  const size_t limit = SIZE_MAX / sizeof(*scheduler->timers);
  if (scheduler->timer_capacity >= limit) return false;
  size_t capacity = scheduler->timer_capacity;
  if (capacity == 0) capacity = 16;
  else capacity = capacity > limit / 2 ? limit : capacity * 2;
  xts_task_frame **heap = realloc(scheduler->timers, capacity * sizeof(*heap));
  if (heap == NULL) return false;
  scheduler->timers = heap;
  scheduler->timer_capacity = capacity;
  return true;
}

static void task_push_timer(xts_task_scheduler *scheduler, xts_task_frame *frame) {
  size_t index = scheduler->timer_count++;
  while (index > 0) {
    const size_t parent = (index - 1) / 2;
    if (!task_timer_precedes(frame, scheduler->timers[parent])) break;
    scheduler->timers[index] = scheduler->timers[parent];
    index = parent;
  }
  scheduler->timers[index] = frame;
}

static xts_task_frame *task_pop_timer(xts_task_scheduler *scheduler) {
  xts_task_frame *first = scheduler->timers[0];
  const size_t count = --scheduler->timer_count;
  xts_task_frame *last = scheduler->timers[count];
  if (count == 0) {
    scheduler->next_timer_order = 0;
    return first;
  }
  size_t index = 0;
  while (index < count / 2) {
    size_t child = index * 2 + 1;
    if (child + 1 < count && task_timer_precedes(scheduler->timers[child + 1], scheduler->timers[child])) ++child;
    if (!task_timer_precedes(scheduler->timers[child], last)) break;
    scheduler->timers[index] = scheduler->timers[child];
    index = child;
  }
  scheduler->timers[index] = last;
  return first;
}

static void task_fail(xts_task_scheduler *scheduler) {
  scheduler->failed = true;
  if (scheduler->persistent) {
    while (scheduler->ready_first != NULL) {
      xts_task_frame *frame = task_take_ready(scheduler);
      frame->complete(frame, false);
      --scheduler->pending;
    }
    while (scheduler->timer_count != 0) {
      xts_task_frame *frame = scheduler->timers[--scheduler->timer_count];
      frame->complete(frame, false);
      --scheduler->pending;
    }
  }
  pthread_cond_broadcast(&scheduler->changed);
}

static bool xts_task_suspend(xts_task_scheduler *scheduler, xts_task_frame *frame, xts_task_outcome outcome) {
  switch (outcome.action) {
    case XTS_TASK_DONE: break;
    case XTS_TASK_YIELD:
      task_ready(scheduler, frame);
      pthread_cond_signal(&scheduler->changed);
      return true;
#ifdef XTS_PARALLEL_IO
    case XTS_TASK_IO:
      // Publish only after resume has returned. The loop takes the same lock
      // before touching the frame or requeuing it. Pending remains unchanged.
      if (!scheduler->park_io) return false;
      scheduler->park_io(frame);
      return true;
#endif
    case XTS_TASK_SLEEP: {
      uint64_t now;
      if (outcome.milliseconds > UINT64_MAX / XTS_TASK_NANOS_PER_MILLISECOND ||
          !task_now(&now) || scheduler->next_timer_order == UINT64_MAX) break;
      const uint64_t delay = outcome.milliseconds * XTS_TASK_NANOS_PER_MILLISECOND;
      if (now > UINT64_MAX - delay || !task_reserve_timer(scheduler)) break;
      frame->deadline = now + delay;
      frame->timer_order = scheduler->next_timer_order++;
      task_push_timer(scheduler, frame);
      // Every idle worker may be waiting for a later deadline.
      if (scheduler->timers[0] == frame) pthread_cond_broadcast(&scheduler->changed);
      return true;
    }
  }
  return false;
}

static int task_wait_until(xts_task_scheduler *scheduler, uint64_t now, uint64_t deadline) {
#if defined(__APPLE__) || defined(_WIN32)
  const uint64_t nanos = deadline - now;
#else
  (void)now;
  const uint64_t nanos = deadline;
#endif
  const struct timespec wait = {
    .tv_sec = (time_t)(nanos / XTS_TASK_NANOS_PER_SECOND),
    .tv_nsec = (long)(nanos % XTS_TASK_NANOS_PER_SECOND),
  };
#if defined(__APPLE__) || defined(_WIN32)
  return pthread_cond_timedwait_relative_np(&scheduler->changed, &scheduler->lock, &wait);
#else
  return pthread_cond_timedwait(&scheduler->changed, &scheduler->lock, &wait);
#endif
}

static void *task_dispatch(void *context) {
  xts_task_worker *worker = context;
  xts_task_scheduler *scheduler = worker->scheduler;
  pthread_mutex_lock(&scheduler->lock);
  while (!scheduler->failed && (!scheduler->closing || scheduler->pending != 0)) {
    uint64_t now = 0;
    if (scheduler->timer_count != 0) {
      if (!task_now(&now)) {
        task_fail(scheduler);
        break;
      }
      while (scheduler->timer_count != 0 && scheduler->timers[0]->deadline <= now) {
        task_ready(scheduler, task_pop_timer(scheduler));
      }
    }
    if (scheduler->ready_first == NULL) {
      const int result = scheduler->timer_count == 0
        ? pthread_cond_wait(&scheduler->changed, &scheduler->lock)
        : task_wait_until(scheduler, now, scheduler->timers[0]->deadline);
      if (result != 0 && result != ETIMEDOUT) task_fail(scheduler);
      continue;
    }
    xts_task_frame *frame = task_take_ready(scheduler);
    if (scheduler->ready_first != NULL) pthread_cond_signal(&scheduler->changed);
    pthread_mutex_unlock(&scheduler->lock);

    xts_current_worker = worker->index;
    const xts_task_outcome outcome = frame->resume(frame);
    if (scheduler->persistent && outcome.action == XTS_TASK_DONE) {
      frame->complete(frame, true);
    }
    xts_current_worker = SIZE_MAX;

    pthread_mutex_lock(&scheduler->lock);
    if (outcome.action == XTS_TASK_DONE) {
      if (--scheduler->pending == 0 && scheduler->closing) pthread_cond_broadcast(&scheduler->changed);
    } else if (scheduler->failed || !xts_task_suspend(scheduler, frame, outcome)) {
      if (!scheduler->failed) task_fail(scheduler);
      if (scheduler->persistent) {
        --scheduler->pending;
        frame->complete(frame, false);
      }
    }
  }
  pthread_mutex_unlock(&scheduler->lock);
  return NULL;
}

static bool task_init_condition(pthread_cond_t *condition) {
#if defined(__APPLE__) || defined(_WIN32)
  return pthread_cond_init(condition, NULL) == 0;
#else
  pthread_condattr_t attributes;
  if (pthread_condattr_init(&attributes) != 0) return false;
  const bool ok = pthread_condattr_setclock(&attributes, CLOCK_MONOTONIC) == 0
    && pthread_cond_init(condition, &attributes) == 0;
  pthread_condattr_destroy(&attributes);
  return ok;
#endif
}

static size_t task_start_workers(xts_task_scheduler *scheduler, xts_task_worker *pool, size_t workers) {
  // Hold the gate until the whole pool exists, so partial startup runs no steps.
  pthread_mutex_lock(&scheduler->lock);
  size_t started = 0;
  while (started < workers) {
    pool[started].scheduler = scheduler;
    pool[started].index = started;
    if (pthread_create(&pool[started].thread, NULL, task_dispatch, &pool[started]) != 0) {
      task_fail(scheduler);
      break;
    }
    ++started;
  }
  pthread_mutex_unlock(&scheduler->lock);
  return started;
}

static void task_join_workers(xts_task_worker *pool, size_t workers) {
  for (size_t index = 0; index < workers; ++index) {
    // A failure to join one of our own joinable workers makes cleanup unsafe.
    if (pthread_join(pool[index].thread, NULL) != 0) abort();
  }
}

XTS_TASK_INTERNAL bool xts_task_scheduler_run(xts_task_frame **tasks, size_t task_count, size_t workers) {
  if (workers == 0 || xts_current_worker != SIZE_MAX) return false;
  if (task_count == 0) return true;
  if (tasks == NULL || task_count > SIZE_MAX / sizeof(*tasks) ||
      workers > SIZE_MAX / sizeof(xts_task_worker)) return false;

  xts_task_scheduler scheduler = {.timer_capacity = task_count, .pending = task_count, .closing = true};
  scheduler.timers = calloc(task_count, sizeof(*scheduler.timers));
  xts_task_worker *pool = calloc(workers, sizeof(*pool));
  if (scheduler.timers == NULL || pool == NULL) {
    free(scheduler.timers);
    free(pool);
    return false;
  }

  size_t claimed = 0;
  while (claimed < task_count) {
    xts_task_frame *frame = tasks[claimed];
    if (frame == NULL || frame->resume == NULL ||
        atomic_exchange_explicit(&frame->claimed, true, memory_order_acquire)) break;
    task_ready(&scheduler, frame);
    ++claimed;
  }
  bool ok = false;
  if (claimed == task_count && pthread_mutex_init(&scheduler.lock, NULL) == 0) {
    if (task_init_condition(&scheduler.changed)) {
      const size_t started = task_start_workers(&scheduler, pool, workers);
      task_join_workers(pool, started);
      ok = !scheduler.failed;
      pthread_cond_destroy(&scheduler.changed);
    }
    pthread_mutex_destroy(&scheduler.lock);
  }

  for (size_t index = 0; index < claimed; ++index) {
    tasks[index]->ready_next = NULL;
    atomic_store_explicit(&tasks[index]->claimed, false, memory_order_release);
  }
  free(pool);
  free(scheduler.timers);
  return ok;
}

XTS_TASK_INTERNAL xts_task_pool *xts_task_pool_open(size_t workers) {
  if (workers == 0 || workers > SIZE_MAX / sizeof(xts_task_worker)) return NULL;
  xts_task_pool *pool = calloc(1, sizeof(*pool));
  if (pool == NULL) return NULL;
  xts_task_scheduler *scheduler = &pool->scheduler;
  scheduler->persistent = true;
  pool->workers = calloc(workers, sizeof(*pool->workers));
  if (pool->workers != NULL && pthread_mutex_init(&scheduler->lock, NULL) == 0) {
    if (task_init_condition(&scheduler->changed)) {
      pool->count = task_start_workers(scheduler, pool->workers, workers);
      if (pool->count == workers) return pool;
      task_join_workers(pool->workers, pool->count);
      pthread_cond_destroy(&scheduler->changed);
    }
    pthread_mutex_destroy(&scheduler->lock);
  }
  free(pool->workers);
  free(pool);
  return NULL;
}

XTS_TASK_INTERNAL bool xts_task_pool_submit(xts_task_pool *pool, xts_task_frame *frame,
                                           void (*complete)(xts_task_frame *, bool)) {
  if (pool == NULL || frame == NULL || frame->resume == NULL || complete == NULL) return false;
  xts_task_scheduler *scheduler = &pool->scheduler;
  pthread_mutex_lock(&scheduler->lock);
  bool accepted = !scheduler->closing && !scheduler->failed && scheduler->pending < SIZE_MAX;
  if (accepted) accepted = !atomic_exchange_explicit(&frame->claimed, true, memory_order_acquire);
  if (accepted) {
    frame->complete = complete;
    task_ready(scheduler, frame);
    ++scheduler->pending;
    pthread_cond_signal(&scheduler->changed);
  }
  pthread_mutex_unlock(&scheduler->lock);
  return accepted;
}

XTS_TASK_INTERNAL bool xts_task_pool_close(xts_task_pool *pool) {
  if (pool == NULL) return true;
  xts_task_scheduler *scheduler = &pool->scheduler;
  pthread_mutex_lock(&scheduler->lock);
  scheduler->closing = true;
  pthread_cond_broadcast(&scheduler->changed);
  pthread_mutex_unlock(&scheduler->lock);
  task_join_workers(pool->workers, pool->count);
  const bool ok = !scheduler->failed;
  pthread_cond_destroy(&scheduler->changed);
  pthread_mutex_destroy(&scheduler->lock);
  free(scheduler->timers);
  free(pool->workers);
  free(pool);
  return ok;
}
