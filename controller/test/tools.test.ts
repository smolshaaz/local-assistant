import assert from "node:assert/strict";
import { mkdtempSync, readdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { runTool } from "../src/tools.ts";

const env = (extra = {}) => ({ notesDir: mkdtempSync(join(tmpdir(), "la-notes-")), projects: {}, workflows: {}, ...extra });

test("schemas reject bad arguments before anything runs", async () => {
  const e = env({ dryRun: true });
  assert.equal((await runTool({ tool: "open_url", args: { url: "javascript:alert(1)" } }, e)).ok, false);
  assert.equal((await runTool({ tool: "set_volume", args: { percent: 150 } }, e)).ok, false);
  assert.equal((await runTool({ tool: "open_app", args: { app: "x", bundle_id: "a;rm -rf" } }, e)).ok, false);
  assert.equal((await runTool({ tool: "nope" as any, args: {} }, e)).ok, false);
});

test("notes are written only inside the notes dir and read back verified", async () => {
  const e = env();
  const w = await runTool({ tool: "create_note", args: { text: "buy milk" } }, e);
  assert.ok(w.ok && w.verified);
  assert.equal(readdirSync(e.notesDir).length, 1);
  const r = await runTool({ tool: "read_note", args: {} }, e);
  assert.match(r.message, /buy milk/);
});

test("workflows are bounded and unknown projects are refused", async () => {
  const e = env({ dryRun: true, workflows: { w: { steps: Array(5).fill({ tool: "set_volume", args: { percent: 10 } }) } } });
  const r = await runTool({ tool: "run_workflow", args: { workflow: "w" } }, e);
  assert.equal((r.detail!.steps as unknown[]).length, 3);
  assert.equal((await runTool({ tool: "open_project", args: { project: "secret" } }, e)).ok, false);
});

import { WebClient, evidenceNote, wantsWeb } from "../src/web.ts";

test("web: missing key fails clearly and never invents evidence", async () => {
  delete process.env.TINYFISH_API_KEY;
  const w = new WebClient("/nonexistent/key");
  assert.equal(w.available, false);
  const r = await w.search("latest release notes");
  assert.equal(r.ok, false);
  assert.match(evidenceNote(r), /could not look it up/);
  assert.equal((await w.fetchPage("file:///etc/passwd")).ok, false);
  assert.ok(wantsWeb("What happened in the news today?"));
  assert.ok(!wantsWeb("Help me decide what to work on first."));
});
