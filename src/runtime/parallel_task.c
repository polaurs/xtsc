#include "parallel_task.h"
#include "task_scheduler.c"

#ifdef _WIN32
#include <windows.h>
#else
#include <fcntl.h>
#include <unistd.h>
#endif

enum {
  XTS_PARALLEL_UNSUBMITTED,
  XTS_PARALLEL_RUNNING,
  XTS_PARALLEL_WAITING,
  XTS_PARALLEL_DONE,
  XTS_PARALLEL_FAILED,
};

struct xts_parallel_scope {
  xts_async_job completion;
  xts_task_pool *pool;
  xts_parallel_task *handles, *waiting;
  size_t workers;
#ifndef _WIN32
  int signals[2];
#endif
};

static size_t parallel_worker_count(void) {
  const char *setting = getenv("XTS_TASK_WORKERS");
  if (setting == NULL) {
#ifdef _WIN32
    const long available = GetActiveProcessorCount(ALL_PROCESSOR_GROUPS);
#else
    const long available = sysconf(_SC_NPROCESSORS_ONLN);
#endif
    if (available < 1) return 1;
    return available > 8 ? 8 : (size_t)available;
  }
  size_t count = 0;
  for (; *setting != '\0'; ++setting) {
    if (*setting < '0' || *setting > '9') return 0;
    count = count * 10 + (size_t)(*setting - '0');
    if (count > 64) return 0;
  }
  return count;
}

#ifndef _WIN32
static bool parallel_signal_flags(int fd) {
  return fcntl(fd, F_SETFD, FD_CLOEXEC) != -1 && fcntl(fd, F_SETFL, O_NONBLOCK) != -1;
}

#endif
static void parallel_drop(xts_parallel_task *task) {
  if (atomic_fetch_sub_explicit(&task->owners, 1, memory_order_acq_rel) == 1) free(task);
}

static void parallel_notify(xts_task_frame *frame, bool success) {
  xts_parallel_task *task = (xts_parallel_task *)frame;
  const unsigned state = atomic_exchange_explicit(&task->state,
    success ? XTS_PARALLEL_DONE : XTS_PARALLEL_FAILED, memory_order_release);
#ifdef _WIN32
  (void)state;
#else
  if (state == XTS_PARALLEL_WAITING) {
    const char byte = 0;
    ssize_t written;
    do {
      written = write(task->scope->signals[1], &byte, 1);
    } while (written == -1 && errno == EINTR);
    // A full pipe already has a wakeup pending. Both endpoints remain open
    // until the owning loop has joined every worker.
    if (written != 1 && !(written == -1 && (errno == EAGAIN || errno == EWOULDBLOCK))) abort();
  }
#endif
  parallel_drop(task);
}

static bool parallel_arm(xts_async_loop *loop, xts_parallel_scope *scope) {
  return scope->completion.owner == loop ||
#ifdef _WIN32
    // WSAPoll only accepts sockets. Recheck the atomic task states while there are waiters.
    xts_async_after(loop, &scope->completion, 1);
#else
    xts_async_watch(loop, &scope->completion, scope->signals[0], false);
#endif
}

static void parallel_resume_waiters(xts_async_loop *loop, xts_async_job *job) {
  xts_parallel_scope *scope = (xts_parallel_scope *)job;
#ifndef _WIN32
  char bytes[256];
  ssize_t drained;
  do {
    drained = read(scope->signals[0], bytes, sizeof(bytes));
  } while (drained > 0 || (drained == -1 && errno == EINTR));
  if (drained != -1 || (errno != EAGAIN && errno != EWOULDBLOCK)) {
    loop->failure = "could not read task completion";
    return;
  }

#endif
  xts_parallel_task **link = &scope->waiting;
  while (*link != NULL) {
    xts_parallel_task *task = *link;
    const unsigned state = atomic_load_explicit(&task->state, memory_order_acquire);
    if (state == XTS_PARALLEL_WAITING) {
      link = &task->waiting_next;
      continue;
    }
    *link = task->waiting_next;
    task->waiting_next = NULL;
    xts_async_job *waiter = task->waiter;
    task->waiter = NULL;
    if (state != XTS_PARALLEL_DONE || !xts_async_post(loop, waiter)) {
      loop->failure = "could not resume task waiter";
      return;
    }
  }
  if (scope->waiting != NULL && !parallel_arm(loop, scope)) {
    loop->failure = "could not watch task completion";
  }
}

XTS_PARALLEL_INTERNAL bool xts_parallel_open(xts_async_loop *loop) {
  if (loop == NULL || loop->parallel != NULL) return false;
  const size_t workers = parallel_worker_count();
  if (workers == 0) return false;
  xts_parallel_scope *scope = calloc(1, sizeof(*scope));
  if (scope == NULL) return false;
#ifndef _WIN32
  if (pipe(scope->signals) != 0) {
    free(scope);
    return false;
  }
  if (!parallel_signal_flags(scope->signals[0]) || !parallel_signal_flags(scope->signals[1])) {
    close(scope->signals[0]);
    close(scope->signals[1]);
    free(scope);
    return false;
  }
#endif
  scope->workers = workers;
  scope->completion.resume = parallel_resume_waiters;
  loop->parallel = scope;
  return true;
}

XTS_PARALLEL_INTERNAL void *xts_parallel_allocate(xts_async_loop *loop, size_t size) {
  xts_parallel_scope *scope = loop == NULL ? NULL : loop->parallel;
  if (scope == NULL || size < sizeof(xts_parallel_task)) return NULL;
  xts_parallel_task *task = calloc(1, size);
  if (task == NULL) return NULL;
  atomic_init(&task->frame.claimed, false);
  atomic_init(&task->state, XTS_PARALLEL_UNSUBMITTED);
  atomic_init(&task->owners, 1);
  task->scope = scope;
  task->handle_next = scope->handles;
  task->handle_link = &scope->handles;
  if (scope->handles != NULL) scope->handles->handle_link = &task->handle_next;
  scope->handles = task;
  return task;
}

XTS_PARALLEL_INTERNAL bool xts_parallel_submit(xts_async_loop *loop, xts_parallel_task *task) {
  xts_parallel_scope *scope = loop == NULL ? NULL : loop->parallel;
  if (scope == NULL || task == NULL || task->scope != scope || task->frame.resume == NULL ||
      atomic_load_explicit(&task->state, memory_order_relaxed) != XTS_PARALLEL_UNSUBMITTED) return false;
  if (scope->pool == NULL) scope->pool = xts_task_pool_open(scope->workers);
  if (scope->pool == NULL) return false;
  atomic_store_explicit(&task->owners, 2, memory_order_relaxed);
  atomic_store_explicit(&task->state, XTS_PARALLEL_RUNNING, memory_order_relaxed);
  if (xts_task_pool_submit(scope->pool, &task->frame, parallel_notify)) return true;
  atomic_store_explicit(&task->state, XTS_PARALLEL_UNSUBMITTED, memory_order_relaxed);
  parallel_drop(task);
  return false;
}

XTS_PARALLEL_INTERNAL bool xts_parallel_wait(xts_parallel_task *task, xts_async_loop *loop,
                                            xts_async_job *waiter) {
  xts_parallel_scope *scope = loop == NULL ? NULL : loop->parallel;
  if (scope == NULL || task == NULL || task->scope != scope || waiter == NULL ||
      waiter->owner != NULL) return false;
  unsigned state = XTS_PARALLEL_RUNNING;
  if (!atomic_compare_exchange_strong_explicit(&task->state, &state, XTS_PARALLEL_WAITING,
      memory_order_acquire, memory_order_acquire)) {
    return state == XTS_PARALLEL_DONE && xts_async_post(loop, waiter);
  }

  task->waiter = waiter;
  task->waiting_next = scope->waiting;
  scope->waiting = task;
  return parallel_arm(loop, scope);
}

XTS_PARALLEL_INTERNAL void xts_parallel_release(xts_parallel_task **slot) {
  if (slot == NULL || *slot == NULL) return;
  xts_parallel_task *task = *slot;
  *slot = NULL;
  *task->handle_link = task->handle_next;
  if (task->handle_next != NULL) task->handle_next->handle_link = task->handle_link;
  parallel_drop(task);
}

XTS_PARALLEL_INTERNAL void xts_parallel_close(xts_async_loop *loop) {
  if (loop == NULL || loop->parallel == NULL) return;
  xts_parallel_scope *scope = loop->parallel;
  xts_async_cancel(loop, &scope->completion);
  if (!xts_task_pool_close(scope->pool) && loop->failure == NULL) {
    loop->failure = "task scheduler failed";
  }
#ifndef _WIN32
  close(scope->signals[0]);
  close(scope->signals[1]);
#endif
  while (scope->handles != NULL) {
    xts_parallel_task *task = scope->handles;
    scope->handles = task->handle_next;
    parallel_drop(task);
  }
  free(scope);
  loop->parallel = NULL;
}
