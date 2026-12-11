#include "scheduler-entry.h"
#include "task_scheduler.h"

#include <pthread.h>
#include <stdio.h>

enum { TASK_COUNT = 24 };

typedef struct {
  xts_task_frame frame;
  pthread_t first_thread;
  uint32_t value;
  unsigned phase;
  bool migrated;
} demo_task;

static xts_task_outcome resume(xts_task_frame *frame) {
  demo_task *task = (demo_task *)frame;
  pthread_t thread = pthread_self();
  if (task->phase == 0) {
    task->first_thread = thread;
  } else if (!pthread_equal(thread, task->first_thread)) {
    task->migrated = true;
  }

  task->value = XTS_DEMO_PHASE(task->value);
  switch (++task->phase) {
    case 1: return (xts_task_outcome){.action = XTS_TASK_YIELD};
    case 2: return (xts_task_outcome){.action = XTS_TASK_SLEEP, .milliseconds = 2};
    default: return (xts_task_outcome){.action = XTS_TASK_DONE};
  }
}

uint32_t xts_demo_task_scheduler(size_t workers) {
  demo_task tasks[TASK_COUNT] = {0};
  xts_task_frame *frames[TASK_COUNT];
  for (size_t i = 0; i < TASK_COUNT; ++i) {
    tasks[i].frame.resume = resume;
    tasks[i].value = (uint32_t)i + 1;
    frames[i] = &tasks[i].frame;
  }
  if (!xts_task_scheduler_run(frames, TASK_COUNT, workers)) {
    fprintf(stderr, "could not run the task scheduler\n");
    return 0;
  }

  size_t migrated = 0;
  uint32_t checksum = 0;
  for (size_t i = 0; i < TASK_COUNT; ++i) {
    if (tasks[i].phase != 3) return 0;
    if (tasks[i].migrated) ++migrated;
    checksum += tasks[i].value;
  }
  if (workers == 1 && migrated != 0) return 0;
  printf("%zu OS workers, %d tasks, %zu tasks changed threads\n", workers, TASK_COUNT, migrated);
  return checksum;
}
