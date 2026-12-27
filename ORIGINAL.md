# Local Assistant (Laya + Bonsai), fully on-device

Speak (or type), and the Mac acts. **Laya** decides whether you asked for an action and which one.
Code validates it and runs it, then verifies the result. Everything conversational goes to **Bonsai**,
which answers aloud in an installed macOS voice. Speech is transcribed locally by WhisperKit (`base.en`).
There are no paid services, no cloud models, and nothing listens on the network beyond `127.0.0.1`.

## Quick start

```
scripts/bootstrap.sh     # once: verify models, create venvs, npm deps, build the Mac app (no weight downloads)
scripts/start.sh         # start Laya, Bonsai and the controller
open mac/build/LocalAssistant.app
```
Hold **⌥Space** (anywhere) or the mic button, speak, and release. Try:
"Open Calculator", "Set the volume to 30 percent", "Take a note that the rent is due Friday",
"Read my latest note", "Why is the sky blue?", "Don't open Safari".
Typing in the app or `scripts/ask "open notes"` works too. `scripts/doctor.sh` checks everything, and
`scripts/stop.sh` stops it all.

## Layout
- `services/laya`, `services/bonsai`: model services, each with its own venv (laya-mlx vs mlx-lm)
- `controller/`: TypeScript (Hono + Zod) decision adapter, tools, SQLite memory/audit/corrections
- `mac/`: SwiftUI push-to-talk helper (WhisperKit STT, AVSpeechSynthesizer output)
- `config/`: Laya questions, aliases, projects, workflows, the Bonsai system prompt
- `training/`: dataset converters, the Bonsai LoRA config and evaluator, the Laya MLX trainer and Kaggle notebook
- `models/`, `var/`: weights and local state (git-ignored)

Status, measurements and next steps are in [PROGRESS.md](PROGRESS.md). The design spec is [BUILD_SPEC.md](BUILD_SPEC.md).
