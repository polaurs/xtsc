/* Conservative reclamation for the native event-loop entry. */
#ifdef _WIN32
#include <winsock2.h>
#include <windows.h>
#else
#include <pthread.h>
#endif
#include <setjmp.h>
#include <stdlib.h>
#include <string.h>

#include "async_loop.h"
#include "gc.h"

#if defined(__clang__)
#if __has_feature(address_sanitizer)
#include <sanitizer/asan_interface.h>
#define XTS_GC_ASAN 1
#endif
#endif

#define XTS_GC_MIN_THRESHOLD ((size_t)4 * 1024 * 1024)

typedef struct {
  uintptr_t low, high;
  void *pointer;
  unsigned char kind;
} xts_gc_range;

typedef struct {
  void *pointer;
  unsigned char kind;
} xts_gc_work;

static _Thread_local xts_async_loop *xts_gc_loop;
static _Thread_local size_t xts_gc_allocated, xts_gc_threshold;
static _Thread_local xts_gc_range *xts_gc_ranges;
static _Thread_local size_t xts_gc_range_count, xts_gc_range_capacity;
static _Thread_local xts_gc_work *xts_gc_work_items;
static _Thread_local size_t xts_gc_work_count, xts_gc_work_capacity;

static void xts_gc_begin(xts_async_loop *loop) {
  xts_gc_loop = loop;
  xts_gc_allocated = 0;
  xts_gc_threshold = XTS_GC_MIN_THRESHOLD;
}

static void xts_gc_end(void) {
  xts_gc_loop = NULL;
  free(xts_gc_ranges);
  free(xts_gc_work_items);
  xts_gc_ranges = NULL;
  xts_gc_work_items = NULL;
  xts_gc_range_capacity = 0;
  xts_gc_work_capacity = 0;
}

XTS_GC_INTERNAL bool xts_gc_running(void) {
  return xts_gc_loop != NULL;
}

XTS_GC_INTERNAL void xts_gc_note_alloc(size_t bytes) {
  if (!xts_gc_running()) return;
  xts_gc_allocated = bytes > SIZE_MAX - xts_gc_allocated ? SIZE_MAX : xts_gc_allocated + bytes;
}

static void xts_gc_push(void *pointer, unsigned char kind) {
  if (xts_gc_work_count == xts_gc_work_capacity) {
    size_t capacity = xts_gc_work_capacity == 0 ? 64 : xts_gc_work_capacity * 2;
    xts_gc_work *items = realloc(xts_gc_work_items, capacity * sizeof(*items));
    if (items == NULL) xts_trap("gc work allocation failed", __FILE__, __LINE__);
    xts_gc_work_items = items;
    xts_gc_work_capacity = capacity;
  }
  xts_gc_work_items[xts_gc_work_count].pointer = pointer;
  xts_gc_work_items[xts_gc_work_count].kind = kind;
  ++xts_gc_work_count;
}

static void xts_gc_add_range(uintptr_t low, uintptr_t high, void *pointer, unsigned char kind) {
  if (xts_gc_range_count == xts_gc_range_capacity) {
    size_t capacity = xts_gc_range_capacity == 0 ? 64 : xts_gc_range_capacity * 2;
    xts_gc_range *ranges = realloc(xts_gc_ranges, capacity * sizeof(*ranges));
    if (ranges == NULL) xts_trap("gc range allocation failed", __FILE__, __LINE__);
    xts_gc_ranges = ranges;
    xts_gc_range_capacity = capacity;
  }
  xts_gc_ranges[xts_gc_range_count].low = low;
  xts_gc_ranges[xts_gc_range_count].high = high;
  xts_gc_ranges[xts_gc_range_count].pointer = pointer;
  xts_gc_ranges[xts_gc_range_count].kind = kind;
  ++xts_gc_range_count;
}

static int xts_gc_range_compare(const void *left, const void *right) {
  const xts_gc_range *a = left;
  const xts_gc_range *b = right;
  if (a->low < b->low) return -1;
  if (a->low > b->low) return 1;
  return 0;
}

#ifdef XTS_OBJECT_SCOPE
static void xts_gc_mark_block(xts_object_block *block) {
  if (block == NULL || block->info.marked) return;
  block->info.marked = true;
  xts_gc_push(block, 0);
}

static void xts_gc_mark_buffer(xts_gc_buffer *entry) {
  if (entry->marked) return;
  entry->marked = true;
  xts_gc_mark_block(entry->owner);
  xts_gc_push(entry, 2);
}
#endif

static void xts_gc_mark_address(uintptr_t address) {
  if (xts_gc_range_count == 0) return;
  size_t low = 0;
  size_t high = xts_gc_range_count;
  while (low + 1 < high) {
    size_t middle = low + (high - low) / 2;
    if (xts_gc_ranges[middle].low <= address) low = middle;
    else high = middle;
  }
  const xts_gc_range *range = &xts_gc_ranges[low];
  if (address < range->low || address >= range->high) return;
#ifdef XTS_OBJECT_SCOPE
  if (range->kind == 0) {
    xts_gc_mark_block(range->pointer);
  } else if (range->kind == 2) {
    xts_gc_mark_buffer(range->pointer);
  }
#endif
#ifdef XTS_STRING_SCOPE
  if (range->kind == 1) {
    xts_string_block *block = range->pointer;
    block->mark = 1;
  }
#endif
}

static void xts_gc_scan(const void *data, size_t size, bool stack) {
#ifndef XTS_GC_ASAN
  (void)stack;
#endif
  uintptr_t start = ((uintptr_t)data + sizeof(uintptr_t) - 1) & ~(uintptr_t)(sizeof(uintptr_t) - 1);
  uintptr_t end = (uintptr_t)data + size;
  if (end < start) return;
  while (end - start >= sizeof(uintptr_t)) {
#ifdef XTS_GC_ASAN
    if (stack && __asan_region_is_poisoned((void *)start, sizeof(uintptr_t)) != NULL) {
      start += sizeof(uintptr_t);
      continue;
    }
#endif
    uintptr_t value;
    memcpy(&value, (const void *)start, sizeof(value));
    xts_gc_mark_address(value);
    start += sizeof(uintptr_t);
  }
}

static void xts_gc_scan_frames(void) {
  xts_async_loop *loop = xts_gc_loop;
  for (xts_async_task *task = loop->children; task != NULL; task = task->live_next) {
    xts_gc_scan(task, task->size, false);
  }
}

#ifdef XTS_OBJECT_SCOPE
static void xts_gc_scan_stack_buffers(void) {
  xts_object_scope *scope = xts_active_object_scope;
  if (scope == NULL) return;
  for (xts_gc_buffer *entry = scope->gc_buffers; entry != NULL; entry = entry->next) {
    if (entry->owner == NULL) xts_gc_mark_buffer(entry);
  }
}
#else
static void xts_gc_scan_stack_buffers(void) {}
#endif

static void xts_gc_build_ranges(void) {
  xts_gc_range_count = 0;
#ifdef XTS_OBJECT_SCOPE
  xts_object_scope *objects = xts_active_object_scope;
  if (objects != NULL) {
    for (xts_object_block *block = objects->block; block != NULL; block = block->info.previous) {
      uintptr_t low = (uintptr_t)(block + 1);
      xts_gc_add_range(low, low + block->info.used, block, 0);
    }
    for (xts_gc_buffer *entry = objects->gc_buffers; entry != NULL; entry = entry->next) {
      uintptr_t low = (uintptr_t)entry->buffer->data;
      xts_gc_add_range(low, low + entry->size, entry, 2);
    }
  }
#endif
#ifdef XTS_STRING_SCOPE
  xts_string_scope *strings = xts_active_string_scope;
  if (strings != NULL) {
    for (xts_string_block *block = strings->block; block != NULL; block = block->previous) {
      uintptr_t low = (uintptr_t)block->data;
      xts_gc_add_range(low, low + block->used * sizeof(uint16_t), block, 1);
    }
  }
#endif
  if (xts_gc_range_count > 1)
    qsort(xts_gc_ranges, xts_gc_range_count, sizeof(*xts_gc_ranges), xts_gc_range_compare);
}

static void xts_gc_sweep(void) {
  size_t live = 0;
#ifdef XTS_OBJECT_SCOPE
  xts_object_scope *objects = xts_active_object_scope;
  if (objects != NULL) {
    for (xts_gc_buffer *entry = objects->gc_buffers; entry != NULL;) {
      xts_gc_buffer *next = entry->next;
      if (!entry->marked) {
        xts_free_object_buffer(entry->buffer);
        xts_release_gc_buffer(entry);
      } else {
        entry->marked = false;
        live += sizeof(*entry) + entry->size;
      }
      entry = next;
    }
    xts_object_block **blocks = &objects->block;
    while (*blocks != NULL) {
      xts_object_block *block = *blocks;
      if (!block->info.marked) {
        *blocks = block->info.previous;
        xts_free_object_block(block);
      } else {
        block->info.marked = false;
        live += sizeof(*block) + block->info.capacity;
        blocks = &block->info.previous;
      }
    }
  }
#endif
#ifdef XTS_STRING_SCOPE
  xts_string_scope *strings = xts_active_string_scope;
  if (strings != NULL) {
    xts_string_block **blocks = &strings->block;
    while (*blocks != NULL) {
      xts_string_block *block = *blocks;
      if (!block->mark) {
        *blocks = block->previous;
        xts_free_string_block(block);
      } else {
        block->mark = 0;
        live += sizeof(*block) + block->capacity * sizeof(uint16_t);
        blocks = &block->previous;
      }
    }
  }
#endif
  xts_gc_allocated = 0;
  size_t doubled = live > SIZE_MAX / 2 ? SIZE_MAX : live * 2;
  xts_gc_threshold = doubled > XTS_GC_MIN_THRESHOLD ? doubled : XTS_GC_MIN_THRESHOLD;
}

#ifdef XTS_PROF_H
#include <time.h>
static size_t xts_gc_now(void) {
  struct timespec now;
  if (clock_gettime(CLOCK_MONOTONIC, &now) != 0) return 0;
  return (size_t)now.tv_sec * 1000000000 + (size_t)now.tv_nsec;
}
#endif

__attribute__((noinline)) static void xts_gc_collect(void) {
#ifdef XTS_PROF_H
  size_t start = xts_gc_now();
  size_t capacity = xts_prof.capacity;
#endif
  jmp_buf registers;
  (void)setjmp(registers);
  uintptr_t low = (uintptr_t)&registers;
#ifdef _WIN32
  ULONG_PTR stack_low, high;
  GetCurrentThreadStackLimits(&stack_low, &high);
  if (low < stack_low || high <= low) return;
#elif defined(__linux__)
  pthread_attr_t attributes;
  if (pthread_getattr_np(pthread_self(), &attributes) != 0) return;
  void *stack_base;
  size_t stack_size;
  const int stack_status = pthread_attr_getstack(&attributes, &stack_base, &stack_size);
  pthread_attr_destroy(&attributes);
  if (stack_status != 0) return;
  const uintptr_t stack_low = (uintptr_t)stack_base;
  if (stack_size > UINTPTR_MAX - stack_low) return;
  const uintptr_t high = stack_low + stack_size;
  if (low < stack_low || high <= low) return;
#else
  uintptr_t high = (uintptr_t)pthread_get_stackaddr_np(pthread_self());
  if (high <= low || high - low > pthread_get_stacksize_np(pthread_self())) return;
#endif

  xts_gc_work_count = 0;
  xts_gc_build_ranges();
  xts_gc_scan((const void *)low, high - low, true);
  xts_gc_scan_frames();
  xts_gc_scan_stack_buffers();
#ifdef XTS_OBJECT_SCOPE
  while (xts_gc_work_count != 0) {
    xts_gc_work work = xts_gc_work_items[--xts_gc_work_count];
    if (work.kind == 0) {
      xts_object_block *block = work.pointer;
      xts_gc_scan(block + 1, block->info.used, false);
    } else {
      xts_gc_buffer *entry = work.pointer;
      xts_gc_scan(entry->buffer->data, entry->size, false);
    }
  }
#endif
  xts_gc_sweep();
#ifdef XTS_PROF_H
  size_t end = xts_gc_now();
  ++xts_prof.cycles;
  xts_prof.reclaimed += capacity - xts_prof.capacity;
  if (start && end >= start) xts_prof.pause_ns += end - start;
#endif
}

XTS_GC_INTERNAL void xts_gc_maybe_collect(void) {
  if (!xts_gc_running() || xts_gc_allocated < xts_gc_threshold) return;
#ifdef XTS_GC_ASAN
  // Objects on ASan's fake stack are outside the collector's root range.
  if (__asan_get_current_fake_stack() != NULL) return;
#endif
  xts_gc_collect();
}

