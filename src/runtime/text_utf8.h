#ifndef XTS_TEXT_UTF8_H
#define XTS_TEXT_UTF8_H

// Shared by strings, bytes and file I/O. Include after the string runtime.
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

// Measure and validate before writing so failed calls cannot modify output.
static bool xts_text_encode_utf8(xts_string text, uint8_t *output, size_t capacity, size_t *length) {
  static const uint8_t lead[] = {0, 0, 0xc0, 0xe0, 0xf0};
  size_t written = 0;
  for (size_t at = 0; at < text.len; ++at) {
    uint32_t point = text.data[at];
    if (point >= 0xd800 && point <= 0xdfff) {
      if (point > 0xdbff || at + 1 == text.len) return false;
      const uint32_t low = text.data[++at];
      if (low < 0xdc00 || low > 0xdfff) return false;
      point = 0x10000 + ((point - 0xd800) << 10) + (low - 0xdc00);
    }
    const size_t width = point < 0x80 ? 1 : point < 0x800 ? 2 : point < 0x10000 ? 3 : 4;
    if (width > capacity - written) return false;
    if (output != NULL) {
      for (size_t byte = width - 1; byte > 0; --byte) {
        output[written + byte] = (uint8_t)(0x80 | (point & 0x3f));
        point >>= 6;
      }
      output[written] = (uint8_t)(lead[width] | point);
    }
    written += width;
  }
  *length = written;
  return true;
}

#ifdef XTS_STRING_SCOPE
#include "utf8.h"

static uint16_t *xts_text_target(xts_local_string *destination, size_t units, const char *operation) {
  return xts_string_target(destination, units, operation, 0);
}

static void xts_text_decode_utf8_range_in(xts_local_string *destination, const uint8_t *bytes, size_t length,
                                          size_t start, size_t end, xts_string *out, bool *valid) {
  *valid = false;
  if (start > end || end > length) return;
  if (start == end) {
    *out = (xts_string){0};
    *valid = true;
    return;
  }
  size_t units;
  if (!xts_decode_utf8(bytes + start, end - start, NULL, &units)) return;
  uint16_t *storage = xts_text_target(destination, units, "strings.decodeUtf8");
  if (!xts_decode_utf8(bytes + start, end - start, storage, &units)) return;
  *out = (xts_string){.data = storage, .len = units};
  *valid = true;
}

static void xts_text_decode_utf8_range(const uint8_t *bytes, size_t length,
                                       size_t start, size_t end, xts_string *out, bool *valid) {
  xts_text_decode_utf8_range_in(NULL, bytes, length, start, end, out, valid);
}
#endif

#endif
