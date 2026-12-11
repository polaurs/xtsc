import { total } from "./math.js";

function main() {
  const answer = Math.max(total(6) * 2, 40);
  console.log(`answer=${answer}`);
  console.log("remainder", -8 % 3);
}

main();
