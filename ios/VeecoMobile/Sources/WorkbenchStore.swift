import Foundation
import Observation
import PhotosUI
import SwiftUI
import UIKit
import UniformTypeIdentifiers

struct ToastNotice: Identifiable, Equatable, Sendable {
    let id = UUID()
    let message: String
    let isError: Bool
}

@MainActor
@Observable
final class WorkbenchStore {
    let connection: ConnectionManager
    var api: VeecoAPIClient { connection.api }
    let liveActivity = LiveActivityManager()
    let liveStage = LiveStageController()
    let voice = VoiceInputController()

    var state: WorkbenchState = .empty
    var crossHostAttention: [CrossHostAttentionItem] = []
    var selectedLineID: String = "" // empty = all lines
    var isRefreshing: Bool = false
    var hasLoadedOnce: Bool = false
    var lastError: String = ""
    var toast: ToastNotice?
    var requestedTab: MainTab?

    // Active conversation state for Chat tab (defaults to nil = New Chat, matching Web)
    var activeChatTaskID: String?
    var activeThreadID: String?
    var activeThread: AgentThreadDetail?
    var isLoadingThread: Bool = false
    var isSendingChat: Bool = false

    // Multi-Bot Collaboration Group state (v0.3 Grok Bot Mode)
    var botMembers: [BotGroupMember] = [.defaultMaster]
    var activeBotID: String = "master"
    var botThreads: [String: AgentThreadDetail] = [:]
    var isLoadingBotThread: Bool = false

    // Locally remembered fallback execution engine (stays synced with Mac server)
    var localPreferredAgent: String = UserDefaults.standard.string(forKey: "veeco.ios.last_exec_agent") ?? ""

    private var lastETag: String?
    private var pendingDeletedTaskIDs: Set<String> = []
    private var botThreadETags: [String: String] = [:]
    private var inFlightBotThreadIDs: Set<String> = []
    private var hasFetchedLegacyBotGroup = false
    private var hasPrefetchedInitialBotThread = false
    private var pollTask: Task<Void, Never>?
    private var toastTask: Task<Void, Never>?
    private var backgroundSyncTask: Task<Void, Never>?
    private var backgroundTaskID: UIBackgroundTaskIdentifier = .invalid
    private var isManualPullRefreshing: Bool = false
    private var inFlightRefresh: Task<Void, Never>?
    private var inFlightRefreshIsForced = false

    private var taskDetailCache: [String: TaskDetail] = [:]
    private var taskDetailETags: [String: String] = [:]
    private var taskDetailCacheOrder: [String] = []
    private let maxCachedTaskDetails = 25

    private var consecutiveRefreshFailures: Int = 0
    private var offlineRetrySeconds: UInt64 = 5

    private struct CachedWorkbenchSnapshot: Codable, Sendable {
        var hostKey: String
        var etag: String?
        var state: WorkbenchState
        var botMembers: [BotGroupMember]
        var activeBotID: String
        var botThreads: [String: AgentThreadDetail]
        var botThreadETags: [String: String]
        var savedAt: Int
    }

    init(connection: ConnectionManager) {
        self.connection = connection
        self.liveStage.connection = connection
        self.hydrateFromLocalCacheIfMatching()
        self.connection.onReadyForSync = { [weak self] in
            await self?.refresh(force: false)
        }
        self.connection.onProfileUnbound = { [weak self] in
            self?.clearLocalCacheAndResetState()
        }
        self.connection.onHostSwitched = { [weak self] in
            guard let self else { return }
            self.resetInMemoryStateForHostSwitch()
            self.hydrateFromLocalCacheIfMatching()
        }
    }

    private var currentCacheHostKey: String {
        guard let p = connection.profile else { return "" }
        return "\(p.stableID)|\(p.hostname)|\(p.lanURL)|\(p.tailscaleURL)|\(p.normalizedFingerprint.prefix(16))"
    }

    private nonisolated static func snapshotCacheFileURL(hostID: String = "default") -> URL? {
        let safe = hostID.isEmpty ? "default" : hostID
        return FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first?
            .appendingPathComponent("veeco-workbench-cache-\(safe).json")
    }

    private func hydrateFromLocalCacheIfMatching() {
        let hostKey = currentCacheHostKey
        let hid = connection.profile?.stableID ?? "default"
        guard !hostKey.isEmpty,
              let url = Self.snapshotCacheFileURL(hostID: hid),
              let data = try? Data(contentsOf: url),
              let snap = try? JSONDecoder().decode(CachedWorkbenchSnapshot.self, from: data),
              snap.hostKey == hostKey else {
            return
        }
        state = snap.state
        lastETag = snap.etag
        if !snap.botMembers.isEmpty {
            botMembers = snap.botMembers
        } else if let embedded = snap.state.botGroup?.members, !embedded.isEmpty {
            botMembers = embedded
        }
        if botMembers.contains(where: { $0.id == snap.activeBotID }) {
            activeBotID = snap.activeBotID
        }
        botThreads = snap.botThreads
        botThreadETags = snap.botThreadETags
        if let activeTh = botThreads[activeBot.id] {
            activeThread = activeTh
            activeThreadID = activeTh.id.isEmpty ? nil : activeTh.id
        }
        hasLoadedOnce = true
    }

    private func persistLocalCache() {
        let hostKey = currentCacheHostKey
        guard !hostKey.isEmpty, hasLoadedOnce else { return }
        var trimmedThreads: [String: AgentThreadDetail] = [:]
        var persistedThreadETags = botThreadETags
        for (botID, th) in botThreads {
            var copy = th
            if copy.messages.count > 40 {
                copy.messages = Array(copy.messages.suffix(40))
                persistedThreadETags.removeValue(forKey: botID)
            }
            trimmedThreads[botID] = copy
        }
        let snap = CachedWorkbenchSnapshot(
            hostKey: hostKey,
            etag: lastETag,
            state: state,
            botMembers: botMembers,
            activeBotID: activeBotID,
            botThreads: trimmedThreads,
            botThreadETags: persistedThreadETags,
            savedAt: Int(Date().timeIntervalSince1970)
        )
        let hid = connection.profile?.stableID ?? "default"
        Task.detached(priority: .utility) {
            guard let url = Self.snapshotCacheFileURL(hostID: hid),
                  let encoded = try? JSONEncoder().encode(snap) else { return }
            try? encoded.write(to: url, options: [.atomic])
        }
    }

    private func resetInMemoryStateForHostSwitch() {
        lastETag = nil
        botThreadETags.removeAll()
        inFlightBotThreadIDs.removeAll()
        hasFetchedLegacyBotGroup = false
        hasPrefetchedInitialBotThread = false
        taskDetailCache.removeAll()
        taskDetailETags.removeAll()
        taskDetailCacheOrder.removeAll()
        selectedLineID = ""
        state = .empty
        hasLoadedOnce = false
        botMembers = [.defaultMaster]
        activeBotID = "master"
        botThreads.removeAll()
        activeThread = nil
        activeThreadID = nil
        activeChatTaskID = nil
        RemoteImageCache.shared.clearAll()
    }

    func clearLocalCacheAndResetState() {
        let hid = connection.profile?.stableID ?? "default"
        resetInMemoryStateForHostSwitch()
        crossHostAttention.removeAll()
        if let url = Self.snapshotCacheFileURL(hostID: hid) {
            try? FileManager.default.removeItem(at: url)
        }
    }

    func cachedTaskDetail(for taskID: String) -> TaskDetail? {
        taskDetailCache[taskID]
    }

    func cachedTaskDetailETag(for taskID: String) -> String? {
        taskDetailETags[taskID]
    }

    func cacheTaskDetail(_ detail: TaskDetail, etag: String? = nil) {
        guard !detail.id.isEmpty else { return }
        taskDetailCache[detail.id] = detail
        if let etag, !etag.isEmpty {
            taskDetailETags[detail.id] = etag
        } else {
            taskDetailETags.removeValue(forKey: detail.id)
        }
        taskDetailCacheOrder.removeAll { $0 == detail.id }
        taskDetailCacheOrder.append(detail.id)
        if taskDetailCacheOrder.count > maxCachedTaskDetails {
            let evictCount = taskDetailCacheOrder.count - maxCachedTaskDetails
            for _ in 0..<evictCount {
                let evicted = taskDetailCacheOrder.removeFirst()
                taskDetailCache.removeValue(forKey: evicted)
                taskDetailETags.removeValue(forKey: evicted)
            }
        }
    }

    // MARK: - Polling Lifecycle

    func startPolling() {
        stopPolling()
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                guard let self else { return }
                if self.connection.isConnectedAndPaired && !self.isManualPullRefreshing {
                    self.offlineRetrySeconds = 5
                    await self.refresh(force: false)
                    let hasRunning = self.state.tasks.contains { !$0.isArchived && $0.isRunning }
                    let delay: UInt64 = hasRunning ? 3_000_000_000 : 12_000_000_000
                    try? await Task.sleep(nanoseconds: delay)
                } else if self.connection.profile != nil
                    && !self.connection.requiresPairing
                    && !(self.connection.sessionToken ?? "").isEmpty
                    && !self.isManualPullRefreshing {
                    if !self.connection.isProbing {
                        await self.connection.resolveEndpoint(forceReconnect: false)
                    }
                    let waitSecs = self.connection.isConnectedAndPaired ? 3 : self.offlineRetrySeconds
                    if !self.connection.isConnectedAndPaired {
                        self.offlineRetrySeconds = min(20, self.offlineRetrySeconds + 5)
                    } else {
                        self.offlineRetrySeconds = 5
                    }
                    try? await Task.sleep(nanoseconds: waitSecs * 1_000_000_000)
                } else {
                    try? await Task.sleep(nanoseconds: 5_000_000_000)
                }
            }
        }
    }

    func stopPolling() {
        pollTask?.cancel()
        pollTask = nil
    }

    /// Interactive pull-to-refresh entry point:
    /// - Runs in an unstructured task so SwiftUI view updates mid-pull never cancel the request.
    /// - Uses a bounded timeout so stale connections never trap UIRefreshControl open.
    /// - Enforces a brief minimum duration (~360ms) so fast LAN responses don't call endRefreshing() mid-bounce.
    func pullToRefresh(reconnectFirst: Bool = false) async {
        let start = ContinuousClock.now
        isManualPullRefreshing = true
        defer { isManualPullRefreshing = false }

        await Task { @MainActor [weak self] in
            guard let self else { return }
            if reconnectFirst || !self.connection.isConnectedAndPaired {
                await self.connection.resolveEndpoint(forceReconnect: false)
            }
            await self.refresh(force: true, timeout: 8)
        }.value

        let elapsed = start.duration(to: .now)
        let minVisible = Duration.milliseconds(360)
        if elapsed < minVisible {
            try? await Task.sleep(for: minVisible - elapsed)
        }
    }

    func refresh(force: Bool = false, timeout: TimeInterval = 18) async {
        guard connection.isConnectedAndPaired else { return }
        if let existing = inFlightRefresh {
            if !force || inFlightRefreshIsForced {
                await existing.value
                return
            }
            await existing.value
        }
        let task = Task { @MainActor [weak self] in
            guard let self else { return }
            await self.performRefresh(force: force, timeout: timeout)
        }
        inFlightRefresh = task
        inFlightRefreshIsForced = force
        await task.value
        if inFlightRefresh == task {
            inFlightRefresh = nil
            inFlightRefreshIsForced = false
        }
    }

    private func performRefresh(force: Bool, timeout: TimeInterval) async {
        guard connection.isConnectedAndPaired else { return }
        if !hasPrefetchedInitialBotThread {
            hasPrefetchedInitialBotThread = true
            Task { [weak self] in
                await self?.loadActiveBotThread()
            }
        }
        if force { lastETag = nil }
        isRefreshing = true
        defer { isRefreshing = false }
        do {
            let res = try await api.fetchState(etag: lastETag, timeout: timeout)
            if let etag = res.etag { lastETag = etag }
            if !res.notModified, var next = res.state {
                if !pendingDeletedTaskIDs.isEmpty {
                    next.tasks.removeAll { pendingDeletedTaskIDs.contains($0.id) }
                }
                state = next
                connection.syncAuthenticatedTerminalInfo(next.terminal)
                hasLoadedOnce = true
                lastError = ""
                consecutiveRefreshFailures = 0
                if let embeddedMembers = next.botGroup?.members, !embeddedMembers.isEmpty {
                    applyFetchedBotMembers(embeddedMembers)
                } else if !hasFetchedLegacyBotGroup || force {
                    hasFetchedLegacyBotGroup = true
                    if let fetchedMembers = try? await api.fetchBotGroup(line: "") {
                        applyFetchedBotMembers(fetchedMembers)
                    }
                }
                persistLocalCache()
                // Sync ActivityKit and multi-host attention off the critical path
                Task { [weak self] in
                    guard let self else { return }
                    await self.syncLiveActivity()
                    if self.connection.savedHosts.count > 1 {
                        self.crossHostAttention = await self.connection.pollOtherHostsAttention()
                    } else if !self.crossHostAttention.isEmpty {
                        self.crossHostAttention = []
                    }
                }
            } else if res.notModified {
                hasLoadedOnce = true
                lastError = ""
                consecutiveRefreshFailures = 0
                Task { [weak self] in
                    guard let self else { return }
                    await self.syncLiveActivity()
                    if self.connection.savedHosts.count > 1 {
                        self.crossHostAttention = await self.connection.pollOtherHostsAttention()
                    }
                }
            }
        } catch VeecoAPIError.unauthorized {
            lastError = "会话已过期，请重新配对"
        } catch is CancellationError {
            return
        } catch {
            lastError = RelayEndpoint.displayError(error.localizedDescription)
            consecutiveRefreshFailures += 1
            let isLanChannel = connection.activeChannel == .lan || connection.activeChannel == .bonjour || connection.activeChannel == .local
            if isLanChannel || consecutiveRefreshFailures >= 2 {
                consecutiveRefreshFailures = 0
                await connection.handleTransportFailure()
            }
        }
    }

    // MARK: - Scoped Accessors

    func lineName(for id: String) -> String {
        if id.isEmpty { return "全部项目" }
        return state.lines.first(where: { $0.id == id })?.name ?? (id == "personal" ? "个人工作" : id)
    }

    var defaultLineID: String {
        if !selectedLineID.isEmpty, state.lines.contains(where: { $0.id == selectedLineID }) {
            return selectedLineID
        }
        return state.lines.first?.id ?? "personal"
    }

    var scopedCandidates: [CandidateItem] {
        state.candidates.filter { selectedLineID.isEmpty || $0.line == selectedLineID }
    }

    var scopedTasks: [TaskSummary] {
        state.tasks.filter { selectedLineID.isEmpty || $0.line == selectedLineID }
    }

    var scopedWorkflowGates: [WorkflowGateItem] {
        state.pendingWorkflowGates.filter { selectedLineID.isEmpty || $0.line.isEmpty || $0.line == selectedLineID }
    }

    var scopedThreads: [AgentThreadSummary] {
        state.agentThreads.filter { $0.archivedAt == 0 && (selectedLineID.isEmpty || $0.line.isEmpty || $0.line == selectedLineID) }
    }

    var scopedGoals: [GoalItem] {
        state.goals.filter { selectedLineID.isEmpty || $0.line.isEmpty || $0.line == selectedLineID }
    }

    var activeBot: BotGroupMember {
        botMembers.first(where: { $0.id == activeBotID })
            ?? botMembers.first(where: \.isMaster)
            ?? botMembers.first
            ?? .defaultMaster
    }

    var activeBotThread: AgentThreadDetail? {
        botThreads[activeBot.id]
    }

    // An empty chat scope leaves project selection to the secretary.
    var botChatLine: String {
        let bot = activeBot
        if !bot.isMaster && !bot.line.isEmpty { return bot.line }
        return selectedLineID
    }

    var otherBotsHaveUrgentWork: Bool {
        let currentID = activeBot.id
        return botMembers.contains { $0.id != currentID && $0.isUrgentWork }
    }

    var otherBotsHaveActiveWork: Bool {
        let currentID = activeBot.id
        return botMembers.contains { $0.id != currentID && $0.hasActiveOrUrgentWork }
    }

    var decisionCount: Int {
        let cands = scopedCandidates.filter { $0.archivedAt == 0 }.count
        let gates = scopedWorkflowGates.count
        let tasks = scopedTasks.filter { $0.needsDecision }.count
        return cands + gates + tasks
    }

    var unackedDeliveryCount: Int {
        scopedTasks.filter { $0.isUnackedDelivery }.count
    }

    var actionableTasksCount: Int {
        decisionCount + unackedDeliveryCount
    }

    var runningTasksCount: Int {
        scopedTasks.filter { !$0.isArchived && $0.isRunning }.count
    }

    var availableEngines: [String] {
        var list = ["auto"]
        var rawPool: [String] = []
        if let prov = state.providers {
            for a in prov.agentOrder where !rawPool.contains(a) { rawPool.append(a) }
            for a in prov.enabledCliAgents where !rawPool.contains(a) { rawPool.append(a) }
            for a in prov.enabledCustomAgents where !rawPool.contains(a) { rawPool.append(a) }
            for a in prov.enabledModelAgents where !rawPool.contains(a) { rawPool.append(a) }
        }
        let installed = Set(state.terminal?.agents ?? state.agents)
        for a in rawPool {
            guard a != "auto", a != "local", a != "chat", !list.contains(a) else { continue }
            if a.hasPrefix("model:") || a.hasPrefix("cli:") || installed.isEmpty || installed.contains(a) {
                list.append(a)
            }
        }
        let fallbackRaw = state.terminal?.agents ?? state.agents
        for a in fallbackRaw where !list.contains(a) && a != "local" && a != "chat" && a != "auto" {
            list.append(a)
        }
        for fallback in ["antigravity", "codex", "claude"] where !list.contains(fallback) && list.count <= 1 {
            list.append(fallback)
        }
        list.append("local")
        list.append("chat")
        return list
    }

    private func isSelectableExecAgent(_ raw: String) -> Bool {
        let ag = raw.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !ag.isEmpty, ag != "local", ag != "chat" else { return false }
        if ag == "auto" {
            return state.providers?.routingRoleActive == true
        }
        let engines = Set(availableEngines.map { $0.lowercased() })
        if engines.contains(ag) { return true }
        return ag.hasPrefix("model:") || ag.hasPrefix("cli:") || ag.hasPrefix("route:")
    }

    /// Resolve the default engine for a new session, matching Desktop priority:
    /// 1) Line explicit `default_agent`
    /// 2) Server-synced `line_last_exec[lineID]`
    /// 3) Server-synced global `preferred_exec_agent` (from Desktop or Mobile)
    /// 4) Most recent `line_last_exec` across lines
    /// 5) Local iOS remembered `localPreferredAgent`
    /// 6) Server `providers.default_engine`
    /// 7) First enabled CLI engine (unless role routing is active)
    func defaultAgent(forLine lineID: String) -> String {
        let cleanLine = lineID.trimmingCharacters(in: .whitespacesAndNewlines)
        var candidates: [String] = []

        if !cleanLine.isEmpty,
           let lineDef = state.lines.first(where: { $0.id == cleanLine })?.defaultAgent,
           !lineDef.isEmpty {
            candidates.append(lineDef)
        }
        if !cleanLine.isEmpty, let lineLast = state.lineLastExec[cleanLine]?.agent, !lineLast.isEmpty {
            candidates.append(lineLast)
        }
        if let pref = state.uiPrefs?.preferredExecAgent, !pref.isEmpty {
            candidates.append(pref)
        }
        if let provPref = state.providers?.preferredExecAgent, !provPref.isEmpty {
            candidates.append(provPref)
        }
        if let newest = state.lineLastExec.values.max(by: { $0.updated < $1.updated })?.agent, !newest.isEmpty {
            candidates.append(newest)
        }
        if !localPreferredAgent.isEmpty {
            candidates.append(localPreferredAgent)
        }
        if let defEng = state.providers?.defaultEngine, !defEng.isEmpty {
            candidates.append(defEng)
        }

        for cand in candidates {
            let norm = cand.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            if isSelectableExecAgent(norm) {
                return norm
            }
        }

        if state.providers?.routingRoleActive == true {
            return "auto"
        }
        if let firstConcrete = availableEngines.first(where: { $0 != "auto" && $0 != "local" && $0 != "chat" }) {
            return firstConcrete
        }
        return "auto"
    }

    func agentModelSpec(for agentID: String) -> AgentModelSpec? {
        let norm = agentID.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !norm.isEmpty, norm != "auto", norm != "local", norm != "chat" else { return nil }
        return state.providers?.agentModels.first(where: { $0.id.lowercased() == norm })
    }

    func agentDisplayName(_ agentID: String) -> String {
        let norm = agentID.trimmingCharacters(in: .whitespacesAndNewlines)
        if let spec = agentModelSpec(for: norm), !spec.label.isEmpty {
            return spec.label
        }
        return TextClean.agentDisplayName(norm)
    }

    func effectiveModelDisplay(for agentID: String, params: ModelParams) -> String {
        guard let spec = agentModelSpec(for: agentID) else { return "" }
        let m = params.model.isEmpty ? spec.effectiveDefaultModel : params.model
        let eff = params.effort.isEmpty ? (spec.effort.isEmpty ? spec.localDefaultEffort : spec.effort) : params.effort
        let spd = params.speed.isEmpty ? (spec.speed.isEmpty ? spec.localDefaultSpeed : spec.speed) : params.speed
        var parts: [String] = []
        if !m.isEmpty {
            let matchedLabel = spec.models.first(where: { $0.id == m })?.label
            parts.append(TextClean.compactModelDisplayName(m, label: matchedLabel))
        }
        if !eff.isEmpty && !TextClean.modelIncludesEffortSuffix(m, effort: eff) {
            parts.append(TextClean.effortDisplayName(eff))
        }
        if spd == "fast" { parts.append("1.5×") }
        return parts.isEmpty ? "默认模型" : parts.joined(separator: " · ")
    }

    func defaultModelParams(forLine lineID: String, agent: String) -> ModelParams {
        let cleanLine = lineID.trimmingCharacters(in: .whitespacesAndNewlines)
        let normAgent = agent.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if !cleanLine.isEmpty,
           let org = state.lines.first(where: { $0.id == cleanLine }),
           !org.defaultModelParams.isEmpty {
            let lineAgent = org.defaultAgent.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            if lineAgent.isEmpty || lineAgent == normAgent || normAgent.isEmpty || normAgent == "auto" {
                return org.defaultModelParams
            }
        }
        if !cleanLine.isEmpty,
           let last = state.lineLastExec[cleanLine],
           last.agent.lowercased() == normAgent,
           !last.modelParams.isEmpty {
            return last.modelParams
        }
        return ModelParams()
    }

    func recordPreferredAgent(_ agent: String, line: String, modelParams: ModelParams = ModelParams()) {
        let norm = agent.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !norm.isEmpty, norm != "local", norm != "chat" else { return }
        localPreferredAgent = norm
        UserDefaults.standard.set(norm, forKey: "veeco.ios.last_exec_agent")

        let cleanLine = line.trimmingCharacters(in: .whitespacesAndNewlines)
        if state.uiPrefs == nil {
            state.uiPrefs = UIPrefsSnapshot(preferredExecAgent: norm)
        } else {
            state.uiPrefs?.preferredExecAgent = norm
        }
        state.providers?.preferredExecAgent = norm
        if !cleanLine.isEmpty {
            state.lineLastExec[cleanLine] = LineLastExec(agent: norm, updated: Int(Date().timeIntervalSince1970), modelParams: modelParams)
        }

        let client = api
        Task {
            try? await client.savePreferredExecAgent(norm, line: cleanLine)
        }
    }

    /// Concurrent photo/video loader & uploader (up to 3 in-flight) with instant local thumbnail previews.
    func uploadPickedPhotos(
        _ items: [PhotosPickerItem],
        line: String,
        filenamePrefix: String,
        existingCount: Int,
        onPlaceholdersInit: @escaping @MainActor ([UploadingPhotoItem]) -> Void,
        onPlaceholderPreview: @escaping @MainActor (UUID, UIImage) -> Void,
        onPlaceholderProgress: (@MainActor (UUID, String, Double?) -> Void)? = nil,
        onPlaceholderFinished: @escaping @MainActor (UUID, UploadedAttachment?) -> Void
    ) async {
        let slotsLeft = max(0, TextClean.maxAttachments - existingCount)
        guard slotsLeft > 0 else {
            showToast("单条消息最多附带 \(TextClean.maxAttachments) 个附件", isError: true)
            return
        }
        let batch = Array(items.prefix(slotsLeft))
        guard !batch.isEmpty else { return }

        let initialPlaceholders = batch.map { item -> UploadingPhotoItem in
            let types = item.supportedContentTypes
            let isVid = types.contains { $0.conforms(to: .movie) || $0.conforms(to: .video) }
                && !types.contains { $0.conforms(to: .image) }
            return UploadingPhotoItem(isVideo: isVid, statusLabel: isVid ? "读取中" : nil)
        }
        onPlaceholdersInit(initialPlaceholders)

        let indexedEntries = Array(zip(batch.indices, batch)).map { (idx, item) in
            (index: idx, placeholderID: initialPlaceholders[idx].id, item: item, isVideo: initialPlaceholders[idx].isVideo)
        }
        let apiClient = self.api
        var successCount = 0
        let maxConcurrent = 3

        await withTaskGroup(of: (UUID, Result<UploadedAttachment, Error>?).self) { group in
            var nextIdx = 0

            func enqueue(_ entry: (index: Int, placeholderID: UUID, item: PhotosPickerItem, isVideo: Bool)) {
                let seqNum = existingCount + entry.index + 1
                let pid = entry.placeholderID
                let pickerItem = entry.item
                let isVid = entry.isVideo
                group.addTask {
                    if isVid {
                        guard let picked = try? await pickerItem.loadTransferable(type: PickedVideoFile.self) else {
                            return (pid, nil)
                        }
                        defer {
                            try? FileManager.default.removeItem(at: picked.url)
                        }
                        let thumb = await VeecoAPIClient.videoThumbnailImage(from: picked.url, maxDimension: 480)
                        if let thumb {
                            await MainActor.run {
                                onPlaceholderPreview(pid, thumb)
                            }
                        }
                        do {
                            let ext = picked.url.pathExtension.isEmpty ? "mp4" : picked.url.pathExtension
                            let vidName = picked.filename.isEmpty ? "\(filenamePrefix)_\(seqNum).\(ext)" : picked.filename
                            let att = try await apiClient.uploadVideo(
                                line: line,
                                filename: vidName,
                                fileURL: picked.url,
                                existingPoster: thumb,
                                onStageProgress: { label, prog in
                                    guard let onPlaceholderProgress else { return }
                                    Task { @MainActor in
                                        onPlaceholderProgress(pid, label, prog)
                                    }
                                }
                            )
                            return (pid, .success(att))
                        } catch {
                            return (pid, .failure(error))
                        }
                    } else {
                        let filename = "\(filenamePrefix)_\(seqNum).jpg"
                        guard let rawData = try? await pickerItem.loadTransferable(type: Data.self) else {
                            return (pid, nil)
                        }
                        if let thumb = VeecoAPIClient.quickPreviewImage(from: rawData, maxPixelSize: 220) {
                            await MainActor.run {
                                onPlaceholderPreview(pid, thumb)
                            }
                        }
                        do {
                            let att = try await apiClient.uploadImage(line: line, filename: filename, data: rawData)
                            return (pid, .success(att))
                        } catch {
                            return (pid, .failure(error))
                        }
                    }
                }
            }

            while nextIdx < min(maxConcurrent, indexedEntries.count) {
                enqueue(indexedEntries[nextIdx])
                nextIdx += 1
            }

            for await (pid, outcome) in group {
                switch outcome {
                case .success(let att):
                    onPlaceholderFinished(pid, att)
                    successCount += 1
                case .failure(let err):
                    onPlaceholderFinished(pid, nil)
                    showToast(err.localizedDescription, isError: true)
                case nil:
                    onPlaceholderFinished(pid, nil)
                }
                if nextIdx < indexedEntries.count {
                    enqueue(indexedEntries[nextIdx])
                    nextIdx += 1
                }
            }
        }

        if successCount > 0 {
            Haptics.light()
        }
    }

    var recentActiveTasks: [TaskSummary] {
        scopedTasks
            .filter { !$0.isArchived }
            .sorted { lhs, rhs in
                if lhs.isPinned != rhs.isPinned { return lhs.isPinned }
                return lhs.sortTimestamp > rhs.sortTimestamp
            }
    }

    // MARK: - Toast Helper

    func showToast(_ message: String, isError: Bool = false) {
        toastTask?.cancel()
        withAnimation(.snappy(duration: 0.25)) {
            toast = ToastNotice(message: isError ? RelayEndpoint.displayError(message) : message, isError: isError)
        }
        toastTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 2_600_000_000)
            guard !Task.isCancelled else { return }
            await MainActor.run {
                withAnimation(.snappy(duration: 0.2)) {
                    self?.toast = nil
                }
            }
        }
    }

    // MARK: - Actions

    func confirmCandidate(_ cand: CandidateItem) async {
        do {
            try await api.confirmCandidate(id: cand.id, version: cand.version)
            Haptics.success()
            showToast("已确认并开始执行")
            await refresh(force: true)
        } catch {
            Haptics.error()
            showToast(error.localizedDescription, isError: true)
        }
    }

    func ignoreCandidate(_ cand: CandidateItem) async {
        do {
            try await api.ignoreCandidate(id: cand.id, version: cand.version)
            Haptics.light()
            showToast("已忽略该待确认项")
            await refresh(force: true)
        } catch {
            Haptics.error()
            showToast(error.localizedDescription, isError: true)
        }
    }

    func approveWorkflowGate(_ gate: WorkflowGateItem, comment: String = "") async {
        do {
            try await api.decideWorkflowGate(runId: gate.runId, revision: gate.revision, decision: "approve", comment: comment)
            Haptics.success()
            showToast("已放行流程继续执行")
            await refresh(force: true)
        } catch {
            Haptics.error()
            showToast(error.localizedDescription, isError: true)
        }
    }

    func rejectWorkflowGate(_ gate: WorkflowGateItem, comment: String = "手机端退回") async {
        do {
            try await api.decideWorkflowGate(runId: gate.runId, revision: gate.revision, decision: "reject", comment: comment)
            Haptics.warning()
            showToast("已驳回该审批节点")
            await refresh(force: true)
        } catch {
            Haptics.error()
            showToast(error.localizedDescription, isError: true)
        }
    }

    @discardableResult
    func deleteTask(_ taskID: String) async -> Bool {
        guard !pendingDeletedTaskIDs.contains(taskID) else { return false }
        let removedIndex = state.tasks.firstIndex(where: { $0.id == taskID })
        let removedTask = removedIndex.map { state.tasks[$0] }
        let wasRunning = removedTask?.isRunning == true

        pendingDeletedTaskIDs.insert(taskID)
        taskDetailCache.removeValue(forKey: taskID)
        taskDetailETags.removeValue(forKey: taskID)
        if activeChatTaskID == taskID {
            startNewThreadDraft()
        }
        // Optimistically remove immediately so the row collapses cleanly on tap instead of lingering behind the toast.
        if let idx = removedIndex {
            withAnimation(.snappy(duration: 0.24, extraBounce: 0)) {
                _ = state.tasks.remove(at: idx)
            }
        }
        Haptics.light()

        do {
            try await api.deleteItem(kind: "task", id: taskID)
            pendingDeletedTaskIDs.remove(taskID)
            lastETag = nil
            persistLocalCache()
            Haptics.success()
            showToast(wasRunning ? "已中止并删除任务" : "已删除任务")
            Task { [weak self] in
                await self?.refresh(force: true)
            }
            return true
        } catch {
            pendingDeletedTaskIDs.remove(taskID)
            if let removedTask, !state.tasks.contains(where: { $0.id == taskID }) {
                let insertIdx = min(removedIndex ?? 0, state.tasks.count)
                withAnimation(.snappy(duration: 0.24, extraBounce: 0)) {
                    state.tasks.insert(removedTask, at: insertIdx)
                }
            }
            Haptics.error()
            showToast(error.localizedDescription, isError: true)
            return false
        }
    }

    func ackTask(_ task: TaskSummary) async {
        do {
            try await api.ackTask(id: task.id, acked: true)
            Haptics.success()
            showToast("已标记验收通过")
            await refresh(force: true)
        } catch {
            Haptics.error()
            showToast(error.localizedDescription, isError: true)
        }
    }

    func togglePin(kind: String, id: String, currentlyPinned: Bool) async {
        let prevPinnedAt: Int? = (kind == "task")
            ? state.tasks.first(where: { $0.id == id })?.pinnedAt
            : nil
        if kind == "task", let idx = state.tasks.firstIndex(where: { $0.id == id }) {
            let nextVal = currentlyPinned ? 0 : Int(Date().timeIntervalSince1970)
            withAnimation(.snappy(duration: 0.22, extraBounce: 0)) {
                state.tasks[idx].pinnedAt = nextVal
            }
        }
        Haptics.selection()
        do {
            try await api.togglePin(kind: kind, id: id, pinned: !currentlyPinned)
            lastETag = nil
            showToast(currentlyPinned ? "已取消置顶" : "已置顶")
            Task { [weak self] in
                await self?.refresh(force: true)
            }
        } catch {
            if kind == "task", let prevPinnedAt, let idx = state.tasks.firstIndex(where: { $0.id == id }) {
                withAnimation(.snappy(duration: 0.22, extraBounce: 0)) {
                    state.tasks[idx].pinnedAt = prevPinnedAt
                }
            }
            Haptics.error()
            showToast(error.localizedDescription, isError: true)
        }
    }

    func toggleArchive(kind: String, id: String, currentlyArchived: Bool) async {
        let prevArchivedAt: Int? = (kind == "task")
            ? state.tasks.first(where: { $0.id == id })?.archivedAt
            : nil
        if kind == "task", let idx = state.tasks.firstIndex(where: { $0.id == id }) {
            let nextVal = currentlyArchived ? 0 : Int(Date().timeIntervalSince1970)
            withAnimation(.snappy(duration: 0.24, extraBounce: 0)) {
                state.tasks[idx].archivedAt = nextVal
            }
        }
        Haptics.light()
        do {
            try await api.toggleArchive(kind: kind, id: id, archived: !currentlyArchived)
            lastETag = nil
            showToast(currentlyArchived ? "已恢复到列表" : "已归档")
            Task { [weak self] in
                await self?.refresh(force: true)
            }
        } catch {
            if kind == "task", let prevArchivedAt, let idx = state.tasks.firstIndex(where: { $0.id == id }) {
                withAnimation(.snappy(duration: 0.24, extraBounce: 0)) {
                    state.tasks[idx].archivedAt = prevArchivedAt
                }
            }
            Haptics.error()
            showToast(error.localizedDescription, isError: true)
        }
    }

    // MARK: - Bot Group & Multi-Bot Session Actions

    private func applyFetchedBotMembers(_ rawMembers: [BotGroupMember]) {
        guard !rawMembers.isEmpty else {
            if botMembers.isEmpty {
                botMembers = [.defaultMaster]
            }
            return
        }
        var normalized = rawMembers
        if !normalized.contains(where: { $0.isMaster || $0.id == "master" }) {
            normalized.insert(.defaultMaster, at: 0)
        }
        botMembers = normalized
        if !normalized.contains(where: { $0.id == activeBotID }) {
            activeBotID = normalized.first(where: \.isMaster)?.id ?? normalized.first?.id ?? "master"
        }
        let current = activeBot
        if !isSendingChat, !isLoadingBotThread, botThreads[current.id] == nil, !current.threadId.isEmpty {
            Task { [weak self] in
                await self?.loadActiveBotThread()
            }
        }
    }

    func selectBotMember(_ id: String) {
        activeChatTaskID = nil
        if botMembers.contains(where: { $0.id == id }) {
            activeBotID = id
        } else {
            activeBotID = botMembers.first(where: \.isMaster)?.id ?? "master"
        }
        Task { [weak self] in
            await self?.loadActiveBotThread()
        }
    }

    func loadActiveBotThread() async {
        guard connection.isConnectedAndPaired else { return }
        let targetID = activeBot.id
        guard !inFlightBotThreadIDs.contains(targetID) else { return }
        inFlightBotThreadIDs.insert(targetID)
        defer { inFlightBotThreadIDs.remove(targetID) }
        let hasCached = botThreads[targetID] != nil
        if !hasCached {
            isLoadingBotThread = true
        }
        defer {
            if !hasCached {
                isLoadingBotThread = false
            }
        }
        let condETag = hasCached ? botThreadETags[targetID] : nil
        if let res = try? await api.fetchBotMemberThreadResult(memberID: targetID, etag: condETag) {
            if let nextETag = res.etag {
                botThreadETags[targetID] = nextETag
            }
            if !res.notModified, let detail = res.thread {
                botThreads[targetID] = detail
                if activeBot.id == targetID {
                    activeThreadID = detail.id.isEmpty ? nil : detail.id
                    activeThread = detail
                }
                persistLocalCache()
            } else if res.notModified, let cached = botThreads[targetID], activeBot.id == targetID {
                activeThreadID = cached.id.isEmpty ? nil : cached.id
                activeThread = cached
            }
        } else if !hasCached,
                  let fallbackTID = botMembers.first(where: { $0.id == targetID })?.threadId,
                  !fallbackTID.isEmpty,
                  let detail = try? await api.fetchThread(id: fallbackTID) {
            botThreads[targetID] = detail
            if activeBot.id == targetID {
                activeThreadID = detail.id
                activeThread = detail
            }
            persistLocalCache()
        }
    }

    func resetActiveBotThread() async {
        let targetID = activeBot.id
        activeChatTaskID = nil
        botThreadETags.removeValue(forKey: targetID)
        isLoadingBotThread = true
        defer { isLoadingBotThread = false }
        if let fresh = try? await api.startNewBotMemberThread(memberID: targetID) {
            botThreads[targetID] = fresh
            activeThreadID = fresh.id.isEmpty ? nil : fresh.id
            activeThread = fresh
        } else {
            botThreads.removeValue(forKey: targetID)
            activeThreadID = nil
            activeThread = nil
        }
        if let members = try? await api.fetchBotGroup(line: ""), !members.isEmpty {
            applyFetchedBotMembers(members)
        }
        persistLocalCache()
    }

    @discardableResult
    func createSpecialistBot(
        name: String,
        role: String,
        line: String,
        shape: String,
        color: String
    ) async -> BotGroupMember? {
        let cleanName = name.trimmingCharacters(in: .whitespacesAndNewlines)
        let cleanRole = role.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cleanName.isEmpty else {
            showToast("请填写专职 Bot 名称", isError: true)
            return nil
        }
        let targetLine = line.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? defaultLineID : line
        do {
            let result = try await api.createBotGroupMember(
                name: cleanName,
                role: cleanRole.isEmpty ? "工作线专职协作" : cleanRole,
                line: targetLine,
                shape: shape.isEmpty ? "closeup-rabbit" : shape,
                color: color.isEmpty ? "mist" : color
            )
            if !result.members.isEmpty {
                applyFetchedBotMembers(result.members)
            } else if let created = result.member {
                var next = botMembers.filter { $0.id != created.id }
                next.append(created)
                botMembers = next
            }
            let resolvedMember = result.member ?? botMembers.last(where: { $0.name == cleanName })
            if let created = resolvedMember {
                activeChatTaskID = nil
                activeBotID = created.id
                botThreads.removeValue(forKey: created.id)
                await loadActiveBotThread()
                Haptics.success()
                showToast("已创建专职 Bot：\(created.name)")
                return created
            }
            Haptics.success()
            showToast("已创建专职 Bot")
            return nil
        } catch {
            Haptics.error()
            showToast(error.localizedDescription, isError: true)
            return nil
        }
    }

    func sendBotMessage(
        text: String,
        attachments: [UploadedAttachment] = [],
        agentOverride: String? = nil,
        modelOverride: String? = nil,
        effortOverride: String? = nil,
        speedOverride: String? = nil
    ) async {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard (!trimmed.isEmpty || !attachments.isEmpty), !isSendingChat else { return }
        let effectiveMsg = trimmed.isEmpty ? TextClean.defaultAttachmentPrompt(for: attachments, kind: "chat") : trimmed

        let bot = activeBot
        let botID = bot.id
        let existingThread = botThreads[botID]
        let existingThreadID: String? = {
            if let tid = existingThread?.id, !tid.isEmpty { return tid }
            if !bot.threadId.isEmpty { return bot.threadId }
            return nil
        }()
        let resolvedLine = botChatLine

        let cleanAgent = (agentOverride ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let resolvedAgent = cleanAgent.isEmpty ? "auto" : cleanAgent
        let modelParams = ModelParams(
            model: (modelOverride ?? "").trimmingCharacters(in: .whitespacesAndNewlines),
            effort: (effortOverride ?? "").trimmingCharacters(in: .whitespacesAndNewlines),
            speed: (speedOverride ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        )

        isSendingChat = true
        defer { isSendingChat = false }

        let optimisticMsg = AgentMessage(role: "user", content: effectiveMsg, attachments: attachments)
        let previousThread = existingThread
        if var current = existingThread {
            current.messages.append(optimisticMsg)
            botThreads[botID] = current
            activeThread = current
        } else {
            let draft = AgentThreadDetail(
                id: existingThreadID ?? "",
                line: resolvedLine,
                title: bot.name,
                messages: [optimisticMsg]
            )
            botThreads[botID] = draft
            activeThread = draft
        }

        do {
            let resp = try await api.sendAgentChat(
                threadId: existingThreadID,
                line: resolvedLine,
                message: trimmed, // The fallback is display-only, never a user instruction.
                agent: resolvedAgent,
                createNew: existingThreadID == nil,
                attachmentIDs: attachments.map(\.id),
                modelParams: modelParams,
                pageContext: "bot",
                botMemberID: botID
            )
            if let nextThread = resp.thread {
                botThreads[botID] = nextThread
                activeThreadID = nextThread.id
                activeThread = nextThread
            } else if let tid = resp.threadID, !tid.isEmpty {
                let fetched = try await api.fetchThread(id: tid)
                botThreads[botID] = fetched
                activeThreadID = tid
                activeThread = fetched
            } else if let reloaded = try? await api.fetchBotMemberThread(memberID: botID) {
                botThreads[botID] = reloaded
                activeThreadID = reloaded.id
                activeThread = reloaded
            }

            if let inlineState = resp.state {
                state = inlineState
                hasLoadedOnce = true
                lastError = ""
                lastETag = nil
                Task { [weak self] in
                    await self?.syncLiveActivity()
                }
            } else {
                await refresh(force: true)
            }
            if let members = resp.state?.botGroup?.members, !members.isEmpty {
                applyFetchedBotMembers(members)
            } else if botMembers.isEmpty, let members = try? await api.fetchBotGroup(line: ""), !members.isEmpty {
                applyFetchedBotMembers(members)
            }
            botThreadETags.removeValue(forKey: botID)
            persistLocalCache()
            Haptics.light()
        } catch {
            if let previousThread {
                botThreads[botID] = previousThread
                activeThread = previousThread
            } else {
                botThreads.removeValue(forKey: botID)
                activeThread = nil
            }
            Haptics.error()
            showToast(error.localizedDescription, isError: true)
        }
    }

    // MARK: - Chat Thread & Unified Session Actions

    func loadThread(id: String) async {
        activeChatTaskID = nil
        activeThreadID = id
        isLoadingThread = true
        defer { isLoadingThread = false }
        do {
            activeThread = try await api.fetchThread(id: id)
        } catch {
            showToast(error.localizedDescription, isError: true)
        }
    }

    func openTaskInChat(id: String) {
        activeThreadID = nil
        activeThread = nil
        activeChatTaskID = id
    }

    func startNewThreadDraft() {
        activeChatTaskID = nil
        activeThreadID = nil
        activeThread = nil
    }

    func sendChatMessage(
        _ text: String,
        line: String,
        agent: String,
        attachments: [UploadedAttachment] = [],
        modelParams: ModelParams = ModelParams()
    ) async {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard (!trimmed.isEmpty || !attachments.isEmpty), !isSendingChat else { return }
        let effectiveMsg = trimmed.isEmpty ? TextClean.defaultAttachmentPrompt(for: attachments, kind: "chat") : trimmed
        isSendingChat = true
        defer { isSendingChat = false }

        // Optimistically display user message immediately (both existing thread and brand-new chat)
        let optimisticMsg = AgentMessage(role: "user", content: effectiveMsg, attachments: attachments)
        let previousThread = activeThread
        if var current = activeThread {
            current.messages.append(optimisticMsg)
            activeThread = current
        } else {
            let previewTitle = trimmed.isEmpty ? (attachments.contains(where: \.isVideo) ? "视频对话" : "图片对话") : String(trimmed.prefix(24))
            activeThread = AgentThreadDetail(
                id: activeThreadID ?? "",
                line: line,
                title: previewTitle.isEmpty ? "新会话" : previewTitle,
                messages: [optimisticMsg]
            )
        }

        do {
            let resp = try await api.sendAgentChat(
                threadId: activeThreadID,
                line: line,
                message: effectiveMsg,
                agent: agent,
                createNew: activeThreadID == nil,
                attachmentIDs: attachments.map(\.id),
                modelParams: modelParams
            )
            if let nextThread = resp.thread {
                activeThreadID = nextThread.id
                activeThread = nextThread
            } else if let tid = resp.threadID, !tid.isEmpty {
                activeThreadID = tid
                activeThread = try await api.fetchThread(id: tid)
            }
            if let inlineState = resp.state {
                state = inlineState
                hasLoadedOnce = true
                lastError = ""
                lastETag = nil
                await syncLiveActivity()
            } else {
                await refresh(force: true)
            }
            Haptics.light()
        } catch {
            activeThread = previousThread
            Haptics.error()
            showToast(error.localizedDescription, isError: true)
        }
    }

    func confirmProposal(id: String) async {
        do {
            let inlineState = try await api.confirmProposal(id: id)
            Haptics.success()
            showToast("已确认并派工")
            let currentBotID = activeBot.id
            let targetTID = activeThreadID ?? botThreads[currentBotID]?.id
            if let inlineState {
                state = inlineState
                hasLoadedOnce = true
                lastETag = nil
                await syncLiveActivity()
                if let tid = targetTID, !tid.isEmpty, let refreshed = try? await api.fetchThread(id: tid) {
                    activeThread = refreshed
                    if botThreads[currentBotID]?.id == tid || activeThreadID == tid {
                        botThreads[currentBotID] = refreshed
                    }
                }
            } else if let tid = targetTID, !tid.isEmpty {
                async let th = try? api.fetchThread(id: tid)
                async let ref: Void = refresh(force: true)
                let (loadedTh, _) = await (th, ref)
                if let loadedTh {
                    activeThread = loadedTh
                    if botThreads[currentBotID]?.id == tid || activeThreadID == tid {
                        botThreads[currentBotID] = loadedTh
                    }
                }
            } else {
                await refresh(force: true)
            }
        } catch {
            Haptics.error()
            showToast(error.localizedDescription, isError: true)
        }
    }

    func dismissProposal(id: String) async {
        do {
            let inlineState = try await api.dismissProposal(id: id)
            Haptics.light()
            showToast("已忽略提案")
            let currentBotID = activeBot.id
            let targetTID = activeThreadID ?? botThreads[currentBotID]?.id
            if let inlineState {
                state = inlineState
                hasLoadedOnce = true
                lastETag = nil
                await syncLiveActivity()
                if let tid = targetTID, !tid.isEmpty, let refreshed = try? await api.fetchThread(id: tid) {
                    activeThread = refreshed
                    if botThreads[currentBotID]?.id == tid || activeThreadID == tid {
                        botThreads[currentBotID] = refreshed
                    }
                }
            } else if let tid = targetTID, !tid.isEmpty {
                async let th = try? api.fetchThread(id: tid)
                async let ref: Void = refresh(force: true)
                let (loadedTh, _) = await (th, ref)
                if let loadedTh {
                    activeThread = loadedTh
                    if botThreads[currentBotID]?.id == tid || activeThreadID == tid {
                        botThreads[currentBotID] = loadedTh
                    }
                }
            } else {
                await refresh(force: true)
            }
        } catch {
            showToast(error.localizedDescription, isError: true)
        }
    }

    // MARK: - Live Activity & Deep Links

    func syncLiveActivity() async {
        guard connection.isConnectedAndPaired else { return }
        await liveActivity.sync(state: state) { [weak self] lineID in
            self?.lineName(for: lineID) ?? lineID
        }
    }

    func handleIncomingURL(_ url: URL) {
        guard url.scheme?.lowercased() == "veeco" else { return }
        let host = (url.host ?? "").lowercased()
        switch host {
        case "pair":
            _ = connection.applyPairInput(url.absoluteString)
        case "task":
            let rawID = url.pathComponents.dropFirst().first ?? ""
            let taskID = rawID.removingPercentEncoding ?? rawID
            if !taskID.isEmpty {
                requestedTab = .chat
                openTaskInChat(id: taskID)
            } else {
                requestedTab = .tasks
            }
        case "tasks":
            requestedTab = .tasks
        case "chat":
            requestedTab = .chat
        case "terminal":
            requestedTab = .terminal
        default:
            _ = connection.applyPairInput(url.absoluteString)
        }
    }

    /// Briefly continues polling (~25s) when entering background with active running tasks
    /// so quick tasks can flip the Dynamic Island to "已交付" or "待拍板" while locked.
    func beginBackgroundLiveSyncIfNeeded() {
        endBackgroundLiveSync()
        guard connection.isConnectedAndPaired, liveActivity.isEnabled, liveActivity.systemEnabled else { return }
        let hasRunning = state.tasks.contains { !$0.isArchived && $0.isRunning }
        guard hasRunning else { return }

        backgroundTaskID = UIApplication.shared.beginBackgroundTask(withName: "VeecoLiveActivitySync") { [weak self] in
            Task { @MainActor in
                self?.endBackgroundLiveSync()
            }
        }
        guard backgroundTaskID != .invalid else { return }

        backgroundSyncTask = Task { [weak self] in
            for _ in 0..<8 {
                guard !Task.isCancelled, let self else { break }
                let remaining = await MainActor.run { UIApplication.shared.backgroundTimeRemaining }
                if remaining < 7.0 { break }
                try? await Task.sleep(nanoseconds: 3_000_000_000)
                guard !Task.isCancelled else { break }
                await self.refresh(force: false)
                let stillRunning = self.state.tasks.contains { !$0.isArchived && $0.isRunning }
                if !stillRunning { break }
            }
            if let self, !Task.isCancelled {
                let stillRunning = self.state.tasks.contains { !$0.isArchived && $0.isRunning }
                if stillRunning {
                    await self.liveActivity.markBackgroundSuspendedIfRunning()
                }
            }
            await MainActor.run { [weak self] in
                self?.endBackgroundLiveSync()
            }
        }
    }

    func endBackgroundLiveSync() {
        backgroundSyncTask?.cancel()
        backgroundSyncTask = nil
        if backgroundTaskID != .invalid {
            UIApplication.shared.endBackgroundTask(backgroundTaskID)
            backgroundTaskID = .invalid
        }
    }
}
