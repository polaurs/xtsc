function joinRuntime(prefix, arrays) {
  if (arrays.size === 0) return '';
  const frame = `${prefix}_join_frame`;
  const chunk = `${prefix}_join_chunk`;
  const builder = `${prefix}_join_builder`;
  const definitions = [...arrays.values()];
  let source = `
type ${frame} = { code: u32; state: Ptr<u8>; parent: Ptr<u8>; index: number; length: number; separator: string; };
type ${chunk} = { next: Ptr<u8>; count: usize; parts: Ptr<string>; };
type ${builder} = { first: Ptr<u8>; last: Ptr<u8>; count: usize; length: usize; };

fn ${prefix}_join_enter(code: u32, state: Ptr<u8>, parent: Ptr<u8>, separator: string): Ptr<${frame}> {
  unsafe(() => {
    let length: number = 0;
    let found = false;
`;
  for (const [index, array] of definitions.entries()) {
    source += `
    if (code == ${index}) {
      const location = state as Ptr<${array.name}_state>;
      let value = ptrRead(location);
      if (value.joining || value.length == 0) { return nullPtr() as Ptr<${frame}>; }
      value.joining = true;
      ptrWrite(location, value);
      length = value.length;
      found = true;
    }
`;
  }
  source += `
    if (!found) { ${prefix}_runtime_error("invalid array stringification type"); }
    const initial: ${frame} = { code: code, state: state, parent: parent, index: 0, length: length, separator: separator };
    const pointer = ${prefix}_calloc(1, sizeOf(initial)) as Ptr<${frame}>;
    if (ptrIsNull(pointer)) { ${prefix}_runtime_error("cannot allocate array stringification frame"); }
    ptrWrite(pointer, initial);
    return pointer;
  });
}

fn ${prefix}_join_leave(value: ${frame}): void {
  unsafe(() => {
`;
  for (const [index, array] of definitions.entries()) {
    source += `
    if (value.code == ${index}) {
      const location = value.state as Ptr<${array.name}_state>;
      let state = ptrRead(location);
      state.joining = false;
      ptrWrite(location, state);
      return;
    }
`;
  }
  source += `
    ${prefix}_runtime_error("invalid array stringification type");
  });
}

fn ${prefix}_join_element(value: ${frame}): ${prefix}_dynamic_value {
  unsafe(() => {
    const key: ${prefix}_array_key = { numeric: true, index: value.index, property: "" };
`;
  for (const [index, array] of definitions.entries()) {
    const value = `${array.name}_get({ defined: true, identity: 0, state: value.state as Ptr<${array.name}_state> }, key)`;
    const conversion = array.nested ? `${prefix}_dynamic_from_${array.nested.name.slice(prefix.length + 1)}` : `${prefix}_dynamic_from_${array.kind}`;
    source += `
    if (value.code == ${index}) { return ${array.kind === 'dynamic' ? value : `${conversion}(${value})`}; }
`;
  }
  source += `
    ${prefix}_runtime_error("invalid array stringification type");
    return ${prefix}_dynamic_undefined();
  });
}

fn ${prefix}_join_append(output: Ptr<${builder}>, text: string): void {
  unsafe(() => {
    if (text.length == 0) { return; }
    let state = ptrRead(output);
    let location = state.last as Ptr<${chunk}>;
    if (ptrIsNull(location) || ptrRead(location).count == 32) {
      const initial: ${chunk} = { next: nullPtr(), count: 0, parts: ${prefix}_calloc(32, sizeOf(text)) as Ptr<string> };
      if (ptrIsNull(initial.parts)) { ${prefix}_runtime_error("cannot allocate array stringification fragments"); }
      const pointer = ${prefix}_calloc(1, sizeOf(initial)) as Ptr<${chunk}>;
      if (ptrIsNull(pointer)) { ${prefix}_runtime_error("cannot allocate array stringification chunk"); }
      ptrWrite(pointer, initial);
      if (ptrIsNull(location)) { state.first = pointer as Ptr<u8>; }
      else {
        let previous = ptrRead(location);
        previous.next = pointer as Ptr<u8>;
        ptrWrite(location, previous);
      }
      state.last = pointer as Ptr<u8>;
      location = pointer;
    }
    let current = ptrRead(location);
    ptrWrite(ptrOffset(current.parts, current.count), text);
    current.count++;
    ptrWrite(location, current);
    state.count++;
    state.length = state.length + text.length;
    ptrWrite(output, state);
  });
}

fn ${prefix}_join_finish(output: ${builder}, heap: Ptr<${prefix}_heap>): ${prefix}_string_value {
  unsafe(() => {
    if (output.count == 0) { return ${prefix}_string_box(""); }
    const parts = ${prefix}_calloc(output.count, sizeOf("")) as Ptr<string>;
    if (ptrIsNull(parts)) { ${prefix}_runtime_error("cannot allocate array stringification output"); }
    let offset: usize = 0;
    let pointer = output.first;
    while (!ptrIsNull(pointer)) {
      const current = ptrRead(pointer as Ptr<${chunk}>);
      for (let index: usize = 0; index < current.count; index++) {
        ptrWrite(ptrOffset(parts, offset), ptrRead(ptrOffset(current.parts, index)));
        offset++;
      }
      const previous = pointer;
      pointer = current.next;
      ${prefix}_free(current.parts as Ptr<u8>);
      ${prefix}_free(previous);
    }
    const buffer = ${prefix}_allocate(heap, output.length * 2);
    let result = "";
    ${prefix}_native_join(parts, output.count, buffer, addressOf(result));
    ${prefix}_free(parts as Ptr<u8>);
    return ${prefix}_string_box(result);
  });
}

fn ${prefix}_join_array(code: u32, state: Ptr<u8>, separator: string, heap: Ptr<${prefix}_heap>): ${prefix}_string_value {
  unsafe(() => {
    let output: ${builder} = { first: nullPtr(), last: nullPtr(), count: 0, length: 0 };
    let pointer = ${prefix}_join_enter(code, state, nullPtr(), separator);
    while (!ptrIsNull(pointer)) {
      let current = ptrRead(pointer);
      if (current.index == current.length) {
        ${prefix}_join_leave(current);
        const previous = pointer;
        pointer = current.parent as Ptr<${frame}>;
        ${prefix}_free(previous as Ptr<u8>);
        continue;
      }
      if (current.index != 0) { ${prefix}_join_append(addressOf(output), current.separator); }
      const element = ${prefix}_join_element(current);
      current.index = current.index + 1;
      ptrWrite(pointer, current);
      if (element.kind == "array") {
        const child = ${prefix}_join_enter(element.code, element.state, pointer as Ptr<u8>, ",");
        if (!ptrIsNull(child)) { pointer = child; }
      } else if (element.kind != "undefined") {
        ${prefix}_join_append(addressOf(output), ${prefix}_dynamic_text(element, heap));
      }
    }
    return ${prefix}_join_finish(output, heap);
  });
}
`;
  return source;
}

module.exports = { joinRuntime };
