import AVKit
import CryptoKit
import SwiftUI
import UIKit

// MARK: - Style D × iOS Native Design Tokens

enum VeecoPalette {
    static let canvas = Color(.systemGroupedBackground)
    static let surface = Color(.secondarySystemGroupedBackground)
    static let elevated = Color(.tertiarySystemGroupedBackground)
    static let separator = Color(.separator).opacity(0.45)

    // Unified elevated composer card tokens (crisp white elevated card in light, sleek charcoal in dark)
    static let composerSurface = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor(red: 0.115, green: 0.115, blue: 0.125, alpha: 1.0)
            : UIColor.white
    })
    static let composerThumb = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor(red: 0.22, green: 0.22, blue: 0.24, alpha: 1.0)
            : UIColor.white
    })
    static let composerFill = composerSurface
    static let composerChipFill = Color.primary.opacity(0.055)
    static let composerBorder = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor.white.withAlphaComponent(0.12)
            : UIColor.black.withAlphaComponent(0.09)
    })
    static let composerFocusedBorder = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor.white.withAlphaComponent(0.26)
            : UIColor.black.withAlphaComponent(0.22)
    })

    // Restrained semantic accents (dots, compact pills, decision callouts only)
    static let ok = Color(red: 0.08, green: 0.64, blue: 0.42)
    static let info = Color(red: 0.16, green: 0.46, blue: 0.88)
    static let warn = Color(red: 0.85, green: 0.49, blue: 0.06)
    static let danger = Color(red: 0.84, green: 0.24, blue: 0.24)

    // Editorial Markdown reading tokens (PC Codex-parity hierarchy in Light & Dark)
    static let proseInk = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor(red: 0.902, green: 0.902, blue: 0.918, alpha: 1.0) // #E6E6EA
            : UIColor(red: 0.125, green: 0.141, blue: 0.165, alpha: 1.0) // #20242A
    })
    static let proseSubInk = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor(red: 0.780, green: 0.792, blue: 0.824, alpha: 1.0) // #C7CAD2
            : UIColor(red: 0.294, green: 0.333, blue: 0.388, alpha: 1.0) // #4B5563
    })
    static let inlineCodeBg = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor.white.withAlphaComponent(0.085)
            : UIColor.black.withAlphaComponent(0.052)
    })
    static let inlineCodeFg = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor(red: 0.902, green: 0.902, blue: 0.918, alpha: 1.0)
            : UIColor(red: 0.118, green: 0.157, blue: 0.220, alpha: 1.0)
    })
    static let codeRouteFg = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor(red: 0.620, green: 0.812, blue: 0.961, alpha: 1.0)
            : UIColor(red: 0.141, green: 0.306, blue: 0.451, alpha: 1.0)
    })
    static let codeRouteBg = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor(red: 0.376, green: 0.647, blue: 0.980, alpha: 0.13)
            : UIColor(red: 0.145, green: 0.388, blue: 0.922, alpha: 0.065)
    })
    static let codeCmdFg = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor(red: 0.925, green: 0.882, blue: 0.788, alpha: 1.0)
            : UIColor(red: 0.333, green: 0.286, blue: 0.212, alpha: 1.0)
    })
    static let codeCmdBg = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor.white.withAlphaComponent(0.085)
            : UIColor(red: 0.471, green: 0.376, blue: 0.235, alpha: 0.065)
    })
    static let codePathFg = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor(red: 0.855, green: 0.835, blue: 0.918, alpha: 1.0)
            : UIColor(red: 0.282, green: 0.251, blue: 0.361, alpha: 1.0)
    })
    static let codePathBg = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor.white.withAlphaComponent(0.085)
            : UIColor(red: 0.345, green: 0.282, blue: 0.471, alpha: 0.06)
    })
    static let codeOkFg = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor(red: 0.659, green: 0.910, blue: 0.769, alpha: 1.0)
            : UIColor(red: 0.125, green: 0.369, blue: 0.275, alpha: 1.0)
    })
    static let codeOkBg = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor(red: 0.204, green: 0.827, blue: 0.600, alpha: 0.13)
            : UIColor(red: 0.063, green: 0.725, blue: 0.506, alpha: 0.095)
    })
    static let fileRefFg = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor(red: 0.420, green: 0.678, blue: 0.980, alpha: 1.0)
            : UIColor(red: 0.118, green: 0.294, blue: 0.725, alpha: 1.0)
    })
    static let fileRefBg = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor(red: 0.310, green: 0.561, blue: 0.941, alpha: 0.14)
            : UIColor(red: 0.145, green: 0.388, blue: 0.922, alpha: 0.07)
    })
    static let cmdStripBg = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor.white.withAlphaComponent(0.06)
            : UIColor(red: 0.961, green: 0.965, blue: 0.973, alpha: 1.0)
    })
    static let cmdStripBorder = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor.white.withAlphaComponent(0.10)
            : UIColor.black.withAlphaComponent(0.075)
    })
}

enum SemanticTone {
    case neutral, ok, info, warn, danger

    var color: Color {
        switch self {
        case .neutral: return .secondary
        case .ok: return VeecoPalette.ok
        case .info: return VeecoPalette.info
        case .warn: return VeecoPalette.warn
        case .danger: return VeecoPalette.danger
        }
    }

    var pillBackground: Color {
        switch self {
        case .neutral: return Color.primary.opacity(0.06)
        case .ok: return VeecoPalette.ok.opacity(0.13)
        case .info: return VeecoPalette.info.opacity(0.13)
        case .warn: return VeecoPalette.warn.opacity(0.14)
        case .danger: return VeecoPalette.danger.opacity(0.14)
        }
    }
}

enum Haptics {
    @MainActor static func selection() {
        UISelectionFeedbackGenerator().selectionChanged()
    }

    @MainActor static func light() {
        UIImpactFeedbackGenerator(style: .light).impactOccurred()
    }

    @MainActor static func medium() {
        UIImpactFeedbackGenerator(style: .medium).impactOccurred()
    }

    @MainActor static func success() {
        UINotificationFeedbackGenerator().notificationOccurred(.success)
    }

    @MainActor static func warning() {
        UINotificationFeedbackGenerator().notificationOccurred(.warning)
    }

    @MainActor static func error() {
        UINotificationFeedbackGenerator().notificationOccurred(.error)
    }
}

// MARK: - Reusable Native Components

struct LivePulseDot: View {
    let color: Color
    var size: CGFloat = 7
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var pulsing = false

    var body: some View {
        ZStack {
            if !reduceMotion {
                Circle()
                    .fill(color.opacity(0.35))
                    .frame(width: size, height: size)
                    .scaleEffect(pulsing ? 2.0 : 1.0)
                    .opacity(pulsing ? 0.0 : 0.85)
            }
            Circle()
                .fill(color)
                .frame(width: size, height: size)
        }
        .frame(width: size + 4, height: size + 4)
        .onAppear {
            guard !reduceMotion, !pulsing else { return }
            withAnimation(.easeOut(duration: 1.45).repeatForever(autoreverses: false)) {
                pulsing = true
            }
        }
    }
}

struct TaskStatusIconView: View {
    enum Style {
        case circleBadge(size: CGFloat = 32, iconSize: CGFloat = 14)
        case plain(size: CGFloat = 24, iconSize: CGFloat = 17)
    }

    let task: TaskSummary
    var style: Style = .plain()

    var body: some View {
        switch style {
        case .circleBadge(let size, let iconSize):
            ZStack {
                Circle()
                    .fill(task.statusTone.pillBackground)
                    .frame(width: size, height: size)
                if task.isRunning {
                    ProgressView()
                        .controlSize(.small)
                        .tint(VeecoPalette.info)
                } else {
                    Image(systemName: task.statusSymbol)
                        .font(.system(size: iconSize, weight: .semibold))
                        .foregroundStyle(task.statusTone == .neutral ? Color.secondary : task.statusTone.color)
                }
            }
        case .plain(let size, let iconSize):
            Group {
                if task.isRunning {
                    ProgressView()
                        .controlSize(.small)
                        .tint(VeecoPalette.info)
                } else {
                    Image(systemName: task.statusSymbol)
                        .font(.system(size: iconSize, weight: .medium))
                        .foregroundStyle(task.statusTone == .neutral ? Color.secondary : task.statusTone.color)
                }
            }
            .frame(width: size, height: size)
        }
    }
}

struct StatusPill: View {
    let text: String
    let tone: SemanticTone
    var showDot: Bool = false
    var isLive: Bool = false

    var body: some View {
        HStack(spacing: isLive ? 4 : 5) {
            if isLive {
                LivePulseDot(color: tone.color, size: 6)
            } else if showDot {
                Circle()
                    .fill(tone.color)
                    .frame(width: 6, height: 6)
            }
            Text(text)
                .font(.caption2.weight(.semibold))
                .foregroundStyle(tone == .neutral ? .secondary : tone.color)
                .lineLimit(1)
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 4)
        .background(tone.pillBackground, in: Capsule())
    }
}

struct VeecoCard<Content: View>: View {
    var borderColor: Color? = nil
    var fillColor: Color? = nil
    @ViewBuilder var content: () -> Content
    @Environment(\.colorScheme) private var colorScheme

    var body: some View {
        let stroke = borderColor ?? Color.primary.opacity(colorScheme == .dark ? 0.10 : 0.05)
        content()
            .padding(14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(fillColor ?? VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 16, style: .continuous)
                    .strokeBorder(stroke, lineWidth: 0.65)
            )
            .shadow(
                color: colorScheme == .dark ? .clear : Color.black.opacity(0.032),
                radius: 6,
                x: 0,
                y: 2
            )
    }
}

struct PrimaryCapsuleButton: View {
    let title: String
    var systemImage: String? = nil
    var isBusy: Bool = false
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 6) {
                if isBusy {
                    ProgressView()
                        .controlSize(.mini)
                        .tint(Color(.systemBackground))
                } else if let systemImage {
                    Image(systemName: systemImage)
                        .font(.footnote.weight(.semibold))
                }
                Text(title)
                    .font(.subheadline.weight(.semibold))
                    .lineLimit(1)
            }
            .foregroundStyle(Color(.systemBackground))
            .padding(.horizontal, 14)
            .frame(height: 36)
            .background(Color.primary, in: Capsule())
            .fixedSize(horizontal: true, vertical: false)
        }
        .buttonStyle(.plain)
        .layoutPriority(1)
        .disabled(isBusy)
    }
}

struct SecondaryCapsuleButton: View {
    let title: String
    var systemImage: String? = nil
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 5) {
                if let systemImage {
                    Image(systemName: systemImage)
                        .font(.footnote.weight(.medium))
                }
                Text(title)
                    .font(.subheadline.weight(.medium))
                    .lineLimit(1)
            }
            .foregroundStyle(.primary)
            .padding(.horizontal, 13)
            .frame(height: 36)
            .background(Color.primary.opacity(0.07), in: Capsule())
            .fixedSize(horizontal: true, vertical: false)
        }
        .buttonStyle(.plain)
        .layoutPriority(1)
    }
}

// MARK: - Inline Native Search Bar (Zero NavigationBar/RefreshControl Layout Glitch on iOS 26)

struct VeecoSearchBar: View {
    @Binding var text: String
    var prompt: String
    var focusOnAppear = false
    @FocusState private var isFocused: Bool

    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: "magnifyingglass")
                .font(.system(size: 15, weight: .medium))
                .foregroundStyle(.secondary)

            TextField(prompt, text: $text)
                .font(.system(size: 16))
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .submitLabel(.search)
                .focused($isFocused)
                .onAppear { if focusOnAppear { isFocused = true } }

            if !text.isEmpty {
                Button {
                    Haptics.light()
                    text = ""
                } label: {
                    Image(systemName: "xmark.circle.fill")
                        .font(.system(size: 16))
                        .foregroundStyle(.tertiary)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("清除搜索")
            }
        }
        .padding(.horizontal, 12)
        .frame(height: 38)
        .background(Color(.secondarySystemFill).opacity(0.75), in: Capsule())
        .contentShape(Capsule())
        .onTapGesture {
            isFocused = true
        }
    }
}

// MARK: - Unified Floating Composer Chrome (Apple-Native Elevated Card, Concentric Corners)

struct VeecoComposerShell<Content: View>: View {
    let isFocused: Bool
    var bottomPadding: CGFloat = 8
    @Environment(\.colorScheme) private var colorScheme
    @ViewBuilder var content: () -> Content

    var body: some View {
        VStack(spacing: 0) {
            content()
                .background(
                    VeecoPalette.composerSurface,
                    in: RoundedRectangle(cornerRadius: 26, style: .continuous)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 26, style: .continuous)
                        .strokeBorder(
                            isFocused ? VeecoPalette.composerFocusedBorder : VeecoPalette.composerBorder,
                            lineWidth: isFocused ? 1.0 : 0.75
                        )
                )
                .shadow(
                    color: colorScheme == .dark ? Color.black.opacity(0.32) : Color.black.opacity(0.065),
                    radius: isFocused ? 16 : 12,
                    x: 0,
                    y: isFocused ? 5 : 3
                )
                .shadow(
                    color: colorScheme == .dark ? .clear : Color.black.opacity(0.03),
                    radius: 2,
                    x: 0,
                    y: 1
                )
                .padding(.horizontal, 12)
                .padding(.top, 4)
                .padding(.bottom, bottomPadding)
        }
        .background(
            VStack(spacing: 0) {
                LinearGradient(
                    colors: [Color(.systemBackground).opacity(0), Color(.systemBackground).opacity(0.92), Color(.systemBackground)],
                    startPoint: .top,
                    endPoint: .bottom
                )
                .frame(height: 18)
                Color(.systemBackground)
            }
            .ignoresSafeArea(edges: .bottom)
        )
        .animation(.snappy(duration: 0.18), value: isFocused)
    }
}

// MARK: - Veeco Brand Mark & Vendor Icons

/// Official Veeco origami "V" silhouette (parity with Web `ICONS.logo`, 24x24 viewBox, even-odd fill).
struct VeecoBrandShape: Shape {
    func path(in rect: CGRect) -> Path {
        let sx = rect.width / 24.0
        let sy = rect.height / 24.0
        let ox = rect.minX
        let oy = rect.minY
        func pt(_ x: CGFloat, _ y: CGFloat) -> CGPoint {
            CGPoint(x: ox + x * sx, y: oy + y * sy)
        }

        var path = Path()
        // Outer origami V silhouette
        path.move(to: pt(3.8, 6.2))
        path.addLine(to: pt(7.9, 6.2))
        path.addCurve(to: pt(9.5, 7.2), control1: pt(8.6, 6.2), control2: pt(9.2, 6.6))
        path.addLine(to: pt(12.4, 13.7))
        path.addLine(to: pt(15.4, 9.2))
        path.addLine(to: pt(15.4, 4.5))
        path.addCurve(to: pt(17.4, 3.4), control1: pt(15.4, 3.4), control2: pt(16.5, 2.8))
        path.addLine(to: pt(21.3, 6.1))
        path.addCurve(to: pt(21.8, 8.0), control1: pt(21.9, 6.5), control2: pt(22.1, 7.3))
        path.addLine(to: pt(16.0, 19.8))
        path.addCurve(to: pt(14.1, 21.0), control1: pt(15.6, 20.5), control2: pt(14.9, 21.0))
        path.addLine(to: pt(9.7, 21.0))
        path.addCurve(to: pt(7.8, 19.8), control1: pt(8.9, 21.0), control2: pt(8.2, 20.5))
        path.addLine(to: pt(2.3, 8.4))
        path.addCurve(to: pt(3.8, 6.2), control1: pt(1.8, 7.3), control2: pt(2.6, 6.2))
        path.closeSubpath()

        // Inner origami fold crease (cut out via even-odd fill)
        path.move(to: pt(21.5, 7.2))
        path.addLine(to: pt(15.7, 9.6))
        path.addLine(to: pt(9.7, 20.5))
        path.addLine(to: pt(16.2, 10.6))
        path.closeSubpath()

        return path
    }
}

/// Plan A minimalist unboxed Veeco origami V brand mark (matches Web `.agent-hero-mark`).
struct VeecoBrandMark: View {
    var size: CGFloat = 44
    var color: Color? = nil

    @Environment(\.colorScheme) private var colorScheme

    private var resolvedColor: Color {
        if let color { return color }
        return colorScheme == .dark
            ? Color(red: 0.957, green: 0.957, blue: 0.961).opacity(0.88) // #F4F4F5 @ 88%
            : Color(red: 0.165, green: 0.165, blue: 0.165).opacity(0.86) // #2A2A2A @ 86%
    }

    var body: some View {
        VeecoBrandShape()
            .fill(resolvedColor, style: FillStyle(eoFill: true))
            .frame(width: size, height: size)
            .accessibilityHidden(true)
    }
}

/// Warm-ivory / dark-charcoal bordered squircle badge housing the Veeco origami V (echoes AppIcon).
struct VeecoBrandBadge: View {
    var size: CGFloat = 54
    var cornerRadius: CGFloat = 15
    var iconSize: CGFloat? = nil

    @Environment(\.colorScheme) private var colorScheme

    private var fillColor: Color {
        colorScheme == .dark
            ? Color(red: 0.118, green: 0.118, blue: 0.133) // #1E1E22
            : Color(red: 1.0, green: 0.996, blue: 0.988)   // #FFFEFC (matches AppIcon-1024)
    }

    private var strokeColor: Color {
        colorScheme == .dark
            ? Color.white.opacity(0.11)
            : Color.black.opacity(0.08)
    }

    private var glyphColor: Color {
        colorScheme == .dark
            ? Color(red: 0.957, green: 0.957, blue: 0.961) // #F4F4F5
            : Color(red: 0.165, green: 0.165, blue: 0.165) // #2A2A2A (matches AppIcon-1024)
    }

    var body: some View {
        let resolvedIconSize = iconSize ?? round(size * 0.56)
        ZStack {
            RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)
                .fill(fillColor)
                .overlay(
                    RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)
                        .strokeBorder(strokeColor, lineWidth: 0.75)
                )
                .shadow(
                    color: colorScheme == .dark ? .clear : Color.black.opacity(0.045),
                    radius: 4,
                    x: 0,
                    y: 1.5
                )
            VeecoBrandMark(size: resolvedIconSize, color: glyphColor)
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}

enum AgentVendorGlyph: Equatable {
    case asset(name: String, isMonochrome: Bool)
    case symbol(name: String)

    static func resolve(agent: String, hint: String = "") -> AgentVendorGlyph {
        let trimmed = agent.trimmingCharacters(in: .whitespacesAndNewlines)
        let lower = trimmed.lowercased()

        if lower.isEmpty || lower == "auto" || lower.hasPrefix("route:") {
            return .symbol(name: "sparkles")
        }
        if lower == "chat" {
            return .symbol(name: "bubble.left")
        }
        if lower == "local" {
            return .symbol(name: "laptopcomputer")
        }

        let isCLI = lower.hasPrefix("cli:")
        let stripped = isCLI ? String(lower.dropFirst(4)) : lower
        if stripped == "claude" {
            return .asset(name: "vendor_claudecode", isMonochrome: false)
        }
        if stripped == "gemini_cli" {
            return .asset(name: "vendor_geminicli", isMonochrome: false)
        }
        if stripped == "codex" {
            return .asset(name: "vendor_openai", isMonochrome: true)
        }
        if stripped == "antigravity" {
            return .asset(name: "vendor_antigravity", isMonochrome: false)
        }

        let searchBase: String
        if lower.hasPrefix("model:") {
            let body = String(lower.dropFirst(6))
            searchBase = "\(body) \(hint.lowercased())"
        } else {
            searchBase = "\(stripped) \(hint.lowercased())"
        }

        if let matched = matchVendor(in: searchBase) {
            return matched
        }
        return .symbol(name: isCLI ? "terminal" : "cpu")
    }

    private static func matchVendor(in s: String) -> AgentVendorGlyph? {
        func hasWord(_ pattern: String) -> Bool {
            s.range(of: pattern, options: .regularExpression) != nil
        }

        if hasWord(#"\b(claudecode|claude-code|claude_code)\b"#) { return .asset(name: "vendor_claudecode", isMonochrome: false) }
        if hasWord(#"\b(claude|anthropic)\b"#) { return .asset(name: "vendor_claude", isMonochrome: false) }
        if hasWord(#"\b(openai|codex|chatgpt)\b|gpt[-_0-9]|(?:^|\s)o[134](?:-|\s|$)"#) { return .asset(name: "vendor_openai", isMonochrome: true) }
        if hasWord(#"\b(grok|grokbot|xai)\b|x\.ai"#) { return .asset(name: "vendor_grok", isMonochrome: true) }
        if s.contains("deepseek") { return .asset(name: "vendor_deepseek", isMonochrome: false) }
        if s.contains("qwen") || s.contains("dashscope") || s.contains("tongyi") || s.contains("通义") { return .asset(name: "vendor_qwen", isMonochrome: false) }
        if hasWord(#"\bgemini_cli\b|\bgeminicli\b"#) { return .asset(name: "vendor_geminicli", isMonochrome: false) }
        if s.contains("gemini") { return .asset(name: "vendor_gemini", isMonochrome: false) }
        if s.contains("antigravity") || hasWord(#"\bagy\b"#) { return .asset(name: "vendor_antigravity", isMonochrome: false) }
        if s.contains("kimi") || s.contains("moonshot") { return .asset(name: "vendor_kimi", isMonochrome: false) }
        if s.contains("chatglm") || s.contains("zhipu") || hasWord(#"\bglm\b"#) { return .asset(name: "vendor_chatglm", isMonochrome: false) }
        if s.contains("ollama") || s.contains("11434") { return .asset(name: "vendor_ollama", isMonochrome: true) }
        if s.contains("llama") || hasWord(#"\bmeta\b"#) { return .asset(name: "vendor_meta", isMonochrome: false) }
        if hasWord(#"\b(cursor_agent|cursor-agent|cursor)\b"#) { return .asset(name: "vendor_cursor", isMonochrome: true) }
        if hasWord(#"\bhermes\b"#) { return .asset(name: "vendor_hermes", isMonochrome: false) }
        if hasWord(#"\bopenclaw\b"#) { return .asset(name: "vendor_openclaw", isMonochrome: false) }
        if hasWord(#"\bopencode\b"#) { return .asset(name: "vendor_opencode", isMonochrome: true) }
        if hasWord(#"\baider\b"#) { return .asset(name: "vendor_aider", isMonochrome: true) }
        if hasWord(#"\bamp\b"#) { return .asset(name: "vendor_amp", isMonochrome: true) }
        if hasWord(#"\bcline\b"#) { return .asset(name: "vendor_cline", isMonochrome: true) }
        if hasWord(#"\bgoose\b"#) { return .asset(name: "vendor_goose", isMonochrome: true) }
        if hasWord(#"\bkiro\b"#) { return .asset(name: "vendor_kiro", isMonochrome: true) }
        if hasWord(#"\bcrush\b"#) { return .asset(name: "vendor_crush", isMonochrome: true) }
        if hasWord(#"\b(droid|factory[-_ ]?droid)\b"#) { return .asset(name: "vendor_droid", isMonochrome: true) }
        if hasWord(#"\bcopilot\b"#) { return .asset(name: "vendor_copilot", isMonochrome: true) }
        if hasWord(#"\bqoder\b"#) { return .asset(name: "vendor_qoder", isMonochrome: true) }
        if hasWord(#"\b(pi|pi_coding|pi-coding)\b"#) { return .asset(name: "vendor_pi", isMonochrome: true) }
        return nil
    }
}

struct AgentVendorIcon: View {
    let agent: String
    var hint: String = ""
    var size: CGFloat = 13.5
    var monochromeTint: Color = .secondary

    var body: some View {
        switch AgentVendorGlyph.resolve(agent: agent, hint: hint) {
        case .asset(let name, let isMonochrome):
            if isMonochrome {
                Image(name)
                    .renderingMode(.template)
                    .resizable()
                    .interpolation(.high)
                    .scaledToFit()
                    .frame(width: size, height: size)
                    .foregroundStyle(monochromeTint)
            } else {
                Image(name)
                    .renderingMode(.original)
                    .resizable()
                    .interpolation(.high)
                    .scaledToFit()
                    .frame(width: size, height: size)
            }
        case .symbol(let symbolName):
            Image(systemName: symbolName)
                .font(.system(size: max(10.5, size - 2.0), weight: .medium))
                .foregroundStyle(monochromeTint)
                .frame(width: size, height: size)
        }
    }
}

struct ComposerSymbolIcon: View {
    let systemName: String
    let highlighted: Bool

    var body: some View {
        Image(systemName: systemName)
            .font(.system(size: 11, weight: .medium))
            .foregroundStyle(highlighted ? Color.primary : Color.secondary)
    }
}

struct ComposerInlineSelector<Leading: View>: View {
    let label: String
    var highlighted: Bool = false
    var showBadgeDot: Bool = false
    var maxLabelWidth: CGFloat? = nil
    @ViewBuilder let leading: () -> Leading

    var body: some View {
        HStack(spacing: 4) {
            leading()
            Text(label)
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(highlighted ? Color.primary : Color.primary.opacity(0.84))
                .lineLimit(1)
                .truncationMode(.tail)
                .frame(maxWidth: maxLabelWidth, alignment: .leading)
            if showBadgeDot {
                Circle()
                    .fill(VeecoPalette.info)
                    .frame(width: 4.5, height: 4.5)
            }
            Image(systemName: "chevron.down")
                .font(.system(size: 8, weight: .semibold))
                .foregroundStyle(.tertiary)
        }
        .padding(.horizontal, 5.5)
        .frame(height: 30)
        .background(
            highlighted ? Color.primary.opacity(0.055) : Color.clear,
            in: Capsule()
        )
        .contentShape(Capsule())
    }
}

extension ComposerInlineSelector where Leading == ComposerSymbolIcon {
    init(
        icon: String,
        label: String,
        highlighted: Bool = false,
        showBadgeDot: Bool = false,
        maxLabelWidth: CGFloat? = nil
    ) {
        self.label = label
        self.highlighted = highlighted
        self.showBadgeDot = showBadgeDot
        self.maxLabelWidth = maxLabelWidth
        self.leading = { ComposerSymbolIcon(systemName: icon, highlighted: highlighted) }
    }
}

struct ComposerInlineDivider: View {
    var body: some View {
        Rectangle()
            .fill(Color.primary.opacity(0.10))
            .frame(width: 0.75, height: 10)
            .padding(.horizontal, 0.5)
    }
}

struct ComposerActionCircle: View {
    enum Mode {
        case send(enabled: Bool)
        case stop
        case loading
    }

    let mode: Mode

    var body: some View {
        Group {
            switch mode {
            case .loading:
                ProgressView()
                    .controlSize(.small)
                    .tint(Color(.systemBackground))
                    .frame(width: 34, height: 34)
                    .background(Color.primary, in: Circle())
            case .stop:
                Image(systemName: "stop.fill")
                    .font(.system(size: 11.5, weight: .bold))
                    .foregroundStyle(Color(.systemBackground))
                    .frame(width: 34, height: 34)
                    .background(Color.primary, in: Circle())
            case .send(let enabled):
                Image(systemName: "arrow.up")
                    .font(.system(size: 15, weight: .bold))
                    .foregroundStyle(enabled ? Color(.systemBackground) : Color.secondary.opacity(0.55))
                    .frame(width: 34, height: 34)
                    .background(enabled ? Color.primary : Color.primary.opacity(0.06), in: Circle())
            }
        }
        .animation(.snappy(duration: 0.16), value: isActive)
    }

    private var isActive: Bool {
        switch mode {
        case .send(let enabled): return enabled
        case .stop, .loading: return true
        }
    }
}

struct ToastOverlayView: View {
    let notice: ToastNotice

    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: notice.isError ? "exclamationmark.circle.fill" : "checkmark.circle.fill")
                .font(.subheadline)
                .foregroundStyle(notice.isError ? VeecoPalette.danger : VeecoPalette.ok)
            Text(notice.message)
                .font(.footnote.weight(.medium))
                .foregroundStyle(.primary)
                .lineLimit(2)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
        .background(.regularMaterial, in: Capsule())
        .overlay(
            Capsule()
                .strokeBorder(VeecoPalette.separator, lineWidth: 0.75)
        )
        .shadow(color: Color.black.opacity(0.08), radius: 10, y: 4)
        .padding(.horizontal, 20)
    }
}

// MARK: - Keyboard Dismissal Helpers

enum KeyboardHelper {
    @MainActor static func dismiss() {
        UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
    }
}

// MARK: - Pull-to-Refresh Stabilizer (Prevents iOS ScrollView / UIRefreshControl Stuck Offset)

private struct ScrollViewRefreshSnapBackView: UIViewRepresentable {
    let completionTick: Int

    final class Coordinator {
        var lastCompletionTick: Int = 0
        var pendingWork: DispatchWorkItem?
        weak var cachedScrollView: UIScrollView?

        deinit {
            pendingWork?.cancel()
        }

        @MainActor
        func scheduleSnapBack(from anchor: UIView, attempt: Int = 0, delay: TimeInterval = 0.12) {
            pendingWork?.cancel()
            guard attempt < 26 else { return }

            let work = DispatchWorkItem { [weak self, weak anchor] in
                guard let self, let anchor, anchor.window != nil else { return }
                Task { @MainActor in
                    self.performSnapBackCheck(from: anchor, attempt: attempt)
                }
            }
            pendingWork = work
            DispatchQueue.main.asyncAfter(deadline: .now() + delay, execute: work)
        }

        @MainActor
        private func performSnapBackCheck(from anchor: UIView, attempt: Int) {
            guard let scrollView = resolveScrollView(from: anchor) else { return }

            // Never fight the user while their finger is still dragging or tracking.
            if scrollView.isTracking || scrollView.isDragging {
                scheduleSnapBack(from: anchor, attempt: attempt + 1, delay: 0.12)
                return
            }

            // If SwiftUI's async refresh action already completed but UIRefreshControl is still spinning,
            // explicitly end it and re-check once the top inset collapses.
            if let rc = scrollView.refreshControl, rc.isRefreshing {
                rc.endRefreshing()
                scheduleSnapBack(from: anchor, attempt: attempt + 1, delay: 0.14)
                return
            }

            // Give natural deceleration a moment before snapping back.
            if scrollView.isDecelerating && attempt < 8 {
                scheduleSnapBack(from: anchor, attempt: attempt + 1, delay: 0.12)
                return
            }

            let restingTopY = -scrollView.adjustedContentInset.top
            if scrollView.contentOffset.y < restingTopY - 1.5 {
                scrollView.setContentOffset(
                    CGPoint(x: scrollView.contentOffset.x, y: restingTopY),
                    animated: true
                )
                // Re-verify once after the collapse animation in case large-title adjustedContentInset shifted.
                if attempt < 22 {
                    scheduleSnapBack(from: anchor, attempt: 22, delay: 0.36)
                }
            }
        }

        @MainActor
        private func resolveScrollView(from anchor: UIView) -> UIScrollView? {
            if let cached = cachedScrollView, cached.window != nil {
                return cached
            }

            // 1. Check ancestors first (if hosted inside a ScrollView/List cell).
            var cursor = anchor.superview
            var ancestorFallback: UIScrollView?
            var depth = 0
            while let current = cursor, depth < 10 {
                if let sv = current as? UIScrollView {
                    if sv.refreshControl != nil {
                        cachedScrollView = sv
                        return sv
                    }
                    if ancestorFallback == nil && sv.bounds.height > 120 {
                        ancestorFallback = sv
                    }
                }
                cursor = current.superview
                depth += 1
            }
            if let ancestorFallback {
                cachedScrollView = ancestorFallback
                return ancestorFallback
            }

            // 2. Search sibling / hosting container subviews (when attached via `.background(...)` on ScrollView/List).
            var container: UIView = anchor
            for _ in 0..<5 {
                guard let parent = container.superview else { break }
                container = parent
                if let found = findRefreshableScrollView(in: container) {
                    cachedScrollView = found
                    return found
                }
            }
            return nil
        }

        @MainActor
        private func findRefreshableScrollView(in root: UIView) -> UIScrollView? {
            var queue: [UIView] = [root]
            var fallback: UIScrollView?
            while !queue.isEmpty {
                let node = queue.removeFirst()
                if let sv = node as? UIScrollView {
                    if sv.refreshControl != nil {
                        return sv
                    }
                    if fallback == nil && (sv.alwaysBounceVertical || sv.bounds.height > 200) && sv.bounds.height > 120 {
                        fallback = sv
                    }
                }
                queue.append(contentsOf: node.subviews)
            }
            return fallback
        }
    }

    func makeCoordinator() -> Coordinator {
        Coordinator()
    }

    func makeUIView(context: Context) -> UIView {
        let view = UIView(frame: .zero)
        view.isUserInteractionEnabled = false
        view.backgroundColor = .clear
        return view
    }

    func updateUIView(_ uiView: UIView, context: Context) {
        if completionTick != context.coordinator.lastCompletionTick {
            context.coordinator.lastCompletionTick = completionTick
            context.coordinator.scheduleSnapBack(from: uiView, attempt: 0, delay: 0.12)
        }
    }
}

private struct VeecoRefreshableModifier: ViewModifier {
    let minimumDuration: TimeInterval
    let action: @MainActor () async -> Void

    @State private var completionTick: Int = 0

    func body(content: Content) -> some View {
        content
            .background(
                ScrollViewRefreshSnapBackView(completionTick: completionTick)
                    .allowsHitTesting(false)
            )
            .refreshable {
                let start = ContinuousClock.now
                defer {
                    completionTick &+= 1
                }
                // Run in an unstructured task so SwiftUI re-renders during pull-to-refresh
                // cannot cancel the refresh mid-flight and leave UIRefreshControl desynced.
                await Task { @MainActor in
                    await action()
                }.value

                let elapsed = start.duration(to: .now)
                let minVisible = Duration.seconds(minimumDuration)
                if elapsed < minVisible {
                    try? await Task.sleep(for: minVisible - elapsed)
                }
            }
    }
}

extension View {
    func veecoRefreshable(
        minimumDuration: TimeInterval = 0.36,
        action: @escaping @MainActor () async -> Void
    ) -> some View {
        modifier(VeecoRefreshableModifier(minimumDuration: minimumDuration, action: action))
    }

    func dismissKeyboardOnTap() -> some View {
        self.simultaneousGesture(
            TapGesture().onEnded {
                KeyboardHelper.dismiss()
            }
        )
    }

    /// Starts long conversation streams at the exact bottom without layout jump,
    /// while keeping short conversations aligned cleanly at the top (iOS 18+).
    func initialBottomScrollAnchor() -> some View {
        modifier(InitialBottomScrollAnchorModifier())
    }
}

private struct InitialBottomScrollAnchorModifier: ViewModifier {
    func body(content: Content) -> some View {
        if #available(iOS 18.0, *) {
            content.defaultScrollAnchor(.bottom, for: .initialOffset)
        } else {
            content
        }
    }
}

// MARK: - Authenticated Image Cache, Thumbnails & Lightbox

@MainActor
final class RemoteImageCache {
    static let shared = RemoteImageCache()
    private let cache = NSCache<NSString, UIImage>()
    private var inFlight: [String: Task<UIImage?, Never>] = [:]
    private var generation: UInt64 = 0
    private nonisolated static let maxDiskBytes: Int = 64 * 1024 * 1024

    private init() {
        cache.countLimit = 120
        cache.totalCostLimit = 64 * 1024 * 1024
    }

    func image(for key: String) -> UIImage? {
        cache.object(forKey: key as NSString)
    }

    func set(_ image: UIImage, for key: String) {
        let cost = Int(image.size.width * image.size.height * image.scale * image.scale * 4)
        cache.setObject(image, forKey: key as NSString, cost: max(1, cost))
    }

    nonisolated static func variantPath(for path: String, width: Int?) -> String {
        guard let width, width > 0 else { return path }
        let trimmed = path.trimmingCharacters(in: .whitespacesAndNewlines)
        guard trimmed.hasPrefix("/api/office/upload/") || (trimmed.hasPrefix("/api/artifact/") && trimmed.contains("/raw")) else {
            return path
        }
        if trimmed.contains("w=") || trimmed.contains("download=1") {
            return path
        }
        let sep = trimmed.contains("?") ? "&" : "?"
        return "\(trimmed)\(sep)w=\(width)"
    }

    func bestCachedImage(for path: String, preferredWidth: Int? = nil) -> UIImage? {
        if let preferredWidth, let exact = image(for: Self.variantPath(for: path, width: preferredWidth)) {
            return exact
        }
        if let orig = image(for: path) {
            return orig
        }
        for w in [1600, 640, 320, 160] {
            if let hit = image(for: Self.variantPath(for: path, width: w)) {
                return hit
            }
        }
        return nil
    }

    func seedUploadedImage(_ image: UIImage, rawData: Data, paths: [String]) {
        var uniqueKeys: [String] = []
        for base in paths where !base.isEmpty {
            let variants = [
                base,
                Self.variantPath(for: base, width: 160),
                Self.variantPath(for: base, width: 640),
                Self.variantPath(for: base, width: 1600),
            ]
            for k in variants where !uniqueKeys.contains(k) {
                uniqueKeys.append(k)
                set(image, for: k)
            }
        }
        let diskKeys = paths.filter { !$0.isEmpty }
        if !diskKeys.isEmpty {
            Task.detached(priority: .utility) {
                for base in diskKeys {
                    Self.writeToDiskAndPrune(data: rawData, for: base)
                    Self.writeToDiskAndPrune(data: rawData, for: Self.variantPath(for: base, width: 640))
                }
            }
        }
    }

    func loadImage(
        path: String,
        api: VeecoAPIClient,
        targetWidth: Int? = nil,
        priority: Float = URLSessionTask.defaultPriority
    ) async -> UIImage? {
        let fetchPath = Self.variantPath(for: path, width: targetWidth)
        if let mem = image(for: fetchPath) {
            return mem
        }
        // If we already have the original full-res image in memory, reuse it immediately for any smaller thumbnail bucket.
        if fetchPath != path, let fullMem = image(for: path) {
            return fullMem
        }
        let gen = generation
        if let existing = inFlight[fetchPath] {
            return await existing.value
        }
        // Use a shared uncancelled inner task so scrolling a chat bubble offscreen never aborts an in-flight download for sibling views.
        let task = Task<UIImage?, Never> {
            let diskImg = await Task.detached(priority: .userInitiated) {
                Self.readAndDecodeFromDisk(for: fetchPath)
                    ?? (fetchPath != path ? Self.readAndDecodeFromDisk(for: path) : nil)
            }.value
            if let diskImg {
                return diskImg
            }
            var fetchedData: Data?
            for attempt in 0..<2 {
                do {
                    fetchedData = try await api.fetchAuthenticatedData(path: fetchPath, priority: priority)
                    break
                } catch let err as VeecoAPIError {
                    switch err {
                    case .unauthorized, .notConnected, .invalidURL:
                        return nil
                    case .serverError(let status, _) where (400...499).contains(status) && status != 408 && status != 429:
                        return nil
                    default:
                        if attempt == 0 {
                            try? await Task.sleep(for: .milliseconds(900))
                            continue
                        }
                        return nil
                    }
                } catch {
                    if attempt == 0 {
                        try? await Task.sleep(for: .milliseconds(900))
                        continue
                    }
                    return nil
                }
            }
            guard let data = fetchedData else {
                return nil
            }
            return await Task.detached(priority: .userInitiated) {
                guard let raw = UIImage(data: data) else { return nil }
                let decoded = raw.preparingForDisplay() ?? raw
                Self.writeToDiskAndPrune(data: data, for: fetchPath)
                return decoded
            }.value
        }
        inFlight[fetchPath] = task
        let result = await task.value
        guard generation == gen else { return nil }
        inFlight.removeValue(forKey: fetchPath)
        if let result {
            set(result, for: fetchPath)
        }
        return result
    }

    func clearAll() {
        generation &+= 1
        cache.removeAllObjects()
        for task in inFlight.values {
            task.cancel()
        }
        inFlight.removeAll()
        Task.detached(priority: .utility) {
            if let dir = Self.diskCacheDirURL {
                try? FileManager.default.removeItem(at: dir)
            }
        }
    }

    private nonisolated static var diskCacheDirURL: URL? {
        FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first?
            .appendingPathComponent("veeco-img-cache", isDirectory: true)
    }

    private nonisolated static func diskFileURL(for key: String) -> URL? {
        guard let dir = diskCacheDirURL else { return nil }
        let digest = SHA256.hash(data: Data(key.utf8))
        let hex = digest.map { String(format: "%02x", $0) }.joined()
        return dir.appendingPathComponent(hex)
    }

    private nonisolated static func readAndDecodeFromDisk(for key: String) -> UIImage? {
        guard let fileURL = diskFileURL(for: key),
              let data = try? Data(contentsOf: fileURL),
              let raw = UIImage(data: data) else {
            return nil
        }
        try? FileManager.default.setAttributes([.modificationDate: Date()], ofItemAtPath: fileURL.path)
        return raw.preparingForDisplay() ?? raw
    }

    private nonisolated static func writeToDiskAndPrune(data: Data, for key: String) {
        guard data.count <= 24 * 1024 * 1024,
              let dir = diskCacheDirURL,
              let fileURL = diskFileURL(for: key) else {
            return
        }
        let fm = FileManager.default
        try? fm.createDirectory(at: dir, withIntermediateDirectories: true)
        try? data.write(to: fileURL, options: [.atomic])
        pruneDiskCacheIfNeeded(in: dir)
    }

    private nonisolated static func pruneDiskCacheIfNeeded(in dir: URL) {
        let fm = FileManager.default
        let keys: [URLResourceKey] = [.fileSizeKey, .contentModificationDateKey, .isRegularFileKey]
        guard let urls = try? fm.contentsOfDirectory(at: dir, includingPropertiesForKeys: keys, options: [.skipsHiddenFiles]) else {
            return
        }
        var items: [(url: URL, size: Int, mtime: Date)] = []
        var total = 0
        for url in urls {
            guard let vals = try? url.resourceValues(forKeys: Set(keys)),
                  vals.isRegularFile == true else { continue }
            let sz = vals.fileSize ?? 0
            let mtime = vals.contentModificationDate ?? .distantPast
            total += sz
            items.append((url, sz, mtime))
        }
        guard total > maxDiskBytes else { return }
        let target = Int(Double(maxDiskBytes) * 0.75)
        items.sort { $0.mtime < $1.mtime }
        for item in items {
            if total <= target { break }
            try? fm.removeItem(at: item.url)
            total -= item.size
        }
    }
}

struct AuthenticatedRemoteImage: View {
    let path: String
    var contentMode: ContentMode = .fill
    var targetWidth: Int? = 640
    var priority: Float = URLSessionTask.defaultPriority
    @Environment(WorkbenchStore.self) private var store
    @State private var uiImage: UIImage?
    @State private var failed = false
    @State private var reloadNonce = 0

    var body: some View {
        Group {
            if let uiImage {
                Image(uiImage: uiImage)
                    .resizable()
                    .aspectRatio(contentMode: contentMode)
            } else if failed {
                Button {
                    Haptics.light()
                    failed = false
                    reloadNonce += 1
                } label: {
                    ZStack {
                        Color.primary.opacity(0.05)
                        VStack(spacing: 4) {
                            Image(systemName: "arrow.clockwise")
                                .font(.caption.weight(.semibold))
                                .foregroundStyle(.secondary)
                            if (targetWidth ?? 640) >= 320 {
                                Text("点击重试")
                                    .font(.caption2)
                                    .foregroundStyle(.tertiary)
                            }
                        }
                    }
                }
                .buttonStyle(.plain)
            } else {
                ZStack {
                    Color.primary.opacity(0.04)
                    ProgressView()
                        .controlSize(.mini)
                }
            }
        }
        .task(id: "\(path)#\(targetWidth ?? 0)#\(reloadNonce)") {
            if let cached = RemoteImageCache.shared.bestCachedImage(for: path, preferredWidth: targetWidth) {
                uiImage = cached
                failed = false
                if RemoteImageCache.shared.image(for: RemoteImageCache.variantPath(for: path, width: targetWidth)) != nil
                    || RemoteImageCache.shared.image(for: path) != nil {
                    return
                }
            }
            failed = false
            if let img = await RemoteImageCache.shared.loadImage(
                path: path,
                api: store.api,
                targetWidth: targetWidth,
                priority: priority
            ) {
                uiImage = img
            } else if !Task.isCancelled && uiImage == nil {
                failed = true
            }
        }
        .onAppear {
            if failed && uiImage == nil {
                failed = false
                reloadNonce += 1
            }
        }
    }
}

struct GalleryImageItem: Identifiable, Hashable, Sendable {
    let id: String
    let title: String
    let path: String
    var subtitle: String = ""
}

struct ImageGalleryPresentation: Identifiable, Equatable {
    let id = UUID()
    let items: [GalleryImageItem]
    let initialID: String
}

/// Native UIScrollView-backed zoomable image canvas (Apple Photos pattern):
/// - Auto aspect-fit centered at 1.0x (never overflows screen)
/// - Pinch zoom (1.0x...up to 8.0x) with native momentum & centering
/// - Double-tap focal zoom in/out
/// - Single-tap chrome toggle
/// - Downward swipe-to-dismiss at 1.0x without fighting horizontal paging
@MainActor
final class CenteringZoomScrollView: UIScrollView, UIScrollViewDelegate, UIGestureRecognizerDelegate {
    let imageView = UIImageView()
    var onSingleTap: (() -> Void)?
    var onZoomScaleChange: ((CGFloat) -> Void)?
    var onDismissDragChanged: ((CGSize) -> Void)?
    var onDismissDragEnded: ((Bool) -> Void)?

    private var lastLayoutSize: CGSize = .zero
    private lazy var doubleTapGesture: UITapGestureRecognizer = {
        let g = UITapGestureRecognizer(target: self, action: #selector(handleDoubleTap(_:)))
        g.numberOfTapsRequired = 2
        return g
    }()

    private lazy var singleTapGesture: UITapGestureRecognizer = {
        let g = UITapGestureRecognizer(target: self, action: #selector(handleSingleTap))
        g.numberOfTapsRequired = 1
        return g
    }()

    private lazy var dismissPanGesture: UIPanGestureRecognizer = {
        let g = UIPanGestureRecognizer(target: self, action: #selector(handleDismissPan(_:)))
        g.maximumNumberOfTouches = 1
        g.delegate = self
        return g
    }()

    override init(frame: CGRect) {
        super.init(frame: frame)
        delegate = self
        showsHorizontalScrollIndicator = false
        showsVerticalScrollIndicator = false
        bounces = true
        bouncesZoom = true
        alwaysBounceVertical = false
        alwaysBounceHorizontal = false
        contentInsetAdjustmentBehavior = .never
        backgroundColor = .clear
        decelerationRate = .fast

        imageView.contentMode = .scaleAspectFit
        imageView.clipsToBounds = true
        imageView.isUserInteractionEnabled = false
        addSubview(imageView)

        singleTapGesture.require(toFail: doubleTapGesture)
        addGestureRecognizer(doubleTapGesture)
        addGestureRecognizer(singleTapGesture)
        addGestureRecognizer(dismissPanGesture)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    func setImage(_ image: UIImage?) {
        if imageView.image === image { return }
        imageView.image = image
        fitImageToBounds()
    }

    func resetZoom(animated: Bool) {
        if zoomScale > minimumZoomScale + 0.01 {
            setZoomScale(minimumZoomScale, animated: animated)
        }
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        guard bounds.size.width > 1, bounds.size.height > 1 else { return }
        if bounds.size != lastLayoutSize {
            lastLayoutSize = bounds.size
            fitImageToBounds()
        } else {
            centerImageView()
        }
    }

    private func fitImageToBounds() {
        let boundsSize = bounds.size
        guard boundsSize.width > 1, boundsSize.height > 1 else { return }
        guard let image = imageView.image, image.size.width > 0, image.size.height > 0 else {
            imageView.frame = .zero
            contentSize = .zero
            return
        }

        if zoomScale != 1.0 {
            setZoomScale(1.0, animated: false)
        }

        let widthRatio = boundsSize.width / image.size.width
        let heightRatio = boundsSize.height / image.size.height
        // Cap upscaling for tiny icons while fitting normal photos/screenshots cleanly
        let fitScale = min(widthRatio, heightRatio, 2.0)
        let fittedWidth = max(1, image.size.width * fitScale)
        let fittedHeight = max(1, image.size.height * fitScale)
        let fittedSize = CGSize(width: fittedWidth, height: fittedHeight)

        imageView.transform = .identity
        imageView.frame = CGRect(origin: .zero, size: fittedSize)
        contentSize = fittedSize
        contentOffset = .zero

        let nativeScale = max(image.size.width / fittedSize.width, image.size.height / fittedSize.height)
        minimumZoomScale = 1.0
        maximumZoomScale = min(max(4.5, nativeScale * 1.5), 8.0)

        centerImageView()
        onZoomScaleChange?(1.0)
    }

    private func centerImageView() {
        let boundsSize = bounds.size
        guard boundsSize.width > 0, boundsSize.height > 0 else { return }
        let offsetX = max((boundsSize.width - contentSize.width) * 0.5, 0)
        let offsetY = max((boundsSize.height - contentSize.height) * 0.5, 0)
        imageView.center = CGPoint(
            x: contentSize.width * 0.5 + offsetX,
            y: contentSize.height * 0.5 + offsetY
        )
    }

    @objc private func handleSingleTap() {
        onSingleTap?()
    }

    @objc private func handleDoubleTap(_ gesture: UITapGestureRecognizer) {
        guard imageView.image != nil else { return }
        if zoomScale > minimumZoomScale + 0.05 {
            setZoomScale(minimumZoomScale, animated: true)
            return
        }
        let targetScale = min(2.6, maximumZoomScale)
        let rawPoint = gesture.location(in: imageView)
        let clampedX = min(max(rawPoint.x, 0), imageView.bounds.width)
        let clampedY = min(max(rawPoint.y, 0), imageView.bounds.height)
        let width = bounds.width / targetScale
        let height = bounds.height / targetScale
        let zoomRect = CGRect(
            x: clampedX - width * 0.5,
            y: clampedY - height * 0.5,
            width: width,
            height: height
        )
        zoom(to: zoomRect, animated: true)
    }

    @objc private func handleDismissPan(_ gesture: UIPanGestureRecognizer) {
        switch gesture.state {
        case .changed:
            let t = gesture.translation(in: self)
            let dy = t.y < 0 ? t.y * 0.22 : t.y
            onDismissDragChanged?(CGSize(width: t.x * 0.5, height: dy))
        case .ended:
            let t = gesture.translation(in: self)
            let v = gesture.velocity(in: self)
            let shouldDismiss = t.y > 105 || v.y > 680
            onDismissDragEnded?(shouldDismiss)
        case .cancelled, .failed:
            onDismissDragEnded?(false)
        default:
            break
        }
    }

    // MARK: - UIScrollViewDelegate

    func viewForZooming(in scrollView: UIScrollView) -> UIView? {
        imageView
    }

    func scrollViewDidZoom(_ scrollView: UIScrollView) {
        centerImageView()
        onZoomScaleChange?(scrollView.zoomScale)
    }

    func scrollViewDidEndZooming(_ scrollView: UIScrollView, with view: UIView?, atScale scale: CGFloat) {
        centerImageView()
        onZoomScaleChange?(scale)
    }

    // MARK: - UIGestureRecognizerDelegate

    override func gestureRecognizerShouldBegin(_ gestureRecognizer: UIGestureRecognizer) -> Bool {
        if gestureRecognizer === dismissPanGesture {
            guard zoomScale <= minimumZoomScale + 0.015 else { return false }
            let v = dismissPanGesture.velocity(in: self)
            return v.y > 20 && abs(v.y) > abs(v.x) * 1.35
        }
        return super.gestureRecognizerShouldBegin(gestureRecognizer)
    }

    func gestureRecognizer(
        _ gestureRecognizer: UIGestureRecognizer,
        shouldRecognizeSimultaneouslyWith otherGestureRecognizer: UIGestureRecognizer
    ) -> Bool {
        false
    }
}

struct ZoomableImageView: UIViewRepresentable {
    let image: UIImage
    var resetToken: Int = 0
    var onSingleTap: () -> Void = {}
    var onZoomScaleChange: (CGFloat) -> Void = { _ in }
    var onDismissDragChanged: (CGSize) -> Void = { _ in }
    var onDismissDragEnded: (Bool) -> Void = { _ in }

    final class Coordinator {
        var lastResetToken: Int = 0
    }

    func makeCoordinator() -> Coordinator {
        Coordinator()
    }

    func makeUIView(context: Context) -> CenteringZoomScrollView {
        let view = CenteringZoomScrollView()
        context.coordinator.lastResetToken = resetToken
        view.onSingleTap = onSingleTap
        view.onZoomScaleChange = onZoomScaleChange
        view.onDismissDragChanged = onDismissDragChanged
        view.onDismissDragEnded = onDismissDragEnded
        view.setImage(image)
        return view
    }

    func updateUIView(_ uiView: CenteringZoomScrollView, context: Context) {
        uiView.onSingleTap = onSingleTap
        uiView.onZoomScaleChange = onZoomScaleChange
        uiView.onDismissDragChanged = onDismissDragChanged
        uiView.onDismissDragEnded = onDismissDragEnded
        uiView.setImage(image)
        if resetToken != context.coordinator.lastResetToken {
            context.coordinator.lastResetToken = resetToken
            uiView.resetZoom(animated: true)
        }
    }
}

private struct GalleryPageContentView: View {
    let item: GalleryImageItem
    let resetToken: Int
    let onSingleTap: () -> Void
    let onZoomScaleChange: (CGFloat) -> Void
    let onDismissDragChanged: (CGSize) -> Void
    let onDismissDragEnded: (Bool) -> Void
    let onImageLoaded: (UIImage) -> Void

    @Environment(WorkbenchStore.self) private var store
    @State private var uiImage: UIImage?
    @State private var failed = false
    @State private var reloadNonce = 0

    init(
        item: GalleryImageItem,
        resetToken: Int,
        onSingleTap: @escaping () -> Void,
        onZoomScaleChange: @escaping (CGFloat) -> Void,
        onDismissDragChanged: @escaping (CGSize) -> Void,
        onDismissDragEnded: @escaping (Bool) -> Void,
        onImageLoaded: @escaping (UIImage) -> Void
    ) {
        self.item = item
        self.resetToken = resetToken
        self.onSingleTap = onSingleTap
        self.onZoomScaleChange = onZoomScaleChange
        self.onDismissDragChanged = onDismissDragChanged
        self.onDismissDragEnded = onDismissDragEnded
        self.onImageLoaded = onImageLoaded
        _uiImage = State(initialValue: RemoteImageCache.shared.bestCachedImage(for: item.path, preferredWidth: 1600))
    }

    var body: some View {
        ZStack {
            if let uiImage {
                ZoomableImageView(
                    image: uiImage,
                    resetToken: resetToken,
                    onSingleTap: onSingleTap,
                    onZoomScaleChange: onZoomScaleChange,
                    onDismissDragChanged: onDismissDragChanged,
                    onDismissDragEnded: onDismissDragEnded
                )
            } else if failed {
                VStack(spacing: 12) {
                    Image(systemName: "photo")
                        .font(.system(size: 34))
                        .foregroundStyle(.white.opacity(0.55))
                    Text("图片加载失败")
                        .font(.subheadline)
                        .foregroundStyle(.white.opacity(0.78))
                    Button {
                        Haptics.light()
                        reloadNonce += 1
                    } label: {
                        Text("重试")
                            .font(.subheadline.weight(.medium))
                            .foregroundStyle(.white)
                            .padding(.horizontal, 18)
                            .padding(.vertical, 8)
                            .background(Color.white.opacity(0.18), in: Capsule())
                    }
                    .buttonStyle(.plain)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .contentShape(Rectangle())
                .onTapGesture { onSingleTap() }
            } else {
                ProgressView()
                    .tint(.white)
                    .controlSize(.regular)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .contentShape(Rectangle())
                    .onTapGesture { onSingleTap() }
            }
        }
        .task(id: "\(item.path)#\(reloadNonce)") {
            let hiResPath = RemoteImageCache.variantPath(for: item.path, width: 1600)
            if let exact = RemoteImageCache.shared.image(for: hiResPath) ?? RemoteImageCache.shared.image(for: item.path) {
                uiImage = exact
                failed = false
                onImageLoaded(exact)
                return
            }
            if uiImage == nil, let preview = RemoteImageCache.shared.bestCachedImage(for: item.path, preferredWidth: 640) {
                uiImage = preview
            }
            failed = false
            if let img = await RemoteImageCache.shared.loadImage(
                path: item.path,
                api: store.api,
                targetWidth: 1600,
                priority: URLSessionTask.highPriority
            ) {
                uiImage = img
                onImageLoaded(img)
            } else if !Task.isCancelled && uiImage == nil {
                failed = true
            }
        }
    }
}

struct ImageGalleryLightbox: View {
    let items: [GalleryImageItem]
    let initialID: String

    @Environment(WorkbenchStore.self) private var store
    @Environment(\.dismiss) private var dismiss

    @State private var selectedID: String
    @State private var showChrome = true
    @State private var zoomScaleByID: [String: CGFloat] = [:]
    @State private var resetTokenByID: [String: Int] = [:]
    @State private var loadedImages: [String: UIImage] = [:]
    @State private var dismissOffset: CGSize = .zero

    init(items: [GalleryImageItem], initialID: String) {
        self.items = items
        self.initialID = initialID
        if items.contains(where: { $0.id == initialID }) {
            _selectedID = State(initialValue: initialID)
        } else {
            _selectedID = State(initialValue: items.first?.id ?? "")
        }
    }

    private var currentIndex: Int {
        items.firstIndex(where: { $0.id == selectedID }) ?? 0
    }

    private var currentItem: GalleryImageItem? {
        guard !items.isEmpty else { return nil }
        return items[min(max(0, currentIndex), items.count - 1)]
    }

    private var currentZoomScale: CGFloat {
        zoomScaleByID[selectedID] ?? 1.0
    }

    private var dismissProgress: CGFloat {
        min(max(dismissOffset.height / 240.0, 0), 1)
    }

    var body: some View {
        ZStack {
            Color.black
                .opacity(Double(max(0.12, 1.0 - dismissProgress * 0.88)))
                .ignoresSafeArea()

            TabView(selection: $selectedID) {
                ForEach(items) { item in
                    GalleryPageContentView(
                        item: item,
                        resetToken: resetTokenByID[item.id] ?? 0,
                        onSingleTap: {
                            withAnimation(.easeInOut(duration: 0.2)) {
                                showChrome.toggle()
                            }
                        },
                        onZoomScaleChange: { scale in
                            zoomScaleByID[item.id] = scale
                        },
                        onDismissDragChanged: { offset in
                            dismissOffset = offset
                        },
                        onDismissDragEnded: { shouldDismiss in
                            if shouldDismiss {
                                Haptics.light()
                                dismiss()
                            } else {
                                withAnimation(.spring(response: 0.28, dampingFraction: 0.86)) {
                                    dismissOffset = .zero
                                }
                            }
                        },
                        onImageLoaded: { img in
                            loadedImages[item.id] = img
                        }
                    )
                    .tag(item.id)
                }
            }
            .tabViewStyle(.page(indexDisplayMode: .never))
            .offset(dismissOffset)
            .scaleEffect(max(0.84, 1.0 - dismissProgress * 0.14))

            if showChrome && dismissProgress < 0.04 {
                VStack(spacing: 0) {
                    topBar
                    Spacer()
                    bottomControls
                }
                .transition(.opacity)
            }
        }
        .preferredColorScheme(.dark)
        .statusBarHidden(!showChrome)
        .onChange(of: selectedID) { oldID, newID in
            if oldID != newID {
                resetTokenByID[oldID, default: 0] += 1
                zoomScaleByID[oldID] = 1.0
                if let cached = RemoteImageCache.shared.image(for: currentItem?.path ?? "") {
                    loadedImages[newID] = cached
                }
                prefetchNeighbors(around: currentIndex)
            }
        }
        .task {
            if let item = currentItem, let cached = RemoteImageCache.shared.image(for: item.path) {
                loadedImages[item.id] = cached
            }
            prefetchNeighbors(around: currentIndex)
        }
    }

    private var topBar: some View {
        HStack(spacing: 12) {
            Button {
                Haptics.light()
                dismiss()
            } label: {
                Image(systemName: "xmark")
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(.white)
                    .frame(width: 36, height: 36)
                    .background(Color.black.opacity(0.62), in: Circle())
                    .overlay(Circle().strokeBorder(Color.white.opacity(0.20), lineWidth: 0.6))
            }
            .buttonStyle(.plain)
            .accessibilityLabel("关闭预览")

            Spacer(minLength: 4)

            VStack(spacing: 1) {
                if items.count > 1 {
                    Text("\(currentIndex + 1) / \(items.count)")
                        .font(.caption.weight(.semibold).monospacedDigit())
                        .foregroundStyle(.white)
                }
                if let item = currentItem {
                    Text(item.title)
                        .font(items.count > 1 ? .caption2 : .footnote.weight(.semibold))
                        .foregroundStyle(items.count > 1 ? .white.opacity(0.84) : .white)
                        .lineLimit(1)
                        .truncationMode(.middle)
                    if items.count == 1 && !item.subtitle.isEmpty {
                        Text(item.subtitle)
                            .font(.caption2)
                            .foregroundStyle(.white.opacity(0.72))
                            .lineLimit(1)
                    }
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 6)
            .background(Color.black.opacity(0.62), in: Capsule())
            .overlay(Capsule().strokeBorder(Color.white.opacity(0.18), lineWidth: 0.6))
            .layoutPriority(1)

            Spacer(minLength: 4)

            if let item = currentItem, let img = loadedImages[item.id] {
                let previewImage = Image(uiImage: img)
                ShareLink(
                    item: previewImage,
                    preview: SharePreview(item.title, image: previewImage)
                ) {
                    Image(systemName: "square.and.arrow.up")
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(.white)
                        .frame(width: 36, height: 36)
                        .background(Color.black.opacity(0.62), in: Circle())
                        .overlay(Circle().strokeBorder(Color.white.opacity(0.20), lineWidth: 0.6))
                }
                .buttonStyle(.plain)
                .accessibilityLabel("分享或保存图片")
            } else {
                Color.clear
                    .frame(width: 36, height: 36)
            }
        }
        .padding(.horizontal, 16)
        .padding(.top, 10)
        .padding(.bottom, 16)
        .background(
            LinearGradient(
                colors: [Color.black.opacity(0.65), Color.black.opacity(0.22), Color.clear],
                startPoint: .top,
                endPoint: .bottom
            )
            .ignoresSafeArea(edges: .top)
        )
    }

    private var bottomControls: some View {
        VStack(spacing: 10) {
            if currentZoomScale > 1.05 {
                Button {
                    Haptics.light()
                    resetTokenByID[selectedID, default: 0] += 1
                    zoomScaleByID[selectedID] = 1.0
                } label: {
                    HStack(spacing: 5) {
                        Image(systemName: "arrow.down.right.and.arrow.up.left")
                            .font(.system(size: 11, weight: .semibold))
                        Text(String(format: "%.1f× · 还原", currentZoomScale))
                            .font(.caption.weight(.medium).monospacedDigit())
                    }
                    .foregroundStyle(.white)
                    .padding(.horizontal, 12)
                    .padding(.vertical, 6)
                    .background(Color.black.opacity(0.65), in: Capsule())
                    .overlay(Capsule().strokeBorder(Color.white.opacity(0.22), lineWidth: 0.6))
                }
                .buttonStyle(.plain)
            }

            if items.count > 1 {
                HStack(spacing: 8) {
                    Button {
                        step(by: -1)
                    } label: {
                        Image(systemName: "chevron.left")
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundStyle(currentIndex > 0 ? .white : .white.opacity(0.35))
                            .frame(width: 32, height: 32)
                            .background(Color.black.opacity(0.62), in: Circle())
                            .overlay(Circle().strokeBorder(Color.white.opacity(0.20), lineWidth: 0.6))
                    }
                    .buttonStyle(.plain)
                    .disabled(currentIndex == 0)
                    .accessibilityLabel("上一张")

                    ScrollViewReader { proxy in
                        ScrollView(.horizontal, showsIndicators: false) {
                            LazyHStack(spacing: 8) {
                                ForEach(items) { item in
                                    let isSelected = item.id == selectedID
                                    Button {
                                        guard item.id != selectedID else { return }
                                        Haptics.selection()
                                        withAnimation(.snappy(duration: 0.22)) {
                                            selectedID = item.id
                                        }
                                    } label: {
                                        AuthenticatedRemoteImage(
                                            path: item.path,
                                            contentMode: .fill,
                                            targetWidth: 160,
                                            priority: URLSessionTask.lowPriority
                                        )
                                            .frame(width: isSelected ? 48 : 42, height: isSelected ? 48 : 42)
                                            .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                                            .overlay(
                                                RoundedRectangle(cornerRadius: 8, style: .continuous)
                                                    .strokeBorder(
                                                        isSelected ? Color.white : Color.white.opacity(0.28),
                                                        lineWidth: isSelected ? 2.2 : 0.6
                                                    )
                                            )
                                            .shadow(color: .black.opacity(0.45), radius: 3, y: 1)
                                            .opacity(isSelected ? 1.0 : 0.68)
                                    }
                                    .buttonStyle(.plain)
                                    .id(item.id)
                                }
                            }
                            .padding(.horizontal, 6)
                            .padding(.vertical, 4)
                        }
                        .frame(height: 56)
                        .onChange(of: selectedID) { _, newID in
                            withAnimation(.snappy(duration: 0.22)) {
                                proxy.scrollTo(newID, anchor: .center)
                            }
                        }
                        .onAppear {
                            proxy.scrollTo(selectedID, anchor: .center)
                        }
                    }

                    Button {
                        step(by: 1)
                    } label: {
                        Image(systemName: "chevron.right")
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundStyle(currentIndex < items.count - 1 ? .white : .white.opacity(0.35))
                            .frame(width: 32, height: 32)
                            .background(Color.black.opacity(0.62), in: Circle())
                            .overlay(Circle().strokeBorder(Color.white.opacity(0.20), lineWidth: 0.6))
                    }
                    .buttonStyle(.plain)
                    .disabled(currentIndex >= items.count - 1)
                    .accessibilityLabel("下一张")
                }
                .padding(.horizontal, 12)
                .padding(.top, 12)
                .padding(.bottom, 8)
                .background(
                    LinearGradient(
                        colors: [Color.clear, Color.black.opacity(0.62), Color.black.opacity(0.88)],
                        startPoint: .top,
                        endPoint: .bottom
                    )
                    .ignoresSafeArea(edges: .bottom)
                )
            }
        }
    }

    private func step(by delta: Int) {
        let next = currentIndex + delta
        guard next >= 0, next < items.count else { return }
        Haptics.selection()
        withAnimation(.snappy(duration: 0.22)) {
            selectedID = items[next].id
        }
    }

    private func prefetchNeighbors(around index: Int) {
        let neighborIndices = [index + 1, index - 1].filter { $0 >= 0 && $0 < items.count }
        let pathsToLoad = neighborIndices.compactMap { idx -> String? in
            let path = items[idx].path
            let hi = RemoteImageCache.variantPath(for: path, width: 1600)
            return (RemoteImageCache.shared.image(for: hi) == nil && RemoteImageCache.shared.image(for: path) == nil) ? path : nil
        }
        guard !pathsToLoad.isEmpty else { return }
        let api = store.api
        Task {
            // Let the active main photo win the relay tunnel first before background-prefetching neighbors.
            try? await Task.sleep(for: .milliseconds(350))
            for path in pathsToLoad {
                guard !Task.isCancelled else { break }
                let hi = RemoteImageCache.variantPath(for: path, width: 1600)
                if RemoteImageCache.shared.image(for: hi) != nil || RemoteImageCache.shared.image(for: path) != nil {
                    continue
                }
                _ = await RemoteImageCache.shared.loadImage(
                    path: path,
                    api: api,
                    targetWidth: 1600,
                    priority: URLSessionTask.lowPriority
                )
            }
        }
    }
}

struct ImageLightboxSheet: View {
    let title: String
    let path: String

    var body: some View {
        ImageGalleryLightbox(
            items: [GalleryImageItem(id: path, title: title, path: path)],
            initialID: path
        )
    }
}

struct VideoPlayerPresentation: Identifiable, Sendable {
    let id: String
    let title: String
    let path: String
}

struct AuthenticatedVideoPlayerSheet: View {
    let presentation: VideoPlayerPresentation
    @Environment(WorkbenchStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    @State private var player: AVPlayer?
    @State private var isLoading = true
    @State private var errorMessage = ""

    var body: some View {
        NavigationStack {
            ZStack {
                Color.black.ignoresSafeArea()
                if let player {
                    VideoPlayer(player: player)
                        .ignoresSafeArea(edges: .bottom)
                        .onAppear {
                            player.play()
                        }
                        .onDisappear {
                            player.pause()
                        }
                } else if isLoading {
                    VStack(spacing: 12) {
                        ProgressView()
                            .tint(.white)
                        Text("正在加载视频…")
                            .font(.footnote)
                            .foregroundStyle(.white.opacity(0.78))
                    }
                } else {
                    VStack(spacing: 14) {
                        Image(systemName: "video.slash")
                            .font(.largeTitle)
                            .foregroundStyle(.white.opacity(0.65))
                        Text(errorMessage.isEmpty ? "视频暂时无法加载" : errorMessage)
                            .font(.subheadline)
                            .foregroundStyle(.white.opacity(0.85))
                            .multilineTextAlignment(.center)
                            .padding(.horizontal, 24)
                        Button("重试") {
                            Task { await loadVideo() }
                        }
                        .buttonStyle(.borderedProminent)
                    }
                }
            }
            .navigationTitle(presentation.title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbarColorScheme(.dark, for: .navigationBar)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("关闭") { dismiss() }
                }
            }
            .task(id: presentation.id) {
                await loadVideo()
            }
        }
    }

    private func loadVideo() async {
        isLoading = true
        errorMessage = ""
        do {
            let localURL = try await store.api.downloadAuthenticatedFile(
                path: presentation.path,
                filename: presentation.title
            )
            player = AVPlayer(url: localURL)
        } catch {
            errorMessage = error.localizedDescription
        }
        isLoading = false
    }
}

struct MessageAttachmentsView: View {
    let attachments: [UploadedAttachment]
    var alignRight: Bool = true
    var galleryImages: [GalleryImageItem]? = nil
    @State private var imageGallery: ImageGalleryPresentation?
    @State private var videoPlayer: VideoPlayerPresentation?

    private var imageAttachments: [UploadedAttachment] {
        attachments.filter(\.isImage)
    }

    private var videoAttachments: [UploadedAttachment] {
        attachments.filter(\.isVideo)
    }

    private var fileAttachments: [UploadedAttachment] {
        attachments.filter { !$0.isImage && !$0.isVideo }
    }

    private func openPreview(for att: UploadedAttachment) {
        Haptics.light()
        let items: [GalleryImageItem]
        if let provided = galleryImages, provided.contains(where: { $0.id == att.id }) {
            items = provided
        } else {
            items = imageAttachments.map {
                GalleryImageItem(id: $0.id, title: $0.filename, path: $0.resolvedPath)
            }
        }
        imageGallery = ImageGalleryPresentation(items: items, initialID: att.id)
    }

    var body: some View {
        VStack(alignment: alignRight ? .trailing : .leading, spacing: 6) {
            if !imageAttachments.isEmpty {
                if imageAttachments.count == 1, let only = imageAttachments.first {
                    Button {
                        openPreview(for: only)
                    } label: {
                        AuthenticatedRemoteImage(path: only.resolvedPath, contentMode: .fill)
                            .frame(width: 190, height: 145)
                            .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
                            .overlay(
                                RoundedRectangle(cornerRadius: 14, style: .continuous)
                                    .strokeBorder(VeecoPalette.separator, lineWidth: 0.6)
                            )
                    }
                    .buttonStyle(.plain)
                } else {
                    let cols = Array(repeating: GridItem(.fixed(82), spacing: 6), count: min(3, imageAttachments.count))
                    LazyVGrid(columns: cols, alignment: alignRight ? .trailing : .leading, spacing: 6) {
                        ForEach(imageAttachments) { att in
                            Button {
                                openPreview(for: att)
                            } label: {
                                AuthenticatedRemoteImage(path: att.resolvedPath, contentMode: .fill)
                                    .frame(width: 82, height: 82)
                                    .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
                                    .overlay(
                                        RoundedRectangle(cornerRadius: 12, style: .continuous)
                                            .strokeBorder(VeecoPalette.separator, lineWidth: 0.6)
                                    )
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
            }

            if !videoAttachments.isEmpty {
                VStack(alignment: alignRight ? .trailing : .leading, spacing: 6) {
                    ForEach(videoAttachments) { att in
                        Button {
                            Haptics.light()
                            videoPlayer = VideoPlayerPresentation(id: att.id, title: att.filename, path: att.resolvedPath)
                        } label: {
                            ZStack {
                                if let poster = att.posterPath {
                                    AuthenticatedRemoteImage(path: poster, contentMode: .fill)
                                } else {
                                    LinearGradient(
                                        colors: [Color(.secondarySystemFill), Color(.tertiarySystemFill)],
                                        startPoint: .topLeading,
                                        endPoint: .bottomTrailing
                                    )
                                    Image(systemName: "video.fill")
                                        .font(.title2)
                                        .foregroundStyle(.secondary)
                                }
                                Circle()
                                    .fill(Color.black.opacity(0.6))
                                    .frame(width: 40, height: 40)
                                    .overlay(
                                        Image(systemName: "play.fill")
                                            .font(.subheadline.weight(.semibold))
                                            .foregroundStyle(.white)
                                            .offset(x: 1)
                                    )
                            }
                            .frame(width: 190, height: 124)
                            .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
                            .overlay(alignment: .bottomTrailing) {
                                if let dur = att.formattedDuration {
                                    Text(dur)
                                        .font(.caption2.weight(.semibold).monospacedDigit())
                                        .foregroundStyle(.white)
                                        .padding(.horizontal, 6)
                                        .padding(.vertical, 2)
                                        .background(Color.black.opacity(0.68), in: Capsule())
                                        .padding(7)
                                }
                            }
                            .overlay(
                                RoundedRectangle(cornerRadius: 14, style: .continuous)
                                    .strokeBorder(VeecoPalette.separator, lineWidth: 0.6)
                            )
                        }
                        .buttonStyle(.plain)
                    }
                }
            }

            if !fileAttachments.isEmpty {
                VStack(alignment: alignRight ? .trailing : .leading, spacing: 4) {
                    ForEach(fileAttachments) { att in
                        HStack(spacing: 6) {
                            Image(systemName: "doc.text")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                            Text(att.filename)
                                .font(.caption.weight(.medium))
                                .foregroundStyle(.primary)
                                .lineLimit(1)
                        }
                        .padding(.horizontal, 10)
                        .padding(.vertical, 6)
                        .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                        .overlay(
                            RoundedRectangle(cornerRadius: 10, style: .continuous)
                                .strokeBorder(VeecoPalette.separator, lineWidth: 0.75)
                        )
                    }
                }
            }
        }
        .fullScreenCover(item: $imageGallery) { presentation in
            ImageGalleryLightbox(items: presentation.items, initialID: presentation.initialID)
        }
        .fullScreenCover(item: $videoPlayer) { presentation in
            AuthenticatedVideoPlayerSheet(presentation: presentation)
        }
    }
}

struct UploadingPhotoItem: Identifiable {
    let id: UUID
    var preview: UIImage?
    var isVideo: Bool
    var progress: Double?
    var statusLabel: String?

    init(
        id: UUID = UUID(),
        preview: UIImage? = nil,
        isVideo: Bool = false,
        progress: Double? = nil,
        statusLabel: String? = nil
    ) {
        self.id = id
        self.preview = preview
        self.isVideo = isVideo
        self.progress = progress
        self.statusLabel = statusLabel
    }
}

struct ComposerAttachmentsStrip: View {
    let attachments: [UploadedAttachment]
    let isUploading: Bool
    var uploadingItems: [UploadingPhotoItem] = []
    var horizontalPadding: CGFloat = 12
    let onRemove: (String) -> Void
    @State private var imageGallery: ImageGalleryPresentation?
    @State private var videoPlayer: VideoPlayerPresentation?

    private var imageAttachments: [UploadedAttachment] {
        attachments.filter(\.isImage)
    }

    var body: some View {
        if !attachments.isEmpty || isUploading || !uploadingItems.isEmpty {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) {
                    ForEach(attachments) { att in
                        ZStack(alignment: .topTrailing) {
                            if att.isVideo {
                                Button {
                                    Haptics.light()
                                    videoPlayer = VideoPlayerPresentation(id: att.id, title: att.filename, path: att.resolvedPath)
                                } label: {
                                    ZStack {
                                        if let poster = att.posterPath {
                                            AuthenticatedRemoteImage(path: poster, contentMode: .fill)
                                        } else {
                                            Color(.tertiarySystemFill)
                                            Image(systemName: "video.fill")
                                                .font(.caption)
                                                .foregroundStyle(.secondary)
                                        }
                                        Circle()
                                            .fill(Color.black.opacity(0.62))
                                            .frame(width: 22, height: 22)
                                            .overlay(
                                                Image(systemName: "play.fill")
                                                    .font(.system(size: 9, weight: .bold))
                                                    .foregroundStyle(.white)
                                                    .offset(x: 0.5)
                                            )
                                    }
                                    .frame(width: 58, height: 50)
                                    .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                                    .overlay(alignment: .bottomTrailing) {
                                        if let dur = att.formattedDuration {
                                            Text(dur)
                                                .font(.system(size: 9, weight: .semibold).monospacedDigit())
                                                .foregroundStyle(.white)
                                                .padding(.horizontal, 4)
                                                .padding(.vertical, 1)
                                                .background(Color.black.opacity(0.7), in: RoundedRectangle(cornerRadius: 4, style: .continuous))
                                                .padding(3)
                                        }
                                    }
                                    .overlay(
                                        RoundedRectangle(cornerRadius: 10, style: .continuous)
                                            .strokeBorder(VeecoPalette.separator, lineWidth: 0.6)
                                    )
                                }
                                .buttonStyle(.plain)
                            } else if att.isImage {
                                Button {
                                    Haptics.light()
                                    let items = imageAttachments.map {
                                        GalleryImageItem(id: $0.id, title: $0.filename, path: $0.resolvedPath)
                                    }
                                    imageGallery = ImageGalleryPresentation(items: items, initialID: att.id)
                                } label: {
                                    AuthenticatedRemoteImage(path: att.resolvedPath, contentMode: .fill)
                                        .frame(width: 50, height: 50)
                                        .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                                        .overlay(
                                            RoundedRectangle(cornerRadius: 10, style: .continuous)
                                                .strokeBorder(VeecoPalette.separator, lineWidth: 0.6)
                                        )
                                }
                                .buttonStyle(.plain)
                            } else {
                                VStack(spacing: 2) {
                                    Image(systemName: "doc.text")
                                        .font(.caption)
                                    Text(att.filename)
                                        .font(.caption2)
                                        .lineLimit(1)
                                }
                                .frame(width: 64, height: 50)
                                .padding(.horizontal, 4)
                                .background(Color(.systemBackground), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                                .overlay(
                                    RoundedRectangle(cornerRadius: 10, style: .continuous)
                                        .strokeBorder(VeecoPalette.separator, lineWidth: 0.6)
                                )
                            }

                            Button {
                                Haptics.light()
                                onRemove(att.id)
                            } label: {
                                Image(systemName: "xmark.circle.fill")
                                    .font(.system(size: 16))
                                    .symbolRenderingMode(.palette)
                                    .foregroundStyle(Color(.systemBackground), Color.primary.opacity(0.85))
                            }
                            .offset(x: 5, y: -5)
                            .buttonStyle(.plain)
                        }
                        .padding(.top, 6)
                    }

                    if !uploadingItems.isEmpty {
                        ForEach(uploadingItems) { item in
                            ZStack {
                                if let preview = item.preview {
                                    Image(uiImage: preview)
                                        .resizable()
                                        .aspectRatio(contentMode: .fill)
                                        .frame(width: item.isVideo ? 58 : 50, height: 50)
                                        .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                                        .overlay(
                                            RoundedRectangle(cornerRadius: 10, style: .continuous)
                                                .fill(Color.black.opacity(0.42))
                                        )
                                    VStack(spacing: 2) {
                                        if let p = item.progress, p > 0 {
                                            ProgressView(value: min(max(p, 0), 1))
                                                .progressViewStyle(.circular)
                                                .controlSize(.mini)
                                                .tint(.white)
                                        } else {
                                            ProgressView()
                                                .controlSize(.small)
                                                .tint(.white)
                                        }
                                        if let label = item.statusLabel, !label.isEmpty {
                                            Text(label)
                                                .font(.system(size: 9, weight: .semibold).monospacedDigit())
                                                .foregroundStyle(.white)
                                                .lineLimit(1)
                                        }
                                    }
                                } else {
                                    VStack(spacing: 3) {
                                        ProgressView().controlSize(.small)
                                        Text(item.statusLabel ?? (item.isVideo ? "传视频" : "上传中"))
                                            .font(.caption2.monospacedDigit())
                                            .foregroundStyle(.secondary)
                                            .lineLimit(1)
                                    }
                                    .frame(width: item.isVideo ? 58 : 50, height: 50)
                                    .background(Color(.systemBackground), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                                }
                            }
                            .frame(width: item.isVideo ? 58 : 50, height: 50)
                            .overlay(
                                RoundedRectangle(cornerRadius: 10, style: .continuous)
                                    .strokeBorder(VeecoPalette.separator, lineWidth: 0.6)
                            )
                            .padding(.top, 6)
                        }
                    } else if isUploading {
                        VStack(spacing: 3) {
                            ProgressView().controlSize(.small)
                            Text("上传中")
                                .font(.caption2)
                                .foregroundStyle(.secondary)
                        }
                        .frame(width: 50, height: 50)
                        .background(Color(.systemBackground), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                        .overlay(
                            RoundedRectangle(cornerRadius: 10, style: .continuous)
                                .strokeBorder(VeecoPalette.separator, lineWidth: 0.6)
                        )
                        .padding(.top, 6)
                    }
                }
                .padding(.horizontal, horizontalPadding)
                .padding(.top, 4)
                .padding(.bottom, 2)
            }
            .fullScreenCover(item: $imageGallery) { presentation in
                ImageGalleryLightbox(items: presentation.items, initialID: presentation.initialID)
            }
            .fullScreenCover(item: $videoPlayer) { presentation in
                AuthenticatedVideoPlayerSheet(presentation: presentation)
            }
        }
    }
}

struct ComposerEngineModelMenu: View {
    let activeAgent: String
    let engines: [String]
    let spec: AgentModelSpec?
    @Binding var params: ModelParams
    let agentFullName: (String) -> String
    let onSelectAgent: (String) -> Void
    var maxLabelWidth: CGFloat = 96

    private var shortAgentLabel: String {
        TextClean.compactAgentDisplayName(activeAgent, label: spec?.label)
    }

    private var effectiveModelID: String {
        guard let spec else { return params.model }
        return params.model.isEmpty ? spec.effectiveDefaultModel : params.model
    }

    private var effectiveEffort: String {
        guard let spec else { return params.effort }
        return params.effort.isEmpty
            ? (spec.effort.isEmpty ? spec.localDefaultEffort : spec.effort)
            : params.effort
    }

    private var effectiveSpeed: String {
        guard let spec else { return params.speed }
        return params.speed.isEmpty
            ? (spec.speed.isEmpty ? spec.localDefaultSpeed : spec.speed)
            : params.speed
    }

    private var hasCustomOverride: Bool {
        guard let spec else { return false }
        let defaultEffort = spec.effort.isEmpty ? spec.localDefaultEffort : spec.effort
        let defaultSpeed = spec.speed.isEmpty ? spec.localDefaultSpeed : spec.speed
        let modelChanged = !params.model.isEmpty && params.model != spec.effectiveDefaultModel
        let effortChanged = !params.effort.isEmpty && params.effort != defaultEffort
        let speedChanged = !params.speed.isEmpty && params.speed != defaultSpeed
        return modelChanged || effortChanged || speedChanged
    }

    private var currentModelDisplay: String {
        guard let spec else { return "默认" }
        let m = effectiveModelID
        guard !m.isEmpty else { return "默认" }
        let matched = spec.models.first(where: { $0.id == m })?.label
        return TextClean.compactModelDisplayName(m, label: matched, maxLength: 24)
    }

    private var currentEffortDisplay: String {
        effectiveEffort.isEmpty ? "默认" : TextClean.effortDisplayName(effectiveEffort)
    }

    private var currentSpeedDisplay: String {
        effectiveSpeed.isEmpty ? "默认" : TextClean.speedDisplayName(effectiveSpeed)
    }

    var body: some View {
        Menu {
            if let spec, spec.hasSelectableOptions {
                Section("\(agentFullName(activeAgent)) · 模型与参数") {
                    if !spec.models.isEmpty {
                        Menu {
                            Button {
                                params.model = ""
                                Haptics.selection()
                            } label: {
                                let defLabel = spec.effectiveDefaultModel.isEmpty
                                    ? "默认"
                                    : "默认 (\(TextClean.compactModelDisplayName(spec.effectiveDefaultModel, maxLength: 22)))"
                                Label(defLabel, systemImage: params.model.isEmpty ? "checkmark" : "circle")
                            }
                            ForEach(spec.models) { choice in
                                Button {
                                    params.model = choice.id
                                    Haptics.selection()
                                } label: {
                                    Label(choice.label, systemImage: params.model == choice.id ? "checkmark" : "cpu")
                                }
                            }
                        } label: {
                            Label("模型", systemImage: "cpu")
                            Text(currentModelDisplay)
                        }
                    }

                    if !spec.capabilities.efforts.isEmpty {
                        Menu {
                            Button {
                                params.effort = ""
                                Haptics.selection()
                            } label: {
                                Label("默认思考深度", systemImage: params.effort.isEmpty ? "checkmark" : "circle")
                            }
                            ForEach(spec.capabilities.efforts, id: \.self) { eff in
                                Button {
                                    params.effort = eff
                                    Haptics.selection()
                                } label: {
                                    Label(TextClean.effortDisplayName(eff), systemImage: params.effort == eff ? "checkmark" : "brain")
                                }
                            }
                        } label: {
                            Label("思考深度", systemImage: "brain")
                            Text(currentEffortDisplay)
                        }
                    }

                    if !spec.capabilities.speeds.isEmpty {
                        Menu {
                            Button {
                                params.speed = ""
                                Haptics.selection()
                            } label: {
                                Label("默认速度", systemImage: params.speed.isEmpty ? "checkmark" : "circle")
                            }
                            ForEach(spec.capabilities.speeds, id: \.self) { spd in
                                Button {
                                    params.speed = spd
                                    Haptics.selection()
                                } label: {
                                    Label(
                                        TextClean.speedDisplayName(spd),
                                        systemImage: params.speed == spd ? "checkmark" : "gauge.with.dots.needle.67percent"
                                    )
                                }
                            }
                        } label: {
                            Label("推理速度", systemImage: "gauge.with.dots.needle.67percent")
                            Text(currentSpeedDisplay)
                        }
                    }
                }
            }

            Section("执行引擎") {
                ForEach(engines, id: \.self) { eng in
                    let displayName = agentFullName(eng)
                    Toggle(isOn: Binding(
                        get: { activeAgent == eng },
                        set: { selected in
                            if selected {
                                onSelectAgent(eng)
                                Haptics.selection()
                            }
                        }
                    )) {
                        switch AgentVendorGlyph.resolve(agent: eng, hint: displayName) {
                        case .asset(let name, _):
                            Label(displayName, image: name)
                        case .symbol(let symbolName):
                            Label(displayName, systemImage: symbolName)
                        }
                    }
                }
            }
        } label: {
            ComposerInlineSelector(
                label: shortAgentLabel,
                highlighted: hasCustomOverride,
                showBadgeDot: hasCustomOverride,
                maxLabelWidth: maxLabelWidth
            ) {
                AgentVendorIcon(
                    agent: activeAgent,
                    hint: spec?.label ?? agentFullName(activeAgent),
                    size: 13.5,
                    monochromeTint: hasCustomOverride ? Color.primary : Color.secondary
                )
            }
        }
    }
}

struct InlineModelParamsMenu: View {
    let spec: AgentModelSpec
    @Binding var params: ModelParams
    var highlighted: Bool = false

    private var activeLabel: String {
        let m = params.model.isEmpty ? spec.effectiveDefaultModel : params.model
        let eff = params.effort.isEmpty ? (spec.effort.isEmpty ? spec.localDefaultEffort : spec.effort) : params.effort
        let spd = params.speed.isEmpty ? (spec.speed.isEmpty ? spec.localDefaultSpeed : params.speed) : params.speed
        var parts: [String] = []
        if !m.isEmpty {
            let matchedLabel = spec.models.first(where: { $0.id == m })?.label
            parts.append(TextClean.compactModelDisplayName(m, label: matchedLabel, maxLength: 16))
        }
        if !eff.isEmpty && !TextClean.modelIncludesEffortSuffix(m, effort: eff) {
            parts.append(TextClean.effortDisplayName(eff))
        }
        if spd == "fast" { parts.append("1.5×") }
        return parts.isEmpty ? "默认模型" : parts.joined(separator: " · ")
    }

    var body: some View {
        let curModel = params.model
        let curEffort = params.effort
        let curSpeed = params.speed
        Menu {
            if !spec.models.isEmpty {
                Section("模型") {
                    Button {
                        params.model = ""
                        Haptics.selection()
                    } label: {
                        let defLabel = spec.effectiveDefaultModel.isEmpty
                            ? "默认"
                            : "默认 (\(TextClean.compactModelDisplayName(spec.effectiveDefaultModel, maxLength: 22)))"
                        Label(defLabel, systemImage: curModel.isEmpty ? "checkmark" : "circle")
                    }
                    ForEach(spec.models) { choice in
                        Button {
                            params.model = choice.id
                            Haptics.selection()
                        } label: {
                            Label(choice.label, systemImage: curModel == choice.id ? "checkmark" : "cpu")
                        }
                    }
                }
            }
            if !spec.capabilities.efforts.isEmpty {
                Section("思考深度") {
                    Button {
                        params.effort = ""
                        Haptics.selection()
                    } label: {
                        Label("默认思考深度", systemImage: curEffort.isEmpty ? "checkmark" : "circle")
                    }
                    ForEach(spec.capabilities.efforts, id: \.self) { eff in
                        Button {
                            params.effort = eff
                            Haptics.selection()
                        } label: {
                            Label(TextClean.effortDisplayName(eff), systemImage: curEffort == eff ? "checkmark" : "brain")
                        }
                    }
                }
            }
            if !spec.capabilities.speeds.isEmpty {
                Section("推理速度") {
                    Button {
                        params.speed = ""
                        Haptics.selection()
                    } label: {
                        Label("默认速度", systemImage: curSpeed.isEmpty ? "checkmark" : "circle")
                    }
                    ForEach(spec.capabilities.speeds, id: \.self) { spd in
                        Button {
                            params.speed = spd
                            Haptics.selection()
                        } label: {
                            Label(TextClean.speedDisplayName(spd), systemImage: curSpeed == spd ? "checkmark" : "gauge.with.dots.needle.67percent")
                        }
                    }
                }
            }
        } label: {
            ComposerInlineSelector(
                icon: "cpu",
                label: activeLabel,
                highlighted: highlighted || !params.isEmpty,
                maxLabelWidth: 148
            )
        }
    }
}

// MARK: - Rich Native Markdown Renderer (PC Codex-Parity Editorial Mobile Typography)

@MainActor
private final class MarkdownBlockCache {
    static let shared = MarkdownBlockCache()

    final class Entry {
        let blocks: [MarkdownContentView.Block]
        init(_ blocks: [MarkdownContentView.Block]) {
            self.blocks = blocks
        }
    }

    private let cache = NSCache<NSString, Entry>()

    private init() {
        cache.countLimit = 240
    }

    func blocks(for markdown: String) -> [MarkdownContentView.Block] {
        let key = markdown as NSString
        if let hit = cache.object(forKey: key) {
            return hit.blocks
        }
        let parsed = MarkdownContentView.parseBlocks(markdown)
        cache.setObject(Entry(parsed), forKey: key)
        return parsed
    }
}

private struct MarkdownCodeBlockView: View {
    let lang: String
    let code: String
    @State private var copied = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 8) {
                Text(lang.isEmpty ? "代码" : lang)
                    .font(.system(size: 11, weight: .medium, design: .monospaced))
                    .foregroundStyle(.secondary)
                Spacer()
                Button {
                    UIPasteboard.general.string = code
                    Haptics.light()
                    withAnimation(.easeInOut(duration: 0.16)) { copied = true }
                    Task { @MainActor in
                        try? await Task.sleep(nanoseconds: 1_500_000_000)
                        withAnimation(.easeInOut(duration: 0.16)) { copied = false }
                    }
                } label: {
                    HStack(spacing: 4) {
                        Image(systemName: copied ? "checkmark" : "doc.on.doc")
                            .font(.system(size: 10.5, weight: .semibold))
                        Text(copied ? "已复制" : "复制")
                            .font(.system(size: 11, weight: .medium))
                    }
                    .foregroundStyle(copied ? VeecoPalette.ok : .secondary)
                }
                .buttonStyle(.plain)
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 7)
            .background(Color.primary.opacity(0.045))

            ScrollView(.horizontal, showsIndicators: false) {
                Text(code)
                    .font(.system(size: 12.5, weight: .regular, design: .monospaced))
                    .foregroundStyle(VeecoPalette.proseInk)
                    .lineSpacing(3.5)
                    .textSelection(.enabled)
                    .padding(.horizontal, 12)
                    .padding(.vertical, 10)
            }
        }
        .background(VeecoPalette.cmdStripBg, in: RoundedRectangle(cornerRadius: 11, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 11, style: .continuous)
                .strokeBorder(VeecoPalette.cmdStripBorder, lineWidth: 0.75)
        )
    }
}

struct MarkdownContentView: View, Equatable {
    let markdown: String

    nonisolated static func == (lhs: Self, rhs: Self) -> Bool {
        lhs.markdown == rhs.markdown
    }

    fileprivate enum InlineCodeKind {
        case plain, route, cmd, path, ok

        var foreground: Color {
            switch self {
            case .plain: return VeecoPalette.inlineCodeFg
            case .route: return VeecoPalette.codeRouteFg
            case .cmd: return VeecoPalette.codeCmdFg
            case .path: return VeecoPalette.codePathFg
            case .ok: return VeecoPalette.codeOkFg
            }
        }

        var background: Color {
            switch self {
            case .plain: return VeecoPalette.inlineCodeBg
            case .route: return VeecoPalette.codeRouteBg
            case .cmd: return VeecoPalette.codeCmdBg
            case .path: return VeecoPalette.codePathBg
            case .ok: return VeecoPalette.codeOkBg
            }
        }
    }

    fileprivate enum Block: Identifiable {
        case heading(id: Int, level: Int, attributed: AttributedString)
        case paragraph(id: Int, attributed: AttributedString)
        case bullet(id: Int, indent: Int, attributed: AttributedString)
        case commandBullet(id: Int, indent: Int, command: String, kind: InlineCodeKind, verdict: String?, detail: AttributedString?)
        case numbered(id: Int, indent: Int, number: String, attributed: AttributedString)
        case quote(id: Int, attributed: AttributedString)
        case rule(id: Int)
        case code(id: Int, lang: String, code: String)
        case table(id: Int, headers: [AttributedString], rows: [[AttributedString]])

        var id: Int {
            switch self {
            case .heading(let id, _, _),
                 .paragraph(let id, _),
                 .bullet(let id, _, _),
                 .commandBullet(let id, _, _, _, _, _),
                 .numbered(let id, _, _, _),
                 .quote(let id, _),
                 .rule(let id),
                 .code(let id, _, _),
                 .table(let id, _, _):
                return id
            }
        }

        var listIndent: Int? {
            switch self {
            case .bullet(_, let indent, _),
                 .commandBullet(_, let indent, _, _, _, _),
                 .numbered(_, let indent, _, _):
                return indent
            default:
                return nil
            }
        }

        var isHeading: Bool {
            if case .heading = self { return true }
            return false
        }

        var isRule: Bool {
            if case .rule = self { return true }
            return false
        }
    }

    private static let fileLinkRegex: NSRegularExpression? = try? NSRegularExpression(
        pattern: #"\[([^\]]+)\]\(file://([^\)]+)\)"#
    )
    private static let fileLineSuffixRegex: NSRegularExpression? = try? NSRegularExpression(
        pattern: #"#L(\d+)(?:-L?(\d+))?$"#
    )
    private static let commandLeadRegex: NSRegularExpression? = try? NSRegularExpression(
        pattern: #"^`([^`\n]{10,})`\s*(?:[:：—–]|->|→|\s+(?=返回|输出|状态|已|通过|全通))\s*(.+)$"#
    )
    private static let shortPassVerdictRegex: NSRegularExpression? = try? NSRegularExpression(
        pattern: #"^(?:\*{0,2})((?:\d+\/\d+\s*)?(?:全通|全部通过|通过|OK|PASS(?:ED)?))(?:\*{0,2})[。.\s]*$"#,
        options: .caseInsensitive
    )
    private static let leadingPassVerdictRegex: NSRegularExpression? = try? NSRegularExpression(
        pattern: #"^(?:\*{0,2})((?:\d+\/\d+\s*)?(?:全通|全部通过|通过|OK|PASS(?:ED)?))(?:\*{0,2})\s*(?:[,，:：—–-]\s*(.+)|([（(].+))$"#,
        options: .caseInsensitive
    )
    private static let routeCodeRegex: NSRegularExpression? = try? NSRegularExpression(
        pattern: #"^(?:(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+\S+|\/(?:api|health|ws|static|v\d)\b\S*|(?:127\.0\.0\.1|localhost)(?::\d+)?(?:\/\S*)?|https?:\/\/\S+|wss?:\/\/\S+)$"#,
        options: .caseInsensitive
    )
    private static let okCodeRegex: NSRegularExpression? = try? NSRegularExpression(
        pattern: #"(?:=\s*(?:ok|pass(?:ed)?|true)\s*$)|^(?:200\s*OK|OK|PASS(?:ED)?|\d+\/\d+\s+(?:OK|Pass))$"#,
        options: .caseInsensitive
    )
    private static let cmdCodeRegex: NSRegularExpression? = try? NSRegularExpression(
        pattern: #"^(?:(?:PYTHONPATH=\S+\s+|ENV=\S+\s+)?(?:python3?|node|npm|npx|pnpm|yarn|uv|pip3?|git|curl|bash|zsh|sh|chmod|mkdir|rm|cp|mv|ls|cat|grep|rg|sed|awk|lsof|ps|kill|sqlite3|pytest|playwright|xcodebuild|xcrun|swift|gradle|\.\/gradlew)\s+\S|(?:PRAGMA|SELECT|INSERT|UPDATE|DELETE|CREATE|ALTER|DROP)\s+\S)"#,
        options: .caseInsensitive
    )
    private static let pathCodeRegex: NSRegularExpression? = try? NSRegularExpression(
        pattern: #"^(?:\.[a-z0-9_-]+\/\S+|~\/\S+|\/tmp\/\S+|(?:\S+\/)?[a-z0-9._-]+\.(?:sqlite3?|db|pid|sock|lock|env|swift|kt|py|js|cjs|ts|css|md|json|yaml|yml))$"#,
        options: .caseInsensitive
    )

    private var blocks: [Block] {
        MarkdownBlockCache.shared.blocks(for: markdown)
    }

    var body: some View {
        let items = blocks
        VStack(alignment: .leading, spacing: 0) {
            ForEach(Array(items.enumerated()), id: \.element.id) { idx, block in
                let prev = idx > 0 ? items[idx - 1] : nil
                blockRow(block, prev: prev)
                    .padding(.top, topSpacing(for: block, prev: prev))
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder
    private func blockRow(_ block: Block, prev: Block?) -> some View {
        switch block {
        case .heading(_, let level, let attributed):
            VStack(alignment: .leading, spacing: 0) {
                if level <= 2, let prev, !prev.isRule, !prev.isHeading {
                    Divider()
                        .opacity(0.55)
                        .padding(.bottom, 12)
                }
                Text(attributed)
                    .font(headingFont(level))
                    .foregroundStyle(.primary)
                    .lineSpacing(level <= 2 ? 3 : 2.5)
                    .tracking(level <= 2 ? -0.2 : -0.1)
                    .textSelection(.enabled)
            }

        case .paragraph(_, let attributed):
            Text(attributed)
                .font(.system(size: 15, weight: .regular))
                .foregroundStyle(VeecoPalette.proseInk)
                .lineSpacing(5.5)
                .textSelection(.enabled)

        case .bullet(_, let indent, let attributed):
            bulletRow(indent: indent, attributed: attributed)

        case .commandBullet(_, let indent, let command, let kind, let verdict, let detail):
            commandBulletRow(indent: indent, command: command, kind: kind, verdict: verdict, detail: detail)

        case .numbered(_, let indent, let number, let attributed):
            let isSub = indent > 0
            HStack(alignment: .firstTextBaseline, spacing: 7) {
                Text("\(number).")
                    .font(.system(size: isSub ? 13 : 13.5, weight: .semibold).monospacedDigit())
                    .foregroundStyle(.secondary)
                    .frame(minWidth: 18, alignment: .trailing)
                Text(attributed)
                    .font(.system(size: isSub ? 14 : 15, weight: .regular))
                    .foregroundStyle(isSub ? VeecoPalette.proseSubInk : VeecoPalette.proseInk)
                    .lineSpacing(isSub ? 4.5 : 5.5)
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .padding(.leading, CGFloat(min(indent, 2)) * 12)

        case .quote(_, let attributed):
            HStack(alignment: .top, spacing: 10) {
                RoundedRectangle(cornerRadius: 2)
                    .fill(VeecoPalette.separator.opacity(0.9))
                    .frame(width: 3)
                Text(attributed)
                    .font(.system(size: 14, weight: .regular))
                    .foregroundStyle(VeecoPalette.proseSubInk)
                    .lineSpacing(4.5)
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 8)
            .background(Color.primary.opacity(0.032), in: RoundedRectangle(cornerRadius: 8, style: .continuous))

        case .rule:
            Divider()
                .opacity(0.6)
                .padding(.vertical, 4)

        case .code(_, let lang, let code):
            MarkdownCodeBlockView(lang: lang, code: code)

        case .table(_, let headers, let rows):
            tableView(headers: headers, rows: rows)
        }
    }

    @ViewBuilder
    private func bulletRow(indent: Int, attributed: AttributedString) -> some View {
        let isSub = indent > 0
        if isSub {
            HStack(alignment: .top, spacing: 8) {
                RoundedRectangle(cornerRadius: 1)
                    .fill(VeecoPalette.separator.opacity(0.75))
                    .frame(width: 1.5)
                    .padding(.vertical, 3)
                Text(attributed)
                    .font(.system(size: 14, weight: .regular))
                    .foregroundStyle(VeecoPalette.proseSubInk)
                    .lineSpacing(4.5)
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .padding(.leading, CGFloat(min(indent, 2)) * 11)
        } else {
            HStack(alignment: .top, spacing: 9) {
                Circle()
                    .fill(Color.secondary.opacity(0.65))
                    .frame(width: 5, height: 5)
                    .padding(.top, 8)
                Text(attributed)
                    .font(.system(size: 15, weight: .regular))
                    .foregroundStyle(VeecoPalette.proseInk)
                    .lineSpacing(5.5)
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    @ViewBuilder
    private func commandBulletRow(
        indent: Int,
        command: String,
        kind: InlineCodeKind,
        verdict: String?,
        detail: AttributedString?
    ) -> some View {
        let isSub = indent > 0
        HStack(alignment: .top, spacing: 8) {
            if isSub {
                RoundedRectangle(cornerRadius: 1)
                    .fill(VeecoPalette.separator.opacity(0.75))
                    .frame(width: 1.5)
                    .padding(.vertical, 3)
            } else {
                Circle()
                    .fill(Color.secondary.opacity(0.65))
                    .frame(width: 5, height: 5)
                    .padding(.top, 9)
            }

            VStack(alignment: .leading, spacing: 4.5) {
                HStack(alignment: .top, spacing: 6) {
                    Text(command)
                        .font(.system(size: 12, weight: .medium, design: .monospaced))
                        .foregroundStyle(kind.foreground)
                        .lineSpacing(3)
                        .textSelection(.enabled)
                        .padding(.horizontal, 7.5)
                        .padding(.vertical, 4)
                        .background(kind.background, in: RoundedRectangle(cornerRadius: 6, style: .continuous))
                        .overlay(
                            RoundedRectangle(cornerRadius: 6, style: .continuous)
                                .strokeBorder(VeecoPalette.cmdStripBorder, lineWidth: 0.5)
                        )

                    if let verdict, !verdict.isEmpty {
                        HStack(spacing: 3) {
                            Image(systemName: "checkmark")
                                .font(.system(size: 9.5, weight: .bold))
                            Text(verdict)
                                .font(.system(size: 11.5, weight: .semibold))
                        }
                        .foregroundStyle(VeecoPalette.codeOkFg)
                        .padding(.horizontal, 7)
                        .padding(.vertical, 3.5)
                        .background(VeecoPalette.codeOkBg, in: Capsule())
                        .fixedSize()
                        .padding(.top, 1)
                    }
                }

                if let detail {
                    Text(detail)
                        .font(.system(size: isSub ? 13.5 : 14.5, weight: .regular))
                        .foregroundStyle(isSub ? VeecoPalette.proseSubInk : VeecoPalette.proseInk)
                        .lineSpacing(4.5)
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(.leading, isSub ? CGFloat(min(indent, 2)) * 11 : 0)
    }

    private func topSpacing(for block: Block, prev: Block?) -> CGFloat {
        guard let prev else { return 0 }
        switch block {
        case .heading(_, let level, _):
            if prev.isHeading { return 6 }
            switch level {
            case 1: return 20
            case 2: return 18
            case 3: return 15
            default: return 13
            }
        case .paragraph:
            return prev.isHeading ? 6 : 10
        case .bullet(_, let indent, _), .commandBullet(_, let indent, _, _, _, _), .numbered(_, let indent, _, _):
            if prev.isHeading { return 6 }
            if indent > 0 {
                return 6
            }
            if let prevIndent = prev.listIndent, prevIndent > 0 {
                return 12
            }
            return 8
        case .quote, .code, .table:
            return prev.isHeading ? 6 : 10
        case .rule:
            return 14
        }
    }

    private func headingFont(_ level: Int) -> Font {
        switch level {
        case 1: return .system(size: 19, weight: .bold)
        case 2: return .system(size: 17, weight: .bold)
        case 3: return .system(size: 15.5, weight: .bold)
        default: return .system(size: 14.5, weight: .semibold)
        }
    }

    fileprivate static func parseBlocks(_ raw: String) -> [Block] {
        let lines = raw.replacingOccurrences(of: "\r\n", with: "\n").components(separatedBy: "\n")
        var result: [Block] = []
        var paraBuf: [String] = []
        var quoteBuf: [String] = []
        var codeBuf: [String] = []
        var codeLang = ""
        var inCode = false
        var idx = 0
        var i = 0

        func flushPara() {
            let joined = paraBuf.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
            if !joined.isEmpty {
                // Promote standalone short all-bold lines (e.g. **关键改动**) to level-4 headings for clear rhythm
                if !joined.contains("\n"),
                   joined.hasPrefix("**"),
                   joined.hasSuffix("**"),
                   joined.count >= 6,
                   joined.count <= 48 {
                    let inner = String(joined.dropFirst(2).dropLast(2))
                    if !inner.contains("**"), !inner.hasSuffix("。"), !inner.hasSuffix(".") {
                        result.append(.heading(id: idx, level: 4, attributed: inlineAttributed(inner, baseSize: 14.5, isHeading: true)))
                        idx += 1
                        paraBuf.removeAll()
                        return
                    }
                }
                result.append(.paragraph(id: idx, attributed: inlineAttributed(joined, baseSize: 15)))
                idx += 1
            }
            paraBuf.removeAll()
        }

        func flushQuote() {
            let joined = quoteBuf.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
            if !joined.isEmpty {
                result.append(.quote(id: idx, attributed: inlineAttributed(joined, baseSize: 14, isSubItem: true)))
                idx += 1
            }
            quoteBuf.removeAll()
        }

        while i < lines.count {
            let line = lines[i]
            let trimmed = line.trimmingCharacters(in: .whitespaces)

            if trimmed.hasPrefix("```") {
                flushPara()
                flushQuote()
                if inCode {
                    result.append(.code(id: idx, lang: codeLang, code: codeBuf.joined(separator: "\n")))
                    idx += 1
                    codeBuf.removeAll()
                    codeLang = ""
                    inCode = false
                } else {
                    inCode = true
                    codeLang = String(trimmed.dropFirst(3)).trimmingCharacters(in: .whitespaces)
                }
                i += 1
                continue
            }

            if inCode {
                codeBuf.append(line)
                i += 1
                continue
            }

            if trimmed.isEmpty {
                flushPara()
                flushQuote()
                i += 1
                continue
            }

            // Horizontal rule
            if trimmed == "---" || trimmed == "***" || trimmed == "___" {
                flushPara()
                flushQuote()
                result.append(.rule(id: idx))
                idx += 1
                i += 1
                continue
            }

            // Markdown table detection (header + separator row)
            if trimmed.contains("|"),
               i + 1 < lines.count,
               isTableSeparator(lines[i + 1]) {
                flushPara()
                flushQuote()
                let headers = splitTableRow(line)
                i += 2
                var tableRows: [[String]] = []
                while i < lines.count {
                    let rowLine = lines[i].trimmingCharacters(in: .whitespaces)
                    if rowLine.isEmpty || !rowLine.contains("|") { break }
                    tableRows.append(splitTableRow(lines[i]))
                    i += 1
                }
                if !headers.isEmpty {
                    let attrHeaders = headers.map { inlineAttributed($0, baseSize: 13, isHeading: true) }
                    let attrRows = tableRows.map { row in row.map { inlineAttributed($0, baseSize: 13) } }
                    result.append(.table(id: idx, headers: attrHeaders, rows: attrRows))
                    idx += 1
                }
                continue
            }

            // Headings (# to ####)
            if let (level, content) = parseHeading(trimmed) {
                flushPara()
                flushQuote()
                let headingSize: CGFloat = level == 1 ? 19 : (level == 2 ? 17 : (level == 3 ? 15.5 : 14.5))
                result.append(.heading(id: idx, level: level, attributed: inlineAttributed(content, baseSize: headingSize, isHeading: true)))
                idx += 1
                i += 1
                continue
            }

            // Blockquote
            if trimmed.hasPrefix(">") {
                flushPara()
                let qText = String(trimmed.dropFirst()).trimmingCharacters(in: .whitespaces)
                quoteBuf.append(qText)
                i += 1
                continue
            } else {
                flushQuote()
            }

            // Unordered list item (- / * / •)
            if let (indent, content) = parseBullet(line) {
                flushPara()
                if let parsedCmd = parseCommandBullet(content, isSubItem: indent > 0) {
                    result.append(.commandBullet(
                        id: idx,
                        indent: indent,
                        command: parsedCmd.command,
                        kind: parsedCmd.kind,
                        verdict: parsedCmd.verdict,
                        detail: parsedCmd.detail
                    ))
                } else {
                    result.append(.bullet(
                        id: idx,
                        indent: indent,
                        attributed: inlineAttributed(content, baseSize: indent > 0 ? 14 : 15, isSubItem: indent > 0)
                    ))
                }
                idx += 1
                i += 1
                continue
            }

            // Ordered list item (1. / 2. ...)
            if let (indent, number, content) = parseNumbered(line) {
                flushPara()
                result.append(.numbered(
                    id: idx,
                    indent: indent,
                    number: number,
                    attributed: inlineAttributed(content, baseSize: indent > 0 ? 14 : 15, isSubItem: indent > 0)
                ))
                idx += 1
                i += 1
                continue
            }

            paraBuf.append(line)
            i += 1
        }

        if inCode && !codeBuf.isEmpty {
            result.append(.code(id: idx, lang: codeLang, code: codeBuf.joined(separator: "\n")))
        } else {
            flushPara()
            flushQuote()
        }
        return result
    }

    private static func parseCommandBullet(
        _ content: String,
        isSubItem: Bool
    ) -> (command: String, kind: InlineCodeKind, verdict: String?, detail: AttributedString?)? {
        guard let regex = commandLeadRegex else { return nil }
        let fullRange = NSRange(content.startIndex..., in: content)
        guard let match = regex.firstMatch(in: content, range: fullRange),
              let cmdRange = Range(match.range(at: 1), in: content),
              let restRange = Range(match.range(at: 2), in: content) else {
            return nil
        }
        let cmd = String(content[cmdRange]).trimmingCharacters(in: .whitespaces)
        let rest = String(content[restRange]).trimmingCharacters(in: .whitespaces)
        guard !cmd.isEmpty, !rest.isEmpty else { return nil }
        let kind = classifyInlineCodeKind(cmd)
        guard kind == .cmd || kind == .route || (cmd.contains(" ") && cmd.count >= 20) else {
            return nil
        }
        let rRange = NSRange(rest.startIndex..., in: rest)
        if let vRegex = shortPassVerdictRegex,
           let vMatch = vRegex.firstMatch(in: rest, range: rRange),
           let labelRange = Range(vMatch.range(at: 1), in: rest) {
            let verdictLabel = String(rest[labelRange]).trimmingCharacters(in: .whitespaces)
            return (cmd, kind, verdictLabel, nil)
        }
        let detailSize: CGFloat = isSubItem ? 13.5 : 14.5
        if let lvRegex = leadingPassVerdictRegex,
           let lvMatch = lvRegex.firstMatch(in: rest, range: rRange),
           let labelRange = Range(lvMatch.range(at: 1), in: rest) {
            let verdictLabel = String(rest[labelRange]).trimmingCharacters(in: .whitespaces)
            let detailStr: String? = {
                if lvMatch.range(at: 2).location != NSNotFound, let r = Range(lvMatch.range(at: 2), in: rest) {
                    return String(rest[r]).trimmingCharacters(in: .whitespaces)
                }
                if lvMatch.range(at: 3).location != NSNotFound, let r = Range(lvMatch.range(at: 3), in: rest) {
                    var s = String(rest[r]).trimmingCharacters(in: .whitespaces)
                    if (s.hasPrefix("（") && s.hasSuffix("）")) || (s.hasPrefix("(") && s.hasSuffix(")")) {
                        s = String(s.dropFirst().dropLast()).trimmingCharacters(in: .whitespaces)
                    } else if (s.hasPrefix("（") && s.hasSuffix("）。")) || (s.hasPrefix("(") && s.hasSuffix(").")) {
                        s = String(s.dropFirst().dropLast(2)).trimmingCharacters(in: .whitespaces)
                    }
                    return s
                }
                return nil
            }()
            if let detailStr, !detailStr.isEmpty {
                return (cmd, kind, verdictLabel, inlineAttributed(detailStr, baseSize: detailSize, isSubItem: isSubItem))
            }
        }
        return (cmd, kind, nil, inlineAttributed(rest, baseSize: detailSize, isSubItem: isSubItem))
    }

    private static func parseHeading(_ trimmed: String) -> (Int, String)? {
        for level in [4, 3, 2, 1] {
            let prefix = String(repeating: "#", count: level) + " "
            if trimmed.hasPrefix(prefix) {
                return (level, String(trimmed.dropFirst(prefix.count)).trimmingCharacters(in: .whitespaces))
            }
        }
        return nil
    }

    private static func parseBullet(_ line: String) -> (Int, String)? {
        var leadingSpaces = 0
        for ch in line {
            if ch == " " { leadingSpaces += 1 }
            else if ch == "\t" { leadingSpaces += 2 }
            else { break }
        }
        let rest = line.dropFirst(line.prefix(while: { $0 == " " || $0 == "\t" }).count)
        for prefix in ["- ", "* ", "• ", "+ "] {
            if rest.hasPrefix(prefix) {
                let text = String(rest.dropFirst(prefix.count)).trimmingCharacters(in: .whitespaces)
                if !text.isEmpty {
                    return (leadingSpaces / 2, text)
                }
            }
        }
        return nil
    }

    private static func parseNumbered(_ line: String) -> (Int, String, String)? {
        var leadingSpaces = 0
        for ch in line {
            if ch == " " { leadingSpaces += 1 }
            else if ch == "\t" { leadingSpaces += 2 }
            else { break }
        }
        let rest = String(line.dropFirst(line.prefix(while: { $0 == " " || $0 == "\t" }).count))
        guard let dotIdx = rest.firstIndex(of: ".") else { return nil }
        let numPart = String(rest[..<dotIdx])
        guard !numPart.isEmpty, numPart.count <= 3, numPart.allSatisfy(\.isNumber) else { return nil }
        let afterDot = rest[rest.index(after: dotIdx)...]
        guard afterDot.hasPrefix(" ") else { return nil }
        let content = afterDot.trimmingCharacters(in: .whitespaces)
        guard !content.isEmpty else { return nil }
        return (leadingSpaces / 2, numPart, content)
    }

    private static func isTableSeparator(_ line: String) -> Bool {
        let t = line.trimmingCharacters(in: .whitespaces)
        guard t.contains("|") && t.contains("-") else { return false }
        let cells = splitTableRow(t)
        guard !cells.isEmpty else { return false }
        return cells.allSatisfy { cell in
            let s = cell.trimmingCharacters(in: .whitespaces)
            return !s.isEmpty && s.allSatisfy { $0 == "-" || $0 == ":" }
        }
    }

    private static func splitTableRow(_ line: String) -> [String] {
        var s = line.trimmingCharacters(in: .whitespaces)
        if s.hasPrefix("|") { s.removeFirst() }
        if s.hasSuffix("|") { s.removeLast() }
        return s.components(separatedBy: "|").map {
            $0.trimmingCharacters(in: .whitespaces)
                .replacingOccurrences(of: "<br>", with: "\n", options: .caseInsensitive)
                .replacingOccurrences(of: "<br/>", with: "\n", options: .caseInsensitive)
        }
    }

    fileprivate static func classifyInlineCodeKind(_ rawCode: String) -> InlineCodeKind {
        let s = rawCode.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !s.isEmpty else { return .plain }
        let ns = NSRange(s.startIndex..., in: s)
        if routeCodeRegex?.firstMatch(in: s, range: ns) != nil { return .route }
        if okCodeRegex?.firstMatch(in: s, range: ns) != nil { return .ok }
        if cmdCodeRegex?.firstMatch(in: s, range: ns) != nil { return .cmd }
        if pathCodeRegex?.firstMatch(in: s, range: ns) != nil { return .path }
        return .plain
    }

    private static func sanitizeInlineMarkdown(_ raw: String) -> String {
        // Convert local Mac file:// links like [app.js](file:///.../app.js#L120) to semantic file-ref tokens
        // while preserving line anchors so two links to the same file remain distinct.
        guard let regex = fileLinkRegex else { return raw }
        let matches = regex.matches(in: raw, range: NSRange(raw.startIndex..., in: raw))
        guard !matches.isEmpty else { return raw }
        var out = raw
        for m in matches.reversed() {
            guard let fullRange = Range(m.range, in: out),
                  let labelRange = Range(m.range(at: 1), in: out),
                  let urlRange = Range(m.range(at: 2), in: out) else {
                continue
            }
            var label = String(out[labelRange]).trimmingCharacters(in: .whitespaces)
            let urlTail = String(out[urlRange])
            if !label.contains(":"),
               let lineRegex = fileLineSuffixRegex,
               let lm = lineRegex.firstMatch(in: urlTail, range: NSRange(urlTail.startIndex..., in: urlTail)),
               let startR = Range(lm.range(at: 1), in: urlTail) {
                let startLine = String(urlTail[startR])
                if lm.range(at: 2).location != NSNotFound,
                   let endR = Range(lm.range(at: 2), in: urlTail) {
                    label += ":\(startLine)-\(urlTail[endR])"
                } else {
                    label += ":\(startLine)"
                }
            }
            out.replaceSubrange(fullRange, with: "[\(label)](veeco-file://ref)")
        }
        return out
    }

    private static func inlineAttributed(
        _ raw: String,
        baseSize: CGFloat = 15,
        isHeading: Bool = false,
        isSubItem: Bool = false
    ) -> AttributedString {
        let cleaned = sanitizeInlineMarkdown(raw)
        guard let parsed = try? AttributedString(
            markdown: cleaned,
            options: AttributedString.MarkdownParsingOptions(
                interpretedSyntax: .inlineOnlyPreservingWhitespace
            )
        ) else {
            return AttributedString(cleaned)
        }

        let codeSize = max(11.5, baseSize - 2.2)
        var result = AttributedString()
        for run in parsed.runs {
            let snippet = String(parsed[run.range].characters)
            var piece = AttributedString(snippet)

            if let link = run.link, link.scheme == "veeco-file" {
                piece = AttributedString("\u{202F}\(snippet)\u{202F}")
                piece.font = .system(size: codeSize, weight: .medium, design: .monospaced)
                piece.foregroundColor = VeecoPalette.fileRefFg
                piece.backgroundColor = VeecoPalette.fileRefBg
            } else if let intent = run.inlinePresentationIntent, intent.contains(.code) {
                let kind = classifyInlineCodeKind(snippet)
                let isBoldCode = isHeading || intent.contains(.stronglyEmphasized)
                piece = AttributedString("\u{202F}\(snippet)\u{202F}")
                piece.font = .system(size: codeSize, weight: isBoldCode ? .semibold : .regular, design: .monospaced)
                piece.foregroundColor = kind.foreground
                piece.backgroundColor = kind.background
            } else {
                let intent = run.inlinePresentationIntent
                let isBold = intent?.contains(.stronglyEmphasized) == true
                let isItalic = intent?.contains(.emphasized) == true
                let isStrike = intent?.contains(.strikethrough) == true

                if isBold {
                    piece.font = .system(size: baseSize, weight: isHeading ? .bold : .semibold)
                    if !isHeading {
                        piece.foregroundColor = .primary
                    }
                } else if isItalic {
                    piece.font = .system(size: baseSize, weight: .regular).italic()
                }
                if isStrike {
                    piece.strikethroughStyle = .single
                    piece.foregroundColor = .secondary
                }
                if let link = run.link, link.scheme == "http" || link.scheme == "https" {
                    piece.link = link
                    piece.foregroundColor = VeecoPalette.fileRefFg
                    piece.underlineStyle = .single
                }
            }
            result.append(piece)
        }
        return result
    }

    private func tableView(headers: [AttributedString], rows: [[AttributedString]]) -> some View {
        let colWidths: [CGFloat] = headers.enumerated().map { idx, _ in
            if headers.count == 2 { return idx == 0 ? 120 : 210 }
            if idx == headers.count - 1 { return 185 }
            return 118
        }
        return ScrollView(.horizontal, showsIndicators: false) {
            VStack(alignment: .leading, spacing: 0) {
                HStack(alignment: .top, spacing: 0) {
                    ForEach(Array(headers.enumerated()), id: \.offset) { idx, h in
                        Text(h)
                            .font(.system(size: 12.5, weight: .semibold))
                            .foregroundStyle(.primary)
                            .frame(width: colWidths[idx], alignment: .leading)
                            .padding(.horizontal, 10)
                            .padding(.vertical, 8)
                    }
                }
                .background(Color.primary.opacity(0.05))

                ForEach(Array(rows.enumerated()), id: \.offset) { rIdx, row in
                    Divider()
                    HStack(alignment: .top, spacing: 0) {
                        ForEach(0..<headers.count, id: \.self) { cIdx in
                            let val = cIdx < row.count ? row[cIdx] : AttributedString("")
                            Text(val)
                                .font(.system(size: 13, weight: .regular))
                                .foregroundStyle(VeecoPalette.proseInk)
                                .lineSpacing(3)
                                .frame(width: colWidths[cIdx], alignment: .leading)
                                .padding(.horizontal, 10)
                                .padding(.vertical, 8)
                        }
                    }
                    .background(rIdx % 2 == 1 ? Color.primary.opacity(0.022) : Color.clear)
                }
            }
        }
        .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 11, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 11, style: .continuous)
                .strokeBorder(VeecoPalette.cmdStripBorder, lineWidth: 0.75)
        )
    }
}

// MARK: - Task Status Helpers

extension TaskSummary {
    var statusDisplayText: String {
        if isArchived { return "已归档" }
        if isQuestion { return "待回答" }
        if isPlanConfirm { return "待批计划" }
        if isBlocked { return "需接管" }
        if isUnackedDelivery { return "新交付" }
        if status == "done" { return "已验收" }
        if isRunning {
            if status == "queued" { return "排队中" }
            if status == "publishing" { return "交付中" }
            return "进行中"
        }
        if status == "paused" { return "已暂停" }
        return "等待中"
    }

    var statusTone: SemanticTone {
        if isArchived { return .neutral }
        if isBlocked { return .danger }
        if isQuestion { return .warn }
        if isPlanConfirm { return .info }
        if isUnackedDelivery { return .ok }
        if isRunning { return .info }
        return .neutral
    }

    var statusSymbol: String {
        if isArchived { return "archivebox" }
        if isBlocked { return "exclamationmark.triangle" }
        if isQuestion { return "questionmark.bubble" }
        if isPlanConfirm { return "list.clipboard" }
        if isUnackedDelivery { return "checkmark.seal" }
        if status == "done" { return "checkmark.circle" }
        if isRunning { return "bolt.circle" }
        if status == "paused" { return "pause.circle" }
        return "clock"
    }
}
