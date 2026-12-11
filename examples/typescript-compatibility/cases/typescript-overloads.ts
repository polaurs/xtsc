export function result(value: number): number;
export function result(value: string): string;
export function result(value: number | string): number | string {
  return value;
}
