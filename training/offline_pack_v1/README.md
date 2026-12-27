# Offline Mac assistant curriculum — isolated experiment

This folder is the entire change. No production code, prompts, model pointers, existing datasets, or Claude's routing work were changed. No new downloads, package installation, or runtime tool execution are needed. No training has been performed by Codex.

## What this is

301 newly authored synthetic examples in 137 scenario families, covering 38 of the 41 tools in the saved tool schema. Includes actions, natural chat, negation, exact strings, a little Hinglish, clarification, corrections, follow-ups, tool-result grounding, failures, prompt injection in retrieved text, and dependent actions. Tool results are fictional fixtures, not observations of this Mac. The examples are not owner-approved gold labels. This is a targeted behavior curriculum, not an encyclopedic knowledge dataset or a guarantee of better performance.

- `curriculum.jsonl`: readable examples, family, lane, split, provenance, expected call or answer.
- `data/{train,valid,test}.jsonl`: Qwen/MLX-LM chat-template exports, with assistant-only loss.
- `tools.snapshot.json`: frozen registry from this repository, not a new tool implementation.
- `manifest.json`: counts, tool coverage, and dataset hashes.
- `build.py`: deterministic source of every example; uses the Python standard library.
- `run.py`: local preflight, baseline generation, QLoRA, validation checkpoint selection, candidate generation.
- `evaluate.py`: generates text without ever executing tools.

We deliberately do not invent owner shortcut/workflow names. `run_shortcut`, `run_workflow`, and the broad `do_task` escape hatch have no positive training targets in this version. Existing 1,793 examples are left intact and are NOT silently mixed in: their labels and split membership need review before combination. Adding many mechanical paraphrases would inflate the count without adding equivalent capability.

## Run when Claude is finished

Finish Claude's work first. Quit the LocalAssistant menu-bar app using its Quit command, so it cannot restart services. Close heavy apps before leaving. Use the terminal commands below. They stop only the local assistant services via the existing script; the new runner itself never stops/restarts production.

```sh
cd ~/Projects/local-assistant
services/bonsai/.venv/bin/python training/offline_pack_v1/run.py --check
scripts/stop.sh
mkdir -p var/training/offline-pack-v1
nohup caffeinate -i services/bonsai/.venv/bin/python -u training/offline_pack_v1/run.py > var/training/offline-pack-v1/console.log 2>&1 < /dev/null &
echo "Training launcher PID: $!"
```

Keep the laptop plugged in and the lid open. `caffeinate -i` prevents idle sleep, not lid-close sleep or power loss. You can close the terminal after starting the `nohup` job. This is a fresh experiment; do not also run `overnight.sh`, `pretrain.sh`, or another model training.

Check progress:

```sh
tail -f var/training/offline-pack-v1/console.log
```

The console prints a timestamped result directory and stage-log path. The detailed `train.log` there shows loss, speed, and MLX peak memory. `before.log` and `after.log` show evaluation progress. Ctrl-C on `tail` stops viewing the log, not the job. If necessary, stop the runner using the PID stored in `var/training/.lock` after verifying it is this job; it cleans up its training subprocess.

Bring back the timestamped directory's `report.json`, `train.log`, `before.json`, and `after.json`. If it failed, bring `failure.txt` and the console/stage log. The assistant remains stopped; after the job exits, start it again with `scripts/start.sh` and open `mac/build/LocalAssistant.app`. The candidate adapter is never automatically activated.

## Memory and time

Verified locally: 8 GB unified memory, Qwen3-4B-Instruct-2507 4-bit weights already present, MLX-LM 0.31.3, tokenizer/export compatibility. Training uses batch 1, the last 4 layers, rank 8, 1,024-token maximum, gradient checkpointing, 128 MB MLX allocator cache, and learning rate 0.00002. Default is about two passes over training data. Preflight refuses silent truncation. The 128 MB cache limit is NOT a total process memory cap.

The runner stops its child process if swap grows by more than 768 MB in a stage, a local assistant service appears, or a stage exceeds eight hours. It requires 4 GB free disk and an exclusive lock compatible with the existing trainer's lock filename. This reduces contention but is not an OS-enforced RAM sandbox. Do not launch the older trainer concurrently; its locking implementation is not atomic.

Allow several hours; there is no measured runtime or peak-memory result for THIS curriculum yet. An earlier repository smoke test reported roughly 10 seconds per step for a different Qwen configuration. Use this run's own logs for the actual speed. Failure preserves logs and checkpoints. Restarting this script starts a new experiment; exact optimizer-state resume is not implemented.

## Evaluation and integration limits

Family splits keep authored sibling phrasings, negatives, and recovery traces together. Related concepts across families still overlap: this is a small synthetic development benchmark, not a blind real-world benchmark. A callback saves weights at the moment their validation loss is measured; the final weights are also evaluated. If iteration 0 wins, the report records that training did not beat the initial validation loss. Validation loss selects a saved checkpoint; test generations are evaluated only afterward, against base Qwen with identical prompts. The comparison does not include any currently deployed adapter, runtime routing, retrieval, ASR, GUI reliability, or latency through the full app.

Tool names and arguments are checked exactly. No-tool rate measures only abstaining from tool syntax and producing nonempty text, not whether a reply is correct or useful. Text answers, false-success claims, and recovery quality require manual review in the saved generations. Exact text match is only a diagnostic because good paraphrases are valid.

The lanes in this pack are curriculum groupings supplied directly to Qwen. They are NOT Claude's Laya label schema. No Laya training is scheduled. Once Claude finishes, map its runtime tool subsets and system prompt to this format, compare against the deployed model, and only then decide whether to activate an adapter. The supported tool schema is frozen; preflight reports whether the live exported schema still matches it.

## Getting closer to a convincing assistant on this Mac

More behavior data can improve choosing tools, arguments and replies. It cannot install capabilities or turn a 4B model into an unrestricted human operator. The most valuable next data comes from actual failures, paired with the correct action and the observed result.

Useful next work, after Claude's current changes:

1. Collect reviewed failure→correction→verified-outcome examples; keep a future test set separate from both training and example retrieval.
2. Prefer structured accessibility observations, stable UI identifiers, and task-specific actions. Add real implementations for missing capabilities before teaching tool calls for them.
3. Keep one active model workload at a time and provide only task-relevant state. Long unfiltered history and full tool lists consume this Mac's budget.
4. Store preferences and searchable procedural notes outside model weights; retrieval can bring back the right information without continual retraining.
5. Use short plans with explicit completion checks, cancellation, and recovery. Train on genuine failures instead of fictional endless-success traces.
6. Treat vision as an optional measured fallback after accessibility/OCR. It would require additional locally available weights and runtime support; none were downloaded here.

An offline assistant can operate supported local apps. Network-dependent services still need a network, and some tasks require permissions or human input. The best achievable version here is fast, well-grounded, and good at a growing library of real workflows—not a promise of universal autonomy.

## Verification completed

Offline tokenizer/template preflight passed: all 301 examples fit, maximum 934 tokens. Seven CPU-only tests passed for schema rejection, lane boundaries, split isolation, malformed tool syntax, nonzero subprocess exits, swap-stop cleanup, and inference-service contention. These checks do not prove Qwen training will finish or improve quality. No GPU training was started because the assistant and Claude were active.
