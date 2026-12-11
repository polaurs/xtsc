function scalarRuntime(prefix) {
  const n = `${prefix}_number_value`;
  const s = `${prefix}_string_value`;
  const b = `${prefix}_boolean_value`;
  let source = `
type ${n} = { defined: boolean; value: number; };
type ${s} = { state: u8; value: string; };
type ${b} = { defined: boolean; value: boolean; };
type ${prefix}_undefined_value = { defined: boolean; };
type ${prefix}_function_value = { defined: boolean; value: ${prefix}_closure; };
declare fn ${prefix}_native_fmod(left: number, right: number): number from "fmod";
declare fn ${prefix}_native_floor(value: number): number from "floor";
declare fn ${prefix}_native_string_equal(left: string, right: string): boolean;
declare fn ${prefix}_native_join(parts: Ptr<string>, count: usize, buffer: Ptr<u8>, result: Ptr<string>): void;
declare fn ${prefix}_native_to_number(value: string): number;
declare fn ${prefix}_runtime_error(message: string): void;

fn ${prefix}_number_box(value: number): ${n} { return { defined: true, value: value }; }
fn ${prefix}_number_undefined(): ${n} { return { defined: false, value: 0 }; }
fn ${prefix}_number_get(value: ${n}): number { if (!value.defined) { return 0 / 0; } return value.value; }
fn ${prefix}_number_is_undefined(value: ${n}): boolean { return !value.defined; }
fn ${prefix}_number_truth(value: ${n}): boolean { return value.defined && value.value != 0 && value.value == value.value; }
fn ${prefix}_number_text(value: ${n}): string { if (!value.defined) { return "undefined"; } return value.value.toString(); }
fn ${prefix}_number_log(value: ${n}): string {
  if (value.defined && value.value == 0 && 1 / value.value < 0) { return "-0"; }
  return ${prefix}_number_text(value);
}
fn ${prefix}_number_typeof(value: ${n}): string { if (!value.defined) { return "undefined"; } return "number"; }
fn ${prefix}_number_equal(left: ${n}, right: ${n}): boolean {
  if (!left.defined || !right.defined) { return left.defined == right.defined; }
  return left.value == right.value;
}
fn ${prefix}_number_to_string(value: ${n}): ${s} {
  unsafe(() => { if (!value.defined) { ${prefix}_runtime_error("TypeError: number value is undefined"); } });
  return ${prefix}_string_box(value.value.toString());
}
fn ${prefix}_string_box(value: string): ${s} { return { state: 1, value: value }; }
fn ${prefix}_string_undefined(): ${s} { return { state: 0, value: "" }; }
fn ${prefix}_string_is_undefined(value: ${s}): boolean { return value.state == 0; }
fn ${prefix}_string_nan(): ${s} { return { state: 2, value: "" }; }
fn ${prefix}_string_truth(value: ${s}): boolean { return value.state == 1 && value.value.length != 0; }
fn ${prefix}_string_text(value: ${s}): string {
  if (value.state == 0) { return "undefined"; }
  if (value.state == 2) { return "NaN"; }
  return value.value;
}
fn ${prefix}_string_typeof(value: ${s}): string {
  if (value.state == 0) { return "undefined"; }
  if (value.state == 2) { return "number"; }
  return "string";
}
fn ${prefix}_string_equal(left: ${s}, right: ${s}): boolean {
  if (left.state == 0 || right.state == 0) { return left.state == right.state; }
  if (left.state != 1 || right.state != 1) { return false; }
  unsafe(() => { return ${prefix}_native_string_equal(left.value, right.value); });
}
fn ${prefix}_string_to_string(value: ${s}): ${s} {
  unsafe(() => { if (value.state == 0) { ${prefix}_runtime_error("TypeError: string value is undefined"); } });
  return ${prefix}_string_box(${prefix}_string_text(value));
}
fn ${prefix}_string_length(value: ${s}): ${n} {
  unsafe(() => { if (value.state == 0) { ${prefix}_runtime_error("TypeError: string value is undefined"); } });
  if (value.state == 2) { return ${prefix}_number_undefined(); }
  let length = value.value.length;
  let total: number = 0;
  let place: number = 1;
  while (length != 0) {
    if (length % 2 != 0) { total = total + place; }
    length = length / 2;
    place = place * 2;
  }
  return ${prefix}_number_box(total);
}
fn ${prefix}_boolean_box(value: boolean): ${b} { return { defined: true, value: value }; }
fn ${prefix}_boolean_undefined(): ${b} { return { defined: false, value: false }; }
fn ${prefix}_boolean_is_undefined(value: ${b}): boolean { return !value.defined; }
fn ${prefix}_boolean_truth(value: ${b}): boolean { return value.defined && value.value; }
fn ${prefix}_boolean_text(value: ${b}): string { if (!value.defined) { return "undefined"; } return value.value.toString(); }
fn ${prefix}_boolean_typeof(value: ${b}): string { if (!value.defined) { return "undefined"; } return "boolean"; }
fn ${prefix}_boolean_equal(left: ${b}, right: ${b}): boolean {
  if (!left.defined || !right.defined) { return left.defined == right.defined; }
  return left.value == right.value;
}
fn ${prefix}_boolean_to_string(value: ${b}): ${s} {
  unsafe(() => { if (!value.defined) { ${prefix}_runtime_error("TypeError: boolean value is undefined"); } });
  return ${prefix}_string_box(value.value.toString());
}
fn ${prefix}_undefined_undefined(): ${prefix}_undefined_value { return { defined: false }; }
fn ${prefix}_undefined_is_undefined(value: ${prefix}_undefined_value): boolean { return true; }
fn ${prefix}_undefined_equal(left: ${prefix}_undefined_value, right: ${prefix}_undefined_value): boolean { return true; }
fn ${prefix}_undefined_truth(value: ${prefix}_undefined_value): boolean { return false; }
fn ${prefix}_undefined_text(value: ${prefix}_undefined_value): string { return "undefined"; }
fn ${prefix}_undefined_typeof(value: ${prefix}_undefined_value): string { return "undefined"; }
fn ${prefix}_function_box(value: ${prefix}_closure): ${prefix}_function_value { return { defined: true, value: value }; }
fn ${prefix}_function_undefined(): ${prefix}_function_value {
  unsafe(() => { return { defined: false, value: { code: 0, environment: nullPtr(), identity: 0 } }; });
}
fn ${prefix}_function_is_undefined(value: ${prefix}_function_value): boolean { return !value.defined; }
fn ${prefix}_function_get(value: ${prefix}_function_value): ${prefix}_closure {
  unsafe(() => { if (!value.defined) { ${prefix}_runtime_error("TypeError: function value is undefined"); } });
  return value.value;
}
fn ${prefix}_function_truth(value: ${prefix}_function_value): boolean { return value.defined; }
fn ${prefix}_function_typeof(value: ${prefix}_function_value): string { if (!value.defined) { return "undefined"; } return "function"; }
fn ${prefix}_function_equal(left: ${prefix}_function_value, right: ${prefix}_function_value): boolean {
  if (!left.defined || !right.defined) { return left.defined == right.defined; }
  return left.value.code == right.value.code && left.value.identity == right.value.identity;
}
`;
  const arithmetic = { add: '+', subtract: '-', multiply: '*', divide: '/' };
  for (const kind of ['number', 'string', 'boolean', 'function']) {
    source += `
fn ${prefix}_${kind}_equal_undefined(left: ${prefix}_${kind}_value, right: ${prefix}_undefined_value): boolean {
  unsafe(() => { return ${prefix}_${kind}_is_undefined(left); });
}
fn ${prefix}_undefined_equal_${kind}(left: ${prefix}_undefined_value, right: ${prefix}_${kind}_value): boolean {
  unsafe(() => { return ${prefix}_${kind}_is_undefined(right); });
}
`;
  }
  for (const [name, operator] of Object.entries(arithmetic)) {
    source += `
fn ${prefix}_number_${name}(left: ${n}, right: ${n}): ${n} {
  return ${prefix}_number_box(${prefix}_number_get(left) ${operator} ${prefix}_number_get(right));
}
`;
  }
  source += `
fn ${prefix}_number_remainder(left: ${n}, right: ${n}): ${n} {
  unsafe(() => { return ${prefix}_number_box(${prefix}_native_fmod(${prefix}_number_get(left), ${prefix}_number_get(right))); });
}
`;
  const comparisons = { less: '<', less_equal: '<=', greater: '>', greater_equal: '>=' };
  for (const [name, operator] of Object.entries(comparisons)) {
    source += `
fn ${prefix}_number_${name}(left: ${n}, right: ${n}): boolean {
  return ${prefix}_number_get(left) ${operator} ${prefix}_number_get(right);
}
`;
  }
  for (const left of ['number', 'string', 'boolean', 'undefined']) {
    for (const right of ['number', 'string', 'boolean', 'undefined']) {
      if (left !== 'string' && right !== 'string') continue;
      const leftType = `${prefix}_${left}_value`;
      const rightType = `${prefix}_${right}_value`;
      const hasString = [left === 'string' && 'left.state == 1', right === 'string' && 'right.state == 1'].filter(Boolean).join(' || ');
      source += `
fn ${prefix}_add_${left}_${right}(left: ${leftType}, right: ${rightType}): ${s} {
  if (${hasString}) { return ${prefix}_string_box(${prefix}_${left}_text(left) + ${prefix}_${right}_text(right)); }
  return ${prefix}_string_nan();
}
`;
    }
  }
  return source;
}

module.exports = { scalarRuntime };
