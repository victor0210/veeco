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
        var mascotForm: VeecoMascotForm
        var statusLabel: String
        var detail: String
        var runningCount: Int
        var attentionCount: Int
        var artifactsCount: Int
        var isQueued: Bool
        var startedAt: Date
        var updatedAt: Date

        init(
            taskId: String,
            title: String,
            lineName: String,
            engineName: String,
            phase: VeecoLiveActivityPhase,
            mascotForm: VeecoMascotForm? = nil,
            statusLabel: String,
            detail: String,
            runningCount: Int,
            attentionCount: Int,
            artifactsCount: Int,
            isQueued: Bool = false,
            startedAt: Date,
            updatedAt: Date
        ) {
            self.taskId = taskId
            self.title = title
            self.lineName = lineName
            self.engineName = engineName
            self.phase = phase
            self.mascotForm = mascotForm ?? VeecoMascotForm.defaultForm(for: phase)
            self.statusLabel = statusLabel
            self.detail = detail
            self.runningCount = runningCount
            self.attentionCount = attentionCount
            self.artifactsCount = artifactsCount
            self.isQueued = isQueued
            self.startedAt = startedAt
            self.updatedAt = updatedAt
        }

        private enum CodingKeys: String, CodingKey {
            case taskId, title, lineName, engineName, phase, mascotForm
            case statusLabel, detail, runningCount, attentionCount, artifactsCount, isQueued
            case startedAt, updatedAt
        }

        public init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            let phase = try c.decode(VeecoLiveActivityPhase.self, forKey: .phase)
            self.taskId = try c.decode(String.self, forKey: .taskId)
            self.title = try c.decode(String.self, forKey: .title)
            self.lineName = try c.decode(String.self, forKey: .lineName)
            self.engineName = try c.decode(String.self, forKey: .engineName)
            self.phase = phase
            self.mascotForm = try c.decodeIfPresent(VeecoMascotForm.self, forKey: .mascotForm)
                ?? VeecoMascotForm.defaultForm(for: phase)
            self.statusLabel = try c.decode(String.self, forKey: .statusLabel)
            self.detail = try c.decode(String.self, forKey: .detail)
            self.runningCount = try c.decode(Int.self, forKey: .runningCount)
            self.attentionCount = try c.decode(Int.self, forKey: .attentionCount)
            self.artifactsCount = try c.decode(Int.self, forKey: .artifactsCount)
            self.isQueued = try c.decodeIfPresent(Bool.self, forKey: .isQueued) ?? false
            self.startedAt = try c.decode(Date.self, forKey: .startedAt)
            self.updatedAt = try c.decode(Date.self, forKey: .updatedAt)
        }
    }

    /// Initial task identifier or "workbench" for general status.
    var initialTaskId: String
    /// Marks activities triggered via the in-app preview button.
    var isPreview: Bool
}
