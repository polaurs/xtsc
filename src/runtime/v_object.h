#ifndef XTS_V_OBJECT_H
#define XTS_V_OBJECT_H

/* Included after the generated scalar types and strings.c. */
typedef struct xts_v_object xts_v_object;

enum xts_v_kind {
  XTS_V_UNDEFINED,
  XTS_V_NULL,
  XTS_V_BOOLEAN,
  XTS_V_NUMBER,
  XTS_V_STRING,
  XTS_V_OBJECT,
};

typedef struct {
  enum xts_v_kind kind;
  union {
    bool boolean;
    double number;
    xts_string string;
    xts_v_object *object;
  } as;
} xts_v_value;

#ifdef XTS_SPLIT_RUNTIME_STATE
#define XTS_V_INTERNAL __attribute__((visibility("hidden")))
#else
#define XTS_V_INTERNAL static
#endif

XTS_V_INTERNAL xts_v_object *xts_v_object_new(const char *module, size_t line);
XTS_V_INTERNAL xts_v_value xts_v_object_get(const xts_v_object *object, xts_string key);
XTS_V_INTERNAL xts_v_value xts_v_object_get_named(const xts_v_object *object, xts_string key,
                                                 uint32_t hash);
XTS_V_INTERNAL void xts_v_object_set(xts_v_object *object, xts_string key, xts_v_value value,
                                    const char *module, size_t line);
/* Named writes receive static UTF-16 key storage from generated C. */
XTS_V_INTERNAL void xts_v_object_set_named(xts_v_object *object, xts_string key, uint32_t hash,
                                          xts_v_value value, const char *module, size_t line);
XTS_V_INTERNAL bool xts_v_object_has_own(const xts_v_object *object, xts_string key);
XTS_V_INTERNAL bool xts_v_value_equal(xts_v_value left, xts_v_value right);

static inline xts_v_value xts_v_capture_value(xts_v_value value, const char *module, size_t line) {
  if (value.kind == XTS_V_STRING) value.as.string = xts_capture_string(value.as.string, module, line);
  return value;
}

static inline bool xts_v_as_boolean(xts_v_value value, const char *module, size_t line) {
  if (value.kind != XTS_V_BOOLEAN) xts_trap("dynamic value is not a boolean", module, line);
  return value.as.boolean;
}

static inline double xts_v_as_number(xts_v_value value, const char *module, size_t line) {
  if (value.kind != XTS_V_NUMBER) xts_trap("dynamic value is not a number", module, line);
  return value.as.number;
}

static inline xts_string xts_v_as_string(xts_v_value value, const char *module, size_t line) {
  if (value.kind != XTS_V_STRING) xts_trap("dynamic value is not a string", module, line);
  return value.as.string;
}

static inline xts_v_object *xts_v_as_object(xts_v_value value, const char *module, size_t line) {
  if (value.kind != XTS_V_OBJECT) xts_trap("dynamic value is not an object", module, line);
  return value.as.object;
}

#endif
