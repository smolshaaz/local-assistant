import SwiftUI

// Design language from the yasinalireza site: warm paper, white cards (28 / 18 / 14 radii),
// ink text, night surfaces, ONE accent red, soft layered shadows, the neutral + red orb motif.
extension Color {
    init(hex: UInt32, alpha: Double = 1) {
        self.init(.sRGB, red: Double((hex >> 16) & 0xFF) / 255, green: Double((hex >> 8) & 0xFF) / 255,
                  blue: Double(hex & 0xFF) / 255, opacity: alpha)
    }
}

struct Theme {
    let dark: Bool
    var paper: Color { dark ? Color(hex: 0x1B1B1B) : Color(hex: 0xF6F5F2) }
    var card: Color { dark ? Color(hex: 0x262626) : .white }
    var mist: Color { dark ? Color(hex: 0x353535) : Color(hex: 0xEDECE8) }
    var fog: Color { dark ? Color(hex: 0x3F3F3F) : Color(hex: 0xE2E1DC) }
    var line: Color { dark ? .white.opacity(0.1) : Color(hex: 0x141414, alpha: 0.09) }
    var ink: Color { dark ? Color(hex: 0xF6F5F2) : Color(hex: 0x141414) }
    var ink2: Color { dark ? Color(hex: 0xD9D8D3) : Color(hex: 0x3A3A37) }
    var mute: Color { dark ? Color(hex: 0xB3B2AC) : Color(hex: 0x5E5D59) }
    var night: Color { dark ? Color(hex: 0xF6F5F2) : Color(hex: 0x1B1B1B) }
    var onNight: Color { dark ? Color(hex: 0x141414) : .white }
    let accent = Color(hex: 0xFA1F1B)
    let accentDeep = Color(hex: 0xE0110E)
    let ok = Color(hex: 0x2C9F68)
}

enum Radius { static let card: CGFloat = 28, inner: CGFloat = 18, control: CGFloat = 14 }

extension Animation {
    /// cubic-bezier(0.22, 1, 0.36, 1) — the site's easing.
    static func site(_ d: Double = 0.6) -> Animation { .timingCurve(0.22, 1, 0.36, 1, duration: d) }
}

private struct SoftShadow: ViewModifier {
    let dark: Bool
    func body(content: Content) -> some View {
        content
            .shadow(color: .black.opacity(dark ? 0.35 : 0.03), radius: 1, y: 1)
            .shadow(color: .black.opacity(dark ? 0.45 : 0.12), radius: 22, y: 18)
    }
}

extension View {
    func softShadow(_ dark: Bool) -> some View { modifier(SoftShadow(dark: dark)) }
}

// MARK: - Orb

struct CallOrb: View {
    let phase: Phase
    let level: Float
    let theme: Theme
    let action: () -> Void

    var body: some View {
        TimelineView(.animation) { tl in
            orb(at: tl.date.timeIntervalSinceReferenceDate)
        }
        .animation(.site(0.5), value: phase)
    }

    private func orb(at t: Double) -> some View {
        let lv = CGFloat(min(level * 14, 1))
        let breathe = CGFloat(1 + 0.025 * sin(t * 1.6))
        return ZStack {
            if phase == .speaking {
                ForEach(0..<3) { i in
                    let p = (t * 0.55 + Double(i) / 3).truncatingRemainder(dividingBy: 1)
                    Circle().stroke(theme.accent.opacity(0.35 * (1 - p)), lineWidth: 2)
                        .frame(width: 170 + 110 * p, height: 170 + 110 * p)
                }
            }
            // soft halo
            Circle()
                .fill(active ? theme.accent.opacity(0.18) : theme.fog.opacity(0.6))
                .frame(width: 200, height: 200)
                .blur(radius: 30)
                .scaleEffect(active ? 1 + lv * 0.35 : 1)
            // the orb
            Circle()
                .fill(orbFill)
                .overlay(Circle().stroke(Color.white.opacity(active ? 0.25 : 0.7), lineWidth: 1).blendMode(.overlay))
                .overlay(
                    Circle().fill(RadialGradient(colors: [.white.opacity(active ? 0.35 : 0.9), .clear],
                                                 center: .init(x: 0.32, y: 0.28), startRadius: 2, endRadius: 90))
                )
                .frame(width: 168, height: 168)
                .scaleEffect((phase == .hearing ? 1 + lv * 0.16 : breathe))
                .softShadow(theme.dark)
            if phase == .thinking {
                Circle()
                    .trim(from: 0, to: 0.22)
                    .stroke(theme.onNight.opacity(0.9), style: StrokeStyle(lineWidth: 5, lineCap: .round))
                    .frame(width: 120, height: 120)
                    .rotationEffect(.radians(t * 4))
            }
            Image(systemName: icon)
                .font(.system(size: 38, weight: .semibold))
                .foregroundStyle(active ? .white : theme.ink)
                .contentTransition(.symbolEffect(.replace))
        }
        .frame(width: 290, height: 290)
        .contentShape(Circle())
        .onTapGesture(perform: action)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(phase == .speaking ? "Stop speaking" : "Toggle call")
        .accessibilityAddTraits(.isButton)
        .accessibilityAction { action() }
    }

    private var active: Bool { phase != .idle }
    private var icon: String {
        switch phase {
        case .idle: "phone.fill"
        case .listening: "waveform"
        case .hearing: "waveform"
        case .thinking: "sparkle"
        case .speaking: "speaker.wave.2.fill"
        }
    }
    private var orbFill: AnyShapeStyle {
        active
            ? AnyShapeStyle(LinearGradient(colors: [Color(hex: 0xFF4A3D), theme.accent, theme.accentDeep], startPoint: .topLeading, endPoint: .bottomTrailing))
            : AnyShapeStyle(LinearGradient(colors: [theme.card, theme.mist], startPoint: .topLeading, endPoint: .bottomTrailing))
    }
}

// MARK: - Main view

struct ContentView: View {
    @ObservedObject var model: AssistantModel
    @Environment(\.colorScheme) private var scheme
    @FocusState private var typing: Bool
    private var theme: Theme { Theme(dark: scheme == .dark) }

    var body: some View {
        ZStack {
            theme.paper.ignoresSafeArea()
            VStack(spacing: 0) {
                header
                hero
                feed
                composer
            }
        }
        .frame(minWidth: 500, minHeight: 670)
    }

    private var header: some View {
        HStack(spacing: 10) {
            HStack(spacing: -6) {
                Circle().fill(theme.mist).frame(width: 18, height: 18).overlay(Circle().stroke(theme.line))
                Circle().fill(theme.accent).frame(width: 18, height: 18)
            }
            Text("Local Assistant").font(.system(size: 15, weight: .semibold)).tracking(-0.3).foregroundStyle(theme.ink)
            Spacer()
            HStack(spacing: 6) {
                Circle().fill(model.healthy ? theme.ok : theme.accent).frame(width: 7, height: 7)
                Text(model.healthy ? "On-device" : "Local demo").font(.system(size: 12, weight: .medium)).foregroundStyle(theme.mute)
            }
            .padding(.horizontal, 10).padding(.vertical, 6)
            .background(theme.card, in: Capsule()).overlay(Capsule().stroke(theme.line))
            Button { model.speakReplies.toggle() } label: {
                Image(systemName: model.speakReplies ? "speaker.wave.2.fill" : "speaker.slash.fill")
                    .font(.system(size: 12, weight: .semibold)).foregroundStyle(theme.ink2)
                    .frame(width: 30, height: 30).background(theme.card, in: Circle()).overlay(Circle().stroke(theme.line))
            }.buttonStyle(.plain).help(model.speakReplies ? "Mute spoken replies" : "Speak replies")
        }
        .padding(.horizontal, 22).padding(.top, 34).padding(.bottom, 4)
    }

    private var hero: some View {
        VStack(spacing: 6) {
            CallOrb(phase: model.phase, level: model.level, theme: theme) { model.orbTapped() }
            Text(headline)
                .font(.system(size: 26, weight: .semibold)).tracking(-0.8)
                .foregroundStyle(model.live.isEmpty ? theme.mute : theme.ink)
                .multilineTextAlignment(.center).lineLimit(3)
                .frame(maxWidth: 440, minHeight: 64)
                .animation(.site(0.35), value: headline)
            Button { model.toggleCall() } label: {
                HStack(spacing: 8) {
                    Image(systemName: model.inCall ? "phone.down.fill" : "phone.fill")
                    Text(model.inCall ? "End call" : "Start call")
                    Text("⌥Space").font(.system(size: 11, weight: .medium)).opacity(0.6)
                }
                .font(.system(size: 14, weight: .semibold))
                .foregroundStyle(model.inCall ? .white : theme.onNight)
                .padding(.horizontal, 20).padding(.vertical, 12)
                .background(model.inCall ? theme.accentDeep : theme.night, in: Capsule())
            }
            .buttonStyle(.plain)
            .padding(.top, 6)
            Text(model.status).font(.system(size: 12)).foregroundStyle(theme.mute)
                .lineLimit(2).multilineTextAlignment(.center).frame(maxWidth: 440).padding(.top, 4)
        }
        .padding(.bottom, 14)
    }

    private var headline: String {
        if !model.live.isEmpty { return model.live }
        switch model.phase {
        case .idle: return "Tap the orb and just talk."
        case .listening: return "Listening…"
        case .hearing: return "…"
        case .thinking: return "On it…"
        case .speaking: return model.healthy ? "Talk any time to interrupt." : "Tap the orb to interrupt."
        }
    }

    private var feed: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 10) {
                    if model.lines.isEmpty {
                        Text(model.healthy ? "Try “Open Safari” or “Set a timer for 5 minutes”." : "Try “Remember that rehearsal is Friday” and then “Read my note” or ask “What time is it?”")
                            .font(.system(size: 13)).foregroundStyle(theme.mute).padding(6)
                    }
                    ForEach(model.lines) { line in row(line).id(line.id) }
                }
                .padding(Radius.inner - 6)
            }
            .background(theme.card, in: RoundedRectangle(cornerRadius: Radius.card, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: Radius.card, style: .continuous).stroke(theme.line))
            .softShadow(theme.dark)
            .padding(.horizontal, 18)
            .onChange(of: model.lines.count) {
                if let l = model.lines.last { withAnimation(.site()) { proxy.scrollTo(l.id, anchor: .bottom) } }
            }
        }
    }

    @ViewBuilder private func row(_ line: Line) -> some View {
        switch line.role {
        case "action":
            HStack(spacing: 8) {
                Circle().fill(line.text.hasPrefix("✗") ? theme.accent : theme.ok).frame(width: 7, height: 7)
                Text(line.text.replacingOccurrences(of: "✓ ", with: "").replacingOccurrences(of: "✗ ", with: ""))
                    .font(.system(size: 12.5, weight: .medium)).foregroundStyle(theme.ink2)
                if !line.meta.isEmpty { Text(line.meta).font(.system(size: 11)).foregroundStyle(theme.mute) }
            }
            .padding(.horizontal, 12).padding(.vertical, 7)
            .background(theme.mist.opacity(0.7), in: Capsule())
            .transition(.opacity.combined(with: .move(edge: .bottom)))
        case "you":
            HStack {
                Spacer(minLength: 60)
                Text(line.text).font(.system(size: 14.5, weight: .medium)).foregroundStyle(theme.onNight)
                    .padding(.horizontal, 14).padding(.vertical, 10)
                    .background(theme.night, in: RoundedRectangle(cornerRadius: Radius.inner, style: .continuous))
                    .textSelection(.enabled)
            }
            .transition(.opacity.combined(with: .move(edge: .bottom)))
        default:
            VStack(alignment: .leading, spacing: 4) {
                Text(line.text.isEmpty ? "…" : line.text).font(.system(size: 14.5)).foregroundStyle(theme.ink)
                    .padding(.horizontal, 14).padding(.vertical, 10)
                    .background(theme.mist, in: RoundedRectangle(cornerRadius: Radius.inner, style: .continuous))
                    .textSelection(.enabled)
                if line.turnId != nil {
                    Menu {
                        ForEach(["execute", "handoff", "clarify", "no_action"], id: \.self) { o in
                            Button("Should have been: \(o)") { model.markWrong(line, shouldBe: o) }.disabled(o == line.outcome)
                        }
                    } label: { Text("Wrong?").font(.system(size: 11)).foregroundStyle(theme.mute) }
                        .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize().padding(.leading, 6)
                }
            }
            .padding(.trailing, 60)
            .transition(.opacity.combined(with: .move(edge: .bottom)))
        }
    }

    private var composer: some View {
        HStack(spacing: 10) {
            TextField("Type instead of talking…", text: $model.draft)
                .textFieldStyle(.plain).font(.system(size: 14.5)).foregroundStyle(theme.ink)
                .focused($typing)
                .onSubmit { model.sendDraft() }
            Button { model.sendDraft() } label: {
                Image(systemName: "arrow.up").font(.system(size: 14, weight: .bold)).foregroundStyle(.white)
                    .frame(width: 32, height: 32)
                    .background(model.draft.isEmpty ? theme.fog : theme.accent, in: Circle())
            }
            .buttonStyle(.plain).disabled(model.draft.isEmpty)
        }
        .padding(.leading, 16).padding(.trailing, 6).padding(.vertical, 6)
        .background(theme.card, in: RoundedRectangle(cornerRadius: Radius.control + 6, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: Radius.control + 6, style: .continuous).stroke(typing ? theme.accent.opacity(0.5) : theme.line))
        .softShadow(theme.dark)
        .padding(18)
    }
}
