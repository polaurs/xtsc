#include "core.h"

#include <stdint.h>
#include <stdlib.h>

size_t c_sum(xts_slice_usize values) {
  size_t total = 0;
  for (size_t index = 0; index < values.len; index++) {
    if (total > SIZE_MAX - values.ptr[index]) {
      abort();
    }
    total += values.ptr[index];
  }
  return total;
}
