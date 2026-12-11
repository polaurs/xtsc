const values = [20, 21];
const alias = values;
alias.push(22);

const doubled = values.map(value => value * 2);
console.log(`mapped=${doubled.join(",")}`);
delete doubled[1];
console.log(`holes=${doubled.join(",")}`);
console.log(`missing=${doubled[1] === undefined}`);
console.log(`total=${values.reduce((total, value) => total + value, 0)}`);

const text = ["XTS", "数组"];
console.log(text.join(" | "));
