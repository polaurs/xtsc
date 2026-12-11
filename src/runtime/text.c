/* Included by the native emitter after strings.c. Positions and lengths count
 * UTF-16 code units, matching the language string representation. */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

static int32_t xts_text_index_of(xts_string text, xts_string part) {
  if (part.len == 0) return 0;
  if (part.len > text.len) return -1;
  for (size_t at = 0; at + part.len <= text.len; at++) {
    if (memcmp(text.data + at, part.data, part.len * sizeof(uint16_t)) == 0) {
      if (at > (size_t)INT32_MAX) xts_trap("string index out of range", "strings.indexOf", 0);
      return (int32_t)at;
    }
  }
  return -1;
}

static bool xts_text_starts_with(xts_string text, xts_string part) {
  if (part.len > text.len) return false;
  return part.len == 0 || memcmp(text.data, part.data, part.len * sizeof(uint16_t)) == 0;
}

static bool xts_text_ends_with(xts_string text, xts_string part) {
  if (part.len > text.len) return false;
  return part.len == 0
      || memcmp(text.data + (text.len - part.len), part.data, part.len * sizeof(uint16_t)) == 0;
}

static bool xts_text_includes(xts_string text, xts_string part) {
  if (part.len == 0) return true;
  if (part.len > text.len) return false;
  for (size_t at = 0; at + part.len <= text.len; at++) {
    if (memcmp(text.data + at, part.data, part.len * sizeof(uint16_t)) == 0) return true;
  }
  return false;
}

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

static bool xts_text_matches_ascii_range(xts_string text, const uint8_t *bytes, size_t length,
                                         size_t start, size_t end) {
  if (start > end || end > length || text.len != end - start) return false;
  for (size_t i = 0; i < text.len; ++i) {
    const uint16_t unit = text.data[i];
    if (unit > 0x7f || unit != bytes[start + i]) return false;
  }
  return true;
}

#define xts_text_matches_ascii(text, bytes, start, end) \
  xts_text_matches_ascii_range(text, (bytes).data, (bytes).length, start, end)

static bool xts_text_encode_utf8_into(xts_string text, uint8_t *output, size_t capacity,
                                      size_t offset, size_t *length) {
  if (offset > capacity || (output == NULL && capacity != 0)) return false;
  if (!xts_text_encode_utf8(text, NULL, capacity - offset, length)) return false;
  if (*length == 0) return true;
  return xts_text_encode_utf8(text, output + offset, capacity - offset, length);
}

#ifdef XTS_STRING_SCOPE
#include "utf8.h"

static void xts_text_decode_utf8_range(const uint8_t *bytes, size_t length,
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
  uint16_t *storage = xts_alloc_string(units, "strings.decodeUtf8", 0);
  if (!xts_decode_utf8(bytes + start, end - start, storage, &units)) return;
  *out = (xts_string){.data = storage, .len = units};
  *valid = true;
}

// The emitter assigns the C type of the slice. Its arguments are temporaries.
#define xts_text_decode_utf8(bytes, start, end, out, valid) \
  xts_text_decode_utf8_range((bytes).data, (bytes).length, start, end, out, valid)

static xts_string xts_text_slice(xts_string text, size_t start, size_t end) {
  size_t length = end - start;
  if (length == 0) return (xts_string){0};
  uint16_t *data = xts_alloc_string(length, "strings.substring", 0);
  memcpy(data, text.data + start, length * sizeof(uint16_t));
  return (xts_string){.data = data, .len = length};
}

static size_t xts_text_bound(int32_t value, size_t length) {
  if (value <= 0) return 0;
  if ((uint64_t)value >= length) return length;
  return (size_t)value;
}

static void xts_text_substring(xts_string text, int32_t start, int32_t end, xts_string *out) {
  size_t from = xts_text_bound(start, text.len);
  size_t to = xts_text_bound(end, text.len);
  if (from > to) {
    size_t swap = from;
    from = to;
    to = swap;
  }
  *out = xts_text_slice(text, from, to);
}

static bool xts_text_space(uint16_t unit) {
  return unit == 0x0009 || unit == 0x000A || unit == 0x000B || unit == 0x000C
      || unit == 0x000D || unit == 0x0020 || unit == 0x00A0 || unit == 0x1680
      || (unit >= 0x2000 && unit <= 0x200A) || unit == 0x2028 || unit == 0x2029
      || unit == 0x202F || unit == 0x205F || unit == 0x3000 || unit == 0xFEFF;
}

static void xts_text_trim_range(xts_string text, bool start, bool end, xts_string *out) {
  size_t from = 0;
  size_t to = text.len;
  if (start) {
    while (from < to && xts_text_space(text.data[from])) from++;
  }
  if (end) {
    while (to > from && xts_text_space(text.data[to - 1])) to--;
  }
  *out = xts_text_slice(text, from, to);
}

static void xts_text_trim(xts_string text, xts_string *out) {
  xts_text_trim_range(text, true, true, out);
}

static void xts_text_trim_start(xts_string text, xts_string *out) {
  xts_text_trim_range(text, true, false, out);
}

static void xts_text_trim_end(xts_string text, xts_string *out) {
  xts_text_trim_range(text, false, true, out);
}
#endif

static uint8_t xts_text_parse_int(xts_string text, int32_t *out) {
  if (out == NULL) xts_trap("missing parse result", "strings.parseInt", 0);
  size_t at = 0;
  bool negative = false;
  if (at < text.len && (text.data[at] == '+' || text.data[at] == '-')) {
    negative = text.data[at] == '-';
    at++;
  }
  if (at == text.len) return 1;
  uint64_t magnitude = 0;
  uint64_t limit = negative ? 2147483648ULL : 2147483647ULL;
  for (; at < text.len; at++) {
    uint16_t unit = text.data[at];
    if (unit < '0' || unit > '9') return 2;
    uint64_t digit = (uint64_t)(unit - '0');
    if (magnitude > (limit - digit) / 10) return 3;
    magnitude = magnitude * 10 + digit;
  }
  if (negative && magnitude == 2147483648ULL) {
    *out = INT32_MIN;
  } else if (negative) {
    *out = -(int32_t)magnitude;
  } else {
    *out = (int32_t)magnitude;
  }
  return 0;
}
