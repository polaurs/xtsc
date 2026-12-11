// Fixed-arity overload signatures narrow the number and string calls to
// concrete native signatures. Both calls enter the same implementation body,
// and each argument expression is evaluated exactly once.
let calls = 0;

function format(value: number): number;
function format(value: string): string;
function format(value: number | string): number | string {
  calls += 1;
  return value;
}

function argument(): number {
  console.log("argument");
  return 40;
}

console.log(format(argument()) + 2);
console.log(format("XTS"));
console.log(calls);
