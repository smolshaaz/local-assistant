"""Run every decision seed through real Laya and store raw answers (no side effects).

Usage: .venv/bin/python eval_seeds.py [out.json]
"""
import json, sys, time
from pathlib import Path
import laya_mlx as laya
from state import compact_state

ROOT = Path(__file__).resolve().parents[2]
questions = json.loads((ROOT / "config/laya_questions.json").read_text())["questions"]
agent = laya.load(str(ROOT / "models/laya"))
out = []
for line in open(ROOT / "data/decision_seeds.jsonl"):
    row = json.loads(line)
    t = time.perf_counter()
    res = agent.predict(compact_state(row["input"]), questions)
    ms = (time.perf_counter() - t) * 1000
    out.append({"id": row["id"], "family": row["family"], "input": row["input"],
                "expected": row["expected"], "answers": res["answers"],
                "input_tokens": res["usage"]["input_tokens"], "ms": round(ms, 1)})
dest = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "var/laya_seed_answers.json")
dest.parent.mkdir(parents=True, exist_ok=True)
dest.write_text(json.dumps(out, indent=1))
lat = sorted(r["ms"] for r in out[1:])
print(f"n={len(out)} p50={lat[len(lat)//2]:.0f}ms p95={lat[int(len(lat)*.95)]:.0f}ms -> {dest}")
raw_ok = sum(r["answers"]["outcome"]["choice"] == r["expected"]["outcome"] for r in out)
print(f"raw outcome-question agreement: {raw_ok}/{len(out)}")
for r in out:
    a = r["answers"]
    print(f'{r["expected"]["outcome"]:9} {a["outcome"]["choice"]:9} cmd={a["is_command"]["noul"]:.2f} neg={a["negated"]["noul"]:.2f} inc={a["incomplete"]["noul"]:.2f} can={a["cancel"]["noul"]:.2f} tool={a["tool"]["choice"]:12} {r["input"]["text"][:50]}')
