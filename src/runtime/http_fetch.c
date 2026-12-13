#include "http_fetch.h"
#include "utf8.h"

enum {
  XTS_HTTP_FETCH_OK,
  XTS_HTTP_FETCH_INVALID_URL,
  XTS_HTTP_FETCH_TIMEOUT,
  XTS_HTTP_FETCH_BODY_LIMIT,
  XTS_HTTP_FETCH_INVALID_UTF8,
  XTS_HTTP_FETCH_TRANSPORT,
  XTS_HTTP_FETCH_UNAVAILABLE,
  XTS_HTTP_FETCH_BUSY
};

enum {
  XTS_HTTP_MAX_URL = 4096,
  XTS_HTTP_MAX_BODY = 1024 * 1024,
  XTS_HTTP_MAX_TRANSFERS = 64
};

static char xts_http_ascii_lower(char byte) {
  return byte >= 'A' && byte <= 'Z' ? (char)(byte + ('a' - 'A')) : byte;
}

static bool xts_http_url_text(xts_string url, char text[XTS_HTTP_MAX_URL + 1]) {
  if (url.len < sizeof("http://") || url.len > XTS_HTTP_MAX_URL || url.data == NULL) return false;
  for (size_t index = 0; index < url.len; ++index) {
    uint16_t unit = url.data[index];
    if (unit <= 32 || unit >= 127 || unit == '\\') return false;
    text[index] = (char)unit;
  }
  text[url.len] = '\0';
  return xts_http_ascii_lower(text[0]) == 'h' &&
         xts_http_ascii_lower(text[1]) == 't' &&
         xts_http_ascii_lower(text[2]) == 't' &&
         xts_http_ascii_lower(text[3]) == 'p' &&
         (strncmp(text + 4, "://", 3) == 0 ||
          (xts_http_ascii_lower(text[4]) == 's' && strncmp(text + 5, "://", 3) == 0));
}

static size_t xts_http_collect_body(char *data, size_t size, size_t count, void *opaque) {
  xts_http_fetch_request *body = opaque;
  if (size != 0 && count > (XTS_HTTP_MAX_BODY - body->used) / size) {
    body->over_limit = true;
    return 0;
  }
  const size_t length = size * count;
  if (length == 0) return 0;
  const size_t needed = body->used + length;
  if (needed > body->capacity) {
    size_t capacity = body->capacity != 0 ? body->capacity : 4096;
    while (capacity < needed) capacity *= 2;
    uint8_t *storage = realloc(body->bytes, capacity);
    if (storage == NULL) return 0;
    body->bytes = storage;
    body->capacity = capacity;
  }
  memcpy(body->bytes + body->used, data, length);
  body->used = needed;
  return length;
}

static void xts_http_continue(xts_async_loop *loop, xts_http_fetch_request *request, uint8_t code) {
  request->code = code;
  if (!xts_async_post(loop, request->continuation)) loop->failure = "could not resume HTTP fetch";
}

static uint8_t xts_http_decode_body(xts_http_fetch_request *request, uint32_t status) {
  size_t units;
  if (!xts_decode_utf8(request->bytes, request->used, NULL, &units)) return XTS_HTTP_FETCH_INVALID_UTF8;
  if (units != 0) {
    uint16_t *storage = xts_alloc_string(units, "http.fetch", 1);
    (void)xts_decode_utf8(request->bytes, request->used, storage, &units);
    request->body = (xts_string){storage, units};
  }
  request->status = (uint32_t)status;
  return XTS_HTTP_FETCH_OK;
}

#ifdef _WIN32
#include "windows_http.c"
#else
#include <curl/curl.h>
#include <dlfcn.h>
#include <limits.h>
#include <poll.h>
#include <pthread.h>
#include <sys/socket.h>

static struct {
  CURL *(*easy_init)(void);
  void (*easy_cleanup)(CURL *);
  CURLcode (*easy_setopt)(CURL *, CURLoption, ...);
  CURLcode (*easy_getinfo)(CURL *, CURLINFO, ...);
  CURLU *(*url)(void);
  CURLUcode (*url_set)(CURLU *, CURLUPart, const char *, unsigned);
  void (*url_cleanup)(CURLU *);
  CURLM *(*multi_init)(void);
  CURLMcode (*multi_cleanup)(CURLM *);
  CURLMcode (*multi_setopt)(CURLM *, CURLMoption, ...);
  CURLMcode (*multi_add)(CURLM *, CURL *);
  CURLMcode (*multi_remove)(CURLM *, CURL *);
  CURLMcode (*multi_assign)(CURLM *, curl_socket_t, void *);
  CURLMcode (*multi_action)(CURLM *, curl_socket_t, int, int *);
  CURLMsg *(*multi_info)(CURLM *, int *);
  bool available;
} xts_http_curl;

static pthread_once_t xts_http_curl_once = PTHREAD_ONCE_INIT;

static void xts_http_load_curl(void) {
  void *library = dlopen("/usr/lib/libcurl.4.dylib", RTLD_LOCAL | RTLD_LAZY);
  if (library == NULL) return;

  CURLcode (*global_init)(long);
  curl_version_info_data *(*version_info)(CURLversion);
  // POSIX permits calling dlsym results as function pointers. Copy their
  // representations on this target to keep strict C11 diagnostics enabled.
#define XTS_HTTP_LOAD(destination, name) do {                         \
    void *address = dlsym(library, name);                             \
    if (address == NULL) goto unavailable;                           \
    _Static_assert(sizeof(destination) == sizeof(address),            \
                   "libcurl symbol representation does not match"); \
    memcpy(&(destination), &address, sizeof(address));               \
  } while (0)
  XTS_HTTP_LOAD(global_init, "curl_global_init");
  XTS_HTTP_LOAD(version_info, "curl_version_info");
  XTS_HTTP_LOAD(xts_http_curl.easy_init, "curl_easy_init");
  XTS_HTTP_LOAD(xts_http_curl.easy_cleanup, "curl_easy_cleanup");
  XTS_HTTP_LOAD(xts_http_curl.easy_setopt, "curl_easy_setopt");
  XTS_HTTP_LOAD(xts_http_curl.easy_getinfo, "curl_easy_getinfo");
  XTS_HTTP_LOAD(xts_http_curl.url, "curl_url");
  XTS_HTTP_LOAD(xts_http_curl.url_set, "curl_url_set");
  XTS_HTTP_LOAD(xts_http_curl.url_cleanup, "curl_url_cleanup");
  XTS_HTTP_LOAD(xts_http_curl.multi_init, "curl_multi_init");
  XTS_HTTP_LOAD(xts_http_curl.multi_cleanup, "curl_multi_cleanup");
  XTS_HTTP_LOAD(xts_http_curl.multi_setopt, "curl_multi_setopt");
  XTS_HTTP_LOAD(xts_http_curl.multi_add, "curl_multi_add_handle");
  XTS_HTTP_LOAD(xts_http_curl.multi_remove, "curl_multi_remove_handle");
  XTS_HTTP_LOAD(xts_http_curl.multi_assign, "curl_multi_assign");
  XTS_HTTP_LOAD(xts_http_curl.multi_action, "curl_multi_socket_action");
  XTS_HTTP_LOAD(xts_http_curl.multi_info, "curl_multi_info_read");
#undef XTS_HTTP_LOAD
  const curl_version_info_data *version = version_info(CURLVERSION_FIRST);
  // CURLOPT_PROTOCOLS_STR was introduced in 7.85.0. A resolver which can
  // wait asynchronously is necessary for bounded timeouts with NOSIGNAL.
  if (version == NULL || version->version_num < 0x075500 ||
      !(version->features & CURL_VERSION_ASYNCHDNS) ||
      global_init(CURL_GLOBAL_DEFAULT) != CURLE_OK) goto unavailable;
  xts_http_curl.available = true;
  return;

unavailable:
  dlclose(library);
}

static int xts_http_socket_options(void *unused, curl_socket_t socket_fd, curlsocktype purpose) {
  (void)unused;
  (void)purpose;
  const int enabled = 1;
  return setsockopt(socket_fd, SOL_SOCKET, SO_NOSIGPIPE, &enabled, sizeof(enabled)) == 0
      ? CURL_SOCKOPT_OK : CURL_SOCKOPT_ERROR;
}

typedef struct xts_http_socket xts_http_socket;

typedef struct {
  xts_async_job timer;
  xts_async_loop *loop;
  CURLM *multi;
  xts_http_socket *sockets;
  xts_http_fetch_request *requests;
  size_t count;
  bool closing;
} xts_http_multi;

struct xts_http_socket {
  xts_async_job job;
  xts_http_multi *client;
  xts_http_socket *previous, *next;
  curl_socket_t descriptor;
  short events;
};

static void xts_http_drive(xts_http_multi *client, curl_socket_t descriptor, int events);

static void xts_http_unwatch(xts_http_socket *socket) {
  xts_http_multi *client = socket->client;
  xts_async_cancel(client->loop, &socket->job);
  if (socket->previous != NULL) socket->previous->next = socket->next;
  else client->sockets = socket->next;
  if (socket->next != NULL) socket->next->previous = socket->previous;
  free(socket);
}

static bool xts_http_watch(xts_http_socket *socket) {
  if (socket->events == 0 ||
      xts_async_watch_events(socket->client->loop, &socket->job, socket->descriptor, socket->events)) return true;
  socket->client->loop->failure = "could not wait for HTTP fetch socket";
  return false;
}

static void xts_http_socket_ready(xts_async_loop *loop, xts_async_job *job) {
  (void)loop;
  xts_http_socket *socket = (xts_http_socket *)job;
  int events = 0;
  if (job->revents & (POLLIN | POLLPRI)) events |= CURL_CSELECT_IN;
  if (job->revents & POLLOUT) events |= CURL_CSELECT_OUT;
  if (job->revents & (POLLERR | POLLHUP | POLLNVAL)) events |= CURL_CSELECT_ERR;
  // A socket that remains interested in the same events may not get a new
  // callback. Re-arm first; a changed or removed interest cancels this watch.
  if (xts_http_watch(socket)) xts_http_drive(socket->client, socket->descriptor, events);
}

static int xts_http_set_socket(CURL *easy, curl_socket_t descriptor, int action, void *opaque, void *assigned) {
  (void)easy;
  xts_http_multi *client = opaque;
  xts_http_socket *socket = assigned;
  if (client->closing) return 0;
  if (action == CURL_POLL_REMOVE) {
    if (socket != NULL) xts_http_unwatch(socket);
    return 0;
  }
  short events = 0;
  if (action == CURL_POLL_IN || action == CURL_POLL_INOUT) events |= POLLIN;
  if (action == CURL_POLL_OUT || action == CURL_POLL_INOUT) events |= POLLOUT;
  if (socket == NULL) {
    if (events == 0) return 0;
    socket = calloc(1, sizeof(*socket));
    if (socket == NULL) {
      client->loop->failure = "could not allocate HTTP fetch socket watch";
      return -1;
    }
    socket->job.resume = xts_http_socket_ready;
    socket->client = client;
    socket->descriptor = descriptor;
    if (xts_http_curl.multi_assign(client->multi, descriptor, socket) != CURLM_OK) {
      free(socket);
      client->loop->failure = "could not attach HTTP fetch socket watch";
      return -1;
    }
    socket->next = client->sockets;
    if (socket->next != NULL) socket->next->previous = socket;
    client->sockets = socket;
  }
  if (socket->events == events && socket->job.owner != NULL) return 0;
  xts_async_cancel(client->loop, &socket->job);
  socket->events = events;
  return xts_http_watch(socket) ? 0 : -1;
}

static void xts_http_timer_ready(xts_async_loop *loop, xts_async_job *job) {
  (void)loop;
  xts_http_drive((xts_http_multi *)job, CURL_SOCKET_TIMEOUT, 0);
}

static int xts_http_set_timer(CURLM *multi, long timeout_ms, void *opaque) {
  (void)multi;
  xts_http_multi *client = opaque;
  if (client->closing) return 0;
  xts_async_cancel(client->loop, &client->timer);
  if (timeout_ms < 0) return 0;
  const uint32_t delay = (unsigned long)timeout_ms > UINT32_MAX ? UINT32_MAX : (uint32_t)timeout_ms;
  // Schedule even a zero delay through the loop. Calling libcurl recursively
  // from here could re-enter this callback before the prior action finished.
  if (xts_async_after(client->loop, &client->timer, delay)) return 0;
  client->loop->failure = "could not schedule HTTP fetch timer";
  return -1;
}

static void xts_http_free_request(xts_http_fetch_request *request) {
  if (request->transfer != NULL) xts_http_curl.easy_cleanup(request->transfer);
  if (request->url != NULL) xts_http_curl.url_cleanup(request->url);
  free(request->bytes);
  request->transfer = NULL;
  request->url = NULL;
  request->bytes = NULL;
}

static void xts_http_detach(xts_http_multi *client, xts_http_fetch_request *request) {
  (void)xts_http_curl.multi_remove(client->multi, request->transfer);
  if (request->previous != NULL) request->previous->next = request->next;
  else client->requests = request->next;
  if (request->next != NULL) request->next->previous = request->previous;
  --client->count;
  xts_http_free_request(request);
}

static void xts_http_release(xts_async_loop *loop) {
  xts_http_multi *client = loop->http_state;
  client->closing = true;
  xts_async_cancel(loop, &client->timer);
  // The loop has not yet freed its child frames, so pending requests still
  // exist. During CURL teardown callbacks must not re-register their watches.
  while (client->requests != NULL) xts_http_detach(client, client->requests);
  (void)xts_http_curl.multi_cleanup(client->multi);
  while (client->sockets != NULL) xts_http_unwatch(client->sockets);
  free(client);
  loop->http_state = NULL;
  loop->release_http = NULL;
}

static xts_http_multi *xts_http_client(xts_async_loop *loop) {
  if (loop->http_state != NULL) return loop->http_state;
  xts_http_multi *client = calloc(1, sizeof(*client));
  if (client == NULL) return NULL;
  client->multi = xts_http_curl.multi_init();
  client->loop = loop;
  client->timer.resume = xts_http_timer_ready;
  if (client->multi == NULL ||
      xts_http_curl.multi_setopt(client->multi, CURLMOPT_SOCKETFUNCTION, xts_http_set_socket) != CURLM_OK ||
      xts_http_curl.multi_setopt(client->multi, CURLMOPT_SOCKETDATA, (void *)client) != CURLM_OK ||
      xts_http_curl.multi_setopt(client->multi, CURLMOPT_TIMERFUNCTION, xts_http_set_timer) != CURLM_OK ||
      xts_http_curl.multi_setopt(client->multi, CURLMOPT_TIMERDATA, (void *)client) != CURLM_OK ||
      xts_http_curl.multi_setopt(client->multi, CURLMOPT_MAXCONNECTS, (long)XTS_HTTP_MAX_TRANSFERS) != CURLM_OK ||
      xts_http_curl.multi_setopt(client->multi, CURLMOPT_MAX_TOTAL_CONNECTIONS, (long)XTS_HTTP_MAX_TRANSFERS) != CURLM_OK) {
    if (client->multi != NULL) xts_http_curl.multi_cleanup(client->multi);
    free(client);
    return NULL;
  }
  loop->http_state = client;
  loop->release_http = xts_http_release;
  return client;
}

static uint8_t xts_http_result(xts_http_fetch_request *request, CURLcode code) {
  if (code == CURLE_OPERATION_TIMEDOUT) return XTS_HTTP_FETCH_TIMEOUT;
  if (request->over_limit || code == CURLE_FILESIZE_EXCEEDED) return XTS_HTTP_FETCH_BODY_LIMIT;
  long status = 0;
  if (code != CURLE_OK ||
      xts_http_curl.easy_getinfo(request->transfer, CURLINFO_RESPONSE_CODE, &status) != CURLE_OK ||
      status < 100 || status > 599) return XTS_HTTP_FETCH_TRANSPORT;
  return xts_http_decode_body(request, (uint32_t)status);
}

static void xts_http_drive(xts_http_multi *client, curl_socket_t descriptor, int events) {
  int running, pending;
  if (xts_http_curl.multi_action(client->multi, descriptor, events, &running) != CURLM_OK) {
    if (client->loop->failure == NULL) client->loop->failure = "could not advance HTTP fetch";
    return;
  }
  CURLMsg *message;
  while ((message = xts_http_curl.multi_info(client->multi, &pending)) != NULL) {
    if (message->msg != CURLMSG_DONE) continue;
    char *opaque = NULL;
    if (xts_http_curl.easy_getinfo(message->easy_handle, CURLINFO_PRIVATE, &opaque) != CURLE_OK || opaque == NULL) {
      client->loop->failure = "missing HTTP fetch request";
      return;
    }
    xts_http_fetch_request *request = (xts_http_fetch_request *)opaque;
    const uint8_t code = xts_http_result(request, message->data.result);
    xts_http_detach(client, request);
    xts_http_continue(client->loop, request, code);
  }
}

static uint8_t xts_http_configure(xts_http_fetch_request *request, const char *text, uint32_t timeout_ms) {
  request->url = xts_http_curl.url();
  if (request->url == NULL) return XTS_HTTP_FETCH_TRANSPORT;
  if (xts_http_curl.url_set(request->url, CURLUPART_URL, text, CURLU_DISALLOW_USER) != CURLUE_OK)
    return XTS_HTTP_FETCH_INVALID_URL;
  request->transfer = xts_http_curl.easy_init();
  if (request->transfer == NULL) return XTS_HTTP_FETCH_TRANSPORT;
#define XTS_HTTP_SET(option, value) \
  if (xts_http_curl.easy_setopt(request->transfer, option, value) != CURLE_OK) return XTS_HTTP_FETCH_TRANSPORT
  XTS_HTTP_SET(CURLOPT_CURLU, (CURLU *)request->url);
  XTS_HTTP_SET(CURLOPT_PROTOCOLS_STR, "HTTP,HTTPS");
  XTS_HTTP_SET(CURLOPT_HTTPGET, 1L);
  XTS_HTTP_SET(CURLOPT_HTTP09_ALLOWED, 0L);
  XTS_HTTP_SET(CURLOPT_FOLLOWLOCATION, 0L);
  XTS_HTTP_SET(CURLOPT_PROXY, "");
  XTS_HTTP_SET(CURLOPT_NOSIGNAL, 1L);
  XTS_HTTP_SET(CURLOPT_SOCKOPTFUNCTION, xts_http_socket_options);
  XTS_HTTP_SET(CURLOPT_SSL_VERIFYPEER, 1L);
  XTS_HTTP_SET(CURLOPT_SSL_VERIFYHOST, 2L);
  XTS_HTTP_SET(CURLOPT_TIMEOUT_MS, (long)timeout_ms);
  XTS_HTTP_SET(CURLOPT_MAXFILESIZE_LARGE, (curl_off_t)XTS_HTTP_MAX_BODY);
  XTS_HTTP_SET(CURLOPT_WRITEFUNCTION, xts_http_collect_body);
  XTS_HTTP_SET(CURLOPT_WRITEDATA, (void *)request);
  XTS_HTTP_SET(CURLOPT_PRIVATE, (char *)request);
#undef XTS_HTTP_SET
  return XTS_HTTP_FETCH_OK;
}

__attribute__((visibility("hidden")))
void xts_http_fetch_start(xts_async_loop *loop, xts_http_fetch_request *request,
                          xts_async_job *continuation, xts_string url, uint32_t timeout_ms) {
  *request = (xts_http_fetch_request){.continuation = continuation};
  char text[XTS_HTTP_MAX_URL + 1];
  if (timeout_ms == 0 || !xts_http_url_text(url, text)) {
    xts_http_continue(loop, request, XTS_HTTP_FETCH_INVALID_URL);
    return;
  }
  if (pthread_once(&xts_http_curl_once, xts_http_load_curl) != 0 || !xts_http_curl.available) {
    xts_http_continue(loop, request, XTS_HTTP_FETCH_UNAVAILABLE);
    return;
  }
  xts_http_multi *client = xts_http_client(loop);
  if (client == NULL) {
    xts_http_continue(loop, request, XTS_HTTP_FETCH_TRANSPORT);
    return;
  }
  if (client->count == XTS_HTTP_MAX_TRANSFERS) {
    xts_http_continue(loop, request, XTS_HTTP_FETCH_BUSY);
    return;
  }
  const uint8_t code = xts_http_configure(request, text, timeout_ms);
  if (code != XTS_HTTP_FETCH_OK) {
    xts_http_free_request(request);
    xts_http_continue(loop, request, code);
    return;
  }
  request->next = client->requests;
  if (request->next != NULL) request->next->previous = request;
  client->requests = request;
  ++client->count;
  if (xts_http_curl.multi_add(client->multi, request->transfer) != CURLM_OK && loop->failure == NULL) {
    xts_http_detach(client, request);
    xts_http_continue(loop, request, XTS_HTTP_FETCH_TRANSPORT);
  }
}
#endif
