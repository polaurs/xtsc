// The emitter puts the shared runtime before #line markers for each unit.
// Split the *same* preprocessed bytes we hash, including all imported layouts
// and bound function declarations selected by emitUnitInterface.
typedef struct {
  const char *object;
  unsigned char *frame;
  size_t length;
} xtsc_member;

typedef struct {
  xtsc_cache *cache;
  unsigned char common[CACHE_DIGEST];
  unsigned char *data;
  FILE *response;
  xtsc_member *members;
  size_t buffered;
  size_t count;
  size_t offsets[];
} xtsc_split;

size_t xtsc_now_us(void) {
  LARGE_INTEGER frequency, counter;
  QueryPerformanceFrequency(&frequency);
  QueryPerformanceCounter(&counter);
  return (size_t)((double)counter.QuadPart * 1000000.0 / (double)frequency.QuadPart);
}

void xtsc_split_timings(size_t start, size_t toolchain_us, size_t preprocessed, size_t decoded,
                        size_t compiled, size_t linked, bool archive) {
  const char *enabled = getenv("XTSC_BUILD_TIMINGS");
  // Clang runs during toolchain hashing. Charge only launch and remaining
  // wait to preprocess so the five durations do not double count the overlap.
  if (enabled && !strcmp(enabled, "1"))
    fprintf(stderr, "xtsc: split us: preprocess=%zu snapshot=%zu toolchain=%zu objects=%zu link=%zu linker=%s\n",
            preprocessed - start - toolchain_us, decoded - preprocessed, toolchain_us,
            compiled - decoded, linked - compiled, archive ? "lld-archive" : "clang");
}

static bool split_offsets(xtsc_split *split, size_t size) {
  static const char prefix[] = "# 1 \"xts-unit-";
  size_t found = 0;
  const unsigned char *end = split->data + size;
  for (const unsigned char *line = split->data; line < end;) {
    const unsigned char *next = memchr(line, '\n', (size_t)(end - line));
    if (!next) next = end;
    size_t length = (size_t)(next - line);
    if (length && line[length - 1] == '\r') --length;
    if (length >= sizeof(prefix) - 1 && !memcmp(line, prefix, sizeof(prefix) - 1)) {
      char expected[64];
      int n = snprintf(expected, sizeof(expected), "%s%zu.c\"", prefix, found + 1);
      if (found >= split->count || n <= 0 || (size_t)n != length || memcmp(line, expected, length)) return false;
      split->offsets[found++] = (size_t)(line - split->data);
    }
    if (next == end) break;
    line = next + 1;
  }
  split->offsets[found] = size;
  return found == split->count && split->offsets[0] != 0;
}

// A single private ar file avoids creating and deleting one temporary COFF
// file per hit. LLD consumes every member in order under --whole-archive, so
// no symbol index is needed. Misses keep their place even when jobs finish
// out of order. Only validated frames are retained, never mutable cache paths.
static bool split_archive(xtsc_split *split) {
  FILE *out = split->response;
  if (fputs("!<arch>\n", out) == EOF) return false;
  for (size_t i = 0; i < split->count; ++i) {
    xtsc_member *member = &split->members[i];
    size_t size = member->length;
    unsigned char *data = member->frame ? member->frame + CACHE_HEADER : cache_read(member->object, &size);
    if (!data) return false;
    char name[17];
    int n = snprintf(name, sizeof(name), "%zu.obj/", i);
    bool ok = n > 0 && (size_t)n < sizeof(name)
        && fprintf(out, "%-16s%-12d%-6d%-6d%-8s%-10zu`\n", name, 0, 0, 0, "644", size) == 60
        && fwrite(data, 1, size, out) == size && (!(size & 1) || fputc('\n', out) != EOF);
    if (!member->frame) free(data);
    if (!ok) return false;
  }
  return true;
}

bool xtsc_split_close(xtsc_split *split, bool ready) {
  bool ok = !ready || !split->members || split_archive(split);
  if (split->response && fclose(split->response)) ok = false;
  if (split->members) {
    for (size_t i = 0; i < split->count; ++i) free(split->members[i].frame);
    free(split->members);
  }
  free(split->data);
  free(split);
  return ok;
}

// Start an independent key for the module objects. The whole-graph emission
// key changes even when a private edit leaves all other units untouched.
bool xtsc_split_begin(xtsc_cache *cache, const char *compiler, bool check_linker) {
  return !cache || (cache_compiler(cache) && cache_toolchain(cache, compiler, check_linker));
}

const char *xtsc_split_link_root(xtsc_cache *cache) {
  return cache ? cache->link_root : NULL;
}

xtsc_split *xtsc_split_open(xtsc_cache *cache, const char *snapshot, const char *response,
                            size_t count, bool release, bool dll) {
  if (!count || count >= (SIZE_MAX - sizeof(xtsc_split)) / sizeof(size_t)) return NULL;
  xtsc_split *split = calloc(1, sizeof(*split) + (count + 1) * sizeof(size_t));
  if (!split) return NULL;
  split->count = count;
  split->cache = cache;
  size_t size = 0;
  split->data = cache_load_snapshot(snapshot, &size, true);
  if (!split->data || !split_offsets(split, size)) goto failed;
  if (cache) {
    xtsc_cache_number(cache, release);
    xtsc_cache_number(cache, dll);
    xtsc_cache_field(cache, split->data, split->offsets[0]);
    if (!cache_finish(cache, split->common)) goto failed;
    if (cache->link_root) {
      split->members = calloc(count, sizeof(*split->members));
      if (!split->members) goto failed;
    }
  }
  // Keep the final Clang command below CreateProcessW's command-line limit.
  int fd = xtsc_create_file(response, 0);
  if (fd < 0) goto failed;
  split->response = _fdopen(fd, "wb");
  if (!split->response) { _close(fd); goto failed; }
  return split;
failed:
  xtsc_split_close(split, false);
  return NULL;
}

static bool split_select(xtsc_split *split, size_t index) {
  xtsc_cache *cache = split->cache;
  if (!cache || !cache_start(cache)) return false;
  cache_bytes(cache, split->common, CACHE_DIGEST);
  xtsc_cache_number(cache, index);
  xtsc_cache_field(cache, split->data + split->offsets[index], split->offsets[index + 1] - split->offsets[index]);
  return cache_select(cache, 'm');
}

// 2 retains a validated object in memory, 1 restores it on disk,
// 0 stages compiler input, -1 reports an I/O error.
int xtsc_split_prepare(xtsc_split *split, size_t index, const char *source, const char *object) {
  if (index >= split->count) return -1;
  bool selected = split_select(split, index);
  if (split->members) {
    xtsc_member *member = &split->members[index];
    member->object = object; // Owned by the driver until after split_close.
    size_t lengths[2];
    unsigned char *frame = selected ? cache_frame(split->cache, lengths) : NULL;
    if (frame && !lengths[1]) {
      if (lengths[0] <= CACHE_LIMIT - split->buffered) {
        member->frame = frame;
        member->length = lengths[0];
        split->buffered += lengths[0];
        return 2;
      }
      bool staged = cache_stage(object, frame + CACHE_HEADER, lengths[0]);
      free(frame);
      if (staged) return 1;
    } else free(frame);
  } else {
    // LLVM-MinGW's response-file parser treats a backslash as an escape.
    fputc('"', split->response);
    for (const unsigned char *p = (const unsigned char *)object; *p; ++p)
      fputc(*p == '\\' ? '/' : *p, split->response);
    if (fputs("\"\n", split->response) == EOF || ferror(split->response)) return -1;
    if (selected && xtsc_cache_restore(split->cache, object, NULL)) return 1;
  }
  int fd = xtsc_create_file(source, 0);
  if (fd < 0) return -1;
  size_t prefix = split->offsets[0], start = split->offsets[index], length = split->offsets[index + 1] - start;
  bool ok = _write(fd, split->data, (unsigned)prefix) == (int)prefix &&
            _write(fd, split->data + start, (unsigned)length) == (int)length;
  return _close(fd) == 0 && ok ? 0 : -1;
}

void xtsc_split_store(xtsc_split *split, size_t index, const char *object) {
  if (index < split->count && split_select(split, index)) xtsc_cache_store(split->cache, object, NULL);
}
