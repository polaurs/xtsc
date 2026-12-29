/* v105 layout experiment. No public collection ABI or compiler changes.
 * Include actual v104 generated specializations for the hash controls.
 * Compile one implementation per executable so the loops have no dispatch. */
#ifdef __APPLE__
#define _DARWIN_C_SOURCE
#else
#define _POSIX_C_SOURCE 200809L
#endif
#include <assert.h>
#include <inttypes.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define HASH_MAP 1
#define DENSE_MAP 2
#define HASH_SET 3
#define SPARSE_SET 4
#define BIT_SET 5
#define IS_MAP (LAYOUT == HASH_MAP || LAYOUT == DENSE_MAP)
#define IS_HASH (LAYOUT == HASH_SET || LAYOUT == HASH_MAP)
#define MAX_DOMAIN (UINT64_C(1) << 22)

/* Only instrument the memory run. Count requested bytes while both old
 * and new storage are live. Exclude the workload, allocator and stack. */
#ifdef TRACK_BYTES
static struct { void *ptr; size_t bytes; } blocks[8];
static size_t live, peak, cumulative, allocations;

static void *counted_calloc(size_t count, size_t width) {
    assert(width && count <= SIZE_MAX / width);
    void *ptr = calloc(count, width);
    assert(ptr);
    for (size_t i = 0; i < 8; ++i) {
        if (blocks[i].ptr) continue;
        blocks[i].ptr = ptr;
        blocks[i].bytes = count * width;
        live += blocks[i].bytes;
        cumulative += blocks[i].bytes;
        if (live > peak) peak = live;
        ++allocations;
        return ptr;
    }
    abort();
}

static void counted_free(void *ptr) {
    if (!ptr) return;
    for (size_t i = 0; i < 8; ++i) {
        if (blocks[i].ptr != ptr) continue;
        live -= blocks[i].bytes;
        blocks[i].ptr = NULL;
        free(ptr);
        return;
    }
    abort();
}
#define calloc counted_calloc
#define free counted_free
#endif

static inline uint32_t value_of(uint32_t key) {
    return key * UINT32_C(2654435761) + 17;
}

#if IS_HASH
#define main xts_probe_main
#include "probe.c"
#undef main
typedef xts_map Table;
static void init(Table *t, uint64_t domain) {
    (void)domain;
    *t = (Table){0};
}
static void destroy(Table *t) {
    xts_scoped_collection scope = {.table = t};
    xts_release_scoped_collection(&scope);
}
static inline void put(Table *t, uint32_t k, uint32_t v) {
    xts_scoped_collection scope = {.table = t};
#if IS_MAP
    xts_map_u32_u32_set_in(t, k, v, &scope, false, __FILE__, __LINE__);
#else
    (void)v;
    xts_set_u32_add_in(t, k, &scope, __FILE__, __LINE__);
#endif
}
static inline uint64_t get(const Table *t, uint32_t k) {
#if IS_MAP
    uint32_t v;
    return xts_map_u32_u32_find(t, k, &v) ? (uint64_t)v + 1 : 0;
#else
    return xts_set_u32_has(t, k);
#endif
}
static inline bool erase(Table *t, uint32_t k) {
#if IS_MAP
    return xts_map_u32_u32_delete(t, k);
#else
    return xts_set_u32_delete(t, k);
#endif
}
#ifdef XTS_ORDERED_COLLECTIONS
/* Same cursor, zero sentinel and mutation check as emitCollectionVisit.
 * Payload work is identical for all layouts and excludes callback dispatch. */
static uint64_t scan(const Table *t) {
    uint64_t sum = 0;
    const size_t version = t->version;
    for (size_t c = t->first; c; c = xts_order_next(t, c, version, __FILE__, __LINE__)) {
#if IS_MAP
        const xts_map_u32_u32_slot *slots = (const void *)xts_map_slots(t->storage.data, t->capacity);
        sum += (uint64_t)slots[c - 1].key + slots[c - 1].value;
#else
        uint32_t k = c - 1 == t->capacity ? 0 : ((const uint32_t *)t->storage.data)[c - 1];
        sum += (uint64_t)k + 1;
#endif
    }
    return sum;
}
#else
/* Like-for-like unordered scan, not the public XTS forEach contract. */
static uint64_t scan(const Table *t) {
    const uint32_t *index = (const void *)t->storage.data;
#if IS_MAP
    const xts_map_u32_u32_slot *slots = (const void *)xts_map_slots(t->storage.data, t->capacity);
    uint64_t sum = 0;
    for (size_t i = 0; i < t->capacity; ++i) {
        if (index[i]) sum += (uint64_t)slots[i].key + slots[i].value;
    }
#else
    uint64_t sum = index[t->capacity] != 0; /* key zero contributes one */
    for (size_t i = 0; i < t->capacity; ++i) {
        if (index[i]) sum += (uint64_t)index[i] + 1;
    }
#endif
    return sum;
}
#endif
#elif LAYOUT == SPARSE_SET
/* One-based inverse positions. Only the packed keys grow with membership. */
typedef struct {
    uint32_t *positions, *keys;
    size_t domain, size, capacity;
} Table;
static void init(Table *t, uint64_t domain) {
    assert(domain && domain <= MAX_DOMAIN);
    *t = (Table){.domain = domain, .positions = calloc(domain, sizeof(uint32_t))};
    assert(t->positions);
}
static void destroy(Table *t) {
    free(t->positions);
    free(t->keys);
}
static inline uint64_t get(const Table *t, uint32_t k) {
    return k < t->domain && t->positions[k] != 0;
}
static inline void put(Table *t, uint32_t k, uint32_t v) {
    (void)v;
    if (k >= t->domain) abort();
    if (t->positions[k]) return;
    if (t->size == t->capacity) {
        size_t capacity = t->capacity ? t->capacity * 2 : 8;
        if (capacity > t->domain) capacity = t->domain;
        uint32_t *keys = calloc(capacity, sizeof(*keys));
        if (!keys) abort();
        if (t->size) memcpy(keys, t->keys, t->size * sizeof(*keys));
        free(t->keys);
        t->keys = keys;
        t->capacity = capacity;
    }
    t->keys[t->size++] = k;
    t->positions[k] = (uint32_t)t->size;
}
static inline bool erase(Table *t, uint32_t k) {
    if (!get(t, k)) return false;
    uint32_t position = t->positions[k];
    uint32_t last = t->keys[--t->size];
    t->keys[position - 1] = last;
    t->positions[last] = position;
    t->positions[k] = 0;
    return true;
}
static uint64_t scan(const Table *t) {
    uint64_t sum = 0;
    for (size_t i = 0; i < t->size; ++i) sum += (uint64_t)t->keys[i] + 1;
    return sum;
}
#elif LAYOUT == DENSE_MAP || LAYOUT == BIT_SET
/* DenseMap and the bounded bit set share the same presence representation.
 * A zero value is valid. Vacant slots are never read. */
typedef struct {
    uint64_t *bits;
#if IS_MAP
    uint32_t *values;
#endif
    size_t domain, size;
} Table;
static void init(Table *t, uint64_t domain) {
    assert(domain && domain <= MAX_DOMAIN);
    *t = (Table){.domain = domain, .bits = calloc((domain + 63) / 64, sizeof(uint64_t))};
    assert(t->bits);
#if IS_MAP
    t->values = calloc(domain, sizeof(uint32_t));
    assert(t->values);
#endif
}
static void destroy(Table *t) {
    free(t->bits);
#if IS_MAP
    free(t->values);
#endif
}
static inline uint64_t get(const Table *t, uint32_t k) {
    if (k >= t->domain) return 0;
    bool found = (t->bits[k >> 6] >> (k & 63)) & 1;
#if IS_MAP
    return found ? (uint64_t)t->values[k] + 1 : 0;
#else
    return found;
#endif
}
static inline void put(Table *t, uint32_t k, uint32_t v) {
    if (k >= t->domain) abort();
    uint64_t *word = &t->bits[k >> 6], mask = UINT64_C(1) << (k & 63);
    t->size += (*word & mask) == 0;
    *word |= mask;
#if IS_MAP
    t->values[k] = v;
#else
    (void)v;
#endif
}
static inline bool erase(Table *t, uint32_t k) {
    if (k >= t->domain) return false;
    uint64_t *word = &t->bits[k >> 6], mask = UINT64_C(1) << (k & 63);
    bool found = (*word & mask) != 0;
    t->size -= found;
    *word &= ~mask;
    return found;
}
static uint64_t scan(const Table *t) {
    uint64_t sum = 0;
    for (size_t i = 0; i < (t->domain + 63) / 64; ++i) {
        for (uint64_t bits = t->bits[i]; bits; bits &= bits - 1) {
            size_t k = i * 64 + (size_t)__builtin_ctzll(bits);
#if IS_MAP
            sum += k + t->values[k];
#else
            sum += k + 1;
#endif
        }
    }
    return sum;
}
#else
#error invalid layout
#endif

#ifdef TRACK_BYTES
#undef calloc
#undef free
#endif

static uint64_t nanos(void) {
    struct timespec ts;
#ifdef CLOCK_MONOTONIC_RAW
    if (clock_gettime(CLOCK_MONOTONIC_RAW, &ts)) abort();
#else
    if (clock_gettime(CLOCK_MONOTONIC, &ts)) abort();
#endif
    return (uint64_t)ts.tv_sec * 1000000000 + ts.tv_nsec;
}

/* Re-read mutable memory on every pass, including in the scan benchmark. */
static uint64_t lookups(const Table *t, const uint32_t *keys, size_t n, size_t loops) {
    uint64_t sum = 0;
    for (size_t r = 0; r < loops; ++r) {
        atomic_signal_fence(memory_order_seq_cst);
        for (size_t i = 0; i < n; ++i) sum += get(t, keys[i]);
    }
    return sum;
}

int main(int argc, char **argv) {
    assert(argc == 6);
    const size_t n = strtoull(argv[1], NULL, 10);
    const uint64_t domain = strtoull(argv[2], NULL, 10);
    const size_t loops = strtoull(argv[3], NULL, 10);
    const size_t scans = strtoull(argv[4], NULL, 10);
    assert(domain > 0 && domain <= (UINT64_C(1) << 32));
    assert(n && n <= (1 << 20) && n <= domain && loops && !(loops & 1) && scans);
#if !IS_HASH
    if (domain > MAX_DOMAIN) return 2;
#endif
    FILE *fp = fopen(argv[5], "rb");
    uint32_t *data = malloc(n * 4 * sizeof(*data));
    assert(fp && data && fread(data, sizeof(*data), 4 * n, fp) == 4 * n);
    fclose(fp);
    const uint32_t *hits = data + n, *mixed = data + 2*n, *spare = data + 3*n;
    Table table;
    uint64_t start = nanos();
    init(&table, domain);
    uint64_t initialized = nanos();
    for (size_t i = 0; i < n; ++i) put(&table, data[i], value_of(data[i]));
    uint64_t filled = nanos();
    assert(table.size == n);
    uint64_t hit = lookups(&table, hits, n, loops);
    uint64_t queried = nanos();
    uint64_t mix = lookups(&table, mixed, n, loops);
    uint64_t probed = nanos();
    size_t removed = 0;
    for (size_t r = 0; r < loops; ++r) {
        const uint32_t *from = r % 2 ? spare : data, *to = r % 2 ? data : spare;
        for (size_t i = 0; i < n; ++i) {
            removed += erase(&table, from[i]);
            put(&table, to[i], value_of(to[i]));
        }
    }
    uint64_t churned = nanos();
    assert(removed == n * loops && table.size == n);
    uint64_t visited = 0;
    for (size_t r = 0; r < scans; ++r) {
        atomic_signal_fence(memory_order_seq_cst);
        visited += scan(&table);
    }
    uint64_t scanned = nanos();
    /* Force observable final state and check the swap and update contracts. */
    for (size_t i = 0; i < n; ++i) {
        assert(get(&table, data[i]) == (IS_MAP ? (uint64_t)value_of(data[i]) + 1 : 1));
        if (domain != n) assert(!get(&table, spare[i]));
    }
    const uint32_t k = data[0];
    put(&table, k, 0);
    assert(table.size == n && get(&table, k) == 1);
    put(&table, k, UINT32_MAX);
    assert(get(&table, k) == (IS_MAP ? (uint64_t)UINT32_MAX + 1 : 1));
    assert(erase(&table, k) && !erase(&table, k) && !get(&table, k) && table.size == n - 1);
#if !IS_HASH
    assert(!get(&table, (uint32_t)domain) && !erase(&table, UINT32_MAX));
#endif
#ifdef TRACK_BYTES
    printf("%zu %zu %zu %zu\n", live, peak, cumulative, allocations);
#endif
    destroy(&table);
#ifdef TRACK_BYTES
    assert(live == 0);
#endif
    free(data);
    printf("%" PRIu64 " %" PRIu64 " %" PRIu64 " %zu\n", hit, mix, visited, removed);
    printf("%" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 "\n",
           initialized - start, filled - start, queried - filled, probed - queried, churned - probed);
    printf("%" PRIu64 "\n", scanned - churned);
    return 0;
}
