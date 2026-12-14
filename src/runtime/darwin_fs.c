// String paths use the same 1023-byte limit as the raw Darwin entry points.
#include "text_utf8.h"
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

uint8_t xts_darwin_path(xts_string text, uint8_t *path) {
  if (text.len >= 1024) return 5;
  size_t size;
  if (!text.len || !xts_text_encode_utf8(text, NULL, SIZE_MAX, &size)) return 1;
  if (size >= 1024) return 5;
  xts_text_encode_utf8(text, path, size, &size);
  if (memchr(path, 0, size)) return 1;
  path[size] = 0;
  return 0;
}

#ifdef XTS_FS_BYTES
#include "bytes_storage.h"

// The caller has already opened and verified a regular file. Consume the
// descriptor even when the length bound or an allocation fails.
uint8_t xts_darwin_read_all(int32_t fd, size_t size, size_t limit, xts_string *storage, size_t *count, bool text) {
  uint8_t code = size > limit ? 14 : 0;
  uint8_t *data = NULL;
  size_t used = 0;
  if (!code && size && !(data = malloc(size))) code = 7;
  while (!code) {
    uint8_t extra;
    size_t available = size - used;
    size_t chunk = available > 1048576 ? 1048576 : available;
    ssize_t n = read(fd, chunk ? data + used : &extra, chunk ? chunk : 1);
    if (n < 0 && errno == EINTR) continue;
    if (n < 0) { code = 7; break; }
    if (n == 0) break;
    if (!chunk) {
      if (size == limit) { code = 14; break; }
      size_t growth = size < 4096 ? 4096 : size;
      size += growth < limit - size ? growth : limit - size;
      uint8_t *grown = realloc(data, size);
      if (!grown) { code = 7; break; }
      data = grown;
      data[used] = extra;
    }
    used += (size_t)n;
  }
  if (close(fd) && !code) code = 8;
  if (!code) {
    if (text) {
      bool valid;
      xts_text_decode_utf8_range(data, used, 0, used, storage, &valid);
      if (!valid) code = 13;
    } else {
      xts_bytes_from_slice(data, used, storage);
    }
    *count = used;
  }
  free(data);
  return code;
}

// Borrowed only for the synchronous call to ioPublish.
bool xts_darwin_buffer(xts_string storage, size_t length, const uint8_t **out) {
  if (!xts_bytes_valid(storage, length)) return false;
  *out = (const uint8_t *)storage.data;
  return true;
}
#endif

#ifdef XTS_STRING_SCOPE
bool xts_darwin_name(const uint8_t *name, size_t length, xts_string *out) {
  bool valid;
  xts_text_decode_utf8_range(name, length, 0, length, out, &valid);
  return valid;
}
#endif

#ifdef XTS_FS_TEXT
// The staging writer releases this temporary on both success and failure.
uint8_t xts_darwin_encode(xts_string text, uint8_t **data, size_t *length) {
  if (!xts_text_encode_utf8(text, NULL, SIZE_MAX, length)) return 13;
  *data = *length ? malloc(*length) : NULL;
  if (*length && !*data) return 7;
  if (!xts_text_encode_utf8(text, *data, *length, length)) {
    free(*data);
    return 13;
  }
  return 0;
}
#endif

#ifdef XTS_FS_STAT
// Report the final entry itself. A trailing slash must not turn a symlink
// into a lookup of its target. Parent components use normal host resolution.
#include <sys/stat.h>
int32_t xts_darwin_stat(uint8_t *path, uint8_t *kind, size_t *size, double *modified_ms) {
  size_t length = strlen((char *)path), end = length;
  while (end > 1 && path[end - 1] == '/') path[--end] = 0;
  struct stat entry;
  int status;
  do { status = lstat((char *)path, &entry); } while (status && errno == EINTR);
  if (status) return -1;
  *kind = S_ISREG(entry.st_mode) ? 1 : S_ISDIR(entry.st_mode) ? 2 : S_ISLNK(entry.st_mode) ? 3 : 0;
  if (length != end && *kind != 2 && *kind != 3) { errno = ENOTDIR; return -1; }
  *size = S_ISREG(entry.st_mode) ? (size_t)entry.st_size : 0;
  *modified_ms = (double)entry.st_mtimespec.tv_sec * 1000 + entry.st_mtimespec.tv_nsec / 1000000;
  return 0;
}
#endif
