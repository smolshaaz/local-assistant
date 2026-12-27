import { recorded, isFalseAction, matches, runSeed, seeds } from "./seeds.ts";
if (!seeds.length || !recorded) throw new Error("Historical seed data and recorded Laya answers are required for replay.");
let ok = 0, falseActions = 0;
for (const s of seeds) {
  const d = runSeed(s); const m = matches(s, d); ok += +m; falseActions += +isFalseAction(s, d);
  if (!m) console.log(`MISS ${s.id} ${JSON.stringify(s.input.text)} expected=${s.expected.outcome} got=${d.outcome} (${d.reason}) ${d.candidate ? JSON.stringify(d.candidate.args) : ""}`);
}
console.log(`adapter agreement ${ok}/${seeds.length}, false actions ${falseActions}`);

