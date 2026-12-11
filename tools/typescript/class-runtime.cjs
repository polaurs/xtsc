function classRuntime(prefix, classes) {
  let source = '';
  for (const { name, ready, fields, typeofUsed } of classes.values()) {
    const valueType = field => `${prefix}_${field.kind}_value`;
    source += `
type ${name} = { identity: usize; ${fields.map(field => `${field.field}: ${valueType(field)};`).join(' ')} };
fn ${name}_initialize(heap: Ptr<${prefix}_heap>): void {
  unsafe(() => { let state = ptrRead(heap); state.${ready} = true; ptrWrite(heap, state); });
}
fn ${name}_require(heap: Ptr<${prefix}_heap>): Ptr<${prefix}_heap> {
  unsafe(() => {
    if (!ptrRead(heap).${ready}) { ${prefix}_runtime_error("ReferenceError: class binding is uninitialized"); }
    return heap;
  });
}
fn ${name}_allocate(heap: Ptr<${prefix}_heap>): Ptr<${name}> {
  unsafe(() => {
    let state = ptrRead(heap);
    state.identity++;
    ptrWrite(heap, state);
    const initial: ${name} = { identity: state.identity${fields.map(field => `, ${field.field}: ${prefix}_${field.kind}_undefined()`).join('')} };
    const storage = ${prefix}_allocate(heap, sizeOf(initial)) as Ptr<${name}>;
    ptrWrite(storage, initial);
    return storage;
  });
}
`;
    if (typeofUsed) source += `
fn ${name}_typeof(instance: Ptr<${name}>): ${prefix}_string_value { return ${prefix}_string_box("object"); }
`;
    for (const field of fields) {
      if (field.read) source += `
fn ${field.name}_get(instance: Ptr<${name}>): ${valueType(field)} {
  unsafe(() => { return ptrRead(instance).${field.field}; });
}
`;
      if (field.write) source += `
fn ${field.name}_set(instance: Ptr<${name}>, value: ${valueType(field)}): ${valueType(field)} {
  unsafe(() => {
    let state = ptrRead(instance);
    state.${field.field} = value;
    ptrWrite(instance, state);
    return value;
  });
}
`;
      if (field.increment) source += `
fn ${field.name}_increment(instance: Ptr<${name}>, delta: number, postfix: boolean): ${valueType(field)} {
  unsafe(() => {
    const previous = ${prefix}_number_box(${prefix}_number_get(${field.name}_get(instance)));
    const next = ${field.name}_set(instance, ${prefix}_number_add(previous, ${prefix}_number_box(delta)));
    if (postfix) { return previous; }
    return next;
  });
}
`;
      if (!field.updates?.size) continue;
      source += `
type ${field.name}_reference = { instance: Ptr<${name}>; previous: ${valueType(field)}; };
fn ${field.name}_prepare(instance: Ptr<${name}>): ${field.name}_reference {
  unsafe(() => { return { instance: instance, previous: ${field.name}_get(instance) }; });
}
`;
      for (const update of field.updates) {
        source += `
fn ${field.name}_${update}(reference: ${field.name}_reference, value: ${valueType(field)}): ${valueType(field)} {
  unsafe(() => { return ${field.name}_set(reference.instance, ${prefix}_number_${update}(reference.previous, value)); });
}
`;
      }
    }
  }
  return source;
}

module.exports = { classRuntime };
