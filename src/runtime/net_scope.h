#ifndef XTS_NET_SCOPE_H
#define XTS_NET_SCOPE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define XTS_NET_INTERNAL __attribute__((visibility("hidden")))

typedef struct xts_net_slot xts_net_slot;
typedef struct {
  xts_net_slot *slots;
  size_t count;
  size_t capacity;
  uint32_t free_slot;
  void (*on_retire)(void *, int);
  void *retire_context;
} xts_net_scope;

XTS_NET_INTERNAL void xts_enter_net_scope(xts_net_scope *scope);
XTS_NET_INTERNAL void xts_leave_net_scope(xts_net_scope *scope);

// A nonnegative wait descriptor means that the operation must be retried
// after readiness. Read callers provide writable storage.
XTS_NET_INTERNAL uint8_t xts_tcp_try_io(size_t handle, const void *data, size_t length, bool write,
                                        size_t *count, int *wait_descriptor);
XTS_NET_INTERNAL uint8_t xts_tcp_try_write(size_t handle, const void *data, size_t length, size_t start,
                                           size_t *count, int *wait_descriptor);
XTS_NET_INTERNAL uint8_t xts_tcp_try_accept(size_t listener, size_t *handle, int *wait_descriptor);
XTS_NET_INTERNAL uint8_t xts_tcp_io_timeout_status(size_t handle);

#endif
