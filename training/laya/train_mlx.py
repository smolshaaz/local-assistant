"""Local MLX fine-tune of the real Laya checkpoint (decision head + top encoder layers).

This is the on-Mac route. The upstream Kaggle notebook (training/laya/laya_finetune_local_decisions.ipynb)
remains the full-encoder route. Objective here = the soft cross-entropy term of the upstream
recipe (the policy-gradient term is omitted); calibration temperatures are refitted on the
validation split, never on training or test data.

Run with the laya venv, other model services stopped:
  services/laya/.venv/bin/python training/laya/train_mlx.py --out var/training/laya-v1
"""
import argparse
import json
import math
import random
import shutil
import time
from pathlib import Path

import mlx.core as mx
import mlx.nn as nn
import mlx.optimizers as optim
import numpy as np
from mlx.utils import tree_flatten

import laya_mlx as laya
from laya_mlx.agent import collate_items

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(__file__).parent / "data"
QUESTIONS = json.loads((ROOT / "config/laya_questions.json").read_text())["questions"]
SMOOTH = 0.1


def state_of(event):  # must match services/laya/state.py compact_state
    return {"utterance": event["text"], "final": bool(event.get("is_final", True))}


def targets_for(label):
    out = {}
    for qid, q in QUESTIONS.items():
        if q["type"] == "noul":
            gold = 1 if label["is_command"] else 0
            k = 2
        else:
            keys = list(q["criteria"])
            gold, k = keys.index(label[qid]), len(keys)
        t = [SMOOTH / (k - 1)] * k
        t[gold] = 1 - SMOOTH
        out[qid] = (t, gold)
    return out


def build_items(agent, rows):
    items = []
    for r in rows:
        prepared, _ = agent.prepare(state_of(r["event"]), QUESTIONS)
        tg = targets_for(r["label"])
        for qid, it in zip(QUESTIONS, prepared):
            t, gold = tg[qid]
            assert len(it["markers"]) == len(t), (qid, r["event"]["text"])
            items.append({**it, "target": t, "gold": gold, "qid": qid})
    return items


def batch_of(agent, chunk):
    # pad to multiples of 32 tokens: fewer distinct shapes -> less allocator growth
    b = collate_items(chunk, agent.tok.pad_token_id, pad_to_multiple=32, max_length=agent.cfg.get("max_len", 512))
    kmax = b["marker_pos"].shape[1]
    tgt = np.zeros((len(chunk), kmax), dtype=np.float32)
    for i, it in enumerate(chunk):
        tgt[i, : len(it["target"])] = it["target"]
    return {k: mx.array(v) for k, v in b.items()}, mx.array(tgt)


def loss_fn(model, b, tgt):
    logits, _ = model(**b)
    logp = nn.log_softmax(logits, axis=-1)
    return -(tgt * logp * b["marker_mask"]).sum(axis=-1).mean()


def raw_logits(agent, items, bs=16):
    out = []
    for i in range(0, len(items), bs):
        b, _ = batch_of(agent, items[i : i + bs])
        logits, _ = agent.model(**b)
        logits = np.asarray(logits.astype(mx.float32))
        out += [logits[j, : len(it["markers"])] for j, it in enumerate(items[i : i + bs])]
    return out


def fit_temperature(zs, golds):
    """Grid-search the NLL-minimizing temperature on held-out calibration items."""
    best, best_t = 1e9, 1.0
    for t in np.exp(np.linspace(math.log(0.5), math.log(5.0), 60)):
        nll = 0.0
        for z, g in zip(zs, golds):
            z = z / t
            nll -= z[g] - (np.log(np.exp(z - z.max()).sum()) + z.max())
        if nll < best:
            best, best_t = nll, float(t)
    return best_t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--lr", type=float, default=2e-5)
    ap.add_argument("--batch", type=int, default=4)
    ap.add_argument("--resume", action="store_true", help="continue from <out>.partial/last.safetensors")
    ap.add_argument("--cache-mb", type=int, default=512, help="MLX buffer-cache cap (8 GB Mac)")
    ap.add_argument("--encoder-layers", type=int, default=2, help="top encoder layers to unfreeze")
    a = ap.parse_args()
    out = Path(a.out)
    if out.exists():
        raise SystemExit(f"{out} exists; refusing to overwrite")
    part = out.with_name(out.name + ".partial")  # per-epoch checkpoints (resumable)
    part.mkdir(parents=True, exist_ok=True)

    random.seed(0)
    mx.random.seed(0)
    mx.set_cache_limit(a.cache_mb * 2**20)
    # Frozen layers stay FP16 (the dtype the service runs); trainable modules are cast to FP32 below.
    agent = laya.load(str(ROOT / "models/laya"), dtype="float16")
    model = agent.model
    rows = {s: [json.loads(l) for l in (DATA / f"{s}.jsonl").read_text().splitlines()] for s in ("train", "valid")}
    train, valid = build_items(agent, rows["train"]), build_items(agent, rows["valid"])

    n_layers = len(model.encoder.layers)
    model.freeze()
    train_mods = [model.head, model.type_emb, model.scorer, *model.encoder.layers[n_layers - a.encoder_layers :]]
    for mod in train_mods:
        mod.set_dtype(mx.float32)
        mod.unfreeze()
    model.train()
    trainable = sum(v.size for _, v in tree_flatten(model.trainable_parameters()))
    # small fingerprint (first 256 values per tensor) to prove parameters changed, without a full copy
    before = {k: np.array(v.reshape(-1)[:256]) for k, v in tree_flatten(model.trainable_parameters())}
    start_epoch = 0
    if a.resume and (part / "last.safetensors").exists():
        model.load_weights(list(mx.load(str(part / "last.safetensors")).items()), strict=False)
        start_epoch = json.loads((part / "state.json").read_text())["epoch"]
        print(f"resumed after epoch {start_epoch}")
    print(f"train items {len(train)} | valid items {len(valid)} | trainable {trainable/1e6:.1f}M params")

    opt = optim.AdamW(learning_rate=a.lr, weight_decay=0.01)
    step_fn = nn.value_and_grad(model, loss_fn)

    def val_loss():
        model.eval()
        ls = [loss_fn(model, *batch_of(agent, valid[i : i + 16])).item() for i in range(0, len(valid), 16)]
        model.train()
        return sum(ls) / len(ls)

    state_file = part / "state.json"
    if start_epoch:
        st = json.loads(state_file.read_text())
        log, best_val = st["log"], st["best_val"]
    else:
        log = {"val_loss": [("start", round(val_loss(), 4))], "train_loss": []}
        best_val = float("inf")
    print("val loss start", log["val_loss"][0][1], flush=True)
    t0, step = time.time(), 0
    for epoch in range(start_epoch, a.epochs):
        random.shuffle(train)
        run = []
        for i in range(0, len(train), a.batch):
            b, tgt = batch_of(agent, train[i : i + a.batch])
            loss, grads = step_fn(model, b, tgt)
            grads, _ = optim.clip_grad_norm(grads, 1.0)
            opt.update(model, grads)
            mx.eval(model.trainable_parameters(), opt.state, loss)
            lv = loss.item()
            assert math.isfinite(lv), f"non-finite loss at step {step}"
            run.append(lv)
            step += 1
            if step % 20 == 0:
                print(f"epoch {epoch+1} step {step} train_loss {sum(run[-20:])/len(run[-20:]):.4f} "
                      f"{(time.time()-t0)/step:.2f}s/step peak {mx.get_peak_memory()/2**30:.2f}GB", flush=True)
        vl = val_loss()
        log["train_loss"].append(round(sum(run) / len(run), 4))
        log["val_loss"].append((f"epoch{epoch+1}", round(vl, 4)))
        print(f"== epoch {epoch+1} train {log['train_loss'][-1]} val {vl:.4f}")
        params = dict(tree_flatten(model.trainable_parameters()))
        mx.save_safetensors(str(part / "last.safetensors"), params)
        if vl < best_val:  # checkpoint selection on validation only
            best_val = vl
            mx.save_safetensors(str(part / "best.safetensors"), params)
        state_file.write_text(json.dumps({"epoch": epoch + 1, "best_val": best_val, "log": log}))
        mx.clear_cache()
    model.load_weights(list(mx.load(str(part / "best.safetensors")).items()), strict=False)
    model.eval()

    changed = {k: float(np.abs(np.array(v.reshape(-1)[:256]) - before[k]).max())
               for k, v in tree_flatten(model.trainable_parameters())}
    n_changed = sum(d > 0 for d in changed.values())
    print(f"parameter tensors changed: {n_changed}/{len(changed)} (max |delta| {max(changed.values()):.2e})")
    assert n_changed > 0, "no parameters changed"

    # Recalibrate temperatures per question type on the validation split (held out from training).
    zs = raw_logits(agent, valid)
    temps = list(agent.cfg.get("temperature", [1.0, 1.0, 1.0]))
    for qt in (0, 2):  # choice, noul (no score questions in our set)
        sel = [(z, it["gold"]) for z, it in zip(zs, valid) if it["qtype"] == qt]
        if len(sel) >= 10:
            temps[qt] = fit_temperature([z for z, _ in sel], [g for _, g in sel])
    print("calibration temperatures (choice, score, noul):", [round(t, 3) for t in temps])

    # Save a standalone laya-mlx checkpoint (FP16 like the source), then verify reload parity.
    out.mkdir(parents=True)
    src = ROOT / "models/laya"
    shutil.copytree(src / "tokenizer", out / "tokenizer")
    (out / "encoder").mkdir()
    shutil.copy(src / "encoder/config.json", out / "encoder/config.json")
    cfg = dict(agent.cfg, temperature=temps, fine_tuned=True, model_name="laya-local-decisions")
    cfg.pop("temperature_by_options", None)
    (out / "rl_agent_config.json").write_text(json.dumps(cfg, indent=2))
    mx.save_safetensors(str(out / "model.safetensors"),
                        {k: v.astype(mx.float16) for k, v in tree_flatten(model.parameters())})
    (out / "mlx_config.json").write_text(json.dumps({"format": "laya-mlx", "format_version": 1, "dtype": "float16",
        "source": "aac6fef/laya-mlx", "revision": "20aed815fc6acde75733882e7ec0e3f28aeb9717",
        "fine_tune": {"script": "training/laya/train_mlx.py", "data": "training/laya/data (synthetic, unreviewed)",
                      "epochs": a.epochs, "lr": a.lr, "encoder_layers": a.encoder_layers,
                      "objective": "soft cross-entropy (upstream CE term), label smoothing 0.1"}}, indent=2))
    (out / "train_log.json").write_text(json.dumps({**log, "best_val": best_val, "trainable_params": trainable,
        "tensors_changed": n_changed, "seconds": round(time.time() - t0, 1),
        "peak_gb": round(mx.get_peak_memory() / 2**30, 2)}, indent=1))

    # Export parity: in-memory trained model (fp32) vs the saved FP16 checkpoint reloaded from disk.
    reloaded = laya.load(str(out))  # default float16, exactly what the service will serve
    probe = valid[:60]
    za, zb = raw_logits(agent, probe), raw_logits(reloaded, probe)
    agree = sum(int(x.argmax() == y.argmax()) for x, y in zip(za, zb))
    pa = [np.exp(x - x.max()) / np.exp(x - x.max()).sum() for x in za]
    pb = [np.exp(y - y.max()) / np.exp(y - y.max()).sum() for y in zb]
    maxdiff = max(float(np.abs(x - y).max()) for x, y in zip(pa, pb))
    print(f"saved {out}; export parity argmax {agree}/{len(probe)}, max prob diff {maxdiff:.4f}")
    assert agree == len(probe), "export changed predictions"


if __name__ == "__main__":
    main()
