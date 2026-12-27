// Controller HTTP API (loopback only). Clients: the Mac helper app and scripts/ask.
import { serve } from "@hono/node-server";
import { timingSafeEqual } from "node:crypto";
import { mkdirSync, readFileSync } from "node:fs";
import { Hono } from "hono";
import { stream } from "hono/streaming";
import { z } from "zod";
import { AppRegistry, scanInstalledApps } from "./apps.ts";
import { Assistant } from "./assistant.ts";
import { Store } from "./db.ts";
import { Outcome, TurnEvent } from "./decision.ts";
import { BonsaiClient, LayaClient } from "./models.ts";
import { BONSAI_TOOLS } from "./tools.ts";
import { WebClient } from "./web.ts";

const ROOT = new URL("../../", import.meta.url).pathname.replace(/\/$/, "");
const PORT = Number(process.env.CONTROLLER_PORT ?? 8710);
const TOKEN_FILE = `${ROOT}/var/secrets/token`;
const token = readFileSync(TOKEN_FILE, "utf8").trim();

mkdirSync(`${ROOT}/var`, { recursive: true });
const store = new Store(`${ROOT}/var/assistant.sqlite`);
const t = performance.now();
const apps = new AppRegistry(await scanInstalledApps(), AppRegistry.loadAliases(`${ROOT}/config/aliases.json`));
console.log(`indexed ${apps.apps.length} installed apps in ${Math.round(performance.now() - t)} ms`);
const laya = new LayaClient(`http://127.0.0.1:${process.env.LAYA_PORT ?? 8711}`, TOKEN_FILE);
const bonsai = new BonsaiClient(`http://127.0.0.1:${process.env.BONSAI_PORT ?? 8712}`, TOKEN_FILE);
const assistant = new Assistant({ root: ROOT, earlyExecution: process.env.EARLY_EXECUTION !== "0", session: "default" },
  store, apps, laya, bonsai, new WebClient(`${ROOT}/var/secrets/tinyfish_key`));

let queue: Promise<unknown> = Promise.resolve(); // one turn at a time
const serial = <T>(fn: () => Promise<T>) => { const p = queue.then(fn, fn); queue = p.catch(() => {}); return p; };

const app = new Hono();

app.use("*", async (c, next) => {
  const host = (c.req.header("host") ?? "").replace(/:\d+$/, "");
  const auth = Buffer.from(c.req.header("authorization") ?? "");
  const want = Buffer.from(`Bearer ${token}`);
  if (!["127.0.0.1", "localhost"].includes(host) || c.req.header("origin")
    || auth.length !== want.length || !timingSafeEqual(auth, want)) return c.json({ error: "forbidden" }, 403);
  await next();
});

app.get("/v1/health", async (c) => {
  const probe = (s: LayaClient | BonsaiClient) => s.get("/health").catch((e) => ({ ok: false, error: String(e.message ?? e) }));
  return c.json({ ok: true, apps: apps.apps.length, early_execution: assistant.cfg.earlyExecution, web: assistant.web?.available ?? false,
    laya: await probe(laya), bonsai: await probe(bonsai) });
});

app.post("/v1/turn", async (c) => {
  const parsed = TurnEvent.safeParse(await c.req.json().catch(() => null));
  if (!parsed.success) return c.json({ error: "invalid turn", issues: parsed.error.issues.slice(0, 3) }, 400);
  c.header("Content-Type", "application/x-ndjson");
  return stream(c, async (s) => {
    await serial(() => assistant.turn(parsed.data, (e) => { void s.write(JSON.stringify(e) + "\n"); }));
  });
});

app.post("/v1/stop", async (c) => { await assistant.stop(); return c.json({ stopped: true }); });

const Correction = z.object({
  turn_id: z.number().int(), corrected_outcome: Outcome,
  corrected_tool: z.string().max(40).optional(), corrected_args: z.record(z.string(), z.unknown()).optional(),
  note: z.string().max(500).optional(),
});
app.post("/v1/correction", async (c) => {
  const p = Correction.safeParse(await c.req.json().catch(() => null));
  if (!p.success) return c.json({ error: "invalid correction" }, 400);
  const turn = store.turn(p.data.turn_id);
  if (!turn) return c.json({ error: "no such turn" }, 404);
  const id = store.addCorrection({ turn_id: turn.id, text: turn.text, predicted: turn.outcome,
    corrected_outcome: p.data.corrected_outcome, corrected_tool: p.data.corrected_tool,
    corrected_args: p.data.corrected_args ? JSON.stringify(p.data.corrected_args) : undefined, note: p.data.note });
  return c.json({ correction_id: id, review_status: "unreviewed" });
});
app.get("/v1/corrections", (c) => c.json(store.corrections(c.req.query("status"))));
app.post("/v1/corrections/:id/review", async (c) => {
  const status = (await c.req.json().catch(() => ({}))).status;
  if (status !== "approved" && status !== "rejected") return c.json({ error: "status must be approved|rejected" }, 400);
  store.reviewCorrection(Number(c.req.param("id")), status);
  return c.json({ ok: true });
});
app.get("/v1/turns", (c) => c.json(store.recentTurns(Number(c.req.query("limit") ?? 50))));
app.get("/v1/preferences", (c) => c.json(store.preferences()));

serve({ fetch: app.fetch, hostname: "127.0.0.1", port: PORT }, () => console.log(`controller on 127.0.0.1:${PORT}`));

// Warm-up: prefill Bonsai's cache with system prompt + tool schemas, and wake Laya, so the first real turn is fast.
const systemPrompt = readFileSync(`${ROOT}/config/bonsai_system.txt`, "utf8").trim();
const prefs = store.preferences();
setTimeout(async () => {
  for (let i = 0; i < 30; i++) {
    try {
      await laya.predict({ text: "hello", is_final: true });
      await bonsai.chat([{ role: "system", content: systemPrompt + (prefs.length ? `\nOwner preferences: ${prefs.join("; ")}` : "") },
        { role: "user", content: "hi" }], () => {}, { maxTokens: 1, tools: BONSAI_TOOLS });
      console.log("warm-up done");
      return;
    } catch { await new Promise((r) => setTimeout(r, 2000)); }
  }
}, 500);
