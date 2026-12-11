#include "core.h"

#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#ifndef BENCH_SUM
#error "BENCH_SUM must name the kernel under test"
#endif

size_t c_sum(xts_slice_usize values);

static size_t checked_add(size_t left, size_t right) {
  if (left > SIZE_MAX - right) {
    abort();
  }
  return left + right;
}

int main(int argc, char **argv) {
  size_t repetitions = argc > 1 ? strtoull(argv[1], NULL, 10) : 20000000;
  size_t seed = argc > 2 ? strtoull(argv[2], NULL, 10) : 17;
  size_t values[16];
  for (size_t index = 0; index < 16; index++) {
    values[index] = index + seed;
  }
  xts_slice_usize input = {.ptr = values, .len = 16};
  volatile size_t sink = 0;
  for (size_t repetition = 0; repetition < repetitions; repetition++) {
    sink = checked_add(sink, BENCH_SUM(input));
  }
  printf("%zu\n", sink);
  return 0;
}
