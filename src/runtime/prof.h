#ifndef XTS_PROF_H
#define XTS_PROF_H

#include <stddef.h>

// Emitted only for a reachable prof API or --metrics. All units in a native
// image use the same counters on this thread, including nested XTS calls.
typedef struct {
  size_t used, capacity, allocated, objects;
  size_t cycles, reclaimed, pause_ns;
} xts_prof_counters;

__attribute__((visibility("hidden"))) extern _Thread_local xts_prof_counters xts_prof;

static inline void xts_prof_release(size_t used, size_t capacity) {
  xts_prof.used -= used;
  xts_prof.capacity -= capacity;
}

#endif
