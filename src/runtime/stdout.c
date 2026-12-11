static size_t xts_encode_utf8(uint32_t codepoint, unsigned char *bytes) {
  if (codepoint <= 0x7f) {
    bytes[0] = (unsigned char)codepoint;
    return 1;
  }
  if (codepoint <= 0x7ff) {
    bytes[0] = (unsigned char)(0xc0 | (codepoint >> 6));
    bytes[1] = (unsigned char)(0x80 | (codepoint & 0x3f));
    return 2;
  }
  if (codepoint <= 0xffff) {
    bytes[0] = (unsigned char)(0xe0 | (codepoint >> 12));
    bytes[1] = (unsigned char)(0x80 | ((codepoint >> 6) & 0x3f));
    bytes[2] = (unsigned char)(0x80 | (codepoint & 0x3f));
    return 3;
  }
  bytes[0] = (unsigned char)(0xf0 | (codepoint >> 18));
  bytes[1] = (unsigned char)(0x80 | ((codepoint >> 12) & 0x3f));
  bytes[2] = (unsigned char)(0x80 | ((codepoint >> 6) & 0x3f));
  bytes[3] = (unsigned char)(0x80 | (codepoint & 0x3f));
  return 4;
}

static void xts_write_stdout(xts_string value, bool newline) {
  unsigned char bytes[256];
  size_t used = 0;
  for (size_t index = 0; index < value.len; ++index) {
    uint32_t codepoint = value.data[index];
    if (codepoint >= 0xd800 && codepoint <= 0xdfff) {
      if (codepoint <= 0xdbff && index + 1 < value.len) {
        uint32_t low = value.data[index + 1];
        if (low >= 0xdc00 && low <= 0xdfff) {
          codepoint = 0x10000 + ((codepoint - 0xd800) << 10) + (low - 0xdc00);
          ++index;
        }
      }
      if (codepoint <= 0xdfff) codepoint = 0xfffd;
    }
    if (sizeof(bytes) - used < 4) {
      fwrite(bytes, 1, used, stdout);
      used = 0;
    }
    used += xts_encode_utf8(codepoint, bytes + used);
  }
  if (newline) {
    if (used == sizeof(bytes)) {
      fwrite(bytes, 1, used, stdout);
      used = 0;
    }
    bytes[used++] = '\n';
  }
  if (used != 0) fwrite(bytes, 1, used, stdout);
}
