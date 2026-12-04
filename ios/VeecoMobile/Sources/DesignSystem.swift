import SwiftUI
import UIKit

// MARK: - Style D × iOS Native Design Tokens

enum VeecoPalette {
    static let canvas = Color(.systemGroupedBackground)
    static let surface = Color(.secondarySystemGroupedBackground)
    static let elevated = Color(.tertiarySystemGroupedBackground)
    static let separator = Color(.separator).opacity(0.45)

    // Restrained semantic accents (dots, compact pills, decision callouts only)
    static let ok = Color(red: 0.08, green: 0.64, blue: 0.42)
    static let info = Color(red: 0.16, green: 0.46, blue: 0.88)
    static let warn = Color(red: 0.85, green: 0.49, blue: 0.06)
    static let danger = Color(red: 0.84, green: 0.24, blue: 0.24)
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

struct StatusPill: View {
    let text: String
    let tone: SemanticTone
    var showDot: Bool = false

    var body: some View {
        HStack(spacing: 5) {
            if showDot {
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
    var borderColor: Color = VeecoPalette.separator
    @ViewBuilder var content: () -> Content

    var body: some View {
        content()
            .padding(14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 16, style: .continuous)
                    .strokeBorder(borderColor, lineWidth: 0.75)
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
            }
            .foregroundStyle(Color(.systemBackground))
            .padding(.horizontal, 14)
            .frame(height: 36)
            .background(Color.primary, in: Capsule())
        }
        .buttonStyle(.plain)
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
            }
            .foregroundStyle(.primary)
            .padding(.horizontal, 13)
            .frame(height: 36)
            .background(Color.primary.opacity(0.07), in: Capsule())
        }
        .buttonStyle(.plain)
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

// MARK: - Clean Markdown Text Renderer (Native AttributedString + Fenced Code Blocks)

struct MarkdownContentView: View {
    let markdown: String

    private enum Segment: Identifiable {
        case prose(id: Int, text: String)
        case code(id: Int, lang: String, code: String)

        var id: Int {
            switch self {
            case .prose(let id, _), .code(let id, _, _): return id
            }
        }
    }

    private var segments: [Segment] {
        var result: [Segment] = []
        let lines = markdown.components(separatedBy: .newlines)
        var proseBuf: [String] = []
        var codeBuf: [String] = []
        var codeLang = ""
        var inCode = false
        var idx = 0

        func flushProse() {
            let joined = proseBuf.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
            if !joined.isEmpty {
                result.append(.prose(id: idx, text: joined))
                idx += 1
            }
            proseBuf.removeAll()
        }

        for line in lines {
            if line.trimmingCharacters(in: .whitespaces).hasPrefix("```") {
                if inCode {
                    result.append(.code(id: idx, lang: codeLang, code: codeBuf.joined(separator: "\n")))
                    idx += 1
                    codeBuf.removeAll()
                    codeLang = ""
                    inCode = false
                } else {
                    flushProse()
                    inCode = true
                    codeLang = String(line.trimmingCharacters(in: .whitespaces).dropFirst(3)).trimmingCharacters(in: .whitespaces)
                }
            } else if inCode {
                codeBuf.append(line)
            } else {
                proseBuf.append(line)
            }
        }
        if inCode && !codeBuf.isEmpty {
            result.append(.code(id: idx, lang: codeLang, code: codeBuf.joined(separator: "\n")))
        } else {
            flushProse()
        }
        return result
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            ForEach(segments) { seg in
                switch seg {
                case .prose(_, let text):
                    proseView(text)
                case .code(_, let lang, let code):
                    codeBlockView(lang: lang, code: code)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder
    private func proseView(_ text: String) -> some View {
        let blocks = text.components(separatedBy: "\n\n").filter { !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
        VStack(alignment: .leading, spacing: 8) {
            ForEach(Array(blocks.enumerated()), id: \.offset) { _, block in
                let trimmed = block.trimmingCharacters(in: .whitespacesAndNewlines)
                if trimmed.hasPrefix("### ") {
                    Text(inlineAttributed(String(trimmed.dropFirst(4))))
                        .font(.subheadline.weight(.semibold))
                        .padding(.top, 4)
                } else if trimmed.hasPrefix("## ") {
                    Text(inlineAttributed(String(trimmed.dropFirst(3))))
                        .font(.headline)
                        .padding(.top, 6)
                } else if trimmed.hasPrefix("# ") {
                    Text(inlineAttributed(String(trimmed.dropFirst(2))))
                        .font(.title3.weight(.bold))
                        .padding(.top, 6)
                } else {
                    Text(inlineAttributed(trimmed))
                        .font(.body)
                        .lineSpacing(4)
                        .textSelection(.enabled)
                }
            }
        }
    }

    private func inlineAttributed(_ raw: String) -> AttributedString {
        if let attr = try? AttributedString(
            markdown: raw,
            options: AttributedString.MarkdownParsingOptions(
                interpretedSyntax: .inlineOnlyPreservingWhitespace
            )
        ) {
            return attr
        }
        return AttributedString(raw)
    }

    private func codeBlockView(lang: String, code: String) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text(lang.isEmpty ? "代码" : lang)
                    .font(.caption2.weight(.medium).monospaced())
                    .foregroundStyle(.secondary)
                Spacer()
                Button {
                    UIPasteboard.general.string = code
                    Haptics.light()
                } label: {
                    Label("复制", systemImage: "doc.on.doc")
                        .font(.caption2.weight(.medium))
                        .foregroundStyle(.secondary)
                }
                .buttonStyle(.plain)
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 7)
            .background(Color.primary.opacity(0.05))

            ScrollView(.horizontal, showsIndicators: false) {
                Text(code)
                    .font(.system(.caption, design: .monospaced))
                    .textSelection(.enabled)
                    .padding(12)
            }
        }
        .background(Color(.tertiarySystemBackground), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .strokeBorder(VeecoPalette.separator, lineWidth: 0.75)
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
        if isRunning { return "进行中" }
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
        if isRunning { return "arrow.trianglehead.2.clockwise" }
        if status == "paused" { return "pause.circle" }
        return "clock"
    }
}
