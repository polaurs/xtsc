#ifndef XTS_FS_STREAM_H
#define XTS_FS_STREAM_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct xts_file_stream xts_file_stream;
typedef struct { xts_file_stream *first; } xts_file_scope;
__attribute__((visibility("hidden"))) void xts_enter_file_scope(xts_file_scope *);
__attribute__((visibility("hidden"))) void xts_leave_file_scope(xts_file_scope *);

__attribute__((visibility("hidden"))) size_t xts_file_mark(void);
uint8_t xts_file_close(size_t id, bool publish);
__attribute__((visibility("hidden"))) size_t xts_file_collect(size_t mark, size_t keep);
__attribute__((visibility("hidden"))) void xts_file_drop(size_t handle);

#endif
