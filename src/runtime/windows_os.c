#include "windows_process.h"
#include <string.h>

#ifdef XTS_STRING_SCOPE
// The entry point already split and validated argv. Decode just the
// requested element into the XTS entry's UTF-16 string arena.
void xts_windows_context_arg(const uint8_t *data, xts_string *out) {
  const char *text = (const char *)data;
  int size = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, text, -1, NULL, 0);
  if (!size) xts_trap("invalid UTF-8 argument", "os.arg", 0);
  uint16_t *units = xts_alloc_string((size_t)size, "os.arg", 0);
  if (MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, text, -1, (wchar_t *)units, size) != size)
    xts_trap("cannot decode argument", "os.arg", 0);
  *out = (xts_string){.data = units, .len = (size_t)size - 1};
}

// A null name requests the working directory. Both Win32 APIs return the
// required size including NUL on a short buffer and exclude NUL on success.
// Retry if the process-wide value grew between calls.
static bool xts_windows_context_read(const wchar_t *name, xts_string *out) {
  DWORD capacity = 0;
  uint16_t *units = NULL;
  for (;;) {
    SetLastError(ERROR_SUCCESS);
    DWORD length = name ? GetEnvironmentVariableW(name, (wchar_t *)units, capacity)
                        : GetCurrentDirectoryW(capacity, (wchar_t *)units);
    if (!length) {
      if (!name) xts_trap("cannot read working directory", "os.cwd", 0);
      if (GetLastError() != ERROR_SUCCESS) return false;
      *out = (xts_string){0};
      return true;
    }
    if (length < capacity) {
      *out = (xts_string){.data = units, .len = length};
      return true;
    }
    capacity = length;
    units = xts_alloc_string(capacity, name ? "os.env" : "os.cwd", 0);
  }
}

bool xts_windows_context_env(xts_string name, xts_string *out) {
  if (!name.len || name.len > 32767) return false;
  for (size_t i = 0; i < name.len; ++i) {
    if (!name.data[i] || name.data[i] == '=') return false;
  }
  wchar_t *key = malloc((name.len + 1) * sizeof(*key));
  if (!key) xts_trap("cannot allocate environment name", "os.env", 0);
  memcpy(key, name.data, name.len * sizeof(*key));
  key[name.len] = 0;
  bool found = xts_windows_context_read(key, out);
  free(key);
  return found;
}

void xts_windows_context_cwd(xts_string *out) {
  xts_windows_context_read(NULL, out);
}
#endif

uint8_t xts_windows_run(const char *const *argv, int32_t *status, uint8_t *output,
                        size_t capacity, size_t *count, bool *truncated) {
  HANDLE reader = NULL, writer = NULL, child;
  if (count) {
    SECURITY_ATTRIBUTES attributes = { .nLength = sizeof(attributes), .bInheritHandle = TRUE };
    if (!CreatePipe(&reader, &writer, &attributes, 0)) return 7;
    if (!SetHandleInformation(reader, HANDLE_FLAG_INHERIT, 0)) {
      CloseHandle(reader);
      CloseHandle(writer);
      return 7;
    }
  }
  DWORD error = xts_windows_spawn(argv, writer, &child);
  if (writer) CloseHandle(writer);
  if (error) {
    if (reader) CloseHandle(reader);
    switch (error) {
      case ERROR_FILE_NOT_FOUND: case ERROR_PATH_NOT_FOUND: return 2;
      case ERROR_ACCESS_DENIED: return 3;
      case ERROR_FILENAME_EXCED_RANGE: case ERROR_NOT_ENOUGH_MEMORY: return 6;
      case ERROR_NO_UNICODE_TRANSLATION: return 1;
      default: return 7;
    }
  }

  // Keep draining after the caller's buffer fills so the child cannot block on stdout.
  if (reader) {
    uint8_t buffer[8192];
    *count = 0;
    *truncated = false;
    for (;;) {
      DWORD read;
      if (!ReadFile(reader, buffer, sizeof(buffer), &read, NULL)) {
        if (GetLastError() != ERROR_BROKEN_PIPE) error = ERROR_READ_FAULT;
        break;
      }
      if (!read) break;
      size_t size = read > capacity - *count ? capacity - *count : read;
      if (size) memcpy(output + *count, buffer, size);
      *count += size;
      if (size < read) *truncated = true;
    }
    CloseHandle(reader);
  }
  return xts_windows_wait(child, status) || error ? 7 : 0;
}
