type Point = { x: number; y: number; };

export function label(p: Point): string {
  return `point=${p.x + p.y}`;
}
