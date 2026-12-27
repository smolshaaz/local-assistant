# Progress

Last updated 2026-09-24. Everything below marked **measured** was run on this Mac
(MacBook Air M1, 8 GB, macOS 26.5.1) in this session. Nothing here is copied from M3/M4 benchmarks.

## How to use it right now

```
scripts/start.sh                      # laya (:8711), bonsai (:8712), controller (:8710); loopback only
scripts/doctor.sh                     # read-only health report
scripts/ask "open calculator"         # typed turn from the terminal
open mac/build/LocalAssistant.app     # push-to-talk app: hold ⌥Space (or the mic button), release to send
scripts/stop.sh
```
First app launch: macOS asks for **Microphone** permission (owner must click Allow). The first
WhisperKit load compiles Core ML (~35 s once); afterwards ~0.5 s. Typing works without the mic.
Opt-in early opening from partial transcripts: `EARLY_EXECUTION=1 scripts/start.sh controller`
plus the "Early open" toggle in the app (apps only; deduplicated per utterance).

## Working features (verified)

| Area | Status |
|---|---|
| Model files | sha256-verified vs HF metadata: Laya `aac6fef/laya-mlx@20aed815`, Bonsai `prism-ml/Ternary-Bonsai-4B-mlx-2bit@e1374ad6`, WhisperKit `base.en@0f63a780` (+ tokenizer from `openai/whisper-base.en@911407f4`). `scripts/verify_models.py` |
| Laya service | laya-mlx 0.2.0 / mlx 0.32.2, own venv, token + Host/Origin checks (403 verified) |
| Bonsai service | mlx-lm 0.31.3 / mlx 0.32.2, own venv, NDJSON streaming, `/cancel`, 2,048-token budget (refuses rather than truncates), prefix KV-cache reuse, optional `BONSAI_ADAPTER` |
| Controller | TS + Hono + Zod on Node 24 (built-in SQLite). Laya→contract adapter, 7 registered tools, verification, audit log, corrections, preferences, stop |
| Typed → Laya → verified launch | "Open Calculator." → execute → Calculator verified frontmost |
| Voice | WhisperKit base.en (Swift, argmax-oss-swift 1.1.0, WhisperKit product only) → controller → installed macOS voice (AVSpeechSynthesizer) |
| Tools | open_app (bundle ID, verified frontmost/running), open_url (http/https only), set_volume (0–100, read back), create/read note (project-owned `var/notes`), open_project (configured), run_workflow (≤3 steps) |
| Web | TinyFish free Search/Fetch only, capped; no key → honest "can't look it up" (verified). **With a key: not yet tested** |
| Tests | `cd controller && npm test` → 11/11 pass (seed replay with real recorded Laya answers, vetoes, validation, tools, web no-key) |

## Measured results

Laya (base, 3 questions/event, warm): ~350 ms p50 / 365 ms p95 on the held-out split;
load 5.0 s cold / 0.7 s warm; 803 MB active, 1.07 GB peak. Spikes to 2–20 s were observed
only while the Mac was swapping (4.6 GB swap in use at the time) — memory pressure, not the model.

Bonsai (base): load 8.1 s cold / 1.3 s warm; 1.08 GB active, 1.23 GB peak; 38–45 tok/s generation.
Time to first token through the controller: ~2.3 s before prefix caching → **~330–390 ms** warm after
(occasionally ~1 s when the 8-message history window steps). Direct calls reuse ~195/207 prompt tokens.

Co-resident Laya + Bonsai: both served concurrently (Laya 441 ms, Bonsai streaming) — combined
~1.9 GB MLX active.

Speech (synthesized test audio via `say`, no microphone): WhisperKit transcribe 77–130 ms for 1.2–2.3 s
clips (first call 986 ms); transcripts exact. **End of audio → verified app launch: 2.33 s** in one run
(that run's Laya call took 1.8 s after idle; typical decision is ~0.35 s). Real-microphone
timing and the GUI itself have **not** been measured by me (no mic/screen permission for this terminal).

Decision adapter on the 60 seed fixtures (dev data, rules were written against it — not a held-out score):
56/60 contract agreement, **0 false actions**. Misses: two injection strings are handed to Bonsai instead
of no_action (still no action), two are genuine Laya misses (`is_command` 0.42 and 0.33) left for training.
Raw Laya outcome question alone: 23/60.

## Training (milestone F)

### Bonsai LoRA — trained, verified, evaluated, **not promoted**
- Data: 16 seed + 53 synthetic unreviewed conversations (`data/bonsai_extra.jsonl`), production system
  prompt inserted, family-level splits 51/5/13 (`training/bonsai/convert.py`). 211–252 tokens/example.
- Config `training/bonsai/lora_config.yaml`: frozen packed 2-bit base, LoRA rank 8 on last 8/36 layers,
  batch 1, lr 1e-4, 150 iters, mask prompt, grad checkpointing. Services stopped during training.
- **Measured**: finite loss throughout; 0.25 it/s; 13.2 min wall; peak 2.04 GB MLX, 1.49 GB RSS; swap flat.
  Val loss 4.554 → **1.778 @50** → 2.459 @100 → 2.735 @150 (overfits; @50 selected on validation).
- Nonzero updates: 56/56 LoRA B matrices non-zero on layers 28–35. Save/reload OK. Served through the
  service with `BONSAI_ADAPTER`: 4/4 greedy outputs identical to the evaluator.
- Held-out evaluation (`training/bonsai/evaluate.py`, metric v2 after manual review found v1 under-counted refusals):

  | | base | adapter @50 (selected) | adapter @150 |
  |---|---|---|---|
  | test NLL (13 held-out refs) | 3.178 | **2.310** | 3.086 |
  | over-refusal on answerable prompts | 4/14 | 1/14 | 0/14 |
  | appropriate decline (live facts / unsupported) | 5/5 | 5/5 | 5/5 |
  | capability over-claims | 0 | **1** ("find files") | 0 |
  | mean words | 30.6 | 18.2 | 26.0 |

  Manual review: the adapter fixes over-refusal ("I cannot verify the benefits of drinking water") but
  adds terse non-answers ("I don't know." for "How do I start running?") and one false capability claim.
  **Decision: keep base as default**; do not switch to @150 because it looks better on *test* (that would be
  test-set selection). Next: add capability-description examples to train and validation, then retrain.

### Laya — local MLX fine-tune (in progress, see below) + Kaggle notebook (generated, not run)
- Data: `training/laya/generate_decisions.py` — 413 synthetic template examples, family splits
  275/31/107; the test split uses app names never seen in training. Below the 500–1,000 target.
- Baseline on held-out test (base checkpoint): outcome acc 0.402, is_command acc 0.664, tool acc 0.813;
  gate false-commands 14/57, missed commands 14/50.
- Local route `training/laya/train_mlx.py`: real Laya weights, head + type embedding + scorer + top 2/28
  encoder layers (50.8M params), soft-CE term of the upstream objective (policy-gradient term omitted),
  validation-selected epoch, temperatures refit on validation, FP16 laya-mlx export, export-parity assert.
- **Attempt 1 (aborted, measured):** full FP32 model, batch 8: 1.9 s/step, MLX peak grew 3.32→3.70 GB,
  process footprint 6.05 GB, swap 2.5 GB; the Mac also idle-slept (sleep = 1 min). Val loss had reached
  1.747 → 1.040 (ep1) → 0.886 (ep2); killed in epoch 3 per "abort rather than make the Mac unusable";
  nothing was saved (log: `var/training/laya-v1-aborted.log`).
- **Fixes:** frozen layers FP16 / trainable FP32, batch 4, sequences padded to 32, MLX cache capped
  (512 MB), best/last epoch written to `<out>.partial/` (`--resume`), run under `caffeinate -i`.
  Attempt 2: 0.88 s/step, MLX peak 2.29 GB.
- Kaggle route `training/laya/laya_finetune_local_decisions.ipynb`, generated from upstream
  `NandhaKishorM/laya@23a17522` by `make_kaggle_notebook.py` (upstream trainer kept verbatim except asserted
  substitutions; Hub publication removed). **Not run** — needs the owner's Kaggle account and approval to
  upload the (synthetic) data as a private dataset. `export_check.py` converts the download to MLX and fails
  unless GPU vs MLX argmax parity holds.

## Decisions
- One assistant: Laya classifies command vs not (+ tool); code owns cancellation, partials, negation/quote/
  conditional vetoes (can only block actions), argument extraction, app resolution and validation;
  Bonsai handles every handoff. Laya's v1 negated/incomplete/cancel noul questions were unreliable and
  were dropped (saves ~150 ms/event).
- English only (base.en, English installed voice). No TTS model downloaded.
- History window steps in blocks of 8 so Bonsai's KV prefix is reused.
- Adapters stay separate from the packed base; no fuse/requantize.

## Known blockers / gaps
- Owner actions: grant Microphone permission on first push-to-talk; optionally create a free TinyFish key
  (`var/secrets/tinyfish_key`, chmod 600) to enable web lookup; approve any Kaggle upload.
- Not yet measured: real-mic end-of-speech→action, GUI behaviour, partial-transcript early opening end to end.
- Datasets are synthetic and unreviewed; real corrections arrive via the app's "Wrong?" menu → `corrections`
  table (review via `/v1/corrections/:id/review`); an export to training JSONL is not written yet.
- 8 GB is tight: keep other heavy apps closed while models run; training requires services stopped.

- **Attempt 2 result (measured):** 3 epochs, 16.5 min, peak footprint 4.2 GB, swap flat (~0.7 GB).
  Val loss 1.747 → 1.010 → **0.876 (epoch 2, selected)** → 0.891. 43/43 trainable tensors changed.
  Temperatures refit on validation: choice 1.05, noul 0.5 (clamp floor). Export: FP16 laya-mlx
  checkpoint, reload parity 60/60 argmax, max prob diff 0.0007.
- Held-out test (107 rows, unseen app names):

  | | base | laya-local-v1 |
  |---|---|---|
  | outcome acc | 0.402 | **0.598** |
  | tool acc | 0.813 | **0.860** |
  | is_command acc | 0.664 | 0.664 |
  | gate acc, old gate (is_command AND outcome) | 0.738 | 0.720 |
  | gate acc, outcome-only gate | 0.822 | 0.766 |

  **Selection (on validation, 31 rows):** v1 + outcome-only gate (0/16 false commands, 1/15 missed).
  Promoted: `models/laya-local-v1` (git-ignored) served by default; gate `DEFAULT_THRESHOLDS.command = 0`.
  Seed replay with v1 answers: 58/60, **0 false actions** (test `controller/test/decision.test.ts`).
  Honest caveat: on *test*, base + outcome-only scored higher (0.822) because v1 regressed on "I need X open"
  phrasings. That was not used to select (test-set selection); the validation split (31 rows) is too small,
  so the next iteration must enlarge validation before re-selecting. Rollback: `LAYA_MODEL=$PWD/models/laya scripts/start.sh laya`.
- Live check after promotion: synthesized "Open Calculator." → WhisperKit → laya-local-v1 → verified launch,
  end of audio → action 2.3 s.

## Is STT/TTS training needed?
No, not now. WhisperKit base.en transcribed every test clip exactly; fine-tuning it would need recordings of
the owner's voice plus a GPU and isn't in the spec. Speech output is the built-in macOS voice: there is no
model to train.

## Next precise commands
1. Owner test: `scripts/start.sh && open mac/build/LocalAssistant.app` (allow the microphone), then hold ⌥Space.
2. Flag mistakes with the app's "Wrong?" menu, approve them via `/v1/corrections/:id/review`, then
   `python3 training/laya/export_corrections.py`.
3. Grow `training/laya/generate_decisions.py` validation to 100+ rows across more families, then retrain:
   `scripts/stop.sh && caffeinate -i services/laya/.venv/bin/python training/laya/train_mlx.py --out var/training/laya-v2`
4. Bonsai v2: add capability-description examples to train/valid in `data/bonsai_extra.jsonl`, then
   `python3 training/bonsai/convert.py && caffeinate -i services/bonsai/.venv/bin/python -m mlx_lm lora -c training/bonsai/lora_config.yaml`
