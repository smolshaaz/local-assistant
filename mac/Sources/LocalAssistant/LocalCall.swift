import AVFoundation
import Speech
import AssistantCore

/// One local dictation session per turn. Pause the microphone during playback.
@MainActor
final class LocalCall {
    private let engine = AVAudioEngine()
    private var task: SFSpeechRecognitionTask?
    private var debounce: Task<Void, Never>?
    private var generation = 0
    private var tapping = false
    private let recognizer = SFSpeechRecognizer(locale: Locale(identifier: "en-US"))

    func authorize() async -> Bool {
        await withCheckedContinuation { continuation in
            SFSpeechRecognizer.requestAuthorization { continuation.resume(returning: $0 == .authorized) }
        }
    }

    func stop() {
        generation += 1
        debounce?.cancel()
        if tapping {
            engine.stop()
            engine.inputNode.removeTap(onBus: 0)
            tapping = false
        }
        task?.cancel()
        task = nil
    }

    func listen(partial: @escaping (String) -> Void, finish: @escaping (String?) -> Void) throws {
        stop()
        guard let recognizer, recognizer.supportsOnDeviceRecognition, recognizer.isAvailable else {
            throw AssistantError.notReady("English on-device dictation is unavailable. Enable English (US) Dictation in Keyboard settings or type below.")
        }
        let id = generation
        let request = SFSpeechAudioBufferRecognitionRequest()
        request.requiresOnDeviceRecognition = true
        request.shouldReportPartialResults = true
        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        guard format.sampleRate > 0, format.channelCount > 0 else {
            throw AssistantError.notReady("No microphone available.")
        }
        input.installTap(onBus: 0, bufferSize: 1024, format: format) { buffer, _ in
            request.append(buffer)
        }
        tapping = true
        try engine.start()
        task = recognizer.recognitionTask(with: request) { [weak self] result, error in
            let text = result?.bestTranscription.formattedString ?? ""
            let final = result?.isFinal == true
            Task { @MainActor in
                guard let self, self.generation == id else { return }
                if text.isEmpty {
                    if error != nil || final { self.stop(); finish(nil) }
                    return
                }
                partial(text)
                self.debounce?.cancel()
                self.debounce = Task {
                    if !final { try? await Task.sleep(for: .milliseconds(1050)) }
                    guard !Task.isCancelled, self.generation == id else { return }
                    self.stop()
                    finish(text)
                }
            }
        }
    }
}

struct DemoReplies {
    private var note: String?
    mutating func reply(to input: String) -> String {
        let text = input.trimmingCharacters(in: .whitespacesAndNewlines)
        let key = text.lowercased().trimmingCharacters(in: .punctuationCharacters)
        for prefix in ["take a note that ", "take a note ", "remember that ", "remember ", "note "] {
            if key.hasPrefix(prefix) {
                note = String(text.dropFirst(prefix.count))
                return "I’ll remember that for this session."
            }
        }
        if key.contains("note") || key.contains("remember") {
            return note.map { "You asked me to remember: " + $0 } ?? "You haven’t saved a note yet."
        }
        if key.contains("time") && !key.contains("timer") {
            return "It’s " + Date.now.formatted(date: .omitted, time: .shortened) + "."
        }
        if key.contains("date") || key.contains("what day") {
            return Date.now.formatted(date: .complete, time: .omitted)
        }
        if ["hi", "hello", "hey", "hey there"].contains(key) || key.contains("hear me") {
            return "Hey, I’m here. What would you like me to remember?"
        }
        if key.hasPrefix("open ") { return "App control is off in this demo. Nothing was opened." }
        return "I’m running locally in demo mode. I can tell you the time or remember a note for this session."
    }
}

#if !LOCAL_WHISPER
import SwiftUI

@MainActor
final class AssistantModel: ObservableObject {
    @Published var lines: [Line] = []
    @Published var status = "Voice and typing available · Notes last until you quit."
    @Published var inCall = false
    @Published var live = ""
    @Published var draft = ""
    @Published var phase: Phase = .idle
    @Published var speakReplies = true {
        didSet { if !speakReplies && phase == .speaking { interrupt() } }
    }
    let healthy = false
    let level: Float = 0
    private let call = LocalCall()
    private let speaker = Speaker(voiceName: ProcessInfo.processInfo.environment["LA_VOICE"])
    private var replies = DemoReplies()
    private var pending: Task<Void, Never>?

    func start() async {
        speaker.onFinish = { [weak self] in
            guard let self, self.phase == .speaking else { return }
            self.resume()
        }
    }

    func toggleCall() {
        if inCall || pending != nil { endCall(); return }
        speaker.stop()
        phase = .idle
        status = "Checking microphone and speech access…"
        pending = Task {
            defer { pending = nil }
            guard await MicRecorder.permission() else {
                status = "Allow microphone access in Privacy & Security, or type below."
                return
            }
            guard !Task.isCancelled else { return }
            guard await call.authorize() else {
                status = "Allow Speech Recognition in Privacy & Security, or type below."
                return
            }
            guard !Task.isCancelled else { return }
            inCall = true
            resume()
        }
    }

    private func resume() {
        guard inCall else { phase = .idle; status = "Ready · Local demo"; return }
        phase = .listening
        status = "In call · Pause briefly when you’re finished."
        do {
            try call.listen { [weak self] text in
                self?.phase = .hearing
                self?.live = text
            } finish: { [weak self] text in
                guard let self, self.inCall else { return }
                guard let text else {
                    self.endCall()
                    self.status = "Dictation stopped. Start another call or type below."
                    return
                }
                self.respond(text)
            }
        } catch {
            endCall()
            status = String(describing: error)
        }
    }

    func endCall() {
        pending?.cancel()
        inCall = false
        phase = .idle
        call.stop()
        speaker.stop()
        live = ""
        status = "Call ended."
    }

    private func interrupt() {
        speaker.stop()
        resume()
    }

    func orbTapped() {
        if phase == .speaking { interrupt() } else { toggleCall() }
    }

    func sendDraft() {
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        draft = ""
        respond(text)
    }

    private func respond(_ text: String) {
        call.stop()
        speaker.stop()
        live = ""
        let answer = replies.reply(to: text)
        lines.append(Line(role: "you", text: text))
        lines.append(Line(role: "assistant", text: answer))
        if speakReplies {
            phase = .speaking
            status = inCall ? "In call · Microphone paused during playback." : "Speaking on this Mac"
            speaker.say(answer)
        } else { resume() }
    }

    // Demo turns have no controller IDs, so the correction menu stays hidden.
    func markWrong(_ line: Line, shouldBe outcome: String) {}
}
#endif
