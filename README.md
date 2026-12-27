# Local Assistant for macOS

A SwiftUI voice assistant with an animated call orb, live dictation, spoken replies and a keyboard shortcut. This is a partial restoration of the September 2026 project. The default build works without downloading model weights or starting a server.

## Run the Mac app

On macOS 14 or later with Xcode and Swift 5.10 or newer, run these commands from the project root.

```sh
./scripts/build-mac.sh
open mac/build/LocalAssistant.app
```

Click **Start call** or press **Option–Space**. Allow Microphone and Speech Recognition when macOS asks. The demo requires English (US) on-device speech recognition. If that language is unavailable, type in the composer to get spoken replies. Tap the orb to interrupt playback, or use the speaker button to mute it.

Try **Remember that rehearsal is Friday**, then **Read my note**. You can also ask for the time or date. The app keeps one note in memory until you quit. During a call, it pauses the microphone while speaking and resumes listening after playback.

The demo uses macOS speech services and a small set of local rules. It does not run the language models or perform desktop actions. The original WhisperKit path is preserved behind the optional `LA_WHISPER=1` build flag. That path needs separate model files and the local controller and has not been verified in this restoration.

## Run the TypeScript controller demo

Double-click **Demo.command** on your Mac. From a terminal, run `./Demo.command` with Node 24 or newer. The source ZIP needs npm access on first launch to install the locked dependencies.

The demo sends a deliberately overconfident synthetic command signal to the original decision code. Try **Open Safari** followed by **Don't open Safari**. Even with the same signal, the second request is blocked. Try **Set volume to 120%** to see the argument checks.

**Take a note that rehearsal is Friday** writes a real temporary file and verifies its contents. **Read my latest note** reads it back. Type `/exit` to quit and remove the session notes. Desktop actions are previews with a sample app registry. The terminal demo is text-only.

## What survived

- **controller/src** contains the decision rules, extraction, tool validation, local storage and service clients. The demo entry point is new.
- **mac/Sources** contains the Swift interface, microphone, transcription and Mac action code.
- **services** contains the Python Laya and Bonsai servers. **training** includes later Qwen experiments.
- **archive** preserves a later router and test excerpts separately because their matching controller revision was incomplete.
- **ORIGINAL.md** and **PROGRESS.md** describe the historical build. Their results and setup instructions apply to that environment.

The core files were reconstructed from September 24 file writes and edits. September 27 sessions supplied later experiments and fragments. The exact final tree, Git history, checkpoints, original datasets, recorded answers and some supporting files are missing. The original model-backed pipeline and training jobs have not been run.

## Verification

In `controller`, run `npm run typecheck` and `npm test`. Rule tests use synthetic classifier inputs when recordings are absent. Two replay tests require the original data and skip without it. The macOS demo, terminal launcher, lockfile, finer note timestamps and missing-data handling were added during recovery.
