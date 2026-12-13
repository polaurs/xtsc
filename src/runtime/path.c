/* Included by the native emitter. Paths use the same UTF-16 units as strings.
 * No host calls, filesystem access, fixed-size buffers or implicit cwd. */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#ifdef _WIN32
enum { xts_path_separator = '\\' };
#else
enum { xts_path_separator = '/' };
#endif

static bool xts_path_sep(uint16_t c) {
  return c == '/' || c == xts_path_separator;
}

static bool xts_path_drive(xts_string input) {
#ifdef _WIN32
  if (input.len >= 2 && input.data[1] == ':') {
    uint16_t c = input.data[0];
    return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z');
  }
#else
  (void)input;
#endif
  return false;
}

static bool xts_path_is_absolute(xts_string input) {
  size_t offset = xts_path_drive(input) ? 2 : 0;
  return offset < input.len && xts_path_sep(input.data[offset]);
}

#ifdef XTS_STRING_SCOPE
static xts_string xts_path_dot(void) {
  static const uint16_t dot = '.';
  return (xts_string){&dot, 1};
}

// Root includes at most one following separator. For UNC paths, keep both
// the server and share outside the range that ".." can consume.
static size_t xts_path_root(xts_string input, bool allow_unc) {
  if (!xts_path_is_absolute(input)) return xts_path_drive(input) ? 2 : 0;
#ifdef _WIN32
  if (xts_path_drive(input)) return 3;
  const uint16_t *s = input.data;
  if (allow_unc && input.len >= 5 && xts_path_sep(s[1]) && !xts_path_sep(s[2])) {
    size_t pos = 2;
    // Extended UNC paths have a question mark and UNC before the two names.
    if (input.len > 8 && s[2] == '?' && xts_path_sep(s[3]) &&
        (s[4] == 'U' || s[4] == 'u') && (s[5] == 'N' || s[5] == 'n') &&
        (s[6] == 'C' || s[6] == 'c') && xts_path_sep(s[7])) pos = 8;
    for (int i = 0; i < 2; i++) {
      while (pos < input.len && xts_path_sep(s[pos])) pos++;
      if (pos == input.len) return 1;
      while (pos < input.len && !xts_path_sep(s[pos])) pos++;
    }
    return pos + (pos < input.len);
  }
#else
  (void)allow_unc;
#endif
  return 1;
}

// Reduce in place. The emitted components act as a stack. Each ordinary
// component can be removed only once, so even a long run of ".." is linear.
static xts_string xts_path_reduce(uint16_t *data, size_t len, bool allow_unc) {
  xts_string input = {data, len};
  const bool trailing = xts_path_sep(data[len - 1]);
  const bool absolute = xts_path_is_absolute(input);
  const size_t root = xts_path_root(input, allow_unc);
  size_t written = 0;
  for (size_t i = 0; i < root; i++) {
    if (xts_path_sep(data[i])) {
      if (i > 1 && data[written - 1] == xts_path_separator) continue;
      data[written++] = xts_path_separator;
    } else {
      data[written++] = data[i];
    }
  }
  // An ordinary UNC share is a directory root. A device such as \\.\COM1
  // has no implicit trailing separator.
  bool device = written >= 4 && data[1] == xts_path_separator &&
                (data[2] == '.' || data[2] == '?') && data[3] == xts_path_separator;
  if (absolute && !device && data[written - 1] != xts_path_separator) data[written++] = xts_path_separator;
  const size_t floor = written;
  size_t pos = root;
  while (pos < len) {
    while (pos < len && xts_path_sep(data[pos])) pos++;
    const size_t start = pos;
    while (pos < len && !xts_path_sep(data[pos])) pos++;
    const size_t n = pos - start;
    if (!n || (n == 1 && data[start] == '.')) continue;
    if (n == 2 && data[start] == '.' && data[start + 1] == '.') {
      if (written > floor) {
        size_t prev = written;
        while (prev > floor && data[prev - 1] != xts_path_separator) prev--;
        if (written - prev != 2 || data[prev] != '.' || data[prev + 1] != '.') {
          written = prev > floor ? prev - 1 : floor;
          continue;
        }
      }
      if (absolute) continue;
    }
    if (written > floor) data[written++] = xts_path_separator;
    memmove(data + written, data + start, n * sizeof(*data));
    written += n;
  }
  if (written == floor && !absolute) data[written++] = '.';
  if (trailing && data[written - 1] != xts_path_separator) data[written++] = xts_path_separator;
#ifdef _WIN32
  // Removing a component must not turn a relative path into a drive path.
  if (root == 0 && xts_path_drive((xts_string){data, written})) {
    memmove(data + 2, data, written * sizeof(*data));
    data[0] = '.';
    data[1] = xts_path_separator;
    written += 2;
  }
#endif
  return (xts_string){data, written};
}

static void xts_path_join(xts_string left, xts_string middle, xts_string right, xts_string *out) {
  const xts_string parts[] = {left, middle, right};
  size_t length = 0;
  for (size_t i = 0; i < 3; i++) {
    if (!parts[i].len) continue;
    // Allow a separator between parts and up to two inserted units after reduction.
    if (length > SIZE_MAX - 3 || parts[i].len > SIZE_MAX - 3 - length)
      xts_trap("string length overflow", "path.join", 0);
    length += parts[i].len + (length != 0);
  }
  if (!length) {
    *out = xts_path_dot();
    return;
  }
  uint16_t *data = xts_alloc_string(length + 2, "path.join", 0);
  size_t pos = 0;
  bool allow_unc = false;
  for (size_t i = 0; i < 3; i++) {
    if (!parts[i].len) continue;
    // Joining a single root separator with two names must not create UNC.
    if (!pos) allow_unc = parts[i].len > 2;
    else data[pos++] = xts_path_separator;
    memcpy(data + pos, parts[i].data, parts[i].len * sizeof(*data));
    pos += parts[i].len;
  }
  *out = xts_path_reduce(data, length, allow_unc);
}

static void xts_path_normalize(xts_string input, xts_string *out) {
  xts_path_join(input, (xts_string){0}, (xts_string){0}, out);
}

// Return the final component without trailing separators or a drive prefix.
static xts_string xts_path_tail(xts_string input) {
  size_t start = xts_path_drive(input) ? 2 : 0;
  size_t end = input.len;
  while (end > start && xts_path_sep(input.data[end - 1])) end--;
  if (end == start) return (xts_string){0};
  size_t pos = end;
  while (pos > start && !xts_path_sep(input.data[pos - 1])) pos--;
  return (xts_string){input.data + pos, end - pos};
}

static void xts_path_dirname(xts_string input, xts_string *out) {
  size_t root = xts_path_root(input, true);
  size_t pos = input.len;
  while (pos > root && xts_path_sep(input.data[pos - 1])) pos--;
  while (pos > root && !xts_path_sep(input.data[pos - 1])) pos--;
#ifndef _WIN32
  // Preserve a double slash before a single basename.
  if (pos == 2 && root == 1) root = 2;
#endif
  if (pos > root) pos--;
  *out = pos ? xts_own_string((xts_string){input.data, pos}, "path.dirname", 0) : xts_path_dot();
}

static void xts_path_basename(xts_string input, xts_string *out) {
  *out = xts_own_string(xts_path_tail(input), "path.basename", 0);
}

static void xts_path_extname(xts_string input, xts_string *out) {
  xts_string tail = xts_path_tail(input);
  *out = (xts_string){0};
  if (tail.len == 2 && tail.data[0] == '.' && tail.data[1] == '.') return;
  for (size_t i = tail.len; i > 1; i--) {
    if (tail.data[i - 1] != '.') continue;
    *out = xts_own_string((xts_string){tail.data + i - 1, tail.len - i + 1}, "path.extname", 0);
    return;
  }
}
#endif
