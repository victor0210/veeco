import SwiftUI
import UIKit

// MARK: - Style D × iOS Native Design Tokens

enum VeecoPalette {
    static let canvas = Color(.systemGroupedBackground)
    static let surface = Color(.secondarySystemGroupedBackground)
    static let elevated = Color(.tertiarySystemGroupedBackground)
    static let separator = Color(.separator).opacity(0.45)

    // Unified composer card tokens (clear light/dark separation from systemBackground)
    static let composerFill = Color(.secondarySystemBackground)
    static let composerChipFill = Color.primary.opacity(0.065)
    static let composerBorder = Color.primary.opacity(0.08)
    static let composerFocusedBorder = Color.primary.opacity(0.20)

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

// MARK: - Keyboard Dismissal Helpers

enum KeyboardHelper {
    @MainActor static func dismiss() {
        UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
    }
}

extension View {
    func dismissKeyboardOnTap() -> some View {
        self.simultaneousGesture(
            TapGesture().onEnded {
                KeyboardHelper.dismiss()
            }
        )
    }
}

// MARK: - Authenticated Image Cache, Thumbnails & Lightbox

@MainActor
final class RemoteImageCache {
    static let shared = RemoteImageCache()
    private let cache = NSCache<NSString, UIImage>()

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
}

struct AuthenticatedRemoteImage: View {
    let path: String
    var contentMode: ContentMode = .fill
    @Environment(WorkbenchStore.self) private var store
    @State private var uiImage: UIImage?
    @State private var failed = false

    var body: some View {
        Group {
            if let uiImage {
                Image(uiImage: uiImage)
                    .resizable()
                    .aspectRatio(contentMode: contentMode)
            } else if failed {
                ZStack {
                    Color.primary.opacity(0.05)
                    Image(systemName: "photo")
                        .font(.callout)
                        .foregroundStyle(.tertiary)
                }
            } else {
                ZStack {
                    Color.primary.opacity(0.04)
                    ProgressView()
                        .controlSize(.mini)
                }
            }
        }
        .task(id: path) {
            if let cached = RemoteImageCache.shared.image(for: path) {
                uiImage = cached
                failed = false
                return
            }
            failed = false
            do {
                let data = try await store.api.fetchAuthenticatedData(path: path)
                if let img = UIImage(data: data) {
                    RemoteImageCache.shared.set(img, for: path)
                    uiImage = img
                } else {
                    failed = true
                }
            } catch {
                failed = true
            }
        }
    }
}

struct ImageLightboxSheet: View {
    let title: String
    let path: String
    @Environment(\.dismiss) private var dismiss
    @State private var scale: CGFloat = 1.0

    var body: some View {
        NavigationStack {
            ZStack {
                Color.black.ignoresSafeArea()
                ScrollView([.horizontal, .vertical]) {
                    AuthenticatedRemoteImage(path: path, contentMode: .fit)
                        .scaleEffect(scale)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                        .gesture(
                            MagnificationGesture()
                                .onChanged { val in
                                    scale = min(max(1.0, val), 4.0)
                                }
                        )
                        .onTapGesture(count: 2) {
                            withAnimation(.snappy(duration: 0.2)) {
                                scale = scale > 1.2 ? 1.0 : 2.2
                            }
                        }
                }
            }
            .navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbarColorScheme(.dark, for: .navigationBar)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("关闭") { dismiss() }
                        .foregroundStyle(.white)
                }
            }
        }
    }
}

struct MessageAttachmentsView: View {
    let attachments: [UploadedAttachment]
    var alignRight: Bool = true
    @State private var previewAttachment: UploadedAttachment?

    private var imageAttachments: [UploadedAttachment] {
        attachments.filter(\.isImage)
    }

    private var fileAttachments: [UploadedAttachment] {
        attachments.filter { !$0.isImage }
    }

    var body: some View {
        VStack(alignment: alignRight ? .trailing : .leading, spacing: 6) {
            if !imageAttachments.isEmpty {
                if imageAttachments.count == 1, let only = imageAttachments.first {
                    Button {
                        Haptics.light()
                        previewAttachment = only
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
                                Haptics.light()
                                previewAttachment = att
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
        .sheet(item: $previewAttachment) { att in
            ImageLightboxSheet(title: att.filename, path: att.resolvedPath)
        }
    }
}

struct ComposerAttachmentsStrip: View {
    let attachments: [UploadedAttachment]
    let isUploading: Bool
    var horizontalPadding: CGFloat = 12
    let onRemove: (String) -> Void

    var body: some View {
        if !attachments.isEmpty || isUploading {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) {
                    ForEach(attachments) { att in
                        ZStack(alignment: .topTrailing) {
                            if att.isImage {
                                AuthenticatedRemoteImage(path: att.resolvedPath, contentMode: .fill)
                                    .frame(width: 50, height: 50)
                                    .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                                    .overlay(
                                        RoundedRectangle(cornerRadius: 10, style: .continuous)
                                            .strokeBorder(VeecoPalette.separator, lineWidth: 0.6)
                                    )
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

                    if isUploading {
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
        }
    }
}

// MARK: - Rich Native Markdown Renderer (Headings, Lists, Tables, Quotes, Code, Inline)

struct MarkdownContentView: View {
    let markdown: String

    private enum Block: Identifiable {
        case heading(id: Int, level: Int, text: String)
        case paragraph(id: Int, text: String)
        case bullet(id: Int, indent: Int, text: String)
        case numbered(id: Int, indent: Int, number: String, text: String)
        case quote(id: Int, text: String)
        case rule(id: Int)
        case code(id: Int, lang: String, code: String)
        case table(id: Int, headers: [String], rows: [[String]])

        var id: Int {
            switch self {
            case .heading(let id, _, _),
                 .paragraph(let id, _),
                 .bullet(let id, _, _),
                 .numbered(let id, _, _, _),
                 .quote(let id, _),
                 .rule(let id),
                 .code(let id, _, _),
                 .table(let id, _, _):
                return id
            }
        }
    }

    private var blocks: [Block] {
        Self.parseBlocks(markdown)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(blocks) { block in
                switch block {
                case .heading(_, let level, let text):
                    Text(inlineAttributed(text))
                        .font(headingFont(level))
                        .foregroundStyle(.primary)
                        .padding(.top, level <= 2 ? 6 : 3)
                        .textSelection(.enabled)

                case .paragraph(_, let text):
                    Text(inlineAttributed(text))
                        .font(.body)
                        .foregroundStyle(.primary)
                        .lineSpacing(4)
                        .textSelection(.enabled)

                case .bullet(_, let indent, let text):
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(indent > 0 ? "◦" : "•")
                            .font(.body.weight(.semibold))
                            .foregroundStyle(.secondary)
                            .frame(width: 10, alignment: .center)
                        Text(inlineAttributed(text))
                            .font(.body)
                            .foregroundStyle(.primary)
                            .lineSpacing(4)
                            .textSelection(.enabled)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .padding(.leading, CGFloat(min(indent, 3)) * 16)

                case .numbered(_, let indent, let number, let text):
                    HStack(alignment: .firstTextBaseline, spacing: 7) {
                        Text("\(number).")
                            .font(.subheadline.weight(.semibold).monospacedDigit())
                            .foregroundStyle(.secondary)
                            .frame(minWidth: 18, alignment: .trailing)
                        Text(inlineAttributed(text))
                            .font(.body)
                            .foregroundStyle(.primary)
                            .lineSpacing(4)
                            .textSelection(.enabled)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .padding(.leading, CGFloat(min(indent, 3)) * 16)

                case .quote(_, let text):
                    HStack(alignment: .top, spacing: 10) {
                        RoundedRectangle(cornerRadius: 2)
                            .fill(VeecoPalette.separator)
                            .frame(width: 3)
                        Text(inlineAttributed(text))
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                            .lineSpacing(4)
                            .textSelection(.enabled)
                    }
                    .padding(.vertical, 2)

                case .rule:
                    Divider()
                        .padding(.vertical, 4)

                case .code(_, let lang, let code):
                    codeBlockView(lang: lang, code: code)

                case .table(_, let headers, let rows):
                    tableView(headers: headers, rows: rows)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func headingFont(_ level: Int) -> Font {
        switch level {
        case 1: return .title3.weight(.bold)
        case 2: return .headline
        case 3: return .subheadline.weight(.semibold)
        default: return .footnote.weight(.semibold)
        }
    }

    private static func parseBlocks(_ raw: String) -> [Block] {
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
                result.append(.paragraph(id: idx, text: joined))
                idx += 1
            }
            paraBuf.removeAll()
        }

        func flushQuote() {
            let joined = quoteBuf.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
            if !joined.isEmpty {
                result.append(.quote(id: idx, text: joined))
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
                    result.append(.table(id: idx, headers: headers, rows: tableRows))
                    idx += 1
                }
                continue
            }

            // Headings (# to ####)
            if let (level, content) = parseHeading(trimmed) {
                flushPara()
                flushQuote()
                result.append(.heading(id: idx, level: level, text: content))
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
                result.append(.bullet(id: idx, indent: indent, text: content))
                idx += 1
                i += 1
                continue
            }

            // Ordered list item (1. / 2. ...)
            if let (indent, number, content) = parseNumbered(line) {
                flushPara()
                result.append(.numbered(id: idx, indent: indent, number: number, text: content))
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

    private func sanitizeInlineMarkdown(_ raw: String) -> String {
        // Convert local Mac file:// links like [server.py](file:///Users/...) to clean inline code `server.py`
        let pattern = #"\[([^\]]+)\]\(file://[^\)]+\)"#
        if let regex = try? NSRegularExpression(pattern: pattern) {
            let range = NSRange(raw.startIndex..., in: raw)
            return regex.stringByReplacingMatches(in: raw, range: range, withTemplate: "`$1`")
        }
        return raw
    }

    private func inlineAttributed(_ raw: String) -> AttributedString {
        let cleaned = sanitizeInlineMarkdown(raw)
        if let attr = try? AttributedString(
            markdown: cleaned,
            options: AttributedString.MarkdownParsingOptions(
                interpretedSyntax: .inlineOnlyPreservingWhitespace
            )
        ) {
            return attr
        }
        return AttributedString(cleaned)
    }

    private func tableView(headers: [String], rows: [[String]]) -> some View {
        ScrollView(.horizontal, showsIndicators: false) {
            VStack(alignment: .leading, spacing: 0) {
                HStack(alignment: .top, spacing: 0) {
                    ForEach(Array(headers.enumerated()), id: \.offset) { idx, h in
                        Text(inlineAttributed(h))
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(.primary)
                            .frame(width: idx == headers.count - 1 ? 200 : 120, alignment: .leading)
                            .padding(.horizontal, 10)
                            .padding(.vertical, 8)
                    }
                }
                .background(Color.primary.opacity(0.05))

                ForEach(Array(rows.enumerated()), id: \.offset) { rIdx, row in
                    Divider()
                    HStack(alignment: .top, spacing: 0) {
                        ForEach(0..<headers.count, id: \.self) { cIdx in
                            let val = cIdx < row.count ? row[cIdx] : ""
                            Text(inlineAttributed(val))
                                .font(.caption)
                                .foregroundStyle(.primary)
                                .frame(width: cIdx == headers.count - 1 ? 200 : 120, alignment: .leading)
                                .padding(.horizontal, 10)
                                .padding(.vertical, 8)
                        }
                    }
                    .background(rIdx % 2 == 1 ? Color.primary.opacity(0.02) : Color.clear)
                }
            }
        }
        .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .strokeBorder(VeecoPalette.separator, lineWidth: 0.75)
        )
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
