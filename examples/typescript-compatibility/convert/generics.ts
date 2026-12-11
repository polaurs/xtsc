import identity, { make as build } from "./modules/index.js";
import * as types from "./modules/index.js";

const item: types.Item = identity(build(42));
console.log(`record=${item.value}`);
console.log(identity("XTS"));
console.log(identity(true));
