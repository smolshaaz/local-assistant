// Installed-app registry: resolves spoken names to bundle IDs found on THIS Mac.
import { execFile } from "node:child_process";
import { readdirSync, readFileSync, existsSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { promisify } from "node:util";

const run = promisify(execFile);

export interface AppEntry { name: string; bundleId: string; path: string }

export type Resolution =
  | { kind: "found"; app: AppEntry }
  | { kind: "ambiguous"; candidates: AppEntry[] }
  | { kind: "missing"; query: string };

export const normalize = (s: string) =>
  s.toLowerCase().replace(/\.app$/, "").replace(/[^a-z0-9]+/g, " ").trim();

const APP_DIRS = ["/Applications", "/System/Applications", "/System/Applications/Utilities",
  "/Applications/Utilities", join(homedir(), "Applications")];

async function bundleId(appPath: string): Promise<string | null> {
  try {
    const { stdout } = await run("/usr/bin/plutil",
      ["-extract", "CFBundleIdentifier", "raw", "-o", "-", join(appPath, "Contents/Info.plist")]);
    return stdout.trim() || null;
  } catch { return null; }
}

/** Scan standard application folders (not recursive beyond one level). */
export async function scanInstalledApps(): Promise<AppEntry[]> {
  const paths: string[] = [];
  for (const dir of APP_DIRS) {
    if (!existsSync(dir)) continue;
    for (const f of readdirSync(dir)) if (f.endsWith(".app")) paths.push(join(dir, f));
  }
  paths.push("/System/Library/CoreServices/Finder.app");
  const entries = await Promise.all(paths.map(async (p) => {
    const id = await bundleId(p);
    return id ? { name: p.split("/").pop()!.replace(/\.app$/, ""), bundleId: id, path: p } : null;
  }));
  const seen = new Set<string>();
  return entries.filter((e): e is AppEntry => !!e && !seen.has(e.bundleId) && !!seen.add(e.bundleId));
}

export class AppRegistry {
  private byName = new Map<string, AppEntry>();
  private aliases = new Map<string, string>();
  readonly apps: AppEntry[];

  constructor(apps: AppEntry[], aliases: Record<string, string> = {}) {
    this.apps = apps;
    for (const a of apps) this.byName.set(normalize(a.name), a);
    for (const [alias, target] of Object.entries(aliases)) {
      if (this.byName.has(normalize(target))) this.aliases.set(normalize(alias), normalize(target));
    }
  }

  static loadAliases(file: string): Record<string, string> {
    try { return JSON.parse(readFileSync(file, "utf8")).apps ?? {}; } catch { return {}; }
  }

  /** Every spoken form we recognise, longest first (used by the extractor). */
  names(): string[] {
    return [...new Set([...this.byName.keys(), ...this.aliases.keys()])].sort((a, b) => b.length - a.length);
  }

  resolve(query: string): Resolution {
    const q = normalize(query);
    if (!q) return { kind: "missing", query };
    const exact = this.byName.get(q) ?? this.byName.get(this.aliases.get(q) ?? "");
    if (exact) return { kind: "found", app: exact };
    // "code" style partial names: unique word-boundary prefix match only
    const partial = this.apps.filter((a) => new RegExp(`(^| )${q.replace(/ /g, " ")}( |$)`).test(normalize(a.name)));
    if (partial.length === 1) return { kind: "found", app: partial[0] };
    if (partial.length > 1) return { kind: "ambiguous", candidates: partial.slice(0, 5) };
    return { kind: "missing", query };
  }
}
