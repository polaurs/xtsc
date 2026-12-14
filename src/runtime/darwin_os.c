// Convert host byte strings into owned XTS strings. No pointers into argv,
// environ or getcwd escape to the caller.
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "text_utf8.h"

static bool xts_context_decode(const char *bytes, xts_string *out) {
  size_t length = strlen(bytes);
  bool valid;
  xts_text_decode_utf8_range((const uint8_t *)bytes, length, 0, length, out, &valid);
  return valid;
}

void xts_darwin_context_arg(const uint8_t *data, xts_string *out) {
  if (!xts_context_decode((const char *)data, out))
    xts_trap("invalid UTF-8 argument", "os.arg", 0);
}

bool xts_darwin_context_env(xts_string name, xts_string *out) {
  if (!name.len || name.len > 32767) return false;
  for (size_t i = 0; i < name.len; i++) {
    if (!name.data[i] || name.data[i] == '=') return false;
  }
  size_t length;
  if (!xts_text_encode_utf8(name, NULL, SIZE_MAX, &length)) return false;
  char *key = malloc(length + 1);
  if (!key) xts_trap("cannot allocate environment name", "os.env", 0);
  xts_text_encode_utf8(name, (uint8_t *)key, length, &length);
  key[length] = 0;
  const char *value = getenv(key);
  free(key);
  return value && xts_context_decode(value, out);
}

void xts_darwin_context_cwd(xts_string *out) {
  char *cwd = getcwd(NULL, 0);
  bool valid = cwd && xts_context_decode(cwd, out);
  free(cwd);
  if (!valid) xts_trap("cannot read working directory as UTF-8", "os.cwd", 0);
}
