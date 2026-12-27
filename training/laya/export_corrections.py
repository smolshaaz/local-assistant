"""Export owner-APPROVED corrections from var/assistant.sqlite as Laya training rows.

Only review_status='approved' rows are exported; unreviewed/rejected rows never are.
Output: training/laya/data/corrections.jsonl (git-ignored: it can contain the owner's own words).
Each correction is its own family and goes to TRAIN only; held-out splits stay synthetic until
enough corrections exist to hold some out. Usage: python3 training/laya/export_corrections.py
"""
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "var/assistant.sqlite"
OUT = Path(__file__).parent / "data/corrections.jsonl"
TOOLS = {"open_app", "open_url", "set_volume", "create_note", "read_note", "open_project", "run_workflow"}


def main():
    if not DB.exists():
        raise SystemExit("no database yet (run the assistant first)")
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = con.execute("""SELECT c.id, c.text, c.corrected_outcome, c.corrected_tool, t.tool AS predicted_tool
                          FROM corrections c LEFT JOIN turns t ON t.id = c.turn_id
                          WHERE c.review_status = 'approved' ORDER BY c.id""").fetchall()
    out = []
    for r in rows:
        outcome = r["corrected_outcome"]
        if outcome in ("wait", "cancel"):
            continue  # decided by controller code, not by Laya
        tool = r["corrected_tool"] or (r["predicted_tool"] if outcome in ("execute", "clarify") else None) or "none"
        if outcome in ("execute", "clarify") and tool not in TOOLS:
            continue  # cannot label the tool question reliably
        out.append({"family": f"correction-{r['id']}", "provenance": "owner-correction", "review_status": "approved",
                    "event": {"text": r["text"], "is_final": True},
                    "label": {"outcome": outcome, "is_command": outcome in ("execute", "clarify"), "tool": tool}})
    OUT.write_text("".join(json.dumps(x) + "\n" for x in out))
    print(f"exported {len(out)} approved corrections -> {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
