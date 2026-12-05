import Foundation
import Observation
import SwiftUI
import UIKit

struct ToastNotice: Identifiable, Equatable, Sendable {
    let id = UUID()
    let message: String
    let isError: Bool
}

@MainActor
@Observable
final class WorkbenchStore {
    let connection: ConnectionManager
    let api: VeecoAPIClient
    let liveActivity = LiveActivityManager()

    var state: WorkbenchState = .empty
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

    private var lastETag: String?
    private var pollTask: Task<Void, Never>?
    private var toastTask: Task<Void, Never>?
    private var backgroundSyncTask: Task<Void, Never>?
    private var backgroundTaskID: UIBackgroundTaskIdentifier = .invalid

    init(connection: ConnectionManager) {
        self.connection = connection
        self.api = connection.makeAPIClient()
        self.connection.onReadyForSync = { [weak self] in
            await self?.refresh(force: true)
        }
    }

    // MARK: - Polling Lifecycle

    func startPolling() {
        stopPolling()
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                guard let self else { return }
                if self.connection.isConnectedAndPaired {
                    await self.refresh(force: false)
                }
                let hasRunning = self.state.tasks.contains { !$0.isArchived && $0.isRunning }
                let delay: UInt64 = hasRunning ? 3_000_000_000 : 12_000_000_000
                try? await Task.sleep(nanoseconds: delay)
            }
        }
    }

    func stopPolling() {
        pollTask?.cancel()
        pollTask = nil
    }

    func refresh(force: Bool = false) async {
        guard connection.isConnectedAndPaired else { return }
        if force { lastETag = nil }
        isRefreshing = true
        defer { isRefreshing = false }
        do {
            let res = try await api.fetchState(etag: lastETag)
            if let etag = res.etag { lastETag = etag }
            if !res.notModified, let next = res.state {
                state = next
                hasLoadedOnce = true
                lastError = ""
                await syncLiveActivity()
            } else if res.notModified {
                hasLoadedOnce = true
                lastError = ""
                await syncLiveActivity()
            }
        } catch VeecoAPIError.unauthorized {
            lastError = "会话已过期，请重新配对"
        } catch {
            lastError = error.localizedDescription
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
        let raw = state.terminal?.agents ?? state.agents
        for a in raw where !list.contains(a) && a != "local" && a != "chat" {
            list.append(a)
        }
        for fallback in ["antigravity", "codex", "claude"] where !list.contains(fallback) && raw.isEmpty {
            list.append(fallback)
        }
        list.append("local")
        list.append("chat")
        return list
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
            toast = ToastNotice(message: message, isError: isError)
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
        do {
            try await api.togglePin(kind: kind, id: id, pinned: !currentlyPinned)
            Haptics.selection()
            showToast(currentlyPinned ? "已取消置顶" : "已置顶")
            await refresh(force: true)
        } catch {
            showToast(error.localizedDescription, isError: true)
        }
    }

    func toggleArchive(kind: String, id: String, currentlyArchived: Bool) async {
        do {
            try await api.toggleArchive(kind: kind, id: id, archived: !currentlyArchived)
            Haptics.light()
            showToast(currentlyArchived ? "已恢复到列表" : "已归档")
            await refresh(force: true)
        } catch {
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

    func sendChatMessage(_ text: String, line: String, agent: String, attachments: [UploadedAttachment] = []) async {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard (!trimmed.isEmpty || !attachments.isEmpty), !isSendingChat else { return }
        let effectiveMsg = trimmed.isEmpty ? "请分析附带图片" : trimmed
        isSendingChat = true
        defer { isSendingChat = false }

        // Optimistically display user message immediately (both existing thread and brand-new chat)
        let optimisticMsg = AgentMessage(role: "user", content: effectiveMsg, attachments: attachments)
        let previousThread = activeThread
        if var current = activeThread {
            current.messages.append(optimisticMsg)
            activeThread = current
        } else {
            let previewTitle = trimmed.isEmpty ? "图片对话" : String(trimmed.prefix(24))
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
                attachmentIDs: attachments.map(\.id)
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
            if let inlineState {
                state = inlineState
                hasLoadedOnce = true
                lastETag = nil
                await syncLiveActivity()
                if let tid = activeThreadID {
                    activeThread = try? await api.fetchThread(id: tid)
                }
            } else if let tid = activeThreadID {
                async let th = try? api.fetchThread(id: tid)
                async let ref: Void = refresh(force: true)
                let (loadedTh, _) = await (th, ref)
                if let loadedTh { activeThread = loadedTh }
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
            if let inlineState {
                state = inlineState
                hasLoadedOnce = true
                lastETag = nil
                await syncLiveActivity()
                if let tid = activeThreadID {
                    activeThread = try? await api.fetchThread(id: tid)
                }
            } else if let tid = activeThreadID {
                async let th = try? api.fetchThread(id: tid)
                async let ref: Void = refresh(force: true)
                let (loadedTh, _) = await (th, ref)
                if let loadedTh { activeThread = loadedTh }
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
            for _ in 0..<7 {
                guard !Task.isCancelled, let self else { break }
                try? await Task.sleep(nanoseconds: 3_500_000_000)
                guard !Task.isCancelled else { break }
                await self.refresh(force: false)
                let stillRunning = self.state.tasks.contains { !$0.isArchived && $0.isRunning }
                if !stillRunning { break }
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
