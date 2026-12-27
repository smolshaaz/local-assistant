// Laya -> controller contract adapter.
// Laya's native output is per-question probabilities; this maps them, together with
// deterministic vetoes/extraction, to exactly one of our six outcomes.
import { z } from "zod";
import type { Resolution } from "./apps.ts";
import {
  type Candidate, type ExtractContext, extract, isCancelPhrase, isCompound, isDiscussion,
  isNegated, isSelfRetracted,
} from "./extract.ts";

export const Outcome = z.enum(["execute", "handoff", "clarify", "wait", "no_action", "cancel"]);
export type Outcome = z.infer<typeof Outcome>;

export const TurnEvent = z.object({
  text: z.string().min(1).max(2000),
  source: z.enum(["owner_typed", "owner_voice", "owner"]).default("owner_typed"),
  is_final: z.boolean().default(true),
  utterance_id: z.string().max(100).optional(),
  stable_prefix: z.boolean().default(false),
});
export type TurnEvent = z.infer<typeof TurnEvent>;

const Noul = z.object({ noul: z.number(), confidence: z.number() });
const Choice = z.object({ choice: z.string(), confidence: z.number(), probabilities: z.record(z.string(), z.number()) });
export const LayaAnswers = z.object({ outcome: Choice, is_command: Noul, tool: Choice });
export type LayaAnswers = z.infer<typeof LayaAnswers>;

export interface Thresholds {
  /** min P(is_command) to allow an action */
  command: number;
  /** min P(outcome=execute)+P(outcome=clarify) — Laya must see an imperative */
  imperative: number;
}
// Outcome-only gate (command = 0), selected on the Laya validation split together with the
// laya-local-v1 checkpoint; full-pipeline seed replay: 0 false actions. See PROGRESS.md.
export const DEFAULT_THRESHOLDS: Thresholds = { command: 0, imperative: 0.5 };

export interface DecisionContext extends ExtractContext {
  activeTask?: ({ id?: string; status?: string; last_completed_action?: string; selected_project?: string } & Record<string, unknown>) | null;
  earlyExecution: boolean;
  alreadyExecuted?: boolean; // same utterance_id already triggered this action
  thresholds?: Thresholds;
  resolveApp: (query: string) => Resolution;
}

export interface Decision {
  outcome: Outcome;
  candidate?: Candidate;
  message?: string;         // user-facing text for clarify/no_action/cancel
  reason: string;           // audit: which rule/model signal decided
  laya?: { outcome: string; p_execute: number; is_command: number; tool: string };
}

const FAST_TOOLS = new Set(["type_text", "press_key", "set_timer", "search_web", "quit_app", "open_folder"]);

const needsTask = (ctx: DecisionContext) => !!ctx.activeTask && ctx.activeTask.status !== "done";

/** Decisions that never need the model (run before calling Laya). */
export function preDecide(ev: TurnEvent, ctx: DecisionContext): Decision | null {
  if (isCancelPhrase(ev.text)) {
    if (needsTask(ctx) || ctx.activeTask?.last_completed_action) {
      const done = ctx.activeTask?.last_completed_action;
      return { outcome: "cancel", reason: "cancel_phrase+active_task",
        message: done ? `Stopped pending work. ${done.replace(":", " ")} had already completed, so it was not undone.` : "Stopped." };
    }
    return { outcome: "no_action", reason: "cancel_phrase_idle", message: "Nothing is running." };
  }
  if (isSelfRetracted(ev.text)) return { outcome: "no_action", reason: "self_retracted", message: "Okay, not doing that." };
  if (ctx.alreadyExecuted) return { outcome: "no_action", reason: "duplicate_utterance" };
  if (!ev.is_final && !(ctx.earlyExecution && ev.stable_prefix)) return { outcome: "wait", reason: "partial" };
  if (isNegated(ev.text)) return { outcome: "no_action", reason: "negation_veto", message: "Okay, I won't." };
  return null;
}

/** Combine Laya's answers with extraction. `answers === null` means input did not fit Laya. */
export function decide(ev: TurnEvent, answers: LayaAnswers | null, ctx: DecisionContext): Decision {
  const pre = preDecide(ev, ctx);
  if (pre) return pre;
  if (!answers) return { outcome: "handoff", reason: "laya_input_too_long" };

  const th = ctx.thresholds ?? DEFAULT_THRESHOLDS;
  const p = answers.outcome.probabilities;
  const laya = { outcome: answers.outcome.choice, p_execute: p.execute ?? 0,
    is_command: answers.is_command.noul, tool: answers.tool.choice };
  const imperative = (p.execute ?? 0) + (p.clarify ?? 0);
  const layaSaysCommand = answers.is_command.noul >= th.command && imperative >= th.imperative;

  // Anchored fast-path phrasings ("type …", "press enter", "copy", "set a 5 minute timer") need less model
  // confidence; everything else Laya rejects goes to Bonsai, which can still call a tool.
  const early = extract(ev.text, ctx);
  const fast = early.kind === "ok" && FAST_TOOLS.has(early.candidate.tool);
  if (!layaSaysCommand && !(fast && imperative >= 0.15)) return { outcome: "handoff", reason: "laya_not_command", laya };
  // Laya thinks it's a command; code vetoes that only ever remove the action:
  if (isDiscussion(ev.text)) return { outcome: "handoff", reason: "discussion_veto", laya };
  if (isCompound(ev.text, ctx)) return { outcome: "handoff", reason: "compound_request", laya };

  const ex = extract(ev.text, ctx);
  switch (ex.kind) {
    case "ok":
      // Early (partial-transcript) execution is limited to opening apps.
      if (!ev.is_final && ex.candidate.tool !== "open_app") return { outcome: "wait", reason: "partial_non_app", laya };
      if (ex.candidate.tool === "open_app" || ex.candidate.tool === "quit_app") {
        const r = ctx.resolveApp(String(ex.candidate.args.app));
        if (r.kind === "missing")
          return { outcome: ev.is_final ? "clarify" : "wait", reason: "app_not_installed", laya,
            message: `I can't find an installed app called "${r.query}". Which app do you mean?` };
        if (r.kind === "ambiguous")
          return { outcome: ev.is_final ? "clarify" : "wait", reason: "app_ambiguous", laya,
            message: `Which one: ${r.candidates.map((c) => c.name).join(", ")}?` };
        ex.candidate.args = { app: r.app.name, bundle_id: r.app.bundleId };
      }
      return { outcome: "execute", candidate: ex.candidate, reason: "laya_command+extracted", laya };
    case "invalid":
      if (!ev.is_final) return { outcome: "wait", reason: "partial_incomplete", laya };
      return { outcome: "clarify", message: ex.reason, reason: `invalid_${ex.tool}`, laya };
    case "unsupported":
      return { outcome: "handoff", message: ex.reason, reason: "unsupported_tool", laya };
    case "none":
      return { outcome: "handoff", reason: "no_supported_action", laya };
  }
}
