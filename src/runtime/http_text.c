// Included only by generated C that uses the HTTP server.
static _Thread_local uint8_t xts_http_text_buffer[16384];

__attribute__((visibility("hidden"))) uint8_t *xts_http_text_storage(void) {
  return xts_http_text_buffer;
}

static uint32_t xts_http_codepoint(xts_string text, size_t *index) {
  uint32_t code = text.data[(*index)++];
  if (code >= 0xd800 && code <= 0xdfff) {
    if (code <= 0xdbff && *index < text.len) {
      const uint32_t low = text.data[*index];
      if (low >= 0xdc00 && low <= 0xdfff) {
        ++*index;
        return 0x10000 + ((code - 0xd800) << 10) + (low - 0xdc00);
      }
    }
    return 0xfffd;
  }
  return code;
}

static size_t xts_http_utf8_width(uint32_t code) {
  if (code < 0x80) return 1;
  if (code < 0x800) return 2;
  return code < 0x10000 ? 3 : 4;
}

__attribute__((visibility("hidden"))) bool xts_http_text(xts_string text, uint8_t *output,
                                                       size_t capacity, size_t *length) {
  size_t bytes = 0;
  for (size_t index = 0; index < text.len;) {
    const size_t width = xts_http_utf8_width(xts_http_codepoint(text, &index));
    if (width > capacity - bytes) return false;
    bytes += width;
  }
  size_t position = capacity - bytes;
  for (size_t index = 0; index < text.len;) {
    uint32_t code = xts_http_codepoint(text, &index);
    const size_t width = xts_http_utf8_width(code);
    if (width == 1) {
      output[position++] = (uint8_t)code;
      continue;
    }
    for (size_t end = position + width - 1; end > position; --end) {
      output[end] = (uint8_t)(0x80 | (code & 0x3f));
      code >>= 6;
    }
    output[position] = (uint8_t)((0xf0 << (4 - width)) | code);
    position += width;
  }
  *length = bytes;
  return true;
}
