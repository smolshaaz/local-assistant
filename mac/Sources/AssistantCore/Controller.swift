import Foundation

/// Locates the project checkout (models, token). Override with LA_ROOT.
public enum Paths {
    public static var root: URL {
        if let r = ProcessInfo.processInfo.environment["LA_ROOT"] { return URL(fileURLWithPath: r) }
        return FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Projects/local-assistant")
    }
    public static var whisperModel: URL { root.appendingPathComponent("models/whisperkit/openai_whisper-base.en") }
    public static var token: URL { root.appendingPathComponent("var/secrets/token") }
}

/// One NDJSON event from the controller's /v1/turn stream.
public struct TurnEvent {
    public let type: String
    public let raw: [String: Any]
    public var text: String? { raw["text"] as? String }
    public subscript(key: String) -> Any? { raw[key] }
}

extension TurnEvent: @unchecked Sendable {}

public struct ControllerClient: Sendable {
    public let base = URL(string: "http://127.0.0.1:8710")!

    public init() {}

    private func request(_ path: String, body: [String: Any]? = nil) throws -> URLRequest {
        let token = try String(contentsOf: Paths.token, encoding: .utf8).trimmingCharacters(in: .whitespacesAndNewlines)
        var r = URLRequest(url: base.appendingPathComponent(path))
        r.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        r.timeoutInterval = 120
        if let body {
            r.httpMethod = "POST"
            r.setValue("application/json", forHTTPHeaderField: "Content-Type")
            r.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        return r
    }

    /// Send one utterance; `onEvent` receives decision/action/delta/reply/done events as they stream.
    public func turn(text: String, source: String, isFinal: Bool = true, utteranceId: String? = nil,
                     stablePrefix: Bool = false, onEvent: @Sendable (TurnEvent) async -> Void) async throws {
        var body: [String: Any] = ["text": text, "source": source, "is_final": isFinal, "stable_prefix": stablePrefix]
        if let utteranceId { body["utterance_id"] = utteranceId }
        let (bytes, resp) = try await URLSession.shared.bytes(for: try request("/v1/turn", body: body))
        guard (resp as? HTTPURLResponse)?.statusCode == 200 else {
            throw AssistantError.http("controller returned \((resp as? HTTPURLResponse)?.statusCode ?? 0)")
        }
        for try await line in bytes.lines {
            guard let data = line.data(using: .utf8),
                  let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let type = obj["type"] as? String else { continue }
            await onEvent(TurnEvent(type: type, raw: obj))
        }
    }

    public func stop() async {
        _ = try? await URLSession.shared.data(for: try request("/v1/stop", body: [:]))
    }

    public func correct(turnId: Int, outcome: String, note: String?) async throws {
        var body: [String: Any] = ["turn_id": turnId, "corrected_outcome": outcome]
        if let note, !note.isEmpty { body["note"] = note }
        let (_, resp) = try await URLSession.shared.data(for: try request("/v1/correction", body: body))
        guard (resp as? HTTPURLResponse)?.statusCode == 200 else { throw AssistantError.http("correction rejected") }
    }

    public func healthy() async -> Bool {
        guard let r = try? request("/v1/health"),
              let (_, resp) = try? await URLSession.shared.data(for: r) else { return false }
        return (resp as? HTTPURLResponse)?.statusCode == 200
    }
}
