"""Convert a GPU-trained upstream Laya checkpoint to laya-mlx and verify prediction parity.

Usage (laya venv): python training/laya/export_check.py <downloaded dir> <mlx out dir>
The downloaded dir must contain parity_fixture.json written by the Kaggle notebook.
Fails (exit 1) unless every fixture question's argmax matches the source run.
"""
import json
import sys
from pathlib import Path

import laya_mlx as laya
from laya_mlx.convert import convert

src, dst = Path(sys.argv[1]), Path(sys.argv[2])
fixture = json.loads((src / "parity_fixture.json").read_text())
convert(str(src.resolve()), str(dst.resolve()), dtype="float16")
agent = laya.load(str(dst.resolve()))
agree = total = 0
max_diff = 0.0
for case in fixture["cases"]:
    got = agent.predict({"utterance": case["event"]["text"], "final": True}, fixture["questions"])["answers"]
    for qid, want in case["answers"].items():
        total += 1
        key = "choice" if "choice" in want else "noul"
        if key == "choice":
            agree += got[qid]["choice"] == want["choice"]
            max_diff = max(max_diff, max(abs(got[qid]["probabilities"][k] - v) for k, v in want["probabilities"].items()))
        else:
            agree += (got[qid]["noul"] >= 0.5) == (want["noul"] >= 0.5)
            max_diff = max(max_diff, abs(got[qid]["noul"] - want["noul"]))
print(f"parity: argmax {agree}/{total}, max probability diff {max_diff:.4f} -> {dst}")
sys.exit(0 if agree == total else 1)
