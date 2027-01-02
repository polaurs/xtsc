#define XTS_STRING_SCOPE 1

#include "gc.h"

typedef struct xts_string_block {
  struct xts_string_block *previous;
  size_t used;
  size_t capacity;
  unsigned char mark;
  uint16_t data[];
} xts_string_block;

typedef struct {
  xts_string_block *block;
} xts_string_scope;

#ifdef XTS_HTTP_REQUEST_ARENA
// Only synchronous, compiler-proven local destinations may borrow this
// storage. The entry scope and coroutine frames keep their own lifetimes.
typedef struct xts_request_arena {
  struct xts_request_arena *previous;
  size_t used;
  uint16_t data[2048];
} xts_request_arena;

#ifdef XTS_SPLIT_RUNTIME_STATE
__attribute__((visibility("hidden"))) extern _Thread_local xts_request_arena *xts_active_request_arena;
#else
static _Thread_local xts_request_arena *xts_active_request_arena;
#endif

static void xts_enter_request_arena(xts_request_arena *arena) {
  arena->previous = xts_active_request_arena;
  arena->used = 0;
  xts_active_request_arena = arena;
}

static void xts_leave_request_arena(xts_request_arena *arena) {
  xts_active_request_arena = arena->previous;
}
#endif

typedef struct {
  xts_string_scope scope;
  uint16_t buffer[64];
#ifdef XTS_HTTP_REQUEST_ARENA
  xts_request_arena *request;
#endif
} xts_local_string;

#if defined(XTS_SPLIT_RUNTIME_STATE)
__attribute__((visibility("hidden"))) extern _Thread_local xts_string_scope *xts_active_string_scope;
#else
static _Thread_local xts_string_scope *xts_active_string_scope;
#endif

static void xts_enter_string_scope(xts_string_scope *scope) {
  if (xts_active_string_scope == NULL) xts_active_string_scope = scope;
}

static inline __attribute__((always_inline)) void xts_free_string_block(xts_string_block *block) {
#ifdef XTS_PROF_H
  xts_prof_release(block->used * sizeof(uint16_t), block->capacity * sizeof(uint16_t));
#endif
  free(block);
}

static void xts_free_string_blocks(xts_string_scope *scope) {
  while (scope->block != NULL) {
    xts_string_block *block = scope->block;
    scope->block = block->previous;
    xts_free_string_block(block);
  }
}

static void xts_release_local_string(xts_local_string *local) {
  xts_free_string_blocks(&local->scope);
}

// All operands are live, but no result has been written yet. Recycle a
// single overflow block only if none of the operands read from that block.
// A short replacement should release it, as should a large drop in size.
static void xts_recycle_join(xts_local_string *next, xts_local_string *owner,
                             const xts_string *parts, size_t count) {
  xts_string_block *block = owner->scope.block;
  if (!block || block->previous) return;
#ifdef XTS_HTTP_REQUEST_ARENA
  if (next->request) return;
#endif
  size_t units = 0;
  for (size_t i = 0; i < count; ++i) {
    if (parts[i].len > block->capacity - units) return;
    if (parts[i].len && (uintptr_t)parts[i].data - (uintptr_t)block->data < block->used * sizeof(uint16_t)) return;
    units += parts[i].len;
  }
  if (units <= sizeof(next->buffer) / sizeof(*next->buffer) ||
      (block->capacity > 1024 && units < block->capacity / 2)) return;
#ifdef XTS_PROF_H
  xts_prof_release(block->used * sizeof(uint16_t), 0);
#endif
  block->used = 0;
  next->scope.block = block;
  owner->scope.block = NULL;
}

// A write may read the old value more than once, in any order. Commit only
// after evaluating the whole RHS in separate storage. Move overflow blocks
// instead of copying their contents or keeping every version until scope exit.
static xts_string xts_replace_local_string(xts_local_string *owner, xts_string old,
                                            xts_local_string *next, xts_string value) {
  // A recycled block may have the same address but now belongs to next.
  if (value.data == old.data && (!next || !next->scope.block)) return value;
  xts_release_local_string(owner);
  if (next && value.data == next->buffer) {
    memcpy(owner->buffer, next->buffer, value.len * sizeof(uint16_t));
    value.data = owner->buffer;
  } else if (next) {
    owner->scope = next->scope;
    next->scope.block = NULL;
  }
  return value;
}

// A scope can span several resumes. The loop also owns a list of active
// slots so a failed wait can release them after I/O stops, before frames drop.
typedef struct xts_frame_buffer {
  xts_local_string local;
  struct xts_frame_buffer *next, **link;
} xts_frame_buffer;

static xts_local_string *xts_open_frame_buffer(xts_frame_buffer **head, xts_frame_buffer *slot) {
  slot->link = head;
  slot->next = *head;
  if (*head) (*head)->link = &slot->next;
  *head = slot;
  return &slot->local;
}

static void xts_drop_frame_buffer(xts_frame_buffer *slot) {
  if (!slot->link) return;
  *slot->link = slot->next;
  if (slot->next) slot->next->link = slot->link;
  slot->link = NULL;
  slot->next = NULL;
  xts_release_local_string(&slot->local);
}

static void xts_leave_string_scope(xts_string_scope *scope) {
  if (xts_active_string_scope != scope) return;
  xts_active_string_scope = NULL;
  xts_free_string_blocks(scope);
}

static uint16_t *xts_alloc_string_in(xts_string_scope *scope, size_t length, const char *file, int line) {
  if (scope == NULL) xts_trap("missing string allocation scope", file, line);
  if (scope == xts_active_string_scope) xts_gc_maybe_collect();
  xts_string_block *block = scope->block;
  if (block == NULL || length > block->capacity - block->used) {
    size_t capacity = length < 1024 ? 1024 : length;
    if (capacity > (SIZE_MAX - sizeof(*block)) / sizeof(uint16_t))
      xts_trap("string length overflow", file, line);
    block = malloc(sizeof(*block) + capacity * sizeof(uint16_t));
    if (block == NULL) xts_trap("string allocation failed", file, line);
    block->previous = scope->block;
    block->used = 0;
    block->capacity = capacity;
    block->mark = 0;
    scope->block = block;
#ifdef XTS_PROF_H
    xts_prof.capacity += capacity * sizeof(uint16_t);
#endif
    if (scope == xts_active_string_scope) xts_gc_note_alloc(sizeof(*block) + capacity * sizeof(uint16_t));
  }
  uint16_t *result = block->data + block->used;
  block->used += length;
#ifdef XTS_PROF_H
  xts_prof.used += length * sizeof(uint16_t);
  xts_prof.allocated += length * sizeof(uint16_t);
#endif
  return result;
}

static uint16_t *xts_alloc_string(size_t length, const char *file, int line) {
  return xts_alloc_string_in(xts_active_string_scope, length, file, line);
}

static uint16_t *xts_string_target(xts_local_string *local, size_t units, const char *file, int line) {
  if (local == NULL) return xts_alloc_string(units, file, line);
  if (units <= sizeof(local->buffer) / sizeof(*local->buffer)) return local->buffer;
#ifdef XTS_NO_ALLOC
  xts_trap("inline text capacity exceeded", file, line);
#else
#ifdef XTS_HTTP_REQUEST_ARENA
  // Use the owner's arena, not the current handler's. A caller may pass
  // a destination through a nested synchronous request.
  xts_request_arena *arena = local->request;
  if (arena && units <= sizeof(arena->data) / sizeof(*arena->data) - arena->used) {
    uint16_t *data = arena->data + arena->used;
    arena->used += units;
    return data;
  }
#endif
  return xts_alloc_string_in(&local->scope, units, file, line);
#endif
}

static xts_string xts_snapshot_string(xts_string view, xts_local_string *local,
                                      const char *file, int line) {
  if (!view.len) return (xts_string){0};
  uint16_t *data = xts_string_target(local, view.len, file, line);
  memcpy(data, view.data, view.len * sizeof(uint16_t));
  return (xts_string){.data = data, .len = view.len};
}

// Host storage must remain readable until this copy completes. An empty
// view needs no backing address. Never retain or free the host pointer.
static xts_string xts_copy_native_string(xts_string view, xts_local_string *local,
                                         const char *file, int line) {
  if (!view.len) return (xts_string){0};
  uintptr_t start = (uintptr_t)view.data;
  if (!view.data || start % _Alignof(uint16_t))
    xts_trap("invalid native string data", file, line);
  if (view.len > (SIZE_MAX - sizeof(xts_string_block)) / sizeof(uint16_t) ||
      view.len > (UINTPTR_MAX - start) / sizeof(uint16_t))
    xts_trap("native string length overflow", file, line);
  return xts_snapshot_string(view, local, file, line);
}

static xts_string xts_join_strings_in(const xts_string *parts, size_t count,
                                      xts_local_string *local, const char *file, int line) {
  size_t length = 0;
  for (size_t index = 0; index < count; ++index) {
    if (parts[index].len > SIZE_MAX - length) xts_trap("string length overflow", file, line);
    length += parts[index].len;
  }
  if (length == 0) return (xts_string){0};
  uint16_t *result = xts_string_target(local, length, file, line);
  size_t offset = 0;
  for (size_t index = 0; index < count; ++index) {
    xts_string part = parts[index];
    if (part.len != 0) memcpy(result + offset, part.data, part.len * sizeof(uint16_t));
    offset += part.len;
  }
  return (xts_string){.data = result, .len = length};
}

static xts_string xts_join_strings(const xts_string *parts, size_t count, const char *file, int line) {
  return xts_join_strings_in(parts, count, NULL, file, line);
}

static xts_string xts_copy_string_in(xts_string_scope *scope, xts_string value, const char *file, int line) {
  if (value.len == 0) return (xts_string){0};
  uint16_t *result = xts_alloc_string_in(scope, value.len, file, line);
  memcpy(result, value.data, value.len * sizeof(uint16_t));
  return (xts_string){.data = result, .len = value.len};
}

static xts_string xts_own_string(xts_string value, const char *file, int line) {
  return xts_copy_string_in(xts_active_string_scope, value, file, line);
}

// Parameters may be C borrows or recent XTS allocations. Checking only the
// current block avoids both a second copy after a join and a scan of the arena.
static xts_string xts_capture_string(xts_string value, const char *file, int line) {
  if (value.len == 0) return (xts_string){0};
  xts_string_block *block = xts_active_string_scope ? xts_active_string_scope->block : NULL;
  if (block && (uintptr_t)value.data >= (uintptr_t)block->data && value.len <= block->used) {
    uintptr_t offset = (uintptr_t)value.data - (uintptr_t)block->data;
    if (offset % sizeof(uint16_t) == 0 &&
        offset / sizeof(uint16_t) <= block->used - value.len) return value;
  }
  return xts_own_string(value, file, line);
}
