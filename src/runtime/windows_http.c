// Included by http_fetch.c. Only the loop thread touches coroutine frames or
// allocates XTS strings. Workers own copies of their URL and response bytes.
#include <winsock2.h>
#include <windows.h>
#include <winhttp.h>
#include <limits.h>

typedef struct xts_win_fetch {
  struct xts_win_fetch *next;
  xts_http_fetch_request *frame;
  xts_http_fetch_request response;
  wchar_t url[XTS_HTTP_MAX_URL + 1];
  ULONGLONG deadline;
  LONG owners;
  LONG finished;
} xts_win_fetch;

typedef struct {
  xts_async_job timer;
  xts_win_fetch *pending;
} xts_win_http_loop;

static LONG xts_win_http_active;

static void xts_win_http_drop(xts_win_fetch *fetch) {
  if (!InterlockedDecrement(&fetch->owners)) {
    InterlockedDecrement(&xts_win_http_active);
    free(fetch->response.bytes);
    free(fetch);
  }
}

static uint8_t xts_win_http_get(xts_win_fetch *fetch) {
  URL_COMPONENTS url = {.dwStructSize = sizeof(url), .dwHostNameLength = (DWORD)-1,
                        .dwUrlPathLength = (DWORD)-1, .dwExtraInfoLength = (DWORD)-1};
  if (!WinHttpCrackUrl(fetch->url, 0, ICU_REJECT_USERPWD, &url) || !url.dwHostNameLength ||
      (url.nScheme != INTERNET_SCHEME_HTTP && url.nScheme != INTERNET_SCHEME_HTTPS))
    return XTS_HTTP_FETCH_INVALID_URL;
  wchar_t host[XTS_HTTP_MAX_URL + 1], path[XTS_HTTP_MAX_URL + 2];
  wmemcpy(host, url.lpszHostName, url.dwHostNameLength);
  host[url.dwHostNameLength] = 0;
  size_t length = url.dwUrlPathLength;
  if (length) wmemcpy(path, url.lpszUrlPath, length);
  else path[length++] = L'/';
  if (url.dwExtraInfoLength) wmemcpy(path + length, url.lpszExtraInfo, url.dwExtraInfoLength);
  path[length + url.dwExtraInfoLength] = 0;

  HINTERNET session = WinHttpOpen(L"XTS", WINHTTP_ACCESS_TYPE_NO_PROXY, NULL, NULL, 0);
  if (!session) return XTS_HTTP_FETCH_UNAVAILABLE;
  HINTERNET connection = NULL, request = NULL;
  uint8_t code = XTS_HTTP_FETCH_TRANSPORT;
  ULONGLONG now = GetTickCount64();
  if (now >= fetch->deadline) { code = XTS_HTTP_FETCH_TIMEOUT; goto done; }
  int timeout = fetch->deadline - now > INT_MAX ? INT_MAX : (int)(fetch->deadline - now);
  if (!WinHttpSetTimeouts(session, timeout, timeout, timeout, timeout)) goto failed;
  connection = WinHttpConnect(session, host, url.nPort, 0);
  if (!connection) goto failed;
  DWORD flags = url.nScheme == INTERNET_SCHEME_HTTPS ? WINHTTP_FLAG_SECURE : 0;
  request = WinHttpOpenRequest(connection, L"GET", path, NULL, NULL, NULL, flags);
  if (!request) goto failed;
  DWORD disable = WINHTTP_DISABLE_REDIRECTS | WINHTTP_DISABLE_COOKIES | WINHTTP_DISABLE_AUTHENTICATION;
  if (!WinHttpSetOption(request, WINHTTP_OPTION_DISABLE_FEATURE, &disable, sizeof(disable)) ||
      !WinHttpSendRequest(request, NULL, 0, NULL, 0, 0, 0) || !WinHttpReceiveResponse(request, NULL))
    goto failed;
  DWORD status, size = sizeof(status);
  if (!WinHttpQueryHeaders(request, WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER,
                           NULL, &status, &size, NULL) || status < 100 || status > 599) goto failed;
  fetch->response.status = status;
  DWORD declared;
  size = sizeof(declared);
  if (WinHttpQueryHeaders(request, WINHTTP_QUERY_CONTENT_LENGTH | WINHTTP_QUERY_FLAG_NUMBER,
                          NULL, &declared, &size, NULL) && declared > XTS_HTTP_MAX_BODY) {
    code = XTS_HTTP_FETCH_BODY_LIMIT;
    goto done;
  }
  for (;;) {
    char bytes[8192];
    DWORD count;
    if (GetTickCount64() >= fetch->deadline) { code = XTS_HTTP_FETCH_TIMEOUT; break; }
    if (!WinHttpReadData(request, bytes, sizeof(bytes), &count)) goto failed;
    if (!count) { code = XTS_HTTP_FETCH_OK; break; }
    if (xts_http_collect_body(bytes, 1, count, &fetch->response) != count) {
      if (fetch->response.over_limit) code = XTS_HTTP_FETCH_BODY_LIMIT;
      break;
    }
  }
  goto done;
failed:
  if (GetLastError() == ERROR_WINHTTP_TIMEOUT) code = XTS_HTTP_FETCH_TIMEOUT;
done:
  if (request) WinHttpCloseHandle(request);
  if (connection) WinHttpCloseHandle(connection);
  WinHttpCloseHandle(session);
  return code;
}

static DWORD WINAPI xts_win_http_worker(void *opaque) {
  xts_win_fetch *fetch = opaque;
  fetch->response.code = xts_win_http_get(fetch);
  InterlockedExchange(&fetch->finished, 1);
  xts_win_http_drop(fetch);
  return 0;
}

static void xts_win_http_poll(xts_async_loop *loop, xts_async_job *job) {
  xts_win_http_loop *client = (xts_win_http_loop *)job;
  xts_win_fetch **link = &client->pending;
  while (*link) {
    xts_win_fetch *fetch = *link;
    uint8_t code = XTS_HTTP_FETCH_TIMEOUT;
    if (InterlockedCompareExchange(&fetch->finished, 0, 0)) {
      code = fetch->response.code;
      if (code == XTS_HTTP_FETCH_OK) {
        code = xts_http_decode_body(&fetch->response, fetch->response.status);
        fetch->frame->body = fetch->response.body;
        fetch->frame->status = fetch->response.status;
      }
    } else if (GetTickCount64() < fetch->deadline) {
      link = &fetch->next;
      continue;
    }
    *link = fetch->next;
    xts_http_continue(loop, fetch->frame, code);
    xts_win_http_drop(fetch);
  }
  if (client->pending && !xts_async_after(loop, job, 1)) loop->failure = "could not poll HTTP fetch";
}

static void xts_win_http_release(xts_async_loop *loop) {
  xts_win_http_loop *client = loop->http_state;
  xts_async_cancel(loop, &client->timer);
  while (client->pending) {
    xts_win_fetch *fetch = client->pending;
    client->pending = fetch->next;
    xts_win_http_drop(fetch);
  }
  free(client);
  loop->http_state = NULL;
  loop->release_http = NULL;
}

void xts_http_fetch_start(xts_async_loop *loop, xts_http_fetch_request *request,
                          xts_async_job *continuation, xts_string url, uint32_t timeout_ms) {
  *request = (xts_http_fetch_request){.continuation = continuation};
  char text[XTS_HTTP_MAX_URL + 1];
  if (!timeout_ms || !xts_http_url_text(url, text)) {
    xts_http_continue(loop, request, XTS_HTTP_FETCH_INVALID_URL);
    return;
  }
  xts_win_http_loop *client = loop->http_state;
  if (!client) {
    client = calloc(1, sizeof(*client));
    if (!client) { xts_http_continue(loop, request, XTS_HTTP_FETCH_TRANSPORT); return; }
    client->timer.resume = xts_win_http_poll;
    loop->http_state = client;
    loop->release_http = xts_win_http_release;
  }
  if (InterlockedIncrement(&xts_win_http_active) > XTS_HTTP_MAX_TRANSFERS) {
    InterlockedDecrement(&xts_win_http_active);
    xts_http_continue(loop, request, XTS_HTTP_FETCH_BUSY);
    return;
  }
  xts_win_fetch *fetch = calloc(1, sizeof(*fetch));
  if (!fetch) {
    InterlockedDecrement(&xts_win_http_active);
    xts_http_continue(loop, request, XTS_HTTP_FETCH_TRANSPORT);
    return;
  }
  fetch->owners = 2;
  fetch->deadline = GetTickCount64() + timeout_ms;
  fetch->frame = request;
  for (size_t i = 0; text[i] && text[i] != '#'; ++i) fetch->url[i] = text[i];
  if (!QueueUserWorkItem(xts_win_http_worker, fetch, WT_EXECUTELONGFUNCTION)) {
    free(fetch);
    InterlockedDecrement(&xts_win_http_active);
    xts_http_continue(loop, request, XTS_HTTP_FETCH_TRANSPORT);
    return;
  }
  fetch->next = client->pending;
  client->pending = fetch;
  if (!fetch->next && !xts_async_after(loop, &client->timer, 1)) loop->failure = "could not poll HTTP fetch";
}
