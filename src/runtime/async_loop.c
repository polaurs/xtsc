#ifndef _POSIX_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#endif

#include "async_loop.h"

#include <errno.h>
#include <limits.h>
#ifdef _WIN32
#include <winsock2.h>
typedef ULONG nfds_t;
#else
#include <poll.h>
#endif
#include <stdlib.h>
#include <time.h>

enum { XTS_NANOS_PER_SECOND = 1000000000, XTS_NANOS_PER_MILLISECOND = 1000000 };
enum { XTS_ASYNC_POLL_DISPATCH_LIMIT = 64 };

static bool async_now(uint64_t *result) {
  struct timespec now;
  if (clock_gettime(CLOCK_MONOTONIC, &now) != 0) return false;
  const uint64_t seconds = (uint64_t)now.tv_sec;
  const uint64_t nanos = (uint64_t)now.tv_nsec;
  if (seconds > (UINT64_MAX - nanos) / XTS_NANOS_PER_SECOND) return false;
  *result = seconds * XTS_NANOS_PER_SECOND + nanos;
  return true;
}

static void enqueue_job(xts_async_loop *loop, xts_async_job *job) {
  job->owner = loop;
  job->queue_slot = 0;
  job->link.ready.previous = loop->ready_last;
  job->link.ready.next = NULL;
  if (loop->ready_last != NULL) loop->ready_last->link.ready.next = job;
  else loop->ready_first = job;
  loop->ready_last = job;
}

static void detach_job(xts_async_job *job) {
  job->owner = NULL;
  job->queue_slot = 0;
  job->link.ready.previous = NULL;
  job->link.ready.next = NULL;
}

static void remove_ready(xts_async_loop *loop, xts_async_job *job) {
  xts_async_job *previous = job->link.ready.previous;
  xts_async_job *next = job->link.ready.next;
  if (previous != NULL) previous->link.ready.next = next;
  else loop->ready_first = next;
  if (next != NULL) next->link.ready.previous = previous;
  else loop->ready_last = previous;
  detach_job(job);
}

static bool timer_precedes(const xts_async_job *left, const xts_async_job *right) {
  if (left->link.timer.deadline != right->link.timer.deadline) {
    return left->link.timer.deadline < right->link.timer.deadline;
  }
  return left->link.timer.order < right->link.timer.order;
}

static void place_timer(xts_async_loop *loop, size_t index, xts_async_job *job) {
  loop->timers[index] = job;
  job->queue_slot = (ptrdiff_t)(index + 1);
}

static void sift_timer_up(xts_async_loop *loop, size_t index, xts_async_job *job) {
  while (index > 0) {
    size_t parent = (index - 1) / 2;
    if (!timer_precedes(job, loop->timers[parent])) break;
    place_timer(loop, index, loop->timers[parent]);
    index = parent;
  }
  place_timer(loop, index, job);
}

static void sift_timer_down(xts_async_loop *loop, size_t index, xts_async_job *job) {
  while (index < loop->timer_count / 2) {
    size_t child = index * 2 + 1;
    if (child + 1 < loop->timer_count && timer_precedes(loop->timers[child + 1], loop->timers[child])) {
      ++child;
    }
    if (!timer_precedes(loop->timers[child], job)) break;
    place_timer(loop, index, loop->timers[child]);
    index = child;
  }
  place_timer(loop, index, job);
}

static void remove_timer(xts_async_loop *loop, size_t index) {
  xts_async_job *removed = loop->timers[index];
  const size_t last = --loop->timer_count;
  xts_async_job *replacement = loop->timers[last];
  loop->timers[last] = NULL;
  if (index < last) {
    if (index > 0 && timer_precedes(replacement, loop->timers[(index - 1) / 2])) {
      sift_timer_up(loop, index, replacement);
    } else {
      sift_timer_down(loop, index, replacement);
    }
  }
  if (last == 0) loop->next_order = 0;
  detach_job(removed);
}

static bool reserve_timer(xts_async_loop *loop) {
  if (loop->timer_count < loop->timer_capacity) return true;
  const size_t maximum = SIZE_MAX / sizeof(*loop->timers);
  const size_t old = loop->timer_capacity;
  if (old == maximum) return false;
  size_t capacity = old == 0 ? 8 : old * 2;
  if (old > maximum / 2) capacity = maximum;
  xts_async_job **timers = realloc(loop->timers, capacity * sizeof(*timers));
  if (timers == NULL) return false;
  loop->timers = timers;
  loop->timer_capacity = capacity;
  return true;
}

void xts_async_init(xts_async_loop *loop) {
  *loop = (xts_async_loop){0};
}

bool xts_async_post(xts_async_loop *loop, xts_async_job *job) {
  if (loop == NULL || job == NULL || job->resume == NULL || job->owner != NULL) return false;
  enqueue_job(loop, job);
  return true;
}

bool xts_async_after(xts_async_loop *loop, xts_async_job *job, uint32_t delay_ms) {
  if (loop == NULL || job == NULL || job->resume == NULL || job->owner != NULL) return false;
  const uint64_t delay = (uint64_t)delay_ms * XTS_NANOS_PER_MILLISECOND;
  uint64_t now;
  if (loop->next_order == UINT64_MAX || !async_now(&now) || now > UINT64_MAX - delay || !reserve_timer(loop)) {
    return false;
  }
  job->owner = loop;
  job->link.timer.deadline = now + delay;
  job->link.timer.order = loop->next_order++;
  sift_timer_up(loop, loop->timer_count++, job);
  return true;
}

static bool reserve_watch(xts_async_loop *loop) {
  if (loop->watch_count < loop->watch_capacity) return true;
  // poll takes nfds_t and reports its ready count as int.
  size_t maximum = (size_t)(nfds_t)-1;
  if (maximum > INT_MAX) maximum = INT_MAX;
  if (maximum > SIZE_MAX / sizeof(*loop->watchers)) maximum = SIZE_MAX / sizeof(*loop->watchers);
  if (maximum > SIZE_MAX / sizeof(*loop->descriptors)) maximum = SIZE_MAX / sizeof(*loop->descriptors);
  const size_t old = loop->watch_capacity;
  if (old == maximum) return false;
  size_t capacity = old == 0 ? 8 : old * 2;
  if (capacity > maximum) capacity = maximum;
  struct pollfd *descriptors = realloc(loop->descriptors, capacity * sizeof(*descriptors));
  if (descriptors == NULL) return false;
  loop->descriptors = descriptors;
  xts_async_job **watchers = realloc(loop->watchers, capacity * sizeof(*watchers));
  if (watchers == NULL) return false;
  loop->watchers = watchers;
  loop->watch_capacity = capacity;
  return true;
}

bool xts_async_watch(xts_async_loop *loop, xts_async_job *job, xts_descriptor descriptor, bool write) {
  return xts_async_watch_events(loop, job, descriptor, write ? POLLOUT : POLLIN);
}

bool xts_async_watch_events(xts_async_loop *loop, xts_async_job *job, xts_descriptor descriptor, short events) {
  if (loop == NULL || job == NULL || job->resume == NULL || job->owner != NULL || descriptor < 0 ||
      !reserve_watch(loop)) return false;
  const size_t index = loop->watch_count++;
  loop->descriptors[index] = (struct pollfd){.fd = descriptor, .events = events};
  loop->watchers[index] = job;
  job->owner = loop;
  job->queue_slot = -(ptrdiff_t)(index + 1);
  job->revents = 0;
  return true;
}

static xts_async_job *remove_watch(xts_async_loop *loop, size_t index) {
  xts_async_job *removed = loop->watchers[index];
  const size_t last = --loop->watch_count;
  if (last != index) {
    loop->descriptors[index] = loop->descriptors[last];
    xts_async_job *moved = loop->watchers[last];
    loop->watchers[index] = moved;
    moved->queue_slot = -(ptrdiff_t)(index + 1);
  }
  detach_job(removed);
  return removed;
}

void xts_async_wake_fd(xts_async_loop *loop, xts_descriptor descriptor) {
  if (loop == NULL) return;
  size_t index = 0;
  while (index < loop->watch_count) {
    if ((xts_descriptor)loop->descriptors[index].fd == descriptor) enqueue_job(loop, remove_watch(loop, index));
    else ++index;
  }
}

bool xts_async_cancel(xts_async_loop *loop, xts_async_job *job) {
  if (loop == NULL || job == NULL || job->owner != loop) return false;
  if (job->queue_slot > 0) remove_timer(loop, (size_t)job->queue_slot - 1);
  else if (job->queue_slot < 0) remove_watch(loop, (size_t)-job->queue_slot - 1);
  else remove_ready(loop, job);
  return true;
}

void *xts_async_spawn(xts_async_loop *loop, xts_async_task *parent, void *result,
                      size_t size, xts_async_resume resume) {
  xts_async_task *child = calloc(1, size);
  if (child == NULL) {
    loop->failure = "could not allocate task frame";
    return NULL;
  }
  child->job.resume = resume;
  child->parent = parent;
  child->result = result;
  child->size = size;
  child->live_next = loop->children;
  if (loop->children != NULL) loop->children->live_previous = child;
  loop->children = child;
  ++parent->pending_children;
  enqueue_job(loop, &child->job);
  return child;
}

void xts_async_finish(xts_async_loop *loop, xts_async_task *task) {
  xts_async_task *parent = task->parent;
  if (parent == NULL) return;
  if (task->live_previous != NULL) task->live_previous->live_next = task->live_next;
  else loop->children = task->live_next;
  if (task->live_next != NULL) task->live_next->live_previous = task->live_previous;
  if (--parent->pending_children == 0) enqueue_job(loop, &parent->job);
  free(task);
}

void xts_async_dispose(xts_async_loop *loop) {
  if (loop == NULL || loop->running) return;
  if (loop->release_http != NULL) loop->release_http(loop);
  while (loop->ready_first != NULL) remove_ready(loop, loop->ready_first);
  for (size_t index = 0; index < loop->timer_count; ++index) detach_job(loop->timers[index]);
  for (size_t index = 0; index < loop->watch_count; ++index) detach_job(loop->watchers[index]);
  free(loop->timers);
  free(loop->descriptors);
  free(loop->watchers);
  while (loop->children != NULL) {
    xts_async_task *task = loop->children;
    loop->children = task->live_next;
    --task->parent->pending_children;
    free(task);
  }
  xts_async_init(loop);
}

static int poll_timeout(uint64_t remaining) {
  uint64_t milliseconds = remaining / XTS_NANOS_PER_MILLISECOND;
  if (remaining % XTS_NANOS_PER_MILLISECOND != 0) ++milliseconds;
  return milliseconds > INT_MAX ? INT_MAX : (int)milliseconds;
}

static bool poll_ready(xts_async_loop *loop, int timeout) {
#ifdef _WIN32
  int ready = WSAPoll(loop->descriptors, (nfds_t)loop->watch_count, timeout);
  if (ready < 0) return WSAGetLastError() == WSAEINTR;
#else
  int ready = poll(loop->descriptors, (nfds_t)loop->watch_count, timeout);
  if (ready < 0) return errno == EINTR;
#endif
  size_t index = 0;
  while (ready > 0 && index < loop->watch_count) {
    const short events = loop->descriptors[index].revents;
    if (events == 0) {
      ++index;
      continue;
    }
    xts_async_job *watcher = remove_watch(loop, index);
    watcher->revents = events;
    enqueue_job(loop, watcher);
    --ready;
  }
  return true;
}

static bool async_drain(xts_async_loop *loop) {
  unsigned dispatched_since_poll = 0;
  while (loop->failure == NULL &&
         (loop->ready_first != NULL || loop->timer_count != 0 || loop->watch_count != 0)) {
    uint64_t remaining = 0;
    if (loop->timer_count != 0) {
      uint64_t now;
      if (!async_now(&now)) return false;
      while (loop->timer_count != 0 && loop->timers[0]->link.timer.deadline <= now) {
        xts_async_job *due = loop->timers[0];
        remove_timer(loop, 0);
        enqueue_job(loop, due);
      }
      if (loop->timer_count != 0) remaining = loop->timers[0]->link.timer.deadline - now;
    }
    // Block only with an empty ready queue. Periodic nonblocking polling
    // prevents a busy ready queue from starving a socket.
    if (loop->watch_count != 0 &&
        (loop->ready_first == NULL || dispatched_since_poll == XTS_ASYNC_POLL_DISPATCH_LIMIT)) {
      int timeout = 0;
      if (loop->ready_first == NULL) timeout = loop->timer_count == 0 ? -1 : poll_timeout(remaining);
      if (!poll_ready(loop, timeout)) return false;
      dispatched_since_poll = 0;
      continue;
    }
    if (loop->ready_first == NULL) {
      const struct timespec wait = {
        .tv_sec = (time_t)(remaining / XTS_NANOS_PER_SECOND),
        .tv_nsec = (long)(remaining % XTS_NANOS_PER_SECOND),
      };
      if (nanosleep(&wait, NULL) != 0 && errno != EINTR) return false;
      continue;
    }
    xts_async_job *ready = loop->ready_first;
    remove_ready(loop, ready);
    ready->resume(loop, ready);
    if (loop->watch_count != 0) ++dispatched_since_poll;
    else dispatched_since_poll = 0;
  }
  return loop->failure == NULL && loop->children == NULL;
}

bool xts_async_run(xts_async_loop *loop) {
  if (loop == NULL || loop->running) return false;
  loop->running = true;
  const bool drained = async_drain(loop);
  loop->running = false;
  return drained;
}
