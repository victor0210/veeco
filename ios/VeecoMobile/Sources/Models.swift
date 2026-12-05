import Foundation

// MARK: - Connection & Pairing Models

enum EndpointPreference: String, Codable, CaseIterable, Identifiable, Sendable {
    case auto
    case lan
    case tailscale

    var id: String { rawValue }

    var label: String {
        switch self {
        case .auto: return "自动"
        case .lan: return "局域网"
        case .tailscale: return "远程"
        }
    }
}

enum ActiveChannel: String, Codable, Sendable {
    case lan
    case bonjour
    case tailscale
    case cloudflare
    case local
    case offline

    var displayLabel: String {
        switch self {
        case .lan: return "局域网直连"
        case .bonjour: return "局域网自动发现"
        case .tailscale: return "Tailscale 远程"
        case .cloudflare: return "Cloudflare 远程"
        case .local: return "本机调试"
        case .offline: return "未连接"
        }
    }

    var isOnline: Bool {
        self != .offline
    }
}

struct HostProfile: Codable, Equatable, Sendable {
    var hostname: String
    var lanURL: String
    var tailscaleURL: String
    var certSHA256: String
    var preference: EndpointPreference

    var remoteURL: String {
        get { tailscaleURL }
        set { tailscaleURL = newValue }
    }

    var hasAnyEndpoint: Bool {
        !lanURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            || !tailscaleURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    var normalizedFingerprint: String {
        certSHA256
            .lowercased()
            .filter { $0.isHexDigit }
    }

    var remoteChannelKind: ActiveChannel {
        let host = URLComponents(string: tailscaleURL)?.host?.lowercased() ?? ""
        if host.hasSuffix(".ts.net") {
            return .tailscale
        }
        return .cloudflare
    }
}

struct PairPayload: Equatable, Sendable {
    var code: String
    var hostname: String
    var lanURL: String
    var tailscaleURL: String
    var certSHA256: String

    static func parse(_ rawInput: String) -> PairPayload? {
        let trimmed = rawInput.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return nil }

        // 1. Unified Veeco native pairing URI: veeco://pair?code=...&lan=...&ts=...&fp=...&host=...
        if trimmed.lowercased().hasPrefix("veeco://"),
           let comps = URLComponents(string: trimmed) {
            let items = Dictionary(
                (comps.queryItems ?? []).compactMap { item -> (String, String)? in
                    guard let val = item.value, !val.isEmpty else { return nil }
                    return (item.name.lowercased(), val)
                },
                uniquingKeysWith: { _, latest in latest }
            )
            let code = items["code"] ?? items["pair"] ?? ""
            let lan = normalizeBaseURL(items["lan"] ?? "")
            let ts = normalizeBaseURL(items["ts"] ?? items["remote"] ?? items["tailscale"] ?? "")
            let fp = (items["fp"] ?? "").lowercased().filter { $0.isHexDigit }
            let host = items["host"] ?? extractHostLabel(from: lan.isEmpty ? ts : lan)
            guard !lan.isEmpty || !ts.isEmpty else { return nil }
            return PairPayload(code: code, hostname: host, lanURL: lan, tailscaleURL: ts, certSHA256: fp)
        }

        // 2. Web pairing URL: https://<ip>:8766/#pair=<code> or https://m.veeco.dev/#pair=<code>
        if let comps = URLComponents(string: trimmed),
           let scheme = comps.scheme?.lowercased(),
           scheme == "https" || scheme == "http",
           let host = comps.host, !host.isEmpty {
            var baseComps = URLComponents()
            baseComps.scheme = scheme
            baseComps.host = host
            baseComps.port = comps.port
            let base = normalizeBaseURL(baseComps.string ?? "")
            var code = ""
            if let frag = comps.fragment {
                for part in frag.split(separator: "&") {
                    let kv = part.split(separator: "=", maxSplits: 1)
                    if kv.count == 2 && kv[0] == "pair" {
                        code = String(kv[1]).removingPercentEncoding ?? String(kv[1])
                    }
                }
            }
            let isPrivate = CertificatePinning.isPrivateLANHost(host)
            return PairPayload(
                code: code,
                hostname: host,
                lanURL: isPrivate ? base : "",
                tailscaleURL: isPrivate ? "" : base,
                certSHA256: ""
            )
        }

        return nil
    }

    static func normalizeBaseURL(_ raw: String) -> String {
        var s = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        while s.hasSuffix("/") { s.removeLast() }
        guard let comps = URLComponents(string: s),
              let scheme = comps.scheme?.lowercased(),
              scheme == "https" || scheme == "http",
              let host = comps.host, !host.isEmpty else {
            return ""
        }
        return s
    }

    static func extractHostLabel(from rawURL: String) -> String {
        URLComponents(string: rawURL)?.host ?? "Veeco Mac"
    }
}

struct DiscoveredBonjourHost: Identifiable, Equatable, Sendable {
    let id: String
    let name: String
    var resolvedHost: String
    var port: Int
    var fingerprintPrefix: String

    var httpsURL: String {
        guard !resolvedHost.isEmpty else { return "" }
        return "https://\(resolvedHost):\(port)"
    }
}

// MARK: - App Appearance

enum AppAppearance: String, CaseIterable, Identifiable, Sendable {
    case system
    case light
    case dark

    var id: String { rawValue }

    var label: String {
        switch self {
        case .system: return "跟随系统"
        case .light: return "浅色"
        case .dark: return "深色"
        }
    }
}

// MARK: - Workbench Domain Models (Decoded from /api/state & detail endpoints)

struct WorkbenchState: Codable, Sendable {
    var lines: [OrgLine]
    var candidates: [CandidateItem]
    var tasks: [TaskSummary]
    var pendingWorkflowGates: [WorkflowGateItem]
    var myWorkflows: [WorkflowItem]
    var agentThreads: [AgentThreadSummary]
    var agentProposals: [String: AgentProposal]
    var goals: [GoalItem]
    var schedules: [ScheduleItem]
    var knowledgeSources: [KnowledgeSourceItem]
    var tips: [TipItem]
    var agents: [String]
    var terminal: TerminalInfo?
    var devices: [DeviceSession]
    var providers: ProvidersSnapshot?
    var usageSummary: UsageSummary?

    enum CodingKeys: String, CodingKey {
        case lines, candidates, tasks, goals, schedules, tips, agents, terminal, devices, providers
        case pendingWorkflowGates = "pending_workflow_gates"
        case myWorkflows = "my_workflows"
        case agentThreads = "agent_threads"
        case agentProposals = "agent_proposals"
        case knowledgeSources = "knowledge_sources"
        case usageSummary = "usage_summary"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        lines = (try? c.decode([OrgLine].self, forKey: .lines)) ?? []
        candidates = (try? c.decode([CandidateItem].self, forKey: .candidates)) ?? []
        tasks = (try? c.decode([TaskSummary].self, forKey: .tasks)) ?? []
        pendingWorkflowGates = (try? c.decode([WorkflowGateItem].self, forKey: .pendingWorkflowGates)) ?? []
        myWorkflows = (try? c.decode([WorkflowItem].self, forKey: .myWorkflows)) ?? []
        agentThreads = (try? c.decode([AgentThreadSummary].self, forKey: .agentThreads)) ?? []
        if let dict = try? c.decode([String: AgentProposal].self, forKey: .agentProposals) {
            agentProposals = dict
        } else if let arr = try? c.decode([AgentProposal].self, forKey: .agentProposals) {
            agentProposals = Dictionary(uniqueKeysWithValues: arr.map { ($0.id, $0) })
        } else {
            agentProposals = [:]
        }
        goals = (try? c.decode([GoalItem].self, forKey: .goals)) ?? []
        schedules = (try? c.decode([ScheduleItem].self, forKey: .schedules)) ?? []
        knowledgeSources = (try? c.decode([KnowledgeSourceItem].self, forKey: .knowledgeSources)) ?? []
        tips = (try? c.decode([TipItem].self, forKey: .tips)) ?? []
        agents = (try? c.decode([String].self, forKey: .agents)) ?? []
        terminal = try? c.decode(TerminalInfo.self, forKey: .terminal)
        devices = (try? c.decode([DeviceSession].self, forKey: .devices)) ?? []
        providers = try? c.decode(ProvidersSnapshot.self, forKey: .providers)
        usageSummary = try? c.decode(UsageSummary.self, forKey: .usageSummary)
    }

    static let empty = WorkbenchState(
        lines: [], candidates: [], tasks: [], pendingWorkflowGates: [], myWorkflows: [],
        agentThreads: [], agentProposals: [:], goals: [], schedules: [], knowledgeSources: [],
        tips: [], agents: [], terminal: nil, devices: [], providers: nil, usageSummary: nil
    )

    init(
        lines: [OrgLine],
        candidates: [CandidateItem],
        tasks: [TaskSummary],
        pendingWorkflowGates: [WorkflowGateItem],
        myWorkflows: [WorkflowItem],
        agentThreads: [AgentThreadSummary],
        agentProposals: [String: AgentProposal],
        goals: [GoalItem],
        schedules: [ScheduleItem],
        knowledgeSources: [KnowledgeSourceItem],
        tips: [TipItem],
        agents: [String],
        terminal: TerminalInfo?,
        devices: [DeviceSession],
        providers: ProvidersSnapshot?,
        usageSummary: UsageSummary?
    ) {
        self.lines = lines
        self.candidates = candidates
        self.tasks = tasks
        self.pendingWorkflowGates = pendingWorkflowGates
        self.myWorkflows = myWorkflows
        self.agentThreads = agentThreads
        self.agentProposals = agentProposals
        self.goals = goals
        self.schedules = schedules
        self.knowledgeSources = knowledgeSources
        self.tips = tips
        self.agents = agents
        self.terminal = terminal
        self.devices = devices
        self.providers = providers
        self.usageSummary = usageSummary
    }
}

struct OrgLine: Codable, Identifiable, Equatable, Hashable, Sendable {
    var id: String
    var name: String
    var pinnedAt: Int

    enum CodingKeys: String, CodingKey {
        case id, name
        case pinnedAt = "pinned_at"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? "personal"
        name = (try? c.decode(String.self, forKey: .name)) ?? id
        pinnedAt = (try? c.decode(Int.self, forKey: .pinnedAt)) ?? 0
    }

    init(id: String, name: String, pinnedAt: Int = 0) {
        self.id = id
        self.name = name
        self.pinnedAt = pinnedAt
    }
}

struct CandidateItem: Codable, Identifiable, Equatable, Hashable, Sendable {
    var id: String
    var line: String
    var title: String
    var body: String
    var bodyTruncated: Bool
    var criteria: String
    var flow: String
    var agent: String
    var reviewer: String
    var origin: String
    var version: Int
    var created: Int
    var execMode: String
    var archivedAt: Int
    var pinnedAt: Int

    enum CodingKeys: String, CodingKey {
        case id, line, title, body, criteria, flow, agent, reviewer, origin, version, created
        case bodyTruncated = "body_truncated"
        case execMode = "exec_mode"
        case archivedAt = "archived_at"
        case pinnedAt = "pinned_at"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? UUID().uuidString
        line = (try? c.decode(String.self, forKey: .line)) ?? "personal"
        title = (try? c.decode(String.self, forKey: .title)) ?? "未命名待确认项"
        body = (try? c.decode(String.self, forKey: .body)) ?? ""
        bodyTruncated = (try? c.decode(Bool.self, forKey: .bodyTruncated)) ?? false
        criteria = (try? c.decode(String.self, forKey: .criteria)) ?? ""
        flow = (try? c.decode(String.self, forKey: .flow)) ?? "brief"
        agent = (try? c.decode(String.self, forKey: .agent)) ?? "auto"
        reviewer = (try? c.decode(String.self, forKey: .reviewer)) ?? "auto"
        origin = (try? c.decode(String.self, forKey: .origin)) ?? "手动"
        version = (try? c.decode(Int.self, forKey: .version)) ?? 1
        created = (try? c.decode(Int.self, forKey: .created)) ?? 0
        execMode = (try? c.decode(String.self, forKey: .execMode)) ?? "full"
        archivedAt = (try? c.decode(Int.self, forKey: .archivedAt)) ?? 0
        pinnedAt = (try? c.decode(Int.self, forKey: .pinnedAt)) ?? 0
    }
}

struct PendingQuestion: Codable, Equatable, Hashable, Sendable {
    var id: String
    var prompt: String
    var options: [String]
    var created: Int

    enum CodingKeys: String, CodingKey {
        case id, prompt, question, options, created
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? ""
        prompt = (try? c.decode(String.self, forKey: .prompt))
            ?? (try? c.decode(String.self, forKey: .question))
            ?? ""
        options = (try? c.decode([String].self, forKey: .options)) ?? []
        created = (try? c.decode(Int.self, forKey: .created)) ?? 0
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(id, forKey: .id)
        try c.encode(prompt, forKey: .prompt)
        try c.encode(options, forKey: .options)
        try c.encode(created, forKey: .created)
    }
}

struct TaskPlan: Codable, Equatable, Hashable, Sendable {
    var status: String
    var revision: Int
    var summary: String
    var steps: [String]
    var body: String

    enum CodingKeys: String, CodingKey {
        case status, revision, summary, steps, body, plan_markdown
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        status = (try? c.decode(String.self, forKey: .status)) ?? ""
        revision = (try? c.decode(Int.self, forKey: .revision)) ?? 1
        summary = (try? c.decode(String.self, forKey: .summary)) ?? ""
        body = (try? c.decode(String.self, forKey: .body))
            ?? (try? c.decode(String.self, forKey: .plan_markdown))
            ?? ""
        if let strSteps = try? c.decode([String].self, forKey: .steps) {
            steps = strSteps
        } else if let objSteps = try? c.decode([PlanStepObject].self, forKey: .steps) {
            steps = objSteps.map(\.displayTitle)
        } else {
            steps = []
        }
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(status, forKey: .status)
        try c.encode(revision, forKey: .revision)
        try c.encode(summary, forKey: .summary)
        try c.encode(steps, forKey: .steps)
        try c.encode(body, forKey: .body)
    }
}

private struct PlanStepObject: Codable {
    var title: String?
    var text: String?
    var summary: String?
    var displayTitle: String {
        title ?? text ?? summary ?? ""
    }
}

struct QueuedMessage: Codable, Identifiable, Equatable, Hashable, Sendable {
    var id: String
    var text: String
    var created: Int

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? UUID().uuidString
        text = (try? c.decode(String.self, forKey: .text)) ?? ""
        created = (try? c.decode(Int.self, forKey: .created)) ?? 0
    }
}

struct TaskSummary: Codable, Identifiable, Equatable, Hashable, Sendable {
    var id: String
    var title: String
    var currentTitle: String
    var line: String
    var status: String
    var reason: String
    var priority: Int
    var revision: Int
    var created: Int
    var updated: Int
    var deliveredAt: Int
    var ackedAt: Int
    var archivedAt: Int
    var pinnedAt: Int
    var flow: String
    var agent: String
    var deliveryAgent: String
    var deliveryExcerpt: String
    var bodyExcerpt: String
    var execMode: String
    var artifactsCount: Int
    var turnsCount: Int
    var liveSummary: String
    var planStatus: String
    var planRevision: Int
    var plan: TaskPlan?
    var pendingQuestion: PendingQuestion?
    var queuedMessages: [QueuedMessage]

    enum CodingKeys: String, CodingKey {
        case id, title, line, status, reason, priority, revision, created, updated, flow, agent, plan
        case currentTitle = "current_title"
        case deliveredAt = "delivered_at"
        case ackedAt = "acked_at"
        case archivedAt = "archived_at"
        case pinnedAt = "pinned_at"
        case deliveryAgent = "delivery_agent"
        case deliveryExcerpt = "delivery_excerpt"
        case bodyExcerpt = "body_excerpt"
        case execMode = "exec_mode"
        case artifactsCount = "artifacts_count"
        case turnsCount = "turns_count"
        case liveSummary = "live_summary"
        case planStatus = "plan_status"
        case planRevision = "plan_revision"
        case pendingQuestion = "pending_question"
        case queuedMessages = "queued_messages"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? UUID().uuidString
        title = (try? c.decode(String.self, forKey: .title)) ?? "未命名任务"
        currentTitle = (try? c.decode(String.self, forKey: .currentTitle)) ?? title
        line = (try? c.decode(String.self, forKey: .line)) ?? "personal"
        status = (try? c.decode(String.self, forKey: .status)) ?? "queued"
        reason = (try? c.decode(String.self, forKey: .reason)) ?? ""
        priority = (try? c.decode(Int.self, forKey: .priority)) ?? 1
        revision = (try? c.decode(Int.self, forKey: .revision)) ?? 1
        created = (try? c.decode(Int.self, forKey: .created)) ?? 0
        updated = (try? c.decode(Int.self, forKey: .updated)) ?? created
        deliveredAt = (try? c.decode(Int.self, forKey: .deliveredAt)) ?? 0
        ackedAt = (try? c.decode(Int.self, forKey: .ackedAt)) ?? 0
        archivedAt = (try? c.decode(Int.self, forKey: .archivedAt)) ?? 0
        pinnedAt = (try? c.decode(Int.self, forKey: .pinnedAt)) ?? 0
        flow = (try? c.decode(String.self, forKey: .flow)) ?? "brief"
        agent = (try? c.decode(String.self, forKey: .agent)) ?? "auto"
        deliveryAgent = (try? c.decode(String.self, forKey: .deliveryAgent)) ?? ""
        deliveryExcerpt = (try? c.decode(String.self, forKey: .deliveryExcerpt)) ?? ""
        bodyExcerpt = (try? c.decode(String.self, forKey: .bodyExcerpt)) ?? ""
        execMode = (try? c.decode(String.self, forKey: .execMode)) ?? "full"
        artifactsCount = (try? c.decode(Int.self, forKey: .artifactsCount)) ?? 0
        turnsCount = (try? c.decode(Int.self, forKey: .turnsCount)) ?? 1
        liveSummary = (try? c.decode(String.self, forKey: .liveSummary)) ?? ""
        planStatus = (try? c.decode(String.self, forKey: .planStatus)) ?? ""
        planRevision = (try? c.decode(Int.self, forKey: .planRevision)) ?? 0
        plan = try? c.decode(TaskPlan.self, forKey: .plan)
        pendingQuestion = try? c.decode(PendingQuestion.self, forKey: .pendingQuestion)
        queuedMessages = (try? c.decode([QueuedMessage].self, forKey: .queuedMessages)) ?? []
    }

    var isArchived: Bool { archivedAt > 0 }
    var isPinned: Bool { pinnedAt > 0 }
    var isRunning: Bool { ["queued", "running", "publishing"].contains(status) }
    var isBlocked: Bool { status == "blocked" }
    var isQuestion: Bool { status == "waiting" && reason == "agent_question" }
    var isPlanConfirm: Bool { status == "waiting" && reason == "plan_confirm" }
    var isUnackedDelivery: Bool { status == "done" && ackedAt == 0 && !isArchived }
    var needsDecision: Bool { !isArchived && (isBlocked || isQuestion || isPlanConfirm) }

    var sortTimestamp: Int {
        max(deliveredAt, updated, created)
    }

    var cleanDeliveryPreview: String {
        let source = !deliveryExcerpt.isEmpty ? deliveryExcerpt : bodyExcerpt
        return TextClean.markdownPreview(source, maxLength: 120)
    }
}

struct UploadedAttachment: Codable, Identifiable, Equatable, Hashable, Sendable {
    var id: String
    var filename: String
    var mime: String
    var kind: String
    var size: Int
    var url: String

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? UUID().uuidString
        filename = (try? c.decode(String.self, forKey: .filename)) ?? "image.jpg"
        mime = (try? c.decode(String.self, forKey: .mime)) ?? "image/jpeg"
        let rawKind = (try? c.decode(String.self, forKey: .kind)) ?? ""
        kind = rawKind.isEmpty ? (mime.hasPrefix("image/") ? "image" : "file") : rawKind
        size = (try? c.decode(Int.self, forKey: .size)) ?? 0
        url = (try? c.decode(String.self, forKey: .url)) ?? "/api/office/upload/\(id)"
    }

    init(id: String, filename: String = "image.jpg", mime: String = "image/jpeg", kind: String = "image", size: Int = 0, url: String = "") {
        self.id = id
        self.filename = filename
        self.mime = mime
        self.kind = kind
        self.size = size
        self.url = url.isEmpty ? "/api/office/upload/\(id)" : url
    }

    var isImage: Bool {
        kind == "image" || mime.lowercased().hasPrefix("image/")
    }

    var resolvedPath: String {
        url.isEmpty ? "/api/office/upload/\(id)" : url
    }
}

struct TaskEvent: Codable, Identifiable, Equatable, Hashable, Sendable {
    var id: String
    var kind: String
    var body: String
    var created: Int
    var attachments: [UploadedAttachment]

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        if let strID = try? c.decode(String.self, forKey: .id) {
            id = strID
        } else if let intID = try? c.decode(Int.self, forKey: .id) {
            id = String(intID)
        } else {
            id = UUID().uuidString
        }
        kind = (try? c.decode(String.self, forKey: .kind)) ?? ""
        body = (try? c.decode(String.self, forKey: .body)) ?? ""
        created = (try? c.decode(Int.self, forKey: .created)) ?? 0
        attachments = (try? c.decode([UploadedAttachment].self, forKey: .attachments)) ?? []
    }
}

struct TaskDetail: Codable, Identifiable, Sendable {
    var id: String
    var title: String
    var body: String
    var criteria: String
    var line: String
    var status: String
    var reason: String
    var priority: Int
    var revision: Int
    var flow: String
    var agent: String
    var execMode: String
    var created: Int
    var updated: Int
    var archivedAt: Int
    var pinnedAt: Int
    var ackedAt: Int
    var steps: [TaskStep]
    var turns: [TaskTurn]
    var events: [TaskEvent]
    var attachments: [UploadedAttachment]
    var delivery: TaskDelivery?
    var artifacts: [ArtifactItem]
    var plan: TaskPlan?
    var pendingQuestion: PendingQuestion?
    var queuedMessages: [QueuedMessage]
    var liveActivity: LiveActivity?

    enum CodingKeys: String, CodingKey {
        case id, title, body, criteria, line, status, reason, priority, revision, flow, agent
        case created, updated, steps, turns, events, attachments, delivery, artifacts, plan
        case execMode = "exec_mode"
        case archivedAt = "archived_at"
        case pinnedAt = "pinned_at"
        case ackedAt = "acked_at"
        case pendingQuestion = "pending_question"
        case queuedMessages = "queued_messages"
        case liveActivity = "live_activity"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? ""
        title = (try? c.decode(String.self, forKey: .title)) ?? "任务详情"
        body = (try? c.decode(String.self, forKey: .body)) ?? ""
        criteria = (try? c.decode(String.self, forKey: .criteria)) ?? ""
        line = (try? c.decode(String.self, forKey: .line)) ?? "personal"
        status = (try? c.decode(String.self, forKey: .status)) ?? "queued"
        reason = (try? c.decode(String.self, forKey: .reason)) ?? ""
        priority = (try? c.decode(Int.self, forKey: .priority)) ?? 1
        revision = (try? c.decode(Int.self, forKey: .revision)) ?? 1
        flow = (try? c.decode(String.self, forKey: .flow)) ?? "brief"
        agent = (try? c.decode(String.self, forKey: .agent)) ?? "auto"
        execMode = (try? c.decode(String.self, forKey: .execMode)) ?? "full"
        created = (try? c.decode(Int.self, forKey: .created)) ?? 0
        updated = (try? c.decode(Int.self, forKey: .updated)) ?? created
        archivedAt = (try? c.decode(Int.self, forKey: .archivedAt)) ?? 0
        pinnedAt = (try? c.decode(Int.self, forKey: .pinnedAt)) ?? 0
        ackedAt = (try? c.decode(Int.self, forKey: .ackedAt)) ?? 0
        steps = (try? c.decode([TaskStep].self, forKey: .steps)) ?? []
        turns = (try? c.decode([TaskTurn].self, forKey: .turns)) ?? []
        events = (try? c.decode([TaskEvent].self, forKey: .events)) ?? []
        attachments = (try? c.decode([UploadedAttachment].self, forKey: .attachments)) ?? []
        delivery = try? c.decode(TaskDelivery.self, forKey: .delivery)
        artifacts = (try? c.decode([ArtifactItem].self, forKey: .artifacts)) ?? []
        plan = try? c.decode(TaskPlan.self, forKey: .plan)
        pendingQuestion = try? c.decode(PendingQuestion.self, forKey: .pendingQuestion)
        queuedMessages = (try? c.decode([QueuedMessage].self, forKey: .queuedMessages)) ?? []
        liveActivity = try? c.decode(LiveActivity.self, forKey: .liveActivity)
    }

    var isRunning: Bool { ["queued", "running", "publishing"].contains(status) }
    var isPlanConfirm: Bool { status == "waiting" && reason == "plan_confirm" }
    var isQuestion: Bool { status == "waiting" && reason == "agent_question" }
    var isUnackedDelivery: Bool { status == "done" && ackedAt == 0 }
}

struct TaskStep: Codable, Identifiable, Sendable {
    var id: String { "\(stage)-\(agent)-\(created)" }
    var stage: Int
    var phase: String
    var agent: String
    var verdict: String
    var output: String
    var created: Int

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        stage = (try? c.decode(Int.self, forKey: .stage)) ?? 0
        phase = (try? c.decode(String.self, forKey: .phase)) ?? ""
        agent = (try? c.decode(String.self, forKey: .agent)) ?? ""
        verdict = (try? c.decode(String.self, forKey: .verdict)) ?? ""
        output = (try? c.decode(String.self, forKey: .output)) ?? ""
        created = (try? c.decode(Int.self, forKey: .created)) ?? 0
    }
}

struct TaskTurn: Codable, Identifiable, Sendable {
    var id: String { "\(round)-\(role)-\(at)" }
    var round: Int
    var role: String
    var text: String
    var agent: String
    var execMode: String
    var verdict: String
    var at: Int
    var attachments: [UploadedAttachment]

    enum CodingKeys: String, CodingKey {
        case round, role, text, agent, verdict, at, attachments
        case execMode = "exec_mode"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        round = (try? c.decode(Int.self, forKey: .round)) ?? 1
        role = (try? c.decode(String.self, forKey: .role)) ?? "assistant"
        text = (try? c.decode(String.self, forKey: .text)) ?? ""
        agent = (try? c.decode(String.self, forKey: .agent)) ?? ""
        execMode = (try? c.decode(String.self, forKey: .execMode)) ?? ""
        verdict = (try? c.decode(String.self, forKey: .verdict)) ?? ""
        at = (try? c.decode(Int.self, forKey: .at)) ?? 0
        attachments = (try? c.decode([UploadedAttachment].self, forKey: .attachments)) ?? []
    }
}

struct TaskDelivery: Codable, Sendable {
    var body: String
    var hash: String
    var created: Int

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        body = (try? c.decode(String.self, forKey: .body)) ?? ""
        hash = (try? c.decode(String.self, forKey: .hash)) ?? ""
        created = (try? c.decode(Int.self, forKey: .created)) ?? 0
    }
}

struct LiveActivity: Codable, Sendable {
    var agent: String
    var phase: String
    var summary: String
    var startedAt: Double
    var elapsedSeconds: Int

    enum CodingKeys: String, CodingKey {
        case agent, phase, summary
        case startedAt = "started_at"
        case elapsedSeconds = "elapsed_seconds"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        agent = (try? c.decode(String.self, forKey: .agent)) ?? ""
        phase = (try? c.decode(String.self, forKey: .phase)) ?? ""
        summary = (try? c.decode(String.self, forKey: .summary)) ?? ""
        startedAt = (try? c.decode(Double.self, forKey: .startedAt)) ?? 0
        elapsedSeconds = (try? c.decode(Int.self, forKey: .elapsedSeconds)) ?? 0
    }
}

struct WorkflowGateItem: Codable, Identifiable, Equatable, Hashable, Sendable {
    var id: String { "\(runId):\(revision)" }
    var runId: String
    var workflowId: String
    var workflowName: String
    var line: String
    var nodeTitle: String
    var gatePrompt: String
    var preview: String
    var revision: Int
    var startedAt: Int

    enum CodingKeys: String, CodingKey {
        case line, preview, revision
        case runId = "run_id"
        case workflowId = "workflow_id"
        case workflowName = "workflow_name"
        case nodeTitle = "node_title"
        case gatePrompt = "gate_prompt"
        case startedAt = "started_at"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        runId = (try? c.decode(String.self, forKey: .runId)) ?? UUID().uuidString
        workflowId = (try? c.decode(String.self, forKey: .workflowId)) ?? ""
        workflowName = (try? c.decode(String.self, forKey: .workflowName)) ?? "工作流审批"
        line = (try? c.decode(String.self, forKey: .line)) ?? "personal"
        nodeTitle = (try? c.decode(String.self, forKey: .nodeTitle)) ?? "人工审核"
        gatePrompt = (try? c.decode(String.self, forKey: .gatePrompt)) ?? "上游节点已完成，请确认后放行"
        preview = (try? c.decode(String.self, forKey: .preview)) ?? ""
        revision = (try? c.decode(Int.self, forKey: .revision)) ?? 1
        startedAt = (try? c.decode(Int.self, forKey: .startedAt)) ?? 0
    }
}

struct WorkflowItem: Codable, Identifiable, Equatable, Sendable {
    var id: String
    var line: String
    var name: String
    var description: String
    var enabled: Bool
    var triggerType: String
    var nodeCount: Int
    var updated: Int
    var lastRun: WorkflowLastRun?

    enum CodingKeys: String, CodingKey {
        case id, line, name, description, enabled, updated
        case triggerType = "trigger_type"
        case nodeCount = "node_count"
        case lastRun = "last_run"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? UUID().uuidString
        line = (try? c.decode(String.self, forKey: .line)) ?? "personal"
        name = (try? c.decode(String.self, forKey: .name)) ?? "未命名工作流"
        description = (try? c.decode(String.self, forKey: .description)) ?? ""
        enabled = (try? c.decode(Bool.self, forKey: .enabled)) ?? true
        triggerType = (try? c.decode(String.self, forKey: .triggerType)) ?? "manual"
        nodeCount = (try? c.decode(Int.self, forKey: .nodeCount)) ?? 0
        updated = (try? c.decode(Int.self, forKey: .updated)) ?? 0
        lastRun = try? c.decode(WorkflowLastRun.self, forKey: .lastRun)
    }
}

struct WorkflowLastRun: Codable, Equatable, Sendable {
    var id: String
    var status: String
    var startedAt: Int
    var error: String

    enum CodingKeys: String, CodingKey {
        case id, status, error
        case startedAt = "started_at"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? ""
        status = (try? c.decode(String.self, forKey: .status)) ?? ""
        startedAt = (try? c.decode(Int.self, forKey: .startedAt)) ?? 0
        error = (try? c.decode(String.self, forKey: .error)) ?? ""
    }
}

// MARK: - Agent Chat Models

struct AgentThreadSummary: Codable, Identifiable, Equatable, Hashable, Sendable {
    var id: String
    var line: String
    var title: String
    var model: String
    var execAgent: String
    var updated: Int
    var created: Int
    var archivedAt: Int
    var pinnedAt: Int
    var msgCount: Int
    var lastExcerpt: String

    enum CodingKeys: String, CodingKey {
        case id, line, title, model, updated, created
        case execAgent = "exec_agent"
        case archivedAt = "archived_at"
        case pinnedAt = "pinned_at"
        case msgCount = "msg_count"
        case lastExcerpt = "last_excerpt"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? UUID().uuidString
        line = (try? c.decode(String.self, forKey: .line)) ?? ""
        title = (try? c.decode(String.self, forKey: .title)) ?? "新会话"
        model = (try? c.decode(String.self, forKey: .model)) ?? ""
        execAgent = (try? c.decode(String.self, forKey: .execAgent)) ?? ""
        updated = (try? c.decode(Int.self, forKey: .updated)) ?? 0
        created = (try? c.decode(Int.self, forKey: .created)) ?? updated
        archivedAt = (try? c.decode(Int.self, forKey: .archivedAt)) ?? 0
        pinnedAt = (try? c.decode(Int.self, forKey: .pinnedAt)) ?? 0
        msgCount = (try? c.decode(Int.self, forKey: .msgCount)) ?? 0
        lastExcerpt = (try? c.decode(String.self, forKey: .lastExcerpt)) ?? ""
    }
}

struct AgentThreadDetail: Codable, Identifiable, Sendable {
    var id: String
    var line: String
    var title: String
    var model: String
    var execAgent: String
    var messages: [AgentMessage]

    enum CodingKeys: String, CodingKey {
        case id, line, title, model, messages
        case execAgent = "exec_agent"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? ""
        line = (try? c.decode(String.self, forKey: .line)) ?? ""
        title = (try? c.decode(String.self, forKey: .title)) ?? "新会话"
        model = (try? c.decode(String.self, forKey: .model)) ?? ""
        execAgent = (try? c.decode(String.self, forKey: .execAgent)) ?? ""
        messages = (try? c.decode([AgentMessage].self, forKey: .messages)) ?? []
    }

    init(id: String = "", line: String = "", title: String = "新会话", model: String = "", execAgent: String = "", messages: [AgentMessage] = []) {
        self.id = id
        self.line = line
        self.title = title
        self.model = model
        self.execAgent = execAgent
        self.messages = messages
    }
}

struct AgentMessage: Codable, Identifiable, Sendable {
    var id: String
    var role: String
    var content: String
    var runtime: String
    var model: String
    var created: Int
    var cards: [AgentInlineCard]
    var attachments: [UploadedAttachment]

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? UUID().uuidString
        role = (try? c.decode(String.self, forKey: .role)) ?? "assistant"
        content = (try? c.decode(String.self, forKey: .content)) ?? ""
        runtime = (try? c.decode(String.self, forKey: .runtime)) ?? ""
        model = (try? c.decode(String.self, forKey: .model)) ?? ""
        created = (try? c.decode(Int.self, forKey: .created)) ?? 0
        cards = (try? c.decode([AgentInlineCard].self, forKey: .cards)) ?? []
        attachments = (try? c.decode([UploadedAttachment].self, forKey: .attachments)) ?? []
    }

    init(
        id: String = UUID().uuidString,
        role: String,
        content: String,
        runtime: String = "",
        model: String = "",
        created: Int = Int(Date().timeIntervalSince1970),
        cards: [AgentInlineCard] = [],
        attachments: [UploadedAttachment] = []
    ) {
        self.id = id
        self.role = role
        self.content = content
        self.runtime = runtime
        self.model = model
        self.created = created
        self.cards = cards
        self.attachments = attachments
    }
}

struct AgentInlineCard: Codable, Identifiable, Sendable {
    var id: String
    var kind: String
    var title: String
    var summary: String
    var status: String
    var line: String
    var proposalId: String
    var taskId: String
    var candidateId: String

    enum CodingKeys: String, CodingKey {
        case id, kind, title, summary, body, status, line
        case proposalId = "proposal_id"
        case taskId = "task_id"
        case candidateId = "candidate_id"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let rawId = (try? c.decode(String.self, forKey: .id)) ?? ""
        proposalId = (try? c.decode(String.self, forKey: .proposalId)) ?? rawId
        taskId = (try? c.decode(String.self, forKey: .taskId)) ?? ""
        candidateId = (try? c.decode(String.self, forKey: .candidateId)) ?? ""
        id = !rawId.isEmpty ? rawId : (!proposalId.isEmpty ? proposalId : UUID().uuidString)
        kind = (try? c.decode(String.self, forKey: .kind)) ?? ""
        title = (try? c.decode(String.self, forKey: .title)) ?? ""
        summary = (try? c.decode(String.self, forKey: .summary))
            ?? (try? c.decode(String.self, forKey: .body))
            ?? ""
        status = (try? c.decode(String.self, forKey: .status)) ?? ""
        line = (try? c.decode(String.self, forKey: .line)) ?? ""
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(id, forKey: .id)
        try c.encode(kind, forKey: .kind)
        try c.encode(title, forKey: .title)
        try c.encode(summary, forKey: .summary)
        try c.encode(status, forKey: .status)
        try c.encode(line, forKey: .line)
    }
}

struct ProposalPayload: Codable, Sendable {
    var name: String
    var title: String
    var summary: String
    var locator: String
    var connector: String
    var provider: String
    var instructions: String
    var authState: String
    var authHint: String
    var preview: String
    var line: String
    var serverName: String
    var toolName: String

    enum CodingKeys: String, CodingKey {
        case name, title, summary, locator, connector, provider, instructions, preview, line
        case authState = "auth_state"
        case authHint = "auth_hint"
        case serverName = "server_name"
        case toolName = "tool_name"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = (try? c.decode(String.self, forKey: .name)) ?? ""
        title = (try? c.decode(String.self, forKey: .title)) ?? ""
        summary = (try? c.decode(String.self, forKey: .summary)) ?? ""
        locator = (try? c.decode(String.self, forKey: .locator)) ?? ""
        connector = (try? c.decode(String.self, forKey: .connector)) ?? ""
        provider = (try? c.decode(String.self, forKey: .provider)) ?? ""
        instructions = (try? c.decode(String.self, forKey: .instructions)) ?? ""
        authState = (try? c.decode(String.self, forKey: .authState)) ?? ""
        authHint = (try? c.decode(String.self, forKey: .authHint)) ?? ""
        preview = (try? c.decode(String.self, forKey: .preview)) ?? ""
        line = (try? c.decode(String.self, forKey: .line)) ?? ""
        serverName = (try? c.decode(String.self, forKey: .serverName)) ?? ""
        toolName = (try? c.decode(String.self, forKey: .toolName)) ?? ""
    }
}

struct AgentProposal: Codable, Identifiable, Sendable {
    var id: String
    var kind: String
    var status: String
    var line: String
    var title: String
    var summary: String
    var payload: ProposalPayload?

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? UUID().uuidString
        kind = (try? c.decode(String.self, forKey: .kind)) ?? ""
        status = (try? c.decode(String.self, forKey: .status)) ?? "pending"
        line = (try? c.decode(String.self, forKey: .line)) ?? ""
        title = (try? c.decode(String.self, forKey: .title)) ?? ""
        summary = (try? c.decode(String.self, forKey: .summary)) ?? ""
        payload = try? c.decode(ProposalPayload.self, forKey: .payload)
    }

    var effectiveLine: String {
        if let pl = payload?.line, !pl.isEmpty { return pl }
        return line
    }

    var displayTitle: String {
        if let p = payload {
            if !p.name.isEmpty { return p.name }
            if !p.title.isEmpty { return p.title }
            if !p.toolName.isEmpty { return p.toolName }
        }
        return title.isEmpty ? "待确认提案" : title
    }

    var displaySubtitle: String {
        if let p = payload {
            if !p.locator.isEmpty { return p.locator }
            if !p.summary.isEmpty { return p.summary }
            if !p.instructions.isEmpty { return p.instructions }
            if !p.preview.isEmpty { return p.preview }
            if !p.authHint.isEmpty { return p.authHint }
        }
        return summary
    }

    var kindBadgeTitle: String {
        switch kind {
        case "knowledge_proposal": return "知识库接入"
        case "goal_proposal": return "长期目标"
        case "schedule_proposal": return "定时任务"
        case "mcp_tool_proposal": return "MCP 写操作"
        default: return "待确认提案"
        }
    }

    var confirmButtonTitle: String {
        switch kind {
        case "knowledge_proposal": return "确认接入"
        case "goal_proposal": return "确认立项"
        case "schedule_proposal": return "确认创建"
        case "mcp_tool_proposal": return "确认执行"
        default: return "确认并派工"
        }
    }

    var isConfirmed: Bool { status == "confirmed" || status == "done" }
    var isDismissed: Bool { status == "dismissed" || status == "cancelled" }
}

// MARK: - Secondary Modules (Goals, Schedules, Knowledge, Artifacts, Terminal)

struct GoalItem: Codable, Identifiable, Equatable, Sendable {
    var id: String
    var line: String
    var title: String
    var status: String
    var summary: String
    var progress: Int
    var totalTasks: Int
    var doneTasks: Int
    var updated: Int

    enum CodingKeys: String, CodingKey {
        case id, line, title, status, summary, progress, updated
        case totalTasks = "total_tasks"
        case doneTasks = "done_tasks"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? UUID().uuidString
        line = (try? c.decode(String.self, forKey: .line)) ?? "personal"
        title = (try? c.decode(String.self, forKey: .title)) ?? "长期目标"
        status = (try? c.decode(String.self, forKey: .status)) ?? "active"
        summary = (try? c.decode(String.self, forKey: .summary)) ?? ""
        progress = (try? c.decode(Int.self, forKey: .progress)) ?? 0
        totalTasks = (try? c.decode(Int.self, forKey: .totalTasks)) ?? 0
        doneTasks = (try? c.decode(Int.self, forKey: .doneTasks)) ?? 0
        updated = (try? c.decode(Int.self, forKey: .updated)) ?? 0
    }
}

struct ScheduleItem: Codable, Identifiable, Equatable, Sendable {
    var id: String
    var line: String
    var title: String
    var cronExpr: String
    var enabled: Bool
    var nextRunAt: Int
    var lastRunAt: Int

    enum CodingKeys: String, CodingKey {
        case id, line, title, enabled
        case cronExpr = "cron_expr"
        case expr
        case nextRunAt = "next_run"
        case lastRunAt = "last_run"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? UUID().uuidString
        line = (try? c.decode(String.self, forKey: .line)) ?? "personal"
        title = (try? c.decode(String.self, forKey: .title)) ?? "定时任务"
        cronExpr = (try? c.decode(String.self, forKey: .cronExpr))
            ?? (try? c.decode(String.self, forKey: .expr))
            ?? ""
        if let b = try? c.decode(Bool.self, forKey: .enabled) {
            enabled = b
        } else if let i = try? c.decode(Int.self, forKey: .enabled) {
            enabled = i != 0
        } else {
            enabled = true
        }
        nextRunAt = (try? c.decode(Int.self, forKey: .nextRunAt)) ?? 0
        lastRunAt = (try? c.decode(Int.self, forKey: .lastRunAt)) ?? 0
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(id, forKey: .id)
        try c.encode(line, forKey: .line)
        try c.encode(title, forKey: .title)
        try c.encode(cronExpr, forKey: .cronExpr)
        try c.encode(enabled, forKey: .enabled)
        try c.encode(nextRunAt, forKey: .nextRunAt)
        try c.encode(lastRunAt, forKey: .lastRunAt)
    }
}

struct KnowledgeSourceItem: Codable, Identifiable, Equatable, Sendable {
    var id: String
    var name: String
    var kind: String
    var status: String
    var docCount: Int

    enum CodingKeys: String, CodingKey {
        case id, name, kind, status
        case docCount = "doc_count"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? UUID().uuidString
        name = (try? c.decode(String.self, forKey: .name)) ?? "知识源"
        kind = (try? c.decode(String.self, forKey: .kind)) ?? "local"
        status = (try? c.decode(String.self, forKey: .status)) ?? "ready"
        docCount = (try? c.decode(Int.self, forKey: .docCount)) ?? 0
    }
}

struct TipItem: Codable, Identifiable, Equatable, Sendable {
    var id: String
    var line: String
    var body: String
    var enabled: Bool
    var created: Int

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? UUID().uuidString
        line = (try? c.decode(String.self, forKey: .line)) ?? "personal"
        body = (try? c.decode(String.self, forKey: .body)) ?? ""
        if let b = try? c.decode(Bool.self, forKey: .enabled) {
            enabled = b
        } else if let i = try? c.decode(Int.self, forKey: .enabled) {
            enabled = i != 0
        } else {
            enabled = true
        }
        created = (try? c.decode(Int.self, forKey: .created)) ?? 0
    }
}

struct ArtifactItem: Codable, Identifiable, Equatable, Hashable, Sendable {
    var id: String
    var task: String
    var line: String
    var name: String
    var relPath: String
    var mime: String
    var kind: String
    var size: Int
    var created: Int
    var previewable: Bool
    var rawUrl: String

    enum CodingKeys: String, CodingKey {
        case id, task, line, name, mime, kind, size, created, previewable
        case relPath = "rel_path"
        case rawUrl = "raw_url"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? UUID().uuidString
        task = (try? c.decode(String.self, forKey: .task)) ?? ""
        line = (try? c.decode(String.self, forKey: .line)) ?? "personal"
        name = (try? c.decode(String.self, forKey: .name)) ?? "文件"
        relPath = (try? c.decode(String.self, forKey: .relPath)) ?? name
        mime = (try? c.decode(String.self, forKey: .mime)) ?? "application/octet-stream"
        kind = (try? c.decode(String.self, forKey: .kind)) ?? "file"
        size = (try? c.decode(Int.self, forKey: .size)) ?? 0
        created = (try? c.decode(Int.self, forKey: .created)) ?? 0
        previewable = (try? c.decode(Bool.self, forKey: .previewable)) ?? false
        rawUrl = (try? c.decode(String.self, forKey: .rawUrl)) ?? "/api/artifact/\(id)/raw"
    }

    var isHTML: Bool {
        kind == "html" || mime.contains("html") || name.lowercased().hasSuffix(".html")
    }

    var isImage: Bool {
        kind == "image" || mime.hasPrefix("image/")
    }

    var formattedSize: String {
        ByteCountFormatter.string(fromByteCount: Int64(max(0, size)), countStyle: .file)
    }
}

struct ArtifactPreview: Codable, Sendable {
    var id: String
    var name: String
    var kind: String
    var mime: String
    var content: String
    var truncated: Bool

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? ""
        name = (try? c.decode(String.self, forKey: .name)) ?? ""
        kind = (try? c.decode(String.self, forKey: .kind)) ?? "text"
        mime = (try? c.decode(String.self, forKey: .mime)) ?? "text/plain"
        content = (try? c.decode(String.self, forKey: .content)) ?? ""
        truncated = (try? c.decode(Bool.self, forKey: .truncated)) ?? false
    }
}

struct TerminalInfo: Codable, Equatable, Sendable {
    var hostname: String
    var lanIP: String
    var displayAddr: String
    var platform: String
    var agents: [String]
    var computerUseEnabled: Bool
    var lanURL: String
    var lanListening: Bool
    var lanCertSHA256: String
    var remoteURL: String
    var tailscaleURL: String

    enum CodingKeys: String, CodingKey {
        case hostname, platform, agents
        case lanIP = "lan_ip"
        case displayAddr = "display_addr"
        case computerUseEnabled = "computer_use_enabled"
        case lanURL = "lan_url"
        case lanListening = "lan_listening"
        case lanCertSHA256 = "lan_cert_sha256"
        case remoteURL = "remote_url"
        case tailscaleURL = "tailscale_url"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        hostname = (try? c.decode(String.self, forKey: .hostname)) ?? "Veeco Mac"
        lanIP = (try? c.decode(String.self, forKey: .lanIP)) ?? ""
        displayAddr = (try? c.decode(String.self, forKey: .displayAddr)) ?? hostname
        platform = (try? c.decode(String.self, forKey: .platform)) ?? "darwin"
        agents = (try? c.decode([String].self, forKey: .agents)) ?? []
        computerUseEnabled = (try? c.decode(Bool.self, forKey: .computerUseEnabled)) ?? false
        lanURL = (try? c.decode(String.self, forKey: .lanURL)) ?? ""
        lanListening = (try? c.decode(Bool.self, forKey: .lanListening)) ?? false
        lanCertSHA256 = (try? c.decode(String.self, forKey: .lanCertSHA256)) ?? ""
        let r = (try? c.decode(String.self, forKey: .remoteURL)) ?? ""
        let t = (try? c.decode(String.self, forKey: .tailscaleURL)) ?? ""
        remoteURL = !r.isEmpty ? r : t
        tailscaleURL = !t.isEmpty ? t : r
    }
}

struct DeviceSession: Codable, Identifiable, Equatable, Sendable {
    var id: String
    var name: String
    var current: Bool
    var until: Int

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? UUID().uuidString
        name = (try? c.decode(String.self, forKey: .name)) ?? "终端"
        current = (try? c.decode(Bool.self, forKey: .current)) ?? false
        until = (try? c.decode(Int.self, forKey: .until)) ?? 0
    }
}

struct ProvidersSnapshot: Codable, Sendable {
    var defaultEngine: String
    var enabledCliAgents: [String]

    enum CodingKeys: String, CodingKey {
        case defaultEngine = "default_engine"
        case enabledCliAgents = "enabled_cli_agents"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        defaultEngine = (try? c.decode(String.self, forKey: .defaultEngine)) ?? "auto"
        enabledCliAgents = (try? c.decode([String].self, forKey: .enabledCliAgents)) ?? []
    }
}

struct UsageSummary: Codable, Sendable {
    var totalTokens: Int
    var totalCostUSD: Double

    enum CodingKeys: String, CodingKey {
        case totalTokens = "total_tokens"
        case totalCostUSD = "total_cost_usd"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        totalTokens = (try? c.decode(Int.self, forKey: .totalTokens)) ?? 0
        totalCostUSD = (try? c.decode(Double.self, forKey: .totalCostUSD)) ?? 0
    }
}

struct PairCodeResponse: Codable, Sendable {
    var code: String
    var appPairURI: String

    enum CodingKeys: String, CodingKey {
        case code
        case appPairURI = "app_pair_uri"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        code = (try? c.decode(String.self, forKey: .code)) ?? ""
        appPairURI = (try? c.decode(String.self, forKey: .appPairURI)) ?? ""
    }
}

// MARK: - Helpers

enum TextClean {
    static let maxAttachments = 12

    static let autoAttachmentPlaceholders: Set<String> = [
        "结合附带文件与图片补充处理",
        "结合附带文件与图片继续处理",
        "结合附带图片补充处理",
        "结合附带图片继续处理",
        "分析所附文件与图片内容并给出结论",
        "分析所附图片内容并给出结论",
        "请分析附带图片",
    ]

    static func cleanUserDisplayText(_ raw: String, hasAttachments: Bool) -> String {
        var text = raw
        if let range = text.range(of: #"\n\n---\n(?:延续参考对话|延续参考任务)："#, options: .regularExpression) {
            text = String(text[..<range.lowerBound])
        }
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if hasAttachments && autoAttachmentPlaceholders.contains(trimmed) {
            return ""
        }
        return trimmed
    }

    static func markdownPreview(_ raw: String, maxLength: Int = 120) -> String {
        var cleanedLines: [String] = []
        var inCodeFence = false
        for rawLine in raw.components(separatedBy: .newlines) {
            let trimmed = rawLine.trimmingCharacters(in: .whitespaces)
            if trimmed.hasPrefix("```") {
                inCodeFence.toggle()
                continue
            }
            if inCodeFence || trimmed.isEmpty { continue }
            if trimmed.range(of: #"^[-*_]{3,}$"#, options: .regularExpression) != nil { continue }
            if trimmed.contains("-"),
               trimmed.range(of: #"^\|?[\s:|-]+\|?$"#, options: .regularExpression) != nil {
                continue
            }

            var line = trimmed
            line = line.replacingOccurrences(of: #"!\[([^\]]*)\]\([^)]*\)"#, with: "$1", options: .regularExpression)
            line = line.replacingOccurrences(of: #"\[([^\]]+)\]\([^)]*\)"#, with: "$1", options: .regularExpression)
            line = line.replacingOccurrences(of: #"\[([^\]]+)\]\([^)]*$"#, with: "$1", options: .regularExpression)
            line = line.replacingOccurrences(of: #"^#{1,6}\s+"#, with: "", options: .regularExpression)
            line = line.replacingOccurrences(of: #"^>+\s*"#, with: "", options: .regularExpression)
            line = line.replacingOccurrences(of: #"^[-*+]\s+"#, with: "", options: .regularExpression)
            line = line.replacingOccurrences(of: #"\|"#, with: " ", options: .regularExpression)
            line = line.replacingOccurrences(of: #"[*_`~\[\]]+"#, with: "", options: .regularExpression)
            line = line.replacingOccurrences(of: #"\s+"#, with: " ", options: .regularExpression)
                .trimmingCharacters(in: .whitespacesAndNewlines)
            if !line.isEmpty {
                cleanedLines.append(line)
            }
        }
        let joined = cleanedLines.joined(separator: " ")
            .replacingOccurrences(of: #"(?:^|\s)[-*_]{3,}(?:\s|$)"#, with: " ", options: .regularExpression)
            .replacingOccurrences(of: #"(?:^|\s)#{1,6}\s+"#, with: " ", options: .regularExpression)
            .replacingOccurrences(of: #"\s+"#, with: " ", options: .regularExpression)
            .trimmingCharacters(in: .whitespacesAndNewlines)
        if joined.count <= maxLength { return joined }
        return String(joined.prefix(maxLength - 1)) + "…"
    }

    static func relativeTime(from unixSeconds: Int) -> String {
        guard unixSeconds > 0 else { return "" }
        let delta = max(0, Int(Date().timeIntervalSince1970) - unixSeconds)
        if delta < 45 { return "刚刚" }
        if delta < 3600 { return "\(delta / 60) 分钟前" }
        if delta < 86400 { return "\(delta / 3600) 小时前" }
        if delta < 7 * 86400 { return "\(delta / 86400) 天前" }
        let date = Date(timeIntervalSince1970: TimeInterval(unixSeconds))
        let fmt = DateFormatter()
        fmt.locale = Locale(identifier: "zh_CN")
        fmt.dateFormat = "M月d日"
        return fmt.string(from: date)
    }

    static func agentDisplayName(_ raw: String) -> String {
        switch raw.lowercased() {
        case "", "auto": return "自动调度"
        case "chat": return "对话助手"
        case "antigravity": return "Antigravity"
        case "codex": return "Codex"
        case "claude": return "Claude Code"
        case "local": return "本机归档"
        case "deepseek": return "DeepSeek"
        case "gemini_cli": return "Gemini CLI"
        default:
            if raw.hasPrefix("cli:") {
                return String(raw.dropFirst(4)).capitalized
            }
            if raw.hasPrefix("model:") {
                return String(raw.dropFirst(6))
            }
            return raw
        }
    }
}
