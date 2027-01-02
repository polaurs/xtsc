#include <stddef.h>
#include <stdint.h>

typedef struct { const uint16_t *data; size_t len; } xts_string;

// The single-threaded host reuses the same storage on every call.
xts_string sample_caption(int32_t index) {
    static uint16_t text[] = {'T', 'a', 'b', ' ', '0'};
    text[4] = (uint16_t)('0' + index);
    return (xts_string){text, sizeof(text) / sizeof(*text)};
}
