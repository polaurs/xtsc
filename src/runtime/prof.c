// Included once in the entry unit, after the optional file and socket tables.
#include "prof.h"
#include <stdio.h>
#ifdef _WIN32
#include <winsock2.h>
#include <windows.h>
#include <psapi.h>
#else
#include <mach/mach.h>
#endif

_Thread_local xts_prof_counters xts_prof;

// Zero for both RSS fields means the OS query failed. Do not allocate XTS
// objects or trigger a collection while observing the program.
__attribute__((visibility("hidden")))
void xts_prof_memory(size_t *rss, size_t *peak, size_t *used, size_t *capacity,
                     size_t *allocated, size_t *objects) {
  *rss = *peak = 0;
#ifdef _WIN32
  PROCESS_MEMORY_COUNTERS info;
  if (K32GetProcessMemoryInfo(GetCurrentProcess(), &info, sizeof(info))) {
    *rss = info.WorkingSetSize;
    *peak = info.PeakWorkingSetSize;
  }
#else
  mach_task_basic_info_data_t info;
  mach_msg_type_number_t count = MACH_TASK_BASIC_INFO_COUNT;
  if (task_info(mach_task_self(), MACH_TASK_BASIC_INFO, (task_info_t)&info, &count) == KERN_SUCCESS) {
    *rss = info.resident_size;
    *peak = info.resident_size_max;
  }
#endif
  *used = xts_prof.used;
  *capacity = xts_prof.capacity;
  *allocated = xts_prof.allocated;
  *objects = xts_prof.objects;
}

__attribute__((visibility("hidden")))
void xts_prof_gc(size_t *cycles, size_t *reclaimed, size_t *pause_ns) {
  *cycles = xts_prof.cycles;
  *reclaimed = xts_prof.reclaimed;
  *pause_ns = xts_prof.pause_ns;
}

__attribute__((visibility("hidden")))
void xts_prof_resources(size_t *files, size_t *sockets, size_t *transfers) {
  *files = *sockets = *transfers = 0;
#ifdef XTS_FS_STREAM_H
  if (xts_current_files) {
    for (xts_file_stream *file = xts_current_files->first; file; file = file->next) {
      ++*files;
      if (file->busy) ++*transfers;
    }
  }
#endif
#ifdef XTS_NET_SCOPE_H
  if (xts_current_net_scope) {
    for (size_t i = 0; i < xts_current_net_scope->count; ++i) {
      if (xts_current_net_scope->slots[i].handle) ++*sockets;
    }
  }
#endif
}

// The cleanup guard is registered last so still-open handles are visible
// before entry teardown. An explicit prof call never prints a report.
static void xts_prof_report(int *guard) {
  (void)guard;
  size_t rss, peak, used, capacity, allocated, objects, cycles, reclaimed, pause;
  size_t files, sockets, transfers;
  xts_prof_memory(&rss, &peak, &used, &capacity, &allocated, &objects);
  xts_prof_gc(&cycles, &reclaimed, &pause);
  xts_prof_resources(&files, &sockets, &transfers);
  fprintf(stderr,
          "{\"memory\":{\"rss\":%zu,\"peakRss\":%zu,\"heapUsed\":%zu,\"heapCapacity\":%zu,"
          "\"allocatedBytes\":%zu,\"objectAllocations\":%zu},"
          "\"gc\":{\"cycles\":%zu,\"reclaimedBytes\":%zu,\"pauseNanos\":%zu},"
          "\"resources\":{\"openFiles\":%zu,\"openSockets\":%zu,\"pendingFileTransfers\":%zu}}\n",
          rss, peak, used, capacity, allocated, objects, cycles, reclaimed, pause,
          files, sockets, transfers);
}
