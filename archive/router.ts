// Who handles a request the shortcuts didn't: the conversation model, but shown only what the request needs.
// A small model choosing among ~40 tools fires them on plain chat and mixes similar ones up; among a handful it
// doesn't. Laya picks the lane (its trained outcome: act or talk) and the area (its "area" question + keyword hints);
// chat gets no action tools at all; each area gets its few tools; similar solved examples go into the turn.
import { readFileSync } from "node:fs";

/** Areas of the Mac and the tools each needs (a tool can serve several areas). */
export const AREAS: Record<string, string[]> = {
  windows: ["focus_window", "arrange_window", "new_window", "press_key"],
  apps: ["open_app", "quit_app", "open_url", "focus_window"],
  typing: ["type_text", "press_key", "edit_text", "set_clipboard", "read_clipboard", "transform_selection", "fill_field", "draft_email"],
  media: ["media", "set_volume"],
  calls: ["call_contact", "hang_up"],
  files: ["list_folder", "open_folder", "find_file", "recent_files"],
  time: ["create_reminder", "create_event", "set_timer", "calendar_read", "join_meeting", "create_note", "read_note"],
  web: ["search_web", "open_url", "open_app"],
  screen: ["click_ui", "choose_menu", "fill_field", "read_screen", "read_selection", "do_task"],
  system: ["system_status", "open_settings", "dark_mode", "switch_profile", "run_shortcut", "run_workflow"],
};
/** Talking: nothing that acts on the Mac, only looking things up (so a question is answered from facts, not guessed). */
export const CHAT_TOOLS = ["list_folder", "system_status", "calendar_read"];

// Words that point at an area whatever Laya says (it is not trained on areas yet).
const HINTS: [string, RegExp][] = [
  ["windows", /\b(windows?|tabs?|minimi[sz]e|maximi[sz]e|full ?screen|hide|put (?:it |this |that )?away|get rid of|switch to|bring (?:back|up)|front|snap|left half|right half)\b/i],
  ["apps", /\b(open|launch|start|quit|close|kill|app|application)\b/i],
  ["typing", /\b(type|write|typing|dictate|edit|rewrite|rephrase|fix (?:the )?typos?|replace|press|enter|return|copy|paste|clipboard|text|message|draft|email)\b/i],
  ["media", /\b(music|song|track|play|pause|resume|skip|volume|louder|quieter|mute|brightness|brighter|dimmer|spotify|video)\b/i],
  ["calls", /\b(call|ring|dial|phone|facetime|face time|hang up|end (?:the |this )?call)\b/i],
  ["files", /\b(files?|folders?|directory|downloads?|documents?|desktop|pdf|screenshot|projects?)\b/i],
  ["time", /\b(remind|reminder|timer|alarm|calendar|meeting|event|schedule|appointment|note|notes|tomorrow|tonight|o'?clock|\d+ ?(?:am|pm))\b/i],
  ["web", /\b(search|google|look up|youtube|maps|website|web|online|browser|\.com)\b/i],
  ["screen", /\b(click|tap|button|menu|field|form|sign ?in|log ?in|on (?:the |my )?screen|this page|select|choose)\b/i],
  ["system", /\b(battery|settings?|dark mode|light mode|wifi|wi-fi|bluetooth|account|profile|shortcut|workflow|slow|memory|disk|storage)\b/i],
];

export interface Lane { lane: "chat" | "action"; areas: string[]; tools: string[] | null }

/** Tools for one area (fixed order: every request in that area shares one prompt, so its snapshot is reused). */
export const areaTools = (a: string) => [...new Set([...(AREAS[a] ?? []), ...CHAT_TOOLS])];

/** The lane for a request: `act` = Laya (or the wording) says it's something to do. Exactly one area gets that area's
 *  tools; several (or none) get every tool (`tools: null`) — so there are only 12 distinct prompts, each cached. */
export function laneFor(text: string, act: boolean, layaArea?: Record<string, number>): Lane {
  if (!act) return { lane: "chat", areas: [], tools: CHAT_TOOLS };
  const areas = new Set<string>();
  const ranked = Object.entries(layaArea ?? {}).filter(([k]) => k !== "none").sort((a, b) => b[1] - a[1]);
  if (ranked[0] && ranked[0][1] >= 0.2) areas.add(ranked[0][0]);
  if (ranked[1] && ranked[1][1] >= 0.25) areas.add(ranked[1][0]);
  for (const [a, re] of HINTS) if (re.test(text)) areas.add(a);
  if (areas.size !== 1) return { lane: "action", areas: [...areas].sort(), tools: null };
  const [a] = areas;
  return { lane: "action", areas: [a], tools: areaTools(a) };
}

// ---- similar solved examples (the generated set + the owner's own phrasings), found by shared words
interface Example { text: string; kind: string; calls: { name: string; arguments: Record<string, unknown> }[]; reply: string; words: Set<string> }
let examples: Example[] | null = null;
const STOP = new Set("a an the to of in on for and or but is are was be it this that my me you your i can could would will please just so do does did what how with at from up now".split(" "));
const words = (t: string) => new Set(t.toLowerCase().match(/[a-z0-9']+/g)?.filter((w) => !STOP.has(w)) ?? []);

function load(root: string): Example[] {
  if (examples) return examples;
  examples = [];
  for (const f of ["data/pretrain_examples.jsonl", "data/owner_examples.jsonl"]) {
    try {
      for (const line of readFileSync(`${root}/${f}`, "utf8").split("\n")) {
        if (!line.trim()) continue;
        const e = JSON.parse(line);
        examples.push({ text: e.text, kind: e.kind, calls: e.calls ?? [], reply: e.reply ?? "", words: words(e.text) });
      }
    } catch { /* no examples: the prompt just goes without them */ }
  }
  return examples;
}

/** Up to `n` solved examples most like this request, restricted to what this lane can do, one line each. */
export function similarExamples(root: string, text: string, lane: Lane, n = 3): string[] {
  const q = words(text);
  if (!q.size) return [];
  const allowed = lane.tools ? new Set(lane.tools) : null;
  const scored = load(root).filter((e) => e.calls.length ? e.calls.every((c) => !allowed || allowed.has(c.name)) : e.kind !== "chat")
    .map((e) => {
      let shared = 0;
      for (const w of e.words) if (q.has(w)) shared++;
      return { e, s: shared / Math.sqrt(e.words.size * q.size || 1) };
    })
    .filter((x) => x.s > 0.25).sort((a, b) => b.s - a.s);
  const seen = new Set<string>(), out: string[] = [];
  for (const { e } of scored) {
    const does = e.calls.length ? e.calls.map((c) => `${c.name} ${JSON.stringify(c.arguments)}`).join(" then ") : `answer in words: "${e.reply}"`;
    if (seen.has(does)) continue;   // different solutions teach more than five copies of one
    seen.add(does);
    out.push(`"${e.text}" -> ${does}`);
    if (out.length >= n) break;
  }
  return out;
}

// ---- near-miss values a small model writes, mapped to the real ones before a call is checked
const KEY_ALIASES: Record<string, string> = { return: "enter", esc: "escape", delete: "backspace", del: "backspace", "close tab": "close_tab",
  close: "close_tab", "new tab": "new_tab", "select all": "select_all", "next tab": "next_tab", "previous tab": "previous_tab", minimize: "minimize",
  fullscreen: "fullscreen", "full screen": "fullscreen", "next window": "next_window", "switch window": "next_window", home: "top", end: "bottom" };
const MEDIA_ALIASES: Record<string, string> = { pause: "play_pause", play: "play_pause", resume: "play_pause", stop: "play_pause", toggle: "play_pause",
  next_track: "next", skip: "next", previous_track: "previous", prev: "previous", back: "previous", louder: "volume_up", "volume up": "volume_up",
  quieter: "volume_down", "volume down": "volume_down", mute: "mute_toggle", unmute: "mute_toggle", brighter: "brightness_up", dimmer: "brightness_down" };
const DO_ALIASES: Record<string, string> = { open: "show", focus: "show", restore: "show", bring: "show", min: "minimize", minimise: "minimize", quit: "close", exit: "close" };

export function repairArgs(name: string, args: Record<string, unknown>): Record<string, unknown> {
  const a = { ...args };
  const norm = (v: unknown) => String(v ?? "").toLowerCase().replace(/_/g, " ").trim();
  if (name === "press_key" && a.key !== undefined) a.key = KEY_ALIASES[norm(a.key)] ?? String(a.key).toLowerCase().replace(/ /g, "_");
  if (name === "media" && a.action !== undefined) a.action = MEDIA_ALIASES[norm(a.action)] ?? String(a.action).toLowerCase().replace(/ /g, "_");
  if (name === "focus_window" && a.do !== undefined) a.do = DO_ALIASES[norm(a.do)] ?? a.do;
  for (const k of ["front", "tab", "all", "minimized", "list", "private"]) if (a[k] === "true" || a[k] === "false") a[k] = a[k] === "true";
  return a;
}
