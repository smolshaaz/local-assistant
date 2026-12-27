import AppKit
import AssistantCore
import AVFoundation
import Carbon.HIToolbox
import SwiftUI

struct Line: Identifiable {
    let id = UUID()
    let role: String      // "you", "assistant", "action"
    var text: String
    var meta: String = ""
    var turnId: Int?
    var outcome: String?
}

enum Phase { case idle, listening, hearing, thinking, speaking }

#if LOCAL_WHISPER
final class Box<T>: @unchecked Sendable { var value: T; init(_ v: T) { value = v } }

@MainActor
final class AssistantModel: ObservableObject {
    @Published var lines: [Line] = []
    @Published var status = "Loading speech model…"
    @Published var inCall = false
    @Published var live = ""          // live transcript while you talk
    @Published var level: Float = 0
    @Published var draft = ""
    @Published var speakReplies = true
    @Published var phase: Phase = .idle
    @Published var healthy = true
    private var phaseTimer: Timer?

    private let recognizer = SpeechRecognizer()
    private let audio = CallAudio()
    private let client = ControllerClient()
    private let plainSpeaker = Speaker(voiceName: ProcessInfo.processInfo.environment["LA_VOICE"])
    private let voice: AVSpeechSynthesisVoice? = {
        let name = ProcessInfo.processInfo.environment["LA_VOICE"]
        return name.flatMap { n in AVSpeechSynthesisVoice.speechVoices().first { $0.name == n } } ?? AVSpeechSynthesisVoice(language: "en-US")
    }()
    private var utteranceId = UUID().uuidString
    private var earlyText: String?        // text already acted on from a pause (early execution)
    private var liveTask: Task<Void, Never>?
    private var ready = false

    func start() async {
        do {
            try await recognizer.load(modelFolder: Paths.whisperModel)
            ready = true
            status = "Ready. Press ⌥Space or the phone button to start a call. You can also type."
        } catch {
            status = "Speech model failed to load: \(error). Typing still works."
        }
        healthy = await client.healthy()
        if !healthy { status += "  Services not running — run scripts/start.sh" }
        // Speaking -> back to listening when playback ends.
        phaseTimer = Timer.scheduledTimer(withTimeInterval: 0.15, repeats: true) { [weak self] _ in
            Task { @MainActor in
                guard let self, self.phase == .speaking else { return }
                if !(self.audio.isSpeaking || self.plainSpeaker.isSpeaking) { self.phase = self.inCall ? .listening : .idle }
            }
        }
        audio.onSpeechStart = { [weak self] in Task { @MainActor in self?.speechStarted() } }
        audio.onPause = { [weak self] a in Task { @MainActor in await self?.paused(a) } }
        audio.onUtteranceEnd = { [weak self] a in Task { @MainActor in await self?.utteranceEnded(a) } }
        audio.onLevel = { [weak self] l in Task { @MainActor in self?.level = l } }
    }

    // MARK: call

    func toggleCall() { inCall ? endCall() : startCall() }

    /// Orb tap: interrupt speech if talking, otherwise start/end the call.
    func orbTapped() {
        if phase == .speaking { stopSpeaking(); Task { await client.stop() }; phase = inCall ? .listening : .idle; return }
        toggleCall()
    }

    func startCall() {
        guard ready else { status = "Speech model still loading…"; return }
        Task {
            guard await MicRecorder.permission() else {
                status = "Microphone permission denied: System Settings › Privacy & Security › Microphone. Typing still works."
                return
            }
            _ = MacActions.accessibilityTrusted(prompt: true)  // needed for typing/keys; macOS shows its dialog once
            do {
                try audio.start()
                inCall = true
                phase = .listening
                status = audio.echoCancellation ? "In call · talk over me any time to interrupt"
                                                : "In call · this audio setup has no echo cancellation, tap the orb to interrupt"
            } catch { status = "Couldn't start the microphone: \(error)" }
        }
    }

    func endCall() {
        liveTask?.cancel()
        audio.stop()
        inCall = false
        live = ""
        phase = .idle
        status = "Call ended."
    }

    private func speechStarted() {
        if audio.isSpeaking { audio.stopSpeaking() }          // barge-in
        Task { await client.stop() }                          // cancel a reply still generating
        utteranceId = UUID().uuidString
        earlyText = nil
        live = ""
        phase = .hearing
        liveTask?.cancel()
        liveTask = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(450))
                guard let self, let buf = self.audio.currentUtterance(), buf.count > 8_000 else { continue }
                if let (t, _) = try? await self.recognizer.transcribe(buf), !t.isEmpty, !Task.isCancelled { self.live = t }
            }
        }
    }

    /// Short pause: the command may be complete. The controller acts early only for clear
    /// app-opening commands; everything else waits for the end of the utterance.
    private func paused(_ samples: [Float]) async {
        guard let (text, _) = try? await recognizer.transcribe(samples), !Hallucination.isNoise(text) else { return }
        live = text
        let id = utteranceId
        let acted = Box(false)
        try? await client.turn(text: text, source: "owner_voice", isFinal: false, utteranceId: id, stablePrefix: true) { ev in
            if ev.type == "action", (ev["ok"] as? Bool) == true { acted.value = true }
        }
        if acted.value, id == utteranceId {
            earlyText = text
            lines.append(Line(role: "you", text: text, meta: "acted at pause"))
            lines.append(Line(role: "action", text: "✓ early action"))
        }
    }

    private func utteranceEnded(_ samples: [Float]) async {
        let released = Date()
        liveTask?.cancel()
        guard let (text, sttMs) = try? await recognizer.transcribe(samples), !Hallucination.isNoise(text) else {
            live = ""; if phase == .hearing { phase = .listening }; return
        }
        live = ""
        let norm = { (s: String) in s.lowercased().filter { $0.isLetter || $0.isNumber } }
        if let e = earlyText, norm(e) == norm(text) { phase = .listening; return }   // already done at the pause
        if earlyText != nil { utteranceId = UUID().uuidString }   // user kept talking: new request
        await send(text, source: "owner_voice", released: released, sttMs: sttMs)
    }

    // MARK: turns

    func sendDraft() {
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        draft = ""
        stopSpeaking()
        utteranceId = UUID().uuidString
        Task { await send(text, source: "owner_typed", released: Date(), sttMs: 0) }
    }

    func send(_ text: String, source: String, released: Date, sttMs: Double) async {
        lines.append(Line(role: "you", text: text, meta: source == "owner_voice" ? String(format: "heard in %.0f ms", sttMs) : ""))
        status = inCall ? "In call" : "Ready"
        phase = .thinking
        let reply = Line(role: "assistant", text: "")
        lines.append(reply)
        do {
            try await client.turn(text: text, source: source, utteranceId: utteranceId) { ev in
                await MainActor.run { self.handle(ev, replyId: reply.id, released: released) }
            }
        } catch {
            update(reply.id) { $0.text = "Assistant unavailable: \(error)" }
        }
        if let i = lines.firstIndex(where: { $0.id == reply.id }) {
            if lines[i].text.isEmpty { lines.remove(at: i) } else if speakReplies { speak(lines[i].text) }
        }
        if phase == .thinking { phase = inCall ? .listening : .idle }
    }

    private func speak(_ text: String) {
        phase = .speaking
        if inCall { audio.say(text, voice: voice) } else { plainSpeaker.say(text) }
    }

    private func stopSpeaking() { audio.stopSpeaking(); plainSpeaker.stop() }

    private func update(_ id: UUID, _ change: (inout Line) -> Void) {
        if let i = lines.firstIndex(where: { $0.id == id }) { change(&lines[i]) }
    }

    private func handle(_ ev: TurnEvent, replyId: UUID, released: Date) {
        switch ev.type {
        case "decision":
            let outcome = ev["outcome"] as? String ?? "?"
            update(replyId) { $0.outcome = outcome; $0.meta = "\(outcome) · \(ev["reason"] ?? "")" }
        case "action":
            let ok = (ev["ok"] as? Bool) == true
            if ok, let c = ev["client"] as? [String: Any] { perform(c) }
            let meta = String(format: "%.0f ms after you stopped", Date().timeIntervalSince(released) * 1000)
            if let i = lines.firstIndex(where: { $0.id == replyId }) {
                lines.insert(Line(role: "action", text: "\(ok ? "✓" : "✗") \(ev["message"] as? String ?? "")", meta: meta), at: i)
            }
        case "turn":
            update(replyId) { $0.turnId = ev["turn_id"] as? Int }
        case "status":
            status = ev.text ?? status
        case "delta":
            update(replyId) { $0.text += ev.text ?? "" }
        case "reply":
            update(replyId) { $0.text = ev.text ?? "" }
        default: break
        }
    }

    /// Typing/keys go to the app the owner is using, never to this window.
    private func perform(_ c: [String: Any]) {
        let kind = c["kind"] as? String
        if kind == "quit_app", let id = c["bundle_id"] as? String { MacActions.quit(bundleId: id); return }
        guard MacActions.accessibilityTrusted(prompt: true) else {
            status = "To type or press keys, allow Local Assistant in System Settings › Privacy & Security › Accessibility."
            return
        }
        let wasActive = NSApp.isActive
        if wasActive { NSApp.hide(nil) }
        DispatchQueue.main.asyncAfter(deadline: .now() + (wasActive ? 0.35 : 0.05)) {
            if kind == "type_text", let t = c["text"] as? String { MacActions.type(t) }
            if kind == "press_key", let k = c["key"] as? String { MacActions.press(k) }
        }
    }

    func markWrong(_ line: Line, shouldBe outcome: String) {
        guard let id = line.turnId else { return }
        Task {
            do {
                try await client.correct(turnId: id, outcome: outcome, note: "from app")
                status = "Saved correction (unreviewed) → \(outcome)."
            } catch { status = "Correction failed: \(error)" }
        }
    }
}

#endif

// MARK: ⌥Space toggles the call (Carbon hotkey: no Accessibility permission needed for this)

final class HotKey {
    private var ref: EventHotKeyRef?
    private var handler: EventHandlerRef?
    nonisolated(unsafe) static var onPress: (() -> Void)?

    init() {
        var type = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        InstallEventHandler(GetApplicationEventTarget(), { _, _, _ in
            DispatchQueue.main.async { HotKey.onPress?() }
            return noErr
        }, 1, &type, nil, &handler)
        let id = EventHotKeyID(signature: OSType(0x4C415354), id: 1)
        RegisterEventHotKey(UInt32(kVK_Space), UInt32(optionKey), id, GetApplicationEventTarget(), 0, &ref)
    }
}

struct AssistantApp: App {
    @StateObject private var model = AssistantModel()
    private let hotKey = HotKey()

    init() { NSApplication.shared.setActivationPolicy(.regular) }

    var body: some Scene {
        Window("Local Assistant", id: "assistant") {
            ContentView(model: model)
                .task {
                    HotKey.onPress = { model.toggleCall() }
                    await model.start()
                    NSApp.activate(ignoringOtherApps: true)
                }
                .onDisappear { model.endCall() }
        }
        .defaultSize(width: 540, height: 780)
        .windowStyle(.hiddenTitleBar)
        .windowResizability(.contentMinSize)
    }
}
