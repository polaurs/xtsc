type Counter = () => number;

function counter(start: number): Counter {
  let value = start;
  return () => {
    value += 1;
    return value;
  };
}

function apply(value: number, transform: (value: number) => number): number {
  return transform(value);
}

const next = counter(40);
console.log(`counter=${next()},${next()}`);
console.log(`callback=${apply(21, value => value * 2)}`);

let first: Counter = () => -1;
for (let i = 0; i < 3; i++) {
  if (i === 0) first = () => i;
}
console.log(`iteration=${first()}`);
