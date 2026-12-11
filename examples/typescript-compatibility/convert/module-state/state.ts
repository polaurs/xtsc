console.log("state initialized");

export let count = 40;
export const initial = count;
export default count;

export function increment() {
  count += 2;
}
