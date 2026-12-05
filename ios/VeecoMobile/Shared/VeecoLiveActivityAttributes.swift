import ActivityKit
import Foundation

enum VeecoLiveActivityPhase: String, Codable, Hashable, Sendable {
    case running
    case attention
    case done

    var shortLabel: String {
        switch self {
        case .running: return "进行中"
        case .attention: return "待拍板"
        case .done: return "已交付"
        }
    }

    var symbolName: String {
        switch self {
        case .running: return "sparkles"
        case .attention: return "exclamationmark.circle.fill"
        case .done: return "checkmark.circle.fill"
        }
    }
}

struct VeecoLiveActivityAttributes: ActivityAttributes {
    public struct ContentState: Codable, Hashable, Sendable {
        var taskId: String
        var title: String
        var lineName: String
        var engineName: String
        var phase: VeecoLiveActivityPhase
        var statusLabel: String
        var detail: String
        var runningCount: Int
        var attentionCount: Int
        var artifactsCount: Int
        var startedAt: Date
        var updatedAt: Date
    }

    /// Initial task identifier or "workbench" for general status.
    var initialTaskId: String
    /// Marks activities triggered via the in-app preview button.
    var isPreview: Bool
}
