export interface Item {
  value: number;
}

export default function identity<T>(value: T): T {
  return value;
}

export function make(value: number): Item {
  return { value };
}
