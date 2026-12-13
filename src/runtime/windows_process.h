#ifndef XTS_WINDOWS_PROCESS_H
#define XTS_WINDOWS_PROCESS_H

#include <winsock2.h>
#include <windows.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <wchar.h>

static wchar_t *wide_string(const char *text) {
  int length = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, text, -1, NULL, 0);
  if (!length) return NULL;
  wchar_t *wide = malloc((size_t)length * sizeof(wchar_t));
  if (!wide || !MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, text, -1, wide, length)) {
    free(wide);
    return NULL;
  }
  return wide;
}

// Quote one argv element using the CRT rule for runs of backslashes before
// quotes and the closing delimiter. No command shell participates.
static bool append_argument(wchar_t *line, size_t *used, const wchar_t *arg) {
  if (*used + wcslen(arg) + 3 >= 32767) return false;
  if (*used) line[(*used)++] = L' ';
  line[(*used)++] = L'"';
  for (;;) {
    size_t slashes = 0;
    while (*arg == L'\\') {
      ++slashes;
      ++arg;
    }
    if (!*arg || *arg == L'"') slashes *= 2;
    if (*arg == L'"') ++slashes;
    if (*used + slashes + 2 >= 32767) return false;
    for (size_t i = 0; i < slashes; ++i) line[(*used)++] = L'\\';
    if (!*arg) break;
    line[(*used)++] = *arg++;
  }
  line[(*used)++] = L'"';
  line[*used] = 0;
  return true;
}

static DWORD xts_windows_spawn(const char *const *argv, HANDLE output, HANDLE *child) {
  wchar_t line[32768];
  size_t used = 0;
  for (size_t i = 0; argv[i]; ++i) {
    wchar_t *arg = wide_string(argv[i]);
    if (!arg) return ERROR_NO_UNICODE_TRANSLATION;
    bool fits = append_argument(line, &used, arg);
    free(arg);
    if (!fits) return ERROR_FILENAME_EXCED_RANGE;
  }
  STARTUPINFOW start = { .cb = sizeof(start) };
  if (output != NULL) {
    start.dwFlags = STARTF_USESTDHANDLES;
    start.hStdOutput = output;
    start.hStdInput = GetStdHandle(STD_INPUT_HANDLE);
    start.hStdError = GetStdHandle(STD_ERROR_HANDLE);
  }
  PROCESS_INFORMATION process;
  if (!CreateProcessW(NULL, line, NULL, NULL, TRUE, 0, NULL, NULL, &start, &process))
    return GetLastError();
  CloseHandle(process.hThread);
  *child = process.hProcess;
  return ERROR_SUCCESS;
}

static DWORD xts_windows_wait(HANDLE child, int32_t *status) {
  DWORD code;
  bool ok = WaitForSingleObject(child, INFINITE) == WAIT_OBJECT_0 && GetExitCodeProcess(child, &code);
  DWORD error = ok ? ERROR_SUCCESS : GetLastError();
  CloseHandle(child);
  if (ok) *status = (int32_t)code;
  return error;
}

#endif
