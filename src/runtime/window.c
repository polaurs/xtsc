/* The host unit owns the Win32 state. std.window calls its native entry
   points through the same C ABI as the other Windows services. */
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#include <limits.h>
#include <string.h>
#include <wchar.h>

enum {
  XTS_WIN_CLOSE = 1, XTS_WIN_SIZE, XTS_WIN_FOCUS, XTS_WIN_KEY_DOWN,
  XTS_WIN_KEY_UP, XTS_WIN_TEXT, XTS_WIN_MOVE, XTS_WIN_DOWN, XTS_WIN_UP,
  XTS_WIN_WHEEL, XTS_WIN_OVERFLOW,
  XTS_WIN_CAPACITY = 512, XTS_WIN_BUTTONS = 5
};

typedef struct {
  uint32_t kind;
  int32_t a, b, c;
} xts_win_event;

typedef struct {
  bool pressed[256], released[256];
  bool mouse_pressed[XTS_WIN_BUTTONS], mouse_released[XTS_WIN_BUTTONS];
  int32_t wheel_x, wheel_y;
  bool resized;
} xts_win_frame;

typedef struct xts_win_state {
  struct xts_win_state *next;
  size_t id;
  HWND hwnd;
  HINSTANCE instance;
  WCHAR class_name[72];
  bool closing, focused, minimized, pending_input;
  bool keys[256], buttons[XTS_WIN_BUTTONS];
  int32_t width, height, mouse_x, mouse_y;
  uint16_t high_surrogate;
  xts_win_frame pending, frame;
  xts_win_event events[XTS_WIN_CAPACITY];
  uint32_t head, count;
  bool overflow;
} xts_win_state;

/* Tokens never hold pointers or HWND values. A copied or fabricated token is
   checked against the calling thread's live list before any dereference. */
static volatile LONG64 xts_win_serial;
static _Thread_local xts_win_state *xts_win_list;

static xts_win_state *xts_win_find(size_t id) {
  for (xts_win_state *w = xts_win_list; w; w = w->next)
    if (w->id == id) return w;
  return NULL;
}

static void xts_win_post(xts_win_state *w, uint32_t kind, int32_t a, int32_t b, int32_t c) {
  w->pending_input = true;
  if (w->count == XTS_WIN_CAPACITY || w->overflow) {
    w->overflow = true;
    return;
  }
  w->events[(w->head + w->count) % XTS_WIN_CAPACITY] = (xts_win_event){kind, a, b, c};
  w->count++;
}

static void xts_win_request(xts_win_state *w) {
  if (w->closing) return;
  w->closing = true;
  xts_win_post(w, XTS_WIN_CLOSE, 0, 0, 0);
}

static void xts_win_key(xts_win_state *w, uint32_t key, bool down) {
  if (key >= 256) return;
  bool prior = w->keys[key];
  if (!prior && !down) return;
  w->keys[key] = down;
  if (!prior) w->pending.pressed[key] = true;
  if (!down) w->pending.released[key] = true;
  xts_win_post(w, down ? XTS_WIN_KEY_DOWN : XTS_WIN_KEY_UP, (int32_t)key, prior && down, 0);
}

static void xts_win_button(xts_win_state *w, unsigned button, bool down) {
  if (button >= XTS_WIN_BUTTONS || w->buttons[button] == down) return;
  w->buttons[button] = down;
  if (down) w->pending.mouse_pressed[button] = true;
  else w->pending.mouse_released[button] = true;
  xts_win_post(w, down ? XTS_WIN_DOWN : XTS_WIN_UP, w->mouse_x, w->mouse_y, (int32_t)button);
}

static void xts_win_release_mouse(xts_win_state *w) {
  for (unsigned i = 0; i < XTS_WIN_BUTTONS; i++) xts_win_button(w, i, false);
  if (GetCapture() == w->hwnd) ReleaseCapture();
}

static void xts_win_flush_text(xts_win_state *w) {
  if (w->high_surrogate) xts_win_post(w, XTS_WIN_TEXT, 0xfffd, 0, 0);
  w->high_surrogate = 0;
}

static void xts_win_text(xts_win_state *w, uint32_t unit) {
  if (unit >= 0xdc00 && unit <= 0xdfff && w->high_surrogate) {
    unit = 0x10000u + ((w->high_surrogate - 0xd800u) << 10) + unit - 0xdc00u;
    w->high_surrogate = 0;
  }
  xts_win_flush_text(w);
  if (unit >= 0xd800 && unit <= 0xdbff) {
    w->high_surrogate = (uint16_t)unit;
    return;
  }
  if (unit > 0x10ffff || (unit >= 0xdc00 && unit <= 0xdfff)) unit = 0xfffd;
  xts_win_post(w, XTS_WIN_TEXT, (int32_t)unit, 0, 0);
}

static int32_t xts_win_accumulate(int32_t total, int32_t delta) {
  int64_t sum = (int64_t)total + delta;
  return sum < INT32_MIN ? INT32_MIN : sum > INT32_MAX ? INT32_MAX : (int32_t)sum;
}

static LRESULT CALLBACK xts_win_proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
  xts_win_state *w = (xts_win_state *)GetWindowLongPtrW(hwnd, GWLP_USERDATA);
  if (msg == WM_NCCREATE) {
    w = (xts_win_state *)((CREATESTRUCTW *)lp)->lpCreateParams;
    if (!w) return FALSE;
    w->hwnd = hwnd;
    SetWindowLongPtrW(hwnd, GWLP_USERDATA, (LONG_PTR)w);
  }
  if (!w) return DefWindowProcW(hwnd, msg, wp, lp);
  switch (msg) {
    case WM_CLOSE:
      xts_win_request(w);
      return 0;
    case WM_NCDESTROY:
      SetWindowLongPtrW(hwnd, GWLP_USERDATA, 0);
      w->hwnd = NULL;
      xts_win_request(w);
      break;
    case WM_SIZE:
      w->minimized = wp == SIZE_MINIMIZED;
      w->width = LOWORD(lp);
      w->height = HIWORD(lp);
      w->pending.resized = true;
      xts_win_post(w, XTS_WIN_SIZE, w->width, w->height, 0);
      return 0;
    case WM_SETFOCUS:
    case WM_KILLFOCUS:
      w->focused = msg == WM_SETFOCUS;
      if (!w->focused) {
        for (unsigned i = 0; i < 256; i++) xts_win_key(w, i, false);
        xts_win_release_mouse(w);
        xts_win_flush_text(w);
      }
      xts_win_post(w, XTS_WIN_FOCUS, w->focused, 0, 0);
      return 0;
    case WM_KEYDOWN:
    case WM_KEYUP:
    case WM_SYSKEYDOWN:
    case WM_SYSKEYUP:
      if (wp < 256) xts_win_key(w, (uint32_t)wp, msg == WM_KEYDOWN || msg == WM_SYSKEYDOWN);
      if (msg == WM_KEYDOWN || msg == WM_KEYUP) return 0;
      break; /* Keep the system's Alt+F4 behavior. */
    case WM_CHAR:
      xts_win_text(w, (uint16_t)wp);
      return 0;
    case WM_UNICHAR:
      if (wp == UNICODE_NOCHAR) return TRUE;
      xts_win_text(w, wp <= 0x10ffff ? (uint32_t)wp : 0xfffd);
      return 0;
    case WM_CAPTURECHANGED:
      if ((HWND)lp != hwnd) xts_win_release_mouse(w);
      break;
    case WM_CANCELMODE:
      xts_win_release_mouse(w);
      break;
    case WM_MOUSEMOVE:
    case WM_LBUTTONDOWN: case WM_LBUTTONUP:
    case WM_RBUTTONDOWN: case WM_RBUTTONUP:
    case WM_MBUTTONDOWN: case WM_MBUTTONUP:
    case WM_XBUTTONDOWN: case WM_XBUTTONUP: {
      w->mouse_x = (int16_t)LOWORD(lp);
      w->mouse_y = (int16_t)HIWORD(lp);
      if (msg == WM_MOUSEMOVE) {
        xts_win_post(w, XTS_WIN_MOVE, w->mouse_x, w->mouse_y, 0);
        return 0;
      }
      bool extra = msg == WM_XBUTTONDOWN || msg == WM_XBUTTONUP;
      unsigned button = (msg == WM_LBUTTONDOWN || msg == WM_LBUTTONUP) ? 0 :
                        (msg == WM_RBUTTONDOWN || msg == WM_RBUTTONUP) ? 1 :
                        (msg == WM_MBUTTONDOWN || msg == WM_MBUTTONUP) ? 2 :
                        HIWORD(wp) == XBUTTON1 ? 3 : 4;
      bool down = msg == WM_LBUTTONDOWN || msg == WM_RBUTTONDOWN ||
                  msg == WM_MBUTTONDOWN || msg == WM_XBUTTONDOWN;
      xts_win_button(w, button, down);
      if (down && IsWindowVisible(hwnd)) SetCapture(hwnd);
      else if (GetCapture() == hwnd) {
        bool held = false;
        for (unsigned i = 0; i < XTS_WIN_BUTTONS; i++) held |= w->buttons[i];
        if (!held) ReleaseCapture();
      }
      return extra ? TRUE : 0;
    }
    case WM_MOUSEWHEEL:
    case WM_MOUSEHWHEEL: {
      int32_t delta = (int16_t)HIWORD(wp);
      int32_t dx = msg == WM_MOUSEHWHEEL ? delta : 0;
      int32_t dy = msg == WM_MOUSEWHEEL ? delta : 0;
      w->pending.wheel_x = xts_win_accumulate(w->pending.wheel_x, dx);
      w->pending.wheel_y = xts_win_accumulate(w->pending.wheel_y, dy);
      xts_win_post(w, XTS_WIN_WHEEL, dx, dy, 0);
      return 0;
    }
  }
  return DefWindowProcW(hwnd, msg, wp, lp);
}

static WCHAR *xts_win_title_copy(xts_string text) {
  if (text.len > 32767) return NULL;
  for (size_t i = 0; i < text.len; i++) {
    uint16_t unit = text.data[i];
    if (!unit || (unit >= 0xdc00 && unit <= 0xdfff)) return NULL;
    if (unit >= 0xd800 && unit <= 0xdbff) {
      if (++i == text.len || text.data[i] < 0xdc00 || text.data[i] > 0xdfff) return NULL;
    }
  }
  WCHAR *title = malloc((text.len + 1) * sizeof(WCHAR));
  if (!title) return NULL;
  if (text.len) memcpy(title, text.data, text.len * sizeof(WCHAR));
  title[text.len] = L'\0';
  return title;
}

static bool xts_win_rect(uint32_t width, uint32_t height, DWORD style, RECT *rect) {
  if (!width || !height || width > 32767 || height > 32767) return false;
  *rect = (RECT){0, 0, (LONG)width, (LONG)height};
  return AdjustWindowRectEx(rect, style, FALSE, 0) != 0;
}

#define XTS_WINDOW_INTERNAL __attribute__((visibility("hidden")))

XTS_WINDOW_INTERNAL size_t xts_window_open(xts_string text, uint32_t width, uint32_t height,
                                           bool visible, bool resizable) {
  DWORD style = WS_OVERLAPPEDWINDOW;
  if (!resizable) style &= ~(WS_THICKFRAME | WS_MAXIMIZEBOX);
  RECT rect;
  if (!xts_win_rect(width, height, style, &rect)) return 0;
  WCHAR *title = xts_win_title_copy(text);
  if (!title) return 0;
  xts_win_state *w = calloc(1, sizeof(*w));
  if (!w) { free(title); return 0; }
  w->id = (size_t)InterlockedIncrement64(&xts_win_serial);
  if (!w->id || !GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS |
      GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT, (LPCWSTR)&xts_win_serial, &w->instance)) {
    free(title); free(w); return 0;
  }
  /* A private class per live window also works in DLLs without retaining a
     window procedure after the final window has been destroyed. */
  if (swprintf(w->class_name, 72, L"XTS.Window.%p.%llu", (void *)w->instance,
               (unsigned long long)w->id) < 0) {
    free(title); free(w); return 0;
  }
  WNDCLASSEXW wc = {0};
  wc.cbSize = sizeof(wc);
  wc.lpfnWndProc = xts_win_proc;
  wc.hInstance = w->instance;
  wc.hCursor = LoadCursorW(NULL, MAKEINTRESOURCEW(32512));
  wc.hbrBackground = GetSysColorBrush(COLOR_WINDOW);
  wc.lpszClassName = w->class_name;
  if (!RegisterClassExW(&wc)) { free(title); free(w); return 0; }
  HWND hwnd = CreateWindowExW(0, w->class_name, title, style, CW_USEDEFAULT, CW_USEDEFAULT,
      rect.right - rect.left, rect.bottom - rect.top, NULL, NULL, w->instance, w);
  free(title);
  if (!hwnd) {
    UnregisterClassW(w->class_name, w->instance);
    free(w);
    return 0;
  }
  w->next = xts_win_list;
  xts_win_list = w;
  if (visible) ShowWindow(hwnd, SW_SHOWNORMAL);
  if (GetClientRect(hwnd, &rect)) {
    w->width = rect.right - rect.left;
    w->height = rect.bottom - rect.top;
  }
  return w->id;
}

XTS_WINDOW_INTERNAL void xts_window_close(size_t id) {
  xts_win_state **slot = &xts_win_list;
  while (*slot && (*slot)->id != id) slot = &(*slot)->next;
  if (!*slot) return;
  xts_win_state *w = *slot;
  if (w->hwnd && !DestroyWindow(w->hwnd)) return;
  *slot = w->next;
  UnregisterClassW(w->class_name, w->instance);
  free(w);
}

XTS_WINDOW_INTERNAL bool xts_window_title(size_t id, xts_string text) {
  xts_win_state *w = xts_win_find(id);
  if (!w || !w->hwnd) return false;
  WCHAR *title = xts_win_title_copy(text);
  if (!title) return false;
  bool ok = SetWindowTextW(w->hwnd, title) != 0;
  free(title);
  return ok;
}

XTS_WINDOW_INTERNAL bool xts_window_size(size_t id, uint32_t width, uint32_t height) {
  xts_win_state *w = xts_win_find(id);
  if (!w || !w->hwnd) return false;
  RECT rect;
  if (!xts_win_rect(width, height, (DWORD)GetWindowLongPtrW(w->hwnd, GWL_STYLE), &rect)) return false;
  return SetWindowPos(w->hwnd, NULL, 0, 0, rect.right - rect.left, rect.bottom - rect.top,
                      SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE) != 0;
}

XTS_WINDOW_INTERNAL bool xts_window_show(size_t id, bool visible) {
  xts_win_state *w = xts_win_find(id);
  if (!w || !w->hwnd) return false;
  ShowWindow(w->hwnd, visible ? SW_SHOWNOACTIVATE : SW_HIDE);
  return true;
}

XTS_WINDOW_INTERNAL void xts_window_request(size_t id) {
  xts_win_state *w = xts_win_find(id);
  if (w) xts_win_request(w);
}

XTS_WINDOW_INTERNAL size_t xts_window_handle(size_t id) {
  xts_win_state *w = xts_win_find(id);
  return w ? (size_t)w->hwnd : 0;
}

/* Keep the pending edges separately: resizing, focus and capture callbacks
   can run synchronously between frames. Bound work even under continuous input. */
XTS_WINDOW_INTERNAL bool xts_window_poll(size_t id, uint32_t timeout) {
  xts_win_state *w = xts_win_find(id);
  if (!w || !w->hwnd) return false;
  if (timeout && !w->closing && !w->pending_input)
    MsgWaitForMultipleObjectsEx(0, NULL, timeout == INFINITE ? INFINITE - 1 : timeout,
                                QS_ALLINPUT, MWMO_INPUTAVAILABLE);
  MSG msg;
  for (unsigned i = 0; i < 4096 && w->hwnd; i++) {
    if (!PeekMessageW(&msg, w->hwnd, 0, 0, PM_REMOVE)) break;
    if (msg.message == WM_QUIT) {
      for (xts_win_state *it = xts_win_list; it; it = it->next) xts_win_request(it);
      PostQuitMessage((int)msg.wParam);
      break;
    }
    TranslateMessage(&msg);
    DispatchMessageW(&msg);
  }
  w->frame = w->pending;
  memset(&w->pending, 0, sizeof(w->pending));
  w->pending_input = false;
  return !w->closing;
}

XTS_WINDOW_INTERNAL int32_t xts_window_query(size_t id, uint32_t field, uint32_t index) {
  xts_win_state *w = xts_win_find(id);
  if (!w || !w->hwnd) return 0;
  switch (field) {
    case 0: return !w->closing;
    case 1: return w->width;
    case 2: return w->height;
    case 3: return w->focused;
    case 4: return w->minimized;
    case 5: return w->frame.resized;
    case 6: return w->mouse_x;
    case 7: return w->mouse_y;
    case 8: return w->frame.wheel_x;
    case 9: return w->frame.wheel_y;
    case 10: return index < 256 && w->keys[index];
    case 11: return index < 256 && w->frame.pressed[index];
    case 12: return index < 256 && w->frame.released[index];
    case 13: return index < XTS_WIN_BUTTONS && w->buttons[index];
    case 14: return index < XTS_WIN_BUTTONS && w->frame.mouse_pressed[index];
    case 15: return index < XTS_WIN_BUTTONS && w->frame.mouse_released[index];
    default: return 0;
  }
}

XTS_WINDOW_INTERNAL uint32_t xts_window_event(size_t id, int32_t *a, int32_t *b, int32_t *c) {
  xts_win_state *w = xts_win_find(id);
  if (!w) return 0;
  if (!w->count) {
    if (!w->overflow) return 0;
    w->overflow = false;
    return XTS_WIN_OVERFLOW;
  }
  xts_win_event e = w->events[w->head];
  w->head = (w->head + 1) % XTS_WIN_CAPACITY;
  w->count--;
  *a = e.a;
  *b = e.b;
  *c = e.c;
  return e.kind;
}
