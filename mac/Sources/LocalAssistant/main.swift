import AssistantCore
import Foundation

// Headless modes for measured, reproducible tests (no microphone needed):
//   LocalAssistant --transcribe <audio file>   WhisperKit transcription + timing
//   LocalAssistant --voice-turn <audio file>   transcribe -> controller -> speak reply
//   LocalAssistant --say "<text>"              speak with the installed voice
// No arguments: the push-to-talk app.
let args = CommandLine.arguments

func speakAndWait(_ text: String) async {
    await MainActor.run {
        let s = Speaker(voiceName: ProcessInfo.processInfo.environment["LA_VOICE"])
        s.say(text)
        CLI.keep = s
    }
    while await MainActor.run(body: { CLI.keep?.isSpeaking ?? false }) { try? await Task.sleep(for: .milliseconds(100)) }
}

@MainActor enum CLI { static var keep: Speaker? }

func headless(_ mode: String, _ arg: String) async -> Int32 {
    do {
        if mode == "--say" { await speakAndWait(arg); return 0 }
        #if LOCAL_WHISPER
        let rec = SpeechRecognizer()
        try await rec.load(modelFolder: Paths.whisperModel)
        let samples = try SpeechRecognizer.loadAudioFile(arg)
        let (text, ms) = try await rec.transcribe(samples)
        print(String(format: "[stt] load %.2fs, audio %.2fs, transcribe %.0f ms: %@",
                     await rec.loadSeconds, Double(samples.count) / 16_000, ms, text))
        guard mode == "--voice-turn", !text.isEmpty else { return 0 }
        let t0 = Date()
        final class Box: @unchecked Sendable { var reply = "" }
        let box = Box()
        try await ControllerClient().turn(text: text, source: "owner_voice") { ev in
            switch ev.type {
            case "decision": print("[decision] \(ev["outcome"] ?? "") (\(ev["reason"] ?? "")) \(ev["decision_ms"] ?? "")ms")
            case "action": print(String(format: "[action] ok=\(ev["ok"] ?? "") verified=\(ev["verified"] ?? "") end-of-audio->action %.0f ms", ms + Date().timeIntervalSince(t0) * 1000))
            case "reply": box.reply = ev.text ?? ""; print("[reply] \(box.reply)")
            default: break
            }
        }
        await speakAndWait(box.reply)
        return 0
        #else
        throw AssistantError.notReady("File transcription requires the WhisperKit build.")
        #endif
    } catch {
        FileHandle.standardError.write("error: \(error)\n".data(using: .utf8)!)
        return 1
    }
}

if args.count >= 3, ["--transcribe", "--voice-turn", "--say"].contains(args[1]) {
    let mode = args[1], arg = args[2]
    Task {
        let code = await headless(mode, arg)
        exit(code)
    }
    RunLoop.main.run()
} else {
    AssistantApp.main()
}
