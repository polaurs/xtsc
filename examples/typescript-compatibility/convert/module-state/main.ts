import { count, initial, increment, snapshot } from "./index.js";
import * as state from "./state.js";

console.log(`before=${count}, initial=${initial}, snapshot=${snapshot}`);
increment();
console.log(`after=${count}, namespace=${state.count}, snapshot=${snapshot}`);
