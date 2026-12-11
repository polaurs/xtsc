
function oc(value: number) {
  const map = new Map<string, number>();
  for (let j = 0; j < 100; j = j + 1) {
    map.set(j.toString(), value);
  }
}

function main(): void {
  for (let i = 0; i < 500000; i = i + 1) {
    oc(i);
  }
}

main()