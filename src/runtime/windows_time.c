#include <time.h>
#include <stdint.h>

// Translate the two clock IDs used by time.xts and widen Win32's 32-bit tv_nsec.
int xts_windows_clock_gettime(int32_t clock, size_t *result) {
  struct timespec value;
  if (clock_gettime(clock == 6 ? CLOCK_MONOTONIC : CLOCK_REALTIME, &value) != 0) return -1;
  result[0] = (size_t)value.tv_sec;
  result[1] = (size_t)value.tv_nsec;
  return 0;
}
