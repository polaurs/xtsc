#define _POSIX_C_SOURCE 200809L

#include "async_loop.h"

#include <assert.h>
#include <errno.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

enum { nanos_per_millisecond = 1000000 };
static long now;
static bool fail_clock;
static bool fail_allocation;
static unsigned fail_allocation_after;
static int fail_wait;
static int fail_poll;
static unsigned interrupted;
static unsigned poll_interrupted;
static void *frames[3];
static size_t frame_count;
static bool fail_frame;

// Only the separately compiled runtime object calls these substitutes.
int xts_test_clock_gettime(clockid_t clock, struct timespec *time) {
  assert(clock == CLOCK_MONOTONIC);
  if (fail_clock) {
    errno = EIO;
    return -1;
  }
  *time = (struct timespec){.tv_nsec = now};
  return 0;
}

void *xts_test_realloc(void *memory, size_t size) {
  if (fail_allocation || (fail_allocation_after != 0 && --fail_allocation_after == 0))
    return NULL;
  return realloc(memory, size);
}

void *xts_test_calloc(size_t count, size_t size) {
  if (fail_frame) return NULL;
  assert(frame_count < sizeof(frames) / sizeof(frames[0]));
  void *frame = calloc(count, size);
  assert(frame != NULL);
  frames[frame_count++] = frame;
  return frame;
}

void xts_test_free(void *memory) {
  for (size_t i = 0; i < frame_count; ++i) {
    if (frames[i] == memory) {
      frames[i] = frames[--frame_count];
      break;
    }
  }
  free(memory);
}

int xts_test_nanosleep(const struct timespec *delay, struct timespec *remaining) {
  assert(remaining == NULL && delay->tv_sec == 0 && delay->tv_nsec > 0);
  if (fail_wait != 0) {
    errno = fail_wait;
    if (fail_wait == EINTR) {
      fail_wait = 0;
      ++interrupted;
      now += nanos_per_millisecond;
    }
    return -1;
  }
  now += delay->tv_nsec;
  return 0;
}

int xts_test_poll(struct pollfd *descriptors, nfds_t count, int timeout_ms) {
  assert(count == 1 && descriptors[0].fd == 12 && descriptors[0].events == POLLIN);
  if (fail_poll != 0) {
    errno = fail_poll;
    if (fail_poll == EINTR) {
      fail_poll = 0;
      ++poll_interrupted;
      now += nanos_per_millisecond;
    }
    return -1;
  }
  if (timeout_ms > 0) {
    descriptors[0].revents = 0;
    now += (long)timeout_ms * nanos_per_millisecond;
    return 0;
  }
  assert(timeout_ms == -1);
  descriptors[0].revents = POLLIN;
  return 1;
}

typedef struct {
  xts_async_job job;
  unsigned id;
} ProbeJob;

static unsigned log[4];
static size_t count;

static void record(xts_async_loop *loop, xts_async_job *job) {
  (void)loop;
  assert(count < sizeof(log) / sizeof(log[0]));
  log[count++] = ((ProbeJob *)job)->id;
}

static void verify_equal_deadlines(void) {
  xts_async_loop loop = {0};
  ProbeJob jobs[] = {
    {.job = {.resume = record}, .id = 1},
    {.job = {.resume = record}, .id = 2},
    {.job = {.resume = record}, .id = 3},
    {.job = {.resume = record}, .id = 4},
  };
  for (size_t i = 0; i < sizeof(jobs) / sizeof(jobs[0]); ++i) {
    assert(xts_async_after(&loop, &jobs[i].job, 5));
  }
  assert(xts_async_cancel(&loop, &jobs[1].job));
  assert(xts_async_after(&loop, &jobs[1].job, 5));
  assert(xts_async_run(&loop));
  assert(now == 5 * nanos_per_millisecond);
  assert(count == 4 && log[0] == 1 && log[1] == 3 && log[2] == 4 && log[3] == 2);
  xts_async_dispose(&loop);
}

static void verify_retry(void) {
  xts_async_loop loop = {0};
  ProbeJob timer = {.job = {.resume = record}, .id = 5};
  ProbeJob ready = {.job = {.resume = record}, .id = 6};
  count = 0;
  fail_clock = true;
  assert(!xts_async_after(&loop, &timer.job, 10));
  fail_clock = false;
  fail_allocation = true;
  assert(!xts_async_after(&loop, &timer.job, 10));
  fail_allocation = false;
  const long deadline = now + 10 * nanos_per_millisecond;
  assert(xts_async_after(&loop, &timer.job, 10));
  assert(xts_async_post(&loop, &ready.job));
  fail_clock = true;
  assert(!xts_async_run(&loop));
  assert(count == 0);
  fail_clock = false;
  fail_wait = EINVAL;
  assert(!xts_async_run(&loop));
  assert(count == 1 && log[0] == 6);
  fail_wait = EINTR;
  assert(xts_async_run(&loop));
  assert(interrupted == 1 && now == deadline);
  assert(count == 2 && log[1] == 5);
  xts_async_dispose(&loop);
}

static void verify_poll_retry(void) {
  xts_async_loop loop = {0};
  ProbeJob timer = {.job = {.resume = record}, .id = 7};
  ProbeJob reader = {.job = {.resume = record}, .id = 8};
  count = 0;
  fail_allocation_after = 2;
  assert(!xts_async_watch(&loop, &reader.job, 12, false));
  assert(reader.job.owner == NULL && loop.watch_count == 0);
  assert(xts_async_watch(&loop, &reader.job, 12, false));
  const long deadline = now + 10 * nanos_per_millisecond;
  assert(xts_async_after(&loop, &timer.job, 10));
  fail_poll = EIO;
  assert(!xts_async_run(&loop));
  assert(count == 0 && reader.job.owner == &loop);
  fail_poll = EINTR;
  assert(xts_async_run(&loop));
  assert(poll_interrupted == 1 && now == deadline);
  assert(count == 2 && log[0] == 7 && log[1] == 8);
  xts_async_dispose(&loop);
}

static void wait_on_timer(xts_async_loop *loop, xts_async_job *job) {
  assert(xts_async_after(loop, job, 10));
}

static void start_child(xts_async_loop *loop, xts_async_job *job) {
  xts_async_task *parent = (xts_async_task *)job;
  assert(xts_async_spawn(loop, parent, NULL, sizeof(*parent), wait_on_timer) != NULL);
}

static void verify_task_errors(void) {
  xts_async_loop loop = {0};
  xts_async_task root = {0};
  fail_frame = true;
  assert(xts_async_spawn(&loop, &root, NULL, sizeof(root), start_child) == NULL);
  assert(!xts_async_run(&loop));
  assert(frame_count == 0);
  xts_async_dispose(&loop);

  fail_frame = false;
  assert(xts_async_spawn(&loop, &root, NULL, sizeof(root), start_child) != NULL);
  assert(xts_async_spawn(&loop, &root, NULL, sizeof(root), wait_on_timer) != NULL);
  fail_wait = EIO;
  assert(!xts_async_run(&loop));
  assert(frame_count == 3 && root.pending_children == 2);
  xts_async_dispose(&loop);
  assert(frame_count == 0 && root.pending_children == 0);
}

int main(void) {
  verify_equal_deadlines();
  verify_retry();
  verify_poll_retry();
  verify_task_errors();
  puts("equal deadlines, cancellation and injected clock/allocation/poll/wait failures passed");
  return 0;
}
