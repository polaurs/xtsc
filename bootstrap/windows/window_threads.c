/* Include one emitted program so this test sees its actual private window
   state. Only this test creates additional threads or posts a quit message. */
#define main xts_fixture_main
#include "events.c"
#undef main

static DWORD WINAPI other_thread(void *arg) {
  size_t id = *(size_t *)arg;
  if (xts_window_handle(id) || xts_window_poll(id, 0)) return 1;
  xts_window_request(id);
  xts_window_close(id);
  size_t local = xts_window_open((xts_string){0}, 320, 200, false, true);
  if (!local || local == id || !xts_window_poll(local, 0)) return 2;
  xts_window_close(local);
  return 0;
}

int main(void) {
  size_t a = xts_window_open((xts_string){0}, 320, 200, false, true);
  size_t b = xts_window_open((xts_string){0}, 320, 200, false, true);
  if (!a || !b) return 1;
  HANDLE thread = CreateThread(NULL, 0, other_thread, &a, 0, NULL);
  if (!thread || WaitForSingleObject(thread, 10000) != WAIT_OBJECT_0) return 2;
  DWORD code;
  if (!GetExitCodeThread(thread, &code) || code) return 3;
  CloseHandle(thread);
  if (!xts_window_poll(a, 0) || !xts_window_poll(b, 0)) return 4;
  PostQuitMessage(37);
  if (xts_window_poll(a, 0) || xts_window_query(b, 0, 0)) return 5;
  MSG msg;
  if (!PeekMessageW(&msg, NULL, WM_QUIT, WM_QUIT, PM_REMOVE) ||
      msg.message != WM_QUIT || msg.wParam != 37) return 6;
  xts_window_close(a);
  xts_window_close(b);
  return 0;
}
