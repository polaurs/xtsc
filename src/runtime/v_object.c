#include "v_object.h"

#include <string.h>

enum { XTS_V_INLINE_PROPERTIES = 4 };

typedef struct {
  xts_string key;
  xts_v_value value;
  uint32_t hash;
} xts_v_property;

struct xts_v_object {
  xts_object_buffer storage;
  size_t capacity;
  size_t count;
  xts_v_property small[XTS_V_INLINE_PROPERTIES];
};

typedef struct {
  size_t index;
  size_t bucket;
} xts_v_slot;

static uint32_t xts_v_hash(xts_string key) {
  uint32_t hash = UINT32_C(2166136261);
  for (size_t i = 0; i < key.len; ++i)
    hash = (hash ^ key.data[i]) * UINT32_C(16777619);
  return hash;
}

static bool xts_v_string_equal(xts_string left, xts_string right) {
  return left.len == right.len &&
         (left.len == 0 || left.data == right.data ||
          memcmp(left.data, right.data, left.len * sizeof(uint16_t)) == 0);
}

static const xts_v_property *xts_v_properties(const xts_v_object *object) {
  return object->storage.data == NULL ? object->small : object->storage.data;
}

static const size_t *xts_v_buckets(const xts_v_property *properties, size_t capacity) {
  return (const size_t *)(properties + capacity);
}

static xts_v_slot xts_v_find(const xts_v_object *object, xts_string key, uint32_t hash) {
  const xts_v_property *properties = xts_v_properties(object);
  if (object->storage.data == NULL) {
    for (size_t i = 0; i < object->count; ++i) {
      if (properties[i].hash == hash && xts_v_string_equal(properties[i].key, key))
        return (xts_v_slot){.index = i};
    }
    return (xts_v_slot){.index = SIZE_MAX};
  }

  /* Buckets hold 1-based indices into the property array; zero is unused. */
  const size_t *buckets = xts_v_buckets(properties, object->capacity);
  const size_t mask = object->capacity * 2 - 1;
  for (size_t bucket = hash & mask;; bucket = (bucket + 1) & mask) {
    const size_t entry = buckets[bucket];
    if (entry == 0)
      return (xts_v_slot){.index = SIZE_MAX, .bucket = bucket};
    const xts_v_property *property = &properties[entry - 1];
    if (property->hash == hash && xts_v_string_equal(property->key, key))
      return (xts_v_slot){.index = entry - 1, .bucket = bucket};
  }
}

static void xts_v_grow(xts_v_object *object, const char *module, size_t line) {
  const size_t bytes_per_property = sizeof(xts_v_property) + 2 * sizeof(size_t);
  if (object->capacity > SIZE_MAX / bytes_per_property / 2)
    xts_trap("dynamic object capacity overflow", module, line);
  const size_t capacity = object->capacity * 2;
  const size_t bytes = capacity * bytes_per_property;
  xts_gc_maybe_collect();
  xts_v_property *next = calloc(1, bytes);
  if (next == NULL) xts_trap("dynamic object allocation failed", module, line);
  memcpy(next, xts_v_properties(object), object->count * sizeof(*next));
  size_t *buckets = (size_t *)(next + capacity);
  const size_t mask = capacity * 2 - 1;
  for (size_t i = 0; i < object->count; ++i) {
    size_t bucket = next[i].hash & mask;
    while (buckets[bucket] != 0) bucket = (bucket + 1) & mask;
    buckets[bucket] = i + 1;
  }
  xts_replace_object_buffer(&object->storage, next, bytes, false, module, line);
  memset(object->small, 0, sizeof(object->small));
  object->capacity = capacity;
}

XTS_V_INTERNAL xts_v_object *xts_v_object_new(const char *module, size_t line) {
  xts_v_object *object = xts_alloc_object(sizeof(*object), _Alignof(xts_v_object), module, line);
  *object = (xts_v_object){.capacity = XTS_V_INLINE_PROPERTIES};
  return object;
}

XTS_V_INTERNAL xts_v_value xts_v_object_get(const xts_v_object *object, xts_string key) {
  return xts_v_object_get_named(object, key, xts_v_hash(key));
}

XTS_V_INTERNAL xts_v_value xts_v_object_get_named(const xts_v_object *object, xts_string key,
                                                 uint32_t hash) {
  const xts_v_slot slot = xts_v_find(object, key, hash);
  return slot.index == SIZE_MAX ? (xts_v_value){0} : xts_v_properties(object)[slot.index].value;
}

static void xts_v_object_set_hashed(xts_v_object *object, xts_string key, uint32_t hash,
                                   xts_v_value value, bool static_key, const char *module, size_t line) {
  xts_v_slot slot = xts_v_find(object, key, hash);
  value = xts_v_capture_value(value, module, line);
  xts_v_property *properties = object->storage.data == NULL ? object->small : object->storage.data;
  if (slot.index != SIZE_MAX) {
    properties[slot.index].value = value;
    return;
  }

  if (!static_key) key = xts_capture_string(key, module, line);
  if (object->count == object->capacity) {
    xts_v_grow(object, module, line);
    properties = object->storage.data;
    slot = xts_v_find(object, key, hash);
  }
  const size_t index = object->count++;
  properties[index] = (xts_v_property){.key = key, .value = value, .hash = hash};
  if (object->storage.data != NULL) {
    size_t *buckets = (size_t *)(properties + object->capacity);
    buckets[slot.bucket] = index + 1;
  }
}

XTS_V_INTERNAL void xts_v_object_set(xts_v_object *object, xts_string key, xts_v_value value,
                                    const char *module, size_t line) {
  xts_v_object_set_hashed(object, key, xts_v_hash(key), value, false, module, line);
}

XTS_V_INTERNAL void xts_v_object_set_named(xts_v_object *object, xts_string key, uint32_t hash,
                                          xts_v_value value, const char *module, size_t line) {
  xts_v_object_set_hashed(object, key, hash, value, true, module, line);
}

XTS_V_INTERNAL bool xts_v_object_has_own(const xts_v_object *object, xts_string key) {
  return xts_v_find(object, key, xts_v_hash(key)).index != SIZE_MAX;
}

XTS_V_INTERNAL bool xts_v_value_equal(xts_v_value left, xts_v_value right) {
  if (left.kind != right.kind) return false;
  switch (left.kind) {
    case XTS_V_UNDEFINED:
    case XTS_V_NULL: return true;
    case XTS_V_BOOLEAN: return left.as.boolean == right.as.boolean;
    case XTS_V_NUMBER: return left.as.number == right.as.number;
    case XTS_V_STRING: return xts_v_string_equal(left.as.string, right.as.string);
    case XTS_V_OBJECT: return left.as.object == right.as.object;
  }
  return false;
}

