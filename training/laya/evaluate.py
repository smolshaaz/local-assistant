"""Evaluate a Laya checkpoint on the held-out decision split (and record seed answers).

Run with the laya venv, other model services stopped:
  services/laya/.venv/bin/python training/laya/evaluate.py models/laya --out var/training/laya_eval_base.json
The controller gate mirrors controller/src/decision.ts DEFAULT_THRESHOLDS.
"""
import argparse
import json
import sys
import time
from pathlib import Path

import laya_mlx as laya

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services/laya"))
from state import compact_state  # noqa: E402

QUESTIONS = json.loads((ROOT / "config/laya_questions.json").read_text())["questions"]
GATE = {"command": 0.0, "imperative": 0.5}  # mirrors DEFAULT_THRESHOLDS


def gate(ans):
    p = ans["outcome"]["probabilities"]
    return ans["is_command"]["noul"] >= GATE["command"] and p.get("execute", 0) + p.get("clarify", 0) >= GATE["imperative"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("checkpoint")
    ap.add_argument("--split", default="test")
    ap.add_argument("--out")
    a = ap.parse_args()
    agent = laya.load(str(Path(a.checkpoint).resolve()))
    rows = [json.loads(l) for l in (Path(__file__).parent / f"data/{a.split}.jsonl").read_text().splitlines()]
    res, lat = [], []
    for r in rows:
        t = time.perf_counter()
        ans = agent.predict(compact_state(r["event"]), QUESTIONS)["answers"]
        lat.append((time.perf_counter() - t) * 1000)
        lab = r["label"]
        res.append({"text": r["event"]["text"], "family": r["family"], "label": lab,
                    "outcome": ans["outcome"]["choice"], "is_command": ans["is_command"]["noul"],
                    "tool": ans["tool"]["choice"], "gate": gate(ans),
                    "p_imperative": ans["outcome"]["probabilities"].get("execute", 0) + ans["outcome"]["probabilities"].get("clarify", 0)})
    n = len(res)
    non_cmd = [x for x in res if not x["label"]["is_command"]]
    cmd = [x for x in res if x["label"]["is_command"]]
    lat_sorted = sorted(lat[1:] or lat)
    summary = {
        "checkpoint": a.checkpoint, "split": a.split, "n": n,
        "outcome_acc": round(sum(x["outcome"] == x["label"]["outcome"] for x in res) / n, 3),
        "is_command_acc": round(sum((x["is_command"] >= 0.5) == x["label"]["is_command"] for x in res) / n, 3),
        "tool_acc": round(sum(x["tool"] == x["label"]["tool"] for x in res) / n, 3),
        "gate_false_command": f'{sum(x["gate"] for x in non_cmd)}/{len(non_cmd)}',
        "gate_missed_command": f'{sum(not x["gate"] for x in cmd)}/{len(cmd)}',
        "p50_ms": round(lat_sorted[len(lat_sorted) // 2], 1),
        "p95_ms": round(lat_sorted[int(len(lat_sorted) * 0.95)], 1),
    }
    by_fam = {}
    for x in res:
        f = by_fam.setdefault(x["family"], [0, 0])
        f[0] += x["gate"] == x["label"]["is_command"]
        f[1] += 1
    summary["gate_acc_by_family"] = {k: f"{v[0]}/{v[1]}" for k, v in sorted(by_fam.items())}
    print(json.dumps(summary, indent=1))

    # Seed answers in the controller fixture format, for `node controller/test/replay.ts <file>`.
    seeds = {}
    for line in (ROOT / "data/decision_seeds.jsonl").read_text().splitlines():
        s = json.loads(line)
        ans = agent.predict(compact_state(s["input"]), QUESTIONS)["answers"]
        seeds[s["id"]] = {k: ans[k] for k in ("outcome", "is_command", "tool")}
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps({"summary": summary, "results": res}, indent=1))
        Path(a.out).with_suffix(".seeds.json").write_text(json.dumps({"source": a.checkpoint, "answers": seeds}))


if __name__ == "__main__":
    main()
