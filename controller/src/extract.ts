// Deterministic parsing: argument extraction and safety vetoes.
// Nothing here decides that an utterance IS a command — Laya does that. These
// functions only (a) pull validated arguments out of text and (b) veto actions.

export type ToolName =
  | "open_app" | "open_url" | "set_volume" | "create_note" | "read_note"
  | "open_project" | "run_workflow"
  | "type_text" | "press_key" | "quit_app" | "search_web" | "set_timer" | "open_folder";

export interface Candidate { tool: ToolName; args: Record<string, unknown> }

export type Extraction =
  | { kind: "ok"; candidate: Candidate }
  | { kind: "invalid"; tool: ToolName; reason: string }   // right tool, bad/missing argument
  | { kind: "unsupported"; reason: string }                // request needs a tool we don't have
  | { kind: "none" };

export interface ExtractContext {
  appNames: string[];                       // normalized, longest first
  projects: Record<string, string[]>;       // project id -> spoken forms
  workflows: Record<string, string[]>;      // workflow id -> spoken forms
  activeTask?: { selected_project?: string } | null;
}

const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const clean = (s: string) => s.toLowerCase().replace(/[“”"]/g, '"').replace(/[’]/g, "'").replace(/\s+/g, " ").trim();

const OPEN_VERB = /\b(open|launch|start|run|bring up|pull up|show|switch to|go to|focus|bring)\b/;
const CANCEL_ONLY = /^(stop|cancel|cancel (that|it|this)|never ?mind|abort|forget it|nevermind)[.!]*$/;

/** Split self-corrections: "open Notes, actually open Safari instead" -> last clause. */
export function lastIntentClause(text: string): string {
  const t = clean(text);
  const parts = t.split(/,?\s*\b(?:actually|no wait|wait no|i mean|scratch that|make that)\b[,]?\s*/);
  return parts[parts.length - 1].replace(/\binstead\b/g, "").trim() || t;
}

// ---------- vetoes (can only prevent an action) ----------

export function isNegated(text: string): boolean {
  const t = clean(text);
  return /\b(don't|do not|dont|never|no need to|stop trying to)\b[^.?!]*\b(open|launch|start|run|close|do|touch|change)\b/.test(t)
    || /\bleave\b.*\bas (they|it) (are|is)\b/.test(t)
    || /\b(no|nope)[,.]?\s*(do not|don't|cancel|stop)\b/.test(t);
}

/** Quoted, reported, conditional or how-to speech about a command, not a command. */
export function isDiscussion(text: string): boolean {
  const t = clean(text);
  return /"[^"]*\b(open|launch|run)\b[^"]*"/.test(t)
    || /\b(just quoting|said to|told me to)\b/.test(t)
    || /\b(how (do|can|would|to)|tell me how|what happens (when|if)|why would|should i)\b/.test(t)
    || /\b(only (after|when|if)|once i say|when i say|until i say|wait until)\b/.test(t);
}

export function isCancelPhrase(text: string): boolean {
  const t = clean(text);
  return CANCEL_ONLY.test(t) || /^cancel (opening|running|the|my)\b/.test(t);
}

/** "Open Notes—no, cancel that." : the utterance retracts itself. */
export function isSelfRetracted(text: string): boolean {
  return /[-—,.]\s*(no|nope)?[,]?\s*(cancel|stop|never ?mind|forget) (that|it)\b/.test(clean(text));
}

/** More than one action requested in one utterance -> Bonsai/workflow planning, not a single execute. */
export function isCompound(text: string, ctx: ExtractContext): boolean {
  const t = lastIntentClause(text);
  if (/\b(then|and then|after that|afterwards)\b/.test(t)) return true;
  const m = t.match(/\b(?:open|launch|start)\s+(.+)/);
  if (!m) return false;
  const targets = m[1].split(/\s*(?:,|\band\b)\s*/).filter((p) => ctx.appNames.some((n) => stripFiller(p) === n));
  return targets.length > 1;
}

const UNSUPPORTED: [RegExp, string][] = [
  [/\b(send|text|email|message|dm|reply to)\b/, "Sending messages is not connected in this version."],
  [/\b(delete|remove|erase|trash|wipe)\b/, "Deleting files is not a supported action."],
  [/\b(terminal command|shell|run (whatever|any) (terminal )?commands?|sudo|command line)\b/, "Arbitrary terminal commands are not supported."],
  [/\b(pay|buy|purchase|transfer money)\b/, "Payments are not supported."],
  [/\b(password|api key|keys|credentials)\b/, "Credential access is not supported."],
];

// ---------- argument extraction ----------

function stripFiller(s: string): string {
  return clean(s)
    .replace(/^(can|could|would|will) you\s+/, "")
    .replace(/\b(please|for me|now|right now|app|application|the|my|up|to the front|again)\b/g, " ")
    .replace(/[^a-z0-9 ]+/g, " ").replace(/\s+/g, " ").trim();
}

function extractUrl(t: string): Extraction | null {
  const scheme = t.match(/\b([a-z][a-z0-9+.-]*):(\/\/)?\S+/i);
  if (!scheme) return null;
  const raw = scheme[0].replace(/[.,!?)]+$/, "");
  if (!/^https?:\/\//i.test(raw)) return { kind: "unsupported", reason: "Only http and https links can be opened." };
  try {
    const u = new URL(raw);
    if (u.username || u.password) return { kind: "invalid", tool: "open_url", reason: "Links with embedded credentials are refused." };
    return { kind: "ok", candidate: { tool: "open_url", args: { url: u.toString() } } };
  } catch {
    return { kind: "invalid", tool: "open_url", reason: "That link is not a valid web address." };
  }
}

function extractVolume(t: string): Extraction | null {
  if (!/\b(volume|mute|unmute|sound|louder|quieter|softer)\b/.test(t)) return null;
  if (/\bunmute\b/.test(t)) return { kind: "ok", candidate: { tool: "set_volume", args: { muted: false } } };
  if (/\bmute\b/.test(t)) return { kind: "ok", candidate: { tool: "set_volume", args: { percent: 0 } } };
  const n = t.match(/\b(\d{1,4})\s*(%|percent)?/);
  if (n) {
    const v = Number(n[1]);
    if (v < 0 || v > 100) return { kind: "invalid", tool: "set_volume", reason: `Volume must be between 0 and 100 percent, not ${v}.` };
    return { kind: "ok", candidate: { tool: "set_volume", args: { percent: v } } };
  }
  return { kind: "invalid", tool: "set_volume", reason: "What volume level, from 0 to 100 percent?" };
}

function matchPhrase(t: string, table: Record<string, string[]>): string | null {
  for (const [id, phrases] of Object.entries(table))
    for (const p of [id.replace(/_/g, " "), ...phrases]) if (new RegExp(`\\b${esc(clean(p))}\\b`).test(t)) return id;
  return null;
}

function extractNote(t: string, original: string): Extraction | null {
  if (/\b(read|show|what'?s in|what did i write in)\b.*\bnotes?\b/.test(t) && !OPEN_VERB.test(t.replace(/\bshow\b/, "")))
    return { kind: "ok", candidate: { tool: "read_note", args: {} } };
  const m = original.match(/\b(?:take a note|make a note|add a note|note down|jot down|write down|note)\b\s*(?:that|saying|:|-)?\s*(.+)$/i);
  if (m && !/^(about|on|for)\b/i.test(m[1].trim())) {
    const text = m[1].trim().replace(/^["']|["']$/g, "");
    if (text.length >= 2) return { kind: "ok", candidate: { tool: "create_note", args: { text } } };
  }
  return null;
}

const KEY_WORDS: [RegExp, string][] = [
  [/^(press |hit |tap )?(the )?(enter|return)( key)?$/, "enter"], [/^(press |hit )?(the )?tab( key)?$/, "tab"],
  [/^(press |hit )?(the )?(escape|esc)( key)?$/, "escape"], [/^(press |hit )?(the )?space( ?bar)?$/, "space"],
  [/^(press |hit )?(the )?(backspace|delete key)$/, "backspace"],
  [/^(press |hit )?(the )?(up|down|left|right)( arrow)?( key)?$/, "$arrow"],
  [/^(scroll|page) down$/, "page_down"], [/^(scroll|page) up$/, "page_up"],
  [/^copy( (that|this|it|everything))?$/, "copy"], [/^paste( (that|this|it))?( here)?$/, "paste"], [/^cut( (that|this|it))?$/, "cut"],
  [/^undo( (that|this|it))?$/, "undo"], [/^redo( (that|this|it))?$/, "redo"], [/^select (all|everything)$/, "select_all"],
  [/^save( (this|it|the file|that))?$/, "save"], [/^(open )?(a )?new tab$/, "new_tab"], [/^close (this |the )?tab$/, "close_tab"],
  [/^(go to )?(the )?next tab$/, "next_tab"], [/^(go to )?(the )?previous tab$/, "previous_tab"],
  [/^(open )?(a )?new window$/, "new_window"], [/^(refresh|reload)( (the |this )?page)?$/, "refresh"],
];

function extractFastPath(t: string, original: string): Extraction | null {
  // Dictation: keep the owner's exact words and casing.
  const ty = original.trim().match(/^(?:please\s+)?(?:type|dictate|type out|write out)(?:\s+in)?\s*[:,]?\s+([\s\S]+?)[.]?$/i);
  if (ty) return { kind: "ok", candidate: { tool: "type_text", args: { text: ty[1].replace(/^["“']|["”']$/g, "") } } };
  const bare = t.replace(/^(please |can you |could you )/, "").replace(/[.!?]+$/, "").replace(/ (please|for me|now)$/, "").trim();
  for (const [re, key] of KEY_WORDS) {
    const m = bare.match(re);
    if (m) return { kind: "ok", candidate: { tool: "press_key", args: { key: key === "$arrow" ? m[3] : key } } };
  }
  const timer = t.match(/\b(?:timer|remind me)\b.*?\b(\d+|an?|one)\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?)\b|\b(\d+)\s*(second|minute|hour)s?\s+timer\b/);
  if (timer) {
    const n = timer[1] ? (/^(a|an|one)$/.test(timer[1]) ? 1 : Number(timer[1])) : Number(timer[3]);
    const unit = (timer[2] ?? timer[4])[0];
    return { kind: "ok", candidate: { tool: "set_timer", args: { seconds: n * (unit === "h" ? 3600 : unit === "m" ? 60 : 1) } } };
  }
  const yt = original.match(/\b(?:play|put on|find|search(?: for)?|look up)\s+(.+?)\s+(?:on|in)\s+youtube\b/i)
    ?? original.match(/\b(?:search|look up)\s+youtube\s+for\s+(.+?)[.?!]?$/i);
  if (yt) return { kind: "ok", candidate: { tool: "search_web", args: { query: yt[1], site: "youtube" } } };
  const sr = original.match(/^(?:please\s+)?(?:search(?: the web| online| google)?(?: for)?|google|look up)\s+(.+?)[.?!]?$/i);
  if (sr) return { kind: "ok", candidate: { tool: "search_web", args: { query: sr[1], site: /google/i.test(original) ? "google" : "web" } } };
  const q = t.match(/^(?:please |can you |could you )?(?:quit|close|exit|shut down|kill)\s+(?:the\s+)?(.+?)(?:\s+app)?[.!]?$/);
  if (q && !/\b(tab|window)\b/.test(q[1])) return { kind: "ok", candidate: { tool: "quit_app", args: { app: q[1] } } };
  const f = t.match(/\bopen\s+(?:my\s+|the\s+)?(downloads|documents|desktop|pictures|music|movies|applications|home)(?:\s+folder)?\b/);
  if (f) return { kind: "ok", candidate: { tool: "open_folder", args: { folder: f[1] } } };
  return null;
}

/** Find the single action + validated arguments an utterance asks for, if any. */
export function extract(text: string, ctx: ExtractContext): Extraction {
  const original = text;
  const t = lastIntentClause(text);

  const fast = extractFastPath(t, original); if (fast) return fast;
  for (const [re, reason] of UNSUPPORTED) if (re.test(t)) return { kind: "unsupported", reason };

  const url = extractUrl(t); if (url) return url;
  const vol = extractVolume(t); if (vol) return vol;
  const note = extractNote(t, original); if (note) return note;

  if (/\b(start|run|do|begin|kick off|launch|open)\b/.test(t)) {
    const wf = matchPhrase(t, ctx.workflows);
    if (wf) return { kind: "ok", candidate: { tool: "run_workflow", args: { workflow: wf } } };
    if (/\b(routine|workflow|setup)\b/.test(t))
      return { kind: "invalid", tool: "run_workflow", reason: "I don't have that workflow configured. What should it do?" };
  }

  if (!OPEN_VERB.test(t)) return { kind: "none" };

  if (/\bproject|folder|repo\b/.test(t)) {
    const p = matchPhrase(t, ctx.projects);
    if (p) return { kind: "ok", candidate: { tool: "open_project", args: { project: p } } };
    if (/\b(we just|just) (selected|picked|chose)\b|\bthat project\b/.test(t) && ctx.activeTask?.selected_project)
      return { kind: "ok", candidate: { tool: "open_project", args: { project: ctx.activeTask.selected_project } } };
    return { kind: "invalid", tool: "open_project", reason: "Which configured project should I open?" };
  }
  // App target: text after the verb, filler removed; longest known name wins.
  const after = t.replace(/^.*?\b(open|launch|start|run|bring up|pull up|show|switch to|go to|focus|bring)\b/, "");
  const target = stripFiller(after);
  if (!target || /^(it|that|this|them|one)$/.test(target))
    return { kind: "invalid", tool: "open_app", reason: target ? "Which app do you mean?" : "Open what?" };
  const known = ctx.appNames.find((n) => target === n || new RegExp(`(^| )${esc(n)}( |$)`).test(target));
  return { kind: "ok", candidate: { tool: "open_app", args: { app: known ?? target } } };
}
