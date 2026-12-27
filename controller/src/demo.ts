// Recovery demo. Feed an intentionally overconfident synthetic command signal
// to the original controller so its independent checks are easy to see.
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline/promises";
import { AppRegistry } from "./apps.ts";
import { decide, TurnEvent } from "./decision.ts";
import { runTool } from "./tools.ts";

const registry = new AppRegistry(["Safari", "Calculator", "Notes", "Music", "Terminal"].map(name =>
  ({name, bundleId: "demo." + name, path: "/demo/" + name + ".app"})), { browser: "Safari" });
const context = {
  appNames: registry.names(), projects: {}, workflows: {}, earlyExecution: false,
  resolveApp: (query: string) => registry.resolve(query),
};
const signal = {
  outcome: {choice: "execute", confidence: 1, probabilities: {execute: 1}},
  tool: {choice: "unknown", confidence: 0, probabilities: {}},
  is_command: {noul: 1, confidence: 1},
};
const notesDir = mkdtempSync(join(tmpdir(), "local-assistant-demo-"));
const color = (code: number, s: string) => process.stdout.isTTY ? '\x1b['+code+'m'+s+'\x1b[0m' : s;

async function turn(text: string) {
  const event = TurnEvent.safeParse({text});
  if (!event.success) return console.log("Enter 1–2000 characters.");
  const d = decide(event.data, signal, context);
  const c = d.candidate;
  if (!c || d.outcome !== "execute")
    return console.log(color(33, d.outcome + " · " + d.reason), d.message ?? "Conversation model offline.");
  if (c.tool !== "create_note" && c.tool !== "read_note")
    return console.log(color(36, "preview · " + c.tool), JSON.stringify(c.args));
  const result = await runTool(c, {notesDir, projects: {}, workflows: {}});
  console.log(color(result.verified ? 32 : 33, (result.verified ? "verified" : "unverified") + " · " + c.tool), result.message);
}
const examples = ["Open Safari", "Don't open Safari", "Set volume to 120%", "Take a note that the demo starts at six", "Read my latest note"];
console.log(color(1, "\nLOCAL ASSISTANT   /   Controller demo"));
console.log("Synthetic Laya input · Desktop previews · Temporary notes\n");
try {
  const args = process.argv.slice(2);
  for (const text of args.length ? args : examples) {
    console.log(color(1, "› " + text));
    await turn(text);
    console.log();
  }
  if (!args.length && process.stdin.isTTY) {
    console.log("Try your own command. Type /exit to finish.");
    const rl = createInterface({input: process.stdin, output: process.stdout});
    rl.on("SIGINT", () => rl.close());
    rl.setPrompt("› ");
    rl.prompt();
    for await (const line of rl) {
      if (line.trim() === "/exit") { rl.close(); break; }
      if (line.trim()) await turn(line.trim());
      rl.prompt();
    }
  }
} finally {
  rmSync(notesDir, {recursive: true, force: true});
}
