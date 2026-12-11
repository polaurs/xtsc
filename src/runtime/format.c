enum { XTS_TEXT_CAPACITY = 32 };

static xts_string xts_bool_text(bool value) {
  static const uint16_t yes[] = {'t', 'r', 'u', 'e'};
  static const uint16_t no[] = {'f', 'a', 'l', 's', 'e'};
  return value ? (xts_string){yes, 4} : (xts_string){no, 5};
}

/* Immutable views cover common one- and two-digit values. Larger values
 * are written in two-digit chunks, preserving the complete decimal text. */
#define XTS_DIGITS_OF(tens) \
  {tens, '0'}, {tens, '1'}, {tens, '2'}, {tens, '3'}, {tens, '4'}, \
  {tens, '5'}, {tens, '6'}, {tens, '7'}, {tens, '8'}, {tens, '9'}

static const uint16_t xts_decimal_pairs[100][2] = {
  XTS_DIGITS_OF('0'), XTS_DIGITS_OF('1'), XTS_DIGITS_OF('2'), XTS_DIGITS_OF('3'),
  XTS_DIGITS_OF('4'), XTS_DIGITS_OF('5'), XTS_DIGITS_OF('6'), XTS_DIGITS_OF('7'),
  XTS_DIGITS_OF('8'), XTS_DIGITS_OF('9')
};
#undef XTS_DIGITS_OF

static xts_string xts_integer_text(uintmax_t magnitude, bool negative, uint16_t *buffer) {
  if (!negative && magnitude < 100) {
    const size_t single = magnitude < 10;
    return (xts_string){.data = xts_decimal_pairs[magnitude] + single, .len = 2 - single};
  }
  uint16_t *end = buffer + XTS_TEXT_CAPACITY;
  uint16_t *start = end;
  while (magnitude >= 100) {
    start -= 2;
    memcpy(start, xts_decimal_pairs[magnitude % 100], sizeof(xts_decimal_pairs[0]));
    magnitude /= 100;
  }
  if (magnitude < 10) {
    *--start = (uint16_t)('0' + magnitude);
  } else {
    start -= 2;
    memcpy(start, xts_decimal_pairs[magnitude], sizeof(xts_decimal_pairs[0]));
  }
  if (negative) *--start = '-';
  return (xts_string){.data = start, .len = (size_t)(end - start)};
}

static xts_string xts_i32_text(int32_t value, uint16_t *buffer) {
  uintmax_t magnitude = value < 0 ? (uintmax_t)(-(int64_t)value) : (uintmax_t)value;
  return xts_integer_text(magnitude, value < 0, buffer);
}

static xts_string xts_ascii_text(const char *source, uint16_t *buffer) {
  size_t length = 0;
  while (source[length] != '\0') {
    buffer[length] = (uint16_t)(unsigned char)source[length];
    ++length;
  }
  return (xts_string){.data = buffer, .len = length};
}

// Try decimal candidates in increasing precision. The round-trip interval of a
// power of two can be asymmetric, so also test the adjacent significands.
static xts_string xts_number_text(double value, uint16_t *buffer, const char *file, int line) {
  if (isnan(value)) return xts_ascii_text("NaN", buffer);
  if (isinf(value)) return xts_ascii_text(signbit(value) ? "-Infinity" : "Infinity", buffer);
  if (value == 0) return xts_ascii_text("0", buffer);
  bool negative = signbit(value);
  double magnitude = fabs(value);
  if (magnitude <= 9007199254740992.0 && magnitude == trunc(magnitude))
    return xts_integer_text((uintmax_t)magnitude, negative, buffer);

  char formatted[64];
  uint64_t significand = 0;
  int power = 0;
  for (int precision = 1; precision <= 17; ++precision) {
    int width = snprintf(formatted, sizeof(formatted), "%.*e", precision - 1, magnitude);
    if (width < 0 || (size_t)width >= sizeof(formatted)) xts_trap("number formatting failed", file, line);
    const char *exponent = strrchr(formatted, 'e');
    if (exponent == NULL) xts_trap("number formatting failed", file, line);
    // The decimal separator may depend on the host C locale.
    significand = 0;
    for (const char *cur = formatted; cur < exponent; ++cur) {
      if (*cur >= '0' && *cur <= '9') significand = significand * 10 + (unsigned)(*cur - '0');
    }
    power = atoi(exponent + 1) - (precision - 1);
    if (strtod(formatted, NULL) == magnitude) break;
    snprintf(formatted, sizeof(formatted), "%" PRIu64 "e%d", significand - 1, power);
    if (strtod(formatted, NULL) == magnitude) { --significand; break; }
    snprintf(formatted, sizeof(formatted), "%" PRIu64 "e%d", significand + 1, power);
    if (strtod(formatted, NULL) == magnitude) { ++significand; break; }
  }

  while (significand != 0 && significand % 10 == 0) {
    significand /= 10;
    ++power;
  }
  uint16_t digits_buffer[XTS_TEXT_CAPACITY];
  xts_string digits = xts_integer_text(significand, false, digits_buffer);
  int point = (int)digits.len + power;
  int exponent = point - 1;
  uint16_t *out = buffer;
  if (negative) *out++ = '-';
  if (exponent >= -6 && exponent < 21) {
    if (point <= 0) {
      *out++ = '0';
      *out++ = '.';
      for (int index = 0; index < -point; ++index) *out++ = '0';
    }
    for (int index = 0; index < (int)digits.len; ++index) {
      if (point > 0 && index == point) *out++ = '.';
      *out++ = digits.data[index];
    }
    for (int index = (int)digits.len; index < point; ++index) *out++ = '0';
  } else {
    *out++ = digits.data[0];
    if (digits.len > 1) {
      *out++ = '.';
      for (size_t index = 1; index < digits.len; ++index) *out++ = digits.data[index];
    }
    *out++ = 'e';
    *out++ = exponent < 0 ? '-' : '+';
    xts_string exponent_text = xts_integer_text((unsigned)abs(exponent), false, digits_buffer);
    memcpy(out, exponent_text.data, exponent_text.len * sizeof(uint16_t));
    out += exponent_text.len;
  }
  return (xts_string){.data = buffer, .len = (size_t)(out - buffer)};
}
