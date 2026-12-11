function dynamicRuntime(prefix, arrays) {
  const type = `${prefix}_dynamic_value`;
  let source = `
type ${type} = { kind: "undefined"; }
  | { kind: "number"; value: number; }
  | { kind: "string"; value: string; }
  | { kind: "boolean"; value: boolean; }
  | { kind: "function"; value: ${prefix}_closure; }
  | { kind: "array"; code: u32; identity: usize; state: Ptr<u8>; };
fn ${prefix}_dynamic_undefined(): ${type} { return { kind: "undefined" }; }
fn ${prefix}_dynamic_is_undefined(value: ${type}): boolean { return value.kind == "undefined"; }
fn ${prefix}_dynamic_from_undefined(value: ${prefix}_undefined_value): ${type} { return { kind: "undefined" }; }
fn ${prefix}_dynamic_from_number(value: ${prefix}_number_value): ${type} {
  if (!value.defined) { return { kind: "undefined" }; }
  return { kind: "number", value: value.value };
}
fn ${prefix}_dynamic_from_string(value: ${prefix}_string_value): ${type} {
  if (value.state == 0) { return { kind: "undefined" }; }
  if (value.state == 2) { return { kind: "number", value: 0 / 0 }; }
  return { kind: "string", value: value.value };
}
fn ${prefix}_dynamic_from_boolean(value: ${prefix}_boolean_value): ${type} {
  if (!value.defined) { return { kind: "undefined" }; }
  return { kind: "boolean", value: value.value };
}
fn ${prefix}_dynamic_from_function(value: ${prefix}_function_value): ${type} {
  if (!value.defined) { return { kind: "undefined" }; }
  return { kind: "function", value: value.value };
}
fn ${prefix}_dynamic_truth(value: ${type}): boolean {
  if (value.kind == "number") { return value.value != 0 && value.value == value.value; }
  if (value.kind == "string") { return value.value.length != 0; }
  if (value.kind == "boolean") { return value.value; }
  return value.kind == "array" || value.kind == "function";
}
fn ${prefix}_dynamic_typeof(value: ${type}): string {
  if (value.kind == "number") { return "number"; }
  if (value.kind == "string") { return "string"; }
  if (value.kind == "boolean") { return "boolean"; }
  if (value.kind == "array") { return "object"; }
  if (value.kind == "function") { return "function"; }
  return "undefined";
}
fn ${prefix}_dynamic_equal(left: ${type}, right: ${type}): boolean {
  unsafe(() => {
    if (left.kind == "number") { if (right.kind == "number") { return left.value == right.value; } return false; }
    if (left.kind == "string") { if (right.kind == "string") { return ${prefix}_native_string_equal(left.value, right.value); } return false; }
    if (left.kind == "boolean") { if (right.kind == "boolean") { return left.value == right.value; } return false; }
    if (left.kind == "array") { if (right.kind == "array") { return left.identity == right.identity; } return false; }
    if (left.kind == "function") { if (right.kind == "function") { return left.value.code == right.value.code && left.value.identity == right.value.identity; } return false; }
    return right.kind == "undefined";
  });
}
fn ${prefix}_dynamic_loose_equal(left: ${type}, right: ${type}, heap: Ptr<${prefix}_heap>): boolean {
  unsafe(() => {
    if (left.kind == "undefined" || right.kind == "undefined") { return left.kind == "undefined" && right.kind == "undefined"; }
    if (left.kind == "function") {
      if (right.kind == "function") { return ${prefix}_dynamic_equal(left, right); }
      if (right.kind == "string") { ${prefix}_runtime_error("function-to-string coercion is not implemented"); }
      return false;
    }
    if (right.kind == "function") { return ${prefix}_dynamic_loose_equal(right, left, heap); }
    if (left.kind == "array") {
      if (right.kind == "array") { return left.identity == right.identity; }
      return ${prefix}_dynamic_loose_equal({ kind: "string", value: ${prefix}_dynamic_text(left, heap) }, right, heap);
    }
    if (right.kind == "array") { return ${prefix}_dynamic_loose_equal(right, left, heap); }
    if (left.kind == "boolean") {
      let number: number = 0;
      if (left.value) { number = 1; }
      return ${prefix}_dynamic_loose_equal({ kind: "number", value: number }, right, heap);
    }
    if (right.kind == "boolean") { return ${prefix}_dynamic_loose_equal(right, left, heap); }
    if (left.kind == "number") {
      if (right.kind == "number") { return left.value == right.value; }
      if (right.kind == "string") { return left.value == ${prefix}_native_to_number(right.value); }
      return false;
    }
    if (left.kind == "string") {
      if (right.kind == "string") { return ${prefix}_native_string_equal(left.value, right.value); }
      if (right.kind == "number") { return right.value == ${prefix}_native_to_number(left.value); }
      return false;
    }
    return ${prefix}_dynamic_equal(left, right);
  });
}
fn ${prefix}_dynamic_text(value: ${type}, heap: Ptr<${prefix}_heap>): string {
  unsafe(() => {
    if (value.kind == "number") { return value.value.toString(); }
    if (value.kind == "string") { return value.value; }
    if (value.kind == "boolean") { return value.value.toString(); }
    if (value.kind == "array") {
      ${[...arrays.values()].map((array, index) => `if (value.code == ${index}) { return ${array.name}_text({ defined: true, identity: value.identity, state: value.state as Ptr<${array.name}_state> }, heap); }`).join('\n      ')}
      ${prefix}_exit(1);
    }
    if (value.kind == "function") { ${prefix}_runtime_error("function-to-string coercion is not implemented"); }
    return "undefined";
  });
}
fn ${prefix}_dynamic_log(value: ${type}, heap: Ptr<${prefix}_heap>): string {
  if (value.kind == "number") { if (value.value == 0 && 1 / value.value < 0) { return "-0"; } }
  unsafe(() => { return ${prefix}_dynamic_text(value, heap); });
}
`;
  for (const [index, array] of [...arrays.values()].entries()) {
    source += `
fn ${prefix}_dynamic_from_${array.name.slice(prefix.length + 1)}(value: ${array.name}): ${type} {
  unsafe(() => {
    if (!value.defined) { return { kind: "undefined" }; }
    return { kind: "array", code: ${index}, identity: value.identity, state: value.state as Ptr<u8> };
  });
}
`;
  }
  for (const kind of ['number', 'string', 'boolean', 'function', 'undefined', ...[...arrays.values()].map(array => array.name.slice(prefix.length + 1))]) {
    const other = kind.startsWith('array') ? `${prefix}_${kind}` : `${prefix}_${kind}_value`;
    for (const reverse of [false, true]) {
      const name = reverse ? `${prefix}_${kind}_equal_dynamic` : `${prefix}_dynamic_equal_${kind}`;
      source += `
fn ${name}(left: ${reverse ? other : type}, right: ${reverse ? type : other}): boolean {
  unsafe(() => { return ${prefix}_dynamic_equal(${reverse ? `${prefix}_dynamic_from_${kind}(left), right` : `left, ${prefix}_dynamic_from_${kind}(right)`}); });
}
`;
    }
  }
  for (const reverse of [false, true]) {
    source += `
fn ${prefix}_add_${reverse ? 'string_dynamic' : 'dynamic_string'}(left: ${reverse ? `${prefix}_string_value` : type}, right: ${reverse ? type : `${prefix}_string_value`}, heap: Ptr<${prefix}_heap>): ${prefix}_string_value {
  unsafe(() => {
    if (${reverse ? 'left.state == 1 || right.kind == "string"' : 'left.kind == "string" || right.state == 1'}) {
      return ${prefix}_string_box(${reverse ? `${prefix}_string_text(left) + ${prefix}_dynamic_text(right, heap)` : `${prefix}_dynamic_text(left, heap) + ${prefix}_string_text(right)`});
    }
    return ${prefix}_string_nan();
  });
}
`;
  }
  return source;
}

module.exports = { dynamicRuntime };
