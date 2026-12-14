import PhotosUI
import SwiftUI
import UIKit
import UniformTypeIdentifiers

enum ChatRoute: Hashable {
    case task(String)
    case thread(String)
}

// MARK: - Grok × Veeco Restrained Monochrome Palette

private enum GrokBotStyle {
    static let canvas = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor(red: 13.0 / 255.0, green: 13.0 / 255.0, blue: 15.0 / 255.0, alpha: 1.0) // #0D0D0F
            : UIColor.white // #FFFFFF
    })

    static let assistantCardFill = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor(red: 26.0 / 255.0, green: 26.0 / 255.0, blue: 31.0 / 255.0, alpha: 1.0) // #1A1A1F
            : UIColor(red: 244.0 / 255.0, green: 244.0 / 255.0, blue: 246.0 / 255.0, alpha: 1.0) // #F4F4F6
    })

    static let assistantCardStroke = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor.white.withAlphaComponent(0.06)
            : UIColor.black.withAlphaComponent(0.035)
    })

    static let userBubbleFill = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor(red: 236.0 / 255.0, green: 236.0 / 255.0, blue: 240.0 / 255.0, alpha: 1.0) // #ECECF0
            : UIColor(red: 20.0 / 255.0, green: 21.0 / 255.0, blue: 25.0 / 255.0, alpha: 1.0) // #141519
    })

    static let userBubbleText = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor(red: 17.0 / 255.0, green: 18.0 / 255.0, blue: 21.0 / 255.0, alpha: 1.0) // #111215
            : UIColor.white
    })

    static let primaryPillFill = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor(red: 244.0 / 255.0, green: 244.0 / 255.0, blue: 246.0 / 255.0, alpha: 1.0) // #F4F4F6
            : UIColor(red: 17.0 / 255.0, green: 18.0 / 255.0, blue: 21.0 / 255.0, alpha: 1.0) // #111215
    })

    static let primaryPillInk = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor(red: 17.0 / 255.0, green: 18.0 / 255.0, blue: 21.0 / 255.0, alpha: 1.0) // #111215
            : UIColor.white
    })

    static let composerPillFill = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor(red: 26.0 / 255.0, green: 26.0 / 255.0, blue: 31.0 / 255.0, alpha: 1.0) // #1A1A1F
            : UIColor.white
    })

    static let composerPillStroke = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor.white.withAlphaComponent(0.11)
            : UIColor.black.withAlphaComponent(0.09)
    })

    static let composerPillFocusedStroke = Color(uiColor: UIColor { trait in
        trait.userInterfaceStyle == .dark
            ? UIColor.white.withAlphaComponent(0.24)
            : UIColor.black.withAlphaComponent(0.20)
    })

    static func subtleAccent(for rawColor: String) -> Color {
        let key = rawColor.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if key.hasPrefix("#") {
            let hex = String(key.dropFirst())
            if hex.count == 6, let val = UInt64(hex, radix: 16) {
                let r = Double((val >> 16) & 0xFF) / 255.0
                let g = Double((val >> 8) & 0xFF) / 255.0
                let b = Double(val & 0xFF) / 255.0
                return Color(red: r, green: g, blue: b)
            }
        }
        switch key {
        case "blue", "sky", "indigo":
            return Color(red: 0.24, green: 0.48, blue: 0.82)
        case "emerald", "green", "mint", "sage":
            return Color(red: 0.16, green: 0.58, blue: 0.43)
        case "amber", "gold", "orange", "sand":
            return Color(red: 0.78, green: 0.50, blue: 0.14)
        case "violet", "purple", "plum":
            return Color(red: 0.46, green: 0.38, blue: 0.74)
        case "rose", "pink", "coral":
            return Color(red: 0.76, green: 0.34, blue: 0.42)
        case "teal", "cyan":
            return Color(red: 0.16, green: 0.56, blue: 0.60)
        default:
            return Color.primary
        }
    }
}

// MARK: - Bot Avatar Catalog & PC-Parity Mascot View

enum BotAvatarCatalog {
    struct CloseupSpec: Identifiable, Hashable, Sendable {
        let id: String
        let label: String
        let assetName: String
        let defaultColor: String
        let anchor: UnitPoint
        let offsetX: CGFloat
        let offsetY: CGFloat
        let scale: CGFloat
    }

    struct SwatchOption: Identifiable, Hashable, Sendable {
        let id: String
        let hex: String
        let label: String
    }

    static let defaultColorHex = "#88a9d5"

    static let closeupShapes: [CloseupSpec] = [
        CloseupSpec(id: "closeup-rabbit", label: "立耳兔", assetName: "bot_avatar_closeup_rabbit", defaultColor: "berry", anchor: UnitPoint(x: 0.50, y: 1.0), offsetX: 0, offsetY: 0.03, scale: 1.13),
        CloseupSpec(id: "closeup-calico", label: "三花猫", assetName: "bot_avatar_closeup_calico", defaultColor: "mist", anchor: UnitPoint(x: 0.54, y: 1.0), offsetX: 0, offsetY: 0, scale: 1.27),
        CloseupSpec(id: "closeup-otter", label: "小水獭", assetName: "bot_avatar_closeup_otter", defaultColor: "#8eb36e", anchor: UnitPoint(x: 0.50, y: 1.0), offsetX: 0, offsetY: 0, scale: 1.24),
        CloseupSpec(id: "closeup-penguin", label: "围巾企鹅", assetName: "bot_avatar_closeup_penguin", defaultColor: "coral", anchor: UnitPoint(x: 0.50, y: 1.0), offsetX: 0, offsetY: 0, scale: 1.22),
        CloseupSpec(id: "closeup-whale", label: "小鲸鱼", assetName: "bot_avatar_closeup_whale", defaultColor: "#58a0a8", anchor: .center, offsetX: 0, offsetY: -0.09, scale: 1.12),
        CloseupSpec(id: "closeup-octopus", label: "小章鱼", assetName: "bot_avatar_closeup_octopus", defaultColor: "#8f66ff", anchor: UnitPoint(x: 0.50, y: 1.0), offsetX: 0, offsetY: 0, scale: 1.16),
        CloseupSpec(id: "closeup-peach", label: "小蜜桃", assetName: "bot_avatar_closeup_peach", defaultColor: "mint", anchor: .center, offsetX: 0, offsetY: -0.01, scale: 1.07),
        CloseupSpec(id: "closeup-fan", label: "小风扇", assetName: "bot_avatar_closeup_fan", defaultColor: "#d99562", anchor: UnitPoint(x: 0.50, y: 1.0), offsetX: 0, offsetY: 0.02, scale: 1.24),
        CloseupSpec(id: "closeup-teapot", label: "搪瓷茶壶", assetName: "bot_avatar_closeup_teapot", defaultColor: "#bca3ff", anchor: .center, offsetX: 0.02, offsetY: -0.07, scale: 1.12),
        CloseupSpec(id: "closeup-envelope", label: "小信封", assetName: "bot_avatar_closeup_envelope", defaultColor: "#6ce8be", anchor: .center, offsetX: 0, offsetY: -0.04, scale: 1.15),
        CloseupSpec(id: "closeup-bulb", label: "小灯泡", assetName: "bot_avatar_closeup_bulb", defaultColor: "#3390ff", anchor: .center, offsetX: 0, offsetY: -0.02, scale: 1.15),
        CloseupSpec(id: "closeup-cloud", label: "小云朵", assetName: "bot_avatar_closeup_cloud", defaultColor: "#82beff", anchor: .center, offsetX: 0, offsetY: -0.06, scale: 1.19),
        CloseupSpec(id: "closeup-redpanda", label: "小熊猫", assetName: "bot_avatar_closeup_redpanda", defaultColor: "mist", anchor: UnitPoint(x: 0.50, y: 1.0), offsetX: 0, offsetY: 0, scale: 1.21),
        CloseupSpec(id: "closeup-chick", label: "卷毛鸡", assetName: "bot_avatar_closeup_chick", defaultColor: "coral", anchor: UnitPoint(x: 0.50, y: 1.0), offsetX: 0, offsetY: 0, scale: 1.10),
        CloseupSpec(id: "closeup-radio", label: "小电台", assetName: "bot_avatar_closeup_radio", defaultColor: "mint", anchor: .center, offsetX: 0, offsetY: -0.03, scale: 1.10),
        CloseupSpec(id: "closeup-puffer", label: "河豚", assetName: "bot_avatar_closeup_puffer", defaultColor: "berry", anchor: .center, offsetX: 0, offsetY: -0.04, scale: 1.09),
        CloseupSpec(id: "closeup-mushroom", label: "圆帽菇", assetName: "bot_avatar_closeup_mushroom", defaultColor: "rose", anchor: UnitPoint(x: 0.50, y: 1.0), offsetX: 0, offsetY: 0, scale: 1.13),
        CloseupSpec(id: "closeup-elephant", label: "小象", assetName: "bot_avatar_closeup_elephant", defaultColor: "#ffb974", anchor: UnitPoint(x: 0.44, y: 1.0), offsetX: 0.02, offsetY: 0, scale: 1.19),
        CloseupSpec(id: "closeup-sprout", label: "卷心芽", assetName: "bot_avatar_closeup_sprout", defaultColor: "#58a0a8", anchor: UnitPoint(x: 0.50, y: 1.0), offsetX: 0, offsetY: 0, scale: 1.11),
        CloseupSpec(id: "closeup-moon", label: "弯月", assetName: "bot_avatar_closeup_moon", defaultColor: "#8f66ff", anchor: .center, offsetX: 0, offsetY: -0.02, scale: 1.13),
    ]

    static let swatchOptions: [SwatchOption] = [
        // Row 1: 明快亮色
        SwatchOption(id: "#ff5263", hex: "#ff5263", label: "草莓红"),
        SwatchOption(id: "#ff8533", hex: "#ff8533", label: "活力橘"),
        SwatchOption(id: "#ffc814", hex: "#ffc814", label: "明阳黄"),
        SwatchOption(id: "#72d636", hex: "#72d636", label: "青柠绿"),
        SwatchOption(id: "#18c98a", hex: "#18c98a", label: "翡翠绿"),
        SwatchOption(id: "#14c6e0", hex: "#14c6e0", label: "晴空青"),
        SwatchOption(id: "#3390ff", hex: "#3390ff", label: "蔚海蓝"),
        SwatchOption(id: "#8f66ff", hex: "#8f66ff", label: "电光紫"),
        SwatchOption(id: "#ff5ca8", hex: "#ff5ca8", label: "糖果粉"),
        // Row 2: 清透粉彩
        SwatchOption(id: "#ff9aa2", hex: "#ff9aa2", label: "蜜桃粉"),
        SwatchOption(id: "#ffb974", hex: "#ffb974", label: "奶油杏"),
        SwatchOption(id: "#ffe169", hex: "#ffe169", label: "鹅蛋黄"),
        SwatchOption(id: "#a3e87c", hex: "#a3e87c", label: "嫩芽绿"),
        SwatchOption(id: "#6ce8be", hex: "#6ce8be", label: "冰薄荷"),
        SwatchOption(id: "#70dcf5", hex: "#70dcf5", label: "浅浪青"),
        SwatchOption(id: "#82beff", hex: "#82beff", label: "晴云蓝"),
        SwatchOption(id: "#bca3ff", hex: "#bca3ff", label: "香芋紫"),
        SwatchOption(id: "#ff9ed2", hex: "#ff9ed2", label: "樱花粉"),
        // Row 3: 柔和莫兰迪（兼容经典 Token）
        SwatchOption(id: "coral", hex: "#e98b78", label: "珊瑚橙"),
        SwatchOption(id: "#d99562", hex: "#d99562", label: "焦糖橘"),
        SwatchOption(id: "honey", hex: "#dcb16e", label: "蜂蜜黄"),
        SwatchOption(id: "#8eb36e", hex: "#8eb36e", label: "苔藓绿"),
        SwatchOption(id: "mint", hex: "#76bc9d", label: "薄荷绿"),
        SwatchOption(id: "#58a0a8", hex: "#58a0a8", label: "湖水青"),
        SwatchOption(id: "mist", hex: "#88a9d5", label: "雾蓝"),
        SwatchOption(id: "berry", hex: "#a783c8", label: "莓紫"),
        SwatchOption(id: "rose", hex: "#d68ea7", label: "玫瑰粉"),
    ]

    private static let closeupByID: [String: CloseupSpec] = Dictionary(
        uniqueKeysWithValues: closeupShapes.map { ($0.id, $0) }
    )

    private static let swatchHexByID: [String: String] = Dictionary(
        uniqueKeysWithValues: swatchOptions.map { ($0.id.lowercased(), $0.hex) }
    )

    private static let legacyColorMap: [String: String] = [
        "ink": "#18181b", "slate": "#18181b", "mono": "#18181b", "neutral": "#18181b",
        "brown": "#8b5e3c", "red": "#ef2b42", "orange": "#f9571f",
        "amber": "#f58e0b", "gold": "#f58e0b", "sand": "#dcb16e",
        "yellow": "#fcd307", "green": "#10b969", "emerald": "#10b969", "sage": "#8eb36e",
        "teal": "#0fa996", "cyan": "#14c6e0", "blue": "#1e82ff", "sky": "#82beff", "indigo": "#8f66ff",
        "purple": "#8b5cf6", "violet": "#8b5cf6", "plum": "#a783c8",
        "pink": "#f42487", "gray": "#9a9aa3",
    ]

    static func normalizedShape(_ rawShape: String) -> String {
        let key = rawShape.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if key.isEmpty || key == "mochi" {
            return "closeup-rabbit"
        }
        return key
    }

    static func closeup(for shape: String) -> CloseupSpec? {
        closeupByID[normalizedShape(shape)]
    }

    static func nextDefaultCloseup(existingMembers: [BotGroupMember]) -> CloseupSpec {
        let used = Set(existingMembers.map { normalizedShape($0.shape) })
        if let unused = closeupShapes.first(where: { !used.contains($0.id) }) {
            return unused
        }
        return closeupShapes[existingMembers.count % closeupShapes.count]
    }

    static func normalizeHex(_ value: String) -> String? {
        let s = value.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard s.hasPrefix("#") else { return nil }
        let body = String(s.dropFirst())
        guard body.allSatisfy(\.isHexDigit) else { return nil }
        if body.count == 6 {
            return "#\(body)"
        }
        if body.count == 3 {
            let expanded = body.map { "\($0)\($0)" }.joined()
            return "#\(expanded)"
        }
        return nil
    }

    static func colorFromHex(_ hex: String) -> Color {
        let clean = normalizeHex(hex) ?? defaultColorHex
        let body = String(clean.dropFirst())
        guard let val = UInt64(body, radix: 16) else {
            return Color(red: 0x88 / 255.0, green: 0xa9 / 255.0, blue: 0xd5 / 255.0)
        }
        return Color(
            red: Double((val >> 16) & 0xFF) / 255.0,
            green: Double((val >> 8) & 0xFF) / 255.0,
            blue: Double(val & 0xFF) / 255.0
        )
    }

    static func avatarHex(for colorToken: String) -> String {
        let key = colorToken.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if let hex = normalizeHex(key) {
            return hex
        }
        if let swatch = swatchHexByID[key] {
            return swatch
        }
        if let legacy = legacyColorMap[key] {
            return legacy
        }
        return defaultColorHex
    }

    static func resolveColorHex(shape: String, colorToken: String, isMaster: Bool) -> String {
        let cleanColor = colorToken.trimmingCharacters(in: .whitespacesAndNewlines)
        if !cleanColor.isEmpty {
            return avatarHex(for: cleanColor)
        }
        if let spec = closeup(for: shape) {
            return avatarHex(for: spec.defaultColor)
        }
        return avatarHex(for: isMaster ? "berry" : defaultColorHex)
    }

    static func resolveColor(shape: String, colorToken: String, isMaster: Bool) -> Color {
        colorFromHex(resolveColorHex(shape: shape, colorToken: colorToken, isMaster: isMaster))
    }
}

struct BotMascotAvatarView: View {
    let member: BotGroupMember
    var size: CGFloat = 46

    @Environment(\.colorScheme) private var colorScheme

    private var normalizedShape: String {
        BotAvatarCatalog.normalizedShape(member.shape)
    }

    private var resolvedColor: Color {
        BotAvatarCatalog.resolveColor(
            shape: normalizedShape,
            colorToken: member.color,
            isMaster: member.isMaster
        )
    }

    var body: some View {
        let tileShape = RoundedRectangle(cornerRadius: max(8, round(size * 0.27)), style: .continuous)

        ZStack {
            if let closeup = BotAvatarCatalog.closeup(for: normalizedShape) {
                tileShape
                    .fill(resolvedColor)

                Image(closeup.assetName)
                    .renderingMode(.original)
                    .resizable()
                    .interpolation(.high)
                    .scaledToFill()
                    .scaleEffect(closeup.scale, anchor: closeup.anchor)
                    .offset(x: size * closeup.offsetX, y: size * closeup.offsetY)
                    .frame(width: size, height: size)
                    .clipShape(tileShape)

                tileShape
                    .strokeBorder(
                        colorScheme == .dark
                            ? Color.white.opacity(0.16)
                            : Color.black.opacity(0.085),
                        lineWidth: size >= 40 ? 1.25 : 0.9
                    )
            } else {
                tileShape
                    .fill(
                        colorScheme == .dark
                            ? Color(red: 0.13, green: 0.13, blue: 0.155)
                            : Color(red: 0.965, green: 0.965, blue: 0.975)
                    )
                tileShape
                    .fill(resolvedColor.opacity(colorScheme == .dark ? 0.18 : 0.12))
                tileShape
                    .strokeBorder(
                        resolvedColor.opacity(colorScheme == .dark ? 0.36 : 0.26),
                        lineWidth: 0.9
                    )
                LegacyBotVectorMascotFace(
                    shapeKey: normalizedShape,
                    fillColor: resolvedColor,
                    size: round(size * 0.64)
                )
            }
        }
        .frame(width: size, height: size)
        .shadow(
            color: Color.black.opacity(colorScheme == .dark ? 0.34 : 0.08),
            radius: size >= 40 ? 7 : 4,
            x: 0,
            y: 2
        )
        .accessibilityHidden(true)
    }
}

private struct LegacyBotVectorMascotFace: View {
    let shapeKey: String
    let fillColor: Color
    let size: CGFloat

    var body: some View {
        ZStack {
            switch shapeKey {
            case "diamond", "gem":
                RoundedRectangle(cornerRadius: size * 0.22, style: .continuous)
                    .fill(fillColor)
                    .frame(width: size * 0.76, height: size * 0.76)
                    .rotationEffect(.degrees(45))
            case "cube", "square", "box", "cushion":
                RoundedRectangle(cornerRadius: size * 0.28, style: .continuous)
                    .fill(fillColor)
                    .frame(width: size * 0.84, height: size * 0.80)
            case "sprout", "leaf":
                ZStack {
                    Capsule()
                        .fill(Color(red: 0.20, green: 0.76, blue: 0.56))
                        .frame(width: size * 0.34, height: size * 0.18)
                        .rotationEffect(.degrees(-24))
                        .offset(y: -size * 0.44)
                    Circle()
                        .fill(fillColor)
                        .frame(width: size * 0.84, height: size * 0.80)
                }
            case "cat", "fox", "ears", "flat-rabbit":
                ZStack {
                    HStack(spacing: size * 0.24) {
                        RoundedRectangle(cornerRadius: 2, style: .continuous)
                            .fill(fillColor)
                            .frame(width: size * 0.24, height: size * 0.24)
                            .rotationEffect(.degrees(45))
                        RoundedRectangle(cornerRadius: 2, style: .continuous)
                            .fill(fillColor)
                            .frame(width: size * 0.24, height: size * 0.24)
                            .rotationEffect(.degrees(45))
                    }
                    .offset(y: -size * 0.26)
                    Ellipse()
                        .fill(fillColor)
                        .frame(width: size * 0.88, height: size * 0.76)
                }
            case "heart":
                Image(systemName: "heart.fill")
                    .font(.system(size: size * 0.86))
                    .foregroundStyle(fillColor)
            case "star", "spark", "star4", "splash":
                Image(systemName: "sparkle")
                    .font(.system(size: size * 0.92, weight: .bold))
                    .foregroundStyle(fillColor)
            case "cloud", "puff", "clover":
                Image(systemName: "cloud.fill")
                    .font(.system(size: size * 0.84))
                    .foregroundStyle(fillColor)
            case "circle", "orb":
                Circle()
                    .fill(fillColor)
                    .frame(width: size * 0.86, height: size * 0.86)
            default:
                Capsule()
                    .fill(fillColor)
                    .frame(width: size * 0.88, height: size * 0.78)
            }

            HStack(spacing: size * 0.19) {
                Capsule()
                    .fill(Color(red: 0.08, green: 0.09, blue: 0.12))
                    .frame(width: max(2.2, size * 0.10), height: max(4.2, size * 0.20))
                Capsule()
                    .fill(Color(red: 0.08, green: 0.09, blue: 0.12))
                    .frame(width: max(2.2, size * 0.10), height: max(4.2, size * 0.20))
            }
            .offset(y: size * 0.02)
        }
        .frame(width: size, height: size)
    }
}

// MARK: - Tab 2 Root: Full-Screen Immersive Grok-Style Bot View

struct ChatTabView: View {
    var onBackToBoard: () -> Void = {}

    @Environment(WorkbenchStore.self) private var store
    @State private var chatPath: [ChatRoute] = []
    @GestureState private var horizontalDrag: Bool?
    @State private var draftText: String = ""
    @State private var agentOverride: String = ""
    @State private var modelOverride: String = ""
    @State private var effortOverride: String = ""

    @State private var showBotSwitcher = false
    @State private var showHistorySheet = false
    @State private var showPlusSheet = false
    @State private var showCreateBotSheet = false

    @State private var selectedPhotos: [PhotosPickerItem] = []
    @State private var pendingAttachments: [UploadedAttachment] = []
    @State private var uploadingItems: [UploadingPhotoItem] = []
    @State private var isUploadingAttachments = false
    @State private var showFileImporter = false
    @State private var showCameraPicker = false
    @State private var visibleMessageLimit: Int = 24
    @FocusState private var isComposerFocused: Bool

    private let quickPulseChips: [String] = [
        "专项进展与今日待办",
        "各项目盘点",
        "看看我的定时任务",
    ]

    private var activeBot: BotGroupMember {
        store.activeBot
    }

    private var botUploadLine: String {
        store.botChatLine.isEmpty ? "personal" : store.botChatLine
    }

    private var hasExecutionOverride: Bool {
        !agentOverride.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            || !modelOverride.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            || !effortOverride.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    private var canSend: Bool {
        !draftText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !pendingAttachments.isEmpty
    }

    var body: some View {
        NavigationStack(path: $chatPath) {
            grokBotRootCanvas
                .toolbar(.hidden, for: .navigationBar)
                .toolbar(.hidden, for: .tabBar)
                .navigationDestination(for: ChatRoute.self) { route in
                    switch route {
                    case .task(let tid):
                        TaskDetailView(
                            taskID: tid,
                            embeddedInChat: true,
                            onOpenSessionSwitcher: { showBotSwitcher = true }
                        )
                        .id("task-\(tid)")
                    case .thread(let tid):
                        HistoricalThreadDetailView(
                            threadID: tid,
                            onOpenTask: { chatPath.append(.task($0)) },
                            onOpenSwitcher: { showBotSwitcher = true }
                        )
                        .id("thread-\(tid)")
                    }
                }
        }
        .sheet(isPresented: $showBotSwitcher) {
            MultiBotSwitcherSheet(
                onSelectBot: { memberID in
                    showBotSwitcher = false
                    visibleMessageLimit = 24
                    store.selectBotMember(memberID)
                },
                onCreateNewBot: {
                    showBotSwitcher = false
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.22) {
                        showCreateBotSheet = true
                    }
                },
                onSelectRoute: { route in
                    showBotSwitcher = false
                    chatPath = [route]
                }
            )
            .presentationDetents([.fraction(0.78), .large])
            .presentationDragIndicator(.visible)
        }
        .sheet(isPresented: $showCreateBotSheet) {
            CreateSpecialistBotSheet()
                .presentationDetents([.medium, .large])
                .presentationDragIndicator(.visible)
        }
        .sheet(isPresented: $showHistorySheet) {
            BotHistorySessionsSheet { route in
                showHistorySheet = false
                chatPath = [route]
            }
            .presentationDetents([.fraction(0.72), .large])
            .presentationDragIndicator(.visible)
        }
        .sheet(isPresented: $showPlusSheet) {
            BotAttachmentAndEngineSheet(
                bot: activeBot,
                effectiveLineID: store.botChatLine,
                remainingAttachmentSlots: max(0, TextClean.maxAttachments - pendingAttachments.count - uploadingItems.count),
                selectedPhotos: $selectedPhotos,
                agentOverride: $agentOverride,
                modelOverride: $modelOverride,
                effortOverride: $effortOverride,
                onPickCamera: {
                    showPlusSheet = false
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) {
                        if UIImagePickerController.isSourceTypeAvailable(.camera) {
                            showCameraPicker = true
                        } else {
                            store.showToast("当前设备不支持相机拍摄，请选择照片或文件", isError: true)
                        }
                    }
                },
                onPickFile: {
                    showPlusSheet = false
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) {
                        showFileImporter = true
                    }
                }
            )
            .presentationDetents([.medium, .large])
            .presentationDragIndicator(.visible)
        }
        .fullScreenCover(isPresented: $showCameraPicker) {
            CameraPhotoCaptureSheet { jpegData in
                Task {
                    await uploadCameraJPEG(jpegData)
                }
            }
            .ignoresSafeArea()
        }
        .fileImporter(
            isPresented: $showFileImporter,
            allowedContentTypes: [.item],
            allowsMultipleSelection: true
        ) { result in
            switch result {
            case .success(let urls):
                guard !urls.isEmpty else { return }
                Task {
                    await uploadImportedFiles(urls)
                }
            case .failure(let error):
                store.showToast(error.localizedDescription, isError: true)
            }
        }
        .onChange(of: selectedPhotos) { _, items in
            guard !items.isEmpty else { return }
            showPlusSheet = false
            Task {
                await uploadPickedPhotos(items)
                selectedPhotos = []
            }
        }
        .onChange(of: store.activeChatTaskID) { _, newTaskID in
            if let tid = newTaskID, !tid.isEmpty {
                if chatPath.last != .task(tid) {
                    chatPath = [.task(tid)]
                }
            }
        }
        .onChange(of: chatPath) { _, newPath in
            if newPath.isEmpty {
                store.activeChatTaskID = nil
            }
        }
        .task(id: store.activeBotID) {
            visibleMessageLimit = 24
            if store.connection.isConnectedAndPaired {
                await store.loadActiveBotThread()
            }
        }
        .task {
            if store.connection.isConnectedAndPaired && store.botThreads[store.activeBot.id] == nil {
                await store.loadActiveBotThread()
            }
            #if targetEnvironment(simulator)
            let args = ProcessInfo.processInfo.arguments
            if let idx = args.firstIndex(of: "--veeco-sim-draft"), idx + 1 < args.count {
                draftText = args[idx + 1]
            }
            if args.contains("--veeco-sim-newchat") {
                chatPath = []
            } else if let idx = args.firstIndex(of: "--veeco-sim-task"), idx + 1 < args.count {
                let tid = args[idx + 1]
                if !tid.isEmpty {
                    try? await Task.sleep(nanoseconds: 220_000_000)
                    chatPath = [.task(tid)]
                }
            }
            if args.contains("--veeco-sim-switcher") {
                try? await Task.sleep(nanoseconds: 380_000_000)
                showBotSwitcher = true
            }
            if args.contains("--veeco-sim-focus") {
                try? await Task.sleep(nanoseconds: 420_000_000)
                isComposerFocused = true
            }
            #endif
        }
    }

    // MARK: - Full-Screen Grok Bot Root Canvas

    private func navigateBack() {
        Haptics.light()
        isComposerFocused = false
        KeyboardHelper.dismiss()
        if chatPath.isEmpty { onBackToBoard() } else { chatPath.removeLast() }
    }

    private var grokBotRootCanvas: some View {
        ZStack(alignment: .top) {
            GrokBotStyle.canvas
                .ignoresSafeArea()

            VStack(spacing: 0) {
                Group {
                    if let thread = store.activeBotThread, !thread.messages.isEmpty {
                        botCardStream(thread)
                    } else if store.isLoadingBotThread {
                        Spacer()
                        ProgressView("连接 \(activeBot.shortDisplayName)…")
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                        Spacer()
                    } else {
                        botWelcomeCanvas
                    }
                }
                .contentShape(Rectangle())
                .simultaneousGesture(
                    DragGesture(minimumDistance: 14, coordinateSpace: .global)
                        .updating($horizontalDrag) { value, state, _ in
                            if state == nil {
                                state = abs(value.translation.width) > abs(value.translation.height) * 1.5
                            }
                        }
                        .onEnded { value in
                            let d = value.translation
                            guard chatPath.isEmpty, horizontalDrag != false, d.width > max(72, abs(d.height) * 2) else { return }
                            navigateBack()
                        }
                )

                grokFloatingComposer
            }

            grokFloatingHeader
        }
    }

    // MARK: - Grok 3-Point Floating Translucent Header

    private var grokFloatingHeader: some View {
        ZStack(alignment: .top) {
            LinearGradient(
                stops: [
                    .init(color: GrokBotStyle.canvas, location: 0.0),
                    .init(color: GrokBotStyle.canvas.opacity(0.92), location: 0.58),
                    .init(color: GrokBotStyle.canvas.opacity(0.0), location: 1.0),
                ],
                startPoint: .top,
                endPoint: .bottom
            )
            .frame(height: 92)
            .ignoresSafeArea(edges: .top)
            .allowsHitTesting(false)

            HStack(alignment: .top) {
                // 1. Top-Left (40x40 circular material button): "<" returning to 看板
                Button {
                    navigateBack()
                } label: {
                    Image(systemName: "chevron.left")
                        .font(.system(size: 15, weight: .semibold))
                        .foregroundStyle(.primary)
                        .frame(width: 40, height: 40)
                        .background(.ultraThinMaterial, in: Circle())
                        .overlay(
                            Circle()
                                .strokeBorder(Color.primary.opacity(0.09), lineWidth: 0.75)
                        )
                        .shadow(color: Color.black.opacity(0.05), radius: 5, y: 2)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("返回看板")
                .padding(.top, 4)

                Spacer(minLength: 12)

                // 2. Top-Center (Grok Bot Identity Hero: 46x46 circular avatar + overlapping pill)
                Button {
                    Haptics.light()
                    isComposerFocused = false
                    KeyboardHelper.dismiss()
                    showBotSwitcher = true
                } label: {
                    VStack(spacing: -8) {
                        BotMascotAvatarView(member: activeBot, size: 46)

                        HStack(spacing: 4.5) {
                            if store.otherBotsHaveUrgentWork {
                                Circle()
                                    .fill(VeecoPalette.warn)
                                    .frame(width: 6, height: 6)
                            } else if store.otherBotsHaveActiveWork || activeBot.hasActiveOrUrgentWork {
                                Circle()
                                    .fill(activeBot.isUrgentWork ? VeecoPalette.warn : VeecoPalette.info)
                                    .frame(width: 6, height: 6)
                            }

                            Text(activeBot.shortDisplayName)
                                .font(.system(size: 12, weight: .semibold))
                                .foregroundStyle(.primary)
                                .lineLimit(1)

                            Image(systemName: "chevron.down")
                                .font(.system(size: 8.5, weight: .bold))
                                .foregroundStyle(.secondary)
                        }
                        .padding(.horizontal, 10)
                        .padding(.vertical, 4)
                        .background(.ultraThinMaterial, in: Capsule())
                        .background(GrokBotStyle.canvas.opacity(0.55), in: Capsule())
                        .overlay(
                            Capsule()
                                .strokeBorder(Color.primary.opacity(0.11), lineWidth: 0.75)
                        )
                        .shadow(color: Color.black.opacity(0.06), radius: 4, y: 1.5)
                    }
                }
                .buttonStyle(.plain)
                .accessibilityLabel("切换 Bot，当前 \(activeBot.shortDisplayName)")

                Spacer(minLength: 12)

                // 3. Top-Right (40x40 circular material button): "•••" menu
                Menu {
                    Button {
                        Haptics.light()
                        isComposerFocused = false
                        KeyboardHelper.dismiss()
                        Task {
                            await store.resetActiveBotThread()
                            store.showToast("已开启新会话")
                        }
                    } label: {
                        Label("开启新会话", systemImage: "plus.bubble")
                    }

                    Button {
                        Haptics.selection()
                        isComposerFocused = false
                        KeyboardHelper.dismiss()
                        onBackToBoard()
                    } label: {
                        let count = store.decisionCount
                        Label(
                            count > 0 ? "查看待拍板任务 (\(count))" : "查看待拍板任务",
                            systemImage: "checklist"
                        )
                    }

                    Button {
                        Haptics.light()
                        isComposerFocused = false
                        KeyboardHelper.dismiss()
                        showHistorySheet = true
                    } label: {
                        Label("历史会话切换", systemImage: "clock.arrow.circlepath")
                    }

                    Divider()

                    Button {
                        Haptics.light()
                        isComposerFocused = false
                        KeyboardHelper.dismiss()
                        showBotSwitcher = true
                    } label: {
                        Label("专职 Bot 群组 (\(store.botMembers.count))", systemImage: "sparkles")
                    }
                } label: {
                    Image(systemName: "ellipsis")
                        .font(.system(size: 15, weight: .semibold))
                        .foregroundStyle(.primary)
                        .frame(width: 40, height: 40)
                        .background(.ultraThinMaterial, in: Circle())
                        .overlay(
                            Circle()
                                .strokeBorder(Color.primary.opacity(0.09), lineWidth: 0.75)
                        )
                        .shadow(color: Color.black.opacity(0.05), radius: 5, y: 2)
                }
                .accessibilityLabel("更多会话操作")
                .padding(.top, 4)
            }
            .padding(.horizontal, 16)
            .padding(.top, 4)
        }
    }

    // MARK: - Welcome Card & 3 Tappable Quick-Pulse Chips

    private var botWelcomeCanvas: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                Spacer(minLength: 82)

                VStack(alignment: .leading, spacing: 12) {
                    HStack(spacing: 8) {
                        StatusPill(
                            text: activeBot.isMaster
                                ? "全局主控 Bot"
                                : (!activeBot.lineName.isEmpty ? activeBot.lineName : store.lineName(for: activeBot.line)),
                            tone: activeBot.statusTone == .neutral ? .neutral : activeBot.statusTone,
                            showDot: activeBot.hasActiveOrUrgentWork
                        )

                        if !activeBot.effectiveStatusLabel.isEmpty {
                            Text(activeBot.effectiveStatusLabel)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                    }

                    Text("你好，我是 \(activeBot.name)")
                        .font(.title3.weight(.bold))
                        .foregroundStyle(.primary)

                    Text(welcomeDescription)
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                        .lineSpacing(3)

                    if let pulse = workbenchPulseSummary {
                        HStack(spacing: 6) {
                            Circle()
                                .fill(store.decisionCount > 0 ? VeecoPalette.warn : VeecoPalette.ok)
                                .frame(width: 6, height: 6)
                            Text(pulse)
                                .font(.caption.weight(.medium))
                                .foregroundStyle(.secondary)
                        }
                        .padding(.top, 2)
                    }
                }
                .padding(18)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(
                    GrokBotStyle.assistantCardFill,
                    in: RoundedRectangle(cornerRadius: 20, style: .continuous)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 20, style: .continuous)
                        .strokeBorder(GrokBotStyle.assistantCardStroke, lineWidth: 0.85)
                )

                VStack(alignment: .leading, spacing: 10) {
                    Text("快捷问询")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(.tertiary)
                        .padding(.horizontal, 4)

                    VStack(spacing: 9) {
                        ForEach(quickPulseChips, id: \.self) { chip in
                            Button {
                                Haptics.light()
                                sendBotPrompt(chip)
                            } label: {
                                HStack(spacing: 10) {
                                    Text(chip)
                                        .font(.subheadline.weight(.medium))
                                        .foregroundStyle(.primary)
                                        .lineLimit(1)
                                    Spacer()
                                    Image(systemName: "arrow.up.right")
                                        .font(.caption.weight(.semibold))
                                        .foregroundStyle(.tertiary)
                                }
                                .padding(.horizontal, 15)
                                .padding(.vertical, 13)
                                .background(
                                    GrokBotStyle.assistantCardFill,
                                    in: RoundedRectangle(cornerRadius: 16, style: .continuous)
                                )
                                .overlay(
                                    RoundedRectangle(cornerRadius: 16, style: .continuous)
                                        .strokeBorder(GrokBotStyle.assistantCardStroke, lineWidth: 0.8)
                                )
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
            }
            .padding(.horizontal, 16)
            .padding(.bottom, 24)
            // Cancel a pressed prompt without disabling the enclosing scroll gesture.
            .disabled(horizontalDrag == true)
        }
        .scrollDismissesKeyboard(.interactively)
        .dismissKeyboardOnTap()
    }

    private var welcomeDescription: String {
        if !activeBot.progressText.isEmpty {
            return "\(activeBot.role)。当前关注：\(activeBot.progressText)"
        }
        if !activeBot.focusTitle.isEmpty {
            return "\(activeBot.role)。正在跟进：\(activeBot.focusTitle)"
        }
        if activeBot.isMaster {
            return "\(activeBot.role)——随时帮你盘点跨项目进度、拆解推进专项、发起 Mac 任务或巡检定时作业。"
        }
        return "\(activeBot.role)——专注该工作线的上下文记忆、任务推进与交付审阅。"
    }

    private var workbenchPulseSummary: String? {
        var segments: [String] = []
        if store.decisionCount > 0 {
            segments.append("\(store.decisionCount) 项待拍板")
        }
        if store.runningTasksCount > 0 {
            segments.append("\(store.runningTasksCount) 项推进中")
        }
        if store.unackedDeliveryCount > 0 {
            segments.append("\(store.unackedDeliveryCount) 项新交付")
        }
        guard !segments.isEmpty else { return nil }
        return "工作台实时脉搏：" + segments.joined(separator: " · ")
    }

    // MARK: - Grok Card-Stream Message List

    private func botCardStream(_ thread: AgentThreadDetail) -> some View {
        let hiddenCount = max(0, thread.messages.count - visibleMessageLimit)
        let visibleMessages = hiddenCount > 0
            ? Array(thread.messages.suffix(visibleMessageLimit))
            : thread.messages
        let threadGalleryImages: [GalleryImageItem] = {
            var seen = Set<String>()
            var result: [GalleryImageItem] = []
            for msg in visibleMessages {
                for att in msg.attachments where att.isImage && seen.insert(att.id).inserted {
                    result.append(GalleryImageItem(id: att.id, title: att.filename, path: att.resolvedPath))
                }
            }
            return result
        }()

        return ScrollViewReader { proxy in
            ScrollView {
                // Measure the current page before SwiftUI resolves the bottom anchor.
                // Estimated Markdown heights can place the viewport past the last row.
                VStack(alignment: .leading, spacing: 14) {
                    if hiddenCount > 0 {
                        Button {
                            Haptics.light()
                            visibleMessageLimit += 30
                        } label: {
                            Text("展开更早的 \(hiddenCount) 条消息")
                                .font(.caption.weight(.medium))
                                .foregroundStyle(.secondary)
                                .padding(.horizontal, 13)
                                .padding(.vertical, 6.5)
                                .background(GrokBotStyle.assistantCardFill, in: Capsule())
                                .overlay(
                                    Capsule()
                                        .strokeBorder(GrokBotStyle.assistantCardStroke, lineWidth: 0.8)
                                )
                        }
                        .buttonStyle(.plain)
                        .frame(maxWidth: .infinity)
                    }

                    ForEach(Array(visibleMessages.enumerated()), id: \.element.id) { index, msg in
                        VStack(alignment: .leading, spacing: 10) {
                            if shouldShowTimestampDivider(at: index, in: visibleMessages) {
                                Text(TextClean.chatDividerTimestamp(from: msg.created))
                                    .font(.system(size: 11.5, weight: .medium))
                                    .foregroundStyle(.tertiary)
                                    .frame(maxWidth: .infinity, alignment: .center)
                                    .padding(.top, index == 0 ? 0 : 6)
                            }

                            grokMessageRow(msg, galleryImages: threadGalleryImages)
                        }
                        .id(msg.id)
                    }

                    if store.isSendingChat {
                        HStack(spacing: 9) {
                            ProgressView()
                                .controlSize(.small)
                            Text("\(activeBot.shortDisplayName) 正在整理与调度…")
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                        }
                        .padding(.horizontal, 16)
                        .padding(.vertical, 12)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(
                            GrokBotStyle.assistantCardFill,
                            in: RoundedRectangle(cornerRadius: 18, style: .continuous)
                        )
                        .overlay(
                            RoundedRectangle(cornerRadius: 18, style: .continuous)
                                .strokeBorder(GrokBotStyle.assistantCardStroke, lineWidth: 0.85)
                        )
                        .padding(.horizontal, 16)
                        .id("bot-sending-indicator")
                    }

                    Color.clear
                        .frame(height: 1)
                        .id("bot-bottom-anchor")
                }
                .disabled(horizontalDrag == true)
                .padding(.top, 88) // Floating header clearance, including row spacing.
                .padding(.bottom, 12)
            }
            .id("\(activeBot.id)-\(thread.id)")
            .initialBottomScrollAnchor()
            .scrollDismissesKeyboard(.interactively)
            .dismissKeyboardOnTap()
            .onAppear {
                if #unavailable(iOS 18.0) {
                    proxy.scrollTo("bot-bottom-anchor", anchor: .bottom)
                }
            }
            .onChange(of: thread.messages.count) { oldCount, newCount in
                guard newCount > oldCount else { return }
                withAnimation(.easeOut(duration: 0.2)) {
                    proxy.scrollTo("bot-bottom-anchor", anchor: .bottom)
                }
            }
            .onChange(of: store.isSendingChat) { _, sending in
                if sending {
                    withAnimation(.easeOut(duration: 0.2)) {
                        proxy.scrollTo("bot-bottom-anchor", anchor: .bottom)
                    }
                }
            }
            .onChange(of: isComposerFocused) { _, focused in
                if focused {
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.12) {
                        withAnimation(.easeOut(duration: 0.2)) {
                            proxy.scrollTo("bot-bottom-anchor", anchor: .bottom)
                        }
                    }
                }
            }
        }
    }

    private func shouldShowTimestampDivider(at index: Int, in messages: [AgentMessage]) -> Bool {
        let current = messages[index]
        guard current.created > 0 else { return false }
        guard index > 0 else { return true }
        for prevIdx in stride(from: index - 1, through: 0, by: -1) {
            let prevTs = messages[prevIdx].created
            if prevTs > 0 {
                return (current.created - prevTs) >= 600
            }
        }
        return true
    }

    @ViewBuilder
    private func grokMessageRow(_ msg: AgentMessage, galleryImages: [GalleryImageItem]) -> some View {
        if msg.role == "user" {
            let visibleText = TextClean.cleanUserDisplayText(msg.content, hasAttachments: !msg.attachments.isEmpty)
            VStack(alignment: .trailing, spacing: 6) {
                if !msg.attachments.isEmpty {
                    HStack {
                        Spacer(minLength: 52)
                        MessageAttachmentsView(
                            attachments: msg.attachments,
                            alignRight: true,
                            galleryImages: galleryImages
                        )
                    }
                }

                if !visibleText.isEmpty {
                    HStack {
                        Spacer(minLength: 52)
                        Text(visibleText)
                            .font(.system(size: 15.5))
                            .foregroundStyle(GrokBotStyle.userBubbleText)
                            .padding(.horizontal, 14)
                            .padding(.vertical, 10)
                            .background(
                                GrokBotStyle.userBubbleFill,
                                in: RoundedRectangle(cornerRadius: 20, style: .continuous)
                            )
                            .textSelection(.enabled)
                    }
                }
            }
            .padding(.horizontal, 16)
        } else {
            // Grok full-width soft rounded assistant card (NO repeated avatar + bot name header)
            VStack(alignment: .leading, spacing: 11) {
                if !msg.attachments.isEmpty {
                    MessageAttachmentsView(
                        attachments: msg.attachments,
                        alignRight: false,
                        galleryImages: galleryImages
                    )
                }

                if !msg.content.isEmpty {
                    MarkdownContentView(markdown: msg.content)
                        .equatable()
                }

                if !msg.cards.isEmpty {
                    VStack(spacing: 10) {
                        ForEach(msg.cards) { card in
                            BotInlineCardView(card: card) { taskID in
                                Haptics.light()
                                chatPath.append(.task(taskID))
                            }
                        }
                    }
                }

                if !msg.content.isEmpty {
                    Button {
                        UIPasteboard.general.string = msg.content
                        Haptics.light()
                        store.showToast("已复制内容")
                    } label: {
                        Image(systemName: "doc.on.doc")
                            .font(.system(size: 11.5, weight: .medium))
                            .foregroundStyle(.tertiary)
                            .padding(3)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("复制回复")
                    .frame(maxWidth: .infinity, alignment: .trailing)
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                GrokBotStyle.assistantCardFill,
                in: RoundedRectangle(cornerRadius: 18, style: .continuous)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 18, style: .continuous)
                    .strokeBorder(GrokBotStyle.assistantCardStroke, lineWidth: 0.85)
            )
            .padding(.horizontal, 16)
        }
    }

    // MARK: - Grok Spacious Floating Bottom Capsule Composer

    private var grokFloatingComposer: some View {
        let hasAttachments = !pendingAttachments.isEmpty || isUploadingAttachments || !uploadingItems.isEmpty
        let busy = store.isSendingChat || isUploadingAttachments

        return VStack(spacing: 0) {
            VStack(alignment: .leading, spacing: 0) {
                if hasAttachments {
                    ComposerAttachmentsStrip(
                        attachments: pendingAttachments,
                        isUploading: isUploadingAttachments,
                        uploadingItems: uploadingItems,
                        horizontalPadding: 14
                    ) { removeID in
                        pendingAttachments.removeAll { $0.id == removeID }
                    }
                    .padding(.top, 4)
                }

                HStack(alignment: .bottom, spacing: 8) {
                    // Left "+" circular button (34x34) with 6pt override indicator dot
                    Button {
                        Haptics.light()
                        isComposerFocused = false
                        KeyboardHelper.dismiss()
                        showPlusSheet = true
                    } label: {
                        ZStack(alignment: .topTrailing) {
                            Circle()
                                .fill(Color.primary.opacity(0.065))
                                .frame(width: 34, height: 34)
                                .overlay(
                                    Image(systemName: "plus")
                                        .font(.system(size: 16, weight: .medium))
                                        .foregroundStyle(.primary)
                                )

                            if hasExecutionOverride {
                                Circle()
                                    .fill(VeecoPalette.info)
                                    .frame(width: 6, height: 6)
                                    .overlay(
                                        Circle()
                                            .strokeBorder(GrokBotStyle.composerPillFill, lineWidth: 1.5)
                                            .frame(width: 8.5, height: 8.5)
                                    )
                                    .offset(x: -1, y: 1)
                            }
                        }
                        .frame(width: 34, height: 34)
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(hasExecutionOverride ? "附件与执行引擎（已启用自定义引擎）" : "附件与执行引擎")

                    // Center spacious TextField (1...5 lines)
                    TextField(
                        "向 \(activeBot.shortDisplayName) 提问…",
                        text: $draftText,
                        axis: .vertical
                    )
                    .font(.system(size: 16))
                    .lineLimit(1...5)
                    .focused($isComposerFocused)
                    .padding(.vertical, 6)
                    .frame(minHeight: 34)

                    // Right Send circular button (34x34)
                    Button {
                        sendCurrentDraft()
                    } label: {
                        Group {
                            if busy {
                                ProgressView()
                                    .controlSize(.small)
                                    .tint(GrokBotStyle.primaryPillInk)
                                    .frame(width: 34, height: 34)
                                    .background(GrokBotStyle.primaryPillFill, in: Circle())
                            } else {
                                Image(systemName: "arrow.up")
                                    .font(.system(size: 15, weight: .bold))
                                    .foregroundStyle(canSend ? GrokBotStyle.primaryPillInk : Color.secondary.opacity(0.5))
                                    .frame(width: 34, height: 34)
                                    .background(
                                        canSend ? GrokBotStyle.primaryPillFill : Color.primary.opacity(0.065),
                                        in: Circle()
                                    )
                            }
                        }
                    }
                    .buttonStyle(.plain)
                    .disabled(!canSend || busy)
                    .accessibilityLabel("发送")
                }
                .padding(.horizontal, 9)
                .padding(.vertical, 9)
            }
            .background(
                GrokBotStyle.composerPillFill,
                in: RoundedRectangle(cornerRadius: 26, style: .continuous)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 26, style: .continuous)
                    .strokeBorder(
                        isComposerFocused ? GrokBotStyle.composerPillFocusedStroke : GrokBotStyle.composerPillStroke,
                        lineWidth: isComposerFocused ? 1.0 : 0.8
                    )
            )
            .shadow(
                color: Color.black.opacity(0.09),
                radius: isComposerFocused ? 15 : 10,
                x: 0,
                y: 3
            )
            .padding(.horizontal, 14)
            .padding(.top, 4)
            .padding(.bottom, isComposerFocused ? 6 : 8)
        }
        .background(
            VStack(spacing: 0) {
                LinearGradient(
                    colors: [GrokBotStyle.canvas.opacity(0), GrokBotStyle.canvas.opacity(0.92), GrokBotStyle.canvas],
                    startPoint: .top,
                    endPoint: .bottom
                )
                .frame(height: 16)
                GrokBotStyle.canvas
            }
            .ignoresSafeArea(edges: .bottom)
        )
        .animation(.snappy(duration: 0.18), value: isComposerFocused)
    }

    // MARK: - Actions & Uploads

    private func sendCurrentDraft() {
        let trimmed = draftText.trimmingCharacters(in: .whitespacesAndNewlines)
        let atts = pendingAttachments
        guard !trimmed.isEmpty || !atts.isEmpty else { return }
        guard !store.isSendingChat && !isUploadingAttachments else { return }

        let chosenAgent = agentOverride
        let chosenModel = modelOverride
        let chosenEffort = effortOverride
        draftText = ""
        pendingAttachments = []
        isComposerFocused = false
        KeyboardHelper.dismiss()

        Task {
            await store.sendBotMessage(
                text: trimmed,
                attachments: atts,
                agentOverride: chosenAgent.isEmpty ? nil : chosenAgent,
                modelOverride: chosenModel.isEmpty ? nil : chosenModel,
                effortOverride: chosenEffort.isEmpty ? nil : chosenEffort
            )
        }
    }

    private func sendBotPrompt(_ prompt: String) {
        guard !store.isSendingChat else { return }
        isComposerFocused = false
        KeyboardHelper.dismiss()
        let chosenAgent = agentOverride
        let chosenModel = modelOverride
        let chosenEffort = effortOverride
        Task {
            await store.sendBotMessage(
                text: prompt,
                attachments: [],
                agentOverride: chosenAgent.isEmpty ? nil : chosenAgent,
                modelOverride: chosenModel.isEmpty ? nil : chosenModel,
                effortOverride: chosenEffort.isEmpty ? nil : chosenEffort
            )
        }
    }

    private func uploadPickedPhotos(_ items: [PhotosPickerItem]) async {
        isUploadingAttachments = true
        defer {
            isUploadingAttachments = false
            uploadingItems = []
        }
        await store.uploadPickedPhotos(
            items,
            line: botUploadLine,
            filenamePrefix: "bot",
            existingCount: pendingAttachments.count,
            onPlaceholdersInit: { placeholders in
                uploadingItems = placeholders
            },
            onPlaceholderPreview: { pid, thumb in
                if let pos = uploadingItems.firstIndex(where: { $0.id == pid }) {
                    uploadingItems[pos].preview = thumb
                }
            },
            onPlaceholderFinished: { pid, att in
                uploadingItems.removeAll { $0.id == pid }
                if let att {
                    pendingAttachments.append(att)
                }
            }
        )
    }

    private func uploadCameraJPEG(_ data: Data) async {
        let slotsLeft = max(0, TextClean.maxAttachments - pendingAttachments.count)
        guard slotsLeft > 0 else {
            store.showToast("单条消息最多附带 \(TextClean.maxAttachments) 个附件", isError: true)
            return
        }
        isUploadingAttachments = true
        let placeholder = UploadingPhotoItem(preview: UIImage(data: data), isVideo: false)
        uploadingItems.append(placeholder)
        defer {
            uploadingItems.removeAll { $0.id == placeholder.id }
            isUploadingAttachments = false
        }
        do {
            let filename = "camera_\(Int(Date().timeIntervalSince1970)).jpg"
            let uploaded = try await store.api.uploadImage(line: botUploadLine, filename: filename, data: data)
            pendingAttachments.append(uploaded)
            Haptics.light()
        } catch {
            store.showToast(error.localizedDescription, isError: true)
        }
    }

    private func uploadImportedFiles(_ urls: [URL]) async {
        let slotsLeft = max(0, TextClean.maxAttachments - pendingAttachments.count)
        guard slotsLeft > 0 else {
            store.showToast("单条消息最多附带 \(TextClean.maxAttachments) 个附件", isError: true)
            return
        }
        isUploadingAttachments = true
        defer { isUploadingAttachments = false }
        for url in urls.prefix(slotsLeft) {
            do {
                let uploaded = try await store.api.uploadFile(line: botUploadLine, fileURL: url)
                pendingAttachments.append(uploaded)
            } catch {
                store.showToast(error.localizedDescription, isError: true)
            }
        }
        if !pendingAttachments.isEmpty {
            Haptics.light()
        }
    }
}

// MARK: - Inline Message Cards (Proposals, Task Jump, Candidates & Goal Progress)

private struct BotInlineCardView: View {
    let card: AgentInlineCard
    let onOpenTask: (String) -> Void

    @Environment(WorkbenchStore.self) private var store

    var body: some View {
        let isProposal = card.kind.contains("proposal")
        let proposal = store.state.agentProposals[card.proposalId]

        if isProposal {
            if let proposal, proposal.isDismissed {
                HStack(spacing: 6) {
                    Image(systemName: "minus.circle")
                        .font(.caption)
                    Text("已取消该\(proposal.kindBadgeTitle)提案")
                        .font(.caption)
                }
                .foregroundStyle(.secondary)
                .padding(.horizontal, 12)
                .padding(.vertical, 8)
                .background(VeecoPalette.surface, in: Capsule())
                .overlay(Capsule().strokeBorder(VeecoPalette.separator, lineWidth: 0.7))
            } else {
                let isConfirmed = proposal?.isConfirmed ?? (card.status == "confirmed" || card.status == "done")
                let cardTitle = {
                    if let t = proposal?.displayTitle, !t.isEmpty { return t }
                    return card.title.isEmpty ? "待确认提案" : card.title
                }()
                let cardSubtitle = {
                    if let s = proposal?.displaySubtitle, !s.isEmpty { return s }
                    return card.summary
                }()
                let cardLine = {
                    if let l = proposal?.effectiveLine, !l.isEmpty { return l }
                    return card.line
                }()
                let badgeLabel = isConfirmed
                    ? "已确认"
                    : (proposal?.kindBadgeTitle ?? "待确认提案")
                let confirmLabel = proposal?.confirmButtonTitle ?? "确认并派工"

                VeecoCard(borderColor: isConfirmed ? VeecoPalette.ok.opacity(0.32) : VeecoPalette.info.opacity(0.3)) {
                    VStack(alignment: .leading, spacing: 8) {
                        HStack {
                            StatusPill(
                                text: badgeLabel,
                                tone: isConfirmed ? .ok : .info,
                                showDot: !isConfirmed
                            )
                            Spacer()
                            if !cardLine.isEmpty {
                                Text(store.lineName(for: cardLine))
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                        }

                        Text(cardTitle)
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(.primary)

                        if !cardSubtitle.isEmpty {
                            Text(TextClean.markdownPreview(cardSubtitle, maxLength: 140))
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                                .lineLimit(3)
                        }

                        if !isConfirmed && !card.proposalId.isEmpty {
                            HStack(spacing: 10) {
                                Spacer()
                                SecondaryCapsuleButton(title: "取消") {
                                    Task { await store.dismissProposal(id: card.proposalId) }
                                }
                                PrimaryCapsuleButton(title: confirmLabel, systemImage: "checkmark") {
                                    Task { await store.confirmProposal(id: card.proposalId) }
                                }
                            }
                            .padding(.top, 2)
                        }
                    }
                }
            }
        } else if card.kind == "goal",
                  let matchedGoal = store.state.goals.first(where: { $0.id == card.id }) {
            GoalTreeCardView(
                goal: matchedGoal,
                lineName: store.lineName(for: matchedGoal.line)
            )
        } else {
            let linkedTask = store.state.tasks.first(where: {
                (!$0.id.isEmpty && ($0.id == card.taskId || $0.id == card.id))
            })
            if let task = linkedTask {
                Button {
                    onOpenTask(task.id)
                } label: {
                    VeecoCard(borderColor: task.statusTone.color.opacity(0.3)) {
                        HStack(spacing: 10) {
                            VStack(alignment: .leading, spacing: 4) {
                                HStack(spacing: 6) {
                                    StatusPill(
                                        text: task.statusDisplayText,
                                        tone: task.statusTone,
                                        showDot: !task.isRunning,
                                        isLive: task.isRunning
                                    )
                                    Text(store.lineName(for: task.line))
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                                Text(task.title)
                                    .font(.subheadline.weight(.semibold))
                                    .foregroundStyle(.primary)
                                    .lineLimit(2)
                                    .multilineTextAlignment(.leading)
                            }
                            Spacer()
                            HStack(spacing: 3) {
                                Text("查看")
                                    .font(.caption.weight(.medium))
                                Image(systemName: "chevron.right")
                                    .font(.caption2.weight(.semibold))
                            }
                            .foregroundStyle(.secondary)
                        }
                    }
                }
                .buttonStyle(.plain)
            } else if !card.taskId.isEmpty {
                Button {
                    onOpenTask(card.taskId)
                } label: {
                    VeecoCard {
                        HStack(spacing: 10) {
                            VStack(alignment: .leading, spacing: 4) {
                                Text(card.title.isEmpty ? "关联任务详情" : card.title)
                                    .font(.subheadline.weight(.semibold))
                                    .foregroundStyle(.primary)
                                if !card.summary.isEmpty {
                                    Text(TextClean.markdownPreview(card.summary, maxLength: 100))
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                        .lineLimit(2)
                                }
                            }
                            Spacer()
                            Image(systemName: "chevron.right")
                                .font(.caption.weight(.semibold))
                                .foregroundStyle(.tertiary)
                        }
                    }
                }
                .buttonStyle(.plain)
            } else if let cand = store.state.candidates.first(where: { $0.id == card.id || $0.id == card.candidateId }) {
                VeecoCard(borderColor: VeecoPalette.info.opacity(0.3)) {
                    VStack(alignment: .leading, spacing: 8) {
                        HStack {
                            StatusPill(text: "待确认任务", tone: .info, showDot: true)
                            Spacer()
                            Text(store.lineName(for: cand.line))
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                        Text(cand.title)
                            .font(.subheadline.weight(.semibold))
                        if !cand.body.isEmpty {
                            Text(TextClean.markdownPreview(cand.body, maxLength: 100))
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                                .lineLimit(2)
                        }
                        HStack {
                            Spacer()
                            SecondaryCapsuleButton(title: "忽略") {
                                Task { await store.ignoreCandidate(cand) }
                            }
                            PrimaryCapsuleButton(title: "确认并派工", systemImage: "play.fill") {
                                Task { await store.confirmCandidate(cand) }
                            }
                        }
                    }
                }
            }
        }
    }
}

// MARK: - Unified "+" Attachment & Execution Engine Sheet

private struct BotAttachmentAndEngineSheet: View {
    let bot: BotGroupMember
    let effectiveLineID: String
    let remainingAttachmentSlots: Int
    @Binding var selectedPhotos: [PhotosPickerItem]
    @Binding var agentOverride: String
    @Binding var modelOverride: String
    @Binding var effortOverride: String
    let onPickCamera: () -> Void
    let onPickFile: () -> Void

    @Environment(WorkbenchStore.self) private var store
    @Environment(\.dismiss) private var dismiss

    private var selectableEngines: [String] {
        store.availableEngines.filter { $0 != "local" }
    }

    private var effectiveEngineForSpec: String {
        let clean = agentOverride.trimmingCharacters(in: .whitespacesAndNewlines)
        if !clean.isEmpty { return clean }
        return store.defaultAgent(forLine: effectiveLineID)
    }

    private var activeSpec: AgentModelSpec? {
        store.agentModelSpec(for: effectiveEngineForSpec)
    }

    private var hasAnyOverride: Bool {
        !agentOverride.isEmpty || !modelOverride.isEmpty || !effortOverride.isEmpty
    }

    var body: some View {
        NavigationStack {
            List {
                // 1. Attachment Sources
                Section("添加附件") {
                    HStack(spacing: 10) {
                        PhotosPicker(
                            selection: $selectedPhotos,
                            maxSelectionCount: max(1, remainingAttachmentSlots),
                            matching: .any(of: [.images, .videos])
                        ) {
                            AttachmentActionTile(title: "照片/视频", symbol: "photo.on.rectangle")
                        }
                        .buttonStyle(.plain)
                        .disabled(remainingAttachmentSlots == 0)

                        Button {
                            Haptics.light()
                            onPickCamera()
                        } label: {
                            AttachmentActionTile(title: "拍照", symbol: "camera")
                        }
                        .buttonStyle(.plain)
                        .disabled(remainingAttachmentSlots == 0)

                        Button {
                            Haptics.light()
                            onPickFile()
                        } label: {
                            AttachmentActionTile(title: "文件", symbol: "doc")
                        }
                        .buttonStyle(.plain)
                        .disabled(remainingAttachmentSlots == 0)
                    }
                    .listRowInsets(EdgeInsets(top: 10, leading: 14, bottom: 10, trailing: 14))
                    .listRowBackground(Color.clear)
                }

                // 2. Execution Engine / Model / Effort Override
                Section {
                    Button {
                        Haptics.selection()
                        agentOverride = ""
                        modelOverride = ""
                        effortOverride = ""
                    } label: {
                        HStack(spacing: 12) {
                            Image(systemName: "sparkles")
                                .font(.subheadline.weight(.medium))
                                .foregroundStyle(.secondary)
                                .frame(width: 22)
                            VStack(alignment: .leading, spacing: 2) {
                                Text("跟随 \(bot.shortDisplayName) 默认调度")
                                    .font(.subheadline.weight(agentOverride.isEmpty ? .semibold : .regular))
                                    .foregroundStyle(.primary)
                                Text("自动按问题复杂度选择问答或派工引擎（不污染全局偏好）")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                            Spacer()
                            if agentOverride.isEmpty {
                                Image(systemName: "checkmark")
                                    .font(.footnote.weight(.bold))
                                    .foregroundStyle(.primary)
                            }
                        }
                    }
                    .buttonStyle(.plain)

                    ForEach(selectableEngines.filter { $0 != "auto" }, id: \.self) { eng in
                        let displayName = store.agentDisplayName(eng)
                        let isSelected = agentOverride == eng
                        Button {
                            Haptics.selection()
                            if agentOverride != eng {
                                agentOverride = eng
                                modelOverride = ""
                                effortOverride = ""
                            }
                        } label: {
                            HStack(spacing: 12) {
                                AgentVendorIcon(
                                    agent: eng,
                                    hint: displayName,
                                    size: 16,
                                    monochromeTint: isSelected ? .primary : .secondary
                                )
                                .frame(width: 22)

                                Text(displayName)
                                    .font(.subheadline.weight(isSelected ? .semibold : .regular))
                                    .foregroundStyle(.primary)

                                Spacer()

                                if isSelected {
                                    Image(systemName: "checkmark")
                                        .font(.footnote.weight(.bold))
                                        .foregroundStyle(.primary)
                                }
                            }
                        }
                        .buttonStyle(.plain)
                    }
                } header: {
                    HStack {
                        Text("本轮执行引擎")
                        Spacer()
                        if hasAnyOverride {
                            Button("恢复默认") {
                                Haptics.selection()
                                agentOverride = ""
                                modelOverride = ""
                                effortOverride = ""
                            }
                            .font(.caption.weight(.semibold))
                            .textCase(nil)
                        }
                    }
                }

                if let spec = activeSpec, (!spec.models.isEmpty || !spec.capabilities.efforts.isEmpty) {
                    Section("模型与思考深度（\(spec.label)）") {
                        if !spec.models.isEmpty {
                            Picker("模型", selection: $modelOverride) {
                                let defText = spec.effectiveDefaultModel.isEmpty
                                    ? "默认模型"
                                    : "默认 (\(TextClean.compactModelDisplayName(spec.effectiveDefaultModel, maxLength: 20)))"
                                Text(defText).tag("")
                                ForEach(spec.models) { choice in
                                    Text(choice.label).tag(choice.id)
                                }
                            }
                        }

                        if !spec.capabilities.efforts.isEmpty {
                            Picker("思考深度", selection: $effortOverride) {
                                Text("默认").tag("")
                                ForEach(spec.capabilities.efforts, id: \.self) { eff in
                                    Text(TextClean.effortDisplayName(eff)).tag(eff)
                                }
                            }
                        }
                    }
                }
            }
            .listStyle(.insetGrouped)
            .navigationTitle("附件与执行引擎")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("完成") { dismiss() }
                        .fontWeight(.semibold)
                }
            }
        }
    }
}

private struct AttachmentActionTile: View {
    let title: String
    let symbol: String

    var body: some View {
        VStack(spacing: 7) {
            Image(systemName: symbol)
                .font(.system(size: 19, weight: .medium))
                .foregroundStyle(.primary)
            Text(title)
                .font(.caption.weight(.medium))
                .foregroundStyle(.primary)
        }
        .frame(maxWidth: .infinity)
        .frame(height: 68)
        .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .strokeBorder(VeecoPalette.separator, lineWidth: 0.75)
        )
    }
}

// MARK: - Multi-Bot & Session Switcher Bottom Sheet

private struct MultiBotSwitcherSheet: View {
    let onSelectBot: (String) -> Void
    let onCreateNewBot: () -> Void
    let onSelectRoute: (ChatRoute) -> Void

    @Environment(WorkbenchStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    @State private var query: String = ""

    private func matches(_ fields: String...) -> Bool {
        let q = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !q.isEmpty else { return true }
        return fields.contains { $0.localizedCaseInsensitiveContains(q) }
    }

    private var filteredBots: [BotGroupMember] {
        store.botMembers.filter {
            matches($0.name, $0.role, $0.lineName, store.lineName(for: $0.line), $0.focusTitle)
        }
    }

    private var filteredTasks: [TaskSummary] {
        store.recentActiveTasks.filter {
            matches($0.title, $0.liveSummary, $0.deliveryExcerpt, store.lineName(for: $0.line))
        }
    }

    var body: some View {
        NavigationStack {
            List {
                Section("Bot 协作群组") {
                    ForEach(filteredBots) { member in
                        let isCurrent = member.id == store.activeBot.id
                        Button {
                            Haptics.selection()
                            onSelectBot(member.id)
                        } label: {
                            HStack(spacing: 12) {
                                BotMascotAvatarView(member: member, size: 38)

                                VStack(alignment: .leading, spacing: 3) {
                                    HStack(spacing: 6) {
                                        Text(member.name)
                                            .font(.subheadline.weight(isCurrent ? .bold : .semibold))
                                            .foregroundStyle(.primary)
                                            .lineLimit(1)

                                        Text(
                                            member.isMaster
                                                ? "主控"
                                                : (!member.lineName.isEmpty ? member.lineName : store.lineName(for: member.line))
                                        )
                                        .font(.caption2.weight(.medium))
                                        .foregroundStyle(.secondary)
                                        .padding(.horizontal, 6)
                                        .padding(.vertical, 1.5)
                                        .background(Color.primary.opacity(0.06), in: Capsule())
                                        .lineLimit(1)
                                    }

                                    Text(!member.progressText.isEmpty ? member.progressText : (!member.focusTitle.isEmpty ? member.focusTitle : member.role))
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                        .lineLimit(1)
                                }

                                Spacer(minLength: 6)

                                StatusPill(
                                    text: member.effectiveStatusLabel,
                                    tone: member.statusTone,
                                    showDot: member.hasActiveOrUrgentWork,
                                    isLive: member.isRunningWork
                                )

                                if isCurrent {
                                    Image(systemName: "checkmark")
                                        .font(.footnote.weight(.bold))
                                        .foregroundStyle(.primary)
                                }
                            }
                            .padding(.vertical, 3)
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                    }

                    Button {
                        Haptics.light()
                        onCreateNewBot()
                    } label: {
                        HStack(spacing: 12) {
                            ZStack {
                                RoundedRectangle(cornerRadius: 10, style: .continuous)
                                    .fill(Color.primary.opacity(0.07))
                                    .frame(width: 38, height: 38)
                                Image(systemName: "plus")
                                    .font(.system(size: 15, weight: .semibold))
                                    .foregroundStyle(.primary)
                            }
                            VStack(alignment: .leading, spacing: 2) {
                                Text("新建专职 Bot")
                                    .font(.subheadline.weight(.semibold))
                                    .foregroundStyle(.primary)
                                Text("绑定工作线上下文，分工盯守研发、运营或巡检")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                            Spacer()
                            Image(systemName: "chevron.right")
                                .font(.caption.weight(.semibold))
                                .foregroundStyle(.tertiary)
                        }
                        .padding(.vertical, 2)
                    }
                    .buttonStyle(.plain)
                }

                if !filteredTasks.isEmpty {
                    Section("最近任务会话") {
                        ForEach(filteredTasks.prefix(16)) { task in
                            Button {
                                Haptics.selection()
                                onSelectRoute(.task(task.id))
                            } label: {
                                HStack(alignment: .top, spacing: 11) {
                                    TaskStatusIconView(task: task, style: .plain(size: 22, iconSize: 15))
                                        .padding(.top, 2)

                                    VStack(alignment: .leading, spacing: 3) {
                                        Text(task.title)
                                            .font(.subheadline.weight(.medium))
                                            .foregroundStyle(.primary)
                                            .lineLimit(2)
                                            .multilineTextAlignment(.leading)

                                        HStack(spacing: 6) {
                                            Text(store.lineName(for: task.line))
                                            Text("·").foregroundStyle(.quaternary)
                                            Text(task.statusDisplayText)
                                                .foregroundStyle(
                                                    (task.isRunning || task.needsDecision || task.isUnackedDelivery)
                                                        ? task.statusTone.color
                                                        : .secondary
                                                )
                                            if task.sortTimestamp > 0 {
                                                Spacer(minLength: 4)
                                                Text(TextClean.relativeTime(from: task.sortTimestamp))
                                                    .foregroundStyle(.tertiary)
                                            }
                                        }
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                    }
                                }
                                .padding(.vertical, 2)
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
            }
            .listStyle(.insetGrouped)
            .navigationTitle("Bot 与任务会话")
            .navigationBarTitleDisplayMode(.inline)
            .searchable(text: $query, prompt: "搜索专职 Bot 或任务会话")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("关闭") { dismiss() }
                        .fontWeight(.semibold)
                }
            }
        }
    }
}

// MARK: - Create Specialist Bot Sheet

private struct CreateSpecialistBotSheet: View {
    @Environment(WorkbenchStore.self) private var store
    @Environment(\.dismiss) private var dismiss

    @State private var name: String = ""
    @State private var role: String = ""
    @State private var lineID: String = ""
    @State private var shape: String = "closeup-cloud"
    @State private var color: String = "#82beff"
    @State private var isCreating = false

    private var previewMember: BotGroupMember {
        BotGroupMember(
            id: "preview",
            name: name.isEmpty ? "专职 Bot" : name,
            role: role.isEmpty ? "工作线专职协作" : role,
            shape: shape,
            color: color,
            line: lineID,
            lineName: store.lineName(for: lineID),
            isMaster: false
        )
    }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    HStack(spacing: 14) {
                        BotMascotAvatarView(member: previewMember, size: 52)
                        VStack(alignment: .leading, spacing: 3) {
                            Text(previewMember.shortDisplayName)
                                .font(.headline)
                            Text(previewMember.role)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                                .lineLimit(2)
                        }
                    }
                    .padding(.vertical, 4)
                }

                Section("基本信息") {
                    TextField("名称（如 Vixi、Kuma、代码巡检）", text: $name)
                    TextField("职责定位（如 负责前端交付与视觉审查）", text: $role)
                    if !store.state.lines.isEmpty {
                        Picker("绑定工作线", selection: $lineID) {
                            ForEach(store.state.lines) { org in
                                Text(org.name).tag(org.id)
                            }
                        }
                    }
                }

                Section("头像形象与底色") {
                    LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 10), count: 5), spacing: 10) {
                        ForEach(BotAvatarCatalog.closeupShapes) { spec in
                            let selected = BotAvatarCatalog.normalizedShape(shape) == spec.id
                            let itemColor = selected ? color : spec.defaultColor
                            Button {
                                Haptics.selection()
                                shape = spec.id
                                color = spec.defaultColor
                            } label: {
                                VStack(spacing: 4) {
                                    BotMascotAvatarView(
                                        member: BotGroupMember(
                                            id: "opt-\(spec.id)",
                                            name: spec.label,
                                            shape: spec.id,
                                            color: itemColor,
                                            isMaster: false
                                        ),
                                        size: 42
                                    )
                                    .overlay(
                                        RoundedRectangle(cornerRadius: 13, style: .continuous)
                                            .strokeBorder(selected ? Color.primary : Color.clear, lineWidth: 2)
                                            .frame(width: 46, height: 46)
                                    )
                                    Text(spec.label)
                                        .font(.caption2)
                                        .foregroundStyle(selected ? .primary : .secondary)
                                        .lineLimit(1)
                                }
                                .padding(.vertical, 2)
                            }
                            .buttonStyle(.plain)
                        }
                    }
                    .padding(.vertical, 4)

                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 10) {
                            ForEach(BotAvatarCatalog.swatchOptions) { opt in
                                let selected = BotAvatarCatalog.avatarHex(for: color) == opt.hex.lowercased()
                                Button {
                                    Haptics.selection()
                                    color = opt.id
                                } label: {
                                    Circle()
                                        .fill(BotAvatarCatalog.colorFromHex(opt.hex))
                                        .frame(width: 24, height: 24)
                                        .overlay(
                                            Circle()
                                                .strokeBorder(Color(.systemBackground), lineWidth: selected ? 2.5 : 0)
                                        )
                                        .overlay(
                                            Circle()
                                                .strokeBorder(selected ? Color.primary : Color.clear, lineWidth: 1.5)
                                                .frame(width: 28, height: 28)
                                        )
                                }
                                .buttonStyle(.plain)
                                .accessibilityLabel(opt.label)
                            }
                        }
                        .padding(.vertical, 4)
                    }
                }
            }
            .navigationTitle("新建专职 Bot")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("取消") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("创建") {
                        Task {
                            isCreating = true
                            let created = await store.createSpecialistBot(
                                name: name,
                                role: role,
                                line: lineID.isEmpty ? store.defaultLineID : lineID,
                                shape: shape,
                                color: color
                            )
                            isCreating = false
                            if created != nil {
                                dismiss()
                            }
                        }
                    }
                    .fontWeight(.semibold)
                    .disabled(isCreating || name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
            }
            .onAppear {
                if lineID.isEmpty {
                    lineID = store.defaultLineID
                }
                let nextSpec = BotAvatarCatalog.nextDefaultCloseup(existingMembers: store.botMembers)
                shape = nextSpec.id
                color = nextSpec.defaultColor
            }
        }
    }
}

// MARK: - Historical Sessions Sheet & Historical Thread Detail Viewer

private struct BotHistorySessionsSheet: View {
    let onSelectRoute: (ChatRoute) -> Void

    @Environment(WorkbenchStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    @State private var query: String = ""

    private func matches(_ fields: String...) -> Bool {
        let q = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !q.isEmpty else { return true }
        return fields.contains { $0.localizedCaseInsensitiveContains(q) }
    }

    private var threads: [AgentThreadSummary] {
        store.scopedThreads
            .filter { matches($0.title, $0.lastExcerpt, store.lineName(for: $0.line)) }
            .sorted { max($0.updated, $0.created) > max($1.updated, $1.created) }
    }

    private var tasks: [TaskSummary] {
        store.recentActiveTasks
            .filter { matches($0.title, $0.deliveryExcerpt, $0.bodyExcerpt, store.lineName(for: $0.line)) }
    }

    var body: some View {
        NavigationStack {
            List {
                if !threads.isEmpty {
                    Section("历史对话会话") {
                        ForEach(threads.prefix(30)) { th in
                            let ts = max(th.updated, th.created)
                            Button {
                                Haptics.selection()
                                onSelectRoute(.thread(th.id))
                            } label: {
                                VStack(alignment: .leading, spacing: 4) {
                                    HStack {
                                        Text(th.title)
                                            .font(.subheadline.weight(.semibold))
                                            .foregroundStyle(.primary)
                                            .lineLimit(1)
                                        Spacer()
                                        if ts > 0 {
                                            Text(TextClean.relativeTime(from: ts))
                                                .font(.caption2)
                                                .foregroundStyle(.tertiary)
                                        }
                                    }
                                    if !th.lastExcerpt.isEmpty {
                                        Text(TextClean.markdownPreview(th.lastExcerpt, maxLength: 90))
                                            .font(.caption)
                                            .foregroundStyle(.secondary)
                                            .lineLimit(2)
                                    }
                                }
                                .padding(.vertical, 2)
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }

                if !tasks.isEmpty {
                    Section("近期任务记录") {
                        ForEach(tasks.prefix(20)) { task in
                            Button {
                                Haptics.selection()
                                onSelectRoute(.task(task.id))
                            } label: {
                                HStack(spacing: 10) {
                                    TaskStatusIconView(task: task, style: .plain(size: 20, iconSize: 14))
                                    VStack(alignment: .leading, spacing: 2) {
                                        Text(task.title)
                                            .font(.subheadline.weight(.medium))
                                            .foregroundStyle(.primary)
                                            .lineLimit(1)
                                        Text("\(store.lineName(for: task.line)) · \(task.statusDisplayText)")
                                            .font(.caption)
                                            .foregroundStyle(.secondary)
                                    }
                                    Spacer()
                                    if task.sortTimestamp > 0 {
                                        Text(TextClean.relativeTime(from: task.sortTimestamp))
                                            .font(.caption2)
                                            .foregroundStyle(.tertiary)
                                    }
                                }
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }

                if threads.isEmpty && tasks.isEmpty {
                    ContentUnavailableView {
                        Label("暂无历史会话", systemImage: "clock.arrow.circlepath")
                    } description: {
                        Text("与 Bot 的历史对话与近期任务都会保留在这里。")
                    }
                    .listRowBackground(Color.clear)
                }
            }
            .listStyle(.insetGrouped)
            .navigationTitle("历史会话切换")
            .navigationBarTitleDisplayMode(.inline)
            .searchable(text: $query, prompt: "搜索历史对话或任务")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("关闭") { dismiss() }
                        .fontWeight(.semibold)
                }
            }
        }
    }
}

private struct HistoricalThreadDetailView: View {
    let threadID: String
    let onOpenTask: (String) -> Void
    let onOpenSwitcher: () -> Void

    @Environment(WorkbenchStore.self) private var store
    @State private var detail: AgentThreadDetail?
    @State private var isLoading = true
    @State private var draftText: String = ""
    @FocusState private var isFocused: Bool

    var body: some View {
        VStack(spacing: 0) {
            if isLoading && detail == nil {
                Spacer()
                ProgressView("加载会话记录…")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                Spacer()
            } else if let thread = detail, !thread.messages.isEmpty {
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        ForEach(thread.messages) { msg in
                            if msg.role == "user" {
                                HStack {
                                    Spacer(minLength: 48)
                                    Text(msg.content)
                                        .font(.system(size: 15.5))
                                        .foregroundStyle(GrokBotStyle.userBubbleText)
                                        .padding(.horizontal, 14)
                                        .padding(.vertical, 10)
                                        .background(
                                            GrokBotStyle.userBubbleFill,
                                            in: RoundedRectangle(cornerRadius: 20, style: .continuous)
                                        )
                                        .textSelection(.enabled)
                                }
                                .padding(.horizontal, 16)
                            } else {
                                VStack(alignment: .leading, spacing: 10) {
                                    if !msg.content.isEmpty {
                                        MarkdownContentView(markdown: msg.content)
                                            .equatable()
                                    }
                                    ForEach(msg.cards) { card in
                                        BotInlineCardView(card: card, onOpenTask: onOpenTask)
                                    }
                                }
                                .padding(14)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .background(
                                    GrokBotStyle.assistantCardFill,
                                    in: RoundedRectangle(cornerRadius: 18, style: .continuous)
                                )
                                .overlay(
                                    RoundedRectangle(cornerRadius: 18, style: .continuous)
                                        .strokeBorder(GrokBotStyle.assistantCardStroke, lineWidth: 0.85)
                                )
                                .padding(.horizontal, 16)
                            }
                        }
                    }
                    .padding(.vertical, 16)
                }
                .scrollDismissesKeyboard(.interactively)
            } else {
                ContentUnavailableView("会话暂无消息", systemImage: "bubble.left")
            }

            // Clean continuation capsule
            HStack(spacing: 8) {
                TextField("在此历史会话继续追问…", text: $draftText, axis: .vertical)
                    .font(.system(size: 15.5))
                    .lineLimit(1...4)
                    .focused($isFocused)
                    .padding(.leading, 8)
                    .padding(.vertical, 6)

                Button {
                    let text = draftText.trimmingCharacters(in: .whitespacesAndNewlines)
                    guard !text.isEmpty, !store.isSendingChat else { return }
                    draftText = ""
                    isFocused = false
                    KeyboardHelper.dismiss()
                    Task {
                        let line = detail?.line.isEmpty == false ? detail!.line : store.defaultLineID
                        await store.loadThread(id: threadID)
                        await store.sendChatMessage(text, line: line, agent: "auto")
                        detail = store.activeThread
                    }
                } label: {
                    Image(systemName: "arrow.up")
                        .font(.system(size: 14, weight: .bold))
                        .foregroundStyle(GrokBotStyle.primaryPillInk)
                        .frame(width: 32, height: 32)
                        .background(GrokBotStyle.primaryPillFill, in: Circle())
                }
                .buttonStyle(.plain)
                .disabled(draftText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || store.isSendingChat)
            }
            .padding(8)
            .background(GrokBotStyle.composerPillFill, in: RoundedRectangle(cornerRadius: 24, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 24, style: .continuous)
                    .strokeBorder(GrokBotStyle.composerPillStroke, lineWidth: 0.8)
            )
            .padding(.horizontal, 14)
            .padding(.vertical, 8)
        }
        .background(GrokBotStyle.canvas)
        .navigationTitle(detail?.title ?? "历史会话")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar(.visible, for: .navigationBar)
        .toolbar(.hidden, for: .tabBar)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button {
                    onOpenSwitcher()
                } label: {
                    Image(systemName: "sparkles")
                }
                .accessibilityLabel("切换 Bot")
            }
        }
        .task(id: threadID) {
            isLoading = true
            detail = try? await store.api.fetchThread(id: threadID)
            isLoading = false
        }
    }
}

// MARK: - Native Camera Capture Wrapper

private struct CameraPhotoCaptureSheet: UIViewControllerRepresentable {
    let onCapturedJPEG: (Data) -> Void
    @Environment(\.dismiss) private var dismiss

    final class Coordinator: NSObject, UINavigationControllerDelegate, UIImagePickerControllerDelegate {
        let onCapturedJPEG: (Data) -> Void
        let onCancel: () -> Void

        init(onCapturedJPEG: @escaping (Data) -> Void, onCancel: @escaping () -> Void) {
            self.onCapturedJPEG = onCapturedJPEG
            self.onCancel = onCancel
        }

        func imagePickerControllerDidCancel(_ picker: UIImagePickerController) {
            onCancel()
        }

        func imagePickerController(
            _ picker: UIImagePickerController,
            didFinishPickingMediaWithInfo info: [UIImagePickerController.InfoKey: Any]
        ) {
            if let img = (info[.editedImage] as? UIImage) ?? (info[.originalImage] as? UIImage),
               let jpeg = img.jpegData(compressionQuality: 0.88) {
                onCapturedJPEG(jpeg)
            } else {
                onCancel()
            }
        }
    }

    func makeCoordinator() -> Coordinator {
        Coordinator(
            onCapturedJPEG: { data in
                onCapturedJPEG(data)
                dismiss()
            },
            onCancel: {
                dismiss()
            }
        )
    }

    func makeUIViewController(context: Context) -> UIImagePickerController {
        let picker = UIImagePickerController()
        picker.sourceType = .camera
        picker.cameraCaptureMode = .photo
        picker.delegate = context.coordinator
        return picker
    }

    func updateUIViewController(_ uiViewController: UIImagePickerController, context: Context) {}
}
