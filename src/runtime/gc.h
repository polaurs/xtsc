#ifndef XTS_GC_H
#define XTS_GC_H

#include <stddef.h>

#ifdef XTS_GC_COLLECTOR
#include "async_loop.h"

// Unit 1 owns the collector and serves allocations from every module.
#ifdef XTS_SPLIT_RUNTIME_STATE
#define XTS_GC_INTERNAL __attribute__((visibility("hidden")))
#else
#define XTS_GC_INTERNAL static
#endif
XTS_GC_INTERNAL bool xts_gc_running(void);
XTS_GC_INTERNAL void xts_gc_maybe_collect(void);
XTS_GC_INTERNAL void xts_gc_note_alloc(size_t bytes);
#else
static inline void xts_gc_maybe_collect(void) {}
static inline void xts_gc_note_alloc(size_t bytes) { (void)bytes; }
#endif

#endif
