// Host-only helpers for the Windows whole-program and module caches. Each entry is an
// atomic frame: SHA256(key || sizes || payloads), two lengths, data, optional ABI.
enum { CACHE_DIGEST = 32, CACHE_LIMIT = 256 * 1024 * 1024 };
typedef struct {
  BCRYPT_HASH_HANDLE hash;
  BCRYPT_HASH_HANDLE compiler;
  unsigned char key[CACHE_DIGEST];
  unsigned char toolchain[CACHE_DIGEST];
  const char *directory;
  char *path;
  char *link_root;
  HANDLE *link_files;
  size_t link_count;
} xtsc_cache;

static bool cache_start(xtsc_cache *cache) {
  return BCryptCreateHash(BCRYPT_SHA256_ALG_HANDLE, &cache->hash, NULL, 0, NULL, 0, 0) == 0;
}

static void cache_bytes(xtsc_cache *cache, const void *data, size_t size) {
  if (!cache->hash || !size) return;
  if (size > UINT32_MAX || BCryptHashData(cache->hash, (PUCHAR)data, (ULONG)size, 0)) {
    BCryptDestroyHash(cache->hash);
    cache->hash = NULL;
  }
}

static bool cache_finish(xtsc_cache *cache, unsigned char *digest) {
  if (!cache->hash) return false;
  bool ok = BCryptFinishHash(cache->hash, digest, CACHE_DIGEST, 0) == 0;
  BCryptDestroyHash(cache->hash);
  cache->hash = NULL;
  return ok;
}

void xtsc_cache_number(xtsc_cache *cache, size_t value) {
  cache_bytes(cache, &value, sizeof(value));
}

void xtsc_cache_field(xtsc_cache *cache, const void *data, size_t size) {
  xtsc_cache_number(cache, size);
  cache_bytes(cache, data, size);
}

void xtsc_cache_close(xtsc_cache *cache) {
  if (!cache) return;
  if (cache->hash) BCryptDestroyHash(cache->hash);
  if (cache->compiler) BCryptDestroyHash(cache->compiler);
  for (size_t i = 0; i < cache->link_count; i++) CloseHandle(cache->link_files[i]);
  free(cache->link_files);
  free(cache->link_root);
  free(cache->path);
  free(cache);
}

static bool cache_hash_file(xtsc_cache *cache, const wchar_t *path) {
  FILE *file = _wfopen(path, L"rb");
  if (!file) return false;
  unsigned char block[65536];
  size_t count, size = 0;
  while ((count = fread(block, 1, sizeof(block), file)) != 0) {
    cache_bytes(cache, block, count);
    size += count;
  }
  bool ok = !ferror(file) && size != 0 && cache->hash;
  fclose(file);
  xtsc_cache_number(cache, size);
  return ok;
}

static bool cache_compiler(xtsc_cache *cache) {
  // Clone the immutable running image's hash state only within this invocation.
  if (cache->compiler)
    return BCryptDuplicateHash(cache->compiler, &cache->hash, NULL, 0, 0) == 0;
  wchar_t compiler[32768];
  DWORD n = GetModuleFileNameW(NULL, compiler, 32768);
  return n && n < 32768 && cache_start(cache) && cache_hash_file(cache, compiler)
      && BCryptDuplicateHash(cache->hash, &cache->compiler, NULL, 0, 0) == 0;
}

xtsc_cache *xtsc_cache_open(const char *directory) {
  wchar_t *wide = wide_string(directory);
  if (!wide) return NULL;
  DWORD attributes = GetFileAttributesW(wide);
  if (attributes == INVALID_FILE_ATTRIBUTES &&
      (CreateDirectoryW(wide, NULL) || GetLastError() == ERROR_ALREADY_EXISTS))
    attributes = GetFileAttributesW(wide);
  free(wide);
  if (attributes == INVALID_FILE_ATTRIBUTES || !(attributes & FILE_ATTRIBUTE_DIRECTORY)) return NULL;
  xtsc_cache *cache = calloc(1, sizeof(*cache));
  if (!cache || !cache_compiler(cache)) {
    xtsc_cache_close(cache);
    return NULL;
  }
  cache->directory = directory;
  return cache;
}

static unsigned char *cache_read(const char *path, size_t *length) {
  wchar_t *wide = wide_string(path);
  FILE *file = wide ? _wfopen(wide, L"rb") : NULL;
  free(wide);
  if (!file) return NULL;
  __int64 size = _filelengthi64(_fileno(file));
  unsigned char *data = size > 0 && size <= CACHE_LIMIT ? malloc((size_t)size + 1) : NULL;
  if (data && (fread(data, 1, (size_t)size, file) != (size_t)size || fgetc(file) != EOF || ferror(file))) {
    free(data);
    data = NULL;
  }
  fclose(file);
  if (data) {
    *length = (size_t)size;
    data[size] = 0;
  }
  return data;
}

// Only the unmodified portable LLVM-MinGW 20261202 x64 driver and linker
// have a known static link command. Keep custom installations on Clang.
// SHA-256 over the five files in cache_toolchain, the 32-byte LLVM DLL
// digest, then ld.lld.exe. Each raw file includes a trailing uint64 size.
// A changed linker alone does not invalidate module objects.
static char *cache_link_root(xtsc_cache *identity, wchar_t *path, wchar_t *name) {
  static const unsigned char pinned[CACHE_DIGEST] = {
    0x3e,0x36,0xc6,0x1d,0x2a,0xd5,0xb0,0x05,0x76,0xbe,0x0f,0x7c,0x7d,0x79,0xfb,0x0a,
    0x92,0xe1,0xa8,0xb8,0xa4,0x6a,0x11,0x27,0x6a,0x92,0x1b,0xcd,0x5f,0xef,0x80,0x18
  };
  if (getenv("LIBRARY_PATH") || getenv("LIB") || getenv("CCC_ADD_ARGS")
      || getenv("LLD_REPRODUCE") || getenv("LINK") || getenv("_LINK_")) return NULL;
  for (wchar_t *p = path; p < name; ++p) if (*p == L'/') *p = L'\\';
  *name = 0;
  static const wchar_t suffix[] = L"\\toolchain\\bin\\";
  size_t length = wcslen(suffix);
  if ((size_t)(name - path) < length || _wcsicmp(name - length, suffix)) return NULL;
  static const wchar_t *const extra[] = { L"clang.cfg", L"clang-23.cfg", L"x86_64-w64-windows-gnu-clang.cfg",
                                          L"x86_64-w64-mingw32-clang.cfg" };
  for (size_t i = 0; i < sizeof(extra) / sizeof(*extra); ++i) {
    if ((size_t)(name - path) + wcslen(extra[i]) >= 32768) return NULL;
    wcscpy(name, extra[i]);
    if (GetFileAttributesW(path) != INVALID_FILE_ATTRIBUTES || GetLastError() != ERROR_FILE_NOT_FOUND)
      return NULL;
  }
  wcscpy(name, L"ld.lld.exe");
  xtsc_cache link = {0};
  if (BCryptDuplicateHash(identity->hash, &link.hash, NULL, 0, 0) != 0) return NULL;
  unsigned char digest[CACHE_DIGEST];
  bool read = cache_hash_file(&link, path);
  if (!cache_finish(&link, digest) || !read || memcmp(pinned, digest, CACHE_DIGEST)) return NULL;
  name[-5] = 0; // Strip "\bin\".
  return utf8_path(path);
}

// Read the two large DLLs concurrently, with an independent SHA-256 state.
// The caller always joins this worker, including driver/config read errors.
typedef struct {
  wchar_t path[32768];
  unsigned char digest[CACHE_DIGEST];
  bool ok;
} cache_library;

static DWORD WINAPI cache_hash_library(void *context) {
  cache_library *library = context;
  xtsc_cache state = {0};
  bool read = cache_start(&state) && cache_hash_file(&state, library->path);
  library->ok = cache_finish(&state, library->digest) && read;
  return 0;
}

static bool cache_toolchain(xtsc_cache *cache, const char *compiler, bool check_linker) {
  if (getenv("CCC_OVERRIDE_OPTIONS") || getenv("COMPILER_PATH") || getenv("CLANG_CONFIG_FILE_SYSTEM_DIR")
      || getenv("CLANG_CONFIG_FILE_USER_DIR")) return false;
  wchar_t *wide = wide_string(compiler);
  wchar_t path[32768], *name = NULL;
  DWORD n = wide ? SearchPathW(NULL, wide, L".exe", 32768, path, &name) : 0;
  free(wide);
  if (!n || n >= 32768 || !name || _wcsicmp(name, L"clang.exe") != 0) return false;
  xtsc_cache_field(cache, path, n * sizeof(*path));
  static const wchar_t *const files[] = {
    L"clang.exe", L"clang-23.exe", L"x86_64-w64-windows-gnu.cfg", L"mingw32-common.cfg",
    L"libclang-cpp.dll"
  };
  static const wchar_t llvm[] = L"libLLVM-23.dll";
  size_t prefix = (size_t)(name - path);
  if (prefix + sizeof(llvm) / sizeof(*llvm) > 32768) return false;
  cache_library library;
  wmemcpy(library.path, path, prefix);
  wcscpy(library.path + prefix, llvm);
  xtsc_cache identity = {0};
  if (!cache_start(&identity)) return false;
  HANDLE worker = CreateThread(NULL, 0, cache_hash_library, &library, 0, NULL);
  if (!worker) cache_hash_library(&library);
  bool valid = true;
  for (size_t i = 0; i < sizeof(files) / sizeof(*files); i++) {
    if ((size_t)(name - path) + wcslen(files[i]) >= 32768) { valid = false; break; }
    wcscpy(name, files[i]);
    if (!cache_hash_file(&identity, path)) { valid = false; break; }
  }
  if (worker) {
    WaitForSingleObject(worker, INFINITE);
    CloseHandle(worker);
  }
  valid = valid && library.ok;
  if (valid) cache_bytes(&identity, library.digest, CACHE_DIGEST);
  // Bypass the wrapper only when the caller chose that executable by path.
  if (valid && check_linker && compiler[0] && compiler[1] == ':' && (compiler[2] == '/' || compiler[2] == '\\'))
    cache->link_root = cache_link_root(&identity, path, name);
  if (!cache_finish(&identity, cache->toolchain) || !valid) return false;
  cache_bytes(cache, cache->toolchain, CACHE_DIGEST);
  return cache->hash != NULL;
}

// LLVM-MinGW prints non-ASCII file names as octal escapes in #line markers,
// then rejects those escapes when it reads its own preprocessed C. Decode
// only UTF-8 bytes inside marker paths. Leave all other literals untouched.
static bool cache_normalize_markers(unsigned char *data, size_t *size, bool generated) {
  // Normalize only the temporary primary name. Keep system header markers,
  // expanded __FILE__ literals, pragmas and included header paths significant.
  static const char stable[] = "./compiler.c";
  if (*size < 6 || memcmp(data, "# 1 \"", 5)) return false;
  const unsigned char *last = memchr(data + 5, '"', *size - 5);
  if (!last) return false;
  size_t length = (size_t)(last - data - 5);
  if (generated && length < sizeof(stable) - 1) return false;
  unsigned char *primary = generated ? malloc(length) : NULL;
  if (generated && !primary) return false;
  if (primary) memcpy(primary, data + 5, length);
  unsigned char *out = data, *end = data + *size;
  for (const unsigned char *line = data; line < end;) {
    const unsigned char *next = memchr(line, '\n', (size_t)(end - line));
    next = next ? next + 1 : end;
    const unsigned char *p = line;
    if (line[0] == '#' && line[1] == ' ') {
      const unsigned char *name = line + 2;
      while (*name >= '0' && *name <= '9') ++name;
      if (*name == ' ' && name[1] == '"') {
        while (p < name + 2) *out++ = *p++;
        if (primary && (size_t)(next - p) > length && p[length] == '"' && !memcmp(p, primary, length)) {
          memcpy(out, stable, sizeof(stable) - 1);
          out += sizeof(stable) - 1;
          p += length;
        }
        while (p < next && *p != '"') {
          if (*p == '\\' && p + 1 < next) {
            if (next - p >= 4 && (p[1] == '2' || p[1] == '3') &&
                p[2] >= '0' && p[2] <= '7' && p[3] >= '0' && p[3] <= '7') {
              *out++ = (unsigned char)((p[1] - '0') * 64 + (p[2] - '0') * 8 + p[3] - '0');
              p += 4;
              continue;
            }
            *out++ = *p++;
          }
          *out++ = *p++;
        }
      }
    }
    if (out != p) memmove(out, p, (size_t)(next - p));
    out += next - p;
    line = next;
  }
  free(primary);
  *out = 0;
  *size = (size_t)(out - data);
  return true;
}

static unsigned char *cache_load_snapshot(const char *snapshot, size_t *size, bool generated) {
  unsigned char *data = cache_read(snapshot, size);
  if (data && !cache_normalize_markers(data, size, generated)) {
    free(data);
    return NULL;
  }
  return data;
}

static bool cache_snapshot(xtsc_cache *cache, const char *snapshot, bool generated) {
  size_t size = 0;
  unsigned char *data = cache_load_snapshot(snapshot, &size, generated);
  if (!data) return false;
  xtsc_cache_field(cache, data, size);
  wchar_t *wide = wide_string(snapshot);
  FILE *file = wide ? _wfopen(wide, L"wb") : NULL;
  free(wide);
  bool ok = file && fwrite(data, 1, size, file) == size;
  free(data);
  return file && fclose(file) == 0 && ok;
}

static bool cache_select(xtsc_cache *cache, char kind) {
  free(cache->path);
  cache->path = NULL;
  if (!cache_finish(cache, cache->key)) return false;
  size_t size = strlen(cache->directory) + 80;
  cache->path = malloc(size);
  if (!cache->path) return false;
  int pos = snprintf(cache->path, size, "%s/win1-%c-", cache->directory, kind);
  if (pos < 0 || (size_t)pos + 2 * CACHE_DIGEST >= size) return false;
  for (size_t i = 0; i < CACHE_DIGEST; i++) sprintf(cache->path + pos + 2 * i, "%02x", cache->key[i]);
  return true;
}

bool xtsc_cache_emission(xtsc_cache *cache) {
  return cache_select(cache, 'c');
}

bool xtsc_cache_object(xtsc_cache *cache, const char *compiler, const char *snapshot, bool release) {
  if (!cache_start(cache)) return false;
  cache_bytes(cache, cache->key, CACHE_DIGEST);
  xtsc_cache_number(cache, release);
  return cache_snapshot(cache, snapshot, true) && cache_toolchain(cache, compiler, false) && cache_select(cache, 'o');
}

// Called after the whole-program or split object pass verified this toolchain.
// Keep native objects independent of the XTS graph. Hash the exact C snapshot
// that will be compiled, including its original path and all expanded headers.
bool xtsc_cache_native(xtsc_cache *cache, const char *compiler, const char *snapshot, bool release, bool dll) {
  if (!cache_compiler(cache)) return false;
  xtsc_cache_field(cache, compiler, strlen(compiler));
  cache_bytes(cache, cache->toolchain, CACHE_DIGEST);
  xtsc_cache_number(cache, release);
  xtsc_cache_number(cache, dll);
  bool ready = cache_snapshot(cache, snapshot, false);
  return cache_select(cache, 'n') && ready;
}

static bool cache_checksum(xtsc_cache *cache, const unsigned char *data, size_t size, unsigned char *dest) {
  if (!cache_start(cache)) return false;
  cache_bytes(cache, cache->key, CACHE_DIGEST);
  cache_bytes(cache, data, size);
  return cache_finish(cache, dest);
}

static bool cache_stage(const char *path, const unsigned char *data, size_t size) {
  int fd = xtsc_create_file(path, 0);
  if (fd < 0) return false;
  bool ok = _write(fd, data, (unsigned)size) == (int)size;
  if (_close(fd) || !ok) { xtsc_unlink(path); return false; }
  return true;
}

enum { CACHE_HEADER = CACHE_DIGEST + 2 * sizeof(size_t) };

static unsigned char *cache_frame(xtsc_cache *cache, size_t lengths[2]) {
  size_t size = 0;
  unsigned char digest[CACHE_DIGEST];
  unsigned char *frame = cache_read(cache->path, &size);
  if (size > CACHE_HEADER && cache_checksum(cache, frame + CACHE_DIGEST, size - CACHE_DIGEST, digest)
      && !memcmp(frame, digest, CACHE_DIGEST)) {
    memcpy(lengths, frame + CACHE_DIGEST, 2 * sizeof(size_t));
    if (lengths[0] && lengths[0] <= size - CACHE_HEADER && lengths[1] == size - CACHE_HEADER - lengths[0])
      return frame;
  }
  free(frame);
  return NULL;
}

// 0 means miss, 1 is a single file, 2 includes the generated C header.
int xtsc_cache_restore(xtsc_cache *cache, const char *output, const char *header) {
  size_t lengths[2];
  unsigned char *frame = cache_frame(cache, lengths);
  int status = 0;
  if (frame && (!lengths[1] || header) && cache_stage(output, frame + CACHE_HEADER, lengths[0])) {
    if (!lengths[1]) status = 1;
    else if (cache_stage(header, frame + CACHE_HEADER + lengths[0], lengths[1])) status = 2;
    else xtsc_unlink(output);
  }
  free(frame);
  return status;
}

void xtsc_cache_store(xtsc_cache *cache, const char *output, const char *header) {
  size_t lengths[2] = {0};
  unsigned char *data = cache_read(output, &lengths[0]);
  unsigned char *abi = header ? cache_read(header, &lengths[1]) : NULL;
  size_t size = CACHE_HEADER + lengths[0] + lengths[1];
  unsigned char *frame = data && (!header || abi) && size <= CACHE_LIMIT ? malloc(size) : NULL;
  if (frame) {
    memcpy(frame + CACHE_DIGEST, lengths, sizeof(lengths));
    memcpy(frame + CACHE_HEADER, data, lengths[0]);
    if (abi) memcpy(frame + CACHE_HEADER + lengths[0], abi, lengths[1]);
    if (cache_checksum(cache, frame + CACHE_DIGEST, size - CACHE_DIGEST, frame))
      xtsc_replace_file(cache->path, frame, size);
    free(frame);
  }
  free(data);
  free(abi);
}
