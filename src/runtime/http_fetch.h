#ifndef XTS_HTTP_FETCH_H
#define XTS_HTTP_FETCH_H

#include "async_loop.h"

// Included by generated C after the xts_string definition. The request is
// owned by its coroutine frame and may be reused after its continuation runs.
typedef struct xts_http_fetch_request xts_http_fetch_request;
struct xts_http_fetch_request {
  uint8_t code;
  uint32_t status;
  xts_string body;
  xts_async_job *continuation;
  void *transfer;
  void *url;
  uint8_t *bytes;
  size_t used, capacity;
  bool over_limit;
  xts_http_fetch_request *previous, *next;
};

__attribute__((visibility("hidden")))
void xts_http_fetch_start(xts_async_loop *loop, xts_http_fetch_request *request,
                          xts_async_job *continuation, xts_string url, uint32_t timeout_ms);

#endif
