// Small typed clients for the loopback Laya and Bonsai services.
import { readFileSync } from "node:fs";
import { LayaAnswers } from "./decision.ts";

export interface ChatMessage { role: "system" | "user" | "assistant" | "tool"; content: string }
export interface ChatDone { text: string; finish_reason: string; ttft_ms: number; total_ms: number; gen_tps: number; prompt_tokens: number }

export class ServiceClient {
  readonly base: string;
  private tokenFile: string;
  constructor(base: string, tokenFile: string) { this.base = base; this.tokenFile = tokenFile; }
  private get headers() {
    return { Authorization: `Bearer ${readFileSync(this.tokenFile, "utf8").trim()}`, "Content-Type": "application/json" };
  }
  async get(path: string, timeoutMs = 2000) {
    const r = await fetch(this.base + path, { headers: this.headers, signal: AbortSignal.timeout(timeoutMs) });
    return r.json();
  }
  async post(path: string, body: unknown, signal?: AbortSignal) {
    return fetch(this.base + path, { method: "POST", headers: this.headers, body: JSON.stringify(body), signal });
  }
}

export class LayaClient extends ServiceClient {
  async predict(event: { text: string; is_final: boolean; active_task?: unknown }) {
    const r = await this.post("/predict", { event }, AbortSignal.timeout(30000));
    if (!r.ok) throw new Error(`laya ${r.status}: ${await r.text()}`);
    const j = await r.json() as { fits: boolean; answers: unknown; ms?: number };
    return { fits: j.fits, ms: j.ms, answers: j.fits ? LayaAnswers.parse(j.answers) : null };
  }
}

export class BonsaiClient extends ServiceClient {
  /** Streams deltas to `onDelta`; resolves with the final stats. */
  async chat(messages: ChatMessage[], onDelta: (s: string) => void, opts: { maxTokens?: number; signal?: AbortSignal; tools?: unknown[] } = {}): Promise<ChatDone> {
    const r = await this.post("/chat", { messages, stream: true, max_tokens: opts.maxTokens ?? 160, tools: opts.tools }, opts.signal);
    if (!r.ok || !r.body) throw new Error(`bonsai ${r.status}: ${await r.text()}`);
    const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
    let buf = "", done: ChatDone | null = null;
    for (;;) {
      const { value, done: end } = await reader.read();
      if (end) break;
      buf += value;
      let i;
      while ((i = buf.indexOf("\n")) >= 0) {
        const line = buf.slice(0, i); buf = buf.slice(i + 1);
        if (!line.trim()) continue;
        const obj = JSON.parse(line);
        if (obj.delta) onDelta(obj.delta);
        if (obj.done) done = obj;
      }
    }
    if (!done) throw new Error("bonsai stream ended without completion");
    return done;
  }
  cancel() { return this.post("/cancel", {}).catch(() => null); }
}
