#include "bytes_storage.h"

static const uint8_t *xts_bytes_data(xts_string storage, size_t length) {
  if (!xts_bytes_valid(storage, length))
    xts_trap("invalid bytes.Buffer length", "bytes.Buffer", 0);
  return (const uint8_t *)storage.data;
}

static bool xts_bytes_at(xts_string storage, size_t length, size_t index, uint8_t *out) {
  const uint8_t *data = xts_bytes_data(storage, length);
  if (index >= length) return false;
  *out = data[index];
  return true;
}

#ifdef XTS_STRING_SCOPE
#define xts_bytes_from_in(local, input, out) xts_bytes_from_slice_in(local, (input).data, (input).length, out)
#define xts_bytes_from(input, out) xts_bytes_from_in(NULL, input, out)
#define xts_bytes_from_utf8(...) xts_bytes_from_utf8_in(NULL, __VA_ARGS__)
#define xts_bytes_slice(...) xts_bytes_slice_in(NULL, __VA_ARGS__)
#define xts_bytes_concat(...) xts_bytes_concat_in(NULL, __VA_ARGS__)

static bool xts_bytes_from_utf8_in(xts_local_string *local, xts_string text, xts_string *out, size_t *length) {
  if (!xts_text_encode_utf8(text, NULL, SIZE_MAX, length)) return false;
  uint8_t *storage = xts_bytes_alloc_in(local, *length, out);
  return xts_text_encode_utf8(text, storage, *length, length);
}

static void xts_bytes_to_utf8_in(xts_local_string *destination, xts_string storage, size_t length,
                                 xts_string *out, bool *valid) {
  xts_text_decode_utf8_range_in(destination, xts_bytes_data(storage, length), length, 0, length, out, valid);
}

static void xts_bytes_to_utf8(xts_string storage, size_t length, xts_string *out, bool *valid) {
  xts_bytes_to_utf8_in(NULL, storage, length, out, valid);
}

static void xts_bytes_slice_in(xts_local_string *local, xts_string storage, size_t length, size_t start, size_t end,
                            xts_string *out, size_t *size) {
  const uint8_t *data = xts_bytes_data(storage, length);
  if (end > length) end = length;
  *size = start < end ? end - start : 0;
  xts_bytes_from_slice_in(local, *size == 0 ? NULL : data + start, *size, out);
}

static void xts_bytes_concat_in(xts_local_string *local, xts_string left, size_t left_length, xts_string right, size_t right_length,
                             xts_string *out) {
  const uint8_t *a = xts_bytes_data(left, left_length);
  const uint8_t *b = xts_bytes_data(right, right_length);
  if (left_length > SIZE_MAX - right_length)
    xts_trap("bytes.Buffer length overflow", "bytes.concat", 0);
  uint8_t *storage = xts_bytes_alloc_in(local, left_length + right_length, out);
  if (left_length != 0) memcpy(storage, a, left_length);
  if (right_length != 0) memcpy(storage + left_length, b, right_length);
}
#endif
