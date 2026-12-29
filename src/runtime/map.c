/* General tables store a contiguous array of hashes followed by typed slots.
 * A zero hash marks an empty slot. For narrow integer sets, the first array
 * stores the keys themselves and the typed slots are unnecessary. */
#include <string.h>

// Programs with no reachable forEach keep the original compact layout.
// One-based links live at the end of the same GC/scoped buffer as the buckets.
#ifdef XTS_ORDERED_COLLECTIONS
typedef struct { size_t previous, next; } xts_order_link;
#define XTS_ORDER_WIDTH sizeof(xts_order_link)
#else
#define XTS_ORDER_WIDTH 0
#endif

typedef struct {
  xts_object_buffer storage;
  size_t capacity;
  size_t size;
#ifdef XTS_ORDERED_COLLECTIONS
  xts_order_link *order;
  size_t first, last, version;
#endif
} xts_map;

#ifdef XTS_ORDERED_COLLECTIONS
static void xts_order_append(xts_map *map, size_t index) {
  map->order[index] = (xts_order_link){map->last, 0};
  if (map->last) map->order[map->last - 1].next = index + 1;
  else map->first = index + 1;
  map->last = index + 1;
  ++map->version;
}

static void xts_order_remove(xts_map *map, size_t index) {
  xts_order_link link = map->order[index];
  if (link.previous) map->order[link.previous - 1].next = link.next;
  else map->first = link.next;
  if (link.next) map->order[link.next - 1].previous = link.previous;
  else map->last = link.previous;
  ++map->version;
}

static void xts_order_move(xts_map *map, size_t from, size_t to) {
  xts_order_link link = map->order[to] = map->order[from];
  if (link.previous) map->order[link.previous - 1].next = to + 1;
  else map->first = to + 1;
  if (link.next) map->order[link.next - 1].previous = to + 1;
  else map->last = to + 1;
}

static void xts_order_replace(xts_map *map, const xts_map *grown) {
  map->order = grown->order;
  map->first = grown->first;
  map->last = grown->last;
}

static size_t xts_order_next(const xts_map *map, size_t cursor, size_t version,
                             const char *module, size_t line) {
  // Check even after the final callback, before touching a possibly relocated slot.
  if (version != map->version) xts_trap("collection modified during forEach", module, line);
  return map->order[cursor - 1].next;
}
#define XTS_REHASH_EACH(table, index) \
  for (size_t cursor = (table)->first, index; cursor && ((index = cursor - 1), true); \
       cursor = (table)->order[index].next)
#else
#define xts_order_append(table, index) ((void)0)
#define xts_order_remove(table, index) ((void)0)
#define xts_order_move(table, from, to) ((void)0)
#define xts_order_replace(table, grown) ((void)0)
#define XTS_REHASH_EACH(table, index) for (size_t index = 0; index < (table)->capacity; ++index)
#endif

typedef struct {
  xts_map *table;
#ifdef XTS_STRING_SCOPE
  xts_string_scope strings;
#endif
} xts_scoped_collection;

static void xts_release_scoped_collection(xts_scoped_collection *scope) {
  xts_object_buffer *buffer = &scope->table->storage;
#ifdef XTS_GC_COLLECTOR
  if (buffer->registration != NULL) xts_release_gc_buffer(buffer->registration);
#endif
  xts_free_object_buffer(buffer);
#ifdef XTS_STRING_SCOPE
  xts_free_string_blocks(&scope->strings);
#endif
}

#ifdef XTS_STRING_SCOPE
static xts_string xts_collection_capture(xts_string value, xts_scoped_collection *scope, const char *module, int line) {
  if (scope == NULL) return xts_capture_string(value, module, line);
  return xts_copy_string_in(&scope->strings, value, module, line);
}
#endif

typedef struct {
  size_t stride;
  bool (*equal)(const void *, const void *);
} xts_map_layout;

enum {
  XTS_MAP_GROUP_SIZE = 4,
  XTS_MAP_FIRST_CAPACITY = 8,
  XTS_MAP_SCALAR_CAPACITY = 1024
};

static inline uint32_t xts_map_hash_integer(uint64_t key) {
  uint32_t bits = (uint32_t)key ^ ((uint32_t)(key >> 32) * UINT32_C(0x9e3779b9));
  bits ^= bits >> 16;
  bits *= UINT32_C(0x7feb352d);
  bits ^= bits >> 15;
  bits *= UINT32_C(0x846ca68b);
  return bits ^ (bits >> 16);
}

static inline uint32_t xts_map_hash_string(xts_string key) {
  const uint64_t prime = UINT64_C(1099511628211);
  uint64_t hash = UINT64_C(14695981039346656037) ^ (uint64_t)key.len;
  uint64_t tail = 0;
  if (key.len < 4) {
    for (size_t i = 0; i < key.len; ++i) tail |= (uint64_t)key.data[i] << (i * 16);
  } else {
    // The last word can overlap the preceding word. Every load stays in bounds.
    const uint16_t *last = key.data + (key.len - 4);
    for (const uint16_t *units = key.data; units < last; units += 4) {
      uint64_t word;
      memcpy(&word, units, sizeof(word));
      hash = (hash ^ word) * prime;
    }
    memcpy(&tail, last, sizeof(tail));
  }
  return xts_map_hash_integer((hash ^ tail) * prime);
}

static inline bool xts_map_string_equal(xts_string left, xts_string right) {
  return left.len == right.len &&
         (left.len == 0 || memcmp(left.data, right.data, left.len * sizeof(uint16_t)) == 0);
}

#ifdef XTS_STRING_SCOPE
enum { XTS_MAP_INLINE_KEY_UNITS = 4 };

/* A short key occupies the same space as the pointer in a long key.
 * Neither form contains references to its own slot, so rehash and deletion
 * can continue moving whole slots. The length distinguishes embedded zeros. */
typedef struct {
  union {
    uint64_t word;
    const uint16_t *units;
  } data;
  size_t len;
} xts_map_text_key;

static inline uint64_t xts_map_pack_text_key(xts_string text) {
  if (text.len < 2) return text.len == 0 ? 0 : text.data[0];
  if (text.len == XTS_MAP_INLINE_KEY_UNITS) {
    uint64_t word;
    memcpy(&word, text.data, sizeof(word));
    return word;
  }
  uint32_t pair;
  memcpy(&pair, text.data, sizeof(pair));
  return text.len == 2 ? pair : (uint64_t)pair | (uint64_t)text.data[2] << 32;
}

static inline bool xts_map_text_key_equal(xts_map_text_key left, xts_string right) {
  if (left.len != right.len) return false;
  if (left.len <= XTS_MAP_INLINE_KEY_UNITS) return left.data.word == xts_map_pack_text_key(right);
  return memcmp(left.data.units, right.data, left.len * sizeof(uint16_t)) == 0;
}

#ifdef XTS_ORDERED_COLLECTIONS
// A synchronous reader such as the JSON writer only borrows the key.
static xts_string xts_map_borrow_key(xts_map_text_key key, uint16_t units[XTS_MAP_INLINE_KEY_UNITS]) {
  if (key.len <= XTS_MAP_INLINE_KEY_UNITS) memcpy(units, &key.data.word, sizeof(key.data.word));
  const uint16_t *text = key.len <= XTS_MAP_INLINE_KEY_UNITS ? units : key.data.units;
  return (xts_string){.data = text, .len = key.len};
}

static xts_string xts_map_visit_key(xts_map_text_key key, const char *module, size_t line) {
  // A callback can retain a key beyond deletion, growth or the local table's scope.
  uint16_t units[XTS_MAP_INLINE_KEY_UNITS];
  return xts_capture_string(xts_map_borrow_key(key, units), module, (int)line);
}
#endif

static inline xts_map_text_key xts_map_own_text_key(xts_string text, xts_scoped_collection *scope,
                                                   const char *module, size_t line) {
  xts_map_text_key key = {.len = text.len};
  if (text.len <= XTS_MAP_INLINE_KEY_UNITS) {
    key.data.word = xts_map_pack_text_key(text);
  } else {
    key.data.units = xts_collection_capture(text, scope, module, line).data;
  }
  return key;
}
#endif

#define XTS_MAP_EQUAL(a, b) ((a) == (b))
#define XTS_COLLECTION_KEEP(value, scope, module, line) (value)

static inline uint32_t xts_map_nonzero_hash(uint32_t hash) { return hash == 0 ? 1 : hash; }

static inline unsigned char *xts_map_slots(void *storage, size_t capacity) {
  return (unsigned char *)storage + capacity * sizeof(uint32_t);
}

#if defined(__clang__) || defined(__GNUC__)
typedef uint32_t xts_map_hash_group __attribute__((__vector_size__(16)));
#endif

/* A matching hash needs a key comparison. An empty slot terminates probing.
 * Select both kinds here so the caller can examine them in linear order. */
static inline unsigned xts_map_candidates(const uint32_t *hashes, uint32_t hash) {
#if defined(__clang__) || defined(__GNUC__)
  xts_map_hash_group group;
  memcpy(&group, hashes, sizeof(group));
  const xts_map_hash_group wanted = {hash, hash, hash, hash};
  const xts_map_hash_group empty = {0};
  const xts_map_hash_group matches = (xts_map_hash_group)((group == wanted) | (group == empty));
  return (matches[0] & 1u) | (matches[1] & 2u) | (matches[2] & 4u) | (matches[3] & 8u);
#else
  unsigned matches = 0;
  for (unsigned i = 0; i < XTS_MAP_GROUP_SIZE; ++i)
    matches |= (unsigned)(hashes[i] == 0 || hashes[i] == hash) << i;
  return matches;
#endif
}

static inline unsigned xts_map_first_candidate(unsigned matches) {
#if defined(__clang__) || defined(__GNUC__)
  return (unsigned)__builtin_ctz(matches);
#else
  unsigned lane = 0;
  while (!(matches & 1u)) { matches >>= 1; ++lane; }
  return lane;
#endif
}

static size_t xts_map_probe(const xts_map *map, const xts_map_layout *layout, uint32_t hash, const void *key) {
  const uint32_t *hashes = map->storage.data;
  const unsigned char *slots = xts_map_slots(map->storage.data, map->capacity);
  size_t mask = map->capacity - 1;
  size_t home = hash & mask;
  // Small, cache-resident tables benefit from the shorter scalar path.
  if (map->capacity <= XTS_MAP_SCALAR_CAPACITY) {
    for (size_t index = home;; index = (index + 1) & mask) {
      uint32_t stored = hashes[index];
      if (stored == 0 || (stored == hash && layout->equal(slots + index * layout->stride, key))) return index;
    }
  }
  size_t group = home & ~(size_t)(XTS_MAP_GROUP_SIZE - 1);
  unsigned valid = ~0u << (home % XTS_MAP_GROUP_SIZE);
  for (;;) {
    unsigned matches = xts_map_candidates(hashes + group, hash) & valid;
    while (matches != 0) {
      size_t index = group + xts_map_first_candidate(matches);
      if (hashes[index] == 0 || layout->equal(slots + index * layout->stride, key)) return index;
      matches &= matches - 1;
    }
    group = (group + XTS_MAP_GROUP_SIZE) & mask;
    valid = ~0u;
  }
}

static size_t xts_map_next_capacity(size_t capacity, const char *module, size_t line) {
  if (capacity > SIZE_MAX / 2) xts_trap("hash table capacity overflow", module, line);
  return capacity ? capacity * 2 : XTS_MAP_FIRST_CAPACITY;
}

static void xts_map_grow(xts_map *map, size_t stride, bool scoped, const char *module, size_t line) {
  size_t capacity = xts_map_next_capacity(map->capacity, module, line);
  size_t width = sizeof(uint32_t) + stride + XTS_ORDER_WIDTH;
  if (capacity > SIZE_MAX / width) xts_trap("hash table allocation overflow", module, line);
  xts_gc_maybe_collect();
  uint32_t *hashes = calloc(capacity, width);
  if (hashes == NULL) xts_trap("hash table allocation failed", module, line);
  unsigned char *slots = xts_map_slots(hashes, capacity);
  const uint32_t *old_hashes = map->storage.data;
  size_t mask = capacity - 1;
#ifdef XTS_ORDERED_COLLECTIONS
  xts_map grown = {.order = (void *)(slots + capacity * stride)};
#endif
  XTS_REHASH_EACH(map, i) {
    uint32_t hash = old_hashes[i];
    if (hash == 0) continue;
    const unsigned char *slot = xts_map_slots(map->storage.data, map->capacity) + i * stride;
    size_t index = hash & mask;
    while (hashes[index] != 0) index = (index + 1) & mask;
    hashes[index] = hash;
    memcpy(slots + index * stride, slot, stride);
    xts_order_append(&grown, index);
  }
  xts_order_replace(map, &grown);
  xts_replace_object_buffer(&map->storage, hashes, capacity * width, scoped, module, line);
  map->capacity = capacity;
}

static size_t xts_map_insert_slot(xts_map *map, const xts_map_layout *layout, uint32_t hash,
                                 const void *key, bool scoped, const char *module, size_t line) {
  if (map->capacity != 0) {
    size_t index = xts_map_probe(map, layout, hash, key);
    const uint32_t *hashes = map->storage.data;
    if (hashes[index] != 0 || map->size < map->capacity - map->capacity / 4) return index;
  }
  xts_map_grow(map, layout->stride, scoped, module, line);
  return xts_map_probe(map, layout, hash, key);
}

static inline bool xts_map_hole_precedes(size_t home, size_t hole, size_t index, size_t mask) {
  return ((hole - home) & mask) < ((index - home) & mask);
}

static bool xts_map_remove(xts_map *map, const xts_map_layout *layout, uint32_t hash, const void *key) {
  if (map->size == 0) return false;
  size_t hole = xts_map_probe(map, layout, hash, key);
  size_t stride = layout->stride;
  uint32_t *hashes = map->storage.data;
  if (hashes[hole] == 0) return false;
  xts_order_remove(map, hole);
  unsigned char *slots = xts_map_slots(hashes, map->capacity);
  size_t mask = map->capacity - 1;
  for (size_t i = (hole + 1) & mask;; i = (i + 1) & mask) {
    uint32_t stored = hashes[i];
    if (stored == 0) break;
    size_t home = stored & mask;
    if (xts_map_hole_precedes(home, hole, i, mask)) {
      xts_order_move(map, i, hole);
      hashes[hole] = stored;
      memcpy(slots + hole * stride, slots + i * stride, stride);
      hole = i;
    }
  }
  hashes[hole] = 0;
#ifdef XTS_GC_COLLECTOR
  // A vacant slot must not keep the removed key or value alive.
  memset(slots + hole * stride, 0, stride);
#endif
  --map->size;
  return true;
}

#define XTS_DEFINE_KEY_TABLE(NAME, KEY, STORED_KEY, HASH, EQUAL) \
typedef xts_map NAME; \
_Static_assert((XTS_MAP_FIRST_CAPACITY * sizeof(uint32_t)) % _Alignof(NAME##_slot) == 0, \
               "hash table payload alignment"); \
static bool NAME##_equal(const void *left, const void *right) { \
  return EQUAL(*(const STORED_KEY *)left, *(const KEY *)right); \
} \
static const xts_map_layout NAME##_layout = {sizeof(NAME##_slot), NAME##_equal}; \
static inline const NAME##_slot *NAME##_lookup(const NAME *map, KEY key) { \
  if (map->size == 0) return NULL; \
  uint32_t hash = xts_map_nonzero_hash(HASH(key)); \
  size_t index = xts_map_probe(map, &NAME##_layout, hash, &key); \
  const uint32_t *hashes = map->storage.data; \
  const NAME##_slot *slots = (const void *)xts_map_slots(map->storage.data, map->capacity); \
  return hashes[index] ? &slots[index] : NULL; \
} \
static inline bool NAME##_delete(NAME *map, KEY key) { \
  return xts_map_remove(map, &NAME##_layout, xts_map_nonzero_hash(HASH(key)), &key); \
}

#define XTS_DEFINE_MAP_STORAGE(NAME, KEY, STORED_KEY, VALUE, HASH, EQUAL, OWN_KEY, OWN_VALUE) \
typedef struct { STORED_KEY key; VALUE value; } NAME##_slot; \
XTS_DEFINE_KEY_TABLE(NAME, KEY, STORED_KEY, HASH, EQUAL) \
static inline bool NAME##_find(const NAME *map, KEY key, VALUE *out) { \
  const NAME##_slot *slot = NAME##_lookup(map, key); \
  if (slot == NULL) return false; \
  if (out != NULL) *out = slot->value; \
  return true; \
} \
static inline void NAME##_set_in(NAME *map, KEY key, VALUE value, xts_scoped_collection *scope, \
                                  bool retain_values, const char *module, size_t line) { \
  uint32_t hash = xts_map_nonzero_hash(HASH(key)); \
  size_t index = xts_map_insert_slot(map, &NAME##_layout, hash, &key, scope != NULL, module, line); \
  uint32_t *hashes = map->storage.data; \
  NAME##_slot *slots = (void *)xts_map_slots(hashes, map->capacity); \
  if (hashes[index] == 0) { \
    slots[index].key = OWN_KEY(key, scope, module, line); \
    hashes[index] = hash; \
    xts_order_append(map, index); \
    ++map->size; \
  } \
  slots[index].value = OWN_VALUE(value, retain_values ? NULL : scope, module, line); \
} \
static inline void NAME##_set(NAME *map, KEY key, VALUE value, const char *module, size_t line) { \
  NAME##_set_in(map, key, value, NULL, false, module, line); \
}

#define XTS_DEFINE_MAP(NAME, KEY, VALUE, HASH, EQUAL, OWN_KEY, OWN_VALUE) \
XTS_DEFINE_MAP_STORAGE(NAME, KEY, KEY, VALUE, HASH, EQUAL, OWN_KEY, OWN_VALUE)

#define XTS_DEFINE_TEXT_MAP(NAME, VALUE, OWN_VALUE) \
XTS_DEFINE_MAP_STORAGE(NAME, xts_string, xts_map_text_key, VALUE, xts_map_hash_string, \
                       xts_map_text_key_equal, xts_map_own_text_key, OWN_VALUE)

#define XTS_DEFINE_SET(NAME, KEY, HASH, EQUAL, OWN_KEY) \
typedef struct { KEY key; } NAME##_slot; \
XTS_DEFINE_KEY_TABLE(NAME, KEY, KEY, HASH, EQUAL) \
static inline bool NAME##_has(const NAME *set, KEY key) { \
  return NAME##_lookup(set, key) != NULL; \
} \
static inline void NAME##_add_in(NAME *set, KEY key, xts_scoped_collection *scope, const char *module, size_t line) { \
  uint32_t hash = xts_map_nonzero_hash(HASH(key)); \
  size_t index = xts_map_insert_slot(set, &NAME##_layout, hash, &key, scope != NULL, module, line); \
  uint32_t *hashes = set->storage.data; \
  if (hashes[index] != 0) return; \
  NAME##_slot *slots = (void *)xts_map_slots(hashes, set->capacity); \
  slots[index].key = OWN_KEY(key, scope, module, line); \
  hashes[index] = hash; \
  xts_order_append(set, index); \
  ++set->size; \
} \
static inline void NAME##_add(NAME *set, KEY key, const char *module, size_t line) { \
  NAME##_add_in(set, key, NULL, module, line); \
}

/* A byte has exactly 256 possible values. The compiler selects this layout
 * only when this Set specialization does not need insertion-order visits. */
#define XTS_DEFINE_SET8(NAME, KEY) \
typedef struct { uint64_t words[4]; size_t size; } NAME; \
static inline bool NAME##_has(const NAME *set, KEY key) { \
  return (set->words[key >> 6] >> (key & 63)) & 1; \
} \
static inline void NAME##_add(NAME *set, KEY key, const char *module, size_t line) { \
  (void)module; (void)line; \
  uint64_t *word = &set->words[key >> 6]; \
  uint64_t mask = UINT64_C(1) << (key & 63); \
  set->size += (*word & mask) == 0; \
  *word |= mask; \
} \
static inline bool NAME##_delete(NAME *set, KEY key) { \
  uint64_t *word = &set->words[key >> 6]; \
  uint64_t mask = UINT64_C(1) << (key & 63); \
  bool present = (*word & mask) != 0; \
  set->size -= present; \
  *word &= ~mask; \
  return present; \
}

/* Each nonzero bucket contains a complete 32-bit key. The extra word after
 * the buckets records whether zero is present, leaving zero as the empty
 * bucket marker without losing a key value. */
static inline size_t xts_set32_home(uint32_t key, size_t capacity) {
  uint64_t product = (uint64_t)key * UINT64_C(0x9e3779b97f4a7c15);
  size_t hash = (uint32_t)((product >> 32) ^ product);
  // Large tables start at the first lane, so every probe can read a full group.
  if (capacity > XTS_MAP_SCALAR_CAPACITY) hash *= XTS_MAP_GROUP_SIZE;
  return hash & (capacity - 1);
}

static inline size_t xts_set32_slot(const uint32_t *keys, uint32_t key, size_t index, size_t mask) {
  while (keys[index] != 0 && keys[index] != key) index = (index + 1) & mask;
  return index;
}

static void xts_set32_grow(xts_map *set, bool scoped, const char *module, size_t line) {
  size_t capacity = xts_map_next_capacity(set->capacity, module, line);
  // The zero sentinel needs its own link. Round the bucket area for size_t alignment.
  size_t width = sizeof(uint32_t) + XTS_ORDER_WIDTH;
  size_t extra = sizeof(uint32_t) + (XTS_ORDER_WIDTH ? sizeof(uint32_t) + XTS_ORDER_WIDTH : 0);
  if (capacity > (SIZE_MAX - extra) / width) xts_trap("hash table allocation overflow", module, line);
  size_t bytes = capacity * width + extra;
  xts_gc_maybe_collect();
  uint32_t *keys = calloc(1, bytes);
  if (keys == NULL) xts_trap("hash table allocation failed", module, line);
  const uint32_t *old = set->storage.data;
#ifdef XTS_ORDERED_COLLECTIONS
  xts_map grown = {.order = (void *)(keys + capacity + 2)};
#endif
  if (old != NULL) {
    keys[capacity] = old[set->capacity];
    size_t mask = capacity - 1;
    XTS_REHASH_EACH(set, i) {
      if (i == set->capacity) { xts_order_append(&grown, capacity); continue; }
      uint32_t key = old[i];
      if (!key) continue;
      size_t slot = xts_set32_slot(keys, key, xts_set32_home(key, capacity), mask);
      keys[slot] = key;
      xts_order_append(&grown, slot);
    }
  }
  xts_order_replace(set, &grown);
  xts_replace_object_buffer(&set->storage, keys, bytes, scoped, module, line);
  set->capacity = capacity;
}

static inline bool xts_set32_has(const xts_map *set, uint32_t key) {
  if (set->size == 0) return false;
  const uint32_t *keys = set->storage.data;
  size_t capacity = set->capacity;
  if (key == 0) return keys[capacity] != 0;
  size_t mask = capacity - 1;
  size_t home = xts_set32_home(key, capacity);
#if defined(__clang__)
  if (capacity > XTS_MAP_SCALAR_CAPACITY) {
    const xts_map_hash_group wanted = {key, key, key, key};
    const xts_map_hash_group zero = {0};
    for (size_t group = home;; group = (group + XTS_MAP_GROUP_SIZE) & mask) {
      xts_map_hash_group words;
      memcpy(&words, keys + group, sizeof(words));
      const xts_map_hash_group matches = (xts_map_hash_group)(words == wanted);
      const xts_map_hash_group empty = (xts_map_hash_group)(words == zero);
      // No present key lies beyond an empty bucket in its own probe sequence.
      if (__builtin_reduce_or(matches | empty)) return __builtin_reduce_or(matches) != 0;
    }
  }
#endif
  return keys[xts_set32_slot(keys, key, home, mask)] != 0;
}

static inline void xts_set32_add(xts_map *set, uint32_t key, bool scoped, const char *module, size_t line) {
  if (set->capacity == 0) xts_set32_grow(set, scoped, module, line);
  uint32_t *keys = set->storage.data;
  size_t capacity = set->capacity;
  size_t index = key == 0 ? capacity : xts_set32_slot(keys, key, xts_set32_home(key, capacity), capacity - 1);
  if (keys[index] != 0) return;
  if (key != 0 && set->size >= capacity - capacity / 4) {
    xts_set32_grow(set, scoped, module, line);
    capacity = set->capacity;
    keys = set->storage.data;
    index = xts_set32_slot(keys, key, xts_set32_home(key, capacity), capacity - 1);
  }
  keys[index] = key == 0 ? 1 : key;
  xts_order_append(set, index);
  ++set->size;
}

static inline bool xts_set32_delete(xts_map *set, uint32_t key) {
  if (set->size == 0) return false;
  uint32_t *keys = set->storage.data;
  size_t capacity = set->capacity;
  size_t mask = capacity - 1;
  size_t hole = key == 0 ? capacity : xts_set32_slot(keys, key, xts_set32_home(key, capacity), mask);
  if (keys[hole] == 0) return false;
  xts_order_remove(set, hole);
  if (key != 0) {
    for (size_t i = (hole + 1) & mask; keys[i] != 0; i = (i + 1) & mask) {
      if (xts_map_hole_precedes(xts_set32_home(keys[i], capacity), hole, i, mask)) {
        xts_order_move(set, i, hole);
        keys[hole] = keys[i];
        hole = i;
      }
    }
  }
  keys[hole] = 0;
  --set->size;
  return true;
}

#define XTS_DEFINE_SET32(NAME, KEY) \
typedef xts_map NAME; \
static inline bool NAME##_has(const NAME *set, KEY key) { \
  return xts_set32_has(set, (uint32_t)key); \
} \
static inline void NAME##_add_in(NAME *set, KEY key, xts_scoped_collection *scope, const char *module, size_t line) { \
  xts_set32_add(set, (uint32_t)key, scope != NULL, module, line); \
} \
static inline void NAME##_add(NAME *set, KEY key, const char *module, size_t line) { \
  NAME##_add_in(set, key, NULL, module, line); \
} \
static inline bool NAME##_delete(NAME *set, KEY key) { \
  return xts_set32_delete(set, (uint32_t)key); \
}
