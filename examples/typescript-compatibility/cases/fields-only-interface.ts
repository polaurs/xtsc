interface HasValue {
  value: number;
}

export function read(x: HasValue): number {
  return x.value;
}
