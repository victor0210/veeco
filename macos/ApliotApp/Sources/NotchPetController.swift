import AppKit
import CoreGraphics
import Foundation

struct NotchAvatarSpec: Codable, Equatable, Sendable {
    let agent: String
    let label: String
    let styleIdx: Int
    let shirt: String
    let accessory: String

    enum CodingKeys: String, CodingKey {
        case agent, label, shirt, accessory
        case styleIdx = "style_idx"
    }

    init(agent: String, label: String, styleIdx: Int = 0, shirt: String = "#2563EB", accessory: String = "none") {
        self.agent = agent
        self.label = label
        self.styleIdx = styleIdx
        self.shirt = shirt
        self.accessory = accessory
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        agent = try c.decodeIfPresent(String.self, forKey: .agent) ?? "ceo"
        label = try c.decodeIfPresent(String.self, forKey: .label) ?? "CEO"
        styleIdx = try c.decodeIfPresent(Int.self, forKey: .styleIdx) ?? 0
        shirt = try c.decodeIfPresent(String.self, forKey: .shirt) ?? "#1E293B"
        accessory = try c.decodeIfPresent(String.self, forKey: .accessory) ?? "crown"
    }

    static let ceoDefault = NotchAvatarSpec(agent: "ceo", label: "CEO", styleIdx: 0, shirt: "#1E293B", accessory: "crown")
}

struct NotchTaskItem: Codable, Equatable, Sendable {
    let id: String
    let kind: String
    let bucket: String
    let status: String
    let title: String
    let activity: String
    let line: String
    let lineLabel: String
    let agent: String
    let agentLabel: String
    let styleIdx: Int
    let shirt: String
    let accessory: String
    let updatedAt: Int
    let elapsedSec: Int

    enum CodingKeys: String, CodingKey {
        case id, kind, bucket, status, title, activity, line, agent, shirt, accessory
        case lineLabel = "line_label"
        case agentLabel = "agent_label"
        case styleIdx = "style_idx"
        case updatedAt = "updated_at"
        case elapsedSec = "elapsed_sec"
    }

    init(
        id: String,
        kind: String,
        bucket: String,
        status: String,
        title: String,
        activity: String,
        line: String = "personal",
        lineLabel: String = "个人工作",
        agent: String = "codex",
        agentLabel: String = "Codex",
        styleIdx: Int = 0,
        shirt: String = "#2563EB",
        accessory: String = "headset",
        updatedAt: Int = 0,
        elapsedSec: Int = 0
    ) {
        self.id = id
        self.kind = kind
        self.bucket = bucket
        self.status = status
        self.title = title
        self.activity = activity
        self.line = line
        self.lineLabel = lineLabel
        self.agent = agent
        self.agentLabel = agentLabel
        self.styleIdx = styleIdx
        self.shirt = shirt
        self.accessory = accessory
        self.updatedAt = updatedAt
        self.elapsedSec = elapsedSec
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        kind = try c.decodeIfPresent(String.self, forKey: .kind) ?? "task"
        bucket = try c.decodeIfPresent(String.self, forKey: .bucket) ?? "running"
        status = try c.decodeIfPresent(String.self, forKey: .status) ?? "running"
        title = try c.decodeIfPresent(String.self, forKey: .title) ?? "未命名任务"
        activity = try c.decodeIfPresent(String.self, forKey: .activity) ?? ""
        line = try c.decodeIfPresent(String.self, forKey: .line) ?? ""
        lineLabel = try c.decodeIfPresent(String.self, forKey: .lineLabel) ?? ""
        agent = try c.decodeIfPresent(String.self, forKey: .agent) ?? "codex"
        agentLabel = try c.decodeIfPresent(String.self, forKey: .agentLabel) ?? agent
        styleIdx = try c.decodeIfPresent(Int.self, forKey: .styleIdx) ?? 0
        shirt = try c.decodeIfPresent(String.self, forKey: .shirt) ?? "#2563EB"
        accessory = try c.decodeIfPresent(String.self, forKey: .accessory) ?? "none"
        updatedAt = try c.decodeIfPresent(Int.self, forKey: .updatedAt) ?? 0
        elapsedSec = try c.decodeIfPresent(Int.self, forKey: .elapsedSec) ?? 0
    }

    var avatarSpec: NotchAvatarSpec {
        NotchAvatarSpec(agent: agent, label: agentLabel, styleIdx: styleIdx, shirt: shirt, accessory: accessory)
    }
}

struct NotchAgentState: Codable, Equatable, Sendable {
    let id: String
    let label: String
    let status: String
    let taskId: String
    let title: String
    let activity: String
    let elapsedSec: Int
    let helpers: Int

    enum CodingKeys: String, CodingKey {
        case id, label, status, title, activity, helpers
        case taskId = "task_id"
        case elapsedSec = "elapsed_sec"
    }
}

struct NotchStatusPayload: Codable, Equatable, Sendable {
    let ok: Bool
    let enabled: Bool
    let autoExpand: Bool
    let requiresAgentSetup: Bool
    let pendingCount: Int
    let blockedCount: Int
    let runningCount: Int
    let reviewCount: Int
    let attentionCount: Int
    let ceoAvatar: NotchAvatarSpec
    let tasks: [NotchTaskItem]
    let agents: [NotchAgentState]

    enum CodingKeys: String, CodingKey {
        case ok, enabled, agents, tasks
        case autoExpand = "auto_expand"
        case requiresAgentSetup = "requires_agent_setup"
        case pendingCount = "pending_count"
        case blockedCount = "blocked_count"
        case runningCount = "running_count"
        case reviewCount = "review_count"
        case attentionCount = "attention_count"
        case ceoAvatar = "ceo_avatar"
    }

    init(
        ok: Bool,
        enabled: Bool,
        autoExpand: Bool = true,
        requiresAgentSetup: Bool,
        pendingCount: Int,
        blockedCount: Int,
        runningCount: Int,
        reviewCount: Int = 0,
        attentionCount: Int = 0,
        ceoAvatar: NotchAvatarSpec = .ceoDefault,
        tasks: [NotchTaskItem] = [],
        agents: [NotchAgentState] = []
    ) {
        self.ok = ok
        self.enabled = enabled
        self.autoExpand = autoExpand
        self.requiresAgentSetup = requiresAgentSetup
        self.pendingCount = pendingCount
        self.blockedCount = blockedCount
        self.runningCount = runningCount
        self.reviewCount = reviewCount
        self.attentionCount = attentionCount
        self.ceoAvatar = ceoAvatar
        self.tasks = tasks
        self.agents = agents
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        ok = try c.decodeIfPresent(Bool.self, forKey: .ok) ?? true
        enabled = try c.decodeIfPresent(Bool.self, forKey: .enabled) ?? true
        autoExpand = try c.decodeIfPresent(Bool.self, forKey: .autoExpand) ?? true
        requiresAgentSetup = try c.decodeIfPresent(Bool.self, forKey: .requiresAgentSetup) ?? false
        pendingCount = try c.decodeIfPresent(Int.self, forKey: .pendingCount) ?? 0
        blockedCount = try c.decodeIfPresent(Int.self, forKey: .blockedCount) ?? 0
        runningCount = try c.decodeIfPresent(Int.self, forKey: .runningCount) ?? 0
        reviewCount = try c.decodeIfPresent(Int.self, forKey: .reviewCount) ?? 0
        attentionCount = try c.decodeIfPresent(Int.self, forKey: .attentionCount) ?? (blockedCount + pendingCount)
        ceoAvatar = try c.decodeIfPresent(NotchAvatarSpec.self, forKey: .ceoAvatar) ?? .ceoDefault
        tasks = try c.decodeIfPresent([NotchTaskItem].self, forKey: .tasks) ?? []
        agents = try c.decodeIfPresent([NotchAgentState].self, forKey: .agents) ?? []
    }
}

struct NotchGeometry: Equatable, Sendable {
    let hasPhysicalNotch: Bool
    let windowFrame: NSRect
    let hardwareNotchWidth: CGFloat
    let collapsedRect: NSRect
    let expandedRect: NSRect
    let capsuleRect: NSRect
    let barHeight: CGFloat
    let expandedHeight: CGFloat
}

enum NotchPixelArt {
    // 1:1 Swift port of static/sprites.js 16x16 SD RPG Chibi characters + 6 overlays.
    private struct VariantSpec {
        let head: String
        let hairH: String
        let hairh: String
        let hairg: String
        let hairG: String
        let hairP: String
        let irisQ: String
        let irisq: String
        let trim: String
    }

    private static let headShapes: [String: [String]] = [
        "spikyGoggles": [
            "....OOOOOOOO....",
            "...OOhggggghOO..",
            "..OHhGGGGGGGhHO.",
            "..OHGWWGGGWWGHO.",
            "..OHHGGGGGGGHHO.",
            ".OHHhffffffffHO.",
            ".OHffffhhffffHO.",
            ".OHff@#ff@#ffHO.",
            ".OHff$%ff$%ffHO.",
            "..OHcff!!ffcfO..",
            "...OOffFFFFffO..",
        ],
        "silverLong": [
            "....OOOOOOOO....",
            "...OhgggggghO...",
            "..OHgghhhhhghHO.",
            ".OHhhghhhhhghhHO",
            ".OHhhHffffffHhHO",
            ".OHHHffffffffHHO",
            ".OHHffffffffHHO.",
            ".OHHf@#ff@#ffHHO",
            ".OHHf$%ff$%ffHHO",
            ".OHHfcff!!ffcHHO",
            "..OOOffFFFFffOO.",
        ],
        "wavySide": [
            "....OOOOOOOO....",
            "...OhggghhhgO...",
            "..OHhgghghghhHO.",
            ".OHhhgghhhhhhhHO",
            ".OHhHffhhffHhHO.",
            ".OHffffffffffHO.",
            ".OHfffhhhhfffHO.",
            ".OHff@#ff@#ffHO.",
            ".OHff$%ff$%ffHO.",
            "..OHcff!!ffcfO..",
            "...OOffFFFFffO..",
        ],
        "twinAqua": [
            "....OOOOOOOO....",
            "...OhggghhhgO...",
            "..OHhgghhhggghO.",
            ".OHhhPghhhhgPhHO",
            ".OHhhHfhhffHhHHO",
            ".OHHHffffffffHHO",
            ".OHHfffffffffHHO",
            ".OHHf@#ff@#ffHHO",
            ".OHHf$%ff$%ffHHO",
            ".OHHfcff!!ffcHHO",
            "..OOOffFFFFffOO.",
        ],
        "botPod": [
            "....OOOOOOOO....",
            "...OhgggggghO...",
            "..OHhhhhhhhhhHO.",
            ".OHhGGGGGGGGGhHO",
            ".OHhGGGGGGGGGhHO",
            ".OHhOOOOOOOOOhHO",
            ".OHhOEEEEEEEehHO",
            ".OHhO@#EE@#EOhHO",
            ".OHhO$%EE$%EOhHO",
            "..OHhOOOOOOOOhO.",
            "...OOOOOOOOOOO..",
        ],
        "mageBrim": [
            ".....OOOOOO.....",
            "....OhgggghO....",
            "..OOOHhhhhhHOOO.",
            ".OHhhhhhhhhhhhHO",
            ".OOOOOOOOOOOOOO.",
            ".OHHhhffffffHHHO",
            ".OHHffffhhfffHHO",
            ".OHHf@#ff@#ffHHO",
            ".OHHf$%ff$%ffHHO",
            "..OHcff!!ffcHHO.",
            "...OOOffFFFffOO.",
        ],
        "catEarHair": [
            "..OOO......OOO..",
            ".OHPOOOOOOOOPHO.",
            ".OHhOhggggghOhO.",
            "..OHhghhhhghhHO.",
            "..OHhhHffHhhhHO.",
            ".OHffffffffffHO.",
            ".OHfffhhhhfffHO.",
            ".OHff@#ff@#ffHO.",
            ".OHff$%ff$%ffHO.",
            "..OHcff!!ffcfO..",
            "...OOffFFFFffO..",
        ],
        "hoodedShadow": [
            "....OOOOOOOO....",
            "...OhhhhhhhhgO..",
            "..OHhhhhhhhhhHO.",
            ".OHhhOOOOOOOhhHO",
            ".OHhOEEEEEEEEOhO",
            ".OHhOEEEEEEEEOhO",
            ".OHhOEEEEEEEEOhO",
            ".OHhO@#EE@#EOhO.",
            ".OHhO$%EE$%EOhO.",
            "..OHhOOOOOOOOOh.",
            "...OOOOOOOOOOO..",
        ],
        "tabbyCat": [
            "..OOO......OOO..",
            ".OHPOOOOOOOOPHO.",
            ".OHhOgHgHgHOghO.",
            "..OHhHHhHHhHHhO.",
            ".OHhhgggggggghHO",
            ".OHggghhhhhggHHO",
            ".OHhffffhhfffHO.",
            ".OHff@#ff@#ffHO.",
            ".OHff$%ff$%ffHO.",
            "..OHcff!!ffcfO..",
            "...OOffFFFFffO..",
        ],
        "bearHood": [
            "..OOO......OOO..",
            ".OHgOOOOOOOOOgO.",
            ".OHhOHggggghOhO.",
            "..OHhhhhhhhhhHO.",
            ".OHhhffffffffhHO",
            ".OHffffffffffHO.",
            ".OHffffffffffHO.",
            ".OHff@#ff@#ffHO.",
            ".OHff$%ff$%ffHO.",
            "..OHcff!!ffcfO..",
            "...OOffFFFFffO..",
        ],
    ]

    private static let bodies: [String: [String]] = [
        "normal": [
            "..OOOWssssWOOO..",
            ".OsSTSSSSSSSTsO.",
            ".OfOSSSSSSSSOfO.",
            "..OOOPPPPPPPPO..",
            "...OBBO...OBBO..",
        ],
        "walk0": [
            "..OOOWssssWOOO..",
            ".OsSTSSSSSSSTsO.",
            ".OfOSSSSSSSSdOO.",
            "..OOPPP...PPPO..",
            "..OBBO.....OBBO.",
        ],
        "walk1": [
            "..OOOWssssWOOO..",
            ".OsSTSSSSSSSTsO.",
            ".OOdSSSSSSSSOfO.",
            "...OPPP...PPPO..",
            "...OBBO...OBBO..",
        ],
        "armsUp": [
            ".fOOOWssssWOOOf.",
            ".sOSTSSSSSSSTOs.",
            "..OOSSSSSSSSOO..",
            "..OOOPPPPPPPPO..",
            "...OBBO...OBBO..",
        ],
        "blocked": [
            ".OfOOWssssWOOOf.",
            ".OsOSSSSSSSSOsO.",
            "..OOSTSSSSSTSO..",
            "...OOPPPPPPPPO..",
            "...OBBO...OBBO..",
        ],
    ]

    private static let teamVariants: [String: [VariantSpec]] = [
        "codex": [
            VariantSpec(head: "spikyGoggles", hairH: "#1E293B", hairh: "#334155", hairg: "#60A5FA", hairG: "#38BDF8", hairP: "#93C5FD", irisQ: "#38BDF8", irisq: "#0284C7", trim: "#E2E8F0"),
            VariantSpec(head: "silverLong", hairH: "#64748B", hairh: "#CBD5E1", hairg: "#F8FAFC", hairG: "#94A3B8", hairP: "#38BDF8", irisQ: "#60A5FA", irisq: "#1D4ED8", trim: "#BFDBFE"),
            VariantSpec(head: "wavySide", hairH: "#78350F", hairh: "#B45309", hairg: "#FDE68A", hairG: "#F59E0B", hairP: "#60A5FA", irisQ: "#22D3EE", irisq: "#0891B2", trim: "#F8FAFC"),
        ],
        "claude": [
            VariantSpec(head: "wavySide", hairH: "#7C2D12", hairh: "#EA580C", hairg: "#FED7AA", hairG: "#C2410C", hairP: "#FDBA74", irisQ: "#F59E0B", irisq: "#B45309", trim: "#FFEDD5"),
            VariantSpec(head: "mageBrim", hairH: "#431407", hairh: "#C2410C", hairg: "#FDBA74", hairG: "#9A3412", hairP: "#FDE68A", irisQ: "#FB923C", irisq: "#C2410C", trim: "#FEF3C7"),
            VariantSpec(head: "spikyGoggles", hairH: "#9A3412", hairh: "#F97316", hairg: "#FFEDD5", hairG: "#EA580C", hairP: "#FBBF24", irisQ: "#38BDF8", irisq: "#0284C7", trim: "#FFFFFF"),
        ],
        "deepseek": [
            VariantSpec(head: "twinAqua", hairH: "#0E7490", hairh: "#22D3EE", hairg: "#CFFAFE", hairG: "#67E8F9", hairP: "#F59E0B", irisQ: "#34D399", irisq: "#059669", trim: "#E0F2FE"),
            VariantSpec(head: "botPod", hairH: "#64748B", hairh: "#CBD5E1", hairg: "#FFFFFF", hairG: "#94A3B8", hairP: "#38BDF8", irisQ: "#22D3EE", irisq: "#0EA5E9", trim: "#67E8F9"),
            VariantSpec(head: "mageBrim", hairH: "#1E3A8A", hairh: "#3B82F6", hairg: "#93C5FD", hairG: "#1D4ED8", hairP: "#FDE047", irisQ: "#38BDF8", irisq: "#0369A1", trim: "#FDE68A"),
        ],
        "antigravity": [
            VariantSpec(head: "spikyGoggles", hairH: "#B45309", hairh: "#F59E0B", hairg: "#FEF08A", hairG: "#EA580C", hairP: "#FCD34D", irisQ: "#10B981", irisq: "#047857", trim: "#FEF3C7"),
            VariantSpec(head: "catEarHair", hairH: "#7C2D12", hairh: "#D97706", hairg: "#FBBF24", hairG: "#F59E0B", hairP: "#FDA4AF", irisQ: "#F59E0B", irisq: "#B45309", trim: "#FFFFFF"),
            VariantSpec(head: "silverLong", hairH: "#BE185D", hairh: "#F472B6", hairg: "#FCE7F3", hairG: "#EC4899", hairP: "#FACC15", irisQ: "#38BDF8", irisq: "#0284C7", trim: "#FBCFE8"),
        ],
        "grokbot": [
            VariantSpec(head: "hoodedShadow", hairH: "#4C1D95", hairh: "#7C3AED", hairg: "#C4B5FD", hairG: "#5B21B6", hairP: "#38BDF8", irisQ: "#FACC15", irisq: "#EA580C", trim: "#C4B5FD"),
            VariantSpec(head: "tabbyCat", hairH: "#9A3412", hairh: "#F97316", hairg: "#FED7AA", hairG: "#EA580C", hairP: "#FDA4AF", irisQ: "#38BDF8", irisq: "#0284C7", trim: "#FDE68A"),
            VariantSpec(head: "twinAqua", hairH: "#581C87", hairh: "#A855F7", hairg: "#F3E8FF", hairG: "#9333EA", hairP: "#38BDF8", irisQ: "#A855F7", irisq: "#6B21A8", trim: "#E9D5FF"),
        ],
        "local": [
            VariantSpec(head: "wavySide", hairH: "#065F46", hairh: "#34D399", hairg: "#A7F3D0", hairG: "#10B981", hairP: "#F59E0B", irisQ: "#F59E0B", irisq: "#B45309", trim: "#ECFDF5"),
            VariantSpec(head: "bearHood", hairH: "#452412", hairh: "#78350F", hairg: "#D97706", hairG: "#B45309", hairP: "#FDE68A", irisQ: "#10B981", irisq: "#065F46", trim: "#FEF3C7"),
            VariantSpec(head: "mageBrim", hairH: "#14532D", hairh: "#22C55E", hairg: "#BBF7D0", hairG: "#16A34A", hairP: "#FDA4AF", irisQ: "#F472B6", irisq: "#BE185D", trim: "#FEF08A"),
        ],
        "ceo": [
            VariantSpec(head: "wavySide", hairH: "#0F172A", hairh: "#334155", hairg: "#94A3B8", hairG: "#475569", hairP: "#F59E0B", irisQ: "#38BDF8", irisq: "#1D4ED8", trim: "#FDE68A"),
            VariantSpec(head: "silverLong", hairH: "#475569", hairh: "#E2E8F0", hairg: "#FFFFFF", hairG: "#94A3B8", hairP: "#F59E0B", irisQ: "#F59E0B", irisq: "#B45309", trim: "#FDE68A"),
            VariantSpec(head: "spikyGoggles", hairH: "#78350F", hairh: "#D97706", hairg: "#FDE68A", hairG: "#B45309", hairP: "#F59E0B", irisQ: "#10B981", irisq: "#047857", trim: "#FEF3C7"),
        ],
    ]

    private static let accessoryGrids: [String: (palette: [Character: NSColor], rows: [String])] = [
        "headset": (
            palette: [
                "O": colorFromHex("#261B2E"),
                "M": colorFromHex("#60A5FA"),
                "m": colorFromHex("#2563EB"),
                "C": colorFromHex("#1E293B"),
                "W": colorFromHex("#E0F2FE"),
            ],
            rows: [
                "................",
                "................",
                "....OOOOOOOO....",
                "...OMWWWWWWMO...",
                "..Omm......mmO..",
                ".OCm........mCO.",
                ".OCm........mCO.",
                ".OCm........mCO.",
                "OOCC........CCOO",
                "OCWC........CWCO",
                "OCWC........CWCO",
                ".OO..OmmmmO..OO.",
            ]
        ),
        "visor": (
            palette: [
                "O": colorFromHex("#261B2E"),
                "V": NSColor(calibratedRed: 34.0 / 255.0, green: 211.0 / 255.0, blue: 238.0 / 255.0, alpha: 0.62),
                "W": NSColor(calibratedRed: 236.0 / 255.0, green: 254.0 / 255.0, blue: 255.0 / 255.0, alpha: 0.90),
                "F": colorFromHex("#334155"),
            ],
            rows: [
                "................",
                "................",
                "................",
                "................",
                "................",
                "................",
                "................",
                "................",
                "................",
                "..OOOOOOOOOOOO..",
                ".OFVWWVVVVVVVFO.",
                ".OFVVVWVVVVVVFO.",
            ]
        ),
        "antenna": (
            palette: [
                "O": colorFromHex("#261B2E"),
                "A": colorFromHex("#C4B5FD"),
                "a": colorFromHex("#7C3AED"),
                "G": colorFromHex("#38BDF8"),
                "W": colorFromHex("#E0F2FE"),
            ],
            rows: [
                "..OO........OO..",
                ".OGWO......OWGO.",
                "..OO........OO..",
                "...Oa......aO...",
                "....OO....OO....",
                "................",
                "................",
                "................",
                "................",
                "................",
                "................",
                "................",
            ]
        ),
        "glasses": (
            palette: [
                "O": colorFromHex("#261B2E"),
                "R": colorFromHex("#0F172A"),
                "T": NSColor(calibratedRed: 186.0 / 255.0, green: 230.0 / 255.0, blue: 253.0 / 255.0, alpha: 0.48),
                "W": NSColor(calibratedRed: 1.0, green: 1.0, blue: 1.0, alpha: 0.84),
            ],
            rows: [
                "................",
                "................",
                "................",
                "................",
                "................",
                "................",
                "................",
                "................",
                "................",
                "...RRRR..RRRR...",
                "..RRWTTRRTTWRR..",
                "...RTTT..TTTR...",
            ]
        ),
        "cap": (
            palette: [
                "O": colorFromHex("#261B2E"),
                "R": colorFromHex("#EF4444"),
                "r": colorFromHex("#B91C1C"),
                "W": colorFromHex("#FFFFFF"),
                "V": colorFromHex("#DC2626"),
            ],
            rows: [
                "................",
                "....OOOOOOOO....",
                "...ORRWWWWWRRO..",
                "..ORRRRRRRRRRRO.",
                "..OVVVVVVVVVVVO.",
                ".OrrrrrrrrrrrrrO",
                "..OOOOOOOOOOOOOO",
                "................",
                "................",
                "................",
                "................",
                "................",
            ]
        ),
        "crown": (
            palette: [
                "O": colorFromHex("#261B2E"),
                "Y": colorFromHex("#FACC15"),
                "y": colorFromHex("#CA8A04"),
                "W": colorFromHex("#FEF9C3"),
                "J": colorFromHex("#EF4444"),
                "B": colorFromHex("#38BDF8"),
            ],
            rows: [
                "...O...OO...O...",
                "..OYO.OYWO.OYO..",
                "..OYYOOYYOOYYO..",
                "..OYJYYBYYJYYO..",
                "..OyyyyyyyyyyO..",
                "...OOOOOOOOOO...",
                "................",
                "................",
                "................",
                "................",
                "................",
                "................",
            ]
        ),
    ]

    private static func parseRGB(_ hex: String) -> (CGFloat, CGFloat, CGFloat) {
        let clean = hex.trimmingCharacters(in: .whitespacesAndNewlines).replacingOccurrences(of: "#", with: "")
        guard clean.count == 6, let val = Int(clean, radix: 16) else {
            return (37.0 / 255.0, 99.0 / 255.0, 235.0 / 255.0)
        }
        return (
            CGFloat((val >> 16) & 0xFF) / 255.0,
            CGFloat((val >> 8) & 0xFF) / 255.0,
            CGFloat(val & 0xFF) / 255.0
        )
    }

    static func colorFromHex(_ hex: String, delta: CGFloat = 0) -> NSColor {
        let (r, g, b) = parseRGB(hex)
        let d = delta / 255.0
        return NSColor(
            calibratedRed: max(0, min(1, r + d)),
            green: max(0, min(1, g + d)),
            blue: max(0, min(1, b + d)),
            alpha: 1.0
        )
    }

    private static func normalizedTeam(_ rawId: String) -> String {
        let lower = rawId.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if lower == "ceo" { return "ceo" }
        if ["codex", "claude", "deepseek", "antigravity", "grokbot", "local"].contains(lower) {
            return lower
        }
        if lower.hasPrefix("grok") { return "grokbot" }
        if lower == "gemini" || lower.hasPrefix("model:") { return "deepseek" }
        return "codex"
    }

    static func draw(
        agentId: String,
        status: String,
        frameIndex: Int,
        in rect: NSRect,
        alpha: CGFloat = 1.0,
        showShadow: Bool = false,
        showBadgeDot: Bool = false
    ) {
        let defAcc: String
        switch normalizedTeam(agentId) {
        case "ceo": defAcc = "crown"
        case "codex": defAcc = "headset"
        case "claude": defAcc = "glasses"
        case "antigravity": defAcc = "visor"
        case "grokbot": defAcc = "antenna"
        case "local": defAcc = "cap"
        default: defAcc = "glasses"
        }
        let spec = NotchAvatarSpec(agent: normalizedTeam(agentId), label: agentId, styleIdx: 0, shirt: "#2563EB", accessory: defAcc)
        draw(avatar: spec, status: status, frameIndex: frameIndex, in: rect, alpha: alpha, showShadow: showShadow)
    }

    static func draw(
        avatar: NotchAvatarSpec,
        status: String,
        frameIndex: Int,
        in rect: NSRect,
        alpha: CGFloat = 1.0,
        showShadow: Bool = false
    ) {
        let team = normalizedTeam(avatar.agent)
        let list = teamVariants[team] ?? teamVariants["codex"]!
        let variant = list[abs(avatar.styleIdx) % list.count]
        let rawHead = headShapes[variant.head] ?? headShapes["wavySide"]!

        let isShadow = variant.head == "hoodedShadow" || variant.head == "botPod"
        let isAttention = (status == "blocked" || status == "pending")
        let isRunning = (status == "running" || status == "queued")
        let isReview = (status == "done" || status == "review")

        let blink = !isAttention && (frameIndex % 18 == 17)
        let gazeStep = (frameIndex / 6) % 4
        let gaze = isRunning ? (gazeStep == 1 ? -1 : (gazeStep == 3 ? 1 : 0)) : 0
        let pulse = (frameIndex % 2 == 0)

        var resolvedHead: [String] = []
        for (idx, row) in rawHead.enumerated() {
            var out = row
            if idx == 7 {
                if blink {
                    out = out.replacingOccurrences(of: "@#", with: isShadow ? "EE" : "ff")
                } else if gaze < 0 {
                    out = out.replacingOccurrences(of: "@#", with: "EW")
                } else {
                    out = out.replacingOccurrences(of: "@#", with: "WE")
                }
            } else if idx == 8 {
                if blink {
                    out = out.replacingOccurrences(of: "$%", with: isShadow ? "GG" : "HH")
                } else if gaze < 0 {
                    out = out.replacingOccurrences(of: "$%", with: "Qq")
                } else {
                    out = out.replacingOccurrences(of: "$%", with: "qQ")
                }
            } else if idx == 9 {
                out = out.replacingOccurrences(of: "!!", with: (isAttention && pulse) ? "OO" : "ff")
            }
            resolvedHead.append(out)
        }

        let bodyKey: String
        if isAttention {
            bodyKey = "blocked"
        } else if isRunning {
            bodyKey = (frameIndex % 2 == 0) ? "walk0" : "walk1"
        } else if isReview {
            bodyKey = (frameIndex % 4 < 2) ? "armsUp" : "normal"
        } else {
            bodyKey = "normal"
        }
        let bodyRows = bodies[bodyKey] ?? bodies["normal"]!

        // Grid metrics: 16 cols wide, 19 rows high (rows -3..15 in top-down sprites.js coords)
        let hasAccessory = !avatar.accessory.isEmpty && avatar.accessory != "none" && accessoryGrids[avatar.accessory] != nil
        let topHeadroom: CGFloat = hasAccessory ? 3.0 : 1.0
        let totalRows: CGFloat = 16.0 + topHeadroom
        let px = min(rect.width / 16.0, rect.height / totalRows)

        let bounceY: CGFloat
        if isRunning {
            bounceY = (frameIndex % 2 == 0) ? 0 : max(0.6, px * 0.65)
        } else if isAttention {
            bounceY = (frameIndex % 2 == 0) ? 0 : max(0.8, px * 0.85)
        } else if isReview {
            bounceY = (frameIndex % 2 == 0) ? max(0.5, px * 0.45) : 0
        } else {
            bounceY = (frameIndex % 6 == 0) ? px * 0.25 : 0
        }

        let ox = rect.minX + (rect.width - px * 16.0) / 2.0
        let oy = rect.minY + (rect.height - px * totalRows) / 2.0 + bounceY

        let outline = colorFromHex("#261B2E")
        let skinLight = colorFromHex("#FFDBAC")
        let skinShade = colorFromHex("#EDB98A")
        let cheek = colorFromHex("#FF9E9E")
        let deepEye = colorFromHex("#1E1B2E")
        let shirtHex = avatar.shirt.isEmpty ? "#2563EB" : avatar.shirt

        let headPalette: [Character: NSColor] = [
            "O": outline,
            "W": colorFromHex("#FFFFFF"),
            "f": skinLight,
            "F": skinShade,
            "c": cheek,
            "E": deepEye,
            "H": colorFromHex(variant.hairH),
            "h": colorFromHex(variant.hairh),
            "g": colorFromHex(variant.hairg),
            "G": colorFromHex(variant.hairG),
            "P": colorFromHex(variant.hairP),
            "Q": colorFromHex(variant.irisQ),
            "q": colorFromHex(variant.irisq),
        ]

        let bodyPalette: [Character: NSColor] = [
            "O": outline,
            "W": colorFromHex("#FFFFFF"),
            "f": skinLight,
            "s": colorFromHex(shirtHex, delta: 28),
            "S": colorFromHex(shirtHex, delta: 0),
            "d": colorFromHex(shirtHex, delta: -36),
            "T": colorFromHex(variant.trim),
            "P": colorFromHex("#334155"),
            "B": colorFromHex("#1E293B"),
        ]

        guard let ctx = NSGraphicsContext.current?.cgContext else { return }
        ctx.saveGState()
        ctx.setAlpha(alpha)
        ctx.interpolationQuality = .none

        if showShadow {
            let shadowW = rect.width * 0.60
            let shadowRect = NSRect(x: rect.midX - shadowW / 2.0, y: rect.minY - 1.5, width: shadowW, height: 4.5)
            NSColor.black.withAlphaComponent(0.28).setFill()
            NSBezierPath(ovalIn: shadowRect).fill()
        }

        // Render head (topDownRow 0..10 -> bottomUp = 15 - r)
        for (rIdx, rowStr) in resolvedHead.enumerated() {
            let yIdx = 15 - rIdx
            for (cIdx, ch) in rowStr.enumerated() {
                guard ch != ".", ch != " ", let col = headPalette[ch] else { continue }
                col.setFill()
                ctx.fill(CGRect(
                    x: ox + CGFloat(cIdx) * px,
                    y: oy + CGFloat(yIdx) * px,
                    width: ceil(px),
                    height: ceil(px)
                ))
            }
        }

        // Render body (topDownRow 11..15 -> bottomUp = 4 - rIdx)
        for (rIdx, rowStr) in bodyRows.enumerated() {
            let yIdx = 4 - rIdx
            for (cIdx, ch) in rowStr.enumerated() {
                guard ch != ".", ch != " ", let col = bodyPalette[ch] else { continue }
                col.setFill()
                ctx.fill(CGRect(
                    x: ox + CGFloat(cIdx) * px,
                    y: oy + CGFloat(yIdx) * px,
                    width: ceil(px),
                    height: ceil(px)
                ))
            }
        }

        // Render 16x12 accessory anchored at topDownRow = -3 (bottomUp = 18 - rIdx)
        if hasAccessory, let acc = accessoryGrids[avatar.accessory] {
            for (rIdx, rowStr) in acc.rows.enumerated() {
                let yIdx = 18 - rIdx
                for (cIdx, ch) in rowStr.enumerated() {
                    guard ch != ".", ch != " ", let col = acc.palette[ch] else { continue }
                    col.setFill()
                    ctx.fill(CGRect(
                        x: ox + CGFloat(cIdx) * px,
                        y: oy + CGFloat(yIdx) * px,
                        width: ceil(px),
                        height: ceil(px)
                    ))
                }
            }
        }

        ctx.restoreGState()
    }
}

final class NotchPetPanel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
    override func constrainFrameRect(_ frameRect: NSRect, to screen: NSScreen?) -> NSRect {
        return frameRect
    }
}

@MainActor
final class NotchPetView: NSView {
    var payload = NotchStatusPayload(
        ok: true,
        enabled: true,
        requiresAgentSetup: true,
        pendingCount: 0,
        blockedCount: 0,
        runningCount: 0
    )
    var geometry = NotchGeometry(
        hasPhysicalNotch: false,
        windowFrame: NSRect(x: 0, y: 0, width: 520, height: 320),
        hardwareNotchWidth: 0,
        collapsedRect: NSRect(x: 152, y: 290, width: 216, height: 30),
        expandedRect: NSRect(x: 26, y: 152, width: 468, height: 168),
        capsuleRect: NSRect(x: 152, y: 290, width: 216, height: 30),
        barHeight: 30,
        expandedHeight: 168
    )
    var frameTick: Int = 0
    var ringPhase: CGFloat = 0
    var expandProgress: CGFloat = 0
    var isPinned: Bool = false

    var hoveredCardIndex: Int?
    var hoveredPinButton: Bool = false
    var hoveredOpenButton: Bool = false

    var onSelectTaskItem: ((String, String) -> Void)?
    var onTogglePin: (() -> Void)?

    private var taskHitRects: [(NSRect, NotchTaskItem)] = []
    private var emptyCardHitRect: NSRect = .zero
    private var pinHitRect: NSRect = .zero
    private var openOfficeHitRect: NSRect = .zero

    override var isFlipped: Bool { false }

    func currentIslandRect() -> NSRect {
        let c = geometry.collapsedRect
        let e = geometry.expandedRect
        let t = max(0, min(1, expandProgress))
        return NSRect(
            x: c.minX + (e.minX - c.minX) * t,
            y: c.minY + (e.minY - c.minY) * t,
            width: c.width + (e.width - c.width) * t,
            height: c.height + (e.height - c.height) * t
        )
    }

    static func islandPath(in rect: NSRect, earRadius: CGFloat, bottomRadius: CGFloat) -> NSBezierPath {
        let er = max(2, min(earRadius, rect.height * 0.48))
        let br = max(4, min(bottomRadius, rect.height * 0.48, rect.width * 0.45))
        let path = NSBezierPath()
        path.move(to: NSPoint(x: rect.minX - er, y: rect.maxY))
        path.line(to: NSPoint(x: rect.maxX + er, y: rect.maxY))
        path.curve(
            to: NSPoint(x: rect.maxX, y: rect.maxY - er),
            controlPoint1: NSPoint(x: rect.maxX + er * 0.42, y: rect.maxY),
            controlPoint2: NSPoint(x: rect.maxX, y: rect.maxY - er * 0.42)
        )
        path.line(to: NSPoint(x: rect.maxX, y: rect.minY + br))
        path.appendArc(
            withCenter: NSPoint(x: rect.maxX - br, y: rect.minY + br),
            radius: br,
            startAngle: 0,
            endAngle: 270,
            clockwise: true
        )
        path.line(to: NSPoint(x: rect.minX + br, y: rect.minY))
        path.appendArc(
            withCenter: NSPoint(x: rect.minX + br, y: rect.minY + br),
            radius: br,
            startAngle: 270,
            endAngle: 180,
            clockwise: true
        )
        path.line(to: NSPoint(x: rect.minX, y: rect.maxY - er))
        path.curve(
            to: NSPoint(x: rect.minX - er, y: rect.maxY),
            controlPoint1: NSPoint(x: rect.minX, y: rect.maxY - er * 0.42),
            controlPoint2: NSPoint(x: rect.minX - er * 0.42, y: rect.maxY)
        )
        path.close()
        return path
    }

    func updateHover(at localPt: NSPoint) {
        var newCard: Int?
        for (idx, pair) in taskHitRects.enumerated() where pair.0.contains(localPt) {
            newCard = idx
            break
        }
        if newCard == nil && !emptyCardHitRect.isEmpty && emptyCardHitRect.contains(localPt) {
            newCard = 0
        }
        let newPin = !pinHitRect.isEmpty && pinHitRect.insetBy(dx: -3, dy: -3).contains(localPt)
        let newOpen = !openOfficeHitRect.isEmpty && openOfficeHitRect.insetBy(dx: -3, dy: -3).contains(localPt)
        if hoveredCardIndex != newCard || hoveredPinButton != newPin || hoveredOpenButton != newOpen {
            hoveredCardIndex = newCard
            hoveredPinButton = newPin
            hoveredOpenButton = newOpen
            needsDisplay = true
        }
    }

    func clearHoverHighlights() {
        if hoveredCardIndex != nil || hoveredPinButton || hoveredOpenButton {
            hoveredCardIndex = nil
            hoveredPinButton = false
            hoveredOpenButton = false
            needsDisplay = true
        }
    }

    override func mouseDown(with event: NSEvent) {
        let pt = convert(event.locationInWindow, from: nil)
        if !pinHitRect.isEmpty && pinHitRect.insetBy(dx: -4, dy: -4).contains(pt) {
            onTogglePin?()
            return
        }
        if !openOfficeHitRect.isEmpty && openOfficeHitRect.insetBy(dx: -4, dy: -4).contains(pt) {
            onSelectTaskItem?("", "")
            return
        }
        for pair in taskHitRects where pair.0.contains(pt) {
            onSelectTaskItem?(pair.1.id, pair.1.kind)
            return
        }
        if currentIslandRect().contains(pt) {
            if let lead = leadCollapsedTasks().first {
                onSelectTaskItem?(lead.id, lead.kind)
            } else {
                onSelectTaskItem?("", "")
            }
        }
    }

    private func leadCollapsedTasks() -> [NotchTaskItem] {
        let running = payload.tasks.filter { $0.bucket == "running" }
        if !running.isEmpty { return running }
        let attention = payload.tasks.filter { $0.bucket == "attention" }
        if !attention.isEmpty { return attention }
        return payload.tasks.filter { $0.bucket == "review" }
    }

    private func collapsedSummaryMode() -> (kind: String, count: Int, secondaryKind: String, secondaryCount: Int) {
        let runTasks = payload.tasks.filter { $0.bucket == "running" }.count
        let attTasks = payload.tasks.filter { $0.bucket == "attention" }.count
        let revTasks = payload.tasks.filter { $0.bucket == "review" }.count
        let runC = max(payload.runningCount, runTasks)
        let attC = max(payload.attentionCount, payload.blockedCount + payload.pendingCount, attTasks)
        let revC = max(payload.reviewCount, revTasks)

        if runC > 0 {
            if attC > 0 { return ("running", runC, "attention", attC) }
            if revC > 0 { return ("running", runC, "review", revC) }
            return ("running", runC, "", 0)
        }
        if attC > 0 {
            if revC > 0 { return ("attention", attC, "review", revC) }
            return ("attention", attC, "", 0)
        }
        if revC > 0 {
            return ("review", revC, "", 0)
        }
        return ("idle", 0, "", 0)
    }

    override func draw(_ dirtyRect: NSRect) {
        NSColor.clear.setFill()
        dirtyRect.fill()

        taskHitRects = []
        emptyCardHitRect = .zero
        pinHitRect = .zero
        openOfficeHitRect = .zero

        let t = max(0, min(1, expandProgress))
        let islandRect = currentIslandRect()
        guard !islandRect.isEmpty else { return }

        let earR: CGFloat = 8.0 + 7.0 * t
        let botR: CGFloat = 11.0 + 13.0 * t
        let path = Self.islandPath(in: islandRect, earRadius: earR, bottomRadius: botR)

        if t > 0.04 {
            NSGraphicsContext.saveGraphicsState()
            let shadow = NSShadow()
            shadow.shadowColor = NSColor.black.withAlphaComponent(0.45 * t)
            shadow.shadowOffset = NSSize(width: 0, height: -5)
            shadow.shadowBlurRadius = 16.0 * t
            shadow.set()
            NSColor.black.setFill()
            path.fill()
            NSGraphicsContext.restoreGraphicsState()

            NSColor(calibratedWhite: 1.0, alpha: 0.10 * t).setStroke()
            path.lineWidth = 0.8
            path.stroke()
        } else {
            NSColor.black.setFill()
            path.fill()
        }

        guard let ctx = NSGraphicsContext.current?.cgContext else { return }
        ctx.saveGState()
        path.addClip()

        if t < 0.34 {
            let colAlpha = max(0, 1.0 - t / 0.28)
            drawCollapsedContent(in: islandRect, alpha: colAlpha)
        }

        if t > 0.20 {
            let expAlpha = min(1.0, (t - 0.20) / 0.45)
            drawExpandedContent(in: islandRect, alpha: expAlpha)
        }

        ctx.restoreGState()
    }

    private func drawCollapsedContent(in rect: NSRect, alpha: CGFloat) {
        let lead = leadCollapsedTasks()
        let mode = collapsedSummaryMode()
        let hwW = geometry.hasPhysicalNotch ? geometry.hardwareNotchWidth : 0

        if hwW > 0 {
            let camLeft = rect.midX - hwW / 2.0
            let camRight = rect.midX + hwW / 2.0
            let leftWing = NSRect(x: rect.minX + 5, y: rect.minY + 3, width: max(24, camLeft - rect.minX - 7), height: rect.height - 5)
            let rightWing = NSRect(x: camRight + 2, y: rect.minY + 3, width: max(24, rect.maxX - camRight - 7), height: rect.height - 5)

            if lead.isEmpty {
                // Option A: Idle state shows CEO Office avatar cleanly on the left wing
                let sz: CGFloat = 23
                let r = NSRect(x: leftWing.midX - sz / 2.0, y: leftWing.midY - sz / 2.0, width: sz, height: sz)
                NotchPixelArt.draw(avatar: payload.ceoAvatar, status: "idle", frameIndex: frameTick, in: r, alpha: alpha)
            } else if lead.count == 1, let only = lead.first {
                let sz: CGFloat = 23
                let r = NSRect(x: leftWing.midX - sz / 2.0, y: leftWing.midY - sz / 2.0, width: sz, height: sz)
                NotchPixelArt.draw(avatar: only.avatarSpec, status: only.status, frameIndex: frameTick, in: r, alpha: alpha)
            } else {
                let sz: CGFloat = 20
                let gap: CGFloat = 3
                let totalW = sz * 2 + gap
                let startX = leftWing.minX + max(1, (leftWing.width - totalW) / 2.0)
                let sy = leftWing.midY - sz / 2.0
                for idx in 0..<2 {
                    let task = lead[idx]
                    let r = NSRect(x: startX + CGFloat(idx) * (sz + gap), y: sy, width: sz, height: sz)
                    NotchPixelArt.draw(avatar: task.avatarSpec, status: task.status, frameIndex: frameTick + idx, in: r, alpha: alpha)
                }
            }
            drawCollapsedStatusWing(in: rightWing, mode: mode, alpha: alpha)
        } else {
            let leftArea = NSRect(x: rect.minX + 10, y: rect.minY + 3, width: rect.width * 0.50, height: rect.height - 5)
            let rightArea = NSRect(x: leftArea.maxX + 4, y: rect.minY + 3, width: rect.maxX - leftArea.maxX - 14, height: rect.height - 5)
            if lead.isEmpty {
                let sz: CGFloat = 22
                let r = NSRect(x: leftArea.minX + 6, y: leftArea.midY - sz / 2.0, width: sz, height: sz)
                NotchPixelArt.draw(avatar: payload.ceoAvatar, status: "idle", frameIndex: frameTick, in: r, alpha: alpha)
            } else {
                let vis = Array(lead.prefix(3))
                let sz: CGFloat = 20
                let gap: CGFloat = 4
                var curX = leftArea.minX + 4
                for (idx, task) in vis.enumerated() {
                    let r = NSRect(x: curX, y: leftArea.midY - sz / 2.0, width: sz, height: sz)
                    NotchPixelArt.draw(avatar: task.avatarSpec, status: task.status, frameIndex: frameTick + idx, in: r, alpha: alpha)
                    curX += sz + gap
                }
            }
            drawCollapsedStatusWing(in: rightArea, mode: mode, alpha: alpha)
        }
    }

    private func drawCollapsedStatusWing(
        in rect: NSRect,
        mode: (kind: String, count: Int, secondaryKind: String, secondaryCount: Int),
        alpha: CGFloat
    ) {
        if mode.kind == "idle" {
            // Option A: Idle state renders a calm soft emerald status dot with NO misleading number
            let pulseAlpha: CGFloat = (frameTick % 4 < 2) ? 0.85 : 0.62
            let glowR: CGFloat = 6.0
            let dotR: CGFloat = 3.4
            let cx = rect.midX
            let cy = rect.midY
            NSColor(calibratedRed: 0.20, green: 0.84, blue: 0.56, alpha: 0.22 * pulseAlpha * alpha).setFill()
            NSBezierPath(ovalIn: NSRect(x: cx - glowR, y: cy - glowR, width: glowR * 2, height: glowR * 2)).fill()
            NSColor(calibratedRed: 0.20, green: 0.86, blue: 0.58, alpha: pulseAlpha * alpha).setFill()
            NSBezierPath(ovalIn: NSRect(x: cx - dotR, y: cy - dotR, width: dotR * 2, height: dotR * 2)).fill()
            return
        }

        let primaryCol: NSColor
        switch mode.kind {
        case "running": primaryCol = NSColor(calibratedRed: 0.24, green: 0.84, blue: 0.98, alpha: alpha)
        case "attention": primaryCol = NSColor(calibratedRed: 0.98, green: 0.72, blue: 0.20, alpha: alpha)
        default: primaryCol = NSColor(calibratedRed: 0.20, green: 0.86, blue: 0.60, alpha: alpha)
        }

        let countText = "\(mode.count)"
        let font = NSFont.monospacedDigitSystemFont(ofSize: 10.5, weight: .bold)
        let attrs: [NSAttributedString.Key: Any] = [.font: font, .foregroundColor: NSColor(calibratedWhite: 0.95, alpha: alpha)]
        let txtSz = NSString(string: countText).size(withAttributes: attrs)

        let secCol: NSColor = mode.secondaryKind == "attention"
            ? NSColor(calibratedRed: 0.98, green: 0.72, blue: 0.20, alpha: alpha)
            : NSColor(calibratedRed: 0.20, green: 0.86, blue: 0.60, alpha: alpha)
        let secText = mode.secondaryCount > 0 ? "\(mode.secondaryCount)" : ""
        let secFont = NSFont.monospacedDigitSystemFont(ofSize: 9.0, weight: .bold)
        let secAttrs: [NSAttributedString.Key: Any] = [.font: secFont, .foregroundColor: secCol]
        let secTxtSz = secText.isEmpty ? .zero : NSString(string: secText).size(withAttributes: secAttrs)

        let badgeSz: CGFloat = 13.0
        let gap: CGFloat = 4.0
        var totalW = badgeSz + gap + txtSz.width
        let secBlockW: CGFloat = secText.isEmpty ? 0 : (5.0 + 5.0 + 2.0 + secTxtSz.width)
        let includeSec = !secText.isEmpty && (totalW + secBlockW + 4.0 <= rect.width)
        if includeSec { totalW += secBlockW }

        let startX = rect.minX + max(2.0, (rect.width - totalW) / 2.0)
        let cy = rect.midY
        let center = NSPoint(x: startX + badgeSz / 2.0, y: cy)
        let ringR: CGFloat = 5.4

        if mode.kind == "running" {
            let track = NSBezierPath(ovalIn: NSRect(x: center.x - ringR, y: center.y - ringR, width: ringR * 2, height: ringR * 2))
            NSColor(calibratedWhite: 1.0, alpha: 0.16 * alpha).setStroke()
            track.lineWidth = 1.9
            track.stroke()

            let startDeg = CGFloat(90) - ringPhase * 360.0
            let arc = NSBezierPath()
            arc.appendArc(withCenter: center, radius: ringR, startAngle: startDeg, endAngle: startDeg - 140, clockwise: true)
            primaryCol.setStroke()
            arc.lineWidth = 2.0
            arc.lineCapStyle = .round
            arc.stroke()
        } else if mode.kind == "attention" {
            primaryCol.withAlphaComponent(0.22 * alpha).setFill()
            NSBezierPath(ovalIn: NSRect(x: center.x - 6.0, y: center.y - 6.0, width: 12.0, height: 12.0)).fill()
            primaryCol.setStroke()
            let ring = NSBezierPath(ovalIn: NSRect(x: center.x - 5.5, y: center.y - 5.5, width: 11.0, height: 11.0))
            ring.lineWidth = 1.3
            ring.stroke()

            let bangFont = NSFont.systemFont(ofSize: 8.5, weight: .heavy)
            let bangStr = NSString(string: "!")
            let bSz = bangStr.size(withAttributes: [.font: bangFont])
            bangStr.draw(
                at: NSPoint(x: center.x - bSz.width / 2.0, y: center.y - bSz.height / 2.0 - 0.3),
                withAttributes: [.font: bangFont, .foregroundColor: primaryCol]
            )
        } else {
            primaryCol.withAlphaComponent(0.20 * alpha).setFill()
            NSBezierPath(ovalIn: NSRect(x: center.x - 6.0, y: center.y - 6.0, width: 12.0, height: 12.0)).fill()
            let check = NSBezierPath()
            check.move(to: NSPoint(x: center.x - 3.0, y: center.y - 0.2))
            check.line(to: NSPoint(x: center.x - 0.6, y: center.y - 2.6))
            check.line(to: NSPoint(x: center.x + 3.4, y: center.y + 2.6))
            primaryCol.setStroke()
            check.lineWidth = 1.7
            check.lineCapStyle = .round
            check.lineJoinStyle = .round
            check.stroke()
        }

        let txtX = startX + badgeSz + gap
        NSString(string: countText).draw(at: NSPoint(x: txtX, y: cy - txtSz.height / 2.0), withAttributes: attrs)

        if includeSec {
            let dotX = txtX + txtSz.width + 5.0
            secCol.setFill()
            NSBezierPath(ovalIn: NSRect(x: dotX, y: cy - 2.4, width: 4.8, height: 4.8)).fill()
            NSString(string: secText).draw(
                at: NSPoint(x: dotX + 6.8, y: cy - secTxtSz.height / 2.0),
                withAttributes: secAttrs
            )
        }
    }

    private func drawExpandedContent(in rect: NSRect, alpha: CGFloat) {
        let headerH = max(32, geometry.collapsedRect.height - 1)
        let headerY = rect.maxY - headerH
        let hwW = geometry.hasPhysicalNotch ? geometry.hardwareNotchWidth : 0
        let camLeft = hwW > 0 ? (rect.midX - hwW / 2.0) : (rect.midX - 18)
        let camRight = hwW > 0 ? (rect.midX + hwW / 2.0) : (rect.midX + 18)

        // Top-left header wing (strictly clear of physical camera notch)
        let leftHeader = NSRect(x: rect.minX + 14, y: headerY, width: max(48, camLeft - rect.minX - 18), height: headerH)
        let titleAttrs: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 12.0, weight: .semibold),
            .foregroundColor: NSColor(calibratedWhite: 0.96, alpha: alpha),
        ]
        let brandStr = NSString(string: "Veeco")
        let brandSz = brandStr.size(withAttributes: titleAttrs)
        brandStr.draw(at: NSPoint(x: leftHeader.minX, y: leftHeader.midY - brandSz.height / 2.0), withAttributes: titleAttrs)

        let runC = max(payload.runningCount, payload.tasks.filter { $0.bucket == "running" }.count)
        let attC = max(payload.attentionCount, payload.tasks.filter { $0.bucket == "attention" }.count)
        let revC = max(payload.reviewCount, payload.tasks.filter { $0.bucket == "review" }.count)

        let sumAttrs: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 10.0, weight: .medium),
            .foregroundColor: NSColor(calibratedWhite: 0.72, alpha: alpha),
        ]
        var curSumX = leftHeader.minX + brandSz.width + 7.0
        var segments: [(NSColor, String)] = []
        if runC > 0 { segments.append((NSColor(calibratedRed: 0.24, green: 0.84, blue: 0.98, alpha: alpha), "\(runC)进行")) }
        if attC > 0 { segments.append((NSColor(calibratedRed: 0.98, green: 0.72, blue: 0.20, alpha: alpha), "\(attC)确认")) }
        if revC > 0 { segments.append((NSColor(calibratedRed: 0.20, green: 0.86, blue: 0.60, alpha: alpha), "\(revC)验收")) }
        if segments.isEmpty {
            segments.append((NSColor(calibratedRed: 0.20, green: 0.84, blue: 0.56, alpha: alpha), "空闲"))
        }
        for (dotCol, label) in segments {
            let sStr = NSString(string: label)
            let sSz = sStr.size(withAttributes: sumAttrs)
            if curSumX + 7.0 + sSz.width > leftHeader.maxX { break }
            dotCol.setFill()
            NSBezierPath(ovalIn: NSRect(x: curSumX, y: leftHeader.midY - 2.5, width: 5.0, height: 5.0)).fill()
            sStr.draw(at: NSPoint(x: curSumX + 7.0, y: leftHeader.midY - sSz.height / 2.0), withAttributes: sumAttrs)
            curSumX += 7.0 + sSz.width + 6.0
        }

        // Top-right header wing: [工作台] button + Pin/Lock button
        let rightHeader = NSRect(x: camRight + 6, y: headerY, width: max(60, rect.maxX - camRight - 20), height: headerH)
        let pinW: CGFloat = 24
        let pinH: CGFloat = 22
        let pinR = NSRect(x: rightHeader.maxX - pinW, y: rightHeader.midY - pinH / 2.0, width: pinW, height: pinH)
        pinHitRect = pinR
        let pinBg: NSColor
        if isPinned {
            pinBg = NSColor(calibratedRed: 0.06, green: 0.73, blue: 0.51, alpha: (hoveredPinButton ? 0.34 : 0.24) * alpha)
        } else {
            pinBg = NSColor(calibratedWhite: 1.0, alpha: (hoveredPinButton ? 0.18 : 0.10) * alpha)
        }
        pinBg.setFill()
        NSBezierPath(roundedRect: pinR, xRadius: 7, yRadius: 7).fill()
        drawPadlockIcon(in: pinR, locked: isPinned, alpha: alpha)

        let openW: CGFloat = 52
        let openH: CGFloat = 22
        let openR = NSRect(x: pinR.minX - 6 - openW, y: rightHeader.midY - openH / 2.0, width: openW, height: openH)
        if openR.minX >= rightHeader.minX {
            openOfficeHitRect = openR
            NSColor(calibratedWhite: 1.0, alpha: (hoveredOpenButton ? 0.18 : 0.10) * alpha).setFill()
            NSBezierPath(roundedRect: openR, xRadius: 7, yRadius: 7).fill()
            let openAttrs: [NSAttributedString.Key: Any] = [
                .font: NSFont.systemFont(ofSize: 10.5, weight: .medium),
                .foregroundColor: NSColor(calibratedWhite: 0.92, alpha: alpha),
            ]
            let openStr = NSString(string: "工作台")
            let openSz = openStr.size(withAttributes: openAttrs)
            openStr.draw(
                at: NSPoint(x: openR.midX - openSz.width / 2.0, y: openR.midY - openSz.height / 2.0),
                withAttributes: openAttrs
            )
        }

        // Main Task List tray
        let footerH: CGFloat = 22
        let trayRect = NSRect(
            x: rect.minX + 14,
            y: rect.minY + footerH + 4,
            width: rect.width - 28,
            height: max(56, headerY - (rect.minY + footerH + 8))
        )

        let visibleTasks = Array(payload.tasks.prefix(4))
        if visibleTasks.isEmpty {
            drawEmptyIdleCard(in: trayRect, alpha: alpha)
        } else {
            var curTopY = trayRect.maxY
            var curBucket = ""
            let rowH: CGFloat = 42.0
            let rowGap: CGFloat = 5.0
            let secH: CGFloat = 16.0

            for (idx, item) in visibleTasks.enumerated() {
                if item.bucket != curBucket {
                    curBucket = item.bucket
                    if curTopY - secH < trayRect.minY { break }
                    let secRect = NSRect(x: trayRect.minX, y: curTopY - secH, width: trayRect.width, height: secH)
                    drawSectionHeader(bucket: curBucket, in: secRect, alpha: alpha)
                    curTopY -= secH + 2.0
                }
                if curTopY - rowH < trayRect.minY - 2.0 { break }
                let rRect = NSRect(x: trayRect.minX, y: curTopY - rowH, width: trayRect.width, height: rowH)
                taskHitRects.append((rRect, item))
                drawTaskRow(item, in: rRect, index: idx, hovered: hoveredCardIndex == idx, alpha: alpha)
                curTopY -= rowH + rowGap
            }
        }

        // Bottom micro-footer
        let footRect = NSRect(x: rect.minX + 16, y: rect.minY + 5, width: rect.width - 32, height: 15)
        let extraCount = max(0, payload.tasks.count - visibleTasks.count)
        let leftFoot: String
        if extraCount > 0 {
            leftFoot = "还有 \(extraCount) 项 · 点任务直达或打开工作台"
        } else if payload.tasks.isEmpty {
            leftFoot = payload.requiresAgentSetup ? "请先在工作台开启本机 Agent" : "点击卡片进入工作台或直接派活"
        } else {
            leftFoot = "点击任意任务直接跳转处理"
        }
        let rightFoot = isPinned ? "已固定展开" : "移开自动收起"
        let footAttrs: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 9.5, weight: .regular),
            .foregroundColor: NSColor(calibratedWhite: 0.54, alpha: alpha),
        ]
        NSString(string: leftFoot).draw(at: NSPoint(x: footRect.minX, y: footRect.minY), withAttributes: footAttrs)
        let rfStr = NSString(string: rightFoot)
        let rfSz = rfStr.size(withAttributes: footAttrs)
        rfStr.draw(at: NSPoint(x: footRect.maxX - rfSz.width, y: footRect.minY), withAttributes: footAttrs)
    }

    private func drawSectionHeader(bucket: String, in rect: NSRect, alpha: CGFloat) {
        let (title, dotCol): (String, NSColor)
        switch bucket {
        case "running":
            title = "进行中"
            dotCol = NSColor(calibratedRed: 0.24, green: 0.84, blue: 0.98, alpha: alpha)
        case "attention":
            title = "待确认"
            dotCol = NSColor(calibratedRed: 0.98, green: 0.72, blue: 0.20, alpha: alpha)
        default:
            title = "已完成 · 待验收"
            dotCol = NSColor(calibratedRed: 0.20, green: 0.86, blue: 0.60, alpha: alpha)
        }
        dotCol.setFill()
        NSBezierPath(ovalIn: NSRect(x: rect.minX + 3, y: rect.midY - 2.5, width: 5.0, height: 5.0)).fill()

        let attrs: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 9.5, weight: .semibold),
            .foregroundColor: NSColor(calibratedWhite: 0.68, alpha: alpha),
        ]
        let s = NSString(string: title)
        let sz = s.size(withAttributes: attrs)
        s.draw(at: NSPoint(x: rect.minX + 12, y: rect.midY - sz.height / 2.0), withAttributes: attrs)
    }

    private func drawTaskRow(_ item: NotchTaskItem, in rect: NSRect, index: Int, hovered: Bool, alpha: CGFloat) {
        let cardPath = NSBezierPath(roundedRect: rect, xRadius: 10, yRadius: 10)
        NSColor(calibratedRed: hovered ? 0.13 : 0.085, green: hovered ? 0.145 : 0.095, blue: hovered ? 0.19 : 0.125, alpha: alpha).setFill()
        cardPath.fill()
        NSColor(calibratedWhite: 1.0, alpha: (hovered ? 0.22 : 0.085) * alpha).setStroke()
        cardPath.lineWidth = 0.8
        cardPath.stroke()

        let accentCol: NSColor
        let pillLabel: String
        switch item.status {
        case "blocked":
            accentCol = NSColor(calibratedRed: 0.98, green: 0.72, blue: 0.22, alpha: alpha)
            pillLabel = "需确认"
        case "pending":
            accentCol = NSColor(calibratedRed: 0.98, green: 0.72, blue: 0.22, alpha: alpha)
            pillLabel = "待拍板"
        case "review", "done":
            accentCol = NSColor(calibratedRed: 0.20, green: 0.86, blue: 0.60, alpha: alpha)
            pillLabel = "待验收"
        case "queued":
            accentCol = NSColor(calibratedRed: 0.24, green: 0.84, blue: 0.98, alpha: alpha)
            pillLabel = "排队中"
        default:
            accentCol = NSColor(calibratedRed: 0.24, green: 0.84, blue: 0.98, alpha: alpha)
            let dur = formatElapsed(item.elapsedSec)
            pillLabel = dur.isEmpty ? "执行中" : "执行中 \(dur)"
        }

        // Left 3px accent strip inside card
        accentCol.setFill()
        let barRect = NSRect(x: rect.minX + 4, y: rect.minY + 8, width: 3.0, height: rect.height - 16)
        NSBezierPath(roundedRect: barRect, xRadius: 1.5, yRadius: 1.5).fill()

        // 26x26 Office character sprite
        let avatarSz: CGFloat = 26
        let avatarRect = NSRect(x: barRect.maxX + 6, y: rect.midY - avatarSz / 2.0, width: avatarSz, height: avatarSz)
        NotchPixelArt.draw(avatar: item.avatarSpec, status: item.status, frameIndex: frameTick + index, in: avatarRect, alpha: alpha, showShadow: true)

        // Right pill + chevron
        let pillFont = NSFont.systemFont(ofSize: 9.5, weight: .semibold)
        let pillTextAttrs: [NSAttributedString.Key: Any] = [.font: pillFont, .foregroundColor: accentCol]
        let pillTxtSz = NSString(string: pillLabel).size(withAttributes: pillTextAttrs)
        let pillW = pillTxtSz.width + 12.0
        let pillH: CGFloat = 18.0
        let chevW: CGFloat = 10.0
        let pillRect = NSRect(x: rect.maxX - 8 - chevW - 4 - pillW, y: rect.midY - pillH / 2.0, width: pillW, height: pillH)
        accentCol.withAlphaComponent(0.16 * alpha).setFill()
        NSBezierPath(roundedRect: pillRect, xRadius: 6, yRadius: 6).fill()
        NSString(string: pillLabel).draw(
            at: NSPoint(x: pillRect.midX - pillTxtSz.width / 2.0, y: pillRect.midY - pillTxtSz.height / 2.0),
            withAttributes: pillTextAttrs
        )

        let chevAttrs: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 12.0, weight: .semibold),
            .foregroundColor: NSColor(calibratedWhite: hovered ? 0.90 : 0.48, alpha: alpha),
        ]
        let chevStr = NSString(string: "›")
        let chevSz = chevStr.size(withAttributes: chevAttrs)
        chevStr.draw(at: NSPoint(x: rect.maxX - 13, y: rect.midY - chevSz.height / 2.0), withAttributes: chevAttrs)

        // Title + meta/activity lines
        let textX = avatarRect.maxX + 8
        let textW = max(40, pillRect.minX - 8 - textX)
        let titleAttrs: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 11.0, weight: .semibold),
            .foregroundColor: NSColor(calibratedWhite: 0.96, alpha: alpha),
        ]
        NSString(string: item.title).draw(
            with: NSRect(x: textX, y: rect.midY + 2, width: textW, height: 14),
            options: [.usesLineFragmentOrigin, .truncatesLastVisibleLine],
            attributes: titleAttrs
        )

        let metaPrefix = item.lineLabel.isEmpty ? item.agentLabel : "\(item.agentLabel) · \(item.lineLabel)"
        let subLine = item.activity.isEmpty ? metaPrefix : "\(metaPrefix) · \(item.activity)"
        let subAttrs: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 9.5, weight: .regular),
            .foregroundColor: NSColor(calibratedWhite: 0.62, alpha: alpha),
        ]
        NSString(string: subLine).draw(
            with: NSRect(x: textX, y: rect.midY - 14, width: textW, height: 13),
            options: [.usesLineFragmentOrigin, .truncatesLastVisibleLine],
            attributes: subAttrs
        )
    }

    private func drawEmptyIdleCard(in rect: NSRect, alpha: CGFloat) {
        let hovered = hoveredCardIndex == 0
        emptyCardHitRect = rect
        let cardPath = NSBezierPath(roundedRect: rect, xRadius: 12, yRadius: 12)
        NSColor(calibratedRed: hovered ? 0.12 : 0.085, green: hovered ? 0.135 : 0.095, blue: hovered ? 0.18 : 0.125, alpha: alpha).setFill()
        cardPath.fill()
        NSColor(calibratedWhite: 1.0, alpha: (hovered ? 0.20 : 0.08) * alpha).setStroke()
        cardPath.lineWidth = 0.8
        cardPath.stroke()

        let petRect = NSRect(x: rect.minX + 16, y: rect.midY - 17, width: 34, height: 34)
        NotchPixelArt.draw(avatar: payload.ceoAvatar, status: "idle", frameIndex: frameTick, in: petRect, alpha: alpha, showShadow: true)

        let titleText = payload.requiresAgentSetup ? "尚未启用本机 Agent" : "当前任务全部清空"
        let subText = payload.requiresAgentSetup
            ? "点击打开工作台开启 Codex / Claude / Antigravity 开关"
            : "暂无进行中、待确认或待验收任务 · 点击打开工作台"

        let titleAttrs: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 12.0, weight: .semibold),
            .foregroundColor: NSColor(calibratedWhite: 0.96, alpha: alpha),
        ]
        let subAttrs: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 10.5, weight: .regular),
            .foregroundColor: NSColor(calibratedWhite: 0.64, alpha: alpha),
        ]
        NSString(string: titleText).draw(at: NSPoint(x: petRect.maxX + 14, y: rect.midY + 3), withAttributes: titleAttrs)
        NSString(string: subText).draw(at: NSPoint(x: petRect.maxX + 14, y: rect.midY - 15), withAttributes: subAttrs)
    }

    private func drawPadlockIcon(in rect: NSRect, locked: Bool, alpha: CGFloat) {
        let ink = locked
            ? NSColor(calibratedRed: 0.34, green: 0.92, blue: 0.68, alpha: alpha)
            : NSColor(calibratedWhite: 0.84, alpha: alpha)
        ink.setStroke()
        ink.setFill()

        let cx = rect.midX
        let cy = rect.midY
        let body = NSRect(x: cx - 4.2, y: cy - 4.8, width: 8.4, height: 6.2)
        NSBezierPath(roundedRect: body, xRadius: 1.5, yRadius: 1.5).fill()

        let shackle = NSBezierPath()
        let shift: CGFloat = locked ? 0 : 1.8
        shackle.appendArc(
            withCenter: NSPoint(x: cx + shift, y: cy + 1.4),
            radius: 2.7,
            startAngle: 0,
            endAngle: 180,
            clockwise: false
        )
        shackle.lineWidth = 1.4
        shackle.lineCapStyle = .round
        shackle.stroke()
    }

    private func formatElapsed(_ sec: Int) -> String {
        if sec <= 0 { return "" }
        if sec < 60 { return "\(sec)s" }
        return "\(sec / 60)m"
    }
}

@MainActor
final class NotchPetController {
    private var panel: NotchPetPanel?
    private var contentView: NotchPetView?
    private var pollTimer: Timer?
    private var animTimer: Timer?
    private var morphTimer: Timer?
    private var hoverDwellTimer: Timer?
    private var collapseGraceTimer: Timer?
    private var autoBubbleTimer: Timer?
    private var globalMoveMonitor: Any?
    private var localMoveMonitor: Any?

    private var baseURL = URL(string: "http://127.0.0.1:8765")!
    private var hasInitialSnapshot = false
    private var seenAttentionStates: [String: String] = [:]
    private var currentGeometry = NotchGeometry(
        hasPhysicalNotch: false,
        windowFrame: NSRect(x: 0, y: 0, width: 520, height: 320),
        hardwareNotchWidth: 0,
        collapsedRect: NSRect(x: 152, y: 290, width: 216, height: 30),
        expandedRect: NSRect(x: 26, y: 152, width: 468, height: 168),
        capsuleRect: NSRect(x: 152, y: 290, width: 216, height: 30),
        barHeight: 30,
        expandedHeight: 168
    )

    private var isHoverExpanded = false
    private var isPinned = false
    private var hasAutoBubble = false
    private var suppressHoverUntil: Date = .distantPast
    private var expandProgress: CGFloat = 0
    private var targetProgress: CGFloat = 0

    private(set) var isEnabled: Bool = true
    private(set) var isAutoExpandEnabled: Bool = true
    var onSelectTask: ((String, String) -> Void)?
    var onEnabledChanged: ((Bool) -> Void)?
    var onAutoExpandChanged: ((Bool) -> Void)?

    init() {
        NotificationCenter.default.addObserver(
            forName: NSApplication.didChangeScreenParametersNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            Task { @MainActor in
                self?.relayoutFrame()
            }
        }
    }

    static func computeGeometry(
        screenFrame: NSRect,
        safeTopInset: CGFloat,
        auxLeft: NSRect,
        auxRight: NSRect,
        agentCount: Int,
        expanded: Bool,
        taskRowCount: Int = 0,
        bucketCount: Int = 0
    ) -> NotchGeometry {
        let stageW: CGFloat = min(520, max(360, screenFrame.width - 16))
        let stageH: CGFloat = 330
        let hasNotch = safeTopInset >= 20

        let rawHwW = (!auxLeft.isEmpty && !auxRight.isEmpty && auxRight.minX > auxLeft.maxX)
            ? (auxRight.minX - auxLeft.maxX)
            : 185
        let hwW: CGFloat = hasNotch ? min(220, max(160, rawHwW)) : 0
        let centerScreenX = (hasNotch && !auxLeft.isEmpty && !auxRight.isEmpty && auxRight.minX > auxLeft.maxX)
            ? (auxLeft.maxX + auxRight.minX) / 2.0
            : screenFrame.midX

        let winX = min(max(screenFrame.minX + 4, round(centerScreenX - stageW / 2.0)), screenFrame.maxX - stageW - 4)
        let winY = screenFrame.maxY - stageH
        let windowFrame = NSRect(x: winX, y: winY, width: stageW, height: stageH)
        let localCenterX = centerScreenX - winX

        let wingW: CGFloat = 60
        let colW: CGFloat = hasNotch ? min(stageW - 32, hwW + wingW * 2.0) : min(stageW - 32, 224)
        let colH: CGFloat = hasNotch ? (max(32, safeTopInset) + 1.0) : 30.0
        let collapsedRect = NSRect(
            x: localCenterX - colW / 2.0,
            y: stageH - colH,
            width: colW,
            height: colH
        )

        let visRows = min(4, max(0, taskRowCount))
        let visBuckets = min(3, max(0, bucketCount))
        let bodyH: CGFloat
        if visRows == 0 {
            bodyH = 122.0
        } else {
            bodyH = CGFloat(visBuckets) * 18.0 + CGFloat(visRows) * 42.0 + CGFloat(max(0, visRows - 1)) * 5.0 + 30.0
        }
        let expW: CGFloat = min(468, stageW - 36)
        let baseHeader: CGFloat = hasNotch ? max(32, safeTopInset) : 32.0
        let expH: CGFloat = min(stageH - 6.0, max(154.0, baseHeader + bodyH))
        let expandedRect = NSRect(
            x: localCenterX - expW / 2.0,
            y: stageH - expH,
            width: expW,
            height: expH
        )

        return NotchGeometry(
            hasPhysicalNotch: hasNotch,
            windowFrame: windowFrame,
            hardwareNotchWidth: hwW,
            collapsedRect: collapsedRect,
            expandedRect: expandedRect,
            capsuleRect: collapsedRect,
            barHeight: colH,
            expandedHeight: expH
        )
    }

    func start(baseURL: URL) {
        self.baseURL = baseURL
        ensurePanel()
        installMouseMonitors()
        fetchStatus()
        pollTimer?.invalidate()
        pollTimer = Timer.scheduledTimer(withTimeInterval: 2.0, repeats: true) { [weak self] _ in
            Task { @MainActor in
                self?.fetchStatus()
            }
        }
        animTimer?.invalidate()
        animTimer = Timer.scheduledTimer(withTimeInterval: 0.12, repeats: true) { [weak self] _ in
            Task { @MainActor in
                guard let self, self.isEnabled, let cv = self.contentView else { return }
                cv.ringPhase = (cv.ringPhase + 0.075).truncatingRemainder(dividingBy: 1.0)
                if Int((cv.ringPhase * 100).rounded()) % 30 == 0 {
                    cv.frameTick = (cv.frameTick + 1) % 64
                }
                let hasRunning = cv.payload.runningCount > 0 || cv.payload.tasks.contains(where: { $0.bucket == "running" })
                if hasRunning || cv.frameTick % 4 == 0 {
                    cv.needsDisplay = true
                }
            }
        }
    }

    func stop() {
        pollTimer?.invalidate()
        pollTimer = nil
        animTimer?.invalidate()
        animTimer = nil
        morphTimer?.invalidate()
        morphTimer = nil
        hoverDwellTimer?.invalidate()
        hoverDwellTimer = nil
        collapseGraceTimer?.invalidate()
        collapseGraceTimer = nil
        autoBubbleTimer?.invalidate()
        autoBubbleTimer = nil
        removeMouseMonitors()
        panel?.orderOut(nil)
    }

    func setEnabled(_ enabled: Bool, syncBackend: Bool = false) {
        isEnabled = enabled
        onEnabledChanged?(enabled)
        if !enabled {
            isHoverExpanded = false
            isPinned = false
            hasAutoBubble = false
            hoverDwellTimer?.invalidate()
            collapseGraceTimer?.invalidate()
            morphTimer?.invalidate()
            expandProgress = 0
            targetProgress = 0
            panel?.ignoresMouseEvents = true
            panel?.orderOut(nil)
        } else {
            ensurePanel()
            installMouseMonitors()
            relayoutFrame()
            panel?.orderFrontRegardless()
            fetchStatus()
        }
        if syncBackend {
            let url = baseURL.appendingPathComponent("api/notch/config")
            var req = URLRequest(url: url, timeoutInterval: 2.0)
            req.httpMethod = "POST"
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try? JSONSerialization.data(withJSONObject: ["enabled": enabled])
            URLSession.shared.dataTask(with: req) { _, _, _ in }.resume()
        }
    }

    func setAutoExpand(_ autoExpand: Bool, syncBackend: Bool = false) {
        isAutoExpandEnabled = autoExpand
        onAutoExpandChanged?(autoExpand)
        if !autoExpand && hasAutoBubble {
            hasAutoBubble = false
            autoBubbleTimer?.invalidate()
            autoBubbleTimer = nil
            updateExpansionTarget()
        }
        if syncBackend {
            let url = baseURL.appendingPathComponent("api/notch/config")
            var req = URLRequest(url: url, timeoutInterval: 2.0)
            req.httpMethod = "POST"
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try? JSONSerialization.data(withJSONObject: ["auto_expand": autoExpand])
            URLSession.shared.dataTask(with: req) { _, _, _ in }.resume()
        }
    }

    private func ensurePanel() {
        if panel != nil { return }
        let geo = computeCurrentGeometry()
        currentGeometry = geo
        let p = NotchPetPanel(
            contentRect: geo.windowFrame,
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )
        p.isOpaque = false
        p.backgroundColor = .clear
        p.hasShadow = false
        let levelVal = Int(CGWindowLevelForKey(.popUpMenuWindow)) + 1
        p.level = NSWindow.Level(rawValue: levelVal)
        p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        p.acceptsMouseMovedEvents = true
        p.ignoresMouseEvents = true

        let cv = NotchPetView(frame: NSRect(origin: .zero, size: geo.windowFrame.size))
        cv.geometry = geo
        cv.onSelectTaskItem = { [weak self] itemId, itemKind in
            if let self {
                self.markItemSeen(itemId: itemId, itemKind: itemKind)
                if !self.isPinned {
                    self.isHoverExpanded = false
                    self.hasAutoBubble = false
                    self.suppressHoverUntil = Date().addingTimeInterval(0.8)
                    self.updateExpansionTarget()
                }
            }
            self?.onSelectTask?(itemId, itemKind)
        }
        cv.onTogglePin = { [weak self] in
            guard let self else { return }
            self.isPinned.toggle()
            self.contentView?.isPinned = self.isPinned
            self.contentView?.needsDisplay = true
            self.updateExpansionTarget()
        }
        p.contentView = cv
        panel = p
        contentView = cv
        if isEnabled {
            p.orderFrontRegardless()
        }
    }

    private func installMouseMonitors() {
        if globalMoveMonitor == nil {
            globalMoveMonitor = NSEvent.addGlobalMonitorForEvents(matching: [.mouseMoved]) { [weak self] _ in
                Task { @MainActor [weak self] in
                    self?.evaluatePointerLocation()
                }
            }
        }
        if localMoveMonitor == nil {
            localMoveMonitor = NSEvent.addLocalMonitorForEvents(matching: [.mouseMoved]) { [weak self] ev in
                Task { @MainActor [weak self] in
                    self?.evaluatePointerLocation()
                }
                return ev
            }
        }
    }

    private func removeMouseMonitors() {
        if let g = globalMoveMonitor {
            NSEvent.removeMonitor(g)
            globalMoveMonitor = nil
        }
        if let l = localMoveMonitor {
            NSEvent.removeMonitor(l)
            localMoveMonitor = nil
        }
    }

    private func evaluatePointerLocation() {
        guard isEnabled, let p = panel, let cv = contentView, p.isVisible else { return }
        let mousePt = NSEvent.mouseLocation
        let localPt = NSPoint(x: mousePt.x - p.frame.minX, y: mousePt.y - p.frame.minY)
        let islandLocal = cv.currentIslandRect()
        let hitRect = expandProgress < 0.15 ? islandLocal.insetBy(dx: -8, dy: -6) : islandLocal.insetBy(dx: -6, dy: -6)
        let inside = hitRect.contains(localPt)

        if inside {
            p.ignoresMouseEvents = false
            collapseGraceTimer?.invalidate()
            collapseGraceTimer = nil
            cv.updateHover(at: localPt)
            if Date() < suppressHoverUntil {
                return
            }
            if !isHoverExpanded && hoverDwellTimer == nil {
                if expandProgress > 0.15 {
                    isHoverExpanded = true
                    updateExpansionTarget()
                } else {
                    hoverDwellTimer = Timer.scheduledTimer(withTimeInterval: 0.075, repeats: false) { [weak self] _ in
                        Task { @MainActor [weak self] in
                            self?.hoverDwellTimer = nil
                            guard let self, self.isEnabled, let pnl = self.panel, let view = self.contentView else { return }
                            let pt = NSEvent.mouseLocation
                            let lp = NSPoint(x: pt.x - pnl.frame.minX, y: pt.y - pnl.frame.minY)
                            if view.currentIslandRect().insetBy(dx: -8, dy: -6).contains(lp) {
                                self.isHoverExpanded = true
                                self.updateExpansionTarget()
                            }
                        }
                    }
                }
            }
        } else {
            p.ignoresMouseEvents = true
            hoverDwellTimer?.invalidate()
            hoverDwellTimer = nil
            cv.clearHoverHighlights()
            suppressHoverUntil = min(suppressHoverUntil, Date().addingTimeInterval(0.14))
            if isHoverExpanded && collapseGraceTimer == nil {
                collapseGraceTimer = Timer.scheduledTimer(withTimeInterval: 0.22, repeats: false) { [weak self] _ in
                    Task { @MainActor [weak self] in
                        self?.collapseGraceTimer = nil
                        self?.isHoverExpanded = false
                        self?.hasAutoBubble = false
                        self?.updateExpansionTarget()
                    }
                }
            }
        }
    }

    private func updateExpansionTarget() {
        let nextTarget: CGFloat = (isHoverExpanded || isPinned || hasAutoBubble) ? 1.0 : 0.0
        guard abs(nextTarget - targetProgress) > 0.001 else { return }
        targetProgress = nextTarget
        startMorphAnimationIfNeeded()
    }

    private func startMorphAnimationIfNeeded() {
        if morphTimer != nil { return }
        morphTimer = Timer.scheduledTimer(withTimeInterval: 1.0 / 60.0, repeats: true) { [weak self] _ in
            Task { @MainActor [weak self] in
                self?.stepMorphAnimation()
            }
        }
    }

    private func stepMorphAnimation() {
        let diff = targetProgress - expandProgress
        if abs(diff) <= 0.012 {
            expandProgress = targetProgress
            contentView?.expandProgress = expandProgress
            contentView?.needsDisplay = true
            morphTimer?.invalidate()
            morphTimer = nil
            return
        }
        let speed: CGFloat = targetProgress > expandProgress ? 0.24 : 0.20
        expandProgress += diff * speed
        contentView?.expandProgress = expandProgress
        contentView?.needsDisplay = true
    }

    private func activeScreen() -> NSScreen? {
        if let notched = NSScreen.screens.first(where: { $0.safeAreaInsets.top >= 20 }) {
            return notched
        }
        return NSScreen.main ?? NSScreen.screens.first
    }

    private func computeCurrentGeometry() -> NotchGeometry {
        let screen = activeScreen()
        let frame = screen?.frame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
        let safeTop = screen?.safeAreaInsets.top ?? 0
        let auxL = screen?.auxiliaryTopLeftArea ?? .zero
        let auxR = screen?.auxiliaryTopRightArea ?? .zero
        let tasks = contentView?.payload.tasks ?? []
        let vis = Array(tasks.prefix(4))
        let buckets = Set(vis.map { $0.bucket }).count
        return Self.computeGeometry(
            screenFrame: frame,
            safeTopInset: safeTop,
            auxLeft: auxL,
            auxRight: auxR,
            agentCount: contentView?.payload.agents.count ?? 0,
            expanded: isHoverExpanded || isPinned || hasAutoBubble,
            taskRowCount: vis.count,
            bucketCount: buckets
        )
    }

    private func relayoutFrame() {
        guard let p = panel, let cv = contentView else { return }
        let geo = computeCurrentGeometry()
        currentGeometry = geo
        cv.geometry = geo
        p.setFrame(geo.windowFrame, display: true)
        cv.frame = NSRect(origin: .zero, size: geo.windowFrame.size)
        cv.needsDisplay = true
    }

    private func markItemSeen(itemId: String, itemKind: String) {
        let cleanId = itemId.trimmingCharacters(in: .whitespacesAndNewlines)
        let cleanKind = itemKind.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? "task" : itemKind
        guard !cleanId.isEmpty else { return }

        if let cv = contentView {
            let cur = cv.payload
            if let idx = cur.tasks.firstIndex(where: { $0.id == cleanId && $0.kind == cleanKind }) {
                let target = cur.tasks[idx]
                let isAttn = target.bucket == "attention" || target.status == "blocked" || target.status == "pending"
                let isRev = target.bucket == "review" || target.status == "review"
                if isAttn || isRev {
                    var nextTasks = cur.tasks
                    nextTasks.remove(at: idx)
                    let nextBlk = target.status == "blocked" ? max(0, cur.blockedCount - 1) : cur.blockedCount
                    let nextPend = (isAttn && target.status != "blocked") ? max(0, cur.pendingCount - 1) : cur.pendingCount
                    let nextRev = isRev ? max(0, cur.reviewCount - 1) : cur.reviewCount
                    cv.payload = NotchStatusPayload(
                        ok: cur.ok,
                        enabled: cur.enabled,
                        autoExpand: cur.autoExpand,
                        requiresAgentSetup: cur.requiresAgentSetup,
                        pendingCount: nextPend,
                        blockedCount: nextBlk,
                        runningCount: cur.runningCount,
                        reviewCount: nextRev,
                        attentionCount: nextBlk + nextPend,
                        ceoAvatar: cur.ceoAvatar,
                        tasks: nextTasks,
                        agents: cur.agents
                    )
                    cv.needsDisplay = true
                }
            }
        }

        let url = baseURL.appendingPathComponent("api/notch/seen")
        var req = URLRequest(url: url, timeoutInterval: 2.0)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try? JSONSerialization.data(withJSONObject: [
            "items": [["kind": cleanKind, "id": cleanId]]
        ])
        URLSession.shared.dataTask(with: req) { [weak self] data, resp, _ in
            guard let data,
                  let http = resp as? HTTPURLResponse,
                  http.statusCode == 200,
                  let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let notchDict = obj["notch"],
                  let notchData = try? JSONSerialization.data(withJSONObject: notchDict),
                  let decoded = try? JSONDecoder().decode(NotchStatusPayload.self, from: notchData) else {
                return
            }
            Task { @MainActor in
                self?.applyPayload(decoded)
            }
        }.resume()
    }

    private func fetchStatus() {
        let url = baseURL.appendingPathComponent("api/notch/status")
        var req = URLRequest(url: url, timeoutInterval: 1.5)
        req.cachePolicy = .reloadIgnoringLocalCacheData
        URLSession.shared.dataTask(with: req) { [weak self] data, resp, _ in
            guard let data,
                  let http = resp as? HTTPURLResponse,
                  http.statusCode == 200,
                  let decoded = try? JSONDecoder().decode(NotchStatusPayload.self, from: data) else {
                return
            }
            Task { @MainActor in
                self?.applyPayload(decoded)
            }
        }.resume()
    }

    private func applyPayload(_ payload: NotchStatusPayload) {
        if payload.enabled != isEnabled {
            setEnabled(payload.enabled, syncBackend: false)
        }
        if payload.autoExpand != isAutoExpandEnabled {
            setAutoExpand(payload.autoExpand, syncBackend: false)
        }
        guard let cv = contentView else { return }

        var shouldAutoExpand = false
        var nextAttention: [String: String] = [:]
        var hasFreshInitialAttention = false
        for item in payload.tasks where item.bucket == "attention" || item.bucket == "review" || item.status == "blocked" || item.status == "pending" || item.status == "review" {
            let key = "\(item.kind):\(item.id)"
            let sig = "\(item.bucket):\(item.status):\(item.updatedAt):\(item.activity)"
            nextAttention[key] = sig
            if item.elapsedSec <= 30 {
                hasFreshInitialAttention = true
            }
        }
        if !hasInitialSnapshot {
            hasInitialSnapshot = true
            if hasFreshInitialAttention {
                shouldAutoExpand = true
            }
        } else {
            for (key, sig) in nextAttention where seenAttentionStates[key] != sig {
                shouldAutoExpand = true
                break
            }
        }
        seenAttentionStates = nextAttention

        cv.payload = payload
        let nextGeo = computeCurrentGeometry()
        if nextGeo.expandedHeight != currentGeometry.expandedHeight || nextGeo.windowFrame != currentGeometry.windowFrame {
            relayoutFrame()
        }

        if shouldAutoExpand && isAutoExpandEnabled {
            hasAutoBubble = true
            autoBubbleTimer?.invalidate()
            autoBubbleTimer = nil
            updateExpansionTarget()
        } else if hasAutoBubble && nextAttention.isEmpty && !isHoverExpanded {
            hasAutoBubble = false
            updateExpansionTarget()
        }
        if isEnabled {
            cv.needsDisplay = true
        }
    }

    nonisolated static func renderPreviewPNG(to outputPath: String) -> Bool {
        let w = 560
        let h = 440
        let scale = 2
        guard let rep = NSBitmapImageRep(
            bitmapDataPlanes: nil,
            pixelsWide: w * scale,
            pixelsHigh: h * scale,
            bitsPerSample: 8,
            samplesPerPixel: 4,
            hasAlpha: true,
            isPlanar: false,
            colorSpaceName: .deviceRGB,
            bytesPerRow: 0,
            bitsPerPixel: 0
        ) else {
            return false
        }
        rep.size = NSSize(width: w, height: h)
        guard let gctx = NSGraphicsContext(bitmapImageRep: rep) else { return false }

        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = gctx

        // Soft desktop backdrop + simulated top menu bars
        NSColor(calibratedRed: 0.92, green: 0.94, blue: 0.97, alpha: 1.0).setFill()
        NSRect(x: 0, y: 0, width: w, height: h).fill()
        NSColor(calibratedWhite: 1.0, alpha: 0.72).setFill()
        NSRect(x: 0, y: h - 33, width: w, height: 33).fill()
        NSRect(x: 0, y: h - 86, width: w, height: 33).fill()

        let idlePayload = NotchStatusPayload(
            ok: true, enabled: true, requiresAgentSetup: false,
            pendingCount: 0, blockedCount: 0, runningCount: 0, reviewCount: 0, attentionCount: 0,
            ceoAvatar: .ceoDefault, tasks: [], agents: []
        )

        let demoTasks = [
            NotchTaskItem(
                id: "t1", kind: "task", bucket: "running", status: "running",
                title: "调研官网改版方案与设计基准", activity: "正在打开专属浏览器查看网页",
                line: "personal", lineLabel: "个人工作", agent: "antigravity", agentLabel: "Antigravity",
                styleIdx: 0, shirt: "#D97706", accessory: "visor", elapsedSec: 42
            ),
            NotchTaskItem(
                id: "t2", kind: "task", bucket: "running", status: "running",
                title: "修复并发参数透传单元测试", activity: "正在编写并校验回归断言",
                line: "vcrib", lineLabel: "vcrib", agent: "codex", agentLabel: "Codex",
                styleIdx: 0, shirt: "#2563EB", accessory: "headset", elapsedSec: 18
            ),
            NotchTaskItem(
                id: "t3", kind: "task", bucket: "attention", status: "blocked",
                title: "核对客户周报对外发送正文", activity: "等待确认最终对外发布范围",
                line: "personal", lineLabel: "个人工作", agent: "claude", agentLabel: "Claude Code",
                styleIdx: 0, shirt: "#D97757", accessory: "glasses", elapsedSec: 120
            ),
            NotchTaskItem(
                id: "t4", kind: "task", bucket: "review", status: "review",
                title: "竞品功能矩阵与报价整理", activity: "已完成 · 点击验收签收",
                line: "vmeg-core", lineLabel: "vmeg-core", agent: "codex", agentLabel: "Codex",
                styleIdx: 1, shirt: "#0891B2", accessory: "headset", elapsedSec: 210
            ),
        ]
        let activePayload = NotchStatusPayload(
            ok: true, enabled: true, requiresAgentSetup: false,
            pendingCount: 0, blockedCount: 1, runningCount: 2, reviewCount: 1, attentionCount: 1,
            ceoAvatar: .ceoDefault, tasks: demoTasks, agents: []
        )

        MainActor.assumeIsolated {
            let screenFrame = NSRect(x: 0, y: 0, width: CGFloat(w), height: CGFloat(h))
            let auxL = NSRect(x: 0, y: CGFloat(h) - 32, width: CGFloat(w) / 2.0 - 92, height: 32)
            let auxR = NSRect(x: CGFloat(w) / 2.0 + 92, y: CGFloat(h) - 32, width: CGFloat(w) / 2.0 - 92, height: 32)

            // 1. Collapsed Idle (Option A: CEO avatar + calm emerald dot, zero numbers)
            let idleGeo = Self.computeGeometry(screenFrame: screenFrame, safeTopInset: 32, auxLeft: auxL, auxRight: auxR, agentCount: 0, expanded: false)
            let idleView = NotchPetView(frame: NSRect(origin: .zero, size: idleGeo.windowFrame.size))
            idleView.geometry = idleGeo
            idleView.payload = idlePayload
            idleView.frameTick = 1
            idleView.expandProgress = 0.0
            let idleRep = idleView.bitmapImageRepForCachingDisplay(in: idleView.bounds)!
            idleView.cacheDisplay(in: idleView.bounds, to: idleRep)
            idleRep.draw(in: NSRect(x: idleGeo.windowFrame.minX, y: CGFloat(h) - idleGeo.windowFrame.height, width: idleGeo.windowFrame.width, height: idleGeo.windowFrame.height))

            // 2. Collapsed Active (2 running office sprites + cyan ring "2" + amber "1")
            let actGeo = Self.computeGeometry(screenFrame: screenFrame, safeTopInset: 32, auxLeft: auxL, auxRight: auxR, agentCount: 3, expanded: false, taskRowCount: demoTasks.count, bucketCount: 3)
            let actView = NotchPetView(frame: NSRect(origin: .zero, size: actGeo.windowFrame.size))
            actView.geometry = actGeo
            actView.payload = activePayload
            actView.frameTick = 2
            actView.ringPhase = 0.25
            actView.expandProgress = 0.0
            let actRep = actView.bitmapImageRepForCachingDisplay(in: actView.bounds)!
            actView.cacheDisplay(in: actView.bounds, to: actRep)
            actRep.draw(in: NSRect(x: actGeo.windowFrame.minX, y: CGFloat(h) - 53 - actGeo.windowFrame.height, width: actGeo.windowFrame.width, height: actGeo.windowFrame.height))

            // 3. Expanded Task Manager panel below
            let expView = NotchPetView(frame: NSRect(origin: .zero, size: actGeo.windowFrame.size))
            expView.geometry = actGeo
            expView.payload = activePayload
            expView.frameTick = 1
            expView.isPinned = true
            expView.hoveredCardIndex = 0
            expView.expandProgress = 1.0
            let expRep = expView.bitmapImageRepForCachingDisplay(in: expView.bounds)!
            expView.cacheDisplay(in: expView.bounds, to: expRep)
            expRep.draw(in: NSRect(x: actGeo.windowFrame.minX, y: 14, width: actGeo.windowFrame.width, height: actGeo.windowFrame.height))
        }

        NSGraphicsContext.restoreGraphicsState()
        guard let png = rep.representation(using: .png, properties: [:]) else { return false }
        do {
            try png.write(to: URL(fileURLWithPath: outputPath))
            return true
        } catch {
            return false
        }
    }

    nonisolated static func runSelfCheck() -> [String: Any] {
        let notched = MainActor.assumeIsolated {
            Self.computeGeometry(
                screenFrame: NSRect(x: 0, y: 0, width: 1728, height: 1117),
                safeTopInset: 32,
                auxLeft: NSRect(x: 0, y: 1085, width: 771, height: 32),
                auxRight: NSRect(x: 956, y: 1085, width: 772, height: 32),
                agentCount: 3,
                expanded: false,
                taskRowCount: 4,
                bucketCount: 3
            )
        }
        let nonNotched = MainActor.assumeIsolated {
            Self.computeGeometry(
                screenFrame: NSRect(x: 0, y: 0, width: 1920, height: 1080),
                safeTopInset: 0,
                auxLeft: .zero,
                auxRight: .zero,
                agentCount: 3,
                expanded: true,
                taskRowCount: 2,
                bucketCount: 2
            )
        }
        let collapsedScreenMidX = notched.windowFrame.minX + notched.collapsedRect.midX
        let expandedScreenMidX = notched.windowFrame.minX + notched.expandedRect.midX
        let centeredOk = abs(collapsedScreenMidX - 863.5) <= 1.0 && abs(expandedScreenMidX - 863.5) <= 1.0
        var rendered = 0
        let rep = NSBitmapImageRep(
            bitmapDataPlanes: nil, pixelsWide: 48, pixelsHigh: 48,
            bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
            colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0
        )
        if let rep, let gctx = NSGraphicsContext(bitmapImageRep: rep) {
            NSGraphicsContext.saveGraphicsState()
            NSGraphicsContext.current = gctx
            for (idx, aid) in ["codex", "claude", "antigravity", "ceo"].enumerated() {
                NotchPixelArt.draw(agentId: aid, status: idx == 2 ? "blocked" : "running", frameIndex: idx, in: NSRect(x: 4, y: 4, width: 40, height: 40))
                rendered += 1
            }
            NSGraphicsContext.restoreGraphicsState()
        }
        let ok = notched.hasPhysicalNotch
            && !nonNotched.hasPhysicalNotch
            && centeredOk
            && notched.windowFrame.maxY == 1117
            && notched.expandedRect.width >= 420
            && notched.expandedRect.height >= 150
            && rendered == 4
        return [
            "ok": ok,
            "centered_ok": centeredOk,
            "collapsed_width": Int(notched.collapsedRect.width),
            "expanded_width": Int(notched.expandedRect.width),
            "island_expanded_height": Int(notched.expandedRect.height),
            "sprites_rendered": rendered,
        ]
    }
}
