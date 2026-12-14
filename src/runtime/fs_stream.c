// One table per native entry. Only its owner resolves or retires a token.
// A pending transfer borrows a stable entry and prevents close until delivered.
#include "fs_stream.h"
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
#ifndef _WIN32
#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#endif

struct xts_file_stream {
  xts_file_stream *next;
  size_t handle;
  bool writing, busy;
  uint8_t failed;
#ifdef _WIN32
  HANDLE file;
  FILE_RENAME_INFO *target;
#else
  int file, parent;
  char stage[40], target[1024];
  dev_t device;
  ino_t inode;
  mode_t mode;
#endif
};

static _Thread_local xts_file_scope *xts_current_files;
static _Atomic size_t xts_next_file = 1;

void xts_enter_file_scope(xts_file_scope *scope) {
  if (!xts_current_files) xts_current_files = scope;
}

#ifdef _WIN32
static uint8_t stream_open(xts_file_stream *s, xts_string path) {
  wchar_t name[1024];
  uint8_t code = xts_fs_string_path(path, name);
  if (code) return code;
  return s->writing ? xts_fs_stage(name, &s->file, &s->target) : xts_fs_open_name(name, &s->file);
}

static uint8_t stream_finish(xts_file_stream *s, bool publish) {
  if (!s->writing) return CloseHandle(s->file) ? 0 : 8;
  uint8_t code = publish ? s->failed : 0;
  if (publish && !code && !FlushFileBuffers(s->file)) code = xts_fs_error(GetLastError());
  return xts_fs_finish(s->file, s->target, code, publish);
}
#else
static uint8_t stream_error(int error) {
  switch (error) {
    case EINVAL: return 1;
    case ENOENT: return 2;
    case EPERM: case EACCES: case EROFS: return 3;
    case EISDIR: case ENOTDIR: return 4;
    case ENAMETOOLONG: return 5;
    case ENOSPC: case EDQUOT: return 6;
    default: return 7;
  }
}

static uint8_t stream_stage(xts_file_stream *s, const char *leaf) {
  struct stat st;
  if (!*leaf) return 4;
  if (fstat(s->parent, &st)) return stream_error(errno);
  // Do not keep a named temporary in a directory where another uid can
  // substitute the entry during a long-running stream.
  if ((st.st_mode & 0022) && !(st.st_mode & S_ISVTX)) return 3;
  s->mode = 0600;
  if (!fstatat(s->parent, leaf, &st, AT_SYMLINK_NOFOLLOW)) {
    if (!S_ISREG(st.st_mode)) return 4;
    s->mode = st.st_mode & 0777;
  } else if (errno != ENOENT) return stream_error(errno);
  strcpy(s->target, leaf);
  strcpy(s->stage, ".xts-stream.XXXXXX");
  s->file = mkostempsat_np(s->parent, s->stage, 0, O_CLOEXEC);
  if (s->file < 0) return stream_error(errno);
  if (fstat(s->file, &st)) {
    close(s->file);
    unlinkat(s->parent, s->stage, 0);
    return 7;
  }
  s->device = st.st_dev;
  s->inode = st.st_ino;
  return 0;
}

static uint8_t stream_open(xts_file_stream *s, xts_string path) {
  char name[1024];
  uint8_t code = xts_darwin_path(path, (uint8_t *)name);
  if (code) return code;
  if (!s->writing) {
    do { s->file = open(name, O_RDONLY | O_NONBLOCK | O_CLOEXEC); } while (s->file < 0 && errno == EINTR);
    if (s->file < 0) return stream_error(errno);
    struct stat st;
    code = fstat(s->file, &st) ? stream_error(errno) : S_ISREG(st.st_mode) ? 0 : 4;
    if (code) close(s->file);
    return code;
  }
  char *leaf = strrchr(name, '/');
  const char *parent = leaf ? (leaf == name ? "/" : name) : ".";
  if (leaf) *leaf++ = 0;
  else leaf = name;
  do { s->parent = open(parent, O_DIRECTORY | O_CLOEXEC); } while (s->parent < 0 && errno == EINTR);
  if (s->parent < 0) return stream_error(errno);
  code = stream_stage(s, leaf);
  if (code) close(s->parent);
  return code;
}

static uint8_t stream_finish(xts_file_stream *s, bool publish) {
  if (!s->writing) return close(s->file) ? 8 : 0;
  uint8_t code = publish ? s->failed : 0;
  if (publish && !code && (fchmod(s->file, s->mode) || fsync(s->file))) code = stream_error(errno);
  // Retain a descriptor through the identity check to prevent inode reuse.
  int guard = fcntl(s->file, F_DUPFD_CLOEXEC, 0);
  if (guard < 0 && !code) code = 7;
  struct stat st;
  bool owned = !fstatat(s->parent, s->stage, &st, AT_SYMLINK_NOFOLLOW) &&
               st.st_dev == s->device && st.st_ino == s->inode;
  if (close(s->file) && !code) code = 8;
  if (!owned && !code) code = 12;
  if (publish && !code && renameat(s->parent, s->stage, s->parent, s->target)) code = stream_error(errno);
  if (owned && (!publish || code) && unlinkat(s->parent, s->stage, 0) && !code) code = stream_error(errno);
  if (guard >= 0) close(guard);
  close(s->parent);
  return code;
}
#endif

void xts_leave_file_scope(xts_file_scope *scope) {
  if (xts_current_files != scope) return;
  while (scope->first) {
    xts_file_stream *s = scope->first;
    scope->first = s->next;
    stream_finish(s, false);
    free(s);
  }
  xts_current_files = NULL;
}

uint8_t xts_file_open(xts_string path, bool writing, size_t *handle) {
  if (!xts_current_files) return 15;
  xts_file_stream *s = calloc(1, sizeof(*s));
  if (!s) return 7;
  s->writing = writing;
  size_t id = atomic_fetch_add_explicit(&xts_next_file, 1, memory_order_relaxed);
  if (id == 0) abort();
  uint8_t code = stream_open(s, path);
  if (code) { free(s); return code; }
  *handle = s->handle = id;
  s->next = xts_current_files->first;
  xts_current_files->first = s;
  return 0;
}

static xts_file_stream **stream_lookup(size_t id) {
  if (!xts_current_files) return NULL;
  xts_file_stream **link = &xts_current_files->first;
  while (*link && (*link)->handle != id) link = &(*link)->next;
  return *link ? link : NULL;
}

static uint8_t stream_acquire(size_t id, bool writing, size_t capacity, size_t length, xts_file_stream **out) {
  xts_file_stream **link = stream_lookup(id);
  if (!link || (*link)->writing != writing) return 15;
  xts_file_stream *s = *link;
  if (s->busy) return 16;
  if (s->failed) return s->failed;
  if (length > capacity || (!writing && !length)) {
    if (writing) s->failed = 1;
    return 1;
  }
  s->busy = true;
  *out = s;
  return 0;
}

static uint8_t stream_transfer(xts_file_stream *s, void *bytes, size_t length, size_t *count) {
  *count = 0;
#ifdef _WIN32
  if (s->writing) {
    s->failed = xts_fs_write_chunks(s->file, bytes, length);
    if (!s->failed) *count = length;
  } else {
    DWORD n;
    if (!ReadFile(s->file, bytes, xts_fs_chunk(length), &n, NULL)) return xts_fs_error(GetLastError());
    *count = n;
  }
#else
  while (*count < length) {
    size_t chunk = length - *count;
    if (chunk > 1048576) chunk = 1048576;
    ssize_t n = s->writing ? write(s->file, (uint8_t *)bytes + *count, chunk) : read(s->file, bytes, chunk);
    if (n < 0 && errno == EINTR) continue;
    if (n < 0 || (s->writing && !n)) {
      uint8_t code = n < 0 ? stream_error(errno) : 7;
      if (s->writing) s->failed = code;
      return code;
    }
    *count += (size_t)n;
    if (!s->writing) break;
  }
#endif
  return s->failed;
}

uint8_t xts_file_read(size_t id, uint8_t *bytes, size_t length, size_t *count) {
  xts_file_stream *s;
  uint8_t code = stream_acquire(id, false, length, length, &s);
  if (code) return code;
  code = stream_transfer(s, bytes, length, count);
  s->busy = false;
  return code;
}

typedef struct { const uint8_t *data; size_t length; } xts_file_bytes;
uint8_t xts_file_write(size_t id, xts_file_bytes bytes, size_t length) {
  xts_file_stream *s;
  uint8_t code = stream_acquire(id, true, bytes.length, length, &s);
  if (code) return code;
  size_t count;
  code = stream_transfer(s, (void *)bytes.data, length, &count);
  s->busy = false;
  return code;
}

uint8_t xts_file_close(size_t id, bool publish) {
  xts_file_stream **link = stream_lookup(id);
  if (!link || (publish && !(*link)->writing)) return 15;
  xts_file_stream *s = *link;
  if (s->busy) return 16;
  *link = s->next;
  uint8_t code = stream_finish(s, publish);
  free(s);
  return code;
}
