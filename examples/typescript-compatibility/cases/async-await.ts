export async function result(): Promise<number> {
  return await Promise.resolve(42);
}
