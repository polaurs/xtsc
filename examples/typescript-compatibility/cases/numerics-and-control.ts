export function result(n: number): number {
  let total = 0;
  for (let i: number = 0; i <= n; i++) {
    total = total + i;
  }
  return total * 2;
}
