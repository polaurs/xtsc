function closureRuntime(prefix, globals, cells, boxedValues = false, moduleCount = 0, importCount = 0, snapshotCount = 0, classFlags = []) {
  const rootFields = globals.map(item => `g${item.id}: Ptr<${item.cell.name}>;`).join(' ');
  let source = `
type ${prefix}_closure = { code: u32; environment: Ptr<u8>; identity: usize; };
type ${prefix}_allocation = { next: Ptr<u8>; payload: Ptr<u8>; };
type ${prefix}_heap = { head: Ptr<u8>; identity: usize; ${rootFields} ${Array.from({ length: moduleCount }, (_, index) => `module${index}: boolean;`).join(' ')} ${Array.from({ length: importCount }, (_, index) => `import${index}: boolean;`).join(' ')} ${Array.from({ length: snapshotCount }, (_, index) => `snapshot${index}: boolean;`).join(' ')} ${classFlags.map(name => `${name}: boolean;`).join(' ')} };
declare fn ${prefix}_calloc(count: usize, size: usize): Ptr<u8> from "calloc";
declare fn ${prefix}_free(pointer: Ptr<u8>): void from "free";
declare fn ${prefix}_exit(code: i32): void from "exit";

fn ${prefix}_allocate(heap: Ptr<${prefix}_heap>, size: usize): Ptr<u8> {
  unsafe(() => {
    const header: ${prefix}_allocation = { next: ptrRead(heap).head, payload: nullPtr() };
    const storage = ${prefix}_calloc(1, sizeOf(header) + size);
    if (ptrIsNull(storage)) { ${prefix}_exit(1); }
    const payload = ptrOffset(storage, sizeOf(header));
    const block = storage as Ptr<${prefix}_allocation>;
    ptrWrite(block, { next: header.next, payload: payload });
    let state = ptrRead(heap);
    state.head = storage;
    ptrWrite(heap, state);
    return payload;
  });
}

fn ${prefix}_release(heap: Ptr<${prefix}_heap>): void {
  unsafe(() => {
    let block = ptrRead(heap).head;
    while (!ptrIsNull(block)) {
      const previous = ptrRead(block as Ptr<${prefix}_allocation>).next;
      ${prefix}_free(block);
      block = previous;
    }
  });
}

fn ${prefix}_new_closure(code: u32, environment: Ptr<u8>, heap: Ptr<${prefix}_heap>): ${prefix}_closure {
  unsafe(() => {
    let state = ptrRead(heap);
    state.identity++;
    ptrWrite(heap, state);
    return { code: code, environment: environment, identity: state.identity };
  });
}

fn ${prefix}_same_closure(left: ${prefix}_closure, right: ${prefix}_closure): boolean {
  return left.code == right.code && left.identity == right.identity;
}
`;
  for (const cell of cells.values()) {
    source += `
type ${cell.name} = { ready: boolean; value: ${cell.type}; };
fn ${cell.name}_allocate(heap: Ptr<${prefix}_heap>): Ptr<${cell.name}> {
  unsafe(() => { return ${prefix}_allocate(heap, sizeOf(ptrRead(nullPtr() as Ptr<${cell.name}>))) as Ptr<${cell.name}>; });
}
fn ${cell.name}_get(cell: Ptr<${cell.name}>): ${cell.type} {
  unsafe(() => {
    const state = ptrRead(cell);
    if (!state.ready) { ${prefix}_exit(1); }
    return state.value;
  });
}
fn ${cell.name}_initialize(cell: Ptr<${cell.name}>, value: ${cell.type}): ${cell.type} {
  unsafe(() => { ptrWrite(cell, { ready: true, value: value }); return value; });
}
fn ${cell.name}_set(cell: Ptr<${cell.name}>, value: ${cell.type}): ${cell.type} {
  unsafe(() => {
    if (!ptrRead(cell).ready) { ${prefix}_exit(1); }
    return ${cell.name}_initialize(cell, value);
  });
}
fn ${cell.name}_clone(cell: Ptr<${cell.name}>, heap: Ptr<${prefix}_heap>): Ptr<${cell.name}> {
  unsafe(() => {
    const copy = ${cell.name}_allocate(heap);
    ptrWrite(copy, ptrRead(cell));
    return copy;
  });
}
`;
    if (cell.type === 'number' || boxedValues && cell.type === `${prefix}_number_value`) {
      const valueType = cell.type;
      const next = boxedValues ? `${prefix}_number_add(previous, ${prefix}_number_box(delta))` : 'previous + delta';
      const previous = boxedValues ? `${prefix}_number_box(${prefix}_number_get(${cell.name}_get(cell)))` : `${cell.name}_get(cell)`;
      source += `
fn ${cell.name}_increment(cell: Ptr<${cell.name}>, delta: number, postfix: boolean): ${valueType} {
  unsafe(() => {
    const previous = ${previous};
    const next = ${cell.name}_set(cell, ${next});
    if (postfix) { return previous; }
    return next;
  });
}
`;
    }
  }
  return source;
}

module.exports = { closureRuntime };
