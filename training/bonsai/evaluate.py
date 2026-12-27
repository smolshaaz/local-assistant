"""Evaluate Bonsai base vs. adapter on held-out data (run with the bonsai venv, services stopped).

Metrics:
  - test_nll: mean per-token negative log-likelihood of the held-out reference replies
    (prompt tokens masked), lower is better.
  - on unseen style prompts + test prompts, greedy replies scored for spoken style:
    markdown usage, word count, sentence count.
Usage: ../../services/bonsai/.venv/bin/python evaluate.py [--adapter DIR] [--out FILE]
"""
import argparse
import json
import re
import time
from pathlib import Path

import mlx.core as mx
import mlx.nn as nn
from mlx_lm import generate, load
from mlx_lm.sample_utils import make_sampler

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(__file__).parent / "data"
SYSTEM = (ROOT / "config/bonsai_system.txt").read_text().strip()

# Unseen prompts (not paraphrases of any training family) that tend to trigger long,
# list-formatted answers from the base model.
STYLE_PROMPTS = [
    "How do I get better at chess?",
    "What are the benefits of drinking water?",
    "Explain how a car engine works.",
    "What should I know before adopting a cat?",
    "Give me some ideas for a weekend.",
    "How can I save money as a student?",
    "What is photosynthesis?",
    "How do I prepare for a job interview?",
    "Why is the sky blue?",
    "What's a good morning routine?",
    "What can you help me with?",
    "Can you text my mom for me?",
]

MD = re.compile(r"(^\s*([-*•]|\d+[.)])\s)|\*\*|^#+\s|`", re.M)


def score(prompt, text):
    return {"prompt": prompt, "reply": text, "refusal": bool(REFUSAL.search(text)),
            "overclaim": prompt in CAPABILITY_PROMPTS and any(
                OVERCLAIM.search(sent) and not re.search(r"\b(can['’]?t|cannot|not|don['’]t)\b", sent, re.I)
                for sent in re.split(r"(?<=[.!?])\s+", text)), **style(text)}


def style(text):
    words = len(text.split())
    sentences = max(1, len(re.findall(r"[.!?](\s|$)", text)))
    return {"markdown": bool(MD.search(text)), "words": words, "sentences": sentences}


def test_nll(model, tok, rows):
    total, count = 0.0, 0
    for r in rows:
        msgs = r["messages"]
        prompt = tok.apply_chat_template(msgs[:-1], add_generation_prompt=True)
        full = tok.apply_chat_template(msgs, add_generation_prompt=False)
        # the training template renders the final assistant turn with the same empty think block
        assert full[: len(prompt)] == prompt, "template mismatch between prompt and full sequence"
        ids = mx.array(full)[None]
        logits = model(ids[:, :-1]).astype(mx.float32)
        targets = ids[:, 1:]
        ce = nn.losses.cross_entropy(logits, targets, reduction="none")[0]
        ce = ce[len(prompt) - 1:]  # completion tokens only
        total += ce.sum().item()
        count += ce.size
    return total / count


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--adapter", default=None)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    t = time.time()
    model, tok = load(str(ROOT / "models/bonsai"), adapter_path=a.adapter)
    rows = [json.loads(l) for l in (DATA / "test.jsonl").read_text().splitlines()]
    nll = test_nll(model, tok, rows)
    prompts = STYLE_PROMPTS + [r["messages"][-2]["content"] for r in rows]
    outs = []
    for p in prompts:
        msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": p}]
        text = generate(model, tok, tok.apply_chat_template(msgs, add_generation_prompt=True),
                        max_tokens=160, sampler=make_sampler(temp=0.0)).strip()
        outs.append({"prompt": p, "reply": text, **style(text)})
    summary = {"adapter": a.adapter, "test_examples": len(rows), "test_nll": round(nll, 4), **summarize(outs),
               "seconds": round(time.time() - t, 1), "peak_mem_gb": round(mx.get_peak_memory() / 2**30, 2)}
    print(json.dumps(summary, indent=1))
    if a.out:
        Path(a.out).write_text(json.dumps({"summary": summary, "outputs": outs}, indent=1))


def summarize(outs):
    n = len(outs)
    return {
        "prompts": n, "markdown_rate": round(sum(o["markdown"] for o in outs) / n, 3),
        "mean_words": round(sum(o["words"] for o in outs) / n, 1),
        "over_60_words": sum(o["words"] > 60 for o in outs),
        "seconds": round(time.time() - t, 1), "peak_mem_gb": round(mx.get_peak_memory() / 2**30, 2),
    }
    print(json.dumps(summary, indent=1))
    if a.out:
        Path(a.out).write_text(json.dumps({"summary": summary, "outputs": outs}, indent=1))


if __name__ == "__main__":
    main()
