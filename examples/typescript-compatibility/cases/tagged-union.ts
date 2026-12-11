type Outcome = { kind: "ok"; value: number; } | { kind: "error"; };

export function result(o: Outcome): number {
  if (o.kind === "ok") {
    return o.value;
  }
  return 0;
}
