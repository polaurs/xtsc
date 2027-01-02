// Linked only into the Windows compiler. XTS uses UTF-8 paths and '/' for
// canonical module identities. Keep Win32 handles out of the XTS C ABI.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <bcrypt.h>
#include <errno.h>
#include <fcntl.h>
#include <io.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <wchar.h>

#include "windows_process.h"

static char *utf8_path(const wchar_t *path) {
  int size = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, path, -1, NULL, 0, NULL, NULL);
  if (!size) return NULL;
  char *result = malloc((size_t)size);
  if (!result || !WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, path, -1, result, size, NULL, NULL)) {
    free(result);
    return NULL;
  }
  for (char *p = result; *p; ++p) if (*p == '\\') *p = '/';
  return result;
}

static HANDLE open_metadata(const char *path) {
  wchar_t *wide = wide_string(path);
  if (!wide) return INVALID_HANDLE_VALUE;
  HANDLE file = CreateFileW(wide, FILE_READ_ATTRIBUTES, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                            NULL, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, NULL);
  free(wide);
  return file;
}

char *xtsc_realpath(const char *path, char *unused) {
  (void)unused;
  HANDLE file = open_metadata(path);
  if (file == INVALID_HANDLE_VALUE) return NULL;
  // Most module paths fit the first query. Keep the long-path retry.
  wchar_t local[512], *wide = local;
  DWORD size = sizeof(local) / sizeof(*local);
  DWORD written = GetFinalPathNameByHandleW(file, wide, size, FILE_NAME_NORMALIZED);
  if (written >= size) {
    size = written;
    wide = malloc(size * sizeof(*wide));
    written = wide ? GetFinalPathNameByHandleW(file, wide, size, FILE_NAME_NORMALIZED) : 0;
  }
  CloseHandle(file);
  char *result = NULL;
  if (written && written < size) {
    const wchar_t *name = wide;
    if (wcsncmp(name, L"\\\\?\\UNC\\", 8) == 0) {
      wide[6] = L'\\';
      name += 6;
    } else if (wcsncmp(name, L"\\\\?\\", 4) == 0) {
      name += 4;
    }
    result = utf8_path(name);
  }
  if (wide != local) free(wide);
  return result;
}

int xtsc_executable_path(char *output, uint32_t *size) {
  wchar_t wide[32768];
  DWORD length = GetModuleFileNameW(NULL, wide, 32768);
  if (!length || length >= 32768) return -1;
  char *path = utf8_path(wide);
  if (!path) return -1;
  size_t required = strlen(path) + 1;
  bool fits = required <= *size;
  if (fits) memcpy(output, path, required);
  *size = (uint32_t)required;
  free(path);
  return fits ? 0 : -1;
}

bool xtsc_regular_file(const char *path) {
  HANDLE file = open_metadata(path);
  if (file == INVALID_HANDLE_VALUE) return false;
  BY_HANDLE_FILE_INFORMATION info;
  bool regular = GetFileType(file) == FILE_TYPE_DISK && GetFileInformationByHandle(file, &info)
                 && !(info.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY);
  CloseHandle(file);
  return regular;
}

size_t xtsc_file_length(const char *path) {
  HANDLE file = open_metadata(path);
  if (file == INVALID_HANDLE_VALUE) return 0;
  LARGE_INTEGER length;
  bool ok = GetFileSizeEx(file, &length);
  CloseHandle(file);
  return ok ? (size_t)length.QuadPart : 0;
}

FILE *xtsc_stdout(void) { return stdout; }
int xtsc_discard_output(FILE *stream) {
  // UCRT discards the write buffer on a failed fflush.
  clearerr(stream);
  return 0;
}

int xtsc_run(const char *const *argv, int32_t *status) {
  HANDLE child;
  DWORD error = xts_windows_spawn(argv, NULL, &child);
  return (int)(error ? error : xts_windows_wait(child, status));
}

int xtsc_start_process(const char *const *argv, HANDLE *child) {
  return (int)xts_windows_spawn(argv, NULL, child);
}

int xtsc_wait_process(HANDLE child, int32_t *status) {
  return (int)xts_windows_wait(child, status);
}

static bool random_suffix(char *path) {
  static const char alphabet[] = "abcdefghijklmnopqrstuvwxyz012345";
  uint8_t bytes[6];
  size_t length = strlen(path);
  if (length < sizeof(bytes) || BCryptGenRandom(NULL, bytes, sizeof(bytes), BCRYPT_USE_SYSTEM_PREFERRED_RNG))
    return false;
  for (size_t i = 0; i < sizeof(bytes); ++i) path[length - sizeof(bytes) + i] = alphabet[bytes[i] & 31];
  return true;
}

// UCRT tmpfile() can require write access to the drive root. Use the user's
// temporary directory and let Windows delete the file on the last close.
int xtsc_response_file(void) {
  wchar_t path[32768];
  DWORD length = GetTempPathW(32768, path);
  if (!length || length >= 32768 - 32) return -1;
  char name[] = "xtsc-check-XXXXXX";
  for (int i = 0; i < 32 && random_suffix(name); ++i) {
    for (size_t j = 0; j < sizeof(name); ++j) path[length + j] = (wchar_t)name[j];
    int fd = _wopen(path, _O_BINARY | _O_RDWR | _O_CREAT | _O_EXCL | _O_NOINHERIT |
                   _O_TEMPORARY | _O_SHORT_LIVED, _S_IREAD | _S_IWRITE);
    if (fd >= 0 || errno != EEXIST) return fd;
  }
  return -1;
}

char *xtsc_make_temp_directory(char *path) {
  for (int i = 0; i < 32 && random_suffix(path); ++i) {
    wchar_t *wide = wide_string(path);
    if (!wide) break;
    BOOL ok = CreateDirectoryW(wide, NULL);
    DWORD error = GetLastError();
    free(wide);
    if (ok) return path;
    if (error != ERROR_ALREADY_EXISTS) break;
  }
  return NULL;
}

int xtsc_create_file(const char *path, uint32_t mode) {
  (void)mode;
  wchar_t *wide = wide_string(path);
  if (!wide) return -1;
  int fd = _wopen(wide, _O_BINARY | _O_WRONLY | _O_CREAT | _O_EXCL | _O_NOINHERIT, _S_IREAD | _S_IWRITE);
  free(wide);
  return fd;
}

void *xtsc_create_init_file(const char *path) {
  const int descriptor = xtsc_create_file(path, 0);
  if (descriptor < 0) return NULL;
  FILE *file = _fdopen(descriptor, "wb");
  if (!file) _close(descriptor);
  return file;
}

static int directory_empty(const wchar_t *path) {
  const size_t length = wcslen(path);
  wchar_t *pattern = malloc((length + 3) * sizeof(*pattern));
  if (!pattern) return -1;
  wcscpy(pattern, path);
  size_t end = length;
  while (end > 0 && (pattern[end - 1] == L'\\' || pattern[end - 1] == L'/')) --end;
  pattern[end++] = L'\\';
  pattern[end++] = L'*';
  pattern[end] = 0;
  WIN32_FIND_DATAW entry;
  HANDLE search = FindFirstFileW(pattern, &entry);
  free(pattern);
  if (search == INVALID_HANDLE_VALUE) {
    return GetLastError() == ERROR_FILE_NOT_FOUND ? 1 : -1;
  }
  int result = 1;
  do {
    if (wcscmp(entry.cFileName, L".") != 0 && wcscmp(entry.cFileName, L"..") != 0) {
      result = 0;
      break;
    }
  } while (FindNextFileW(search, &entry));
  FindClose(search);
  return result;
}

int32_t xtsc_prepare_init_directory(const char *path) {
  wchar_t *wide = wide_string(path);
  if (!wide) return -1;
  DWORD attributes = GetFileAttributesW(wide);
  if (attributes != INVALID_FILE_ATTRIBUTES && !(attributes & FILE_ATTRIBUTE_DIRECTORY)) {
    free(wide);
    return -2;
  }
  if (attributes == INVALID_FILE_ATTRIBUTES) {
    if (CreateDirectoryW(wide, NULL)) {
      free(wide);
      return 2;
    }
    if (GetLastError() != ERROR_ALREADY_EXISTS) {
      free(wide);
      return -1;
    }
    attributes = GetFileAttributesW(wide);
  }
  if (attributes == INVALID_FILE_ATTRIBUTES) {
    free(wide);
    return -1;
  }
  if (!(attributes & FILE_ATTRIBUTE_DIRECTORY)) {
    free(wide);
    return -2;
  }
  const int result = directory_empty(wide);
  free(wide);
  return result;
}

int xtsc_unlink(const char *path) {
  wchar_t *wide = wide_string(path);
  BOOL ok = wide && DeleteFileW(wide);
  free(wide);
  return ok ? 0 : -1;
}

int xtsc_rmdir(const char *path) {
  wchar_t *wide = wide_string(path);
  BOOL ok = wide && RemoveDirectoryW(wide);
  free(wide);
  return ok ? 0 : -1;
}

int xtsc_move(const char *from, const char *to) {
  wchar_t *source = wide_string(from), *target = wide_string(to);
  BOOL ok = source && target && MoveFileExW(source, target, MOVEFILE_REPLACE_EXISTING);
  free(source);
  free(target);
  return ok ? 0 : -1;
}

int xtsc_backup_file(const char *from, const char *to) {
  wchar_t *source = wide_string(from), *target = wide_string(to);
  int result = -1;
  if (source && target) {
    if (CreateHardLinkW(target, source, NULL)) result = 1;
    else if (GetLastError() == ERROR_FILE_NOT_FOUND) result = 0;
    else if (CopyFileW(source, target, TRUE)) result = 1;
  }
  free(source);
  free(target);
  return result;
}

// A single synchronous driver publishes one directory at a time. Key the
// mutex by directory identity so path aliases serialize the same transaction.
static HANDLE publish_mutex;
int xtsc_lock_directory(const char *path) {
  HANDLE directory = open_metadata(path);
  if (directory == INVALID_HANDLE_VALUE) return -1;
  BY_HANDLE_FILE_INFORMATION info;
  BOOL ok = GetFileInformationByHandle(directory, &info);
  CloseHandle(directory);
  if (!ok) return -1;
  wchar_t name[80];
  swprintf(name, 80, L"Local\\xtsc-%08lx-%08lx%08lx", info.dwVolumeSerialNumber,
           info.nFileIndexHigh, info.nFileIndexLow);
  publish_mutex = CreateMutexW(NULL, FALSE, name);
  if (!publish_mutex) return -1;
  DWORD result = WaitForSingleObject(publish_mutex, INFINITE);
  if (result == WAIT_OBJECT_0 || result == WAIT_ABANDONED) return 0;
  CloseHandle(publish_mutex);
  return -1;
}

int xtsc_unlock_directory(int lock) {
  (void)lock;
  BOOL ok = ReleaseMutex(publish_mutex);
  CloseHandle(publish_mutex);
  return ok ? 0 : -1;
}

static volatile LONG interrupted;
static BOOL WINAPI defer_interrupt(DWORD event) {
  if (event != CTRL_C_EVENT && event != CTRL_BREAK_EVENT) return FALSE;
  InterlockedExchange(&interrupted, 1);
  return TRUE;
}

bool xtsc_block_interrupt(uint32_t *previous) {
  (void)previous;
  return SetConsoleCtrlHandler(defer_interrupt, TRUE) != 0;
}

bool xtsc_restore_interrupt(uint32_t *previous) {
  (void)previous;
  BOOL ok = SetConsoleCtrlHandler(defer_interrupt, FALSE);
  if (InterlockedExchange(&interrupted, 0)) ExitProcess(130);
  return ok != 0;
}

bool xtsc_replace_file(const char *path, const uint8_t *data, size_t length) {
  const char *last = strrchr(path, '/');
  const char *backslash = strrchr(path, '\\');
  if (backslash && (!last || backslash > last)) last = backslash;
  size_t prefix = last ? (size_t)(last + 1 - path) : 0;
  char *temp = malloc(prefix + sizeof(".xtsc-fmt.XXXXXX"));
  if (!temp) return false;
  memcpy(temp, path, prefix);
  strcpy(temp + prefix, ".xtsc-fmt.XXXXXX");
  int fd = random_suffix(temp) ? xtsc_create_file(temp, 0) : -1;
  bool ok = false;
  if (fd >= 0) {
    FILE *output = _fdopen(fd, "wb");
    if (output) {
      ok = (!length || fwrite(data, 1, length, output) == length)
           && fflush(output) == 0 && _commit(fd) == 0;
      if (fclose(output) != 0) ok = false;
    } else {
      _close(fd);
    }
    if (ok) ok = xtsc_move(temp, path) == 0;
    if (!ok) xtsc_unlink(temp);
  }
  free(temp);
  return ok;
}

#include "windows_cache.h"
#include "windows_link_cache.h"
#include "windows_split.h"
