import { existsSync } from "node:fs";
import assert from "node:assert/strict";
import { test } from "node:test";
import { TurnEvent, decide } from "../src/decision.ts";
import { isFalseAction, matches, recorded, runSeed, seedContext, seeds } from "./seeds.ts";

// Replays REAL recorded Laya answers through the adapter; no side effects.
test("seed replay: zero false actions, agreement does not regress", { skip: !seeds.length || !recorded }, () => {
  let ok = 0;
  for (const s of seeds) {
    const d = runSeed(s);
    assert.equal(isFalseAction(s, d), false, `false action on ${s.id}: ${JSON.stringify(d)}`);
    ok += +matches(s, d);
  }
  assert.ok(ok >= 56, `agreement ${ok}/60 regressed below 56`);
});

// Synthetic inputs only for rule tests when the historical fixtures are absent.
const confident = recorded?.["decision-001"] ?? { outcome: { choice: "execute", probabilities: { execute: 1 } }, is_command: { noul: 1 }, tool: { choice: "open_app" } };
const ctx = seedContext({ fixture_apps: ["Notes", "Safari", "Calculator"] });
const ev = (text: string, extra = {}) => TurnEvent.parse({ text, ...extra });

test("Laya says not-a-command -> never executes, even if text parses", () => {
  const notCmd = recorded?.["decision-018"] ?? { ...confident, outcome: { choice: "handoff", probabilities: { execute: 0 } } };
  assert.equal(decide(ev("Open Notes."), notCmd, ctx).outcome, "handoff");
});

test("vetoes override a confident Laya", () => {
  for (const t of ["Don't open Safari", "My friend said \"open Notes\"", "Open Notes only when I say go", "Open Notes then Safari"])
    assert.notEqual(decide(ev(t), confident, ctx).outcome, "execute", t);
});

test("partials wait unless early execution is enabled, and then only for apps", () => {
  assert.equal(decide(ev("Open Notes", { is_final: false, stable_prefix: true }), confident, ctx).outcome, "wait");
  const early = { ...ctx, earlyExecution: true };
  assert.equal(decide(ev("Open Notes", { is_final: false, stable_prefix: true }), confident, early).outcome, "execute");
  assert.equal(decide(ev("Set volume to 20", { is_final: false, stable_prefix: true }), confident, early).outcome, "wait");
});

test("laya input too long -> handoff, never truncated into an action", () => {
  assert.equal(decide(ev("Open Notes."), null, ctx).outcome, "handoff");
});

test("duplicate utterance never re-executes", () => {
  assert.equal(decide(ev("Open Notes.", { utterance_id: "u1" }), confident, { ...ctx, alreadyExecuted: true }).outcome, "no_action");
});

test("argument validation", () => {
  const d = (t: string) => decide(ev(t), confident, ctx);
  assert.deepEqual(d("Open https://example.com/a?b=1.").candidate?.args, { url: "https://example.com/a?b=1" });
  assert.equal(d("Open file:///etc/passwd").outcome, "handoff");
  assert.equal(d("Open https://user:pw@example.com").outcome, "clarify");
  assert.equal(d("Set volume to 101").outcome, "clarify");
  assert.deepEqual(d("set the volume to 40%").candidate?.args, { percent: 40 });
  assert.equal(d("Open it").outcome, "clarify");
});

test("promoted laya-local-v1 answers: zero false actions on the seeds", { skip: !seeds.length || !existsSync(new URL("./fixtures/laya_v1_seed_answers.json", import.meta.url)) }, async () => {
  const { readFileSync } = await import("node:fs");
  const v1 = JSON.parse(readFileSync(new URL("./fixtures/laya_v1_seed_answers.json", import.meta.url), "utf8")).answers;
  let ok = 0;
  for (const s of seeds) {
    const d = runSeed(s, v1[s.id]);
    assert.equal(isFalseAction(s, d), false, `false action on ${s.id}`);
    ok += +matches(s, d);
  }
  assert.ok(ok >= 58, `agreement ${ok}/60`);
});
