#ifndef XTS_BYTES_STORAGE_H
#define XTS_BYTES_STORAGE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

// Only the logical bytes are public. Reject forged lengths and nonzero
// padding before a byte access or filesystem operation.
static bool xts_bytes_valid(xts_string storage, size_t length) {
  const uint8_t *data = (const uint8_t *)storage.data;
  return storage.len == length / 2 + length % 2 && storage.len <= SIZE_MAX / 2 &&
         (length == 0 || data != NULL) && (length % 2 == 0 || data[length] == 0);
}

#ifdef XTS_STRING_SCOPE
// Keep the base pointer in a managed string, including for slices of other
// buffers. The final unused byte must never expose uninitialized storage.
static uint8_t *xts_bytes_alloc_in(xts_local_string *local, size_t length, xts_string *out) {
  if (length == 0) {
    *out = (xts_string){0};
    return NULL;
  }
  const size_t units = length / 2 + length % 2;
  uint16_t *storage;
  if (!local) storage = xts_alloc_string(units, "bytes.Buffer", 0);
  else if (units <= sizeof(local->buffer) / sizeof(*local->buffer)) storage = local->buffer;
  else storage = xts_alloc_string_in(&local->scope, units, "bytes.Buffer", 0);
  if (length % 2 != 0) storage[units - 1] = 0;
  *out = (xts_string){.data = storage, .len = units};
  return (uint8_t *)storage;
}

static void xts_bytes_from_slice_in(xts_local_string *local, const uint8_t *data, size_t length, xts_string *out) {
  uint8_t *storage = xts_bytes_alloc_in(local, length, out);
  if (length != 0) memcpy(storage, data, length);
}

static void xts_bytes_from_slice(const uint8_t *data, size_t length, xts_string *out) {
  xts_bytes_from_slice_in(NULL, data, length, out);
}
#endif

#endif
