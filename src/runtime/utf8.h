#ifndef XTS_UTF8_H
#define XTS_UTF8_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

// With output == NULL count UTF-16 units and validate before using the arena.
static bool xts_decode_utf8(const uint8_t *input, size_t length, uint16_t *output, size_t *units) {
  size_t position = 0, written = 0;
  while (position < length) {
    uint32_t value = input[position++];
    unsigned continuation = 0;
    uint32_t minimum = 0;
    if (value >= 0xf0 && value <= 0xf4) {
      value &= 0x07; continuation = 3; minimum = 0x10000;
    } else if (value >= 0xe0 && value <= 0xef) {
      value &= 0x0f; continuation = 2; minimum = 0x800;
    } else if (value >= 0xc2 && value <= 0xdf) {
      value &= 0x1f; continuation = 1; minimum = 0x80;
    } else if (value >= 0x80) {
      return false;
    }
    if (continuation > length - position) return false;
    for (unsigned index = 0; index < continuation; ++index) {
      const uint8_t byte = input[position++];
      if ((byte & 0xc0) != 0x80) return false;
      value = (value << 6) | (byte & 0x3f);
    }
    if (value < minimum || value > 0x10ffff || (value >= 0xd800 && value <= 0xdfff)) return false;
    if (value >= 0x10000) {
      value -= 0x10000;
      if (output != NULL) output[written] = (uint16_t)(0xd800 | (value >> 10));
      ++written;
      value = 0xdc00 | (value & 0x3ff);
    }
    if (output != NULL) output[written] = (uint16_t)value;
    ++written;
  }
  *units = written;
  return true;
}

#endif
