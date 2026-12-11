#if defined(__APPLE__)
#define _DARWIN_C_SOURCE
#else
#define _POSIX_C_SOURCE 200809L
#endif

#include "task_scheduler.h"

#include <assert.h>
#include <errno.h>
#include <inttypes.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <time.h>

static uint64_t clock_ns(clockid_t clock) {
  struct timespec now;
  assert(clock_gettime(clock, &now) == 0);
  return (uint64_t)now.tv_sec * UINT64_C(1000000000) + (uint64_t)now.tv_nsec;
}

static uint64_t peak_rss_bytes(void) {
  struct rusage usage;
  assert(getrusage(RUSAGE_SELF, &usage) == 0);
#if defined(__APPLE__)
  return (uint64_t)usage.ru_maxrss;
#else
  return (uint64_t)usage.ru_maxrss * 1024;
#endif
}

typedef struct {
  pthread_mutex_t mutex;
  pthread_cond_t changed;
  pthread_t initial_thread;
  size_t initial_index;
  uint64_t started_ns;
  bool entered, gate_entered, occupied, migrated;
} Migration;

typedef struct {
  xts_task_frame base;
  Migration *test;
  unsigned calls;
} MigrationFrame;

static void notify(Migration *test) {
  assert(pthread_cond_broadcast(&test->changed) == 0);
}

static void wait_for(Migration *test, const bool *condition) {
  while (!*condition) assert(pthread_cond_wait(&test->changed, &test->mutex) == 0);
}

static xts_task_outcome migrate(xts_task_frame *base) {
  MigrationFrame *frame = (MigrationFrame *)base;
  Migration *test = frame->test;
  assert(pthread_mutex_lock(&test->mutex) == 0);
  if (frame->calls++ == 0) {
    test->initial_thread = pthread_self();
    test->initial_index = xts_task_worker_index();
    test->entered = true;
    notify(test);
    wait_for(test, &test->gate_entered);
    test->started_ns = clock_ns(CLOCK_MONOTONIC);
    assert(pthread_mutex_unlock(&test->mutex) == 0);
    return (xts_task_outcome){XTS_TASK_SLEEP, 20};
  }
  assert(frame->calls == 2 && test->occupied);
  assert(!pthread_equal(pthread_self(), test->initial_thread));
  assert(xts_task_worker_index() != test->initial_index);
  assert(clock_ns(CLOCK_MONOTONIC) - test->started_ns >= UINT64_C(20000000));
  test->migrated = true;
  notify(test);
  assert(pthread_mutex_unlock(&test->mutex) == 0);
  return (xts_task_outcome){XTS_TASK_DONE, 0};
}

static xts_task_outcome hold_other_worker(xts_task_frame *base) {
  MigrationFrame *frame = (MigrationFrame *)base;
  Migration *test = frame->test;
  assert(pthread_mutex_lock(&test->mutex) == 0);
  assert(frame->calls++ == 0);
  wait_for(test, &test->entered);
  assert(!pthread_equal(pthread_self(), test->initial_thread));
  test->gate_entered = true;
  notify(test);
  wait_for(test, &test->occupied);
  assert(pthread_mutex_unlock(&test->mutex) == 0);
  return (xts_task_outcome){XTS_TASK_DONE, 0};
}

static xts_task_outcome occupy_initial_worker(xts_task_frame *base) {
  MigrationFrame *frame = (MigrationFrame *)base;
  Migration *test = frame->test;
  assert(pthread_mutex_lock(&test->mutex) == 0);
  assert(frame->calls++ == 0);
  assert(pthread_equal(pthread_self(), test->initial_thread));
  test->occupied = true;
  notify(test);
  wait_for(test, &test->migrated);
  assert(pthread_mutex_unlock(&test->mutex) == 0);
  return (xts_task_outcome){XTS_TASK_DONE, 0};
}

static void verify_migration(void) {
  Migration test = {.mutex = PTHREAD_MUTEX_INITIALIZER, .changed = PTHREAD_COND_INITIALIZER};
  MigrationFrame first = {.base = {.resume = migrate}, .test = &test};
  MigrationFrame gate = {.base = {.resume = hold_other_worker}, .test = &test};
  MigrationFrame occupy = {.base = {.resume = occupy_initial_worker}, .test = &test};
  xts_task_frame *tasks[] = {&first.base, &gate.base, &occupy.base};
  assert(xts_task_scheduler_run(tasks, 3, 2));
  assert(first.calls == 2 && gate.calls == 1 && occupy.calls == 1 && test.migrated);
  assert(pthread_cond_destroy(&test.changed) == 0);
  assert(pthread_mutex_destroy(&test.mutex) == 0);
}

typedef struct {
  pthread_mutex_t mutex;
  pthread_cond_t changed;
  pthread_t identities[4];
  size_t entered, expected;
} Rendezvous;

typedef struct {
  xts_task_frame base;
  Rendezvous *test;
} RendezvousFrame;

static xts_task_outcome arrive(xts_task_frame *base) {
  Rendezvous *test = ((RendezvousFrame *)base)->test;
  assert(pthread_mutex_lock(&test->mutex) == 0);
  assert(test->entered < test->expected);
  assert(xts_task_worker_index() < test->expected);
  const pthread_t thread = pthread_self();
  for (size_t i = 0; i < test->entered; ++i) assert(!pthread_equal(test->identities[i], thread));
  test->identities[test->entered++] = thread;
  if (test->entered == test->expected) assert(pthread_cond_broadcast(&test->changed) == 0);
  while (test->entered < test->expected) assert(pthread_cond_wait(&test->changed, &test->mutex) == 0);
  assert(pthread_mutex_unlock(&test->mutex) == 0);
  return (xts_task_outcome){XTS_TASK_DONE, 0};
}

static void verify_worker_width(size_t workers) {
  Rendezvous test = {.mutex = PTHREAD_MUTEX_INITIALIZER, .changed = PTHREAD_COND_INITIALIZER,
                     .expected = workers};
  RendezvousFrame frames[4] = {0};
  xts_task_frame *tasks[4];
  for (size_t i = 0; i < workers; ++i) {
    frames[i].base.resume = arrive;
    frames[i].test = &test;
    tasks[i] = &frames[i].base;
  }
  assert(xts_task_scheduler_run(tasks, workers, workers));
  assert(test.entered == workers);
  assert(pthread_cond_destroy(&test.changed) == 0);
  assert(pthread_mutex_destroy(&test.mutex) == 0);
}

typedef struct {
  _Atomic unsigned active, peak, worker_mask;
} Load;

typedef struct {
  xts_task_frame base;
  Load *load;
  _Atomic bool running;
  uint64_t value;
  unsigned calls;
} CpuFrame;

enum { CPU_TASKS = 64, CPU_SLICES = 8, CPU_ITERATIONS = 131072 };

static xts_task_outcome compute(xts_task_frame *base) {
  CpuFrame *frame = (CpuFrame *)base;
  Load *load = frame->load;
  assert(!atomic_exchange_explicit(&frame->running, true, memory_order_relaxed));
  unsigned active = atomic_fetch_add_explicit(&load->active, 1, memory_order_relaxed) + 1;
  unsigned peak = atomic_load_explicit(&load->peak, memory_order_relaxed);
  while (peak < active && !atomic_compare_exchange_weak_explicit(&load->peak, &peak, active,
                                                                  memory_order_relaxed, memory_order_relaxed)) {}
  const size_t worker = xts_task_worker_index();
  assert(worker < 4);
  atomic_fetch_or_explicit(&load->worker_mask, 1u << worker, memory_order_relaxed);

  uint64_t value = frame->value;
  for (size_t i = 0; i < CPU_ITERATIONS; ++i) {
    value ^= value << 13;
    value ^= value >> 7;
    value ^= value << 17;
  }
  frame->value = value;
  ++frame->calls;
  assert(frame->calls <= CPU_SLICES);
  const xts_task_action action = frame->calls == CPU_SLICES ? XTS_TASK_DONE : XTS_TASK_YIELD;
  atomic_fetch_sub_explicit(&load->active, 1, memory_order_relaxed);
  atomic_store_explicit(&frame->running, false, memory_order_relaxed);
  return (xts_task_outcome){action, 0};
}

static void measure_cpu(size_t workers) {
  Load load = {0};
  CpuFrame frames[CPU_TASKS] = {0};
  xts_task_frame *tasks[CPU_TASKS];
  for (size_t i = 0; i < CPU_TASKS; ++i) {
    frames[i].base.resume = compute;
    frames[i].load = &load;
    frames[i].value = i + 1;
    tasks[i] = &frames[i].base;
  }
  const uint64_t cpu_start = clock_ns(CLOCK_PROCESS_CPUTIME_ID);
  const uint64_t wall_start = clock_ns(CLOCK_MONOTONIC);
  assert(xts_task_scheduler_run(tasks, CPU_TASKS, workers));
  const uint64_t wall = clock_ns(CLOCK_MONOTONIC) - wall_start;
  const uint64_t cpu = clock_ns(CLOCK_PROCESS_CPUTIME_ID) - cpu_start;
  unsigned resumed = 0;
  uint64_t checksum = 0;
  for (size_t i = 0; i < CPU_TASKS; ++i) {
    resumed += frames[i].calls;
    assert(frames[i].calls == CPU_SLICES);
    checksum ^= frames[i].value;
  }
  const unsigned peak = atomic_load_explicit(&load.peak, memory_order_relaxed);
  const unsigned worker_mask = atomic_load_explicit(&load.worker_mask, memory_order_relaxed);
  assert(atomic_load_explicit(&load.active, memory_order_relaxed) == 0);
  assert(peak > 0 && peak <= workers && worker_mask != 0 && worker_mask < (1u << workers));
  printf("{\"workers\":%zu,\"resumes\":%u,\"iterations\":%u,"
         "\"maxConcurrentCallbacks\":%u,\"workerMask\":%u,\"checksum\":\"%" PRIu64 "\","
         "\"wallNanos\":%" PRIu64 ",\"cpuNanos\":%" PRIu64 ",\"peakRssBytes\":%" PRIu64 "}\n",
         workers, resumed, (unsigned)(CPU_TASKS * CPU_SLICES * CPU_ITERATIONS),
         peak, worker_mask, checksum, wall, cpu, peak_rss_bytes());
}

typedef struct {
  xts_task_frame base;
  _Atomic size_t *started;
  uint64_t deadline, lateness;
  unsigned calls;
} TimerFrame;

enum { TIMER_TASKS = 10000, TIMER_DELAY_MS = 500 };

static xts_task_outcome sleep_once(xts_task_frame *base) {
  TimerFrame *frame = (TimerFrame *)base;
  const uint64_t now = clock_ns(CLOCK_MONOTONIC);
  if (frame->calls++ == 0) {
    frame->deadline = now + TIMER_DELAY_MS * UINT64_C(1000000);
    atomic_fetch_add_explicit(frame->started, 1, memory_order_relaxed);
    return (xts_task_outcome){XTS_TASK_SLEEP, TIMER_DELAY_MS};
  }
  assert(frame->calls == 2 && now >= frame->deadline);
  assert(atomic_load_explicit(frame->started, memory_order_relaxed) == TIMER_TASKS);
  frame->lateness = now - frame->deadline;
  return (xts_task_outcome){XTS_TASK_DONE, 0};
}

static int compare_value(const void *left, const void *right) {
  const uint64_t a = *(const uint64_t *)left;
  const uint64_t b = *(const uint64_t *)right;
  return (a > b) - (a < b);
}

static void measure_density(void) {
  TimerFrame *frames = calloc(TIMER_TASKS, sizeof(*frames));
  xts_task_frame **tasks = calloc(TIMER_TASKS, sizeof(*tasks));
  uint64_t *lateness = calloc(TIMER_TASKS, sizeof(*lateness));
  assert(frames != NULL && tasks != NULL && lateness != NULL);
  _Atomic size_t started = 0;
  for (size_t i = 0; i < TIMER_TASKS; ++i) {
    frames[i].base.resume = sleep_once;
    frames[i].started = &started;
    tasks[i] = &frames[i].base;
  }
  const uint64_t cpu_start = clock_ns(CLOCK_PROCESS_CPUTIME_ID);
  const uint64_t wall_start = clock_ns(CLOCK_MONOTONIC);
  assert(xts_task_scheduler_run(tasks, TIMER_TASKS, 4));
  const uint64_t wall = clock_ns(CLOCK_MONOTONIC) - wall_start;
  const uint64_t cpu = clock_ns(CLOCK_PROCESS_CPUTIME_ID) - cpu_start;
  for (size_t i = 0; i < TIMER_TASKS; ++i) {
    assert(frames[i].calls == 2);
    lateness[i] = frames[i].lateness;
  }
  qsort(lateness, TIMER_TASKS, sizeof(*lateness), compare_value);
  printf("{\"tasks\":%u,\"workers\":4,\"sleepMillis\":%u,\"frameBytes\":%zu,"
         "\"wakeP50Nanos\":%" PRIu64 ",\"wakeP99Nanos\":%" PRIu64 ","
         "\"wakeMaxNanos\":%" PRIu64 ",\"wallNanos\":%" PRIu64 ","
         "\"cpuNanos\":%" PRIu64 ",\"peakRssBytes\":%" PRIu64 "}\n",
         TIMER_TASKS, TIMER_DELAY_MS, sizeof(*frames), lateness[TIMER_TASKS / 2],
         lateness[TIMER_TASKS * 99 / 100], lateness[TIMER_TASKS - 1], wall, cpu, peak_rss_bytes());
  free(lateness);
  free(tasks);
  free(frames);
}

typedef struct {
  xts_task_frame base;
  unsigned calls;
} CountFrame;

static xts_task_outcome count_once(xts_task_frame *base) {
  CountFrame *frame = (CountFrame *)base;
  ++frame->calls;
  return (xts_task_outcome){XTS_TASK_DONE, 0};
}

static xts_task_outcome invalid_then_recover(xts_task_frame *base) {
  CountFrame *frame = (CountFrame *)base;
  assert(!xts_task_scheduler_run(NULL, 0, 1));
  if (++frame->calls == 1) return (xts_task_outcome){XTS_TASK_SLEEP, UINT64_MAX};
  return (xts_task_outcome){XTS_TASK_DONE, 0};
}

static void verify_scope(void) {
  CountFrame frame = {.base = {.resume = count_once}};
  xts_task_frame *one[] = {&frame.base};
  xts_task_frame *duplicate[] = {&frame.base, &frame.base};
  xts_task_frame no_resume = {0};
  xts_task_frame *missing[] = {NULL, &no_resume};
  assert(xts_task_scheduler_run(NULL, 0, 1));
  assert(!xts_task_scheduler_run(NULL, 0, 0));
  assert(!xts_task_scheduler_run(one, 1, 0));
  assert(!xts_task_scheduler_run(duplicate, 2, 2));
  assert(!xts_task_scheduler_run(missing, 1, 2));
  assert(!xts_task_scheduler_run(missing + 1, 1, 2));
  assert(frame.calls == 0);
  for (unsigned i = 1; i <= 5; ++i) {
    assert(xts_task_scheduler_run(one, 1, 2));
    assert(frame.calls == i);
  }
  CountFrame invalid = {.base = {.resume = invalid_then_recover}};
  xts_task_frame *misbehaving[] = {&invalid.base};
  assert(!xts_task_scheduler_run(misbehaving, 1, 2));
  assert(invalid.calls == 1);
  assert(xts_task_scheduler_run(misbehaving, 1, 2));
  assert(invalid.calls == 2);
}

#ifdef XTS_TEST_CREATION_FAULT
static unsigned creations, joins;

// The mocked runtime redirects pthread_create and pthread_join here.
int xts_test_pthread_create(pthread_t *thread, const pthread_attr_t *attributes,
                           void *(*entry)(void *), void *argument) {
  if (++creations == 2) return EAGAIN;
  return pthread_create(thread, attributes, entry, argument);
}

int xts_test_pthread_join(pthread_t thread, void **result) {
  ++joins;
  return pthread_join(thread, result);
}

static void verify_creation_failure(void) {
  CountFrame frame = {.base = {.resume = count_once}};
  xts_task_frame *tasks[] = {&frame.base};
  assert(!xts_task_scheduler_run(tasks, 1, 3));
  assert(creations == 2 && joins == 1 && frame.calls == 0);
  assert(xts_task_scheduler_run(tasks, 1, 1));
  assert(creations == 3 && joins == 2 && frame.calls == 1);
}
#endif

int main(int argc, char **argv) {
  assert(xts_task_worker_index() == SIZE_MAX);
#ifdef XTS_TEST_CREATION_FAULT
  if (argc == 2 && strcmp(argv[1], "create-failure") == 0) {
    verify_creation_failure();
    puts("{\"partialWorkerCreationCleanedUp\":true}");
    return 0;
  }
#endif
  if (argc == 3 && strcmp(argv[1], "cpu") == 0) {
    const size_t workers = (size_t)strtoul(argv[2], NULL, 10);
    assert(workers == 1 || workers == 2 || workers == 4);
    measure_cpu(workers);
  } else if (argc == 2 && strcmp(argv[1], "density") == 0) {
    measure_density();
  } else {
    assert(argc == 2 && strcmp(argv[1], "checks") == 0);
    verify_worker_width(1);
    verify_worker_width(2);
    verify_worker_width(4);
    verify_migration();
    verify_scope();
    puts("{\"distinctPthreads\":[1,2,4],\"migrationAfterTimer\":true,"
         "\"frameReuse\":true,\"invalidScopeCleanup\":true}");
  }
  assert(xts_task_worker_index() == SIZE_MAX);
  return 0;
}
