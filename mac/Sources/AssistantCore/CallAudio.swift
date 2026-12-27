import AVFoundation
import Foundation

/// Full-duplex "call" audio: always-on microphone with Apple voice processing (echo
/// cancellation), energy VAD with endpointing, and speech output played through the same
/// engine so the echo canceller removes the assistant's own voice (barge-in works).
/// If voice processing is unavailable it falls back to half-duplex (mic ignored while speaking).
public final class CallAudio: NSObject, @unchecked Sendable {
    // Endpointing, in 30 ms frames at 16 kHz.
    public var pauseFrames = 10        // 300 ms: "maybe done" -> early attempt for app commands
    public var endFrames = 24          // 720 ms: utterance finished
    public var minSpeechFrames = 6     // ignore blips shorter than 180 ms
    public var maxUtteranceFrames = 700  // 21 s hard cap

    public var onSpeechStart: (@Sendable () -> Void)?
    public var onPause: (@Sendable ([Float]) -> Void)?
    public var onUtteranceEnd: (@Sendable ([Float]) -> Void)?
    public var onLevel: (@Sendable (Float) -> Void)?

    public private(set) var echoCancellation = false
    public private(set) var running = false

    private var engine = AVAudioEngine()
    private var player = AVAudioPlayerNode()
    private let synth = AVSpeechSynthesizer()
    private let lock = NSLock()
    private let mic16k = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 16_000, channels: 1, interleaved: false)!
    private let ttsFormat = AVAudioFormat(standardFormatWithSampleRate: 22_050, channels: 1)!
    private var micConverter: AVAudioConverter?
    private var ttsConverters: [String: AVAudioConverter] = [:]

    // VAD state (guarded by lock)
    private var pending: [Float] = []
    private var preroll: [[Float]] = []
    private var utterance: [Float] = []
    private var inSpeech = false
    private var onsetFrames = 0, voicedFrames = 0, silentFrames = 0, totalFrames = 0
    private var pauseFired = false
    private var noiseFloor: Float = 0.004

    // TTS state
    private var queuedBuffers = 0
    private var writing = false
    public var isSpeaking: Bool { lock.lock(); defer { lock.unlock() }; return writing || queuedBuffers > 0 }

    public override init() { super.init() }

    /// Try echo-cancelled full duplex first; some device setups (different input/output
    /// devices, Bluetooth headsets) make the voice-processing unit fail to initialise
    /// (-10875), so fall back to a fresh plain engine (half-duplex).
    public func start() throws {
        guard !running else { return }
        do {
            try startEngine(voiceProcessing: true)
        } catch {
            teardown()
            try startEngine(voiceProcessing: false)
        }
        running = true
    }

    private func teardown() {
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
        engine = AVAudioEngine()
        player = AVAudioPlayerNode()
        micConverter = nil
        ttsConverters = [:]
    }

    private func startEngine(voiceProcessing: Bool) throws {
        _ = engine.mainMixerNode   // instantiate the output graph before enabling voice processing
        _ = engine.outputNode
        let input = engine.inputNode
        echoCancellation = false
        if voiceProcessing {
            try input.setVoiceProcessingEnabled(true)
            if #available(macOS 14.0, *) {
                input.voiceProcessingOtherAudioDuckingConfiguration = .init(enableAdvancedDucking: false, duckingLevel: .min)
            }
            echoCancellation = true
        }
        engine.attach(player)
        engine.connect(player, to: engine.mainMixerNode, format: ttsFormat)
        let inFormat = input.outputFormat(forBus: 0)
        guard inFormat.sampleRate > 0 else { throw AssistantError.notReady("no microphone input available") }
        micConverter = AVAudioConverter(from: inFormat, to: mic16k)
        micConverter?.downmix = true
        input.installTap(onBus: 0, bufferSize: 2048, format: inFormat) { [weak self] buf, _ in self?.ingest(buf) }
        engine.prepare()
        try engine.start()
    }

    public func stop() {
        guard running else { return }
        stopSpeaking()
        teardown()   // fresh engine next time (voice-processing state and node attachments reset)
        running = false
        lock.lock(); resetUtterance(); lock.unlock()
    }

    /// Audio of the utterance in progress (for live partial transcripts).
    public func currentUtterance() -> [Float]? {
        lock.lock(); defer { lock.unlock() }
        return inSpeech ? utterance : nil
    }

    // MARK: microphone + VAD

    private func ingest(_ buffer: AVAudioPCMBuffer) {
        guard let conv = micConverter else { return }
        let cap = AVAudioFrameCount(Double(buffer.frameLength) * mic16k.sampleRate / buffer.format.sampleRate) + 64
        guard let out = AVAudioPCMBuffer(pcmFormat: mic16k, frameCapacity: cap) else { return }
        var fed = false
        var err: NSError?
        conv.convert(to: out, error: &err) { _, status in
            if fed { status.pointee = .noDataNow; return nil }
            fed = true; status.pointee = .haveData; return buffer
        }
        guard err == nil, let ch = out.floatChannelData, out.frameLength > 0 else { return }
        let samples = Array(UnsafeBufferPointer(start: ch[0], count: Int(out.frameLength)))

        var events: [() -> Void] = []
        lock.lock()
        pending.append(contentsOf: samples)
        let halfDuplexMute = !echoCancellation && (writing || queuedBuffers > 0)
        while pending.count >= 480 {
            let frame = Array(pending[0..<480]); pending.removeFirst(480)
            if halfDuplexMute { continue }
            events += frameStep(frame)
        }
        lock.unlock()
        events.forEach { $0() }
    }

    private func frameStep(_ frame: [Float]) -> [() -> Void] {
        var rms: Float = 0
        for x in frame { rms += x * x }
        rms = (rms / Float(frame.count)).squareRoot()
        let threshold = max(noiseFloor * 3.0, 0.006)
        var events: [() -> Void] = []
        if let onLevel { let r = rms; events.append { onLevel(r) } }

        if !inSpeech {
            noiseFloor = noiseFloor * 0.97 + min(rms, 0.05) * 0.03
            preroll.append(frame); if preroll.count > 10 { preroll.removeFirst() }
            onsetFrames = rms > threshold ? onsetFrames + 1 : 0
            if onsetFrames >= 3 {
                inSpeech = true
                utterance = preroll.flatMap { $0 }
                voicedFrames = onsetFrames; silentFrames = 0; totalFrames = preroll.count; pauseFired = false
                preroll.removeAll()
                if let cb = onSpeechStart { events.append { cb() } }
            }
            return events
        }

        utterance += frame
        totalFrames += 1
        if rms > threshold * 0.6 { silentFrames = 0; voicedFrames += 1; pauseFired = false } else { silentFrames += 1 }
        if silentFrames == pauseFrames, !pauseFired, voicedFrames >= minSpeechFrames, let cb = onPause {
            pauseFired = true
            let audio = utterance
            events.append { cb(audio) }
        }
        if silentFrames >= endFrames || totalFrames >= maxUtteranceFrames {
            let audio = utterance, enough = voicedFrames >= minSpeechFrames
            resetUtterance()
            if enough, let cb = onUtteranceEnd { events.append { cb(audio) } }
        }
        return events
    }

    private func resetUtterance() {
        inSpeech = false; utterance = []; onsetFrames = 0; voicedFrames = 0; silentFrames = 0; totalFrames = 0; pauseFired = false
    }

    // MARK: speech output through the engine (echo reference for barge-in)

    public func say(_ text: String, voice: AVSpeechSynthesisVoice?) {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard running, !t.isEmpty else { return }
        let u = AVSpeechUtterance(string: t)
        u.voice = voice
        u.rate = AVSpeechUtteranceDefaultSpeechRate * 1.08
        lock.lock(); writing = true; lock.unlock()
        synth.write(u) { [weak self] buffer in
            guard let self else { return }
            guard let pcm = buffer as? AVAudioPCMBuffer, pcm.frameLength > 0 else {
                self.lock.lock(); self.writing = false; self.lock.unlock()
                return
            }
            guard let converted = self.toTTSFormat(pcm) else { return }
            self.lock.lock(); self.queuedBuffers += 1; self.lock.unlock()
            self.player.scheduleBuffer(converted) { [weak self] in
                guard let self else { return }
                self.lock.lock(); self.queuedBuffers = max(0, self.queuedBuffers - 1); self.lock.unlock()
            }
            if !self.player.isPlaying { self.player.play() }
        }
    }

    public func stopSpeaking() {
        synth.stopSpeaking(at: .immediate)
        player.stop()
        lock.lock(); queuedBuffers = 0; writing = false; lock.unlock()
    }

    private func toTTSFormat(_ pcm: AVAudioPCMBuffer) -> AVAudioPCMBuffer? {
        let src = pcm.format
        if src == ttsFormat { return pcm }
        let key = "\(src.sampleRate)-\(src.channelCount)-\(src.commonFormat.rawValue)"
        let conv = ttsConverters[key] ?? AVAudioConverter(from: src, to: ttsFormat)
        ttsConverters[key] = conv
        guard let conv else { return nil }
        let cap = AVAudioFrameCount(Double(pcm.frameLength) * ttsFormat.sampleRate / src.sampleRate) + 64
        guard let out = AVAudioPCMBuffer(pcmFormat: ttsFormat, frameCapacity: cap) else { return nil }
        var fed = false
        var err: NSError?
        conv.convert(to: out, error: &err) { _, status in
            if fed { status.pointee = .noDataNow; return nil }
            fed = true; status.pointee = .haveData; return pcm
        }
        return err == nil && out.frameLength > 0 ? out : nil
    }
}

/// Whisper often "hears" these in silence or noise; never treat them as commands.
public enum Hallucination {
    static let phrases: Set<String> = ["thank you", "thanks for watching", "thank you for watching", "you", "bye",
                                       "okay", "so", "uh", "um", "hmm", "the end", "please subscribe"]
    public static func isNoise(_ text: String) -> Bool {
        let t = text.lowercased().trimmingCharacters(in: .punctuationCharacters.union(.whitespaces))
        return t.count < 2 || phrases.contains(t)
    }
}
