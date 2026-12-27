import AVFoundation
import Foundation
#if canImport(WhisperKit)
import WhisperKit

/// Local speech recognition with WhisperKit (base.en from the project models folder).
/// Audio never leaves the Mac; no Apple/cloud recognizer is used.
public actor SpeechRecognizer {
    private var whisper: WhisperKit?
    public private(set) var loadSeconds: Double = 0

    public init() {}

    public func load(modelFolder: URL) async throws {
        let t = Date()
        let config = WhisperKitConfig(
            modelFolder: modelFolder.path,
            tokenizerFolder: modelFolder,
            verbose: false,
            logLevel: .error,
            prewarm: false,
            load: true,
            download: false
        )
        whisper = try await WhisperKit(config)
        loadSeconds = Date().timeIntervalSince(t)
    }

    public var isLoaded: Bool { whisper != nil }

    /// Transcribe 16 kHz mono float samples. Returns cleaned text ("" for silence).
    public func transcribe(_ samples: [Float]) async throws -> (text: String, ms: Double) {
        guard let whisper else { throw AssistantError.notReady("speech model not loaded") }
        guard samples.count > 16_000 / 4 else { return ("", 0) }  // < 250 ms: nothing said
        let t = Date()
        let options = DecodingOptions(
            task: .transcribe, language: "en", temperature: 0,
            usePrefillPrompt: true, skipSpecialTokens: true, withoutTimestamps: true,
            suppressBlank: true
        )
        let results = try await whisper.transcribe(audioArray: samples, decodeOptions: options)
        let text = Self.clean(results.map(\.text).joined(separator: " "))
        return (text, Date().timeIntervalSince(t) * 1000)
    }

    /// Drop Whisper's non-speech annotations like "[BLANK_AUDIO]" or "(music)".
    public static func clean(_ raw: String) -> String {
        var s = raw.replacingOccurrences(of: #"\[[^\]]*\]|\([^)]*\)|<\|[^|]*\|>"#, with: " ", options: .regularExpression)
        s = s.replacingOccurrences(of: #"\s+"#, with: " ", options: .regularExpression)
        return s.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    public static func loadAudioFile(_ path: String) throws -> [Float] {
        let raw = try AudioProcessor.loadAudioAsFloatArray(fromPath: path)
        return raw
    }
}

#endif
public enum AssistantError: Error, CustomStringConvertible {
    case notReady(String), http(String)
    public var description: String {
        switch self { case .notReady(let s), .http(let s): return s }
    }
}

/// Push-to-talk microphone capture, resampled to 16 kHz mono Float32.
public final class MicRecorder: @unchecked Sendable {
    private let engine = AVAudioEngine()
    private var samples: [Float] = []
    private let lock = NSLock()
    private var converter: AVAudioConverter?
    private let target = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 16_000, channels: 1, interleaved: false)!
    public private(set) var isRecording = false

    public init() {}

    public static func permission() async -> Bool {
        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .authorized: return true
        case .notDetermined: return await AVCaptureDevice.requestAccess(for: .audio)
        default: return false
        }
    }

    public func start() throws {
        guard !isRecording else { return }
        lock.lock(); samples.removeAll(keepingCapacity: true); lock.unlock()
        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        guard format.sampleRate > 0 else { throw AssistantError.notReady("no microphone input available") }
        converter = AVAudioConverter(from: format, to: target)
        input.installTap(onBus: 0, bufferSize: 4096, format: format) { [weak self] buffer, _ in
            self?.append(buffer)
        }
        engine.prepare()
        try engine.start()
        isRecording = true
    }

    private func append(_ buffer: AVAudioPCMBuffer) {
        guard let converter else { return }
        let ratio = target.sampleRate / buffer.format.sampleRate
        let capacity = AVAudioFrameCount(Double(buffer.frameLength) * ratio) + 32
        guard let out = AVAudioPCMBuffer(pcmFormat: target, frameCapacity: capacity) else { return }
        var fed = false
        var error: NSError?
        converter.convert(to: out, error: &error) { _, status in
            if fed { status.pointee = .noDataNow; return nil }
            fed = true; status.pointee = .haveData; return buffer
        }
        guard error == nil, let ch = out.floatChannelData else { return }
        let chunk = Array(UnsafeBufferPointer(start: ch[0], count: Int(out.frameLength)))
        lock.lock(); samples.append(contentsOf: chunk); lock.unlock()
    }

    /// Current audio so far (used for opt-in partial transcripts while holding).
    public func snapshot() -> [Float] { lock.lock(); defer { lock.unlock() }; return samples }

    @discardableResult
    public func stop() -> [Float] {
        guard isRecording else { return snapshot() }
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
        isRecording = false
        return snapshot()
    }
}

/// Speech output with an installed macOS voice (AVSpeechSynthesizer, on-device).
@MainActor
public final class Speaker: NSObject, AVSpeechSynthesizerDelegate {
    private let synth = AVSpeechSynthesizer()
    public var voice: AVSpeechSynthesisVoice?
    public var onFinish: (() -> Void)?

    public init(voiceName: String? = nil) {
        super.init()
        synth.delegate = self
        let voices = AVSpeechSynthesisVoice.speechVoices()
        voice = voiceName.flatMap { n in voices.first { $0.name == n || $0.identifier == n } }
            ?? AVSpeechSynthesisVoice(language: "en-US")
    }

    public var isSpeaking: Bool { synth.isSpeaking }

    public func say(_ text: String) {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty else { return }
        let u = AVSpeechUtterance(string: t)
        u.voice = voice
        u.rate = AVSpeechUtteranceDefaultSpeechRate * 1.05
        synth.speak(u)
    }

    /// Called on push-to-talk / stop so we never record our own voice.
    public func stop() { synth.stopSpeaking(at: .immediate) }

    nonisolated public func speechSynthesizer(_ s: AVSpeechSynthesizer, didFinish u: AVSpeechUtterance) {
        Task { @MainActor in if !self.synth.isSpeaking { self.onFinish?() } }
    }
}
