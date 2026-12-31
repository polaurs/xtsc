/* Only included in the separate byte-count and failure-injection builds. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

static struct { void *address; size_t bytes; } slots[4];
static size_t watching, live, peak, count;

void benchBegin(void) {
    assert(!watching && !count);
    watching = 1;
}

void *benchCalloc(size_t n, size_t width) {
    assert(width != 0 && n <= SIZE_MAX / width);
#ifdef FAIL_INDEX
    if (watching) {
        count++;
        assert(count == 1 && n * width == 276); /* U=65: 2 words + 65 values */
        return NULL;
    }
#endif
    void *p = calloc(n, width);
    if (!watching) return p;
    assert(p);
    for (size_t i = 0; i < sizeof(slots) / sizeof(*slots); i++) {
        if (slots[i].address) continue;
        slots[i].address = p;
        slots[i].bytes = n * width;
        live += slots[i].bytes;
        if (live > peak) peak = live;
        count++;
        return p;
    }
    abort();
}

void benchFree(void *p) {
    for (size_t i = 0; p && i < sizeof(slots) / sizeof(*slots); i++) {
        if (slots[i].address != p) continue;
        live -= slots[i].bytes;
        slots[i].address = NULL;
        break;
    }
    free(p);
}

void benchEnd(void) {
    assert(watching);
    watching = 0;
    printf("%zu %zu %zu\n", live, peak, count);
}

void benchFinish(void) {
    assert(!watching && live == 0 && count);
}

/* The generated Map runtime calls libc directly. External declarations in
 * the XTS prototype instead bind to benchCalloc/benchFree by symbol name. */
#define calloc(n, w) benchCalloc(n, w)
#define free(p) benchFree(p)
