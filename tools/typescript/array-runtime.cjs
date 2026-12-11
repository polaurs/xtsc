function arrayRuntime(prefix, definition, code) {
  const name = definition.name;
  const element = definition.elementName;
  const missing = definition.missing;
  return `
type ${name}_page = { key: usize; start: number; next: Ptr<u8>; values: Ptr<${element}>; mask: usize; };
type ${name}_property = { key: string; value: ${element}; next: Ptr<u8>; };
type ${name}_state = { length: number; bucketCount: usize; pageCount: usize; buckets: Ptr<Ptr<u8>>; properties: Ptr<u8>; joining: boolean; };
type ${name} = { defined: boolean; identity: usize; state: Ptr<${name}_state>; };
type ${name}_reference = { array: ${name}; key: ${prefix}_array_key; previous: ${element}; };
type ${name}_length_reference = { array: ${name}; previous: ${prefix}_number_value; };

fn ${name}_undefined(): ${name} {
  unsafe(() => { return { defined: false, identity: 0, state: nullPtr() as Ptr<${name}_state> }; });
}
fn ${name}_is_undefined(value: ${name}): boolean { return !value.defined; }
fn ${name}_equal_undefined(left: ${name}, right: ${prefix}_undefined_value): boolean { unsafe(() => { return !left.defined; }); }
fn ${prefix}_undefined_equal_${name.slice(prefix.length + 1)}(left: ${prefix}_undefined_value, right: ${name}): boolean { unsafe(() => { return !right.defined; }); }
fn ${name}_truth(value: ${name}): boolean { return value.defined; }
fn ${name}_typeof(value: ${name}): string { if (!value.defined) { return "undefined"; } return "object"; }
fn ${name}_equal(left: ${name}, right: ${name}): boolean {
  if (!left.defined || !right.defined) { return left.defined == right.defined; }
  return left.identity == right.identity;
}
fn ${name}_require(value: ${name}): ${name} {
  unsafe(() => { if (!value.defined) { ${prefix}_runtime_error("TypeError: array value is undefined"); } });
  return value;
}
fn ${name}_create(length: number, heap: Ptr<${prefix}_heap>): ${name} {
  unsafe(() => {
    if (length < 0 || length > 4294967295 || length != ${prefix}_native_floor(length)) { ${prefix}_runtime_error("RangeError: invalid array length"); }
    let normalized = length;
    if (normalized == 0) { normalized = 0; }
    const initial: ${name}_state = { length: normalized, bucketCount: 16, pageCount: 0,
      buckets: ${prefix}_allocate(heap, 16 * sizeOf(nullPtr())) as Ptr<Ptr<u8>>, properties: nullPtr(), joining: false };
    const state = ${prefix}_allocate(heap, sizeOf(initial)) as Ptr<${name}_state>;
    ptrWrite(state, initial);
    let root = ptrRead(heap);
    root.identity++;
    ptrWrite(heap, root);
    return { defined: true, identity: root.identity, state: state };
  });
}
fn ${name}_find_page(value: ${name}, index: number): Ptr<${name}_page> {
  unsafe(() => {
    const state = ptrRead(value.state);
    const key = (index as usize) / 32;
    let pointer = ptrRead(ptrOffset(state.buckets, key % state.bucketCount));
    while (!ptrIsNull(pointer)) {
      const page = ptrRead(pointer as Ptr<${name}_page>);
      if (page.key == key) { return pointer as Ptr<${name}_page>; }
      pointer = page.next;
    }
    return nullPtr() as Ptr<${name}_page>;
  });
}
fn ${name}_grow(value: ${name}, heap: Ptr<${prefix}_heap>): void {
  unsafe(() => {
    let state = ptrRead(value.state);
    const count = state.bucketCount * 2;
    const buckets = ${prefix}_allocate(heap, count * sizeOf(nullPtr())) as Ptr<Ptr<u8>>;
    for (let index: usize = 0; index < state.bucketCount; index++) {
      let pointer = ptrRead(ptrOffset(state.buckets, index));
      while (!ptrIsNull(pointer)) {
        const location = pointer as Ptr<${name}_page>;
        let page = ptrRead(location);
        const next = page.next;
        page.next = ptrRead(ptrOffset(buckets, page.key % count));
        ptrWrite(location, page);
        ptrWrite(ptrOffset(buckets, page.key % count), pointer);
        pointer = next;
      }
    }
    state.bucketCount = count;
    state.buckets = buckets;
    ptrWrite(value.state, state);
  });
}
fn ${name}_page_for_write(value: ${name}, index: number, heap: Ptr<${prefix}_heap>): Ptr<${name}_page> {
  unsafe(() => {
    const existing = ${name}_find_page(value, index);
    if (!ptrIsNull(existing)) { return existing; }
    if (ptrRead(value.state).pageCount >= ptrRead(value.state).bucketCount) { ${name}_grow(value, heap); }
    let state = ptrRead(value.state);
    const key = (index as usize) / 32;
    const initial: ${name}_page = { key: key, start: ${prefix}_native_floor(index / 32) * 32,
      next: ptrRead(ptrOffset(state.buckets, key % state.bucketCount)), mask: 0,
      values: ${prefix}_allocate(heap, 32 * sizeOf(ptrRead(nullPtr() as Ptr<${element}>))) as Ptr<${element}> };
    const location = ${prefix}_allocate(heap, sizeOf(initial)) as Ptr<${name}_page>;
    ptrWrite(location, initial);
    ptrWrite(ptrOffset(state.buckets, key % state.bucketCount), location as Ptr<u8>);
    state.pageCount++;
    ptrWrite(value.state, state);
    return location;
  });
}
fn ${name}_has(value: ${name}, index: number): boolean {
  unsafe(() => {
    if (index >= ptrRead(value.state).length) { return false; }
    const pointer = ${name}_find_page(value, index);
    if (ptrIsNull(pointer)) { return false; }
    return (ptrRead(pointer).mask & ((1 as usize) << ((index as usize) % 32))) != 0;
  });
}
fn ${name}_get(value: ${name}, key: ${prefix}_array_key): ${element} {
  unsafe(() => {
    ${name}_require(value);
    if (key.numeric) {
      if (!${name}_has(value, key.index)) { return ${missing}; }
      return ptrRead(ptrOffset(ptrRead(${name}_find_page(value, key.index)).values, (key.index as usize) % 32));
    }
    let pointer = ptrRead(value.state).properties;
    while (!ptrIsNull(pointer)) {
      const property = ptrRead(pointer as Ptr<${name}_property>);
      if (${prefix}_native_string_equal(property.key, key.property)) { return property.value; }
      pointer = property.next;
    }
    return ${missing};
  });
}
fn ${name}_prepare(value: ${name}, key: ${prefix}_array_key): ${name}_reference {
  unsafe(() => { return { array: ${name}_require(value), key: key, previous: ${name}_get(value, key) }; });
}
fn ${name}_set(reference: ${name}_reference, element: ${element}, heap: Ptr<${prefix}_heap>): ${element} {
  unsafe(() => {
    const value = reference.array;
    const key = reference.key;
    if (key.numeric) {
      const pointer = ${name}_page_for_write(value, key.index, heap);
      let page = ptrRead(pointer);
      ptrWrite(ptrOffset(page.values, (key.index as usize) % 32), element);
      page.mask = page.mask | ((1 as usize) << ((key.index as usize) % 32));
      ptrWrite(pointer, page);
      let state = ptrRead(value.state);
      if (key.index >= state.length) { state.length = key.index + 1; ptrWrite(value.state, state); }
      return element;
    }
    let pointer = ptrRead(value.state).properties;
    while (!ptrIsNull(pointer)) {
      const location = pointer as Ptr<${name}_property>;
      let property = ptrRead(location);
      if (${prefix}_native_string_equal(property.key, key.property)) { property.value = element; ptrWrite(location, property); return element; }
      pointer = property.next;
    }
    const property: ${name}_property = { key: key.property, value: element, next: ptrRead(value.state).properties };
    const location = ${prefix}_allocate(heap, sizeOf(property)) as Ptr<${name}_property>;
    ptrWrite(location, property);
    let state = ptrRead(value.state);
    state.properties = location as Ptr<u8>;
    ptrWrite(value.state, state);
    return element;
  });
}
fn ${name}_delete(value: ${name}, key: ${prefix}_array_key): ${prefix}_boolean_value {
  unsafe(() => {
    ${name}_require(value);
    if (key.numeric) {
      const pointer = ${name}_find_page(value, key.index);
      if (!ptrIsNull(pointer)) {
        let page = ptrRead(pointer);
        page.mask = page.mask & ~((1 as usize) << ((key.index as usize) % 32));
        ptrWrite(pointer, page);
      }
    } else {
      let state = ptrRead(value.state);
      let pointer = state.properties;
      let previous = nullPtr() as Ptr<${name}_property>;
      while (!ptrIsNull(pointer)) {
        const location = pointer as Ptr<${name}_property>;
        const property = ptrRead(location);
        if (${prefix}_native_string_equal(property.key, key.property)) {
          if (ptrIsNull(previous)) { state.properties = property.next; ptrWrite(value.state, state); }
          else { let before = ptrRead(previous); before.next = property.next; ptrWrite(previous, before); }
          break;
        }
        previous = location;
        pointer = property.next;
      }
    }
    return ${prefix}_boolean_box(true);
  });
}
fn ${name}_length(value: ${name}): ${prefix}_number_value {
  unsafe(() => { return ${prefix}_number_box(ptrRead(${name}_require(value).state).length); });
}
fn ${name}_prepare_length(value: ${name}): ${name}_length_reference {
  unsafe(() => { return { array: ${name}_require(value), previous: ${name}_length(value) }; });
}
fn ${name}_set_length(value: ${name}, length: ${prefix}_number_value): ${prefix}_number_value {
  unsafe(() => {
    ${name}_require(value);
    const next = ${prefix}_number_get(length);
    if (next < 0 || next > 4294967295 || next != ${prefix}_native_floor(next)) { ${prefix}_runtime_error("RangeError: invalid array length"); }
    let state = ptrRead(value.state);
    if (next < state.length) {
      for (let index: usize = 0; index < state.bucketCount; index++) {
        let pointer = ptrRead(ptrOffset(state.buckets, index));
        while (!ptrIsNull(pointer)) {
          const location = pointer as Ptr<${name}_page>;
          let page = ptrRead(location);
          if (page.start >= next) { page.mask = 0; }
          else if (page.start + 32 > next) { page.mask = page.mask & (((1 as usize) << ((next - page.start) as usize)) - 1); }
          ptrWrite(location, page);
          pointer = page.next;
        }
      }
    }
    if (next == 0) { state.length = 0; } else { state.length = next; }
    ptrWrite(value.state, state);
    return length;
  });
}
fn ${name}_pop(value: ${name}): ${element} {
  unsafe(() => {
    ${name}_require(value);
    const length = ptrRead(value.state).length;
    if (length == 0) { return ${missing}; }
    const key: ${prefix}_array_key = { numeric: true, index: length - 1, property: "" };
    const result = ${name}_get(value, key);
    ${name}_set_length(value, ${prefix}_number_box(length - 1));
    return result;
  });
}
fn ${name}_join(value: ${name}, separator: ${prefix}_string_value, heap: Ptr<${prefix}_heap>): ${prefix}_string_value {
  unsafe(() => {
    ${name}_require(value);
    let delimiter = ",";
    if (separator.state != 0) { delimiter = ${prefix}_string_text(separator); }
    return ${prefix}_join_array(${code}, value.state as Ptr<u8>, delimiter, heap);
  });
}
fn ${name}_text(value: ${name}, heap: Ptr<${prefix}_heap>): string {
  unsafe(() => {
    if (!value.defined) { return "undefined"; }
    return ${name}_join(value, ${prefix}_string_undefined(), heap).value;
  });
}
`;
}

function keyRuntime(prefix) {
  return `
type ${prefix}_array_key = { numeric: boolean; index: number; property: string; };
fn ${prefix}_array_key_number(value: ${prefix}_number_value): ${prefix}_array_key {
  unsafe(() => {
    if (value.defined && value.value >= 0 && value.value <= 4294967294 && value.value == ${prefix}_native_floor(value.value)) {
      return { numeric: true, index: value.value, property: "" };
    }
    return { numeric: false, index: 0, property: ${prefix}_number_text(value) };
  });
}
`;
}

module.exports = { arrayRuntime, keyRuntime };
