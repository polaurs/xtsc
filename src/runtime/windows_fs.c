// Windows implementation of the fs module's byte and UTF-8 text APIs.
#include <winsock2.h>
#include <windows.h>
#include <bcrypt.h>
#include <string.h>
#include <wchar.h>

typedef struct { const uint8_t *data; size_t length; } xts_windows_bytes;

static uint8_t xts_fs_error(DWORD error) {
  switch (error) {
    case ERROR_INVALID_NAME: case ERROR_DIRECTORY: case ERROR_INVALID_PARAMETER: return 1;
    case ERROR_FILE_NOT_FOUND: case ERROR_PATH_NOT_FOUND: return 2;
    case ERROR_ACCESS_DENIED: case ERROR_WRITE_PROTECT: case ERROR_SHARING_VIOLATION: return 3;
    case ERROR_FILENAME_EXCED_RANGE: return 5;
    case ERROR_DISK_FULL: case ERROR_HANDLE_DISK_FULL: return 6;
    case ERROR_ALREADY_EXISTS: case ERROR_FILE_EXISTS: return 9;
    case ERROR_DIR_NOT_EMPTY: return 10;
    case ERROR_NOT_SAME_DEVICE: return 11;
    default: return 7;
  }
}

static uint8_t xts_fs_path(xts_windows_bytes path, wchar_t *out) {
  if (path.length >= 1024) return 5;
  if (!path.length || !path.data || memchr(path.data, 0, path.length)) return 1;
  int count = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, (const char *)path.data,
                                  (int)path.length, out, 1023);
  if (!count) return 1;
  out[count] = 0;
  return 0;
}

// Validate UTF-16 and enforce the slice API's UTF-8 byte limit. Win32
// consumes the original units, so no conversion buffer or string arena is needed.
static uint8_t xts_fs_string_path(xts_string path, wchar_t *name) {
  if (path.len >= 1024) return 5;
  if (!path.len || !path.data) return 1;
  memcpy(name, path.data, path.len * sizeof(*name));
  if (wmemchr(name, 0, path.len)) return 1;
  int bytes = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, name, (int)path.len,
                                  NULL, 0, NULL, NULL);
  if (!bytes) return 1;
  if (bytes >= 1024) return 5;
  name[path.len] = 0;
  return 0;
}

static uint8_t xts_fs_open_access(const wchar_t *name, HANDLE *file, DWORD access) {
  const bool update = (access & GENERIC_WRITE) != 0;
  const DWORD flags = FILE_FLAG_BACKUP_SEMANTICS | (update ? FILE_FLAG_OPEN_REPARSE_POINT : 0);
  *file = CreateFileW(name, access, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                      NULL, OPEN_EXISTING, flags, NULL);
  if (*file == INVALID_HANDLE_VALUE) return xts_fs_error(GetLastError());
  BY_HANDLE_FILE_INFORMATION info;
  if (GetFileType(*file) == FILE_TYPE_DISK && GetFileInformationByHandle(*file, &info) &&
      !(info.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) &&
      (!update || !(info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT))) return 0;
  CloseHandle(*file);
  return 4;
}

static uint8_t xts_fs_open_name(const wchar_t *name, HANDLE *file) {
  return xts_fs_open_access(name, file, GENERIC_READ);
}

static uint8_t xts_fs_open(xts_windows_bytes path, HANDLE *file) {
  wchar_t name[1024];
  uint8_t code = xts_fs_path(path, name);
  return code ? code : xts_fs_open_name(name, file);
}

static uint8_t xts_fs_size(HANDLE file, size_t *size) {
  LARGE_INTEGER value;
  if (!GetFileSizeEx(file, &value)) return xts_fs_error(GetLastError());
  *size = (size_t)value.QuadPart;
  return 0;
}

static uint8_t xts_fs_measure(const wchar_t *name, size_t *size) {
  HANDLE file;
  uint8_t code = xts_fs_open_name(name, &file);
  if (code) return code;
  code = xts_fs_size(file, size);
  if (!CloseHandle(file) && !code) return 8;
  return code;
}

uint8_t xts_windows_size(xts_windows_bytes path, size_t *size) {
  wchar_t name[1024];
  uint8_t code = xts_fs_path(path, name);
  return code ? code : xts_fs_measure(name, size);
}

uint8_t xts_windows_size_path(xts_string path, size_t *size) {
  wchar_t name[1024];
  uint8_t code = xts_fs_string_path(path, name);
  return code ? code : xts_fs_measure(name, size);
}

static DWORD xts_fs_chunk(size_t remaining) {
  return remaining > 1048576 ? 1048576 : (DWORD)remaining;
}

// Consumes file. Borrowed byte buffers pass limit == capacity. Only the owned
// text buffer may grow if another writer appends between the size check and EOF.
static uint8_t xts_fs_read(HANDLE file, uint8_t **data, size_t capacity, size_t limit,
                           size_t *count, bool *truncated) {
  uint8_t code = 0;
  *count = 0;
  *truncated = false;
  for (;;) {
    DWORD read;
    uint8_t extra;
    bool full = *count == capacity;
    if (!ReadFile(file, full ? &extra : *data + *count, full ? 1 : xts_fs_chunk(capacity - *count),
                  &read, NULL)) {
      code = xts_fs_error(GetLastError());
      break;
    }
    if (!read) break;
    if (full) {
      if (capacity == limit) { *truncated = true; break; }
      size_t growth = capacity < 4096 ? 4096 : capacity;
      capacity += growth > limit - capacity ? limit - capacity : growth;
      uint8_t *next = realloc(*data, capacity);
      if (!next) { code = 7; break; }
      *data = next;
      next[*count] = extra;
    }
    *count += read;
  }
  if (!CloseHandle(file) && !code) return 8;
  return code;
}

uint8_t xts_windows_read(xts_windows_bytes path, uint8_t *data, size_t capacity,
                         size_t *count, bool *truncated) {
  HANDLE file;
  uint8_t code = xts_fs_open(path, &file);
  if (code) return code;
  return xts_fs_read(file, &data, capacity, capacity, count, truncated);
}

static uint8_t xts_fs_stage(const wchar_t *name, HANDLE *out, FILE_RENAME_INFO **target) {
  wchar_t temp[2048], *leaf;
  uint8_t code = 0;
  DWORD size = GetFullPathNameW(name, 2048, temp, &leaf);
  if (!size) return xts_fs_error(GetLastError());
  if (size >= 2048) return 5;
  if (!leaf) return 4;
  if (leaf - temp > 2000) return 5;
  DWORD attributes = GetFileAttributesW(temp);
  if (attributes != INVALID_FILE_ATTRIBUTES && (attributes & FILE_ATTRIBUTE_DIRECTORY)) return 4;

  // Rename the still-open file by handle. A failing write never truncates the old file.
  DWORD bytes = size * sizeof(wchar_t);
  DWORD info_size = sizeof(FILE_RENAME_INFO) + bytes;
  FILE_RENAME_INFO *rename = calloc(1, info_size);
  if (!rename) return 7;
  rename->ReplaceIfExists = TRUE;
  rename->FileNameLength = bytes;
  memcpy(rename->FileName, temp, bytes);
  uint8_t random[12];
  if (BCryptGenRandom(NULL, random, sizeof(random), BCRYPT_USE_SYSTEM_PREFERRED_RNG)) {
    free(rename);
    return 7;
  }
  wcscpy(leaf, L".xts-");
  const wchar_t *hex = L"0123456789abcdef";
  for (size_t i = 0; i < sizeof(random); ++i) {
    leaf[5 + 2 * i] = hex[random[i] >> 4];
    leaf[6 + 2 * i] = hex[random[i] & 15];
  }
  leaf[5 + 2 * sizeof(random)] = 0;
  HANDLE file = CreateFileW(temp, GENERIC_WRITE | DELETE, 0, NULL, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, NULL);
  if (file == INVALID_HANDLE_VALUE) {
    code = xts_fs_error(GetLastError());
    free(rename);
    return code;
  }
  *out = file;
  *target = rename;
  return 0;
}

static uint8_t xts_fs_write_chunks(HANDLE file, const uint8_t *data, size_t length) {
  uint8_t code = 0;
  for (size_t offset = 0; offset < length;) {
    DWORD written;
    if (!WriteFile(file, data + offset, xts_fs_chunk(length - offset), &written, NULL)) {
      code = xts_fs_error(GetLastError());
      break;
    }
    if (!written) { code = 7; break; }
    offset += written;
  }
  return code;
}

static uint8_t xts_fs_finish(HANDLE file, FILE_RENAME_INFO *rename, uint8_t code, bool publish) {
  const DWORD info_size = sizeof(FILE_RENAME_INFO) + rename->FileNameLength;
  if (publish && !code && !SetFileInformationByHandle(file, FileRenameInfo, rename, info_size))
    code = xts_fs_error(GetLastError());
  free(rename);
  if (!publish || code) {
    FILE_DISPOSITION_INFO discard = { .DeleteFile = TRUE };
    if (!SetFileInformationByHandle(file, FileDispositionInfo, &discard, sizeof(discard)) && !code)
      code = xts_fs_error(GetLastError());
  }
  if (!CloseHandle(file) && !code) return 8;
  return code;
}

static uint8_t xts_fs_write(const wchar_t *name, const uint8_t *data, size_t length) {
  HANDLE file;
  FILE_RENAME_INFO *target;
  uint8_t code = xts_fs_stage(name, &file, &target);
  return code ? code : xts_fs_finish(file, target, xts_fs_write_chunks(file, data, length), true);
}

uint8_t xts_windows_write(xts_windows_bytes path, xts_windows_bytes data, size_t length) {
  if (length > data.length) return 1;
  wchar_t name[1024];
  uint8_t code = xts_fs_path(path, name);
  return code ? code : xts_fs_write(name, data.data, length);
}

#if defined(XTS_FS_TEXT) || defined(XTS_FS_BYTES)
// Own the read buffer until the entire file fits. Text and binary reads
// share the same limit check, including files growing after GetFileSizeEx.
static uint8_t xts_fs_read_all(xts_string path, size_t limit, uint8_t **data, size_t *count) {
  wchar_t name[1024];
  uint8_t code = xts_fs_string_path(path, name);
  if (code) return code;
  HANDLE file;
  code = xts_fs_open_name(name, &file);
  if (code) return code;

  size_t size;
  bool truncated;
  code = xts_fs_size(file, &size);
  if (!code && size > limit) code = 14;
  if (!code && size && !(*data = malloc(size))) code = 7;
  if (code) {
    CloseHandle(file);
    return code;
  }
  code = xts_fs_read(file, data, size, limit, count, &truncated);
  return !code && truncated ? 14 : code;
}
#endif

#ifdef XTS_FS_BYTES
uint8_t xts_windows_read_bytes(xts_string path, size_t limit, xts_string *storage, size_t *count) {
  uint8_t *data = NULL;
  uint8_t code = xts_fs_read_all(path, limit, &data, count);
  if (!code) xts_bytes_from_slice(data, *count, storage);
  free(data);
  return code;
}

uint8_t xts_windows_write_bytes(xts_string path, xts_string storage, size_t length) {
  if (!xts_bytes_valid(storage, length)) return 1;
  wchar_t name[1024];
  uint8_t code = xts_fs_string_path(path, name);
  return code ? code : xts_fs_write(name, (const uint8_t *)storage.data, length);
}
#endif

#ifdef XTS_FS_TEXT
uint8_t xts_windows_read_text(xts_string path, size_t limit, xts_string *text) {
  size_t count;
  uint8_t *data = NULL;
  uint8_t code = xts_fs_read_all(path, limit, &data, &count);
  if (!code) {
    bool valid;
    xts_text_decode_utf8_range(data, count, 0, count, text, &valid);
    if (!valid) code = 13;
  }
  free(data);
  return code;
}

uint8_t xts_windows_write_text(xts_string path, xts_string text, size_t *written) {
  wchar_t name[1024];
  uint8_t code = xts_fs_string_path(path, name);
  if (code) return code;
  size_t length;
  if (!xts_text_encode_utf8(text, NULL, SIZE_MAX, &length)) return 13;
  uint8_t *data = length ? malloc(length) : NULL;
  if (length && !data) return 7;
  if (!xts_text_encode_utf8(text, data, length, &length)) code = 13;
  else code = xts_fs_write(name, data, length);
  free(data);
  if (!code) *written = length;
  return code;
}
#endif

typedef struct {
  HANDLE handle;
  WIN32_FIND_DATAW entry;
  bool first;
} xts_fs_search;

static uint8_t xts_fs_open_search(wchar_t pattern[1026], xts_fs_search *search) {
  size_t end = wcslen(pattern);
  if (pattern[end - 1] != L'/' && pattern[end - 1] != L'\\') pattern[end++] = L'\\';
  pattern[end++] = L'*';
  pattern[end] = 0;
  search->first = true;
  search->handle = FindFirstFileW(pattern, &search->entry);
  if (search->handle != INVALID_HANDLE_VALUE) return 0;
  DWORD error = GetLastError();
  return error == ERROR_FILE_NOT_FOUND ? 0 : xts_fs_error(error);
}

// The returned name is borrowed until the next call. NULL indicates exhaustion.
static uint8_t xts_fs_next(xts_fs_search *search, const wchar_t **name) {
  *name = NULL;
  if (search->handle == INVALID_HANDLE_VALUE) return 0;
  for (;;) {
    if (!search->first && !FindNextFileW(search->handle, &search->entry)) {
      DWORD error = GetLastError();
      return error == ERROR_NO_MORE_FILES ? 0 : xts_fs_error(error);
    }
    search->first = false;
    const wchar_t *current = search->entry.cFileName;
    if (wcscmp(current, L".") && wcscmp(current, L"..")) {
      *name = current;
      return 0;
    }
  }
}

static uint8_t xts_fs_close_search(xts_fs_search *search, uint8_t code) {
  if (search->handle != INVALID_HANDLE_VALUE && !FindClose(search->handle) && !code) return 8;
  return code;
}

static uint8_t xts_fs_list(wchar_t pattern[1026], uint8_t *data, size_t capacity,
                           size_t *count, size_t *entries, bool *truncated) {
  *count = *entries = 0;
  *truncated = false;
  xts_fs_search search;
  uint8_t code = xts_fs_open_search(pattern, &search);
  if (code) return code;
  for (;;) {
    const wchar_t *name;
    code = xts_fs_next(&search, &name);
    if (code || !name) break;
    char utf8[4 * MAX_PATH];
    int length = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, name, -1,
                                     utf8, sizeof(utf8), NULL, NULL);
    if (!length) { code = 7; break; }
    size_t bytes = (size_t)length - 1;
    if (bytes + (*entries != 0) > capacity - *count) { *truncated = true; break; }
    if (*entries) data[(*count)++] = 0;
    memcpy(data + *count, utf8, bytes);
    *count += bytes;
    ++*entries;
  }
  return xts_fs_close_search(&search, code);
}

#ifdef XTS_STRING_SCOPE
// Only a nonempty name keeps the cursor open. The XTS loop always consumes
// the next entry, including one lookahead to distinguish exact limits from overflow.
uint8_t xts_windows_next_name(xts_string path, uint8_t **cursor, size_t remaining, xts_string *out) {
  xts_fs_search *search = (xts_fs_search *)*cursor;
  *out = (xts_string){0};
  if (!search) {
    wchar_t pattern[1026];
    uint8_t code = xts_fs_string_path(path, pattern);
    if (code) return code;
    DWORD attributes = GetFileAttributesW(pattern);
    if (attributes == INVALID_FILE_ATTRIBUTES) return xts_fs_error(GetLastError());
    if (!(attributes & FILE_ATTRIBUTE_DIRECTORY)) return 4;
    search = malloc(sizeof(*search));
    if (!search) return 7;
    code = xts_fs_open_search(pattern, search);
    if (code) { free(search); return code; }
  }
  const wchar_t *name;
  uint8_t code = xts_fs_next(search, &name);
  if (name) {
    if (!remaining) code = 14;
    else if (!WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, name, -1, NULL, 0, NULL, NULL)) code = 13;
    else {
      size_t length = wcslen(name);
      uint16_t *units = xts_alloc_string(length, "fs.listDirectory", 0);
      memcpy(units, name, length * sizeof(*units));
      *out = (xts_string){.data = units, .len = length};
      *cursor = (uint8_t *)search;
      return 0;
    }
  }
  code = xts_fs_close_search(search, code);
  free(search);
  *cursor = NULL;
  return code;
}
#endif

uint8_t xts_windows_list(xts_windows_bytes path, uint8_t *data, size_t capacity,
                         size_t *count, size_t *entries, bool *truncated) {
  wchar_t pattern[1026];
  uint8_t code = xts_fs_path(path, pattern);
  return code ? code : xts_fs_list(pattern, data, capacity, count, entries, truncated);
}

uint8_t xts_windows_list_path(xts_string path, uint8_t *data, size_t capacity,
                              size_t *count, size_t *entries, bool *truncated) {
  wchar_t pattern[1026];
  uint8_t code = xts_fs_string_path(path, pattern);
  return code ? code : xts_fs_list(pattern, data, capacity, count, entries, truncated);
}

static uint8_t xts_fs_change(const wchar_t *source, const wchar_t *destination, uint8_t action) {
  BOOL ok;
  switch (action) {
    case 0: ok = DeleteFileW(source); break;
    case 1: ok = CreateDirectoryW(source, NULL); break;
    case 2: ok = RemoveDirectoryW(source); break;
    case 3: ok = MoveFileExW(source, destination, MOVEFILE_REPLACE_EXISTING); break;
    default: return 1;
  }
  return ok ? 0 : xts_fs_error(GetLastError());
}

uint8_t xts_windows_change(xts_windows_bytes path, xts_windows_bytes target, uint8_t action) {
  wchar_t source[1024], destination[1024];
  uint8_t code = xts_fs_path(path, source);
  if (!code && action == 3) code = xts_fs_path(target, destination);
  return code ? code : xts_fs_change(source, destination, action);
}

uint8_t xts_windows_change_path(xts_string path, xts_string target, uint8_t action) {
  wchar_t source[1024], destination[1024];
  uint8_t code = xts_fs_string_path(path, source);
  if (!code && action == 3) code = xts_fs_string_path(target, destination);
  return code ? code : xts_fs_change(source, destination, action);
}

#ifdef XTS_FS_STAT
// GetFileAttributesExW reports the final link rather than its target.
// Treat any reparse point as a link, including directory junctions.
uint8_t xts_windows_stat(xts_string path, uint8_t *kind, size_t *size, double *modified_ms) {
  wchar_t name[1024];
  uint8_t code = xts_fs_string_path(path, name);
  if (code) return code;
  size_t end = wcslen(name);
  while (end > 1 && (name[end - 1] == L'/' || name[end - 1] == L'\\') && name[end - 2] != L':')
    name[--end] = 0;
  WIN32_FILE_ATTRIBUTE_DATA entry;
  if (!GetFileAttributesExW(name, GetFileExInfoStandard, &entry)) return xts_fs_error(GetLastError());
  DWORD flags = entry.dwFileAttributes;
  *kind = (flags & FILE_ATTRIBUTE_REPARSE_POINT) ? 3 : (flags & FILE_ATTRIBUTE_DIRECTORY) ? 2 :
          (flags & FILE_ATTRIBUTE_DEVICE) ? 0 : 1;
  if (path.len != end && *kind != 2 && *kind != 3) return 4;
  *size = *kind == 1 ? ((uint64_t)entry.nFileSizeHigh << 32) | entry.nFileSizeLow : 0;
  uint64_t ticks = ((uint64_t)entry.ftLastWriteTime.dwHighDateTime << 32) | entry.ftLastWriteTime.dwLowDateTime;
  // Truncate to milliseconds before the signed conversion. Dates before
  // 1970 retain their sign and round down, matching Darwin's timespec.
  *modified_ms = (double)(ticks / 10000) - 11644473600000.0;
  return 0;
}
#endif
