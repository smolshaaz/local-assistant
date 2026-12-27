"""Build training/laya/laya_finetune_local_decisions.ipynb from the pinned upstream notebook.

Upstream: NandhaKishorM/laya @ 23a17522aa4942da6cce53a995a275760320b691
          notebooks/laya_finetune_typed_decisions_2xT4_kaggle.ipynb
The upstream training script (RL + soft-CE, DDP, rolling checkpoints, held-out temperature
fit) is kept verbatim except for the explicit, asserted substitutions below. Removed:
Hugging Face Hub publication and the typed-decisions benchmark download.

Usage: python training/laya/make_kaggle_notebook.py <path to upstream .ipynb>
"""
import json
import sys
from pathlib import Path

UPSTREAM_SHA = "23a17522aa4942da6cce53a995a275760320b691"
LAYA_PIP = "laya==0.3.20"
BASE_MODEL = "convaiinnovations/laya"
BASE_REVISION = "c5d78730f3493e4fe16d61507ef4b78eef7318cf"  # the revision aac6fef/laya-mlx was converted from
OUT = Path(__file__).parent / "laya_finetune_local_decisions.ipynb"


def md(s):
    return {"cell_type": "markdown", "metadata": {}, "source": s.strip("\n")}


def code(s):
    return {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [], "source": s.strip("\n")}


def patched_train_script(upstream_nb):
    src = "".join(upstream_nb["cells"][8]["source"])
    subs = [
        # our items + held-out calibration come from separate files (validation split), not a random slice
        ('    all_items = torch.load("/kaggle/working/train_items.pt", weights_only=False)',
         '    all_items = torch.load("/kaggle/working/train_items.pt", weights_only=False)\n'
         '    calib_items_fixed = torch.load("/kaggle/working/valid_items.pt", weights_only=False)'),
        ("    calib_items = [all_items[i] for i in sorted(order[:n_calib])]\n"
         "    train_items = [all_items[i] for i in sorted(order[n_calib:])]",
         "    calib_items = calib_items_fixed  # validation split: never trained on\n"
         "    train_items = all_items"),
        # keep the runtime's context sizes (laya-mlx serves max_len 512 / head 192)
        ('    cfg["max_len"] = 1024\n    cfg["head_max_len"] = 256\n', ""),
        ("    EPOCHS = 4", "    EPOCHS = int(os.environ.get(\"LAYA_EPOCHS\", \"4\"))"),
        ('        cfg["model_name"] = "laya-typed-decisions"', '        cfg["model_name"] = "laya-local-decisions"'),
    ]
    for old, new in subs:
        assert src.count(old) == 1, f"upstream changed; substitution not found: {old[:60]!r}"
        src = src.replace(old, new)
    return src


def main(upstream_path):
    up = json.loads(Path(upstream_path).read_text())
    train_script = patched_train_script(up)
    cells = [
        md(f"""
# Laya fine-tune on local-assistant decisions (OWNER-RUN, free Kaggle GPU)

Adapted from the upstream notebook `NandhaKishorM/laya@{UPSTREAM_SHA[:8]}` by
`training/laya/make_kaggle_notebook.py`. The training script is upstream's, with the asserted
substitutions listed in that generator. **Removed:** Hub publication, benchmark download.

**Before running (owner decisions):**
1. Review `training/laya/data/*.jsonl` (synthetic, unreviewed) and any exported corrections.
   Upload them with `config/laya_questions.json` as a **private** Kaggle dataset named
   `local-assistant-laya-decisions`. Nothing else from the Mac is uploaded.
2. Notebook options: Accelerator = GPU (T4 x2 if your quota offers it; 1 GPU also works),
   Internet = On (pip + base model download only).
3. After the run, download `laya_local_decisions.zip` manually and follow the last cell.
"""),
        code("""
import os, torch
n_gpu = torch.cuda.device_count()
print("GPUs:", n_gpu, [torch.cuda.get_device_name(i) for i in range(n_gpu)])
assert n_gpu >= 1, "Enable a GPU accelerator in Notebook options."
os.environ["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
"""),
        code(f"""
!pip install -q "{LAYA_PIP}" "transformers>=4.48.0" safetensors huggingface_hub
import laya; print("laya", laya.__version__)
"""),
        md("## Data: our questions, labels -> upstream training items"),
        code(f"""
import json, glob, torch
from transformers import AutoTokenizer
from huggingface_hub import snapshot_download
from laya.agent import _fix_tokenizer_config
from laya.common import build_sequence, render_options, QTYPES

DATA = glob.glob("/kaggle/input/*local-assistant-laya-decisions*")[0]
QUESTIONS = json.load(open(f"{{DATA}}/laya_questions.json"))["questions"]
model_dir = snapshot_download("{BASE_MODEL}", revision="{BASE_REVISION}")
_fix_tokenizer_config(model_dir)
tok = AutoTokenizer.from_pretrained(os.path.join(model_dir, "tokenizer"))
cfg = json.load(open(os.path.join(model_dir, "rl_agent_config.json")))
SMOOTH = 0.1

def state_of(ev):  # identical to services/laya/state.py compact_state for final events
    return {{"utterance": ev["text"], "final": bool(ev.get("is_final", True))}}

def items_for(row):
    out = []
    for qid, q in QUESTIONS.items():
        crit = q.get("criteria")
        if q["type"] == "noul":
            k, gold = 2, int(row["label"]["is_command"])
        else:
            keys = list(crit); k, gold = len(keys), keys.index(row["label"][qid])
        target = [SMOOTH / (k - 1)] * k; target[gold] = 1 - SMOOTH
        seq, markers = build_sequence(tok, state_of(row["event"]), {{"t": q["type"], "ins": q["instructions"], "crit": crit}},
                                      cfg.get("max_len", 512), cfg.get("head_max_len", 192))
        assert len(markers) == len(render_options({{"t": q["type"], "crit": crit}})) == k
        out.append({{"ids": seq, "markers": markers, "qtype": QTYPES[q["type"]], "target": target, "label": gold}})
    return out

for split in ("train", "valid"):
    rows = [json.loads(l) for l in open(f"{{DATA}}/{{split}}.jsonl")]
    items = [it for r in rows for it in items_for(r)]
    torch.save(items, f"/kaggle/working/{{split}}_items.pt")
    print(split, len(rows), "rows ->", len(items), "items")
"""),
        md("## Upstream DDP training script (RL + soft-CE), minimally patched"),
        code(train_script),
        code("""
OUTPUT_DIR = "/kaggle/working/laya_local_decisions"
os.environ.setdefault("LAYA_EPOCHS", "4")
!torchrun --standalone --nproc_per_node={n_gpu} /kaggle/working/train_ddp.py {model_dir} {OUTPUT_DIR}
"""),
        md("## Held-out test + parity fixture for the Mac export check"),
        code("""
import laya, numpy as np
agent = laya.Agent(OUTPUT_DIR, device="cuda")
test = [json.loads(l) for l in open(f"{DATA}/test.jsonl")]
ok = {"outcome": 0, "is_command": 0, "tool": 0}
parity = []
for i, r in enumerate(test):
    ans = agent.predict(state_of(r["event"]), QUESTIONS)["answers"]
    ok["outcome"] += ans["outcome"]["choice"] == r["label"]["outcome"]
    ok["tool"] += ans["tool"]["choice"] == r["label"]["tool"]
    ok["is_command"] += (ans["is_command"]["noul"] >= 0.5) == r["label"]["is_command"]
    if i < 40:
        parity.append({"event": r["event"], "answers": ans})
print({k: round(v / len(test), 3) for k, v in ok.items()}, "n =", len(test))
json.dump({"questions": QUESTIONS, "cases": parity}, open(f"{OUTPUT_DIR}/parity_fixture.json", "w"))
"""),
        code("""
# Package for MANUAL download (no Hub upload). Keep this private.
!cd /kaggle/working && rm -rf laya_local_decisions/checkpoint_latest && zip -qr laya_local_decisions.zip laya_local_decisions
print("Download /kaggle/working/laya_local_decisions.zip from the Output tab.")
"""),
        md("""
## On the Mac

```
unzip laya_local_decisions.zip -d var/training/kaggle
services/laya/.venv/bin/python training/laya/export_check.py var/training/kaggle/laya_local_decisions var/training/laya-kaggle-mlx
services/laya/.venv/bin/python training/laya/evaluate.py var/training/laya-kaggle-mlx --out var/training/laya_eval_kaggle.json
```
`export_check.py` converts with `laya_mlx.convert` and fails unless every parity-fixture
argmax matches the GPU run.
"""),
    ]
    nb = {"cells": cells, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
          "generated_by": "training/laya/make_kaggle_notebook.py", "upstream": f"NandhaKishorM/laya@{UPSTREAM_SHA}"},
          "nbformat": 4, "nbformat_minor": 5}
    OUT.write_text(json.dumps(nb, indent=1))
    print(f"wrote {OUT} ({len(cells)} cells)")


if __name__ == "__main__":
    main(sys.argv[1])
