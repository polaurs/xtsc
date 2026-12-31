/* Send deterministic input only to this fixture's own hidden window. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdbool.h>
#include <stdint.h>
#include <wchar.h>

static bool post(HWND h, UINT m, WPARAM key, LPARAM value) {
  return PostMessageW(h, m, key, value) != 0;
}

bool fixture_window(size_t handle, uint32_t phase) {
  HWND h = (HWND)handle;
  DWORD process = 0;
  if (!h || GetWindowThreadProcessId(h, &process) != GetCurrentThreadId()
      || process != GetCurrentProcessId()) return false;
  if (phase == 7) return IsWindowVisible(h) != 0;
  if (IsWindowVisible(h)) return false;
  switch (phase) {
    case 1: {
      WCHAR title[64];
      RECT r;
      return GetWindowTextW(h, title, 64) > 0 && !wcscmp(title, L"\x7a97\x53e3 \xd83c\xdfa8")
          && GetClientRect(h, &r) && r.right == 480 && r.bottom == 300
          && (GetWindowLongPtrW(h, GWL_STYLE) & WS_THICKFRAME) == 0;
    }
    case 2:
      return post(h, WM_SETFOCUS, 0, 0)
          && post(h, WM_KEYDOWN, 'W', 1) && post(h, WM_KEYDOWN, 'W', 0x40000001)
          && post(h, WM_KEYDOWN, VK_ESCAPE, 1) && post(h, WM_KEYUP, VK_ESCAPE, 0)
          && post(h, WM_MOUSEMOVE, 0, MAKELPARAM(-7, 55))
          && post(h, WM_LBUTTONDOWN, MK_LBUTTON, MAKELPARAM(-7, 55))
          && post(h, WM_MOUSEWHEEL, MAKEWPARAM(0, 120), 0)
          && post(h, WM_MOUSEWHEEL, MAKEWPARAM(0, -30), 0)
          && post(h, WM_MOUSEHWHEEL, MAKEWPARAM(0, -120), 0)
          && post(h, WM_CHAR, 0xd83c, 1) && post(h, WM_CHAR, 0xdfa8, 1);
    case 3:
      return post(h, WM_KEYUP, 'W', 0)
          && post(h, WM_LBUTTONUP, 0, MAKELPARAM(8, -4))
          && post(h, WM_XBUTTONDOWN, MAKEWPARAM(0, XBUTTON2), MAKELPARAM(12, 9))
          && post(h, WM_XBUTTONUP, MAKEWPARAM(0, XBUTTON2), MAKELPARAM(13, 10));
    case 4:
      return post(h, WM_KEYDOWN, VK_LEFT, 1)
          && post(h, WM_RBUTTONDOWN, MK_RBUTTON, MAKELPARAM(0, 0))
          && post(h, WM_KILLFOCUS, 0, 0);
    case 5:
      for (unsigned i = 0; i < 540; i++) if (!post(h, WM_CHAR, 'x', 1)) return false;
      return post(h, WM_KEYDOWN, 'A', 1) && post(h, WM_CLOSE, 0, 0);
    case 6:
      return post(h, WM_CLOSE, 0, 0);
  }
  return false;
}
