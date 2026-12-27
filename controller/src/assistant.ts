// One assistant: one conversation, one tool registry. Laya decides, code validates
// and acts, Bonsai talks. Turn state is transient; models stay loaded in their services.
import { readFileSync } from "node:fs";
import { AppRegistry } from "./apps.ts";
import type { Store } from "./db.ts";
import { type Decision, type DecisionContext, type TurnEvent, decide, preDecide } from "./decision.ts";
import type { BonsaiClient, ChatMessage, LayaClient } from "./models.ts";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import type { Candidate, ToolName } from "./extract.ts";
import { BONSAI_TOOLS, TOOL_NAMES, type ToolEnv, type ToolResult, runTool } from "./tools.ts";
import { type WebClient, evidenceNote, wantsWeb } from "./web.ts";

const run = promisify(execFile);

export type TurnEmit = (e: Record<string, unknown>) => void;

export interface AssistantConfig {
  root: string;
  earlyExecution: boolean;
  session: string;
}

const REMEMBER = /^(?:please )?remember (?:that |to )?(.{3,200}?)[.!]?$/i;

export class Assistant {
  activeTask: { id: string; goal: string; status: string; cancelled: boolean; expires: number; last_completed_action?: string } | null = null;
  private lastAction: { summary: string; at: number } | null = null;
  private chatAbort: AbortController | null = null;
  private systemPrompt: string;
  readonly projects: Record<string, { path: string; aliases?: string[] }>;
  readonly workflows: ToolEnv["workflows"] & Record<string, { phrases?: string[] }>;

  readonly cfg: AssistantConfig;
  readonly store: Store;
  readonly apps: AppRegistry;
  readonly laya: LayaClient;
  readonly bonsai: BonsaiClient;
  readonly web: WebClient | null;

  constructor(cfg: AssistantConfig, store: Store, apps: AppRegistry, laya: LayaClient, bonsai: BonsaiClient, web: WebClient | null = null) {
    this.cfg = cfg; this.store = store; this.apps = apps; this.laya = laya; this.bonsai = bonsai; this.web = web;
    const load = (f: string) => JSON.parse(readFileSync(`${cfg.root}/config/${f}`, "utf8"));
    this.systemPrompt = readFileSync(`${cfg.root}/config/bonsai_system.txt`, "utf8").trim();
    this.projects = load("projects.json").projects;
    this.workflows = load("workflows.json").workflows;
    // Workflow steps name apps; bind them to bundle IDs installed on this Mac now.
    for (const wf of Object.values(this.workflows))
      for (const s of wf.steps) if (s.tool === "open_app") {
        const r = apps.resolve(String(s.args.app));
        if (r.kind === "found") s.args = { app: r.app.name, bundle_id: r.app.bundleId };
      }
  }

  get toolEnv(): ToolEnv {
    return { notesDir: `${this.cfg.root}/var/notes`, projects: this.projects, workflows: this.workflows };
  }

  context(ev: TurnEvent): DecisionContext {
    if (this.activeTask && Date.now() > this.activeTask.expires) this.activeTask = null;
    const task = this.activeTask ?? (this.lastAction && Date.now() - this.lastAction.at < 60_000
      ? { status: "done", last_completed_action: this.lastAction.summary } : null);
    return {
      appNames: this.apps.names(),
      projects: Object.fromEntries(Object.entries(this.projects).map(([k, v]) => [k, v.aliases ?? []])),
      workflows: Object.fromEntries(Object.entries(this.workflows).map(([k, v]) => [k, v.phrases ?? []])),
      activeTask: task,
      earlyExecution: this.cfg.earlyExecution,
      alreadyExecuted: !!ev.utterance_id && this.store.anyExecuted(ev.utterance_id),
      resolveApp: (q) => this.apps.resolve(q),
    };
  }

  /** Stop: cancel generation and pending workflow. Never claims to undo completed actions. */
  async stop() {
    this.chatAbort?.abort();
    await this.bonsai.cancel();
    if (this.activeTask) this.activeTask.cancelled = true;
  }

  async turn(ev: TurnEvent, emit: TurnEmit): Promise<Decision> {
    const t0 = performance.now();
    const ctx = this.context(ev);
    let decision = preDecide(ev, ctx);
    let layaMs: number | undefined;
    if (!decision) {
      try {
        const r = await this.laya.predict({ text: ev.text, is_final: ev.is_final });
        layaMs = r.ms;
        decision = decide(ev, r.answers, ctx);
      } catch (e) {
        // Without the decision model we never act; conversation can still continue.
        decision = { outcome: "handoff", reason: `laya_unavailable: ${(e as Error).message.slice(0, 80)}` };
      }
    }
    const decisionMs = performance.now() - t0;
    emit({ type: "decision", outcome: decision.outcome, reason: decision.reason, tool: decision.candidate?.tool,
      args: decision.candidate?.args, laya: decision.laya, decision_ms: Math.round(decisionMs), laya_ms: layaMs });

    let result: ToolResult | undefined, actionMs: number | undefined;
    if (decision.outcome === "execute" && decision.candidate) {
      const ta = performance.now();
      if (decision.candidate.tool === "run_workflow")
        this.activeTask = { id: `wf-${Date.now()}`, goal: String(decision.candidate.args.workflow), status: "running", cancelled: false, expires: Date.now() + 60_000 };
      result = await runTool(decision.candidate, this.toolEnv);
      actionMs = performance.now() - ta;
      if (this.activeTask?.status === "running") this.activeTask = null;
      if (result.ok) this.lastAction = { summary: `${decision.candidate.tool}:${decision.candidate.args.app ?? decision.candidate.args.workflow ?? ""}`, at: Date.now() };
      emit({ type: "action", ...result, action_ms: Math.round(actionMs) });
    } else if (decision.outcome === "cancel") {
      await this.stop();
      this.activeTask = null;
    }

    const turnId = this.store.recordTurn({
      utterance_id: ev.utterance_id ?? null, text: ev.text, source: ev.source, is_final: ev.is_final ? 1 : 0,
      outcome: decision.outcome, reason: decision.reason, tool: decision.candidate?.tool ?? null,
      args: decision.candidate ? JSON.stringify(decision.candidate.args) : null,
      laya: decision.laya ? JSON.stringify(decision.laya) : null,
      result_ok: result ? (result.ok ? 1 : 0) : null, result_verified: result ? (result.verified ? 1 : 0) : null,
      result_message: result?.message ?? null, decision_ms: decisionMs, action_ms: actionMs ?? null,
    });
    emit({ type: "turn", turn_id: turnId });

    if (decision.outcome === "wait") return decision;

    // Everything below is what the user sees/hears.
    if (!ev.is_final && decision.outcome !== "execute") return decision;
    this.store.addMessage(this.cfg.session, "user", ev.text);
    if (decision.outcome === "handoff") {
      await this.converse(ev, decision, emit);
    } else {
      const say = result?.message ?? decision.message ?? (decision.outcome === "no_action" ? "Okay." : "");
      if (say) { this.store.addMessage(this.cfg.session, "assistant", say); emit({ type: "reply", text: say, spoken: true }); }
    }
    emit({ type: "done", total_ms: Math.round(performance.now() - t0) });
    return decision;
  }

  /** Resolve a Bonsai tool call into a validated candidate (apps -> bundle IDs on this Mac). */
  private toCandidate(name: string, args: Record<string, unknown>): Candidate | { error: string } {
    if (!TOOL_NAMES.includes(name as ToolName) || name === "open_project") return { error: `unknown tool ${name}` };
    if (name === "open_app" || name === "quit_app") {
      const r = this.apps.resolve(String(args.app ?? ""));
      if (r.kind === "missing") return { error: `I can't find an app called ${args.app}.` };
      if (r.kind === "ambiguous") return { error: `Which one: ${r.candidates.map((c) => c.name).join(", ")}?` };
      return { tool: name, args: { app: r.app.name, bundle_id: r.app.bundleId } };
    }
    if (name === "set_volume" && typeof args.percent === "string") args.percent = Number(args.percent);
    if (name === "set_timer" && typeof args.seconds === "string") args.seconds = Number(args.seconds);
    return { tool: name as ToolName, args };
  }

  private async frontmostApp(): Promise<string | null> {
    try {
      const { stdout } = await run("/usr/bin/lsappinfo", ["info", "-only", "name", (await run("/usr/bin/lsappinfo", ["front"])).stdout.trim()]);
      return stdout.match(/"LSDisplayName"="([^"]+)"/)?.[1] ?? null;
    } catch { return null; }
  }

  private async converse(ev: TurnEvent, decision: Decision, emit: TurnEmit) {
    const notes: string[] = [];
    const m = ev.text.trim().match(REMEMBER);
    if (m) { this.store.addPreference(m[1]); notes.push(`Saved preference: "${m[1]}". Confirm briefly.`); }
    if (decision.reason === "unsupported_tool" && decision.message) notes.push(decision.message);
    let webText = false;
    if (this.web?.available && decision.reason !== "unsupported_tool" && wantsWeb(ev.text, decision.laya?.tool)) {
      emit({ type: "status", text: "Looking it up…" });
      const url = ev.text.match(/https?:\/\/[^\s)]+/)?.[0];
      const r = url ? await this.web.fetchPage(url, ev.text) : await this.web.search(ev.text);
      emit({ type: "sources", ok: r.ok, sources: r.ok ? r.evidence.map((e) => ({ title: e.title, url: e.url })) : [], reason: r.ok ? undefined : r.reason });
      notes.push(evidenceNote(r));
      webText = r.ok;
    }
    // Tools are withheld when untrusted web text is in context, and for quoted/how-to/conditional speech.
    const allowTools = !webText && !["discussion_veto", "unsupported_tool"].includes(decision.reason);
    const prefs = this.store.preferences();
    const system = this.systemPrompt + (prefs.length ? `\nOwner preferences: ${prefs.join("; ")}` : "");
    const history = this.store.recentMessages(this.cfg.session) as ChatMessage[];
    // Per-turn context goes into the LAST user message so the cached system+tools prefix stays reusable.
    const now = new Date().toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
    const front = await this.frontmostApp();
    const ctxLine = `[context: ${now}; app in front: ${front ?? "unknown"}${notes.length ? "; " + notes.join(" ") : ""}]`;
    const last = history[history.length - 1];
    if (last?.role === "user") history[history.length - 1] = { role: "user", content: `${last.content}\n${ctxLine}` };

    this.chatAbort = new AbortController();
    try {
      // Stream text to the UI, but hold back anything that is (or becomes) a tool call.
      let shown = "", raw = "";
      const done = await this.bonsai.chat([{ role: "system", content: system }, ...history], (d) => {
        raw += d;
        const cut = raw.indexOf("<tool_call>");
        const visible = cut >= 0 ? raw.slice(0, cut) : raw.replace(/<[a-z_]*$/, "");
        if (visible.length > shown.length) { emit({ type: "delta", text: visible.slice(shown.length) }); shown = visible; }
      }, { signal: this.chatAbort.signal, tools: allowTools ? BONSAI_TOOLS : undefined, maxTokens: 200 });

      const calls = [...done.text.matchAll(/<tool_call>\s*([\s\S]*?)\s*<\/tool_call>/g)].slice(0, 3);
      const said = done.text.replace(/<tool_call>[\s\S]*?(<\/tool_call>|$)/g, "").trim();
      const results: string[] = [];
      for (const c of calls) {
        let call: { name?: string; arguments?: Record<string, unknown> };
        try { call = JSON.parse(c[1]); } catch { continue; }
        const cand = this.toCandidate(String(call.name), call.arguments ?? {});
        if ("error" in cand) { results.push(cand.error); continue; }
        emit({ type: "decision", outcome: "execute", reason: "bonsai_tool_call", tool: cand.tool, args: cand.args, decision_ms: 0 });
        const r = await runTool(cand, this.toolEnv);
        this.store.recordTurn({ utterance_id: ev.utterance_id ?? null, text: ev.text, source: ev.source, is_final: 1,
          outcome: "execute", reason: "bonsai_tool_call", tool: cand.tool, args: JSON.stringify(cand.args),
          result_ok: r.ok ? 1 : 0, result_verified: r.verified ? 1 : 0, result_message: r.message });
        emit({ type: "action", ...r, action_ms: 0 });
        results.push(r.message);
        if (!r.ok) break;
      }
      const reply = calls.length ? (results.join(" ") || said) : said;
      if (reply) this.store.addMessage(this.cfg.session, "assistant", reply);
      emit({ type: "reply", text: reply, spoken: true, ttft_ms: done.ttft_ms, gen_tps: done.gen_tps, finish_reason: done.finish_reason });
    } catch (e) {
      const aborted = (e as Error).name === "AbortError";
      emit({ type: "reply", text: aborted ? "" : "The conversation model isn't available right now.", error: !aborted });
    } finally {
      this.chatAbort = null;
    }
  }
}
