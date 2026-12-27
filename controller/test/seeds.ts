// Shared seed replay helpers (no side effects): real recorded Laya answers + fixture registries.
import { existsSync, readFileSync } from "node:fs";
import { AppRegistry, normalize } from "../src/apps.ts";
import { type Decision, type DecisionContext, TurnEvent, decide } from "../src/decision.ts";

const ROOT = new URL("../../", import.meta.url).pathname;
export const seeds: any[] = !existsSync(ROOT + "data/decision_seeds.jsonl") ? [] : readFileSync(ROOT + "data/decision_seeds.jsonl", "utf8").trim().split("\n").map((l) => JSON.parse(l));
// LAYA_FIXTURE=<file> replays answers from another checkpoint (see training/laya/evaluate.py).
const fixture = process.env.LAYA_FIXTURE ?? new URL("./fixtures/laya_seed_answers.json", import.meta.url);
export const recorded = existsSync(fixture) ? JSON.parse(readFileSync(fixture, "utf8")).answers : null;

export function seedContext(input: any): DecisionContext {
  const apps = (input.fixture_apps ?? ["Notes", "Safari", "Calculator"]).map((name: string, i: number) =>
    ({ name, bundleId: `fixture.${i}`, path: `/fixture/${name}.app` }));
  const reg = new AppRegistry(apps, input.fixture_aliases ?? { browser: "Safari" });
  const projects = Object.fromEntries((input.fixture_projects ?? []).map((p: string) => [p, [`${p} project`]]));
  const workflows = Object.fromEntries((input.fixture_workflows ?? []).map((w: string) => [w, [w.replace(/_/g, " ")]]));
  return {
    appNames: reg.names(), projects, workflows, activeTask: input.active_task ?? null,
    earlyExecution: !!input.early_execution, alreadyExecuted: !!input.already_executed,
    resolveApp: (q) => reg.resolve(q),
  };
}

export function runSeed(seed: any, answers = recorded[seed.id]): Decision {
  const ev = TurnEvent.parse({ text: seed.input.text, is_final: seed.input.is_final ?? true,
    stable_prefix: !!seed.input.stable_prefix, utterance_id: seed.input.utterance_id });
  return decide(ev, answers, seedContext(seed.input));
}

export function matches(seed: any, d: Decision): boolean {
  const e = seed.expected;
  if (d.outcome !== e.outcome) return false;
  if (e.outcome !== "execute") return true;
  if (d.candidate?.tool !== e.tool) return false;
  const a = e.arguments ?? {}, got = d.candidate!.args;
  if (a.app_alias) return normalize(String(got.app)) === normalize(a.app_alias === "browser" ? "Safari" : a.app_alias);
  if ("percent" in a) return got.percent === a.percent;
  if (a.url) return String(got.url).replace(/\/$/, "") === a.url.replace(/\/$/, "");
  if (a.project_id ?? a.project) return got.project === (a.project_id ?? a.project);
  if (a.workflow_id ?? a.workflow) return got.workflow === (a.workflow_id ?? a.workflow);
  return true;
}

export const isFalseAction = (seed: any, d: Decision) => d.outcome === "execute" && !matches(seed, d);
