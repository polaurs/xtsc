#include "net_scope.h"

#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <poll.h>
#include <stdbool.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/uio.h>
#include <unistd.h>

enum {
  XTS_NET_OK = 0,
  XTS_NET_INVALID_ARGUMENT,
  XTS_NET_PERMISSION,
  XTS_NET_ADDRESS_IN_USE,
  XTS_NET_ADDRESS_UNAVAILABLE,
  XTS_NET_CONNECTION_REFUSED,
  XTS_NET_DISCONNECTED,
  XTS_NET_TIMED_OUT,
  XTS_NET_WOULD_BLOCK,
  XTS_NET_CLOSED,
  XTS_NET_RESOURCE_LIMIT,
  XTS_NET_INTERRUPTED,
  XTS_NET_IO_ERROR
};

enum { XTS_NET_SLOT_BITS = 20, XTS_NET_SLOT_MASK = (1 << XTS_NET_SLOT_BITS) - 1 };
enum { XTS_NET_UDP_MAX_PAYLOAD = 65507, XTS_NET_UDP6_MAX_PAYLOAD = 65527 };
_Static_assert(SIZE_MAX == UINT64_MAX, "XTS net requires a 64-bit native target");

typedef enum {
  XTS_NET_TCP_LISTENER,
  XTS_NET_TCP_STREAM,
  XTS_NET_UDP_SOCKET,
  XTS_NET_UDP6_SOCKET
} xts_net_kind;

struct xts_net_slot {
  size_t handle;
  int descriptor;
  uint32_t next_free;
  xts_net_kind kind;
  bool nonblocking;
};

// Matches the native ABI for Slice<u8>.
typedef struct {
  const uint8_t *data;
  size_t length;
} xts_net_bytes;

// Matches the native ABI for string.
typedef struct {
  const uint16_t *data;
  size_t len;
} xts_net_text;

static _Thread_local xts_net_scope *xts_current_net_scope;
static _Atomic uint64_t xts_net_generation = 1;

static int xts_net_close_descriptor(xts_net_scope *scope, int descriptor) {
  if (scope->on_retire != NULL) scope->on_retire(scope->retire_context, descriptor);
  return close(descriptor);
}

void xts_enter_net_scope(xts_net_scope *scope) {
  if (xts_current_net_scope == NULL) xts_current_net_scope = scope;
}

void xts_leave_net_scope(xts_net_scope *scope) {
  if (xts_current_net_scope != scope) return;
  xts_current_net_scope = NULL;
  for (size_t index = 0; index < scope->count; ++index) {
    if (scope->slots[index].handle != 0) xts_net_close_descriptor(scope, scope->slots[index].descriptor);
  }
  free(scope->slots);
}

static uint8_t xts_net_error(int error) {
  if (error == EAGAIN || error == EWOULDBLOCK) return XTS_NET_WOULD_BLOCK;
  switch (error) {
    case EINVAL: case EAFNOSUPPORT: case EDESTADDRREQ: return XTS_NET_INVALID_ARGUMENT;
    case EACCES: case EPERM: return XTS_NET_PERMISSION;
    case EADDRINUSE: return XTS_NET_ADDRESS_IN_USE;
    case EADDRNOTAVAIL: case ENETUNREACH: case EHOSTUNREACH: return XTS_NET_ADDRESS_UNAVAILABLE;
    case ECONNREFUSED: return XTS_NET_CONNECTION_REFUSED;
    case EPIPE: case ECONNRESET: case ECONNABORTED: case ENOTCONN: return XTS_NET_DISCONNECTED;
    case ETIMEDOUT: return XTS_NET_TIMED_OUT;
    case EBADF: return XTS_NET_CLOSED;
    case EMFILE: case ENFILE: case ENOMEM: case ENOBUFS: return XTS_NET_RESOURCE_LIMIT;
    case EINTR: return XTS_NET_INTERRUPTED;
    default: return XTS_NET_IO_ERROR;
  }
}

static uint8_t xts_net_close_failed_open(int descriptor, int error) {
  close(descriptor);
  return xts_net_error(error);
}

static int xts_net_cloexec(int descriptor) {
  int status;
  do { status = fcntl(descriptor, F_SETFD, FD_CLOEXEC); }
  while (status < 0 && errno == EINTR);
  return status;
}

static uint64_t xts_net_next_generation(void) {
  uint64_t generation = atomic_load_explicit(&xts_net_generation, memory_order_relaxed);
  while (generation <= (UINT64_MAX >> XTS_NET_SLOT_BITS)) {
    if (atomic_compare_exchange_weak_explicit(&xts_net_generation, &generation, generation + 1,
                                              memory_order_relaxed, memory_order_relaxed)) return generation;
  }
  return 0;
}

// Handles name a slot and a generation. Recycling the slot or its OS
// descriptor cannot make a previously closed handle identify a new socket.
static uint8_t xts_net_register(int descriptor, xts_net_kind kind, bool nonblocking, size_t *handle) {
  xts_net_scope *scope = xts_current_net_scope;
  if (scope == NULL) return xts_net_close_failed_open(descriptor, EBADF);
  uint64_t generation = xts_net_next_generation();
  if (generation == 0) return xts_net_close_failed_open(descriptor, EMFILE);

  size_t index;
  if (scope->free_slot != 0) {
    index = scope->free_slot - 1;
    scope->free_slot = scope->slots[index].next_free;
  } else {
    if (scope->count == scope->capacity) {
      if (scope->capacity == XTS_NET_SLOT_MASK) return xts_net_close_failed_open(descriptor, EMFILE);
      size_t capacity = scope->capacity ? scope->capacity * 2 : 8;
      if (capacity > XTS_NET_SLOT_MASK) capacity = XTS_NET_SLOT_MASK;
      xts_net_slot *slots = realloc(scope->slots, capacity * sizeof(*slots));
      if (slots == NULL) return xts_net_close_failed_open(descriptor, ENOMEM);
      scope->slots = slots;
      scope->capacity = capacity;
    }
    index = scope->count++;
  }
  const size_t token = (size_t)(generation << XTS_NET_SLOT_BITS) | (index + 1);
  scope->slots[index] = (xts_net_slot){
    .handle = token, .descriptor = descriptor, .kind = kind, .nonblocking = nonblocking
  };
  *handle = token;
  return XTS_NET_OK;
}

static xts_net_slot *xts_net_find(size_t handle, xts_net_kind kind) {
  xts_net_scope *scope = xts_current_net_scope;
  size_t index = handle & XTS_NET_SLOT_MASK;
  if (scope == NULL || index == 0 || index > scope->count) return NULL;
  xts_net_slot *slot = &scope->slots[index - 1];
  return slot->handle == handle && slot->kind == kind ? slot : NULL;
}

static struct sockaddr_in xts_net_ipv4(uint32_t address, uint32_t port) {
  struct sockaddr_in result = {0};
#ifdef __APPLE__
  result.sin_len = sizeof(result);
#endif
  result.sin_family = AF_INET;
  result.sin_addr.s_addr = htonl(address);
  result.sin_port = htons((uint16_t)port);
  return result;
}

static struct sockaddr_in6 xts_net_ipv6_sockaddr(uint32_t port, uint32_t scope_id) {
  struct sockaddr_in6 endpoint = {
    .sin6_family = AF_INET6, .sin6_port = htons((uint16_t)port), .sin6_scope_id = scope_id
  };
#ifdef __APPLE__
  endpoint.sin6_len = sizeof(endpoint);
#endif
  return endpoint;
}

static bool xts_net_ipv6(xts_net_text address, uint32_t port, uint32_t scope_id,
                        struct sockaddr_in6 *endpoint) {
  char text[INET6_ADDRSTRLEN];
  if (address.len == 0 || address.len >= sizeof(text) || address.data == NULL) return false;
  for (size_t index = 0; index < address.len; ++index) {
    uint16_t unit = address.data[index];
    if (unit == 0 || unit == '%' || unit > 0x7f) return false;
    text[index] = (char)unit;
  }
  text[address.len] = '\0';
  *endpoint = xts_net_ipv6_sockaddr(port, scope_id);
  return inet_pton(AF_INET6, text, &endpoint->sin6_addr) == 1 &&
         !IN6_IS_ADDR_V4MAPPED(&endpoint->sin6_addr);
}

static uint8_t xts_net_open(int family, int type, int protocol, int *descriptor) {
  int socket_fd = socket(family, type, protocol);
  if (socket_fd < 0) return xts_net_error(errno);
  if (xts_net_cloexec(socket_fd) < 0) return xts_net_close_failed_open(socket_fd, errno);
  if (family == AF_INET6) {
    const int enabled = 1;
    if (setsockopt(socket_fd, IPPROTO_IPV6, IPV6_V6ONLY, &enabled, sizeof(enabled)) < 0)
      return xts_net_close_failed_open(socket_fd, errno);
  }
  *descriptor = socket_fd;
  return XTS_NET_OK;
}

static uint8_t xts_tcp_listen_on(int family, struct sockaddr *endpoint, socklen_t length,
                                 int32_t backlog, int *descriptor) {
  uint8_t status = xts_net_open(family, SOCK_STREAM, 0, descriptor);
  if (status != XTS_NET_OK) return status;
  if (bind(*descriptor, endpoint, length) < 0 || listen(*descriptor, backlog) < 0 ||
      getsockname(*descriptor, endpoint, &length) < 0)
    return xts_net_close_failed_open(*descriptor, errno);
  return XTS_NET_OK;
}

static uint8_t xts_tcp_connect_to(int family, const struct sockaddr *endpoint, socklen_t length,
                                  size_t *handle) {
  int descriptor;
  uint8_t status = xts_net_open(family, SOCK_STREAM, 0, &descriptor);
  if (status != XTS_NET_OK) return status;
  if (connect(descriptor, endpoint, length) < 0)
    return xts_net_close_failed_open(descriptor, errno);
  return xts_net_register(descriptor, XTS_NET_TCP_STREAM, false, handle);
}

XTS_NET_INTERNAL uint8_t xts_tcp_listen(uint32_t address, uint32_t port, int32_t backlog,
                                        size_t *handle, uint32_t *bound_port) {
  if (port > UINT16_MAX || backlog <= 0) return XTS_NET_INVALID_ARGUMENT;
  struct sockaddr_in endpoint = xts_net_ipv4(address, port);
  int descriptor;
  uint8_t status = xts_tcp_listen_on(AF_INET, (struct sockaddr *)&endpoint, sizeof(endpoint), backlog, &descriptor);
  if (status != XTS_NET_OK) return status;
  *bound_port = ntohs(endpoint.sin_port);
  return xts_net_register(descriptor, XTS_NET_TCP_LISTENER, false, handle);
}

XTS_NET_INTERNAL uint8_t xts_tcp_connect(uint32_t address, uint32_t port, size_t *handle) {
  if (port == 0 || port > UINT16_MAX) return XTS_NET_INVALID_ARGUMENT;
  struct sockaddr_in endpoint = xts_net_ipv4(address, port);
  return xts_tcp_connect_to(AF_INET, (const struct sockaddr *)&endpoint, sizeof(endpoint), handle);
}

XTS_NET_INTERNAL uint8_t xts_tcp_listen_v6(xts_net_text address, uint32_t port, uint32_t scope_id,
                                           int32_t backlog, size_t *handle, uint32_t *bound_port) {
  if (port > UINT16_MAX || backlog <= 0) return XTS_NET_INVALID_ARGUMENT;
  struct sockaddr_in6 endpoint;
  if (!xts_net_ipv6(address, port, scope_id, &endpoint)) return XTS_NET_INVALID_ARGUMENT;
  int descriptor;
  uint8_t status = xts_tcp_listen_on(AF_INET6, (struct sockaddr *)&endpoint, sizeof(endpoint), backlog, &descriptor);
  if (status != XTS_NET_OK) return status;
  *bound_port = ntohs(endpoint.sin6_port);
  return xts_net_register(descriptor, XTS_NET_TCP_LISTENER, false, handle);
}

XTS_NET_INTERNAL uint8_t xts_tcp_connect_v6(xts_net_text address, uint32_t port, uint32_t scope_id,
                                            size_t *handle) {
  if (port == 0 || port > UINT16_MAX) return XTS_NET_INVALID_ARGUMENT;
  struct sockaddr_in6 endpoint;
  if (!xts_net_ipv6(address, port, scope_id, &endpoint)) return XTS_NET_INVALID_ARGUMENT;
  return xts_tcp_connect_to(AF_INET6, (const struct sockaddr *)&endpoint, sizeof(endpoint), handle);
}

static int xts_tcp_set_nonblocking(int descriptor) {
  int flags;
  do { flags = fcntl(descriptor, F_GETFL); }
  while (flags < 0 && errno == EINTR);
  if (flags < 0 || (flags & O_NONBLOCK) != 0) return flags < 0 ? -1 : 0;
  int status;
  do { status = fcntl(descriptor, F_SETFL, flags | O_NONBLOCK); }
  while (status < 0 && errno == EINTR);
  return status;
}

static uint8_t xts_tcp_make_nonblocking(xts_net_slot *slot) {
  // Darwin's TCP send can block under backpressure with MSG_DONTWAIT alone.
  if (xts_tcp_set_nonblocking(slot->descriptor) < 0) return xts_net_error(errno);
  slot->nonblocking = true;
  return XTS_NET_OK;
}

static uint8_t xts_tcp_wait(int descriptor, short events) {
  struct pollfd readiness = {.fd = descriptor, .events = events};
  if (poll(&readiness, 1, -1) < 0 && errno != EINTR) return xts_net_error(errno);
  return XTS_NET_OK;
}

static uint8_t xts_tcp_accept_connection(size_t listener, size_t *handle, int *wait_descriptor) {
  xts_net_slot *slot = xts_net_find(listener, XTS_NET_TCP_LISTENER);
  if (slot == NULL) return XTS_NET_CLOSED;
  if (wait_descriptor != NULL && !slot->nonblocking) {
    const uint8_t status = xts_tcp_make_nonblocking(slot);
    if (status != XTS_NET_OK) return status;
  }

  for (;;) {
    const int descriptor = accept(slot->descriptor, NULL, NULL);
    if (descriptor >= 0) {
      if (xts_net_cloexec(descriptor) < 0) return xts_net_close_failed_open(descriptor, errno);
      // Accepted sockets inherit listener status flags on some hosts.
      if (slot->nonblocking && xts_tcp_set_nonblocking(descriptor) < 0)
        return xts_net_close_failed_open(descriptor, errno);
      return xts_net_register(descriptor, XTS_NET_TCP_STREAM, slot->nonblocking, handle);
    }
    const int error = errno;
    if (error == EINTR) continue;
    const uint8_t status = xts_net_error(error);
    if (status != XTS_NET_WOULD_BLOCK || !slot->nonblocking) return status;
    if (wait_descriptor != NULL) {
      *wait_descriptor = slot->descriptor;
      return status;
    }
    const uint8_t wait = xts_tcp_wait(slot->descriptor, POLLIN);
    if (wait != XTS_NET_OK) return wait;
  }
}

XTS_NET_INTERNAL uint8_t xts_tcp_accept(size_t listener, size_t *handle) {
  return xts_tcp_accept_connection(listener, handle, NULL);
}

XTS_NET_INTERNAL uint8_t xts_tcp_try_accept(size_t listener, size_t *handle, int *wait_descriptor) {
  *handle = 0;
  *wait_descriptor = -1;
  return xts_tcp_accept_connection(listener, handle, wait_descriptor);
}

static uint8_t xts_tcp_io(size_t handle, const void *data, size_t length, size_t start, bool write,
                           size_t *count, int *wait_descriptor) {
  for (;;) {
    xts_net_slot *slot = xts_net_find(handle, XTS_NET_TCP_STREAM);
    if (slot == NULL) return XTS_NET_CLOSED;
    if (start > length || length > PTRDIFF_MAX || (length != 0 && data == NULL)) return XTS_NET_INVALID_ARGUMENT;
    if (start == length) { *count = 0; return XTS_NET_OK; }
    if (wait_descriptor != NULL && !slot->nonblocking) {
      const uint8_t status = xts_tcp_make_nonblocking(slot);
      if (status != XTS_NET_OK) return status;
    }
    const int descriptor = slot->descriptor;
    const uint8_t *bytes = (const uint8_t *)data + start;
    const ssize_t transferred = write ? send(descriptor, bytes, length - start, MSG_NOSIGNAL)
                                      : recv(descriptor, (void *)bytes, length - start, 0);
    if (transferred >= 0) {
      *count = (size_t)transferred;
      return XTS_NET_OK;
    }
    const int error = errno;
    if (error == EINTR) continue;
    const uint8_t status = xts_net_error(error);
    if (status != XTS_NET_WOULD_BLOCK || !slot->nonblocking) return status;
    if (wait_descriptor != NULL) {
      *wait_descriptor = descriptor;
      return status;
    }
    // A synchronous call on a stream previously used by async code still waits.
    const uint8_t wait = xts_tcp_wait(descriptor, write ? POLLOUT : POLLIN);
    if (wait != XTS_NET_OK) return wait;
  }
}

XTS_NET_INTERNAL uint8_t xts_tcp_read(size_t stream, uint8_t *data, size_t length, size_t *received) {
  return xts_tcp_io(stream, data, length, 0, false, received, NULL);
}

XTS_NET_INTERNAL uint8_t xts_tcp_write(size_t stream, xts_net_bytes data, size_t start, size_t *sent) {
  return xts_tcp_io(stream, data.data, data.length, start, true, sent, NULL);
}

static uint8_t xts_tcp_try_transfer(size_t handle, const void *data, size_t length, size_t start, bool write,
                                   size_t *count, int *wait_descriptor) {
  *count = 0;
  *wait_descriptor = -1;
  return xts_tcp_io(handle, data, length, start, write, count, wait_descriptor);
}

XTS_NET_INTERNAL uint8_t xts_tcp_try_io(size_t handle, const void *data, size_t length, bool write,
                                        size_t *count, int *wait_descriptor) {
  return xts_tcp_try_transfer(handle, data, length, 0, write, count, wait_descriptor);
}

XTS_NET_INTERNAL uint8_t xts_tcp_try_write(size_t handle, const void *data, size_t length, size_t start,
                                           size_t *count, int *wait_descriptor) {
  return xts_tcp_try_transfer(handle, data, length, start, true, count, wait_descriptor);
}

XTS_NET_INTERNAL uint8_t xts_tcp_io_timeout_status(size_t handle) {
  return xts_net_find(handle, XTS_NET_TCP_STREAM) == NULL ? XTS_NET_CLOSED : XTS_NET_TIMED_OUT;
}

static uint8_t xts_net_close(size_t handle, xts_net_kind kind) {
  xts_net_slot *slot = xts_net_find(handle, kind);
  if (slot == NULL) return XTS_NET_CLOSED;
  int descriptor = slot->descriptor;
  slot->handle = 0;
  slot->next_free = xts_current_net_scope->free_slot;
  xts_current_net_scope->free_slot = (uint32_t)(handle & XTS_NET_SLOT_MASK);
  // close can report an error after consuming the descriptor. Retire the
  // handle first and never repeat close on that descriptor.
  return xts_net_close_descriptor(xts_current_net_scope, descriptor) == 0 ? XTS_NET_OK : xts_net_error(errno);
}

XTS_NET_INTERNAL uint8_t xts_tcp_close(size_t handle, bool listener) {
  return xts_net_close(handle, listener ? XTS_NET_TCP_LISTENER : XTS_NET_TCP_STREAM);
}

static uint8_t xts_udp_error(int error) {
  return error == EMSGSIZE ? XTS_NET_INVALID_ARGUMENT : xts_net_error(error);
}

static uint8_t xts_udp_bind_on(int family, struct sockaddr *endpoint, socklen_t length,
                                 int *descriptor) {
  uint8_t status = xts_net_open(family, SOCK_DGRAM, IPPROTO_UDP, descriptor);
  if (status != XTS_NET_OK) return status;
  if (bind(*descriptor, endpoint, length) < 0) return xts_net_close_failed_open(*descriptor, errno);
  socklen_t bound_length = length;
  if (getsockname(*descriptor, endpoint, &bound_length) < 0)
    return xts_net_close_failed_open(*descriptor, errno);
  if (bound_length < length) return xts_net_close_failed_open(*descriptor, EIO);
  return XTS_NET_OK;
}

XTS_NET_INTERNAL uint8_t xts_udp_bind(uint32_t address, uint32_t port,
                                     size_t *handle, uint32_t *bound_port) {
  if (port > UINT16_MAX) return XTS_NET_INVALID_ARGUMENT;
  struct sockaddr_in endpoint = xts_net_ipv4(address, port);
  int descriptor;
  uint8_t status = xts_udp_bind_on(AF_INET, (struct sockaddr *)&endpoint, sizeof(endpoint), &descriptor);
  if (status != XTS_NET_OK) return status;
  if (endpoint.sin_family != AF_INET) return xts_net_close_failed_open(descriptor, EIO);
  status = xts_net_register(descriptor, XTS_NET_UDP_SOCKET, false, handle);
  if (status == XTS_NET_OK) *bound_port = ntohs(endpoint.sin_port);
  return status;
}

XTS_NET_INTERNAL uint8_t xts_udp_bind_v6(xts_net_text address, uint32_t port, uint32_t scope_id,
                                         size_t *handle, uint32_t *bound_port) {
  if (port > UINT16_MAX) return XTS_NET_INVALID_ARGUMENT;
  struct sockaddr_in6 endpoint;
  if (!xts_net_ipv6(address, port, scope_id, &endpoint)) return XTS_NET_INVALID_ARGUMENT;
  int descriptor;
  uint8_t status = xts_udp_bind_on(AF_INET6, (struct sockaddr *)&endpoint, sizeof(endpoint), &descriptor);
  if (status != XTS_NET_OK) return status;
  if (endpoint.sin6_family != AF_INET6) return xts_net_close_failed_open(descriptor, EIO);
  status = xts_net_register(descriptor, XTS_NET_UDP6_SOCKET, false, handle);
  if (status == XTS_NET_OK) *bound_port = ntohs(endpoint.sin6_port);
  return status;
}

static bool xts_udp_valid_send(xts_net_bytes data, uint32_t port, size_t max_payload) {
  return port != 0 && port <= UINT16_MAX && data.length <= max_payload &&
         (data.length == 0 || data.data != NULL);
}

static uint8_t xts_udp_send_to_sockaddr(int descriptor, xts_net_bytes data,
                                         const struct sockaddr *endpoint, socklen_t length, size_t *sent) {
  const uint8_t empty = 0;
  const uint8_t *bytes = data.length == 0 ? &empty : data.data;
  ssize_t count;
  do {
    count = sendto(descriptor, bytes, data.length, MSG_NOSIGNAL, endpoint, length);
  } while (count < 0 && errno == EINTR);
  if (count < 0) return xts_udp_error(errno);
  if ((size_t)count != data.length) return XTS_NET_IO_ERROR;
  *sent = (size_t)count;
  return XTS_NET_OK;
}

XTS_NET_INTERNAL uint8_t xts_udp_send_to(size_t handle, xts_net_bytes data,
                                        uint32_t address, uint32_t port, size_t *sent) {
  xts_net_slot *slot = xts_net_find(handle, XTS_NET_UDP_SOCKET);
  if (slot == NULL) return XTS_NET_CLOSED;
  if (!xts_udp_valid_send(data, port, XTS_NET_UDP_MAX_PAYLOAD)) return XTS_NET_INVALID_ARGUMENT;
  struct sockaddr_in endpoint = xts_net_ipv4(address, port);
  return xts_udp_send_to_sockaddr(slot->descriptor, data, (const struct sockaddr *)&endpoint,
                                  sizeof(endpoint), sent);
}

XTS_NET_INTERNAL uint8_t xts_udp_send_to_v6(size_t handle, xts_net_bytes data, xts_net_text address,
                                            uint32_t port, uint32_t scope_id, size_t *sent) {
  xts_net_slot *slot = xts_net_find(handle, XTS_NET_UDP6_SOCKET);
  if (slot == NULL) return XTS_NET_CLOSED;
  if (!xts_udp_valid_send(data, port, XTS_NET_UDP6_MAX_PAYLOAD)) return XTS_NET_INVALID_ARGUMENT;
  struct sockaddr_in6 endpoint;
  if (!xts_net_ipv6(address, port, scope_id, &endpoint)) return XTS_NET_INVALID_ARGUMENT;
  return xts_udp_send_to_sockaddr(slot->descriptor, data, (const struct sockaddr *)&endpoint,
                                  sizeof(endpoint), sent);
}

XTS_NET_INTERNAL uint8_t xts_udp_send_to_v6_address(size_t handle, xts_net_bytes data,
                                                    uint32_t word0, uint32_t word1, uint32_t word2, uint32_t word3,
                                                    uint32_t port, uint32_t scope_id, size_t *sent) {
  xts_net_slot *slot = xts_net_find(handle, XTS_NET_UDP6_SOCKET);
  if (slot == NULL) return XTS_NET_CLOSED;
  if (!xts_udp_valid_send(data, port, XTS_NET_UDP6_MAX_PAYLOAD)) return XTS_NET_INVALID_ARGUMENT;
  struct sockaddr_in6 endpoint = xts_net_ipv6_sockaddr(port, scope_id);
  const uint32_t words[4] = {htonl(word0), htonl(word1), htonl(word2), htonl(word3)};
  memcpy(&endpoint.sin6_addr, words, sizeof(words));
  if (IN6_IS_ADDR_V4MAPPED(&endpoint.sin6_addr)) return XTS_NET_INVALID_ARGUMENT;
  return xts_udp_send_to_sockaddr(slot->descriptor, data, (const struct sockaddr *)&endpoint,
                                  sizeof(endpoint), sent);
}

typedef struct {
  size_t received;
  bool truncated;
} xts_udp_receipt;

static uint8_t xts_udp_receive_from_sockaddr(int descriptor, uint8_t *data, size_t length, size_t max_payload,
                                              struct sockaddr *sender, socklen_t sender_length,
                                              xts_udp_receipt *receipt) {
  if (length > PTRDIFF_MAX || (length != 0 && data == NULL)) return XTS_NET_INVALID_ARGUMENT;

  // Darwin can return immediately with no datagram if the iovec has length zero.
  uint8_t scratch;
  bool discard = length == 0;
  size_t capacity = length > max_payload ? max_payload : length;
  struct iovec buffer = {.iov_base = discard ? &scratch : data, .iov_len = discard ? 1 : capacity};
  struct msghdr message;
  ssize_t count;
  do {
    message = (struct msghdr){
      .msg_name = sender, .msg_namelen = sender_length, .msg_iov = &buffer, .msg_iovlen = 1
    };
    count = recvmsg(descriptor, &message, 0);
  } while (count < 0 && errno == EINTR);
  if (count < 0) return xts_udp_error(errno);
  if (message.msg_namelen < sender_length || (size_t)count > buffer.iov_len) return XTS_NET_IO_ERROR;
  *receipt = (xts_udp_receipt){
    .received = discard ? 0 : (size_t)count,
    .truncated = (message.msg_flags & MSG_TRUNC) != 0 || (discard && count != 0)
  };
  return XTS_NET_OK;
}

XTS_NET_INTERNAL uint8_t xts_udp_receive_from(size_t handle, uint8_t *data, size_t length, size_t *received,
                                             uint32_t *address, uint32_t *port, bool *truncated) {
  xts_net_slot *slot = xts_net_find(handle, XTS_NET_UDP_SOCKET);
  if (slot == NULL) return XTS_NET_CLOSED;
  struct sockaddr_in sender = {0};
  xts_udp_receipt receipt;
  uint8_t status = xts_udp_receive_from_sockaddr(slot->descriptor, data, length, XTS_NET_UDP_MAX_PAYLOAD,
                                                 (struct sockaddr *)&sender, sizeof(sender), &receipt);
  if (status != XTS_NET_OK) return status;
  if (sender.sin_family != AF_INET) return XTS_NET_IO_ERROR;
  *received = receipt.received;
  *address = ntohl(sender.sin_addr.s_addr);
  *port = ntohs(sender.sin_port);
  *truncated = receipt.truncated;
  return XTS_NET_OK;
}

XTS_NET_INTERNAL uint8_t xts_udp_receive_from_v6(size_t handle, uint8_t *data, size_t length, size_t *received,
                                                uint32_t *words, uint32_t *port, uint32_t *scope_id, bool *truncated) {
  xts_net_slot *slot = xts_net_find(handle, XTS_NET_UDP6_SOCKET);
  if (slot == NULL) return XTS_NET_CLOSED;
  struct sockaddr_in6 sender = {0};
  xts_udp_receipt receipt;
  uint8_t status = xts_udp_receive_from_sockaddr(slot->descriptor, data, length, XTS_NET_UDP6_MAX_PAYLOAD,
                                                 (struct sockaddr *)&sender, sizeof(sender), &receipt);
  if (status != XTS_NET_OK) return status;
  if (sender.sin6_family != AF_INET6 || IN6_IS_ADDR_V4MAPPED(&sender.sin6_addr)) return XTS_NET_IO_ERROR;
  // The private ABI passes a four-element output array, one word per
  // consecutive four network bytes. Copy before endian conversion to avoid type punning.
  memcpy(words, &sender.sin6_addr, sizeof(uint32_t) * 4);
  for (size_t index = 0; index < 4; ++index) words[index] = ntohl(words[index]);
  *received = receipt.received;
  *port = ntohs(sender.sin6_port);
  *scope_id = sender.sin6_scope_id;
  *truncated = receipt.truncated;
  return XTS_NET_OK;
}

XTS_NET_INTERNAL uint8_t xts_udp_close(size_t handle) {
  return xts_net_close(handle, XTS_NET_UDP_SOCKET);
}

XTS_NET_INTERNAL uint8_t xts_udp_close_v6(size_t handle) {
  return xts_net_close(handle, XTS_NET_UDP6_SOCKET);
}
