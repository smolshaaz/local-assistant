// Registered tools. Each validates arguments (zod), acts through a fixed macOS
// command (never a shell string built from model text) and verifies the outcome.
import { execFile } from "node:child_process";
import { existsSync, mkdirSync, readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { join, resolve } from "node:path";
import { promisify } from "node:util";
import { z } from "zod";
import type { Candidate, ToolName } from "./extract.ts";

const run = promisify(execFile);
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** `client` = an action the Mac helper app performs itself (it holds the Accessibility permission). */
export interface ClientAction { kind: "type_text" | "press_key" | "quit_app"; text?: string; key?: string; bundle_id?: string }
export interface ToolResult { ok: boolean; verified: boolean; message: string; detail?: Record<string, unknown>; client?: ClientAction }

export const KEYS = ["enter", "tab", "escape", "space", "backspace", "up", "down", "left", "right", "page_up", "page_down",
  "copy", "paste", "cut", "undo", "redo", "select_all", "save", "new_tab", "close_tab", "next_tab", "previous_tab",
  "new_window", "find", "refresh"] as const;

export const FOLDERS: Record<string, string> = {
  home: "~", downloads: "~/Downloads", documents: "~/Documents", desktop: "~/Desktop", pictures: "~/Pictures",
  music: "~/Music", movies: "~/Movies", applications: "/Applications",
};
const expand = (p: string) => p.replace(/^~(?=\/|$)/, homedir());
const timers = new Set<NodeJS.Timeout>();

export interface ToolEnv {
  notesDir: string;
  projects: Record<string, { path: string }>;
  workflows: Record<string, { steps: { tool: ToolName; args: Record<string, unknown> }[] }>;
  dryRun?: boolean; // replay/unit tests: validate but never touch the desktop
}

const osa = async (script: string) => (await run("/usr/bin/osascript", ["-e", script])).stdout.trim();

async function frontmostBundleId(): Promise<string | null> {
  try {
    const { stdout } = await run("/usr/bin/lsappinfo", ["info", "-only", "bundleID", (await run("/usr/bin/lsappinfo", ["front"])).stdout.trim()]);
    return stdout.match(/"CFBundleIdentifier"="([^"]+)"/)?.[1] ?? null;
  } catch { return null; }
}

async function isRunning(bundleId: string): Promise<boolean> {
  const { stdout } = await run("/usr/bin/lsappinfo", ["list"]);
  return stdout.includes(`bundleID="${bundleId}"`);
}

const schemas = {
  open_app: z.object({ app: z.string(), bundle_id: z.string().regex(/^[A-Za-z0-9.-]+$/) }),
  open_url: z.object({ url: z.url({ protocol: /^https?$/ }) }),
  set_volume: z.union([z.object({ percent: z.number().int().min(0).max(100) }), z.object({ muted: z.literal(false) })]),
  create_note: z.object({ text: z.string().min(1).max(4000) }),
  read_note: z.object({ name: z.string().max(80).optional() }),
  open_project: z.object({ project: z.string() }),
  run_workflow: z.object({ workflow: z.string() }),
  type_text: z.object({ text: z.string().min(1).max(2000) }),
  press_key: z.object({ key: z.enum(KEYS) }),
  quit_app: z.object({ app: z.string(), bundle_id: z.string().regex(/^[A-Za-z0-9.-]+$/) }),
  search_web: z.object({ query: z.string().min(1).max(300), site: z.enum(["web", "youtube", "google", "maps"]).default("web") }),
  set_timer: z.object({ seconds: z.number().int().min(5).max(43_200), label: z.string().max(80).optional() }),
  open_folder: z.object({ folder: z.string().max(80) }),
} satisfies Record<ToolName, z.ZodType>;

type Impl = (args: any, env: ToolEnv) => Promise<ToolResult>;

const impls: Record<ToolName, Impl> = {
  async open_app({ app, bundle_id }, env) {
    if (env.dryRun) return { ok: true, verified: false, message: `[dry run] would open ${app}` };
    await run("/usr/bin/open", ["-b", bundle_id]);
    for (let i = 0; i < 30; i++) {  // poll up to ~6 s for the app to become active
      const front = await frontmostBundleId();
      if (front === bundle_id) return { ok: true, verified: true, message: `Opened ${app}.`, detail: { frontmost: true, polls: i } };
      await sleep(200);
    }
    const running = await isRunning(bundle_id);
    return running
      ? { ok: true, verified: true, message: `${app} is running but another window is in front.`, detail: { frontmost: false } }
      : { ok: false, verified: false, message: `I asked macOS to open ${app}, but it isn't running.` };
  },

  async open_url({ url }, env) {
    if (env.dryRun) return { ok: true, verified: false, message: `[dry run] would open ${url}` };
    await run("/usr/bin/open", [url]);
    // We can only verify the hand-off to the default browser, not the page load.
    return { ok: true, verified: false, message: `Sent ${new URL(url).host} to your browser.` };
  },

  async set_volume(args, env) {
    if (env.dryRun) return { ok: true, verified: false, message: "[dry run] would set volume" };
    if ("muted" in args) await osa("set volume without output muted");
    else if (args.percent === 0) await osa("set volume with output muted");
    else await osa(`set volume without output muted\nset volume output volume ${args.percent}`);
    const [vol, muted] = (await osa("set s to get volume settings\nreturn (output volume of s as text) & \",\" & (output muted of s as text)")).split(",");
    const want = "muted" in args ? { muted: "false" } : args.percent === 0 ? { muted: "true" } : { vol: String(args.percent), muted: "false" };
    const verified = (want.muted === muted) && (!("vol" in want) || Math.abs(Number(vol) - Number(want.vol)) <= 1);
    const msg = muted === "true" ? "Muted." : `Volume is ${vol}%.`;
    return { ok: verified, verified, message: verified ? msg : `Volume change didn't stick (now ${vol}%, muted=${muted}).`, detail: { vol: Number(vol), muted: muted === "true" } };
  },

  async create_note({ text }, env) {
    const dir = resolve(env.notesDir);
    mkdirSync(dir, { recursive: true });
    const stamp = new Date().toISOString().replace(/[:.]/g, "-");
    const file = join(dir, `${stamp}.txt`);
    if (!file.startsWith(dir + "/")) throw new Error("note path escaped notes dir");
    if (env.dryRun) return { ok: true, verified: false, message: "[dry run] would save note" };
    writeFileSync(file, text + "\n", { flag: "wx", mode: 0o600 });
    const verified = readFileSync(file, "utf8") === text + "\n";
    return { ok: verified, verified, message: verified ? "Saved the note." : "Note write failed verification.", detail: { file: file.split("/").pop() } };
  },

  async read_note({ name }, env) {
    const dir = resolve(env.notesDir);
    const files = existsSync(dir) ? readdirSync(dir).filter((f) => f.endsWith(".txt")).sort() : [];
    const pick = name ? files.find((f) => f.includes(name)) : files[files.length - 1];
    if (!pick) return { ok: false, verified: true, message: "There are no saved notes yet." };
    const text = readFileSync(join(dir, pick), "utf8").trim();
    return { ok: true, verified: true, message: `Your latest note says: ${text.slice(0, 500)}`, detail: { file: pick } };
  },

  async open_project({ project }, env) {
    const cfg = env.projects[project];
    if (!cfg) return { ok: false, verified: true, message: `No project named ${project} is configured.` };
    const path = cfg.path.replace(/^~(?=\/|$)/, homedir());
    if (!existsSync(path) || !statSync(path).isDirectory()) return { ok: false, verified: true, message: `The configured folder for ${project} doesn't exist.` };
    if (env.dryRun) return { ok: true, verified: false, message: `[dry run] would open ${path}` };
    await run("/usr/bin/open", [path]);
    return { ok: true, verified: false, message: `Opened the ${project} folder.` };
  },

  async type_text({ text }) {
    const clean = text.replace(/[\r\n]+/g, " ").replace(/[\u0000-\u001f]/g, "");  // never presses Return by itself
    return { ok: true, verified: false, message: `Typing: ${clean.slice(0, 60)}${clean.length > 60 ? "…" : ""}`, client: { kind: "type_text", text: clean } };
  },

  async press_key({ key }) {
    return { ok: true, verified: false, message: `Pressed ${key.replace(/_/g, " ")}.`, client: { kind: "press_key", key } };
  },

  async quit_app({ app, bundle_id }) {
    return { ok: true, verified: false, message: `Quitting ${app}.`, client: { kind: "quit_app", bundle_id } };
  },

  async search_web({ query, site }, env) {
    const q = encodeURIComponent(query);
    const url = { web: `https://duckduckgo.com/?q=${q}`, google: `https://www.google.com/search?q=${q}`,
      youtube: `https://www.youtube.com/results?search_query=${q}`, maps: `https://maps.apple.com/?q=${q}` }[site as "web" | "google" | "youtube" | "maps"];
    if (env.dryRun) return { ok: true, verified: false, message: `[dry run] would search ${site}` };
    await run("/usr/bin/open", [url]);
    return { ok: true, verified: false, message: `Searching ${site === "web" ? "the web" : site} for ${query}.` };
  },

  async set_timer({ seconds, label }, env) {
    if (env.dryRun) return { ok: true, verified: false, message: "[dry run] would set timer" };
    const name = (label ?? "Timer").replace(/["\\]/g, "");
    const t = setTimeout(() => {
      timers.delete(t);
      run("/usr/bin/osascript", ["-e", `display notification "${name} is done" with title "Local Assistant" sound name "Glass"`]).catch(() => {});
      run("/usr/bin/afplay", ["/System/Library/Sounds/Glass.aiff"]).catch(() => {});
    }, seconds * 1000);
    timers.add(t);
    const human = seconds >= 60 ? `${Math.round(seconds / 60)} minute${seconds >= 120 ? "s" : ""}` : `${seconds} seconds`;
    return { ok: true, verified: true, message: `Timer set for ${human}.` };
  },

  async open_folder({ folder }, env) {
    const key = folder.toLowerCase().replace(/ folder$/, "").trim();
    const path = FOLDERS[key] ? expand(FOLDERS[key]) : env.projects[key] ? expand(env.projects[key].path) : null;
    if (!path) return { ok: false, verified: true, message: `I don't know a folder called ${folder}.` };
    if (!existsSync(path)) return { ok: false, verified: true, message: `${folder} doesn't exist.` };
    if (env.dryRun) return { ok: true, verified: false, message: `[dry run] would open ${path}` };
    await run("/usr/bin/open", [path]);
    return { ok: true, verified: false, message: `Opened ${key}.` };
  },

  async run_workflow({ workflow }, env) {
    const wf = env.workflows[workflow];
    if (!wf) return { ok: false, verified: true, message: `No workflow named ${workflow}.` };
    const results: ToolResult[] = [];
    for (const step of wf.steps.slice(0, 3)) {  // bounded: three external actions
      if (step.tool === "run_workflow") continue; // no recursion
      const r = await runTool(step, env);
      results.push(r);
      if (!r.ok) return { ok: false, verified: true, message: `Workflow stopped: ${r.message}`, detail: { steps: results } };
    }
    return { ok: true, verified: results.every((r) => r.verified), message: `Ran ${workflow.replace(/_/g, " ")}: ${results.map((r) => r.message).join(" ")}`, detail: { steps: results } };
  },
};

/** Validate then execute one registered tool. Unknown tools/args never run. */
export async function runTool(c: Candidate, env: ToolEnv): Promise<ToolResult> {
  const schema = schemas[c.tool];
  if (!schema) return { ok: false, verified: true, message: `Unknown tool ${c.tool}.` };
  const parsed = schema.safeParse(c.args);
  if (!parsed.success) return { ok: false, verified: true, message: `Invalid arguments for ${c.tool}.` };
  try {
    return await impls[c.tool](parsed.data, env);
  } catch (e) {
    return { ok: false, verified: false, message: `${c.tool} failed: ${(e as Error).message.slice(0, 200)}` };
  }
}

/** Resolve workflow step app names to bundle IDs at load time. */
export const TOOL_NAMES = Object.keys(schemas) as ToolName[];

/** Tools Bonsai may call (chat template `tools`). Arguments are re-validated by runTool. */
export const BONSAI_TOOLS = [
  ["open_app", "Open or switch to an installed Mac app.", { app: { type: "string", description: "App name, e.g. Safari" } }, ["app"]],
  ["quit_app", "Quit a running app.", { app: { type: "string" } }, ["app"]],
  ["open_url", "Open an http(s) web address in the browser.", { url: { type: "string" } }, ["url"]],
  ["search_web", "Search in the browser. site: web, google, youtube (videos, music) or maps.", { query: { type: "string" }, site: { type: "string", enum: ["web", "google", "youtube", "maps"] } }, ["query"]],
  ["type_text", "Type text into the app the user is using now (e.g. dictation, filling a field).", { text: { type: "string" } }, ["text"]],
  ["press_key", `Press a key or shortcut in the current app. key: ${KEYS.join(", ")}.`, { key: { type: "string", enum: [...KEYS] } }, ["key"]],
  ["set_volume", "Set output volume 0-100 (0 mutes).", { percent: { type: "integer" } }, ["percent"]],
  ["set_timer", "Start a timer.", { seconds: { type: "integer" }, label: { type: "string" } }, ["seconds"]],
  ["create_note", "Save a plain-text note.", { text: { type: "string" } }, ["text"]],
  ["read_note", "Read back the latest saved note.", {}, []],
  ["open_folder", `Open a folder in Finder: ${Object.keys(FOLDERS).join(", ")}, or a configured project name.`, { folder: { type: "string" } }, ["folder"]],
  ["run_workflow", "Run an owner-defined workflow by name.", { workflow: { type: "string" } }, ["workflow"]],
].map(([name, description, properties, required]) => ({
  type: "function", function: { name, description, parameters: { type: "object", properties, required } },
}));
