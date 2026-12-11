type Point = { x: number; };

export function result(): number {
  let a: Point = { x: 1 };
  let b: Point = a;
  b.x = 42;
  return a.x;
}
