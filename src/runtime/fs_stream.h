#ifndef XTS_FS_STREAM_H
#define XTS_FS_STREAM_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct xts_file_stream xts_file_stream;
typedef struct { xts_file_stream *first; } xts_file_scope;
__attribute__((visibility("hidden"))) void xts_enter_file_scope(xts_file_scope *);
__attribute__((visibility("hidden"))) void xts_leave_file_scope(xts_file_scope *);

#endif
