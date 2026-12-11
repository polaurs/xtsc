class Counter {
  value: number = 0;

  tick(): number {
    return ++this.value;
  }
}

export function result(): number {
  const counter = new Counter();
  return counter.tick();
}
