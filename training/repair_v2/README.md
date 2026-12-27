# Recovery experiment (isolated from the live assistant)

The v1 adapter was rejected after action exact-match rose by only one example and abstention regressed by six. The v1 test set is now **development data**, since its errors have been inspected. It must not be represented as an untouched final benchmark.

This experiment compares reduced adapter strength, base Qwen with bounded lane-specific demonstrations, and a smaller fresh QLoRA run. The new curriculum has 197 action and 234 text/recovery examples. Targets directly follow the native generation prefix; they do not teach an empty synthetic `<think>` block. Token masking is checked against the actual token IDs. The v1 token-prefix alignment itself was correct; its empty reasoning wrapper was a style mismatch, not proof of the behavioral regression's cause.

`curriculum.jsonl` includes 34 newly authored final probes frozen before candidate evaluation, with hash in `manifest.json`. `development.jsonl` contains the previously inspected cases plus semantic checks. These are small internal authored sets, not an external benchmark. Regex checks supplement, not replace, reading the generated replies.

No predictions from any probe are executed. The experiments leave production source files and current-model links unchanged; the optional launcher described below replaces the running model service for a trial. MLX jobs use the same exclusive training lock and swap watchdog; only one runs at a time. No downloads or paid APIs.

- `probe.py`: greedy text generation; optionally scales the saved adapter or applies fixed context examples.
- `context.py`: request-time instructions and small lane-specific demonstrations.
- `train.py`: fresh base-model experiment, rank 4, four layers, learning rate 0.000005, 60 updates; numbered checkpoints for behavioral selection.
- `watch.py`: subprocess guard. Logs and outputs are under `var/training/repair-v2`.
- `test_repair.py`: validates split separation, schemas, semantic-scoring examples and every training/validation token target.

The live router created in the other workstream has different lane/tool groupings. Any eventual recommendation must be integrated and tested against that runtime separately; these oracle-lane probes are not an end-to-end assistant test.

## What the experiments established

The original full-strength adapter and the 20%-strength version were rejected. The fresh 40-update adapter matched the original development baseline; it was not selected. Successful training is not evidence that an adapter should be installed.

Base Qwen with a fixed reference profile improved the frozen 34-case oracle-lane comparison from 8/15 to 13/15 **strict** tool-call matches and from 18/19 to 19/19 no-tool answers. These are generated-call checks, not actual Mac task execution. `manual-review.json` records scoring limitations: missing closing tags, case differences, an optional timer label, and one overly narrow keyword rubric. The real improvements included preserving literal note/text content and answering a chat rewrite without editing the Mac.

The first live-format adaptation exposed reference-name leakage: a demonstration contact was treated as an antecedent. That version is rejected. The revised runtime profile places demonstrations inside a clearly marked system reference, never as actual conversation history. Reference injection preserves the caller's conversation and tool subset. Two narrow model-side modes additionally remove tools for explicit inline text transformations requested here in chat and for explanations of observed permission-denied results. Real selection edits stay in the action path. Inline mode also handles the controller's existing action nudge without converting the rewrite into a Mac action. These modes do not change routing or executor code.

## Opt-in use and rollback

`start-profile.sh` is an opt-in entrypoint, gated by `runtime-decision.json` and source/schema hashes. It uses the existing local base Qwen weights with **no adapter** and the existing server implementation. The wrapper changes model prompts, the two narrow task modes, and default sampling for main assistant requests. Default main-request temperature is zero, matching the probes; explicitly supplied temperatures and dedicated helper prompts remain unchanged.

It stops/replaces only the model service, then starts the existing Laya and controller services. It does not rewrite their code, change saved model selection, or load either rejected adapter. No demonstration is executed. Actual user requests still pass through the existing router, tool validators and executor. Multi-area tool sets receive instructions without a large example bank. This does not repair the router itself or guarantee arbitrary GUI tasks.

Checks have passed. From the repository root:

```sh
training/repair_v2/start-profile.sh
```

Then open LocalAssistant normally. To return to the original model service:

```sh
training/repair_v2/restore-default.sh
```

Normal app/model restarts may also restore the original entrypoint; this is an opt-in trial, not a persistent installation. Logs: `var/logs/bonsai-profile.log`. The launcher waits for its authenticated local `/profile` endpoint before starting the other services. No internet access or package installation is required.

The HTTP smoke test uses port 18712 and shuts down its own test server. It checks both streamed and non-streamed replies without connecting any generated calls to a tool executor. Broader speech, GUI and real-user workflow evaluation remains separate.

## Final checks and limits

`results.json` records the actual live-format compatibility comparison: strict action matches improved from 7/15 to 10/15, and text/no-tool cases from 17/19 to 19/19. A separate identity/recovery suite passed 18/18. These final counts combine the earlier full runs with targeted retests of the five cases affected by the task-mode changes; they are not a new unseen benchmark. Both original and incrementally combined reports are preserved in `var/training/repair-v2`.

Eight unit tests pass. Real HTTP server smoke tests passed inline rewriting, ambiguous-contact clarification, volume-call generation, and a streamed explanation of the controller's actual permission-error format. Streaming and non-streaming paths were checked. No generated tool call was executed. The selected profile uses base Qwen; neither trained adapter is selected or activated.

This is a bounded local trial, not a claim of general human-level Mac control. Remaining strict action misses and real speech/router/GUI behavior still need real-use evaluation. No training rerun, internet download, or caffeinate is needed to try it.
