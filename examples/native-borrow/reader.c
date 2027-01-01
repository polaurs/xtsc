#include <stddef.h>
#include <stdint.h>

typedef struct { const uint16_t *data; size_t len; } Text;

size_t read_len(Text text) {
  return text.len;
}
