#define _POSIX_C_SOURCE 200809L

#include "async_loop.h"

#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>

typedef struct {
  xts_async_job job;
  uint32_t value;
  unsigned state;
} FormulaFrame;

static void resume_formula(xts_async_loop *loop, xts_async_job *job) {
  FormulaFrame *frame = (FormulaFrame *)job;
  switch (frame->state) {
  case 0:
    frame->value += 1;
    frame->state = 1;
    assert(xts_async_after(loop, job, 20));
    return;
  case 1:
    frame->value *= 2;
    frame->state = 2;
    return;
  default:
    abort();
  }
}

static uint64_t monotonic_ns(void) {
  struct timespec now;
  assert(clock_gettime(CLOCK_MONOTONIC, &now) == 0);
  return (uint64_t)now.tv_sec * UINT64_C(1000000000) + (uint64_t)now.tv_nsec;
}

typedef struct {
  xts_async_job job;
  unsigned id;
  unsigned *log;
  size_t *count;
} OrderedJob;

static void record_order(xts_async_loop *loop, xts_async_job *job) {
  OrderedJob *ordered = (OrderedJob *)job;
  ordered->log[(*ordered->count)++] = ordered->id;
  if (ordered->id == 1) {
    ordered->id = 3;
    assert(!xts_async_run(loop));
    xts_async_dispose(loop);
    assert(xts_async_post(loop, job));
  }
}

static void verify_resume(void) {
  xts_async_loop loop;
  xts_async_init(&loop);
  FormulaFrame formula = {.job = {.resume = resume_formula}, .value = 20};
  const uint64_t start = monotonic_ns();
  resume_formula(&loop, &formula.job);
  assert(formula.value == 21 && formula.state == 1);

  unsigned log[3];
  size_t count = 0;
  OrderedJob ready = {.job = {.resume = record_order}, .id = 1, .log = log, .count = &count};
  OrderedJob timer = {.job = {.resume = record_order}, .id = 2, .log = log, .count = &count};
  assert(xts_async_post(&loop, &ready.job));
  assert(xts_async_after(&loop, &timer.job, 0));
  assert(!xts_async_post(&loop, &timer.job));
  assert(!xts_async_after(&loop, &ready.job, 0));
  assert(count == 0);

  assert(xts_async_run(&loop));
  assert(monotonic_ns() - start >= UINT64_C(20000000));
  assert(formula.value == 42 && formula.state == 2);
  assert(count == 3 && log[0] == 1 && log[1] == 2 && log[2] == 3);
  xts_async_dispose(&loop);
}

static void verify_cancel_and_reuse(void) {
  xts_async_loop left, right;
  xts_async_init(&left);
  xts_async_init(&right);
  unsigned log[3];
  size_t count = 0;
  OrderedJob head = {.job = {.resume = record_order}, .id = 4, .log = log, .count = &count};
  OrderedJob middle = {.job = {.resume = record_order}, .id = 5, .log = log, .count = &count};
  OrderedJob tail = {.job = {.resume = record_order}, .id = 6, .log = log, .count = &count};
  OrderedJob later = {.job = {.resume = record_order}, .id = 7, .log = log, .count = &count};
  assert(xts_async_post(&left, &head.job));
  assert(xts_async_post(&left, &middle.job));
  assert(xts_async_post(&left, &tail.job));
  assert(xts_async_after(&left, &later.job, UINT32_MAX));
  assert(!xts_async_cancel(&right, &middle.job));
  assert(!xts_async_post(&right, &later.job));
  assert(xts_async_cancel(&left, &middle.job));
  assert(xts_async_cancel(&left, &later.job));
  assert(!xts_async_cancel(&left, &later.job));
  assert(xts_async_after(&right, &later.job, 0));
  assert(xts_async_run(&left));
  assert(xts_async_run(&right));
  assert(count == 3 && log[0] == 4 && log[1] == 6 && log[2] == 7);

  count = 0;
  assert(xts_async_post(&left, &head.job));
  assert(xts_async_after(&left, &later.job, UINT32_MAX));
  xts_async_dispose(&left);
  assert(xts_async_run(&left));
  assert(count == 0);
  assert(xts_async_after(&right, &head.job, 0));
  assert(xts_async_after(&right, &later.job, 0));
  assert(xts_async_run(&right));
  assert(count == 2 && log[0] == 4 && log[1] == 7);
  xts_async_dispose(&right);
}

typedef struct {
  xts_async_job job;
  size_t *resumed;
} TimerFrame;

static void finish_timer(xts_async_loop *loop, xts_async_job *job) {
  (void)loop;
  TimerFrame *frame = (TimerFrame *)job;
  ++*frame->resumed;
  free(frame);
}

static void verify_density(void) {
  enum { timer_count = 10000 };
  xts_async_loop loop;
  xts_async_init(&loop);
  TimerFrame **frames = malloc(timer_count * sizeof(*frames));
  assert(frames != NULL);
  for (unsigned round = 0; round < 3; ++round) {
    size_t resumed = 0;
    for (unsigned i = 0; i < timer_count; ++i) {
      TimerFrame *frame = malloc(sizeof(*frame));
      assert(frame != NULL);
      *frame = (TimerFrame){.job = {.resume = finish_timer}, .resumed = &resumed};
      frames[i] = frame;
      assert(xts_async_after(&loop, &frame->job, 2 + i % 11));
    }
    assert(resumed == 0);
    for (unsigned i = 0; i < timer_count / 2; ++i) {
      // Traverse a permutation to cancel entries at arbitrary heap positions.
      TimerFrame *frame = frames[i * 7919 % timer_count];
      assert(xts_async_cancel(&loop, &frame->job));
      free(frame);
    }
    assert(xts_async_run(&loop));
    assert(resumed == timer_count / 2);
  }
  xts_async_dispose(&loop);
  free(frames);
  printf("%d pending timers per round, 3 rounds, %zu-byte scheduling node, %zu-byte sample frame\n",
         timer_count, sizeof(xts_async_job), sizeof(TimerFrame));
}

typedef struct {
  int read_descriptor, write_descriptor;
  unsigned written, read, joined;
} StreamProbe;

static void receive_byte(xts_async_loop *loop, xts_async_job *job) {
  xts_async_task *task = (xts_async_task *)job;
  StreamProbe *stream = task->result;
  if (task->next++ == 0) {
    assert(xts_async_watch(loop, job, stream->read_descriptor, false));
    return;
  }
  uint8_t byte;
  assert(stream->written == 1 && read(stream->read_descriptor, &byte, sizeof(byte)) == 1);
  assert(byte == 42);
  ++stream->read;
  xts_async_finish(loop, task);
}

static void send_byte(xts_async_loop *loop, xts_async_job *job) {
  xts_async_task *task = (xts_async_task *)job;
  StreamProbe *stream = task->result;
  if (task->next++ == 0) {
    assert(xts_async_after(loop, job, 15));
    return;
  }
  if (task->next == 2) {
    assert(stream->read == 0 && loop->watch_count == 1);
    assert(xts_async_watch(loop, job, stream->write_descriptor, true));
    return;
  }
  const uint8_t byte = 42;
  assert(stream->read == 0 && write(stream->write_descriptor, &byte, sizeof(byte)) == 1);
  ++stream->written;
  xts_async_finish(loop, task);
}

static void finish_join(xts_async_loop *loop, xts_async_job *job) {
  xts_async_task *task = (xts_async_task *)job;
  StreamProbe *stream = task->result;
  assert(task->pending_children == 0 && loop->children == NULL);
  assert(stream->written == 1 && stream->read == 1);
  ++stream->joined;
}

static void verify_timer_during_wait(void) {
  int channel[2];
  assert(pipe(channel) == 0);
  StreamProbe stream = {.read_descriptor = channel[0], .write_descriptor = channel[1]};
  xts_async_loop loop = {0};
  xts_async_task parent = {.job = {.resume = finish_join}, .result = &stream};
  const uint64_t start = monotonic_ns();
  assert(xts_async_spawn(&loop, &parent, &stream, sizeof(parent), receive_byte) != NULL);
  assert(xts_async_spawn(&loop, &parent, &stream, sizeof(parent), send_byte) != NULL);
  assert(parent.pending_children == 2);
  assert(xts_async_run(&loop));
  assert(stream.joined == 1 && monotonic_ns() - start >= UINT64_C(15000000));
  xts_async_dispose(&loop);
  assert(close(channel[0]) == 0);
  assert(close(channel[1]) == 0);
}

static void record_watch(xts_async_loop *loop, xts_async_job *job) {
  (void)loop;
  TimerFrame *frame = (TimerFrame *)job;
  ++*frame->resumed;
}

static void verify_watch_cancel_and_wake(void) {
  enum { count = 12 };
  int channel[2];
  assert(pipe(channel) == 0);
  xts_async_loop loop = {0};
  size_t resumed = 0;
  TimerFrame frames[count];
  for (size_t index = 0; index < count; ++index) {
    frames[index] = (TimerFrame){.job = {.resume = record_watch}, .resumed = &resumed};
    assert(xts_async_watch(&loop, &frames[index].job, channel[0], false));
  }
  assert(!xts_async_post(&loop, &frames[0].job));
  assert(xts_async_cancel(&loop, &frames[3].job));
  assert(!xts_async_cancel(&loop, &frames[3].job));
  xts_async_wake_fd(&loop, channel[1]);
  assert(loop.watch_count == count - 1);
  xts_async_wake_fd(&loop, channel[0]);
  assert(loop.watch_count == 0);
  assert(xts_async_run(&loop) && resumed == count - 1);
  assert(xts_async_watch(&loop, &frames[0].job, channel[0], false));
  xts_async_dispose(&loop);
  assert(frames[0].job.owner == NULL);
  assert(xts_async_watch(&loop, &frames[0].job, channel[0], false));
  // The writer's close makes the reader ready even without incoming data.
  assert(close(channel[1]) == 0);
  assert(xts_async_run(&loop) && resumed == count);
  xts_async_dispose(&loop);
  assert(close(channel[0]) == 0);
}

int main(void) {
  verify_resume();
  verify_cancel_and_reuse();
  verify_density();
  verify_timer_during_wait();
  verify_watch_cancel_and_wake();
  puts("poll readiness, timer progress during I/O, concurrent join, cancellation and wake passed");
  return 0;
}
