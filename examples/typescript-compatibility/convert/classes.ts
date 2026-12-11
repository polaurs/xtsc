class Counter {
  value: number;

  constructor(value: number) {
    this.value = value;
  }

  tick(): number {
    return ++this.value;
  }
}

function sameCounter(value: Counter): Counter {
  return value;
}

const first = new Counter(41);
const alias = sameCounter(first);
const other = new Counter(41);

alias.tick();
console.log(first.value, other.value);
console.log(first === alias, first === other);
