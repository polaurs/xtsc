/* The result belongs to the active XTS string scope. Only larger outputs
 * need a growable scratch buffer while their final length is unknown. */
typedef struct {
  const char *file;
  size_t line;
  uint16_t *data;
  size_t length;
  size_t capacity;
  uint16_t local[128];
} xts_json_writer;

static void xts_json_begin(xts_json_writer *w, const char *file, size_t line) {
  w->file = file;
  w->line = line;
  w->data = w->local;
  w->length = 0;
  w->capacity = sizeof(w->local) / sizeof(w->local[0]);
}

static uint16_t *xts_json_reserve(xts_json_writer *w, size_t count) {
  const size_t limit = SIZE_MAX / sizeof(uint16_t);
  if (count > limit - w->length) xts_trap("JSON output too large", w->file, w->line);
  size_t needed = w->length + count;
  if (needed > w->capacity) {
    size_t grown = w->capacity <= limit / 2 ? w->capacity * 2 : limit;
    size_t capacity = grown < needed ? needed : grown;
    bool was_local = w->data == w->local;
    uint16_t *next = realloc(was_local ? NULL : w->data, capacity * sizeof(uint16_t));
    if (next == NULL) xts_trap("JSON allocation failed", w->file, w->line);
    if (was_local) memcpy(next, w->local, w->length * sizeof(uint16_t));
    w->data = next;
    w->capacity = capacity;
  }
  uint16_t *out = w->data + w->length;
  w->length = needed;
  return out;
}

static void xts_json_ascii(xts_json_writer *w, const char *text) {
  size_t length = strlen(text);
  uint16_t *out = xts_json_reserve(w, length);
  for (size_t i = 0; i < length; i++) out[i] = (unsigned char)text[i];
}

static void xts_json_units(xts_json_writer *w, const uint16_t *data, size_t length) {
  if (length) memcpy(xts_json_reserve(w, length), data, length * sizeof(uint16_t));
}

static void xts_json_write_string(xts_json_writer *w, xts_string value) {
  *xts_json_reserve(w, 1) = '"';
  size_t start = 0;
  for (size_t i = 0; i < value.len; ++i) {
    uint16_t unit = value.data[i];
    if (unit >= 0xd800 && unit <= 0xdbff && i + 1 < value.len
        && value.data[i + 1] >= 0xdc00 && value.data[i + 1] <= 0xdfff) { ++i; continue; }
    if (unit >= 0x20 && unit != '"' && unit != '\\' && (unit < 0xd800 || unit > 0xdfff)) continue;
    xts_json_units(w, value.data + start, i - start);
    start = i + 1;
    char escaped = 0;
    switch (unit) {
      case '"': case '\\': escaped = (char)unit; break;
      case '\b': escaped = 'b'; break;
      case '\f': escaped = 'f'; break;
      case '\n': escaped = 'n'; break;
      case '\r': escaped = 'r'; break;
      case '\t': escaped = 't'; break;
    }
    if (escaped) {
      uint16_t *out = xts_json_reserve(w, 2);
      out[0] = '\\';
      out[1] = (uint16_t)escaped;
    } else {
      static const char hex[] = "0123456789abcdef";
      uint16_t *out = xts_json_reserve(w, 6);
      out[0] = '\\';
      out[1] = 'u';
      for (int digit = 0; digit < 4; digit++) out[2 + digit] = hex[(unit >> (12 - 4 * digit)) & 15];
    }
  }
  if (value.len > start) xts_json_units(w, value.data + start, value.len - start);
  *xts_json_reserve(w, 1) = '"';
}

static void xts_json_write_boolean(xts_json_writer *w, bool value) {
  xts_json_ascii(w, value ? "true" : "false");
}

static void xts_json_write_unsigned(xts_json_writer *w, uintmax_t value) {
  uint16_t buffer[XTS_TEXT_CAPACITY];
  xts_string text = xts_integer_text(value, false, buffer);
  xts_json_units(w, text.data, text.len);
}

static void xts_json_write_i32(xts_json_writer *w, int32_t value) {
  uint16_t buffer[XTS_TEXT_CAPACITY];
  xts_string text = xts_i32_text(value, buffer);
  xts_json_units(w, text.data, text.len);
}

static void xts_json_write_number(xts_json_writer *w, double value) {
  if (!isfinite(value)) { xts_json_ascii(w, "null"); return; }
  uint16_t buffer[XTS_TEXT_CAPACITY];
  xts_string text = xts_number_text(value, buffer, w->file, w->line);
  xts_json_units(w, text.data, text.len);
}

static xts_string xts_json_finish(xts_json_writer *w) {
  xts_string result = xts_own_string((xts_string){w->data, w->length}, w->file, w->line);
  if (w->data != w->local) free(w->data);
  return result;
}
