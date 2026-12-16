/* The outermost native entry owns the arena. A nested XTS call may return
 * a reference into it. Blocks never move, including when the arena grows. */
#define XTS_OBJECT_SCOPE 1

#include "gc.h"

#include <stdlib.h>

typedef union xts_object_block xts_object_block;
union xts_object_block {
  struct {
    xts_object_block *previous;
    size_t used;
    size_t capacity;
#ifdef XTS_GC_COLLECTOR
    bool marked;
#endif
  } info;
  max_align_t alignment;
};

typedef struct xts_object_buffer {
  void *data;
  struct xts_object_buffer *previous;
#ifdef XTS_PROF_H
  size_t prof_size;
#endif
#ifdef XTS_GC_COLLECTOR
  struct xts_gc_buffer *registration;
#endif
} xts_object_buffer;

#ifdef XTS_GC_COLLECTOR
/* Keep the registry outside the traced payload. References between these
 * records are bookkeeping and do not keep the collections alive. */
typedef struct xts_gc_buffer {
  struct xts_gc_buffer *next;
  struct xts_gc_buffer **link;
  xts_object_buffer *buffer;
  size_t size;
  xts_object_block *owner;
  bool marked;
} xts_gc_buffer;

static void xts_release_gc_buffer(xts_gc_buffer *entry) {
  *entry->link = entry->next;
  if (entry->next != NULL) entry->next->link = entry->link;
  entry->buffer->registration = NULL;
  free(entry);
}
#endif

typedef struct {
  xts_object_block *block;
  xts_object_buffer *buffers;
#ifdef XTS_GC_COLLECTOR
  xts_gc_buffer *gc_buffers;
#endif
} xts_object_scope;

#if defined(XTS_SPLIT_RUNTIME_STATE)
__attribute__((visibility("hidden"))) extern _Thread_local xts_object_scope *xts_active_object_scope;
#else
static _Thread_local xts_object_scope *xts_active_object_scope;
#endif

static void xts_enter_object_scope(xts_object_scope *scope) {
  if (xts_active_object_scope == NULL) xts_active_object_scope = scope;
}

static inline __attribute__((always_inline)) void xts_free_object_buffer(xts_object_buffer *buffer) {
#ifdef XTS_PROF_H
  xts_prof_release(buffer->prof_size, buffer->prof_size);
#endif
  free(buffer->data);
}

static inline __attribute__((always_inline)) void xts_free_object_block(xts_object_block *block) {
#ifdef XTS_PROF_H
  xts_prof_release(block->info.used, block->info.capacity);
#endif
  free(block);
}

static void xts_leave_object_scope(xts_object_scope *scope) {
  if (xts_active_object_scope != scope) return;
  xts_active_object_scope = NULL;
#ifdef XTS_GC_COLLECTOR
  while (scope->gc_buffers != NULL) {
    xts_gc_buffer *entry = scope->gc_buffers;
    xts_free_object_buffer(entry->buffer);
    xts_release_gc_buffer(entry);
  }
#endif
  while (scope->buffers != NULL) {
    xts_object_buffer *buffer = scope->buffers;
    scope->buffers = buffer->previous;
    xts_free_object_buffer(buffer);
  }
  while (scope->block != NULL) {
    xts_object_block *block = scope->block;
    scope->block = block->info.previous;
    xts_free_object_block(block);
  }
}

#ifdef XTS_GC_COLLECTOR
static xts_object_block *xts_object_block_containing(xts_object_scope *scope, const void *pointer) {
  uintptr_t address = (uintptr_t)pointer;
  for (xts_object_block *block = scope->block; block != NULL; block = block->info.previous) {
    uintptr_t low = (uintptr_t)(block + 1);
    if (address >= low && address - low < block->info.used) return block;
  }
  return NULL;
}
#endif

static void xts_replace_object_buffer(xts_object_buffer *buffer, void *replacement, size_t size,
                                      bool scoped, const char *module, size_t line) {
  xts_object_scope *scope = xts_active_object_scope;
#ifdef XTS_GC_COLLECTOR
  if (scope != NULL && xts_gc_running()) {
    xts_gc_buffer *entry = buffer->registration;
    if (entry == NULL) {
      entry = malloc(sizeof(*entry));
      if (entry == NULL) xts_trap("collection registry allocation failed", module, line);
      *entry = (xts_gc_buffer){
        .buffer = buffer,
        .owner = scoped ? NULL : xts_object_block_containing(scope, buffer),
        .next = scope->gc_buffers,
        .link = &scope->gc_buffers,
      };
      if (entry->next != NULL) entry->next->link = &entry->next;
      scope->gc_buffers = entry;
      buffer->registration = entry;
      // Scoped tables may contain entry-lived strings and must remain
      // visible to the marker. Only their lexical owner can free them, so
      // neither the registry nor the buckets should trigger a collection.
      if (!scoped) xts_gc_note_alloc(sizeof(*entry));
    }
    entry->size = size;
    if (!scoped) xts_gc_note_alloc(size);
  } else
#else
  (void)size;
  (void)module;
  (void)line;
#endif
  if (!scoped && scope != NULL && buffer->data == NULL) {
    buffer->previous = scope->buffers;
    scope->buffers = buffer;
  }
  xts_free_object_buffer(buffer);
#ifdef XTS_PROF_H
  buffer->prof_size = size;
  xts_prof.allocated += size;
  xts_prof.used += size;
  xts_prof.capacity += size;
#endif
  buffer->data = replacement;
}

static void *xts_alloc_object(size_t size, size_t align, const char *module, size_t line) {
  xts_object_scope *scope = xts_active_object_scope;
  if (scope == NULL) xts_trap("missing object allocation scope", module, line);
  xts_gc_maybe_collect();
  xts_object_block *block = scope->block;
  size_t padding = 0;
  if (block != NULL) {
    size_t available = block->info.capacity - block->info.used;
    padding = (align - block->info.used % align) % align;
    if (padding > available || size > available - padding) block = NULL;
  }
  if (block == NULL) {
    size_t capacity = size < 4096 ? 4096 : size;
    if (capacity > SIZE_MAX - sizeof(*block)) xts_trap("object size overflow", module, line);
    block = malloc(sizeof(*block) + capacity);
    if (block == NULL) xts_trap("object allocation failed", module, line);
    block->info.previous = scope->block;
    block->info.used = 0;
    block->info.capacity = capacity;
#ifdef XTS_GC_COLLECTOR
    block->info.marked = false;
#endif
    scope->block = block;
#ifdef XTS_PROF_H
    xts_prof.capacity += capacity;
#endif
    xts_gc_note_alloc(sizeof(*block) + capacity);
    padding = 0;
  }
  unsigned char *result = (unsigned char *)(block + 1) + block->info.used + padding;
  block->info.used += padding + size;
#ifdef XTS_PROF_H
  xts_prof.used += padding + size;
  xts_prof.allocated += size;
  ++xts_prof.objects;
#endif
  return result;
}
