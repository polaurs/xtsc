// Final images are reusable only for a fully known static MinGW link.
// This runs after the compiler and LLD match cache_link_root's pinned identity.
bool xtsc_archive_inputs(char **links, size_t count, bool native) {
  for (size_t i = 0; i < count; ++i) {
    const char *path = links[i];
    if (!strncmp(path, "-l", 2)) continue;
    const char *ext = strrchr(path, '.');
    if (!ext || (strcmp(ext, ".obj") && strcmp(ext, ".o") && strcmp(ext, ".lib")
        && strcmp(ext, ".a") && (!native || strcmp(ext, ".c")))) return false;
  }
  return true;
}

// Accept only directives that cannot introduce an unlisted input. In
// particular a /DEFAULTLIB in any member requires a real link every time.
static bool link_directives(const unsigned char *p, size_t n) {
  while (n) {
    if (*p <= ' ') { ++p; --n; continue; }
    if (!((n >= 8 && !memcmp(p, "-export:", 8))
       || (n >= 11 && !memcmp(p, "-aligncomm:", 11))
       || (n >= 17 && !memcmp(p, "-exclude-symbols:", 17)))) return false;
    while (n && *p > ' ') { ++p; --n; }
  }
  return true;
}

static uint32_t link_u32(const unsigned char *p) {
  uint32_t value;
  memcpy(&value, p, sizeof(value));
  return value;
}

static bool link_object(const unsigned char *p, size_t n) {
  if (n < 20) return false;
  // Short import objects contain a symbol name and DLL name, no directives.
  if (!memcmp(p, "\0\0\xff\xff\0\0\x64\x86", 8)) return true;
  if (p[0] != 0x64 || p[1] != 0x86 || p[16] || p[17]) return false;
  size_t sections = p[2] + 256u * p[3];
  if (!sections || sections > (n - 20) / 40) return false;
  for (size_t i = 0; i < sections; ++i) {
    const unsigned char *section = p + 20 + 40 * i;
    // A long COFF section name may resolve to .drectve via the string table.
    if (*section == '/') {
      size_t table = link_u32(p + 8) + 18ull * link_u32(p + 12), offset = 0;
      for (size_t j = 1; j < 8 && section[j]; ++j) {
        if (section[j] < '0' || section[j] > '9') return false;
        offset = offset * 10 + section[j] - '0';
      }
      if (table + offset + 8 > n || !memcmp(p + table + offset, ".drectve", 8)) return false;
    }
    if (memcmp(section, ".drectve", 8)) continue;
    size_t size = link_u32(section + 16), start = link_u32(section + 20);
    if (start > n || size > n - start || !link_directives(p + start, size)) return false;
  }
  return true;
}

static bool link_closed_input(const unsigned char *p, size_t n) {
  // Iterate ordinary ar members only. Thin archives, bitcode, linker
  // scripts and unrecognized layouts take the uncached path.
  if (n < 8 || memcmp(p, "!<arch>\n", 8)) return link_object(p, n);
  size_t at = 8;
  while (at < n) {
    if (n - at < 60 || p[at+58] != 96 || p[at+59] != '\n') return false;
    size_t size = 0;
    for (size_t j = 48; j < 58 && p[at+j] != ' '; ++j) {
      if (p[at+j] < '0' || p[at+j] > '9') return false;
      size = size * 10 + p[at+j] - '0';
    }
    bool index = !memcmp(p + at, "/ ", 2) || !memcmp(p + at, "// ", 3);
    at += 60;
    if (!size || size > n - at || (!index && !link_object(p + at, size))) return false;
    at += size + (size & 1);
  }
  return at == n;
}

static bool link_input(xtsc_cache *cache, const char *path, bool staged) {
  wchar_t *wide = wide_string(path);
  HANDLE file = wide ? CreateFileW(wide, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING,
                                  FILE_FLAG_SEQUENTIAL_SCAN, NULL) : INVALID_HANDLE_VALUE;
  free(wide);
  if (file == INVALID_HANDLE_VALUE) return false;
  // Hold public inputs against writes and replacements until LLD has
  // finished. Files inside the build's own staging directory are private.
  if (!staged) cache->link_files[cache->link_count++] = file;
  LARGE_INTEGER len;
  bool ok = GetFileSizeEx(file, &len) && len.QuadPart > 0 && len.QuadPart <= CACHE_LIMIT;
  unsigned char *data = ok ? malloc((size_t)len.QuadPart) : NULL;
  DWORD bytes;
  ok = data && ReadFile(file, data, (DWORD)len.QuadPart, &bytes, NULL)
       && bytes == len.QuadPart && link_closed_input(data, bytes);
  if (ok) xtsc_cache_field(cache, data, bytes);
  if (staged) CloseHandle(file);
  free(data);
  return ok && cache->hash;
}

// Follow the exact argv assembled by linkArchive. With -Bstatic, the pinned
// MinGW driver searches the first -L directory for libNAME.a (or :FILE).
// Never infer a resolution in another directory or via an alternate suffix.
static bool link_key(xtsc_cache *cache, char **args, size_t count, const char *output) {
  const char *lib = NULL;
  // All private artifacts go through concatenateDirectory, which also
  // prefixes relative directory names with "./". Compare their actual paths.
  const char *separator = strrchr(output, '/');
  if (!separator) return false;
  size_t dir = (size_t)(separator + 1 - output);
  for (size_t i = 0; i < count; ++i) {
    const char *arg = args[i];
    if (i && !strcmp(args[i-1], "-o")) continue; // private program.exe
    bool staged = !strncmp(arg, output, dir);
    const char *key = staged ? arg + dir : arg;
    xtsc_cache_field(cache, key, strlen(key));
    if (!i) continue; // ld.lld.exe already verified
    if (!strcmp(args[i-1], "-L")) {
      if (!lib) lib = arg;
    } else if (!strncmp(arg, "-l", 2)) {
      const char *name = arg + 2;
      bool exact = *name == ':';
      if (exact) ++name;
      if (!lib || !*name || strpbrk(name, ":/\\")) return false;
      size_t capacity = strlen(lib) + strlen(name) + 8;
      char *path = malloc(capacity);
      if (!path) return false;
      snprintf(path, capacity, "%s/%s%s%s", lib, exact ? "" : "lib", name, exact ? "" : ".a");
      bool ok = link_input(cache, path, false);
      free(path);
      if (!ok) return false;
    } else if (*arg != '-' && strcmp(args[i-1], "-m") && strcmp(args[i-1], "--stack")) {
      if (!link_input(cache, arg, staged)) return false;
    }
  }
  return cache->hash != NULL;
}

// Use one replaceable frame per entry, not a full executable per keystroke.
// Its checksum is bound to the actual link key, independent of the slot name.
int xtsc_link_probe(xtsc_cache *cache, char **args, size_t count, const char *entry, const char *output,
                    unsigned char **image) {
  if (!cache || !cache->link_root || !cache_compiler(cache)) return -1;
  xtsc_cache_field(cache, entry, strlen(entry));
  if (!cache_select(cache, 'e') || !cache_compiler(cache)) return -1;
  cache->link_files = calloc(count, sizeof(HANDLE));
  if (!cache->link_files || !link_key(cache, args, count, output)
      || !cache_finish(cache, cache->key)) return -1;
  // "run" needs a private executable. A build can defer materialization
  // until publication. The driver frees this frame on every exit path.
  if (!image) return xtsc_cache_restore(cache, output, NULL);
  size_t lengths[2];
  unsigned char *frame = cache_frame(cache, lengths);
  if (!frame || lengths[1]) { free(frame); return 0; }
  *image = frame;
  return 1;
}

// The caller holds the output directory lock. Only keep a regular, single-link
// destination whose bytes exactly match the validated cache payload.
static bool link_output_matches(const char *output, const unsigned char *data, size_t size) {
  wchar_t *path = wide_string(output);
  HANDLE file = path ? CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING,
      FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_SEQUENTIAL_SCAN, NULL) : INVALID_HANDLE_VALUE;
  free(path);
  if (file == INVALID_HANDLE_VALUE) return false;
  BY_HANDLE_FILE_INFORMATION info;
  bool ok = GetFileType(file) == FILE_TYPE_DISK && GetFileInformationByHandle(file, &info)
      && info.nNumberOfLinks == 1 && !(info.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY |
          FILE_ATTRIBUTE_REPARSE_POINT | FILE_ATTRIBUTE_READONLY))
      && !info.nFileSizeHigh && info.nFileSizeLow == size;
  unsigned char buffer[65536];
  for (size_t at = 0; ok && at < size;) {
    DWORD n = 0;
    ok = ReadFile(file, buffer, sizeof(buffer), &n, NULL) && n && n <= size - at
        && !memcmp(buffer, data + at, n);
    at += n;
  }
  CloseHandle(file);
  return ok;
}

int xtsc_publish_artifact(const char *source, const char *target, const unsigned char *image) {
  if (image) {
    size_t size;
    memcpy(&size, image + CACHE_DIGEST, sizeof(size));
    const unsigned char *data = image + CACHE_HEADER;
    if (link_output_matches(target, data, size)) return 0;
    if (!cache_stage(source, data, size)) return -1;
  }
  return xtsc_move(source, target);
}
