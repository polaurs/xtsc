/* Included by the native emitter after strings.c. Input positions and string
 * lengths count UTF-16 code units. Scanning validates the entire document,
 * including skipped members, before allocating a selected result. */
#include <locale.h>
#ifdef __APPLE__
#include <xlocale.h>
#endif

enum xts_json_tag {
  XTS_JSON_ERROR, XTS_JSON_MISSING, XTS_JSON_NULL, XTS_JSON_FALSE,
  XTS_JSON_TRUE, XTS_JSON_NUMBER, XTS_JSON_STRING, XTS_JSON_ARRAY, XTS_JSON_OBJECT
};
enum xts_json_mode { XTS_JSON_PARSE, XTS_JSON_GET, XTS_JSON_AT, XTS_JSON_KEY_AT };
enum { XTS_JSON_MAX_DEPTH = 256 };

typedef struct {
  enum xts_json_tag tag;
  size_t start, end, length;
} xts_json_token;

typedef struct {
  xts_string text, key;
  size_t pos, index;
  enum xts_json_mode mode;
  xts_json_token selected;
} xts_json_cursor;

static uint16_t xts_json_peek(const xts_json_cursor *c) {
  return c->pos < c->text.len ? c->text.data[c->pos] : 0;
}

static bool xts_json_take(xts_json_cursor *c, uint16_t ch) {
  if (c->pos == c->text.len || c->text.data[c->pos] != ch) return false;
  ++c->pos;
  return true;
}

static void xts_json_space(xts_json_cursor *c) {
  uint16_t ch;
  while ((ch = xts_json_peek(c)) == ' ' || ch == '\t' || ch == '\r' || ch == '\n') ++c->pos;
}

static bool xts_json_escape(xts_json_cursor *c, uint16_t *out) {
  uint16_t esc = xts_json_peek(c);
  switch (esc) {
    case '"': case '\\': case '/': *out = esc; break;
    case 'b': *out = '\b'; break;
    case 'f': *out = '\f'; break;
    case 'n': *out = '\n'; break;
    case 'r': *out = '\r'; break;
    case 't': *out = '\t'; break;
    case 'u': {
      ++c->pos;
      unsigned unit = 0;
      for (unsigned i = 0; i < 4; ++i) {
        uint16_t ch = xts_json_peek(c);
        unsigned nibble;
        if (ch >= '0' && ch <= '9') nibble = ch - '0';
        else if (ch >= 'A' && ch <= 'F') nibble = ch - 'A' + 10;
        else if (ch >= 'a' && ch <= 'f') nibble = ch - 'a' + 10;
        else return false;
        unit = (unit << 4) | nibble;
        ++c->pos;
      }
      *out = (uint16_t)unit;
      return true;
    }
    default: return false;
  }
  ++c->pos;
  return true;
}

static bool xts_json_scan_string(xts_json_cursor *c, xts_json_token *token,
                                 bool *key_matches, uint16_t *decoded) {
  size_t start = c->pos;
  if (!xts_json_take(c, '"')) return false;
  size_t length = 0;
  bool equal = true;
  while (!xts_json_take(c, '"')) {
    uint16_t unit = xts_json_peek(c);
    if (unit < 0x20) return false;
    ++c->pos;
    if (unit == '\\' && !xts_json_escape(c, &unit)) return false;
    if (decoded) decoded[length] = unit;
    if (key_matches && (length >= c->key.len || unit != c->key.data[length])) equal = false;
    ++length;
  }
  if (key_matches) *key_matches = equal && length == c->key.len;
  *token = (xts_json_token){XTS_JSON_STRING, start, c->pos, length};
  return true;
}

static bool xts_json_digit(uint16_t ch) { return ch >= '0' && ch <= '9'; }

static bool xts_json_digits(xts_json_cursor *c) {
  size_t start = c->pos;
  while (xts_json_digit(xts_json_peek(c))) ++c->pos;
  return c->pos != start;
}

static bool xts_json_scan_number(xts_json_cursor *c) {
  xts_json_take(c, '-');
  if (!xts_json_take(c, '0') && !xts_json_digits(c)) return false;
  if (xts_json_take(c, '.') && !xts_json_digits(c)) return false;
  if (xts_json_take(c, 'e') || xts_json_take(c, 'E')) {
    if (!xts_json_take(c, '+')) xts_json_take(c, '-');
    if (!xts_json_digits(c)) return false;
  }
  return true;
}

static bool xts_json_literal(xts_json_cursor *c, const char *rest) {
  while (*rest) if (!xts_json_take(c, (uint16_t)*rest++)) return false;
  return true;
}

static bool xts_json_scan(xts_json_cursor *c, unsigned depth, xts_json_token *token) {
  xts_json_space(c);
  size_t start = c->pos;
  uint16_t ch = xts_json_peek(c);
  enum xts_json_tag tag;
  size_t length = 0;
  if (ch == '[' || ch == '{') {
    if (depth == XTS_JSON_MAX_DEPTH) return false;
    bool object = ch == '{';
    uint16_t close = object ? '}' : ']';
    tag = object ? XTS_JSON_OBJECT : XTS_JSON_ARRAY;
    ++c->pos;
    xts_json_space(c);
    if (!xts_json_take(c, close)) {
      for (;;) {
        xts_json_token key, child;
        bool selects_key = depth == 0 && c->mode == XTS_JSON_GET;
        bool matches = false;
        if (object) {
          if (!xts_json_scan_string(c, &key, selects_key ? &matches : NULL, NULL)) return false;
          xts_json_space(c);
          if (!xts_json_take(c, ':')) return false;
        }
        if (!xts_json_scan(c, depth + 1, &child)) return false;
        if (depth == 0) {
          if (matches || (!object && c->mode == XTS_JSON_AT && length == c->index))
            c->selected = child;
          else if (object && c->mode == XTS_JSON_KEY_AT && length == c->index)
            c->selected = key;
        }
        ++length;
        xts_json_space(c);
        if (xts_json_take(c, close)) break;
        if (!xts_json_take(c, ',')) return false;
        xts_json_space(c);
      }
    }
  } else if (ch == '"') {
    return xts_json_scan_string(c, token, NULL, NULL);
  } else if (ch == 'n') {
    if (!xts_json_literal(c, "null")) return false;
    tag = XTS_JSON_NULL;
  } else if (ch == 't') {
    if (!xts_json_literal(c, "true")) return false;
    tag = XTS_JSON_TRUE;
  } else if (ch == 'f') {
    if (!xts_json_literal(c, "false")) return false;
    tag = XTS_JSON_FALSE;
  } else {
    if (!xts_json_scan_number(c)) return false;
    tag = XTS_JSON_NUMBER;
  }
  *token = (xts_json_token){tag, start, c->pos, length};
  return true;
}

static bool xts_json_document(xts_json_cursor *c, xts_json_token *root) {
  if (!xts_json_scan(c, 0, root)) return false;
  xts_json_space(c);
  return c->pos == c->text.len;
}

static double xts_json_double(xts_string input, xts_json_token token) {
  size_t length = token.end - token.start;
  char local[96];
  if (length == SIZE_MAX) xts_trap("JSON number too large", "json.parse", 0);
  char *text = length < sizeof(local) ? local : malloc(length + 1);
  if (!text) xts_trap("JSON number allocation failed", "json.parse", 0);
  for (size_t i = 0; i < length; ++i) text[i] = (char)input.data[token.start + i];
  text[length] = '\0';
#ifdef _WIN32
  _locale_t locale = _create_locale(LC_NUMERIC, "C");
  if (!locale) xts_trap("JSON numeric locale unavailable", "json.parse", 0);
  double value = _strtod_l(text, NULL, locale);
  _free_locale(locale);
#else
  locale_t locale = newlocale(LC_NUMERIC_MASK, "C", (locale_t)0);
  if (!locale) xts_trap("JSON numeric locale unavailable", "json.parse", 0);
  double value = strtod_l(text, NULL, locale);
  freelocale(locale);
#endif
  if (text != local) free(text);
  return value;
}

static uint32_t xts_json_read(uint32_t mode, xts_string text, xts_string key,
                              size_t index, size_t *position, double *numeric, xts_string *payload) {
  xts_json_cursor cursor = {.text = text, .key = key, .mode = (enum xts_json_mode)mode, .index = index,
                            .selected = {.tag = XTS_JSON_MISSING}};
  xts_json_token root;
  if (!xts_json_document(&cursor, &root)) {
    *position = cursor.pos;
    return XTS_JSON_ERROR;
  }
  if ((mode == XTS_JSON_AT && root.tag != XTS_JSON_ARRAY) ||
      ((mode == XTS_JSON_GET || mode == XTS_JSON_KEY_AT) && root.tag != XTS_JSON_OBJECT)) {
    *position = root.start;
    return XTS_JSON_ERROR;
  }
  xts_json_token token = mode == XTS_JSON_PARSE ? root : cursor.selected;
  *position = token.length;
  if (token.tag == XTS_JSON_NUMBER) {
    *numeric = xts_json_double(text, token);
  } else if (token.tag == XTS_JSON_STRING) {
    uint16_t *units = token.length ? xts_alloc_string(token.length, "json.parse", 0) : NULL;
    cursor.pos = token.start;
    if (!xts_json_scan_string(&cursor, &token, NULL, units)) xts_trap("invalid JSON string", "json.parse", 0);
    *payload = (xts_string){units, token.length};
  } else if (token.tag == XTS_JSON_ARRAY || token.tag == XTS_JSON_OBJECT) {
    xts_string raw = {text.data + token.start, token.end - token.start};
    *payload = xts_own_string(raw, "json.parse", 0);
  }
  return (uint32_t)token.tag;
}

static size_t xts_json_compact(xts_string text, uint16_t *out) {
  static const char hex[] = "0123456789abcdef";
  bool quoted = false, escaped = false;
  size_t used = 0;
  for (size_t i = 0; i < text.len; ++i) {
    uint16_t ch = text.data[i];
    if (!quoted && (ch == ' ' || ch == '\t' || ch == '\r' || ch == '\n')) continue;
    bool lone_high = ch >= 0xd800 && ch <= 0xdbff &&
      (i + 1 == text.len || text.data[i + 1] < 0xdc00 || text.data[i + 1] > 0xdfff);
    bool lone_low = ch >= 0xdc00 && ch <= 0xdfff &&
      (i == 0 || text.data[i - 1] < 0xd800 || text.data[i - 1] > 0xdbff);
    size_t width = lone_high || lone_low ? 6 : 1;
    if (width > SIZE_MAX - used) xts_trap("JSON output too large", "json.stringify", 0);
    if (out && width == 6) {
      out[used] = '\\';
      out[used + 1] = 'u';
      for (unsigned n = 0; n < 4; ++n)
        out[used + 2 + n] = (uint16_t)hex[(ch >> (12 - n * 4)) & 15];
    } else if (out) out[used] = ch;
    used += width;
    if (escaped) escaped = false;
    else if (quoted && ch == '\\') escaped = true;
    else if (ch == '"') quoted = !quoted;
  }
  return used;
}

// Safe XTS code can construct a tagged Value manually. Validate before
// emitting it, then strip whitespace outside strings and escape lone UTF-16
// surrogates to keep the serialized text portable over UTF-8 transports.
static xts_string xts_json_container(xts_string raw, bool array) {
  xts_json_cursor cursor = {.text = raw};
  xts_json_token root;
  if (!xts_json_document(&cursor, &root) || root.tag != (array ? XTS_JSON_ARRAY : XTS_JSON_OBJECT))
    xts_trap("invalid JSON container", "json.stringify", 0);
  xts_string span = {raw.data + root.start, root.end - root.start};
  size_t compact_len = xts_json_compact(span, NULL);
  uint16_t *out = xts_alloc_string(compact_len, "json.stringify", 0);
  xts_json_compact(span, out);
  return (xts_string){out, compact_len};
}
