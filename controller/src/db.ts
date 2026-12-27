// SQLite store: conversation, explicit preferences, action audit, reviewed corrections.
import { DatabaseSync } from "node:sqlite";

export class Store {
  readonly db: DatabaseSync;
  constructor(file: string) {
    this.db = new DatabaseSync(file);
    this.db.exec(`
      PRAGMA journal_mode = WAL;
      CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, session TEXT NOT NULL, role TEXT NOT NULL,
        content TEXT NOT NULL, ts TEXT NOT NULL DEFAULT (datetime('now')));
      CREATE TABLE IF NOT EXISTS preferences (id INTEGER PRIMARY KEY, text TEXT NOT NULL UNIQUE,
        ts TEXT NOT NULL DEFAULT (datetime('now')));
      CREATE TABLE IF NOT EXISTS turns (id INTEGER PRIMARY KEY, utterance_id TEXT, text TEXT NOT NULL, source TEXT,
        is_final INTEGER, outcome TEXT NOT NULL, reason TEXT, tool TEXT, args TEXT, laya TEXT,
        result_ok INTEGER, result_verified INTEGER, result_message TEXT,
        decision_ms REAL, action_ms REAL, ts TEXT NOT NULL DEFAULT (datetime('now')));
      CREATE INDEX IF NOT EXISTS turns_utt ON turns(utterance_id);
      CREATE TABLE IF NOT EXISTS corrections (id INTEGER PRIMARY KEY, turn_id INTEGER REFERENCES turns(id),
        text TEXT NOT NULL, predicted TEXT, corrected_outcome TEXT NOT NULL, corrected_tool TEXT,
        corrected_args TEXT, note TEXT, review_status TEXT NOT NULL DEFAULT 'unreviewed',
        ts TEXT NOT NULL DEFAULT (datetime('now')));
    `);
  }

  addMessage(session: string, role: string, content: string) {
    this.db.prepare("INSERT INTO messages(session, role, content) VALUES (?,?,?)").run(session, role, content);
  }
  /** Recent history whose start only moves in steps of 8 messages (window 9..16), so the
   * prompt prefix stays identical between turns and Bonsai can reuse its KV cache. */
  recentMessages(session: string): { role: string; content: string }[] {
    const total = (this.db.prepare("SELECT count(*) AS n FROM messages WHERE session=?").get(session) as any).n as number;
    const start = Math.max(0, 8 * Math.floor((total - 9) / 8));
    const rows = this.db.prepare("SELECT role, content FROM messages WHERE session=? ORDER BY id LIMIT -1 OFFSET ?")
      .all(session, start) as any[];
    while (rows.length > 1 && rows[0].role !== "user") rows.shift();
    return rows;
  }

  addPreference(text: string) {
    this.db.prepare("INSERT OR IGNORE INTO preferences(text) VALUES (?)").run(text);
  }
  preferences(): string[] {
    return (this.db.prepare("SELECT text FROM preferences ORDER BY id").all() as any[]).map((r) => r.text);
  }
  forgetPreference(id: number) { this.db.prepare("DELETE FROM preferences WHERE id=?").run(id); }

  /** Has this utterance already produced this action? (partial -> final dedupe) */
  executed(utteranceId: string, tool: string, args: string): boolean {
    return !!this.db.prepare("SELECT 1 FROM turns WHERE utterance_id=? AND outcome='execute' AND tool=? AND args=? LIMIT 1")
      .get(utteranceId, tool, args);
  }
  anyExecuted(utteranceId: string): boolean {
    return !!this.db.prepare("SELECT 1 FROM turns WHERE utterance_id=? AND outcome='execute' LIMIT 1").get(utteranceId);
  }

  recordTurn(t: Record<string, unknown>): number {
    const cols = Object.keys(t);
    const r = this.db.prepare(`INSERT INTO turns(${cols.join(",")}) VALUES (${cols.map(() => "?").join(",")})`)
      .run(...cols.map((c) => t[c] as any));
    return Number(r.lastInsertRowid);
  }
  turn(id: number) { return this.db.prepare("SELECT * FROM turns WHERE id=?").get(id) as any; }
  recentTurns(limit = 50) { return this.db.prepare("SELECT * FROM turns ORDER BY id DESC LIMIT ?").all(limit); }

  addCorrection(c: { turn_id: number; text: string; predicted: string; corrected_outcome: string; corrected_tool?: string; corrected_args?: string; note?: string }) {
    const r = this.db.prepare(`INSERT INTO corrections(turn_id, text, predicted, corrected_outcome, corrected_tool, corrected_args, note)
      VALUES (?,?,?,?,?,?,?)`).run(c.turn_id, c.text, c.predicted, c.corrected_outcome, c.corrected_tool ?? null, c.corrected_args ?? null, c.note ?? null);
    return Number(r.lastInsertRowid);
  }
  corrections(status?: string) {
    return status ? this.db.prepare("SELECT * FROM corrections WHERE review_status=? ORDER BY id").all(status)
      : this.db.prepare("SELECT * FROM corrections ORDER BY id").all();
  }
  reviewCorrection(id: number, status: "approved" | "rejected") {
    this.db.prepare("UPDATE corrections SET review_status=? WHERE id=?").run(status, id);
  }
}
