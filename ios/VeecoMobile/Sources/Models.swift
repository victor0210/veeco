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
    case p2p
    case tailscale
    case relay
    case cloudflare
    case local
    case offline

    var displayLabel: String {
        switch self {
        case .lan: return "局域网直连"
        case .bonjour: return "局域网自动发现"
        case .p2p: return "P2P 直连"
        case .tailscale: return "Tailscale 远程"
        case .relay: return "Veeco 云中继"
        case .cloudflare: return "远程 HTTPS"
        case .local: return "本机调试"
        case .offline: return "未连接"
        }
    }

    var isOnline: Bool {
        self != .offline
    }
}

struct P2PPeerInfo: Codable, Sendable, Equatable {
    let enabled: Bool?
    let ready: Bool?
    let nodeId: String?
    let relayUrl: String?
    let directAddrs: [String]?
    let authToken: String?
    let alpn: String?
    let error: String?

    enum CodingKeys: String, CodingKey {
        case enabled
        case ready
        case nodeId = "node_id"
        case relayUrl = "relay_url"
        case directAddrs = "direct_addrs"
        case authToken = "auth_token"
        case alpn
        case error
    }
}

struct HostProfile: Codable, Equatable, Identifiable, Sendable {
    var hostID: String
    var hostname: String
    var lanURL: String
    var tailscaleURL: String
    var certSHA256: String
    var preference: EndpointPreference

    var id: String { stableID }

    var stableID: String {
        let trimmed = hostID.trimmingCharacters(in: .whitespacesAndNewlines)
        if !trimmed.isEmpty { return trimmed }
        return Self.computeStableID(hostname: hostname, lanURL: lanURL, tailscaleURL: tailscaleURL, certSHA256: certSHA256)
    }

    static func computeStableID(hostname: String, lanURL: String, tailscaleURL: String, certSHA256: String) -> String {
        let fp = certSHA256.lowercased().filter { $0.isHexDigit }
        if fp.count >= 16 {
            return "fp_\(fp.prefix(24))"
        }
        let raw = "\(lanURL.lowercased())|\(tailscaleURL.lowercased())|\(hostname.lowercased())"
        let clean = raw.unicodeScalars.map { CharacterSet.alphanumerics.contains($0) ? String($0) : "_" }.joined()
        let compact = clean.replacingOccurrences(of: "__+", with: "_", options: .regularExpression)
            .trimmingCharacters(in: CharacterSet(charactersIn: "_"))
        return compact.isEmpty ? "host_default" : String(compact.prefix(48))
    }

    init(
        hostID: String = "",
        hostname: String,
        lanURL: String,
        tailscaleURL: String,
        certSHA256: String,
        preference: EndpointPreference
    ) {
        self.hostname = hostname
        self.lanURL = lanURL
        self.tailscaleURL = tailscaleURL
        self.certSHA256 = certSHA256
        self.preference = preference
        let cleanID = hostID.trimmingCharacters(in: .whitespacesAndNewlines)
        self.hostID = cleanID.isEmpty
            ? Self.computeStableID(hostname: hostname, lanURL: lanURL, tailscaleURL: tailscaleURL, certSHA256: certSHA256)
            : cleanID
    }

    enum CodingKeys: String, CodingKey {
        case hostID, hostname, lanURL, tailscaleURL, certSHA256, preference
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let decodedHost = (try? c.decode(String.self, forKey: .hostname)) ?? "Veeco Mac"
        let decodedLan = (try? c.decode(String.self, forKey: .lanURL)) ?? ""
        let decodedTs = (try? c.decode(String.self, forKey: .tailscaleURL)) ?? ""
        let decodedCert = (try? c.decode(String.self, forKey: .certSHA256)) ?? ""
        let decodedPref = (try? c.decode(EndpointPreference.self, forKey: .preference)) ?? .auto
        let decodedID = ((try? c.decode(String.self, forKey: .hostID)) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        self.hostname = decodedHost
        self.lanURL = decodedLan
        self.tailscaleURL = decodedTs
        self.certSHA256 = decodedCert
        self.preference = decodedPref
        self.hostID = decodedID.isEmpty
            ? Self.computeStableID(hostname: decodedHost, lanURL: decodedLan, tailscaleURL: decodedTs, certSHA256: decodedCert)
            : decodedID
    }

    var displayHostname: String { RelayEndpoint.region(host: hostname) ?? hostname }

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
        let comps = URLComponents(string: tailscaleURL)
        let host = comps?.host?.lowercased() ?? ""
        if host.hasSuffix(".ts.net") {
            return .tailscale
        }
        if RelayEndpoint.isRelay(tailscaleURL) {
            return .relay
        }
        return .cloudflare
    }
}

struct CrossHostAttentionItem: Identifiable, Equatable, Sendable {
    var id: String { "\(hostID):\(kind):\(itemID)" }
    var hostID: String
    var hostName: String
    var kind: String // "task" | "candidate"
    var itemID: String
    var title: String
    var subtitle: String
    var badge: String
    var updatedAt: Int
}

enum RelayEndpoint {
    static let addressHelp = "云中继地址缺少有效节点。请在 Mac「连接手机端」选择「Veeco App」，复制完整链接后重新绑定。"

    private static let regions = ["m.veeco.dev": "US", "veeco-test.oneday.xin": "CN"]

    static func region(host: String?) -> String? {
        guard let host else { return nil }
        return regions[host.lowercased().trimmingCharacters(in: CharacterSet(charactersIn: "."))]
    }

    static func displayError(_ message: String) -> String {
        guard let match = regions.first(where: { message.localizedCaseInsensitiveContains($0.key) }) else {
            return message
        }
        return "云中继 \(match.value) 连接失败，请检查网络后重试。"
    }

    static func region(for base: String) -> String? {
        region(host: URLComponents(string: base)?.host)
    }

    static func isRelay(_ base: String) -> Bool {
        guard let parts = URLComponents(string: base) else { return false }
        return region(host: parts.host) != nil || parts.percentEncodedPath.contains("/t/")
    }

    // Both official regions require a node path. Self-hosted proxies can add prefixes.
    static func isInvalid(_ raw: String) -> Bool {
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let parts = URLComponents(string: trimmed), region(host: parts.host) != nil else { return false }
        return parts.scheme?.lowercased() != "https"
            || parts.user != nil || parts.password != nil || parts.query != nil || parts.fragment != nil
            || parts.percentEncodedPath.range(of: #"^/t/[a-zA-Z0-9_-]{16,64}/?$"#, options: .regularExpression) == nil
    }
}

enum EndpointHealth: Sendable, Equatable {
    case ready, invalidRelay, offline, timedOut, unavailable

    var failurePriority: Int {
        switch self {
        case .invalidRelay: return 3
        case .offline: return 2
        case .timedOut: return 1
        case .unavailable: return 0
        case .ready: return -1
        }
    }

    private struct Reply: Decodable {
        let ok: Bool?
        let service: String?
        let offline: Bool?
    }

    static func classify(status: Int, data: Data) -> Self {
        guard let reply = try? JSONDecoder().decode(Reply.self, from: data) else { return .unavailable }
        if status == 503 && reply.offline == true { return .offline }
        guard (200...299).contains(status) else { return .unavailable }
        if reply.service == "veeco-relay" { return .invalidRelay }
        return reply.ok == true ? .ready : .unavailable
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

        // 2. Web pairing URL: https://<ip>:8766/#pair=<code> or https://m.veeco.dev/t/<node_id>/#pair=<code>
        if let comps = URLComponents(string: trimmed),
           let scheme = comps.scheme?.lowercased(),
           scheme == "https" || scheme == "http",
           let host = comps.host, !host.isEmpty {
            var baseComps = comps
            baseComps.fragment = nil
            if !RelayEndpoint.isInvalid(baseComps.string ?? "") {
                baseComps.query = nil
                baseComps.user = nil
                baseComps.password = nil
            }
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
    case light
    case dark
    case system

    var id: String { rawValue }

    var label: String {
        switch self {
        case .light: return "浅色"
        case .dark: return "暗色"
        case .system: return "跟随系统"
        }
    }
}

// MARK: - Workbench Domain Models (Decoded from /api/state & detail endpoints)

struct ModelChoice: Codable, Identifiable, Equatable, Hashable, Sendable {
    var id: String
    var label: String

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? ""
        label = (try? c.decode(String.self, forKey: .label)) ?? id
    }

    init(id: String, label: String = "") {
        self.id = id
        self.label = label.isEmpty ? id : label
    }
}

struct ModelCapabilities: Codable, Equatable, Hashable, Sendable {
    var model: Bool
    var efforts: [String]
    var speeds: [String]
    var contextWindows: [String]

    enum CodingKeys: String, CodingKey {
        case model, efforts, speeds
        case contextWindows = "context_windows"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        model = (try? c.decode(Bool.self, forKey: .model)) ?? false
        efforts = (try? c.decode([String].self, forKey: .efforts)) ?? []
        speeds = (try? c.decode([String].self, forKey: .speeds)) ?? []
        contextWindows = (try? c.decode([String].self, forKey: .contextWindows)) ?? []
    }

    init(
        model: Bool = false,
        efforts: [String] = [],
        speeds: [String] = [],
        contextWindows: [String] = []
    ) {
        self.model = model
        self.efforts = efforts
        self.speeds = speeds
        self.contextWindows = contextWindows
    }
}

struct AgentModelSpec: Codable, Identifiable, Equatable, Hashable, Sendable {
    var id: String
    var label: String
    var kind: String
    var enabled: Bool
    var model: String
    var localDefaultModel: String
    var effort: String
    var localDefaultEffort: String
    var speed: String
    var localDefaultSpeed: String
    var contextWindow: String
    var supportsModelSelect: Bool
    var capabilities: ModelCapabilities
    var models: [ModelChoice]

    enum CodingKeys: String, CodingKey {
        case id, label, kind, enabled, model, effort, speed, capabilities, models
        case localDefaultModel = "local_default_model"
        case localDefaultEffort = "local_default_effort"
        case localDefaultSpeed = "local_default_speed"
        case contextWindow = "context_window"
        case supportsModelSelect = "supports_model_select"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? ""
        label = (try? c.decode(String.self, forKey: .label)) ?? id
        kind = (try? c.decode(String.self, forKey: .kind)) ?? "cli"
        enabled = (try? c.decode(Bool.self, forKey: .enabled)) ?? true
        model = (try? c.decode(String.self, forKey: .model)) ?? ""
        localDefaultModel = (try? c.decode(String.self, forKey: .localDefaultModel)) ?? ""
        effort = (try? c.decode(String.self, forKey: .effort)) ?? ""
        localDefaultEffort = (try? c.decode(String.self, forKey: .localDefaultEffort)) ?? ""
        speed = (try? c.decode(String.self, forKey: .speed)) ?? ""
        localDefaultSpeed = (try? c.decode(String.self, forKey: .localDefaultSpeed)) ?? ""
        contextWindow = (try? c.decode(String.self, forKey: .contextWindow)) ?? ""
        supportsModelSelect = (try? c.decode(Bool.self, forKey: .supportsModelSelect)) ?? false
        capabilities = (try? c.decode(ModelCapabilities.self, forKey: .capabilities)) ?? ModelCapabilities()
        models = (try? c.decode([ModelChoice].self, forKey: .models)) ?? []
    }

    var effectiveDefaultModel: String {
        if !model.isEmpty { return model }
        if !localDefaultModel.isEmpty { return localDefaultModel }
        return models.first?.id ?? ""
    }

    var hasSelectableOptions: Bool {
        !models.isEmpty || !capabilities.efforts.isEmpty || !capabilities.speeds.isEmpty
    }
}

struct ModelParams: Codable, Equatable, Hashable, Sendable {
    var model: String
    var effort: String
    var speed: String
    var contextWindow: String

    enum CodingKeys: String, CodingKey {
        case model, effort, speed
        case contextWindow = "context_window"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        model = (try? c.decode(String.self, forKey: .model)) ?? ""
        effort = (try? c.decode(String.self, forKey: .effort)) ?? ""
        speed = (try? c.decode(String.self, forKey: .speed)) ?? ""
        contextWindow = (try? c.decode(String.self, forKey: .contextWindow)) ?? ""
    }

    init(model: String = "", effort: String = "", speed: String = "", contextWindow: String = "") {
        self.model = model
        self.effort = effort
        self.speed = speed
        self.contextWindow = contextWindow
    }

    var isEmpty: Bool {
        model.isEmpty && effort.isEmpty && speed.isEmpty && contextWindow.isEmpty
    }

    var asPayload: [String: String] {
        var out: [String: String] = [:]
        if !model.isEmpty { out["model"] = model }
        if !effort.isEmpty { out["effort"] = effort }
        if !speed.isEmpty { out["speed"] = speed }
        if !contextWindow.isEmpty { out["context_window"] = contextWindow }
        return out
    }
}

struct LineLastExec: Codable, Equatable, Sendable {
    var agent: String
    var updated: Int
    var modelParams: ModelParams

    enum CodingKeys: String, CodingKey {
        case agent, updated
        case modelParams = "model_params"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        agent = (try? c.decode(String.self, forKey: .agent)) ?? ""
        updated = (try? c.decode(Int.self, forKey: .updated)) ?? 0
        modelParams = (try? c.decode(ModelParams.self, forKey: .modelParams)) ?? ModelParams()
    }

    init(agent: String, updated: Int = 0, modelParams: ModelParams = ModelParams()) {
        self.agent = agent
        self.updated = updated
        self.modelParams = modelParams
    }
}

struct UIPrefsSnapshot: Codable, Equatable, Sendable {
    var locale: String
    var preferredExecAgent: String

    enum CodingKeys: String, CodingKey {
        case locale
        case preferredExecAgent = "preferred_exec_agent"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        locale = (try? c.decode(String.self, forKey: .locale)) ?? "zh-CN"
        preferredExecAgent = (try? c.decode(String.self, forKey: .preferredExecAgent)) ?? ""
    }

    init(locale: String = "zh-CN", preferredExecAgent: String = "") {
        self.locale = locale
        self.preferredExecAgent = preferredExecAgent
    }
}

struct WorkbenchState: Codable, Sendable {
    var lines: [OrgLine]
    var lineLastExec: [String: LineLastExec]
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
    var uiPrefs: UIPrefsSnapshot?
    var usageSummary: UsageSummary?
    var botGroup: BotGroupPayload?

    enum CodingKeys: String, CodingKey {
        case lines, candidates, tasks, goals, schedules, tips, agents, terminal, devices, providers
        case lineLastExec = "line_last_exec"
        case pendingWorkflowGates = "pending_workflow_gates"
        case myWorkflows = "my_workflows"
        case agentThreads = "agent_threads"
        case agentProposals = "agent_proposals"
        case knowledgeSources = "knowledge_sources"
        case uiPrefs = "ui_prefs"
        case usageSummary = "usage_summary"
        case botGroup = "bot_group"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        lines = (try? c.decode([OrgLine].self, forKey: .lines)) ?? []
        lineLastExec = (try? c.decode([String: LineLastExec].self, forKey: .lineLastExec)) ?? [:]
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
        uiPrefs = try? c.decode(UIPrefsSnapshot.self, forKey: .uiPrefs)
        usageSummary = try? c.decode(UsageSummary.self, forKey: .usageSummary)
        botGroup = try? c.decode(BotGroupPayload.self, forKey: .botGroup)
    }

    static let empty = WorkbenchState(
        lines: [], lineLastExec: [:], candidates: [], tasks: [], pendingWorkflowGates: [], myWorkflows: [],
        agentThreads: [], agentProposals: [:], goals: [], schedules: [], knowledgeSources: [],
        tips: [], agents: [], terminal: nil, devices: [], providers: nil, uiPrefs: nil, usageSummary: nil, botGroup: nil
    )

    init(
        lines: [OrgLine],
        lineLastExec: [String: LineLastExec] = [:],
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
        uiPrefs: UIPrefsSnapshot? = nil,
        usageSummary: UsageSummary?,
        botGroup: BotGroupPayload? = nil
    ) {
        self.lines = lines
        self.lineLastExec = lineLastExec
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
        self.uiPrefs = uiPrefs
        self.usageSummary = usageSummary
        self.botGroup = botGroup
    }
}

struct OrgLine: Codable, Identifiable, Equatable, Hashable, Sendable {
    var id: String
    var name: String
    var pinnedAt: Int
    var defaultAgent: String
    var defaultModelParams: ModelParams

    private struct LineContextStub: Codable {
        var default_agent: String?
        var default_model_params: ModelParams?
    }

    enum CodingKeys: String, CodingKey {
        case id, name, context
        case pinnedAt = "pinned_at"
        case defaultAgent = "default_agent"
        case defaultModelParams = "default_model_params"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? "personal"
        name = (try? c.decode(String.self, forKey: .name)) ?? id
        pinnedAt = (try? c.decode(Int.self, forKey: .pinnedAt)) ?? 0
        let direct = (try? c.decode(String.self, forKey: .defaultAgent)) ?? ""
        let ctxStub = try? c.decode(LineContextStub.self, forKey: .context)
        if !direct.isEmpty {
            defaultAgent = direct
        } else if let ctxAgent = ctxStub?.default_agent {
            defaultAgent = ctxAgent
        } else {
            defaultAgent = ""
        }
        if let directParams = try? c.decode(ModelParams.self, forKey: .defaultModelParams), !directParams.isEmpty {
            defaultModelParams = directParams
        } else if let ctxParams = ctxStub?.default_model_params {
            defaultModelParams = ctxParams
        } else {
            defaultModelParams = ModelParams()
        }
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(id, forKey: .id)
        try c.encode(name, forKey: .name)
        try c.encode(pinnedAt, forKey: .pinnedAt)
        try c.encode(defaultAgent, forKey: .defaultAgent)
        if !defaultModelParams.isEmpty {
            try c.encode(defaultModelParams, forKey: .defaultModelParams)
        }
    }

    init(
        id: String,
        name: String,
        pinnedAt: Int = 0,
        defaultAgent: String = "",
        defaultModelParams: ModelParams = ModelParams()
    ) {
        self.id = id
        self.name = name
        self.pinnedAt = pinnedAt
        self.defaultAgent = defaultAgent
        self.defaultModelParams = defaultModelParams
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

struct QuestionOptionItem: Codable, Equatable, Hashable, Identifiable, Sendable {
    var id: String { label }
    var label: String
    var detail: String
    var recommended: Bool

    enum CodingKeys: String, CodingKey {
        case label, title, detail, desc, description, recommended
    }

    init(from decoder: Decoder) throws {
        if let single = try? decoder.singleValueContainer(), let rawStr = try? single.decode(String.self) {
            label = rawStr
            detail = ""
            recommended = false
            return
        }
        let c = try decoder.container(keyedBy: CodingKeys.self)
        label = (try? c.decode(String.self, forKey: .label))
            ?? (try? c.decode(String.self, forKey: .title))
            ?? ""
        detail = (try? c.decode(String.self, forKey: .detail))
            ?? (try? c.decode(String.self, forKey: .desc))
            ?? (try? c.decode(String.self, forKey: .description))
            ?? ""
        recommended = (try? c.decode(Bool.self, forKey: .recommended)) ?? false
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(label, forKey: .label)
        try c.encode(detail, forKey: .detail)
        try c.encode(recommended, forKey: .recommended)
    }

    init(label: String, detail: String = "", recommended: Bool = false) {
        self.label = label
        self.detail = detail
        self.recommended = recommended
    }
}

struct QuestionPromptItem: Codable, Equatable, Hashable, Identifiable, Sendable {
    var id: String
    var question: String
    var context: String
    var options: [QuestionOptionItem]
    var allowFreeform: Bool

    enum CodingKeys: String, CodingKey {
        case id, question, prompt, title, context, summary, options
        case allowFreeform = "allow_freeform"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? UUID().uuidString
        question = (try? c.decode(String.self, forKey: .question))
            ?? (try? c.decode(String.self, forKey: .prompt))
            ?? (try? c.decode(String.self, forKey: .title))
            ?? ""
        context = (try? c.decode(String.self, forKey: .context))
            ?? (try? c.decode(String.self, forKey: .summary))
            ?? ""
        options = ((try? c.decode([QuestionOptionItem].self, forKey: .options)) ?? [])
            .filter { !$0.label.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
        allowFreeform = (try? c.decode(Bool.self, forKey: .allowFreeform)) ?? true
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(id, forKey: .id)
        try c.encode(question, forKey: .question)
        try c.encode(context, forKey: .context)
        try c.encode(options, forKey: .options)
        try c.encode(allowFreeform, forKey: .allowFreeform)
    }

    init(
        id: String = UUID().uuidString,
        question: String,
        context: String = "",
        options: [QuestionOptionItem] = [],
        allowFreeform: Bool = true
    ) {
        self.id = id
        self.question = question
        self.context = context
        self.options = options
        self.allowFreeform = allowFreeform
    }
}

struct PendingQuestion: Codable, Equatable, Hashable, Sendable {
    var id: String
    var prompt: String
    var context: String
    var optionItems: [QuestionOptionItem]
    var options: [String]
    var questions: [QuestionPromptItem]
    var allowFreeform: Bool
    var category: String
    var risk: String
    var created: Int

    enum CodingKeys: String, CodingKey {
        case id, prompt, question, context, summary, options, questions, category, risk, created
        case allowFreeform = "allow_freeform"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? ""
        prompt = (try? c.decode(String.self, forKey: .prompt))
            ?? (try? c.decode(String.self, forKey: .question))
            ?? ""
        context = (try? c.decode(String.self, forKey: .context))
            ?? (try? c.decode(String.self, forKey: .summary))
            ?? ""
        let decodedOpts = ((try? c.decode([QuestionOptionItem].self, forKey: .options)) ?? [])
            .filter { !$0.label.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
        optionItems = decodedOpts
        options = decodedOpts.map(\.label)
        let decodedQs = ((try? c.decode([QuestionPromptItem].self, forKey: .questions)) ?? [])
            .filter { !$0.question.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
        if !decodedQs.isEmpty {
            questions = decodedQs
        } else if !prompt.isEmpty {
            questions = [
                QuestionPromptItem(
                    id: "q1",
                    question: prompt,
                    context: context,
                    options: decodedOpts,
                    allowFreeform: (try? c.decode(Bool.self, forKey: .allowFreeform)) ?? true
                )
            ]
        } else {
            questions = []
        }
        allowFreeform = (try? c.decode(Bool.self, forKey: .allowFreeform)) ?? true
        category = (try? c.decode(String.self, forKey: .category)) ?? ""
        risk = (try? c.decode(String.self, forKey: .risk)) ?? ""
        created = (try? c.decode(Int.self, forKey: .created)) ?? 0
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(id, forKey: .id)
        try c.encode(prompt, forKey: .prompt)
        try c.encode(context, forKey: .context)
        try c.encode(optionItems, forKey: .options)
        try c.encode(questions, forKey: .questions)
        try c.encode(allowFreeform, forKey: .allowFreeform)
        try c.encode(category, forKey: .category)
        try c.encode(risk, forKey: .risk)
        try c.encode(created, forKey: .created)
    }
}

// MARK: - Smart Work Tracks & Code Changes

enum WorkTrackStateHelper {
    static func isOpen(_ state: String) -> Bool {
        state != "done" && state != "cancelled"
    }

    static func sortOrder(_ state: String) -> Int {
        switch state {
        case "waiting_me": return 0
        case "active": return 1
        case "hold": return 2
        case "waiting_ext": return 3
        case "done": return 4
        case "cancelled": return 5
        default: return 9
        }
    }

    static func displayLabel(state: String, hostStatus: String) -> String {
        switch state {
        case "waiting_me": return "待我处理"
        case "active":
            let hs = hostStatus.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            return (hs == "running" || hs == "queued") ? "推进中" : "待续做"
        case "hold": return "已暂缓"
        case "waiting_ext": return "等待外部"
        case "done": return "已完成"
        case "cancelled": return "已取消"
        default: return "跟进中"
        }
    }

    static func tone(state: String) -> SemanticTone {
        switch state {
        case "waiting_me": return .warn
        case "active": return .info
        case "done": return .ok
        default: return .neutral
        }
    }
}

struct WorkTrackSummary: Codable, Identifiable, Equatable, Hashable, Sendable {
    var id: String
    var state: String
    var hostStatus: String
    var progressSummary: String
    var nextAction: String
    var subtasksTotal: Int
    var subtasksDone: Int
    var canAiSelfReview: Bool
    var snoozeUntil: Int
    var origin: String
    var autoReason: String
    var isForgotten: Bool
    var revision: Int
    var updated: Int

    enum CodingKeys: String, CodingKey {
        case id, state, origin, revision, updated
        case hostStatus = "host_status"
        case progressSummary = "progress_summary"
        case nextAction = "next_action"
        case subtasksTotal = "subtasks_total"
        case subtasksDone = "subtasks_done"
        case canAiSelfReview = "can_ai_self_review"
        case snoozeUntil = "snooze_until"
        case autoReason = "auto_reason"
        case isForgotten = "is_forgotten"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? ""
        state = (try? c.decode(String.self, forKey: .state)) ?? "active"
        hostStatus = (try? c.decode(String.self, forKey: .hostStatus)) ?? ""
        progressSummary = (try? c.decode(String.self, forKey: .progressSummary)) ?? ""
        nextAction = (try? c.decode(String.self, forKey: .nextAction)) ?? ""
        subtasksTotal = (try? c.decode(Int.self, forKey: .subtasksTotal)) ?? 0
        subtasksDone = (try? c.decode(Int.self, forKey: .subtasksDone)) ?? 0
        canAiSelfReview = (try? c.decode(Bool.self, forKey: .canAiSelfReview)) ?? false
        snoozeUntil = (try? c.decode(Int.self, forKey: .snoozeUntil)) ?? 0
        origin = (try? c.decode(String.self, forKey: .origin)) ?? "manual"
        autoReason = (try? c.decode(String.self, forKey: .autoReason)) ?? ""
        isForgotten = (try? c.decode(Bool.self, forKey: .isForgotten)) ?? false
        revision = (try? c.decode(Int.self, forKey: .revision)) ?? 1
        updated = (try? c.decode(Int.self, forKey: .updated)) ?? 0
    }

    var isOpen: Bool { WorkTrackStateHelper.isOpen(state) }
    var isLive: Bool {
        state == "active" && ["running", "queued"].contains(hostStatus.lowercased())
    }
    var displayLabel: String { WorkTrackStateHelper.displayLabel(state: state, hostStatus: hostStatus) }
    var tone: SemanticTone { WorkTrackStateHelper.tone(state: state) }
    var shortPreview: String {
        if !nextAction.isEmpty { return "下一步：\(nextAction)" }
        return progressSummary
    }
}

struct WorkTrackItem: Codable, Identifiable, Equatable, Hashable, Sendable {
    var id: String
    var title: String
    var note: String
    var status: String
    var linkedKind: String
    var linkedId: String

    enum CodingKeys: String, CodingKey {
        case id, title, note, status
        case linkedKind = "linked_kind"
        case linkedId = "linked_id"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? UUID().uuidString
        title = (try? c.decode(String.self, forKey: .title)) ?? ""
        note = (try? c.decode(String.self, forKey: .note)) ?? ""
        status = (try? c.decode(String.self, forKey: .status)) ?? "todo"
        linkedKind = (try? c.decode(String.self, forKey: .linkedKind)) ?? ""
        linkedId = (try? c.decode(String.self, forKey: .linkedId)) ?? ""
    }

    var isDone: Bool { status == "done" }
}

struct WorkTrackDetail: Codable, Identifiable, Equatable, Sendable {
    var id: String
    var entityKind: String
    var entityId: String
    var state: String
    var hostStatus: String
    var progressSummary: String
    var nextAction: String
    var autoReason: String
    var origin: String
    var snoozeUntil: Int
    var revision: Int
    var subtasksTotal: Int
    var subtasksDone: Int
    var canAiSelfReview: Bool
    var items: [WorkTrackItem]

    enum CodingKeys: String, CodingKey {
        case id, state, origin, revision, items
        case entityKind = "entity_kind"
        case entityId = "entity_id"
        case hostStatus = "host_status"
        case progressSummary = "progress_summary"
        case nextAction = "next_action"
        case autoReason = "auto_reason"
        case snoozeUntil = "snooze_until"
        case subtasksTotal = "subtasks_total"
        case subtasksDone = "subtasks_done"
        case canAiSelfReview = "can_ai_self_review"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? ""
        entityKind = (try? c.decode(String.self, forKey: .entityKind)) ?? "task"
        entityId = (try? c.decode(String.self, forKey: .entityId)) ?? ""
        state = (try? c.decode(String.self, forKey: .state)) ?? "active"
        hostStatus = (try? c.decode(String.self, forKey: .hostStatus)) ?? ""
        progressSummary = (try? c.decode(String.self, forKey: .progressSummary)) ?? ""
        nextAction = (try? c.decode(String.self, forKey: .nextAction)) ?? ""
        autoReason = (try? c.decode(String.self, forKey: .autoReason)) ?? ""
        origin = (try? c.decode(String.self, forKey: .origin)) ?? "manual"
        snoozeUntil = (try? c.decode(Int.self, forKey: .snoozeUntil)) ?? 0
        revision = (try? c.decode(Int.self, forKey: .revision)) ?? 1
        subtasksTotal = (try? c.decode(Int.self, forKey: .subtasksTotal)) ?? 0
        subtasksDone = (try? c.decode(Int.self, forKey: .subtasksDone)) ?? 0
        canAiSelfReview = (try? c.decode(Bool.self, forKey: .canAiSelfReview)) ?? false
        items = (try? c.decode([WorkTrackItem].self, forKey: .items)) ?? []
    }

    var isOpen: Bool { WorkTrackStateHelper.isOpen(state) }
    var isLive: Bool {
        state == "active" && ["running", "queued"].contains(hostStatus.lowercased())
    }
    var displayLabel: String { WorkTrackStateHelper.displayLabel(state: state, hostStatus: hostStatus) }
    var tone: SemanticTone { WorkTrackStateHelper.tone(state: state) }
    var canShowAiSelfReviewButton: Bool {
        entityKind == "task" && state == "active" && !isLive
    }
}

struct TaskTurnChangeSummary: Codable, Identifiable, Equatable, Hashable, Sendable {
    var id: String
    var round: Int
    var branch: String
    var filesCount: Int
    var added: Int
    var removed: Int
    var truncated: Bool
    var updated: Int

    enum CodingKeys: String, CodingKey {
        case id, round, branch, added, removed, truncated, updated
        case filesCount = "files_count"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        round = (try? c.decode(Int.self, forKey: .round)) ?? 1
        id = (try? c.decode(String.self, forKey: .id)) ?? "r-\(round)"
        branch = (try? c.decode(String.self, forKey: .branch)) ?? ""
        filesCount = (try? c.decode(Int.self, forKey: .filesCount)) ?? 0
        added = (try? c.decode(Int.self, forKey: .added)) ?? 0
        removed = (try? c.decode(Int.self, forKey: .removed)) ?? 0
        truncated = (try? c.decode(Bool.self, forKey: .truncated)) ?? false
        updated = (try? c.decode(Int.self, forKey: .updated)) ?? 0
    }
}

struct CodeDiffLine: Codable, Equatable, Sendable {
    var type: String
    var oldNo: Int?
    var newNo: Int?
    var text: String

    enum CodingKeys: String, CodingKey {
        case type, text
        case oldNo = "old_no"
        case newNo = "new_no"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        type = (try? c.decode(String.self, forKey: .type)) ?? "ctx"
        oldNo = try? c.decodeIfPresent(Int.self, forKey: .oldNo)
        newNo = try? c.decodeIfPresent(Int.self, forKey: .newNo)
        text = (try? c.decode(String.self, forKey: .text)) ?? ""
    }
}

struct CodeDiffHunk: Codable, Equatable, Sendable {
    var header: String
    var heading: String
    var oldStart: Int
    var newStart: Int
    var lines: [CodeDiffLine]

    enum CodingKeys: String, CodingKey {
        case header, heading, lines
        case oldStart = "old_start"
        case newStart = "new_start"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        header = (try? c.decode(String.self, forKey: .header)) ?? ""
        heading = (try? c.decode(String.self, forKey: .heading)) ?? ""
        oldStart = (try? c.decode(Int.self, forKey: .oldStart)) ?? 1
        newStart = (try? c.decode(Int.self, forKey: .newStart)) ?? 1
        lines = (try? c.decode([CodeDiffLine].self, forKey: .lines)) ?? []
    }
}

struct CodeChangeFile: Codable, Identifiable, Equatable, Sendable {
    var id: String { path }
    var path: String
    var name: String
    var dir: String
    var status: String
    var added: Int
    var removed: Int
    var binary: Bool
    var oldPath: String
    var truncated: Bool
    var hunks: [CodeDiffHunk]

    enum CodingKeys: String, CodingKey {
        case path, name, dir, status, added, removed, binary, truncated, hunks
        case oldPath = "old_path"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        path = (try? c.decode(String.self, forKey: .path)) ?? ""
        name = (try? c.decode(String.self, forKey: .name)) ?? path
        dir = (try? c.decode(String.self, forKey: .dir)) ?? ""
        status = (try? c.decode(String.self, forKey: .status)) ?? "M"
        added = (try? c.decode(Int.self, forKey: .added)) ?? 0
        removed = (try? c.decode(Int.self, forKey: .removed)) ?? 0
        binary = (try? c.decode(Bool.self, forKey: .binary)) ?? false
        oldPath = (try? c.decode(String.self, forKey: .oldPath)) ?? ""
        truncated = (try? c.decode(Bool.self, forKey: .truncated)) ?? false
        hunks = (try? c.decode([CodeDiffHunk].self, forKey: .hunks)) ?? []
    }
}

struct CodeChangeReview: Codable, Sendable {
    var branch: String
    var filesCount: Int
    var added: Int
    var removed: Int
    var truncated: Bool
    var rounds: [TaskTurnChangeSummary]
    var files: [CodeChangeFile]

    enum CodingKeys: String, CodingKey {
        case branch, added, removed, truncated, rounds, files
        case filesCount = "files_count"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        branch = (try? c.decode(String.self, forKey: .branch)) ?? ""
        filesCount = (try? c.decode(Int.self, forKey: .filesCount)) ?? 0
        added = (try? c.decode(Int.self, forKey: .added)) ?? 0
        removed = (try? c.decode(Int.self, forKey: .removed)) ?? 0
        truncated = (try? c.decode(Bool.self, forKey: .truncated)) ?? false
        rounds = (try? c.decode([TaskTurnChangeSummary].self, forKey: .rounds)) ?? []
        files = (try? c.decode([CodeChangeFile].self, forKey: .files)) ?? []
    }
}

struct LineGitStatus: Codable, Equatable, Sendable {
    var isGit: Bool
    var branch: String
    var dirty: Bool
    var dirtyCount: Int
    var diffFiles: Int
    var diffAdded: Int
    var diffRemoved: Int
    var ahead: Int
    var behind: Int

    enum CodingKeys: String, CodingKey {
        case branch, dirty, ahead, behind
        case isGit = "is_git"
        case dirtyCount = "dirty_count"
        case diffFiles = "diff_files"
        case diffAdded = "diff_added"
        case diffRemoved = "diff_removed"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        isGit = (try? c.decode(Bool.self, forKey: .isGit)) ?? false
        branch = (try? c.decode(String.self, forKey: .branch)) ?? ""
        dirty = (try? c.decode(Bool.self, forKey: .dirty)) ?? false
        dirtyCount = (try? c.decode(Int.self, forKey: .dirtyCount)) ?? 0
        diffFiles = (try? c.decode(Int.self, forKey: .diffFiles)) ?? 0
        diffAdded = (try? c.decode(Int.self, forKey: .diffAdded)) ?? 0
        diffRemoved = (try? c.decode(Int.self, forKey: .diffRemoved)) ?? 0
        ahead = (try? c.decode(Int.self, forKey: .ahead)) ?? 0
        behind = (try? c.decode(Int.self, forKey: .behind)) ?? 0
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
    var runStartedAt: Int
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
    var track: WorkTrackSummary?

    enum CodingKeys: String, CodingKey {
        case id, title, line, status, reason, priority, revision, created, updated, flow, agent, plan, track
        case currentTitle = "current_title"
        case runStartedAt = "run_started_at"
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
        runStartedAt = (try? c.decode(Int.self, forKey: .runStartedAt)) ?? 0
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
        track = try? c.decode(WorkTrackSummary.self, forKey: .track)
    }

    var isArchived: Bool { archivedAt > 0 }
    var isPinned: Bool { pinnedAt > 0 }
    var isRunning: Bool { ["queued", "running", "publishing"].contains(status) }
    var isExecutingNow: Bool { status == "running" || status == "publishing" }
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
    var posterURL: String?
    var duration: Double?
    var width: Int?
    var height: Int?

    enum CodingKeys: String, CodingKey {
        case id, filename, mime, kind, size, url, duration, width, height
        case posterURL = "poster_url"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? UUID().uuidString
        filename = (try? c.decode(String.self, forKey: .filename)) ?? "image.jpg"
        mime = (try? c.decode(String.self, forKey: .mime)) ?? "image/jpeg"
        let rawKind = (try? c.decode(String.self, forKey: .kind)) ?? ""
        if !rawKind.isEmpty {
            kind = rawKind
        } else if mime.lowercased().hasPrefix("video/") {
            kind = "video"
        } else if mime.lowercased().hasPrefix("image/") {
            kind = "image"
        } else {
            kind = "file"
        }
        size = (try? c.decode(Int.self, forKey: .size)) ?? 0
        url = (try? c.decode(String.self, forKey: .url)) ?? "/api/office/upload/\(id)"
        posterURL = try? c.decode(String.self, forKey: .posterURL)
        duration = try? c.decode(Double.self, forKey: .duration)
        width = try? c.decode(Int.self, forKey: .width)
        height = try? c.decode(Int.self, forKey: .height)
    }

    init(
        id: String,
        filename: String = "image.jpg",
        mime: String = "image/jpeg",
        kind: String = "image",
        size: Int = 0,
        url: String = "",
        posterURL: String? = nil,
        duration: Double? = nil,
        width: Int? = nil,
        height: Int? = nil
    ) {
        self.id = id
        self.filename = filename
        self.mime = mime
        self.kind = kind
        self.size = size
        self.url = url.isEmpty ? "/api/office/upload/\(id)" : url
        self.posterURL = posterURL
        self.duration = duration
        self.width = width
        self.height = height
    }

    var isVideo: Bool {
        kind == "video" || mime.lowercased().hasPrefix("video/")
    }

    var isImage: Bool {
        !isVideo && (kind == "image" || mime.lowercased().hasPrefix("image/"))
    }

    var resolvedPath: String {
        url.isEmpty ? "/api/office/upload/\(id)" : url
    }

    var posterPath: String? {
        if let p = posterURL, !p.isEmpty { return p }
        return nil
    }

    var formattedDuration: String? {
        guard let d = duration, d > 0 else { return nil }
        let total = Int(d.rounded())
        return String(format: "%d:%02d", total / 60, total % 60)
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
    var modelParams: ModelParams
    var created: Int
    var updated: Int
    var runStartedAt: Int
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
    var trackDetail: WorkTrackDetail?
    var turnChanges: [TaskTurnChangeSummary]

    enum CodingKeys: String, CodingKey {
        case id, title, body, criteria, line, status, reason, priority, revision, flow, agent
        case created, updated, steps, turns, events, attachments, delivery, artifacts, plan
        case execMode = "exec_mode"
        case modelParams = "model_params"
        case runStartedAt = "run_started_at"
        case archivedAt = "archived_at"
        case pinnedAt = "pinned_at"
        case ackedAt = "acked_at"
        case pendingQuestion = "pending_question"
        case queuedMessages = "queued_messages"
        case liveActivity = "live_activity"
        case trackDetail = "track_detail"
        case turnChanges = "turn_changes"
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
        modelParams = (try? c.decode(ModelParams.self, forKey: .modelParams)) ?? ModelParams()
        created = (try? c.decode(Int.self, forKey: .created)) ?? 0
        updated = (try? c.decode(Int.self, forKey: .updated)) ?? created
        runStartedAt = (try? c.decode(Int.self, forKey: .runStartedAt)) ?? 0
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
        trackDetail = try? c.decode(WorkTrackDetail.self, forKey: .trackDetail)
        turnChanges = (try? c.decode([TaskTurnChangeSummary].self, forKey: .turnChanges)) ?? []
    }

    var isRunning: Bool { ["queued", "running", "publishing"].contains(status) }
    var isExecutingNow: Bool { status == "running" || status == "publishing" }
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
    var track: WorkTrackSummary?

    enum CodingKeys: String, CodingKey {
        case id, line, title, model, updated, created, track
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
        track = try? c.decode(WorkTrackSummary.self, forKey: .track)
    }
}

struct AgentThreadDetail: Codable, Identifiable, Sendable {
    var id: String
    var line: String
    var title: String
    var model: String
    var execAgent: String
    var messages: [AgentMessage]
    var trackDetail: WorkTrackDetail?

    enum CodingKeys: String, CodingKey {
        case id, line, title, model, messages
        case execAgent = "exec_agent"
        case trackDetail = "track_detail"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? ""
        line = (try? c.decode(String.self, forKey: .line)) ?? ""
        title = (try? c.decode(String.self, forKey: .title)) ?? "新会话"
        model = (try? c.decode(String.self, forKey: .model)) ?? ""
        execAgent = (try? c.decode(String.self, forKey: .execAgent)) ?? ""
        messages = (try? c.decode([AgentMessage].self, forKey: .messages)) ?? []
        trackDetail = try? c.decode(WorkTrackDetail.self, forKey: .trackDetail)
    }

    init(
        id: String = "",
        line: String = "",
        title: String = "新会话",
        model: String = "",
        execAgent: String = "",
        messages: [AgentMessage] = [],
        trackDetail: WorkTrackDetail? = nil
    ) {
        self.id = id
        self.line = line
        self.title = title
        self.model = model
        self.execAgent = execAgent
        self.messages = messages
        self.trackDetail = trackDetail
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
        case "goal_proposal": return "专项"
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

// MARK: - Bot Group Models (GET /api/bot/group & Multi-Bot Collaboration)

struct BotGroupMember: Codable, Identifiable, Equatable, Hashable, Sendable {
    var id: String
    var name: String
    var role: String
    var shape: String
    var color: String
    var line: String
    var lineName: String
    var isMaster: Bool
    var status: String
    var statusLabel: String
    var progressText: String
    var focusTitle: String
    var threadId: String

    enum CodingKeys: String, CodingKey {
        case id, name, role, shape, color, line, status
        case lineName = "line_name"
        case isMaster = "is_master"
        case statusLabel = "status_label"
        case progressText = "progress_text"
        case focusTitle = "focus_title"
        case threadId = "thread_id"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let rawId = ((try? c.decode(String.self, forKey: .id)) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let resolvedId = rawId.isEmpty ? "master" : rawId
        id = resolvedId

        if let b = try? c.decode(Bool.self, forKey: .isMaster) {
            isMaster = b
        } else if let i = try? c.decode(Int.self, forKey: .isMaster) {
            isMaster = i != 0
        } else {
            isMaster = (resolvedId == "master")
        }

        let decodedName = ((try? c.decode(String.self, forKey: .name)) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        name = decodedName.isEmpty ? (isMaster ? "Veeco Bot" : "专职 Bot") : decodedName

        let decodedRole = ((try? c.decode(String.self, forKey: .role)) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        role = decodedRole.isEmpty ? (isMaster ? "跨工作线全局调度" : "工作线专职协作") : decodedRole

        let decodedShape = ((try? c.decode(String.self, forKey: .shape)) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        shape = decodedShape.isEmpty ? (isMaster ? "closeup-rabbit" : "cloud") : decodedShape

        let decodedColor = ((try? c.decode(String.self, forKey: .color)) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        color = decodedColor.isEmpty ? (isMaster ? "berry" : "mist") : decodedColor

        line = (try? c.decode(String.self, forKey: .line)) ?? ""
        lineName = (try? c.decode(String.self, forKey: .lineName)) ?? ""
        status = (try? c.decode(String.self, forKey: .status)) ?? "idle"
        statusLabel = (try? c.decode(String.self, forKey: .statusLabel)) ?? ""
        progressText = (try? c.decode(String.self, forKey: .progressText)) ?? ""
        focusTitle = (try? c.decode(String.self, forKey: .focusTitle)) ?? ""
        threadId = (try? c.decode(String.self, forKey: .threadId)) ?? ""
    }

    init(
        id: String = "master",
        name: String = "Veeco Bot",
        role: String = "跨工作线全局调度",
        shape: String = "closeup-rabbit",
        color: String = "berry",
        line: String = "",
        lineName: String = "",
        isMaster: Bool = true,
        status: String = "idle",
        statusLabel: String = "",
        progressText: String = "",
        focusTitle: String = "",
        threadId: String = ""
    ) {
        self.id = id
        self.name = name
        self.role = role
        self.shape = shape
        self.color = color
        self.line = line
        self.lineName = lineName
        self.isMaster = isMaster
        self.status = status
        self.statusLabel = statusLabel
        self.progressText = progressText
        self.focusTitle = focusTitle
        self.threadId = threadId
    }

    static let defaultMaster = BotGroupMember(
        id: "master",
        name: "Veeco Bot",
        role: "跨工作线全局调度",
        shape: "closeup-rabbit",
        color: "berry",
        line: "",
        lineName: "",
        isMaster: true,
        status: "idle",
        statusLabel: "随时待命",
        progressText: "",
        focusTitle: "",
        threadId: ""
    )

    var shortDisplayName: String {
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.isEmpty {
            return isMaster ? "Veeco Bot" : "Bot"
        }
        if trimmed.count > 16 {
            return String(trimmed.prefix(15)) + "…"
        }
        return trimmed
    }

    var effectiveStatusLabel: String {
        let clean = statusLabel.trimmingCharacters(in: .whitespacesAndNewlines)
        if !clean.isEmpty { return clean }
        switch status.lowercased() {
        case "running", "working", "busy", "active": return "推进中"
        case "queued": return "排队中"
        case "attention", "waiting", "blocked", "question", "urgent": return "待拍板"
        case "done", "completed": return "已就绪"
        default: return isMaster ? "随时待命" : "待命中"
        }
    }

    var statusTone: SemanticTone {
        switch status.lowercased() {
        case "blocked", "error": return .danger
        case "attention", "waiting", "question", "urgent": return .warn
        case "running", "working", "busy", "active", "queued": return .info
        case "done", "completed": return .ok
        default: return .neutral
        }
    }

    var isRunningWork: Bool {
        ["running", "working", "busy", "active", "queued"].contains(status.lowercased())
    }

    var isUrgentWork: Bool {
        ["attention", "waiting", "blocked", "question", "urgent", "error"].contains(status.lowercased())
    }

    var hasActiveOrUrgentWork: Bool {
        isRunningWork || isUrgentWork
    }
}

struct BotGroupPayload: Codable, Equatable, Sendable {
    var members: [BotGroupMember]

    enum CodingKeys: String, CodingKey {
        case members, items, group
    }

    private struct NestedGroup: Codable {
        var members: [BotGroupMember] = []
    }

    init(members: [BotGroupMember] = []) {
        self.members = members
    }

    init(from decoder: Decoder) throws {
        if let single = try? decoder.singleValueContainer(),
           let direct = try? single.decode([BotGroupMember].self) {
            members = direct
            return
        }
        let c = try decoder.container(keyedBy: CodingKeys.self)
        if let list = try? c.decode([BotGroupMember].self, forKey: .members) {
            members = list
        } else if let items = try? c.decode([BotGroupMember].self, forKey: .items) {
            members = items
        } else if let nested = try? c.decode(NestedGroup.self, forKey: .group) {
            members = nested.members
        } else {
            members = []
        }
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(members, forKey: .members)
    }
}

// MARK: - Secondary Modules (Goals, Schedules, Knowledge, Artifacts, Terminal)

struct GoalItem: Codable, Identifiable, Equatable, Hashable, Sendable {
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
        title = (try? c.decode(String.self, forKey: .title)) ?? "专项"
        status = (try? c.decode(String.self, forKey: .status)) ?? "active"
        summary = (try? c.decode(String.self, forKey: .summary)) ?? ""
        progress = (try? c.decode(Int.self, forKey: .progress)) ?? 0
        totalTasks = (try? c.decode(Int.self, forKey: .totalTasks)) ?? 0
        doneTasks = (try? c.decode(Int.self, forKey: .doneTasks)) ?? 0
        updated = (try? c.decode(Int.self, forKey: .updated)) ?? 0
    }

    var effectiveProgress: Int {
        if progress > 0 { return min(100, max(0, progress)) }
        if totalTasks > 0 {
            return min(100, max(0, Int((Double(doneTasks) / Double(totalTasks) * 100.0).rounded())))
        }
        return status == "done" ? 100 : 0
    }

    var statusDisplayLabel: String {
        switch status.lowercased() {
        case "planning", "draft": return "方案共创中"
        case "active", "running": return "推进中"
        case "blocked": return "受阻"
        case "review": return "待审阅"
        case "done", "completed": return "已完成"
        case "paused", "hold": return "已暂缓"
        default: return status.isEmpty ? "推进中" : status
        }
    }

    var statusTone: SemanticTone {
        switch status.lowercased() {
        case "blocked": return .danger
        case "review": return .warn
        case "done", "completed": return .ok
        case "paused", "hold": return .neutral
        default: return .info
        }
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
    var enabledCustomAgents: [String]
    var enabledModelAgents: [String]
    var agentOrder: [String]
    var routingRoleActive: Bool
    var preferredExecAgent: String
    var agentModels: [AgentModelSpec]

    private struct DefaultEngineObject: Codable {
        var agent: String?
    }

    private struct RoutingObject: Codable {
        var mode: String?
        var effective: Bool?
    }

    enum CodingKeys: String, CodingKey {
        case routing
        case defaultEngine = "default_engine"
        case enabledCliAgents = "enabled_cli_agents"
        case enabledCustomAgents = "enabled_custom_agents"
        case enabledModelAgents = "enabled_model_agents"
        case agentOrder = "agent_order"
        case routingRoleActive = "routing_role_active"
        case preferredExecAgent = "preferred_exec_agent"
        case agentModels = "agent_models"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        if let str = try? c.decode(String.self, forKey: .defaultEngine) {
            defaultEngine = str
        } else if let obj = try? c.decode(DefaultEngineObject.self, forKey: .defaultEngine), let ag = obj.agent {
            defaultEngine = ag
        } else {
            defaultEngine = "auto"
        }
        enabledCliAgents = (try? c.decode([String].self, forKey: .enabledCliAgents)) ?? []
        enabledCustomAgents = (try? c.decode([String].self, forKey: .enabledCustomAgents)) ?? []
        enabledModelAgents = (try? c.decode([String].self, forKey: .enabledModelAgents)) ?? []
        agentOrder = (try? c.decode([String].self, forKey: .agentOrder)) ?? []
        if let flag = try? c.decode(Bool.self, forKey: .routingRoleActive) {
            routingRoleActive = flag
        } else if let rObj = try? c.decode(RoutingObject.self, forKey: .routing) {
            routingRoleActive = (rObj.mode == "role") && (rObj.effective ?? false)
        } else {
            routingRoleActive = false
        }
        preferredExecAgent = (try? c.decode(String.self, forKey: .preferredExecAgent)) ?? ""
        agentModels = (try? c.decode([AgentModelSpec].self, forKey: .agentModels)) ?? []
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(defaultEngine, forKey: .defaultEngine)
        try c.encode(enabledCliAgents, forKey: .enabledCliAgents)
        try c.encode(enabledCustomAgents, forKey: .enabledCustomAgents)
        try c.encode(enabledModelAgents, forKey: .enabledModelAgents)
        try c.encode(agentOrder, forKey: .agentOrder)
        try c.encode(routingRoleActive, forKey: .routingRoleActive)
        try c.encode(preferredExecAgent, forKey: .preferredExecAgent)
        try c.encode(agentModels, forKey: .agentModels)
    }

    init(
        defaultEngine: String = "auto",
        enabledCliAgents: [String] = [],
        enabledCustomAgents: [String] = [],
        enabledModelAgents: [String] = [],
        agentOrder: [String] = [],
        routingRoleActive: Bool = false,
        preferredExecAgent: String = "",
        agentModels: [AgentModelSpec] = []
    ) {
        self.defaultEngine = defaultEngine
        self.enabledCliAgents = enabledCliAgents
        self.enabledCustomAgents = enabledCustomAgents
        self.enabledModelAgents = enabledModelAgents
        self.agentOrder = agentOrder
        self.routingRoleActive = routingRoleActive
        self.preferredExecAgent = preferredExecAgent
        self.agentModels = agentModels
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
        "结合附带视频补充处理",
        "结合附带视频继续处理",
        "分析所附文件与图片内容并给出结论",
        "分析所附图片内容并给出结论",
        "分析所附视频内容并给出结论",
        "请分析附带图片",
        "请分析附带视频",
        "请分析附带文件与图片",
        "请分析附带内容",
    ]

    static func defaultAttachmentPrompt(for attachments: [UploadedAttachment], kind: String = "analyze") -> String {
        let hasVideo = attachments.contains(where: \.isVideo)
        let hasImage = attachments.contains(where: \.isImage)
        let hasFile = attachments.contains { !$0.isVideo && !$0.isImage }
        switch kind {
        case "supplement":
            if hasVideo && !hasImage && !hasFile { return "结合附带视频补充处理" }
            return "结合附带文件与图片补充处理"
        case "followup":
            if hasVideo && !hasImage && !hasFile { return "结合附带视频继续处理" }
            return "结合附带文件与图片继续处理"
        case "chat":
            if hasVideo && !hasImage && !hasFile { return "请分析附带视频" }
            return "请分析附带文件与图片"
        default:
            if hasVideo && !hasImage && !hasFile { return "分析所附视频内容并给出结论" }
            return "分析所附文件与图片内容并给出结论"
        }
    }

    static func effortDisplayName(_ raw: String) -> String {
        switch raw.lowercased() {
        case "minimal": return "极简"
        case "low": return "低"
        case "medium": return "中"
        case "high": return "高"
        case "xhigh": return "超高"
        case "max": return "极限"
        default: return raw
        }
    }

    static func speedDisplayName(_ raw: String) -> String {
        switch raw.lowercased() {
        case "standard": return "标准"
        case "fast": return "1.5×"
        default: return raw
        }
    }

    static func shortModelDisplayName(_ raw: String) -> String {
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return "默认模型" }
        if let last = trimmed.split(separator: "/").last, !last.isEmpty {
            return String(last)
        }
        return trimmed
    }

    static func compactModelDisplayName(_ raw: String, label: String? = nil, maxLength: Int = 18) -> String {
        let preferred = (label ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let base = preferred.isEmpty ? shortModelDisplayName(raw) : preferred
        var s = base
        // Strip verbose date stamps or orchestration tags so composer pill fits cleanly on 390pt phones
        s = s.replacingOccurrences(of: #"\s*\([^\)]*\)\s*$"#, with: "", options: .regularExpression)
        s = s.replacingOccurrences(of: #"-20\d{6}$"#, with: "", options: .regularExpression)
        s = s.replacingOccurrences(of: #"-orchestrator-"#, with: "-", options: .caseInsensitive)
        s = s.replacingOccurrences(of: #"-preview$"#, with: "", options: .caseInsensitive)
        s = s.replacingOccurrences(of: #"-latest$"#, with: "", options: .caseInsensitive)
        s = s.trimmingCharacters(in: .whitespacesAndNewlines)
        if s.count > maxLength, maxLength >= 6 {
            return String(s.prefix(maxLength - 1)) + "…"
        }
        return s.isEmpty ? "默认模型" : s
    }

    static func modelIncludesEffortSuffix(_ modelName: String, effort: String) -> Bool {
        let lowModel = modelName.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let lowEff = effort.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !lowModel.isEmpty, !lowEff.isEmpty else { return false }
        return lowModel.hasSuffix("-\(lowEff)")
            || lowModel.hasSuffix(" \(lowEff)")
            || lowModel.hasSuffix("(\(lowEff))")
    }

    static func compactAgentDisplayName(_ raw: String, label: String? = nil) -> String {
        let low = raw.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        switch low {
        case "", "auto": return "自动"
        case "chat": return "对话"
        case "antigravity": return "Antigravity"
        case "codex": return "Codex"
        case "claude": return "Claude"
        case "gemini_cli": return "Gemini"
        case "deepseek": return "DeepSeek"
        case "local": return "归档"
        default:
            let base = (label ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            var display = base.isEmpty ? agentDisplayName(raw) : base
            if display.count > 11 {
                display = display
                    .replacingOccurrences(of: #"\s+(?:CLI|Code|Agent)$"#, with: "", options: [.regularExpression, .caseInsensitive])
                    .trimmingCharacters(in: .whitespacesAndNewlines)
            }
            if display.count > 12 {
                return String(display.prefix(11)) + "…"
            }
            return display.isEmpty ? "自动" : display
        }
    }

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

    static func chatDividerTimestamp(from unixSeconds: Int) -> String {
        guard unixSeconds > 0 else { return "" }
        let date = Date(timeIntervalSince1970: TimeInterval(unixSeconds))
        let cal = Calendar.current
        let fmt = DateFormatter()
        fmt.locale = Locale(identifier: "zh_CN")
        if cal.isDateInToday(date) {
            fmt.dateFormat = "'今天' HH:mm"
        } else if cal.isDateInYesterday(date) {
            fmt.dateFormat = "'昨天' HH:mm"
        } else if cal.component(.year, from: date) == cal.component(.year, from: Date()) {
            fmt.dateFormat = "M月d日 HH:mm"
        } else {
            fmt.dateFormat = "yyyy年M月d日 HH:mm"
        }
        return fmt.string(from: date)
    }

    static func compactTokenCount(_ tokens: Int) -> String {
        guard tokens > 0 else { return "0" }
        if tokens >= 1_000_000 {
            return String(format: "%.1fM", Double(tokens) / 1_000_000.0)
        }
        if tokens >= 1_000 {
            return String(format: "%.1fK", Double(tokens) / 1_000.0)
        }
        return "\(tokens)"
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
                let slug = String(raw.dropFirst(4)).lowercased()
                switch slug {
                case "cursor_agent": return "Cursor"
                case "hermes": return "Hermes"
                case "openclaw": return "OpenClaw"
                case "opencode": return "OpenCode"
                default: return slug.replacingOccurrences(of: "_", with: " ").capitalized
                }
            }
            if raw.hasPrefix("model:") {
                return String(raw.dropFirst(6))
            }
            return raw
        }
    }
}
