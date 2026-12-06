import ActivityKit
import Foundation
import Observation
import UIKit

@MainActor
@Observable
final class LiveActivityManager {
    private static let enabledKey = "veeco.liveActivity.enabled"

    var isEnabled: Bool {
        didSet {
            UserDefaults.standard.set(isEnabled, forKey: Self.enabledKey)
            if !isEnabled {
                Task { await stopAllActivities(immediate: true) }
            }
        }
    }

    var systemEnabled: Bool = ActivityAuthorizationInfo().areActivitiesEnabled
    var isActive: Bool = false
    var isPreviewActive: Bool = false
    var activeTitle: String = ""
    var activePhase: VeecoLiveActivityPhase?
    var activeMascotForm: VeecoMascotForm = .mochi
    var lastError: String = ""

    private var lastPushedState: VeecoLiveActivityAttributes.ContentState?
    private var lastActivityPushAt: Date = .distantPast
    private var trackedRunningTaskID: String?
    private var trackedRunningStartedAt: [String: Date] = [:]
    private var runningFormIndex: Int = 0
    private var lastRunningFormShiftAt: Date = .distantPast
    private var completedHoldTaskID: String?
    private var completedHoldUntil: Date?
    private var enablementTask: Task<Void, Never>?
    private var completionCleanupTask: Task<Void, Never>?
    private var previewPhase: VeecoLiveActivityPhase = .running

    init() {
        if UserDefaults.standard.object(forKey: Self.enabledKey) == nil {
            self.isEnabled = true
        } else {
            self.isEnabled = UserDefaults.standard.bool(forKey: Self.enabledKey)
        }
        refreshActivityStatusFromSystem()
        observeSystemEnablement()
    }

    private func observeSystemEnablement() {
        enablementTask?.cancel()
        enablementTask = Task { [weak self] in
            let info = ActivityAuthorizationInfo()
            for await enabled in info.activityEnablementUpdates {
                guard !Task.isCancelled else { return }
                await MainActor.run {
                    self?.systemEnabled = enabled
                    if !enabled {
                        self?.isActive = false
                        self?.isPreviewActive = false
                        self?.activeTitle = ""
                        self?.activePhase = nil
                        self?.activeMascotForm = .mochi
                    }
                }
            }
        }
    }

    func refreshActivityStatusFromSystem() {
        systemEnabled = ActivityAuthorizationInfo().areActivitiesEnabled
        if let current = Activity<VeecoLiveActivityAttributes>.activities.first {
            isActive = true
            isPreviewActive = current.attributes.isPreview
            activeTitle = current.content.state.title
            activePhase = current.content.state.phase
            activeMascotForm = current.content.state.mascotForm
            lastPushedState = current.content.state
        } else {
            isActive = false
            isPreviewActive = false
            activeTitle = ""
            activePhase = nil
            activeMascotForm = .mochi
        }
    }

    // MARK: - Sync From Workbench State

    func sync(state: WorkbenchState, lineNameResolver: (String) -> String) async {
        systemEnabled = ActivityAuthorizationInfo().areActivitiesEnabled
        guard isEnabled, systemEnabled else {
            if !Activity<VeecoLiveActivityAttributes>.activities.isEmpty {
                await stopAllActivities(immediate: true)
            }
            return
        }

        let activeTasks = state.tasks.filter { !$0.isArchived }
        let runningTasks = activeTasks.filter { $0.isRunning }
        let executingTasks = runningTasks.filter { $0.isExecutingNow }
        let queuedTasks = runningTasks.filter { !$0.isExecutingNow }
        let primaryRunning: TaskSummary? = {
            if let trackedID = trackedRunningTaskID,
               let kept = executingTasks.first(where: { $0.id == trackedID }) {
                return kept
            }
            if let newestExecuting = executingTasks.max(by: { lhs, rhs in
                let lt = lhs.runStartedAt > 0 ? lhs.runStartedAt : lhs.sortTimestamp
                let rt = rhs.runStartedAt > 0 ? rhs.runStartedAt : rhs.sortTimestamp
                return lt < rt
            }) {
                return newestExecuting
            }
            if let trackedID = trackedRunningTaskID,
               let keptQueued = queuedTasks.first(where: { $0.id == trackedID }) {
                return keptQueued
            }
            return queuedTasks.max(by: { $0.sortTimestamp < $1.sortTimestamp })
        }()
        let attentionTasks = activeTasks
            .filter { $0.needsDecision }
            .sorted { $0.sortTimestamp > $1.sortTimestamp }
        let pendingGates = state.pendingWorkflowGates
        let pendingCandidates = state.candidates.filter { $0.archivedAt == 0 }
        let attentionCount = attentionTasks.count + pendingGates.count + pendingCandidates.count

        // Prune stale start-date cache entries
        let runningIDs = Set(runningTasks.map(\.id))
        trackedRunningStartedAt = trackedRunningStartedAt.filter { runningIDs.contains($0.key) }

        var desiredState: VeecoLiveActivityAttributes.ContentState?
        var shouldAlert = false
        var alertTitle = ""
        var alertBody = ""

        if let primaryRunning {
            // A real running task always supersedes preview or old completion hold.
            let enteringRunning = trackedRunningTaskID == nil || lastPushedState?.phase != .running
            completedHoldTaskID = nil
            completedHoldUntil = nil
            completionCleanupTask?.cancel()
            trackedRunningTaskID = primaryRunning.id

            let now = Date()
            if enteringRunning {
                runningFormIndex = 0
                lastRunningFormShiftAt = now
            } else if UIApplication.shared.applicationState == .active,
                      now.timeIntervalSince(lastRunningFormShiftAt) >= 15 {
                runningFormIndex = (runningFormIndex + 1) % VeecoMascotForm.runningSequence.count
                lastRunningFormShiftAt = now
            }
            let runningForm = VeecoMascotForm.runningSequence[runningFormIndex % VeecoMascotForm.runningSequence.count]

            let isQueued = !primaryRunning.isExecutingNow
            let startedAt = stableStartDate(for: primaryRunning)
            let detail = cleanedRunningDetail(primaryRunning)
            desiredState = VeecoLiveActivityAttributes.ContentState(
                taskId: primaryRunning.id,
                title: normalizedTitle(primaryRunning.currentTitle.isEmpty ? primaryRunning.title : primaryRunning.currentTitle),
                lineName: lineNameResolver(primaryRunning.line),
                engineName: displayEngine(primaryRunning.agent),
                phase: .running,
                mascotForm: runningForm,
                statusLabel: primaryRunning.status == "publishing" ? "交付中" : (isQueued ? "排队中" : "进行中"),
                detail: detail,
                runningCount: runningTasks.count,
                attentionCount: attentionCount,
                artifactsCount: primaryRunning.artifactsCount,
                isQueued: isQueued,
                startedAt: startedAt,
                updatedAt: now
            )
        } else if let trackedID = trackedRunningTaskID,
                  let transitioned = activeTasks.first(where: { $0.id == trackedID }) {
            // Tracked running task just left running state -> show transition (attention or done)!
            trackedRunningTaskID = nil
            if transitioned.needsDecision {
                desiredState = buildAttentionState(
                    task: transitioned,
                    lineName: lineNameResolver(transitioned.line),
                    attentionCount: max(1, attentionCount)
                )
                shouldAlert = true
                alertTitle = "任务需要你拍板"
                alertBody = normalizedTitle(transitioned.currentTitle.isEmpty ? transitioned.title : transitioned.currentTitle)
            } else if transitioned.status == "done" && transitioned.ackedAt == 0 {
                completedHoldTaskID = transitioned.id
                completedHoldUntil = Date().addingTimeInterval(300)
                desiredState = buildDoneState(
                    task: transitioned,
                    lineName: lineNameResolver(transitioned.line),
                    attentionCount: attentionCount
                )
                shouldAlert = true
                alertTitle = "任务已完成"
                alertBody = normalizedTitle(transitioned.currentTitle.isEmpty ? transitioned.title : transitioned.currentTitle)
                scheduleCompletionAutoDismiss(taskID: transitioned.id)
            }
        }

        // If no running task & not a just-finished transition, check pending attention or active completion hold
        if desiredState == nil {
            if let holdID = completedHoldTaskID,
               let holdUntil = completedHoldUntil,
               holdUntil > Date(),
               let doneTask = activeTasks.first(where: { $0.id == holdID && $0.status == "done" && $0.ackedAt == 0 }) {
                desiredState = buildDoneState(
                    task: doneTask,
                    lineName: lineNameResolver(doneTask.line),
                    attentionCount: attentionCount
                )
            } else {
                completedHoldTaskID = nil
                completedHoldUntil = nil
                if let urgentTask = attentionTasks.first {
                    desiredState = buildAttentionState(
                        task: urgentTask,
                        lineName: lineNameResolver(urgentTask.line),
                        attentionCount: max(1, attentionCount)
                    )
                } else if let gate = pendingGates.first {
                    desiredState = VeecoLiveActivityAttributes.ContentState(
                        taskId: "",
                        title: normalizedTitle(gate.workflowName.isEmpty ? "流程节点待审批" : gate.workflowName),
                        lineName: lineNameResolver(gate.line),
                        engineName: "工作流",
                        phase: .attention,
                        statusLabel: "待放行",
                        detail: !gate.gatePrompt.isEmpty
                            ? TextClean.markdownPreview(gate.gatePrompt, maxLength: 72)
                            : (gate.nodeTitle.isEmpty ? "有流程审批门禁等待你确认" : "节点「\(gate.nodeTitle)」等待你拍板放行"),
                        runningCount: 0,
                        attentionCount: max(1, attentionCount),
                        artifactsCount: 0,
                        startedAt: Date(),
                        updatedAt: Date()
                    )
                }
            }
        }

        guard let nextState = desiredState else {
            // Keep manual preview alive until user stops it or a real task appears.
            if isPreviewActive {
                return
            }
            if !Activity<VeecoLiveActivityAttributes>.activities.isEmpty {
                await stopAllActivities(immediate: true)
            }
            return
        }

        // Real task supersedes manual preview
        if isPreviewActive {
            await stopAllActivities(immediate: true)
        }

        await upsertActivity(
            state: nextState,
            isPreview: false,
            alertTitle: shouldAlert ? alertTitle : nil,
            alertBody: shouldAlert ? alertBody : nil
        )
    }

    // MARK: - Interactive Preview (For Instant Verification on iPhone / Simulator)

    func startOrCyclePreview() async {
        systemEnabled = ActivityAuthorizationInfo().areActivitiesEnabled
        guard systemEnabled else {
            lastError = "请在「系统设置 → Veeco → 实时活动」中开启权限"
            return
        }
        if !isEnabled {
            isEnabled = true
        }

        if isPreviewActive {
            switch previewPhase {
            case .running: previewPhase = .attention
            case .attention: previewPhase = .done
            case .done: previewPhase = .running
            }
        } else {
            previewPhase = .running
        }

        let now = Date()
        let state: VeecoLiveActivityAttributes.ContentState
        switch previewPhase {
        case .running:
            state = VeecoLiveActivityAttributes.ContentState(
                taskId: "",
                title: "适配原生 iOS 灵动岛与实时状态",
                lineName: "apliot",
                engineName: "Antigravity",
                phase: .running,
                statusLabel: "进行中",
                detail: "正在编译验证动态计时与锁屏卡片…",
                runningCount: 2,
                attentionCount: 0,
                artifactsCount: 0,
                startedAt: now.addingTimeInterval(-42),
                updatedAt: now
            )
        case .attention:
            state = VeecoLiveActivityAttributes.ContentState(
                taskId: "",
                title: "适配原生 iOS 灵动岛与实时状态",
                lineName: "apliot",
                engineName: "Antigravity",
                phase: .attention,
                statusLabel: "待确认",
                detail: "执行方案已生成，请点按进入确认后继续",
                runningCount: 0,
                attentionCount: 1,
                artifactsCount: 0,
                startedAt: now,
                updatedAt: now
            )
        case .done:
            state = VeecoLiveActivityAttributes.ContentState(
                taskId: "",
                title: "适配原生 iOS 灵动岛与实时状态",
                lineName: "apliot",
                engineName: "Antigravity",
                phase: .done,
                statusLabel: "已交付",
                detail: "已完成构建与验证，轻点查看交付结果",
                runningCount: 0,
                attentionCount: 0,
                artifactsCount: 3,
                startedAt: now,
                updatedAt: now
            )
        }

        await upsertActivity(
            state: state,
            isPreview: true,
            alertTitle: nil,
            alertBody: nil
        )
    }

    func stopAllActivities(immediate: Bool = true) async {
        completionCleanupTask?.cancel()
        completionCleanupTask = nil
        completedHoldTaskID = nil
        completedHoldUntil = nil
        let existing = Activity<VeecoLiveActivityAttributes>.activities
        for activity in existing {
            await activity.end(nil, dismissalPolicy: immediate ? .immediate : .default)
        }
        isActive = false
        isPreviewActive = false
        activeTitle = ""
        activePhase = nil
        activeMascotForm = .mochi
        lastPushedState = nil
        lastActivityPushAt = .distantPast
        lastError = ""
    }

    /// Tightens `staleDate` right before iOS suspends the app in background so a running
    /// timer cleanly freezes to「待刷新」instead of counting upward indefinitely.
    func markBackgroundSuspendedIfRunning() async {
        guard isEnabled, systemEnabled, !isPreviewActive else { return }
        guard let state = lastPushedState, state.phase == .running else { return }
        await upsertActivity(
            state: state,
            isPreview: false,
            alertTitle: nil,
            alertBody: nil,
            staleIntervalOverride: 60
        )
    }

    // MARK: - ActivityKit Upsert

    private func upsertActivity(
        state: VeecoLiveActivityAttributes.ContentState,
        isPreview: Bool,
        alertTitle: String?,
        alertBody: String?,
        staleIntervalOverride: TimeInterval? = nil
    ) async {
        let existing = Activity<VeecoLiveActivityAttributes>.activities

        // End duplicate activities if more than one somehow exists
        if existing.count > 1 {
            for extra in existing.dropFirst() {
                await extra.end(nil, dismissalPolicy: .immediate)
            }
        }

        let now = Date()
        let staleSeconds: TimeInterval = staleIntervalOverride ?? (state.phase == .running ? 120 : 1800)
        let staleDate: Date? = now.addingTimeInterval(staleSeconds)
        let content = ActivityContent(state: state, staleDate: staleDate)

        if let current = existing.first, current.attributes.isPreview == isPreview {
            let needsHeartbeat = state.phase == .running && now.timeIntervalSince(lastActivityPushAt) >= 45
            if let prev = lastPushedState,
               isSemanticallyEqual(prev, state),
               staleIntervalOverride == nil,
               !needsHeartbeat {
                isActive = true
                isPreviewActive = isPreview
                activeTitle = state.title
                activePhase = state.phase
                activeMascotForm = state.mascotForm
                return
            }

            if let alertTitle, let alertBody {
                let alert = AlertConfiguration(
                    title: LocalizedStringResource(stringLiteral: alertTitle),
                    body: LocalizedStringResource(stringLiteral: alertBody),
                    sound: .default
                )
                await current.update(content, alertConfiguration: alert)
            } else {
                await current.update(content)
            }
            lastPushedState = state
            lastActivityPushAt = now
            isActive = true
            isPreviewActive = isPreview
            activeTitle = state.title
            activePhase = state.phase
            activeMascotForm = state.mascotForm
            lastError = ""
            return
        }

        // Switching between preview and real activity requires ending old one first
        if !existing.isEmpty {
            for old in existing {
                await old.end(nil, dismissalPolicy: .immediate)
            }
        }

        // Activity.request requires foreground app state on iOS
        guard UIApplication.shared.applicationState != .background else {
            return
        }

        let attrs = VeecoLiveActivityAttributes(
            initialTaskId: state.taskId.isEmpty ? "workbench" : state.taskId,
            isPreview: isPreview
        )

        do {
            _ = try Activity.request(attributes: attrs, content: content, pushType: nil)
            lastPushedState = state
            lastActivityPushAt = now
            isActive = true
            isPreviewActive = isPreview
            activeTitle = state.title
            activePhase = state.phase
            activeMascotForm = state.mascotForm
            lastError = ""
        } catch {
            lastError = error.localizedDescription
        }
    }

    // MARK: - Helpers

    private func scheduleCompletionAutoDismiss(taskID: String) {
        completionCleanupTask?.cancel()
        completionCleanupTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 300_000_000_000)
            guard !Task.isCancelled else { return }
            await MainActor.run {
                guard let self, self.completedHoldTaskID == taskID else { return }
                Task { await self.stopAllActivities(immediate: false) }
            }
        }
    }

    private func stableStartDate(for task: TaskSummary) -> Date {
        let now = Date()
        // 1. Prefer authoritative server current-round execution start timestamp
        if task.runStartedAt > 0 {
            let serverDate = min(now, Date(timeIntervalSince1970: TimeInterval(task.runStartedAt)))
            trackedRunningStartedAt[task.id] = serverDate
            return serverDate
        }
        // 2. Queued tasks haven't started executing yet; avoid seeding from old creation time
        if !task.isExecutingNow {
            return now
        }
        // 3. Fallback for older servers without run_started_at: cached -> recent updated -> now
        if let cached = trackedRunningStartedAt[task.id] {
            return cached
        }
        let candidateTs: Int
        if task.updated > 0 && now.timeIntervalSince1970 - Double(task.updated) < 3600 {
            candidateTs = task.updated
        } else {
            candidateTs = Int(now.timeIntervalSince1970)
        }
        let date = min(now, Date(timeIntervalSince1970: TimeInterval(candidateTs)))
        trackedRunningStartedAt[task.id] = date
        return date
    }

    private func buildAttentionState(
        task: TaskSummary,
        lineName: String,
        attentionCount: Int
    ) -> VeecoLiveActivityAttributes.ContentState {
        let statusLabel: String
        let detail: String
        if task.isPlanConfirm {
            statusLabel = "审计划"
            detail = task.plan?.summary.isEmpty == false
                ? TextClean.markdownPreview(task.plan?.summary ?? "", maxLength: 72)
                : "执行方案已就绪，等待你拍板确认"
        } else if task.isQuestion {
            statusLabel = "待答复"
            detail = task.pendingQuestion?.prompt.isEmpty == false
                ? TextClean.markdownPreview(task.pendingQuestion?.prompt ?? "", maxLength: 72)
                : "Agent 提出问题，等你回复后继续"
        } else {
            statusLabel = "待处理"
            detail = !task.liveSummary.isEmpty
                ? TextClean.markdownPreview(task.liveSummary, maxLength: 72)
                : "任务已暂停，需要你介入处理"
        }

        return VeecoLiveActivityAttributes.ContentState(
            taskId: task.id,
            title: normalizedTitle(task.currentTitle.isEmpty ? task.title : task.currentTitle),
            lineName: lineName,
            engineName: displayEngine(task.agent),
            phase: .attention,
            statusLabel: statusLabel,
            detail: detail,
            runningCount: 0,
            attentionCount: attentionCount,
            artifactsCount: task.artifactsCount,
            startedAt: Date(),
            updatedAt: Date()
        )
    }

    private func buildDoneState(
        task: TaskSummary,
        lineName: String,
        attentionCount: Int
    ) -> VeecoLiveActivityAttributes.ContentState {
        let preview = task.cleanDeliveryPreview
        let detail = preview.isEmpty ? "任务已完成，轻点查看交付详情" : preview
        return VeecoLiveActivityAttributes.ContentState(
            taskId: task.id,
            title: normalizedTitle(task.currentTitle.isEmpty ? task.title : task.currentTitle),
            lineName: lineName,
            engineName: displayEngine(task.deliveryAgent.isEmpty ? task.agent : task.deliveryAgent),
            phase: .done,
            statusLabel: "已交付",
            detail: detail,
            runningCount: 0,
            attentionCount: attentionCount,
            artifactsCount: task.artifactsCount,
            startedAt: Date(),
            updatedAt: Date()
        )
    }

    private func cleanedRunningDetail(_ task: TaskSummary) -> String {
        let live = TextClean.markdownPreview(task.liveSummary, maxLength: 72)
        if !live.isEmpty { return live }
        if task.status == "publishing" { return "正在整理交付物与摘要…" }
        if task.status == "queued" { return "已入队，等待执行引擎接手…" }
        return "正在本机 Mac 上推进执行…"
    }

    private func displayEngine(_ raw: String) -> String {
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.isEmpty || trimmed == "auto" { return "Veeco" }
        return TextClean.agentDisplayName(trimmed)
    }

    private func normalizedTitle(_ raw: String) -> String {
        let clean = raw
            .replacingOccurrences(of: "\n", with: " ")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        return clean.isEmpty ? "Veeco 任务" : clean
    }

    private func isSemanticallyEqual(
        _ lhs: VeecoLiveActivityAttributes.ContentState,
        _ rhs: VeecoLiveActivityAttributes.ContentState
    ) -> Bool {
        lhs.taskId == rhs.taskId
            && lhs.title == rhs.title
            && lhs.lineName == rhs.lineName
            && lhs.engineName == rhs.engineName
            && lhs.phase == rhs.phase
            && lhs.mascotForm == rhs.mascotForm
            && lhs.statusLabel == rhs.statusLabel
            && lhs.detail == rhs.detail
            && lhs.runningCount == rhs.runningCount
            && lhs.attentionCount == rhs.attentionCount
            && lhs.artifactsCount == rhs.artifactsCount
            && lhs.isQueued == rhs.isQueued
            && abs(lhs.startedAt.timeIntervalSince(rhs.startedAt)) < 2
    }
}
