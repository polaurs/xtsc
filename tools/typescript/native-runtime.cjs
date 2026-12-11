function nativeRuntime(prefix) {
  return `#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <stdio.h>

typedef struct { const uint16_t *data; size_t len; } xts_string;

void ${prefix}_runtime_error(xts_string message) {
  fputs("ts2xts runtime error: ", stderr);
  for (size_t index = 0; index < message.len; index++) {
    uint32_t point = message.data[index];
    if (point >= 0xd800 && point <= 0xdbff && index + 1 < message.len
        && message.data[index + 1] >= 0xdc00 && message.data[index + 1] <= 0xdfff) {
      point = 0x10000 + ((point - 0xd800) << 10) + message.data[++index] - 0xdc00;
    } else if (point >= 0xd800 && point <= 0xdfff) point = 0xfffd;
    if (point < 0x80) fputc((int)point, stderr);
    else if (point < 0x800) {
      fputc((int)(0xc0 | (point >> 6)), stderr);
      fputc((int)(0x80 | (point & 0x3f)), stderr);
    } else if (point < 0x10000) {
      fputc((int)(0xe0 | (point >> 12)), stderr);
      fputc((int)(0x80 | ((point >> 6) & 0x3f)), stderr);
      fputc((int)(0x80 | (point & 0x3f)), stderr);
    } else {
      fputc((int)(0xf0 | (point >> 18)), stderr);
      fputc((int)(0x80 | ((point >> 12) & 0x3f)), stderr);
      fputc((int)(0x80 | ((point >> 6) & 0x3f)), stderr);
      fputc((int)(0x80 | (point & 0x3f)), stderr);
    }
  }
  fputc('\\n', stderr);
  exit(1);
}

bool ${prefix}_native_string_equal(xts_string left, xts_string right) {
  return left.len == right.len && (left.len == 0 || memcmp(left.data, right.data, left.len * sizeof(uint16_t)) == 0);
}

void ${prefix}_native_join(const xts_string *parts, size_t count, uint16_t *buffer, xts_string *result) {
  size_t offset = 0;
  for (size_t index = 0; index < count; index++) {
    if (parts[index].len != 0) {
      memcpy(buffer + offset, parts[index].data, parts[index].len * sizeof(uint16_t));
      offset += parts[index].len;
    }
  }
  *result = (xts_string){ .data = buffer, .len = offset };
}

static bool js_whitespace(uint16_t character) {
  return (character >= 9 && character <= 13) || character == 32 || character == 160
    || character == 0x1680 || (character >= 0x2000 && character <= 0x200a)
    || character == 0x2028 || character == 0x2029 || character == 0x202f
    || character == 0x205f || character == 0x3000 || character == 0xfeff;
}

static int js_digit(uint16_t character) {
  if (character >= '0' && character <= '9') return character - '0';
  if (character >= 'a' && character <= 'f') return character - 'a' + 10;
  if (character >= 'A' && character <= 'F') return character - 'A' + 10;
  return -1;
}

double ${prefix}_native_to_number(xts_string text) {
  size_t start = 0;
  size_t end = text.len;
  while (start < end && js_whitespace(text.data[start])) start++;
  while (end > start && js_whitespace(text.data[end - 1])) end--;
  if (start == end) return 0;
  const uint16_t *data = text.data + start;
  const size_t length = end - start;
  unsigned base = 0;
  if (length >= 2 && data[0] == '0') {
    if (data[1] == 'x' || data[1] == 'X') base = 16;
    if (data[1] == 'o' || data[1] == 'O') base = 8;
    if (data[1] == 'b' || data[1] == 'B') base = 2;
  }
  if (base) {
    if (length == 2) return NAN;
    for (size_t index = 2; index < length; index++) {
      const int digit = js_digit(data[index]);
      if (digit < 0 || (unsigned)digit >= base) return NAN;
    }
    size_t first = 2;
    while (first < length && data[first] == '0') first++;
    const size_t digits = length - first;
    if (digits == 0) return 0;
    const unsigned bits = base == 16 ? 4 : base == 8 ? 3 : 1;
    if (digits > (1024 + bits - 1) / bits) return INFINITY;
    const size_t bit_count = digits * bits;
    const size_t hexadecimal_digits = (bit_count + 3) / 4;
    const size_t padding = hexadecimal_digits * 4 - bit_count;
    char buffer[264];
    buffer[0] = '0';
    buffer[1] = 'x';
    for (size_t index = 0; index < hexadecimal_digits; index++) {
      unsigned digit = 0;
      for (unsigned bit = 0; bit < 4; bit++) {
        digit <<= 1;
        const size_t offset = index * 4 + bit;
        if (offset < padding) continue;
        const size_t position = offset - padding;
        const unsigned original = (unsigned)js_digit(data[first + position / bits]);
        digit |= (original >> (bits - 1 - position % bits)) & 1;
      }
      buffer[index + 2] = "0123456789abcdef"[digit];
    }
    buffer[hexadecimal_digits + 2] = 0;
    return strtod(buffer, NULL);
  }
  size_t index = (data[0] == '+' || data[0] == '-') ? 1 : 0;
  if (length - index == 8) {
    const char infinity[] = "Infinity";
    bool matches = true;
    for (size_t offset = 0; offset < 8; offset++) {
      if (data[index + offset] != (uint16_t)infinity[offset]) matches = false;
    }
    if (matches) return data[0] == '-' ? -INFINITY : INFINITY;
  }
  size_t digits = 0;
  while (index < length && data[index] >= '0' && data[index] <= '9') { index++; digits++; }
  if (index < length && data[index] == '.') {
    index++;
    while (index < length && data[index] >= '0' && data[index] <= '9') { index++; digits++; }
  }
  if (digits == 0) return NAN;
  if (index < length && (data[index] == 'e' || data[index] == 'E')) {
    index++;
    if (index < length && (data[index] == '+' || data[index] == '-')) index++;
    const size_t exponent = index;
    while (index < length && data[index] >= '0' && data[index] <= '9') index++;
    if (index == exponent) return NAN;
  }
  if (index != length || length == SIZE_MAX) return NAN;
  char local[256];
  char *buffer = length < sizeof(local) ? local : malloc(length + 1);
  if (!buffer) abort();
  for (size_t offset = 0; offset < length; offset++) buffer[offset] = (char)data[offset];
  buffer[length] = 0;
  const double result = strtod(buffer, NULL);
  if (buffer != local) free(buffer);
  return result;
}
`;
}

module.exports = { nativeRuntime };
