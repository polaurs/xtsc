#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>

typedef struct { int32_t kind, view, first, second; } Wire;
_Static_assert(sizeof(Wire) == 16 && offsetof(Wire, second) == 12, "Wire ABI");

bool poll_sample(int32_t index, Wire *out) {
    static const Wire rows[] = {
        {1, 4, 4, 10000}, {2, 4, 0, 2}, {3, 4, 37, 0}, {99, 4, -1, -1}
    };
    if (!out || index < 0 || index >= 4) return false;
    *out = rows[index];
    return true;
}
