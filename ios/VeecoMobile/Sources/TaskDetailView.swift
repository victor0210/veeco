import PhotosUI
import SwiftUI
import UIKit

// MARK: - Candidate Detail View (Before Confirmation)

struct CandidateDetailView: View {
    let candidate: CandidateItem
    @Environment(WorkbenchStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    @State private var isBusy = false
    @State private var fullBody: String?

    private var displayedBody: String {
        fullBody ?? candidate.body
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                VeecoCard(borderColor: VeecoPalette.info.opacity(0.3)) {
                    VStack(alignment: .leading, spacing: 10) {
                        HStack {
                            StatusPill(text: "待你确认", tone: .info, showDot: true)
                            Spacer()
                            Text(store.lineName(for: candidate.line))
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }

                        Text(candidate.title)
                            .font(.title3.weight(.bold))

                        HStack(spacing: 12) {
                            HStack(spacing: 5) {
                                AgentVendorIcon(
                                    agent: candidate.agent,
                                    hint: TextClean.agentDisplayName(candidate.agent),
                                    size: 13,
                                    monochromeTint: .secondary
                                )
                                Text(TextClean.agentDisplayName(candidate.agent))
                            }
                            Label(candidate.origin, systemImage: "tray.and.arrow.down")
                        }
                        .font(.caption)
                        .foregroundStyle(.secondary)
                    }
                }

                if !displayedBody.isEmpty {
                    VStack(alignment: .leading, spacing: 8) {
                        Text("任务说明")
                            .font(.footnote.weight(.semibold))
                            .foregroundStyle(.secondary)
                        VeecoCard {
                            MarkdownContentView(markdown: displayedBody)
                        }
                    }
                }

                if !candidate.criteria.isEmpty {
                    VStack(alignment: .leading, spacing: 8) {
                        Text("验收标准")
                            .font(.footnote.weight(.semibold))
                            .foregroundStyle(.secondary)
                        VeecoCard {
                            Text(candidate.criteria)
                                .font(.subheadline)
                                .foregroundStyle(.primary)
                        }
                    }
                }
            }
            .padding(16)
        }
        .background(VeecoPalette.canvas)
        .navigationTitle("任务确认")
        .navigationBarTitleDisplayMode(.inline)
        .task(id: candidate.id) {
            guard candidate.bodyTruncated else { return }
            if let detailed = try? await store.api.fetchCandidateDetail(id: candidate.id), !detailed.body.isEmpty {
                fullBody = detailed.body
            }
        }
        .safeAreaInset(edge: .bottom) {
            HStack(spacing: 12) {
                SecondaryCapsuleButton(title: "忽略") {
                    Task {
                        isBusy = true
                        await store.ignoreCandidate(candidate)
                        isBusy = false
                        dismiss()
                    }
                }
                Spacer()
                PrimaryCapsuleButton(title: "确认并开始执行", systemImage: "play.fill", isBusy: isBusy) {
                    Task {
                        isBusy = true
                        await store.confirmCandidate(candidate)
                        isBusy = false
                        dismiss()
                    }
                }
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 12)
            .background(.regularMaterial)
            .overlay(alignment: .top) { Divider().opacity(0.5) }
        }
    }
}

// MARK: - Full Native Task Session & Delivery Reader

struct TaskDetailView: View {
    let taskID: String
    var embeddedInChat: Bool = false
    var onOpenSessionSwitcher: (() -> Void)? = nil

    @Environment(WorkbenchStore.self) private var store
    @Environment(\.dismiss) private var dismiss

    @State private var detail: TaskDetail?
    @State private var isLoading = true
    @State private var errorMessage = ""
    @State private var followupText = ""
    @State private var isSendingFollowup = false
    @State private var isStopping = false
    @State private var runningSendMode: RunningSendMode = .steer
    @State private var followupAgent: String = ""
    @State private var followupModelParams = ModelParams()
    @State private var followupExecMode: FollowupExecMode = .turbo
    @State private var selectedPhotos: [PhotosPickerItem] = []
    @State private var pendingAttachments: [UploadedAttachment] = []
    @State private var uploadingItems: [UploadingPhotoItem] = []
    @State private var isUploadingAttachments = false

    @State private var customQuestionAnswer = ""
    @State private var multiQuestionSelections: [String: String] = [:]
    @State private var planFeedback = ""
    @State private var showPlanRevise = false
    @State private var showArtifactsSheet = false
    @State private var showStepsSheet = false
    @State private var diffReviewSheetMode: DiffReviewSheetMode?
    @State private var lineGitStatus: LineGitStatus?
    @State private var showDeleteAlert = false
    @State private var liveStreamLine: String = ""
    @State private var liveStreamText: String = ""
    @State private var liveSteps: [LiveToolStep] = []
    @State private var liveThinkingBuf: String = ""
    @State private var liveThinkingHint: String = ""
    @State private var liveElapsedBase: Int = 0
    @State private var liveElapsedAnchor: Date = Date()
    @State private var visibleHistoryLimit: Int = 40
    @State private var hasScrolledInitially = false

    @FocusState private var isFollowupFocused: Bool

    enum DiffReviewSheetMode: Identifiable {
        case task(taskId: String, initialRound: Int?)
        case workspace(line: String, branch: String)

        var id: String {
            switch self {
            case .task(let tid, let r): return "task-\(tid)-\(r ?? 0)"
            case .workspace(let line, let branch): return "ws-\(line)-\(branch)"
            }
        }
    }

    enum RunningSendMode: String, CaseIterable, Identifiable {
        case steer
        case queue
        var id: String { rawValue }
        var label: String {
            switch self {
            case .steer: return "立即插话"
            case .queue: return "排队续接"
            }
        }
        var icon: String {
            switch self {
            case .steer: return "bolt.fill"
            case .queue: return "text.append"
            }
        }
    }

    enum FollowupExecMode: String, CaseIterable, Identifiable {
        case turbo
        case plan
        case sandbox
        var id: String { rawValue }
        var label: String {
            switch self {
            case .turbo: return "自动推进"
            case .plan: return "先规划确认"
            case .sandbox: return "沙盒只读"
            }
        }
        var shortLabel: String {
            switch self {
            case .turbo: return "自动"
            case .plan: return "先规划"
            case .sandbox: return "只读"
            }
        }
        var icon: String {
            switch self {
            case .turbo: return "bolt.fill"
            case .plan: return "list.clipboard"
            case .sandbox: return "lock.shield"
            }
        }
    }

    private struct TimelineEntry: Identifiable {
        let id: String
        let role: String // "user", "assistant", "supplement"
        let text: String
        let attachments: [UploadedAttachment]
        let agent: String
        let at: Int
        let sortTime: Int
        let sortOrder: Int
    }

    private var liveStreamKey: String {
        "\(taskID)-\(detail?.isRunning == true)-\(detail?.revision ?? 0)"
    }

    /// Watches the store's polled task summary so detail reloads immediately whenever Mac finishes/updates a turn.
    private var storeTaskSyncKey: String {
        guard let summary = store.state.tasks.first(where: { $0.id == taskID }) else { return "" }
        return "\(summary.status)-\(summary.revision)-\(summary.updated)-\(summary.turnsCount)-\(summary.artifactsCount)-\(summary.queuedMessages.count)-\(summary.ackedAt)"
    }

    private var canSendFollowup: Bool {
        !followupText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !pendingAttachments.isEmpty
    }

    var body: some View {
        Group {
            if let detail {
                contentView(detail)
            } else if isLoading {
                ProgressView("加载任务详情…")
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .background(VeecoPalette.canvas)
            } else {
                ContentUnavailableView {
                    Label("无法加载任务", systemImage: "exclamationmark.triangle")
                } description: {
                    Text(errorMessage.isEmpty ? "请检查 Mac 连接状态后重试" : errorMessage)
                } actions: {
                    PrimaryCapsuleButton(title: "重试") {
                        Task { await loadDetail() }
                    }
                }
            }
        }
        .modifier(ConditionalNavTitleModifier(enabled: onOpenSessionSwitcher == nil, title: detail?.title ?? "任务详情"))
        .navigationBarTitleDisplayMode(.inline)
        .toolbar(.hidden, for: .tabBar)
        .toolbar {
            if let onOpenSessionSwitcher {
                ToolbarItem(placement: .principal) {
                    Button {
                        Haptics.light()
                        isFollowupFocused = false
                        KeyboardHelper.dismiss()
                        onOpenSessionSwitcher()
                    } label: {
                        HStack(spacing: 4) {
                            Text(detail?.title ?? store.state.tasks.first(where: { $0.id == taskID })?.title ?? "任务会话")
                                .font(.headline)
                                .foregroundStyle(.primary)
                                .lineLimit(1)
                            Image(systemName: "chevron.down")
                                .font(.caption2.weight(.semibold))
                                .foregroundStyle(.secondary)
                        }
                        .padding(.horizontal, 6)
                        .padding(.vertical, 4)
                        .frame(maxWidth: 168)
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("切换会话")
                }
            }
            ToolbarItemGroup(placement: .topBarTrailing) {
                if let detail, !detail.artifacts.isEmpty {
                    Button {
                        Haptics.light()
                        isFollowupFocused = false
                        KeyboardHelper.dismiss()
                        showArtifactsSheet = true
                    } label: {
                        HStack(spacing: 4) {
                            Image(systemName: "folder")
                                .font(.subheadline.weight(.medium))
                            Text("\(detail.artifacts.count)")
                                .font(.caption.weight(.semibold).monospacedDigit())
                        }
                    }
                    .accessibilityLabel("查看 \(detail.artifacts.count) 个产物文件")
                }
                if let detail {
                    taskActionMenu(detail)
                }
            }
        }
        .task(id: taskID) {
            if detail?.id != taskID {
                errorMessage = ""
                followupAgent = ""
                followupModelParams = ModelParams()
                if let cached = store.cachedTaskDetail(for: taskID) {
                    detail = cached
                    isLoading = false
                    if !cached.agent.isEmpty {
                        followupAgent = cached.agent
                        followupModelParams = cached.modelParams
                    }
                } else {
                    detail = nil
                    isLoading = true
                }
            }
            hasScrolledInitially = false
            visibleHistoryLimit = 40
            await loadDetail()
            #if targetEnvironment(simulator)
            let args = ProcessInfo.processInfo.arguments
            if let idx = args.firstIndex(of: "--veeco-sim-draft"), idx + 1 < args.count {
                followupText = args[idx + 1]
            }
            if args.contains("--veeco-sim-focus") {
                try? await Task.sleep(nanoseconds: 350_000_000)
                isFollowupFocused = true
            }
            if args.contains("--veeco-sim-artifacts") {
                try? await Task.sleep(nanoseconds: 350_000_000)
                showArtifactsSheet = true
            }
            #endif
        }
        .onChange(of: storeTaskSyncKey) { oldVal, newVal in
            guard !newVal.isEmpty, oldVal != newVal else { return }
            Task { await loadDetail() }
        }
        .task(id: liveStreamKey) {
            guard detail?.isRunning == true else {
                liveStreamText = ""
                liveStreamLine = ""
                liveSteps = []
                liveThinkingBuf = ""
                liveThinkingHint = ""
                return
            }
            await observeLiveUpdatesIfNeeded()
        }
        .task(id: liveStreamKey) {
            guard detail?.isRunning == true else { return }
            while !Task.isCancelled && detail?.isRunning == true {
                // Fallback sync every 4s in case SSE closed early or missed a turn transition
                try? await Task.sleep(nanoseconds: 4_000_000_000)
                if Task.isCancelled { break }
                await loadDetail()
            }
        }
        .task(id: detail?.line ?? "") {
            guard let lineID = detail?.line, !lineID.isEmpty else {
                lineGitStatus = nil
                return
            }
            lineGitStatus = try? await store.api.fetchLineGitStatus(line: lineID)
        }
        .sheet(item: $diffReviewSheetMode) { mode in
            CodeChangeReviewSheet(mode: mode)
                .presentationDetents([.medium, .large])
                .presentationDragIndicator(.visible)
        }
        .sheet(isPresented: $showArtifactsSheet) {
            TaskArtifactsSheet(
                taskTitle: detail?.title ?? "产物文件",
                artifacts: detail?.artifacts ?? []
            )
            .presentationDetents([.medium, .large])
            .presentationDragIndicator(.visible)
        }
        .sheet(isPresented: $showStepsSheet) {
            TaskStepsSheet(steps: detail?.steps ?? [])
                .presentationDetents([.medium, .large])
                .presentationDragIndicator(.visible)
        }
        .alert("确认删除此任务？", isPresented: $showDeleteAlert) {
            Button("取消", role: .cancel) {}
            Button(detail?.isRunning == true ? "中止并删除" : "确认删除", role: .destructive) {
                deleteTaskOptimistically()
            }
        } message: {
            Text(
                detail?.isRunning == true
                    ? "该任务正在执行，删除后将立即中止并从 Mac 工作台移除，无法恢复。"
                    : "删除后将从 Mac 工作台移除该任务及其记录，无法恢复。"
            )
        }
    }

    private func buildTimeline(_ detail: TaskDetail) -> [TimelineEntry] {
        var entries: [TimelineEntry] = []
        if !detail.turns.isEmpty {
            let userRounds = detail.turns.filter { $0.role == "user" }
            for (idx, turn) in detail.turns.enumerated() {
                var atts = turn.attachments
                if turn.role == "user" && turn.round == 1 && atts.isEmpty && userRounds.count <= 1 && !detail.attachments.isEmpty {
                    atts = detail.attachments
                }
                entries.append(
                    TimelineEntry(
                        id: "turn-\(turn.round)-\(turn.role)-\(idx)",
                        role: turn.role,
                        text: turn.text,
                        attachments: atts,
                        agent: turn.agent,
                        at: turn.at,
                        sortTime: turn.at > 0 ? turn.at : (detail.created + idx),
                        sortOrder: idx * 10
                    )
                )
            }
        } else {
            if !detail.body.isEmpty || !detail.attachments.isEmpty {
                entries.append(
                    TimelineEntry(
                        id: "initial-body",
                        role: "user",
                        text: detail.body,
                        attachments: detail.attachments,
                        agent: detail.agent,
                        at: detail.created,
                        sortTime: detail.created,
                        sortOrder: 0
                    )
                )
            }
            if let deliv = detail.delivery, !deliv.body.isEmpty {
                entries.append(
                    TimelineEntry(
                        id: "initial-delivery",
                        role: "assistant",
                        text: deliv.body,
                        attachments: [],
                        agent: detail.agent,
                        at: deliv.created,
                        sortTime: max(deliv.created, detail.created + 1),
                        sortOrder: 10
                    )
                )
            }
        }

        // Include material supplement events (aligned with Web static/agent.js)
        let supplements = detail.events.filter { ev in
            guard ev.kind == "material" else { return false }
            let b = ev.body
            return !b.hasPrefix("验收返工：") && !b.hasPrefix("【用户已批准执行方案】")
        }
        for (idx, ev) in supplements.enumerated() {
            entries.append(
                TimelineEntry(
                    id: "sup-\(ev.id)-\(idx)",
                    role: "supplement",
                    text: ev.body,
                    attachments: ev.attachments,
                    agent: "",
                    at: ev.created,
                    sortTime: ev.created,
                    sortOrder: 500 + idx
                )
            )
        }

        entries.sort { lhs, rhs in
            if lhs.sortTime != rhs.sortTime { return lhs.sortTime < rhs.sortTime }
            return lhs.sortOrder < rhs.sortOrder
        }
        return entries
    }

    private func contentView(_ detail: TaskDetail) -> some View {
        let timeline = buildTimeline(detail)
        let hiddenHistoryCount = max(0, timeline.count - visibleHistoryLimit)
        let visibleTimeline = hiddenHistoryCount > 0
            ? Array(timeline.suffix(visibleHistoryLimit))
            : timeline
        let timelineGalleryImages: [GalleryImageItem] = {
            var seen = Set<String>()
            var result: [GalleryImageItem] = []
            for entry in timeline {
                for att in entry.attachments where att.isImage && seen.insert(att.id).inserted {
                    result.append(GalleryImageItem(id: att.id, title: att.filename, path: att.resolvedPath))
                }
            }
            return result
        }()

        return VStack(spacing: 0) {
            ScrollViewReader { proxy in
                ScrollView {
                    // Use non-lazy VStack so variable-height Markdown turns never mutate
                    // UIScrollView.contentSize mid-scroll or trigger endless bottom bounce.
                    VStack(alignment: .leading, spacing: 16) {
                        headerStrip(detail)

                        if (lineGitStatus?.isGit == true && !(lineGitStatus?.branch ?? "").isEmpty) || !detail.turnChanges.isEmpty {
                            gitAndChangesStrip(detail)
                        }

                        if hiddenHistoryCount > 0 {
                            Button {
                                Haptics.light()
                                visibleHistoryLimit += 40
                            } label: {
                                HStack(spacing: 6) {
                                    Image(systemName: "clock.arrow.circlepath")
                                        .font(.caption.weight(.medium))
                                    Text("展开更早的 \(hiddenHistoryCount) 条记录")
                                        .font(.caption.weight(.medium))
                                }
                                .foregroundStyle(.secondary)
                                .padding(.horizontal, 12)
                                .padding(.vertical, 7)
                                .background(VeecoPalette.surface, in: Capsule())
                                .overlay(
                                    Capsule()
                                        .strokeBorder(VeecoPalette.separator, lineWidth: 0.7)
                                )
                            }
                            .buttonStyle(.plain)
                            .frame(maxWidth: .infinity)
                        }

                        // 1. Conversation Turns + Material Supplements
                        ForEach(visibleTimeline) { entry in
                            timelineRow(entry, galleryImages: timelineGalleryImages)
                                .id(entry.id)
                        }

                        // 2. Plan Confirmation Card
                        if detail.isPlanConfirm, let plan = detail.plan {
                            planConfirmCard(detail: detail, plan: plan)
                        }

                        // 3. Pending Agent Question Card
                        if detail.isQuestion, let q = detail.pendingQuestion {
                            agentQuestionCard(detail: detail, question: q)
                        }

                        // 4. Live Status & Streaming Output (placed naturally at the bottom of the stream, matching Web)
                        if detail.isRunning {
                            liveRunningStrip(detail)
                        }

                        if detail.isRunning && !liveStreamText.isEmpty {
                            VStack(alignment: .leading, spacing: 8) {
                                MarkdownContentView(markdown: liveStreamText)
                                    .equatable()
                                HStack(spacing: 6) {
                                    ProgressView()
                                        .controlSize(.mini)
                                    Text("实时输出中…")
                                        .font(.caption2)
                                        .foregroundStyle(.tertiary)
                                }
                            }
                        }

                        // 5. Unacked Delivery Banner
                        if detail.isUnackedDelivery {
                            unackedDeliveryBanner(detail)
                        }

                        // 6. Queued follow-up messages
                        if !detail.queuedMessages.isEmpty {
                            queuedMessagesSection(detail.queuedMessages)
                        }

                        Color.clear
                            .frame(height: 1)
                            .id("bottom-anchor")
                    }
                    .padding(16)
                }
                .id(detail.id)
                .initialBottomScrollAnchor()
                .scrollDismissesKeyboard(.interactively)
                .dismissKeyboardOnTap()
                .veecoRefreshable {
                    await loadDetail()
                }
                .onAppear {
                    if !hasScrolledInitially {
                        hasScrolledInitially = true
                        if #unavailable(iOS 18.0) {
                            DispatchQueue.main.asyncAfter(deadline: .now() + 0.05) {
                                proxy.scrollTo("bottom-anchor", anchor: .bottom)
                            }
                        }
                    }
                }
                .onChange(of: timeline.count) { oldCount, newCount in
                    guard newCount > oldCount else { return }
                    withAnimation(.easeOut(duration: 0.2)) {
                        proxy.scrollTo("bottom-anchor", anchor: .bottom)
                    }
                }
                .onChange(of: detail.isRunning) { oldRunning, running in
                    if !oldRunning && running {
                        withAnimation(.easeOut(duration: 0.2)) {
                            proxy.scrollTo("bottom-anchor", anchor: .bottom)
                        }
                    }
                }
                .onChange(of: isFollowupFocused) { _, focused in
                    if focused {
                        DispatchQueue.main.asyncAfter(deadline: .now() + 0.12) {
                            withAnimation(.easeOut(duration: 0.2)) {
                                proxy.scrollTo("bottom-anchor", anchor: .bottom)
                            }
                        }
                    }
                }
            }

            // Sticky Web-aligned Follow-up / Steer / Queue Composer
            if !detail.isPlanConfirm && !detail.isQuestion {
                followupComposer(detail)
            }
        }
        .background(Color(.systemBackground))
    }

    // MARK: - Subviews

    private func gitAndChangesStrip(_ detail: TaskDetail) -> some View {
        let totalFiles = detail.turnChanges.reduce(0) { $0 + $1.filesCount }
        let totalAdded = detail.turnChanges.reduce(0) { $0 + $1.added }
        let totalRemoved = detail.turnChanges.reduce(0) { $0 + $1.removed }

        return ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                if let git = lineGitStatus, git.isGit, !git.branch.isEmpty {
                    Button {
                        Haptics.light()
                        diffReviewSheetMode = .workspace(line: detail.line, branch: git.branch)
                    } label: {
                        HStack(spacing: 5) {
                            Image(systemName: "arrow.triangle.branch")
                                .font(.system(size: 11, weight: .semibold))
                                .foregroundStyle(.secondary)
                            Text(git.branch)
                                .font(.caption.weight(.medium))
                                .foregroundStyle(.primary)
                            if git.dirty && git.diffFiles > 0 {
                                Text("· \(git.diffFiles) 改动")
                                    .font(.caption2)
                                    .foregroundStyle(VeecoPalette.warn)
                            }
                        }
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .background(VeecoPalette.surface, in: Capsule())
                        .overlay(Capsule().strokeBorder(VeecoPalette.separator, lineWidth: 0.7))
                    }
                    .buttonStyle(.plain)
                }

                if totalFiles > 0 {
                    Button {
                        Haptics.light()
                        diffReviewSheetMode = .task(taskId: detail.id, initialRound: detail.turnChanges.last?.round)
                    } label: {
                        HStack(spacing: 5) {
                            Image(systemName: "doc.text.magnifyingglass")
                                .font(.system(size: 11, weight: .semibold))
                                .foregroundStyle(VeecoPalette.info)
                            Text("\(totalFiles) 个文件变更")
                                .font(.caption.weight(.medium))
                                .foregroundStyle(.primary)
                            if totalAdded > 0 {
                                Text("+\(totalAdded)")
                                    .font(.caption2.weight(.semibold).monospacedDigit())
                                    .foregroundStyle(VeecoPalette.ok)
                            }
                            if totalRemoved > 0 {
                                Text("-\(totalRemoved)")
                                    .font(.caption2.weight(.semibold).monospacedDigit())
                                    .foregroundStyle(VeecoPalette.danger)
                            }
                        }
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .background(VeecoPalette.surface, in: Capsule())
                        .overlay(Capsule().strokeBorder(VeecoPalette.separator, lineWidth: 0.7))
                    }
                    .buttonStyle(.plain)
                }
            }
        }
    }

    private func headerStrip(_ detail: TaskDetail) -> some View {
        HStack(spacing: 8) {
            StatusPill(text: statusLabel(detail), tone: statusTone(detail), showDot: true, isLive: detail.isRunning)
            Text(store.lineName(for: detail.line))
                .font(.caption.weight(.medium))
                .foregroundStyle(.secondary)
            Text("·")
                .foregroundStyle(.tertiary)
            Text(TextClean.agentDisplayName(detail.agent))
                .font(.caption)
                .foregroundStyle(.secondary)
            Spacer()
            Button {
                Haptics.selection()
                store.liveStage.open(taskId: detail.id, lineId: detail.line, api: store.api)
            } label: {
                HStack(spacing: 4) {
                    Image(systemName: "display")
                        .font(.system(size: 11, weight: .semibold))
                    Text(store.liveStage.isActive ? "实时画面·运行" : "实时画面")
                        .font(.caption2.weight(.semibold))
                }
                .foregroundStyle(detail.status == "blocked" ? VeecoPalette.warn : .secondary)
                .padding(.horizontal, 8)
                .padding(.vertical, 4)
                .background(
                    (detail.status == "blocked" ? VeecoPalette.warn : Color.primary).opacity(detail.status == "blocked" ? 0.14 : 0.06),
                    in: Capsule()
                )
            }
            .buttonStyle(.plain)
            .accessibilityLabel("打开关联此任务的电脑实时画面")
            Text(TextClean.relativeTime(from: detail.updated))
                .font(.caption)
                .foregroundStyle(.tertiary)
        }
    }

    private func liveRunningStrip(_ detail: TaskDetail) -> some View {
        let agentName = TextClean.agentDisplayName(
            detail.liveActivity?.agent.isEmpty == false ? detail.liveActivity!.agent : detail.agent
        )
        let hasRunningStep = liveSteps.contains(where: { $0.status == .running })
        let isResponding = !hasRunningStep && !liveStreamText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        let fallbackLine: String = {
            if !liveStreamLine.isEmpty { return liveStreamLine }
            if !hasRunningStep && !liveThinkingHint.isEmpty { return liveThinkingHint }
            if !liveSteps.isEmpty { return "处理执行结果并推进下一步…" }
            if let s = detail.liveActivity?.summary, !s.isEmpty { return s }
            return "分析问题与上下文…"
        }()
        return LiveRunningStripView(
            agentName: agentName,
            summary: fallbackLine,
            steps: liveSteps,
            isResponding: isResponding,
            baseElapsedSeconds: max(liveElapsedBase, detail.liveActivity?.elapsedSeconds ?? 0),
            anchorDate: liveElapsedAnchor
        )
    }

    @ViewBuilder
    private func timelineRow(_ entry: TimelineEntry, galleryImages: [GalleryImageItem]) -> some View {
        if entry.role == "user" || entry.role == "supplement" {
            let visibleText = TextClean.cleanUserDisplayText(entry.text, hasAttachments: !entry.attachments.isEmpty)
            VStack(alignment: .trailing, spacing: 6) {
                if !entry.attachments.isEmpty {
                    HStack {
                        Spacer(minLength: 36)
                        MessageAttachmentsView(
                            attachments: entry.attachments,
                            alignRight: true,
                            galleryImages: galleryImages
                        )
                    }
                }
                if !visibleText.isEmpty {
                    HStack {
                        Spacer(minLength: 36)
                        Text(visibleText)
                            .font(.body)
                            .foregroundStyle(.primary)
                            .padding(.horizontal, 14)
                            .padding(.vertical, 10)
                            .background(Color.primary.opacity(0.07), in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                            .textSelection(.enabled)
                    }
                }
                if entry.role == "supplement" {
                    HStack {
                        Spacer()
                        Text(entry.at > 0 ? "补充说明 · \(TextClean.relativeTime(from: entry.at))" : "补充说明")
                            .font(.caption2)
                            .foregroundStyle(.tertiary)
                    }
                }
            }
        } else {
            VStack(alignment: .leading, spacing: 8) {
                MarkdownContentView(markdown: entry.text)
                    .equatable()
                HStack(spacing: 8) {
                    if !entry.agent.isEmpty {
                        Text(TextClean.agentDisplayName(entry.agent))
                    }
                    if entry.at > 0 {
                        Text("·")
                        Text(TextClean.relativeTime(from: entry.at))
                    }
                    Spacer()
                    Button {
                        UIPasteboard.general.string = entry.text
                        Haptics.light()
                        store.showToast("已复制正文")
                    } label: {
                        Image(systemName: "doc.on.doc")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    .buttonStyle(.plain)
                }
                .font(.caption2)
                .foregroundStyle(.tertiary)
            }
        }
    }

    private func planConfirmCard(detail: TaskDetail, plan: TaskPlan) -> some View {
        VeecoCard(borderColor: VeecoPalette.info.opacity(0.35)) {
            VStack(alignment: .leading, spacing: 12) {
                HStack {
                    StatusPill(text: "待批执行计划", tone: .info, showDot: true)
                    Spacer()
                    Text("Rev \(plan.revision)")
                        .font(.caption2.monospaced())
                        .foregroundStyle(.tertiary)
                }

                if !plan.summary.isEmpty {
                    Text(plan.summary)
                        .font(.subheadline.weight(.medium))
                }

                if !plan.steps.isEmpty {
                    VStack(alignment: .leading, spacing: 6) {
                        ForEach(Array(plan.steps.enumerated()), id: \.offset) { idx, step in
                            HStack(alignment: .top, spacing: 8) {
                                Text("\(idx + 1).")
                                    .font(.caption.weight(.semibold).monospacedDigit())
                                    .foregroundStyle(.secondary)
                                Text(step)
                                    .font(.subheadline)
                            }
                        }
                    }
                } else if !plan.body.isEmpty {
                    MarkdownContentView(markdown: plan.body)
                }

                if showPlanRevise {
                    TextField("填写修改意见…", text: $planFeedback, axis: .vertical)
                        .font(.subheadline)
                        .focused($isFollowupFocused)
                        .padding(10)
                        .background(VeecoPalette.canvas, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                }

                HStack(spacing: 10) {
                    SecondaryCapsuleButton(title: showPlanRevise ? "提交修改意见" : "退回修改") {
                        if showPlanRevise {
                            isFollowupFocused = false
                            KeyboardHelper.dismiss()
                            Task { await submitPlanDecision(detail: detail, plan: plan, decision: "revise") }
                        } else {
                            withAnimation { showPlanRevise = true }
                        }
                    }
                    Spacer()
                    PrimaryCapsuleButton(title: "批准并执行", systemImage: "checkmark") {
                        isFollowupFocused = false
                        KeyboardHelper.dismiss()
                        Task { await submitPlanDecision(detail: detail, plan: plan, decision: "approve") }
                    }
                }
            }
        }
    }

    private func agentQuestionCard(detail: TaskDetail, question: PendingQuestion) -> some View {
        let promptItems = question.questions.isEmpty
            ? [QuestionPromptItem(id: "q1", question: question.prompt.isEmpty ? "请确认下一步处理方式" : question.prompt, context: question.context, options: question.optionItems, allowFreeform: question.allowFreeform)]
            : question.questions
        let isMulti = promptItems.count > 1

        return VeecoCard(borderColor: VeecoPalette.warn.opacity(0.38)) {
            VStack(alignment: .leading, spacing: 12) {
                HStack {
                    StatusPill(text: isMulti ? "子代理等待你的 \(promptItems.count) 项确认" : "子代理等待你的回复", tone: .warn, showDot: true)
                    Spacer()
                    Button("跳过按推荐推进") {
                        isFollowupFocused = false
                        KeyboardHelper.dismiss()
                        Task { await submitQuestionAnswer(detail: detail, answer: "", optionIndex: nil, dismissed: true) }
                    }
                    .font(.caption.weight(.medium))
                    .foregroundStyle(.secondary)
                }

                if !question.context.isEmpty && promptItems.first?.context != question.context {
                    Text(question.context)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }

                if !isMulti, let single = promptItems.first {
                    Text(single.question)
                        .font(.subheadline.weight(.medium))

                    if !single.options.isEmpty {
                        VStack(spacing: 8) {
                            ForEach(Array(single.options.enumerated()), id: \.offset) { idx, opt in
                                Button {
                                    isFollowupFocused = false
                                    KeyboardHelper.dismiss()
                                    Task { await submitQuestionAnswer(detail: detail, answer: opt.label, optionIndex: idx) }
                                } label: {
                                    HStack(alignment: .center, spacing: 8) {
                                        VStack(alignment: .leading, spacing: 3) {
                                            HStack(spacing: 6) {
                                                if opt.recommended {
                                                    Text("推荐")
                                                        .font(.caption2.weight(.semibold))
                                                        .foregroundStyle(VeecoPalette.ok)
                                                        .padding(.horizontal, 6)
                                                        .padding(.vertical, 2)
                                                        .background(VeecoPalette.ok.opacity(0.14), in: Capsule())
                                                }
                                                Text(opt.label)
                                                    .font(.subheadline.weight(.medium))
                                                    .foregroundStyle(.primary)
                                                    .multilineTextAlignment(.leading)
                                            }
                                            if !opt.detail.isEmpty {
                                                Text(opt.detail)
                                                    .font(.caption)
                                                    .foregroundStyle(.secondary)
                                                    .multilineTextAlignment(.leading)
                                            }
                                        }
                                        Spacer()
                                        Image(systemName: "arrow.right")
                                            .font(.caption.weight(.semibold))
                                            .foregroundStyle(.secondary)
                                    }
                                    .padding(.horizontal, 12)
                                    .padding(.vertical, 10)
                                    .background(Color.primary.opacity(0.05), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                                }
                                .buttonStyle(.plain)
                            }
                        }
                    }

                    if single.allowFreeform {
                        HStack(spacing: 8) {
                            TextField("输入自定义回复…", text: $customQuestionAnswer)
                                .font(.subheadline)
                                .focused($isFollowupFocused)
                                .padding(.horizontal, 12)
                                .frame(height: 38)
                                .background(VeecoPalette.canvas, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                            VoiceMicButton(
                                voice: store.voice,
                                targetID: "task-question",
                                text: $customQuestionAnswer,
                                visualSize: 32,
                                hitSize: 36,
                                fillsWhenIdle: true,
                                foregroundColor: .primary,
                                onAutoSend: { ans in
                                    isFollowupFocused = false
                                    KeyboardHelper.dismiss()
                                    Task { await submitQuestionAnswer(detail: detail, answer: ans, optionIndex: nil) }
                                },
                                onNotice: { msg, err in store.showToast(msg, isError: err) }
                            )
                            PrimaryCapsuleButton(title: "回复") {
                                if store.voice.isRecording && store.voice.activeTargetID == "task-question" {
                                    customQuestionAnswer = store.voice.stop()
                                }
                                let txt = customQuestionAnswer.trimmingCharacters(in: .whitespacesAndNewlines)
                                guard !txt.isEmpty else { return }
                                isFollowupFocused = false
                                KeyboardHelper.dismiss()
                                Task { await submitQuestionAnswer(detail: detail, answer: txt, optionIndex: nil) }
                            }
                        }
                    }
                } else {
                    VStack(alignment: .leading, spacing: 14) {
                        ForEach(Array(promptItems.enumerated()), id: \.element.id) { qIdx, qItem in
                            VStack(alignment: .leading, spacing: 8) {
                                Text("\(qIdx + 1). \(qItem.question)")
                                    .font(.subheadline.weight(.medium))
                                if !qItem.options.isEmpty {
                                    VStack(spacing: 6) {
                                        ForEach(Array(qItem.options.enumerated()), id: \.offset) { _, opt in
                                            let selected = multiQuestionSelections[qItem.id] == opt.label
                                            Button {
                                                Haptics.selection()
                                                multiQuestionSelections[qItem.id] = opt.label
                                            } label: {
                                                HStack(alignment: .center, spacing: 8) {
                                                    Image(systemName: selected ? "checkmark.circle.fill" : "circle")
                                                        .font(.subheadline)
                                                        .foregroundStyle(selected ? VeecoPalette.info : .secondary)
                                                    VStack(alignment: .leading, spacing: 2) {
                                                        HStack(spacing: 6) {
                                                            if opt.recommended {
                                                                Text("推荐")
                                                                    .font(.caption2.weight(.semibold))
                                                                    .foregroundStyle(VeecoPalette.ok)
                                                                    .padding(.horizontal, 5)
                                                                    .padding(.vertical, 1.5)
                                                                    .background(VeecoPalette.ok.opacity(0.14), in: Capsule())
                                                            }
                                                            Text(opt.label)
                                                                .font(.subheadline)
                                                                .foregroundStyle(.primary)
                                                                .multilineTextAlignment(.leading)
                                                        }
                                                        if !opt.detail.isEmpty {
                                                            Text(opt.detail)
                                                                .font(.caption)
                                                                .foregroundStyle(.secondary)
                                                                .multilineTextAlignment(.leading)
                                                        }
                                                    }
                                                    Spacer()
                                                }
                                                .padding(.horizontal, 10)
                                                .padding(.vertical, 8)
                                                .background(
                                                    selected ? VeecoPalette.info.opacity(0.10) : Color.primary.opacity(0.045),
                                                    in: RoundedRectangle(cornerRadius: 10, style: .continuous)
                                                )
                                            }
                                            .buttonStyle(.plain)
                                        }
                                    }
                                }
                                if qItem.allowFreeform {
                                    TextField(
                                        "或输入第 \(qIdx + 1) 题补充说明…",
                                        text: Binding(
                                            get: { multiQuestionSelections[qItem.id] ?? "" },
                                            set: { multiQuestionSelections[qItem.id] = $0 }
                                        )
                                    )
                                    .font(.footnote)
                                    .padding(.horizontal, 10)
                                    .frame(height: 34)
                                    .background(VeecoPalette.canvas, in: RoundedRectangle(cornerRadius: 9, style: .continuous))
                                }
                            }
                        }

                        HStack {
                            Spacer()
                            let pairs = promptItems.compactMap { qItem -> [String: String]? in
                                let ans = (multiQuestionSelections[qItem.id] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
                                guard !ans.isEmpty else { return nil }
                                return ["question": qItem.question, "answer": ans]
                            }
                            PrimaryCapsuleButton(title: "合并提交回复 (\(pairs.count)/\(promptItems.count))", systemImage: "paperplane.fill") {
                                guard !pairs.isEmpty else {
                                    store.showToast("请至少选择或填写一项答复", isError: true)
                                    return
                                }
                                isFollowupFocused = false
                                KeyboardHelper.dismiss()
                                Task {
                                    await submitQuestionAnswer(detail: detail, answer: "", optionIndex: nil, answers: pairs)
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    private func unackedDeliveryBanner(_ detail: TaskDetail) -> some View {
        VeecoCard(borderColor: VeecoPalette.ok.opacity(0.35)) {
            HStack(spacing: 12) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("任务已交付，等待你验收")
                        .font(.subheadline.weight(.semibold))
                    Text("确认结果满意后可一键标记验收通过")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Spacer()
                PrimaryCapsuleButton(title: "验收通过", systemImage: "checkmark") {
                    Task {
                        do {
                            try await store.api.ackTask(id: detail.id, acked: true)
                            Haptics.success()
                            store.showToast("已标记验收通过")
                            await refreshDetailAndStore()
                        } catch {
                            store.showToast(error.localizedDescription, isError: true)
                        }
                    }
                }
            }
        }
    }

    private func queuedMessagesSection(_ items: [QueuedMessage]) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("排队中的补充指令 (\(items.count))")
                .font(.caption.weight(.semibold))
                .foregroundStyle(.secondary)
            ForEach(items) { msg in
                HStack(spacing: 8) {
                    Image(systemName: "text.badge.plus")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                    Text(msg.text)
                        .font(.footnote)
                        .foregroundStyle(.primary)
                }
                .padding(10)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
            }
        }
    }

    // MARK: - Unified Elevated Native Composer Card

    private func followupComposer(_ detail: TaskDetail) -> some View {
        let placeholder: String = {
            if detail.isRunning {
                return runningSendMode == .steer
                    ? "补充要求立即插话（支持图片与视频）…"
                    : "排队续接（本轮结束后自动继续）…"
            }
            return "继续追问、补充说明或附带图片/视频…"
        }()
        let slotsLeft = max(0, TextClean.maxAttachments - pendingAttachments.count - uploadingItems.count)
        let activeAgent = followupAgent.isEmpty ? detail.agent : followupAgent
        let hasAttachments = !pendingAttachments.isEmpty || isUploadingAttachments || !uploadingItems.isEmpty

        return VeecoComposerShell(isFocused: isFollowupFocused, bottomPadding: isFollowupFocused ? 6 : 8) {
            VStack(alignment: .leading, spacing: 0) {
                ComposerAttachmentsStrip(
                    attachments: pendingAttachments,
                    isUploading: isUploadingAttachments,
                    uploadingItems: uploadingItems,
                    horizontalPadding: 14
                ) { removeID in
                    pendingAttachments.removeAll { $0.id == removeID }
                }

                TextField(placeholder, text: $followupText, axis: .vertical)
                    .font(.system(size: 16))
                    .lineLimit(1...5)
                    .focused($isFollowupFocused)
                    .padding(.horizontal, 16)
                    .padding(.top, hasAttachments ? 8 : 14)
                    .padding(.bottom, 8)

                // Borderless, low-noise bottom action row
                HStack(spacing: 4) {
                    PhotosPicker(
                        selection: $selectedPhotos,
                        maxSelectionCount: max(1, slotsLeft),
                        matching: .any(of: [.images, .videos])
                    ) {
                        Image(systemName: "plus")
                            .font(.system(size: 17, weight: .medium))
                            .foregroundStyle(slotsLeft > 0 ? Color.secondary : Color.secondary.opacity(0.35))
                            .frame(width: 34, height: 34)
                            .contentShape(Circle())
                    }
                    .disabled(slotsLeft == 0 || isUploadingAttachments)
                    .onChange(of: selectedPhotos) { _, items in
                        guard !items.isEmpty else { return }
                        Task {
                            await uploadPickedPhotos(items, line: detail.line)
                            selectedPhotos = []
                        }
                    }

                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 1) {
                            if detail.isRunning {
                                // Calm single-track segmented capsule (no loud solid-black pill competing with Stop)
                                HStack(spacing: 2) {
                                    ForEach(RunningSendMode.allCases) { m in
                                        let selected = runningSendMode == m
                                        Button {
                                            withAnimation(.snappy(duration: 0.18)) {
                                                runningSendMode = m
                                            }
                                            Haptics.selection()
                                        } label: {
                                            HStack(spacing: 4) {
                                                Image(systemName: m.icon)
                                                    .font(.system(size: 10.5, weight: .semibold))
                                                Text(m.label)
                                                    .font(.system(size: 12, weight: selected ? .semibold : .medium))
                                                    .lineLimit(1)
                                            }
                                            .foregroundStyle(selected ? Color.primary : Color.secondary)
                                            .padding(.horizontal, 10)
                                            .frame(height: 26)
                                            .background(
                                                Group {
                                                    if selected {
                                                        Capsule()
                                                            .fill(VeecoPalette.composerThumb)
                                                            .shadow(color: Color.black.opacity(0.08), radius: 2, y: 1)
                                                    }
                                                }
                                            )
                                        }
                                        .buttonStyle(.plain)
                                    }
                                }
                                .padding(2)
                                .background(Color.primary.opacity(0.055), in: Capsule())
                            } else {
                                ComposerEngineModelMenu(
                                    activeAgent: activeAgent,
                                    engines: store.availableEngines.filter { $0 != "chat" && $0 != "local" },
                                    spec: store.agentModelSpec(for: activeAgent),
                                    params: $followupModelParams,
                                    agentFullName: { store.agentDisplayName($0) },
                                    onSelectAgent: { eng in
                                        followupAgent = eng
                                        followupModelParams = store.defaultModelParams(forLine: detail.line, agent: eng)
                                        store.recordPreferredAgent(eng, line: detail.line, modelParams: followupModelParams)
                                    },
                                    maxLabelWidth: 108
                                )

                                ComposerInlineDivider()

                                Menu {
                                    ForEach(FollowupExecMode.allCases) { m in
                                        Button {
                                            followupExecMode = m
                                            Haptics.selection()
                                        } label: {
                                            Label(m.label, systemImage: followupExecMode == m ? "checkmark" : m.icon)
                                        }
                                    }
                                } label: {
                                    ComposerInlineSelector(
                                        icon: followupExecMode.icon,
                                        label: followupExecMode.shortLabel,
                                        highlighted: followupExecMode != .turbo
                                    )
                                }
                            }
                        }
                        .padding(.trailing, 8)
                    }
                    .mask(
                        HStack(spacing: 0) {
                            Color.black
                            LinearGradient(colors: [.black, .clear], startPoint: .leading, endPoint: .trailing)
                                .frame(width: 14)
                        }
                    )

                    if isFollowupFocused {
                        Button {
                            Haptics.light()
                            isFollowupFocused = false
                            KeyboardHelper.dismiss()
                        } label: {
                            Image(systemName: "keyboard.chevron.compact.down")
                                .font(.system(size: 15, weight: .regular))
                                .foregroundStyle(.secondary)
                                .frame(width: 32, height: 34)
                                .contentShape(Circle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("收起键盘")
                        .transition(.scale(scale: 0.85).combined(with: .opacity))
                    }

                    VoiceMicButton(
                        voice: store.voice,
                        targetID: "task-followup",
                        text: $followupText,
                        visualSize: 32,
                        hitSize: 36,
                        fillsWhenIdle: true,
                        foregroundColor: .primary,
                        accessibilityHintText: detail.isRunning ? "轻点听写或长按语音插话/排队" : "轻点听写或长按语音追问",
                        onAutoSend: { _ in
                            Task { await submitFollowup(detail) }
                        },
                        onNotice: { msg, err in store.showToast(msg, isError: err) }
                    )

                    if detail.isRunning && !canSendFollowup {
                        Button {
                            Task { await stopRunningTask(detail) }
                        } label: {
                            ComposerActionCircle(mode: isStopping ? .loading : .stop)
                        }
                        .buttonStyle(.plain)
                        .disabled(isStopping)
                        .accessibilityLabel("停止执行")
                    } else {
                        Button {
                            if store.voice.isRecording && store.voice.activeTargetID == "task-followup" {
                                followupText = store.voice.stop()
                            }
                            Task { await submitFollowup(detail) }
                        } label: {
                            ComposerActionCircle(
                                mode: isSendingFollowup ? .loading : .send(enabled: canSendFollowup)
                            )
                        }
                        .buttonStyle(.plain)
                        .disabled(!canSendFollowup || isSendingFollowup || isUploadingAttachments)
                        .accessibilityLabel("发送")
                    }
                }
                .padding(.horizontal, 10)
                .padding(.bottom, 9)
            }
        }
    }

    // MARK: - Toolbar Menu

    private func taskActionMenu(_ detail: TaskDetail) -> some View {
        Menu {
            if !detail.artifacts.isEmpty {
                Button {
                    isFollowupFocused = false
                    KeyboardHelper.dismiss()
                    showArtifactsSheet = true
                } label: {
                    Label("产物文件 (\(detail.artifacts.count))", systemImage: "folder")
                }
            }

            if !detail.steps.isEmpty {
                Button {
                    isFollowupFocused = false
                    KeyboardHelper.dismiss()
                    showStepsSheet = true
                } label: {
                    Label("执行步骤与过程 (\(detail.steps.count))", systemImage: "clock.arrow.circlepath")
                }
            }

            if !detail.artifacts.isEmpty || !detail.steps.isEmpty {
                Divider()
            }

            if detail.isRunning {
                Button {
                    Task { await stopRunningTask(detail) }
                } label: {
                    Label("停止执行", systemImage: "stop.circle")
                }
            } else if ["paused", "waiting", "blocked"].contains(detail.status) {
                Button {
                    Task { await performTaskAction(detail, action: "resume") }
                } label: {
                    Label("恢复执行", systemImage: "play.circle")
                }
            }

            Button {
                Task {
                    await store.togglePin(kind: "task", id: detail.id, currentlyPinned: detail.pinnedAt > 0)
                    await loadDetail()
                }
            } label: {
                Label(detail.pinnedAt > 0 ? "取消置顶" : "置顶任务", systemImage: detail.pinnedAt > 0 ? "pin.slash" : "pin")
            }

            if let body = detail.delivery?.body, !body.isEmpty {
                Button {
                    UIPasteboard.general.string = body
                    Haptics.light()
                    store.showToast("已复制交付正文")
                } label: {
                    Label("复制交付正文", systemImage: "doc.on.doc")
                }
                ShareLink(item: body, subject: Text(detail.title)) {
                    Label("分享交付内容", systemImage: "square.and.arrow.up")
                }
            }

            Button {
                Task {
                    await store.toggleArchive(kind: "task", id: detail.id, currentlyArchived: detail.archivedAt > 0)
                    await loadDetail()
                }
            } label: {
                Label(detail.archivedAt > 0 ? "恢复显示" : "归档任务", systemImage: detail.archivedAt > 0 ? "arrow.uturn.backward" : "archivebox")
            }

            Divider()

            Button(role: .destructive) {
                showDeleteAlert = true
            } label: {
                Label("删除任务", systemImage: "trash")
            }
        } label: {
            Image(systemName: "ellipsis.circle")
                .font(.body.weight(.medium))
        }
    }

    // MARK: - Data & Mutations

    private func refreshDetailAndStore() async {
        async let d: Void = loadDetail()
        async let s: Void = store.refresh(force: true)
        _ = await (d, s)
    }

    private func loadDetail() async {
        do {
            let condETag = (detail?.id == taskID) ? store.cachedTaskDetailETag(for: taskID) : nil
            let res = try await store.api.fetchTaskDetailResult(id: taskID, etag: condETag)
            if res.notModified {
                errorMessage = ""
                isLoading = false
                return
            }
            guard let loaded = res.detail else {
                isLoading = false
                return
            }
            detail = loaded
            store.cacheTaskDetail(loaded, etag: res.etag)
            errorMessage = ""
            if followupAgent.isEmpty && !loaded.agent.isEmpty {
                followupAgent = loaded.agent
                followupModelParams = loaded.modelParams
            }
            let serverElapsed: Int = {
                if let liveSec = loaded.liveActivity?.elapsedSeconds, liveSec > 0 {
                    return liveSec
                }
                if loaded.isRunning && loaded.runStartedAt > 0 {
                    return max(0, Int(Date().timeIntervalSince1970) - loaded.runStartedAt)
                }
                return 0
            }()
            if serverElapsed > 0 {
                let projected = liveElapsedBase + max(0, Int(Date().timeIntervalSince(liveElapsedAnchor)))
                if serverElapsed > projected + 1 || !loaded.isRunning {
                    liveElapsedBase = serverElapsed
                    liveElapsedAnchor = Date()
                }
            } else if !loaded.isRunning {
                liveElapsedBase = 0
                liveElapsedAnchor = Date()
                liveStreamText = ""
                liveStreamLine = ""
                liveSteps = []
                liveThinkingBuf = ""
                liveThinkingHint = ""
            }
            if let liveSummary = loaded.liveActivity?.summary, !liveSummary.isEmpty, liveStreamLine.isEmpty {
                liveStreamLine = liveSummary
            }
        } catch {
            errorMessage = error.localizedDescription
        }
        isLoading = false
    }

    private func observeLiveUpdatesIfNeeded() async {
        guard detail?.isRunning == true else { return }
        let stream = store.api.streamTask(id: taskID)
        do {
            for try await ev in stream {
                switch ev.event {
                case "snapshot":
                    if let full = ev.data["text"], !full.isEmpty {
                        liveStreamText = full
                    }
                    if let line = ev.data["status_line"], !line.isEmpty {
                        liveStreamLine = line
                    }
                    if let th = ev.data["thinking"], !th.isEmpty {
                        liveThinkingBuf = th
                        liveThinkingHint = Self.extractThinkingHint(from: th)
                    }
                    let snapSteps = Self.parseSnapshotTools(rawJSON: ev.rawJSON)
                    if !snapSteps.isEmpty {
                        liveSteps = snapSteps
                    }
                case "stage_start":
                    liveStreamText = ""
                    liveSteps = []
                    liveThinkingBuf = ""
                    liveThinkingHint = ""
                    if let phase = ev.data["phase"], !phase.isEmpty {
                        liveStreamLine = "阶段：\(phase)"
                    }
                case "text_delta":
                    if let delta = ev.data["delta"], !delta.isEmpty {
                        liveStreamText.append(delta)
                    }
                case "segment_break":
                    if !liveStreamText.isEmpty && !liveStreamText.hasSuffix("\n\n") {
                        liveStreamText.append(liveStreamText.hasSuffix("\n") ? "\n" : "\n\n")
                    }
                case "text_reset":
                    liveStreamText = ""
                case "thinking_delta":
                    if let delta = ev.data["delta"], !delta.isEmpty {
                        liveThinkingBuf.append(delta)
                        if liveThinkingBuf.count > 2400 {
                            liveThinkingBuf = String(liveThinkingBuf.suffix(1600))
                        }
                        let hint = Self.extractThinkingHint(from: liveThinkingBuf)
                        if !hint.isEmpty {
                            liveThinkingHint = hint
                            if !liveSteps.contains(where: { $0.status == .running }) {
                                liveStreamLine = hint
                            }
                        }
                    }
                case "tool_start":
                    let callID = ev.data["call_id"] ?? ""
                    let lbl = Self.cleanLiveToolLabel(ev.data["label"] ?? ev.data["name"] ?? "")
                    liveThinkingBuf = ""
                    liveThinkingHint = ""
                    if !lbl.isEmpty {
                        liveStreamLine = "执行中：\(lbl)"
                        upsertLiveStep(callID: callID, label: lbl, status: .running)
                    }
                case "tool_end":
                    let callID = ev.data["call_id"] ?? ""
                    let lbl = Self.cleanLiveToolLabel(ev.data["label"] ?? ev.data["name"] ?? "")
                    let stepStatus: LiveToolStep.Status = (ev.data["ok"] == "false") ? .error : .ok
                    if !lbl.isEmpty || !callID.isEmpty {
                        upsertLiveStep(callID: callID, label: lbl, status: stepStatus)
                    }
                    if !liveSteps.contains(where: { $0.status == .running }) {
                        liveStreamLine = ""
                    }
                case "status":
                    if let text = ev.data["line"] ?? ev.data["current"] ?? ev.data["summary"] ?? ev.data["detail"], !text.isEmpty {
                        liveStreamLine = text
                    }
                case "done", "error":
                    liveStreamText = ""
                    liveStreamLine = ""
                    liveSteps = []
                    liveThinkingBuf = ""
                    liveThinkingHint = ""
                    await refreshDetailAndStore()
                    return
                default:
                    if let text = ev.data["summary"] ?? ev.data["line"] ?? ev.data["detail"], !text.isEmpty {
                        liveStreamLine = text
                    }
                }
            }
            // Stream ended normally; refresh to catch final state
            await refreshDetailAndStore()
        } catch {
            // Fall back to periodic detail polling
        }
    }

    private func uploadPickedPhotos(_ items: [PhotosPickerItem], line: String) async {
        isUploadingAttachments = true
        defer {
            isUploadingAttachments = false
            uploadingItems = []
        }
        await store.uploadPickedPhotos(
            items,
            line: line,
            filenamePrefix: "task",
            existingCount: pendingAttachments.count,
            onPlaceholdersInit: { placeholders in
                uploadingItems = placeholders
            },
            onPlaceholderPreview: { pid, thumb in
                if let pos = uploadingItems.firstIndex(where: { $0.id == pid }) {
                    uploadingItems[pos].preview = thumb
                }
            },
            onPlaceholderProgress: { pid, label, prog in
                if let pos = uploadingItems.firstIndex(where: { $0.id == pid }) {
                    uploadingItems[pos].statusLabel = label
                    uploadingItems[pos].progress = prog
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

    private func stopRunningTask(_ detail: TaskDetail) async {
        guard !isStopping else { return }
        isStopping = true
        defer { isStopping = false }
        do {
            try await store.api.stopTask(id: detail.id, revision: detail.revision)
            Haptics.light()
            store.showToast("已停止任务执行")
            await refreshDetailAndStore()
        } catch {
            Haptics.error()
            store.showToast(error.localizedDescription, isError: true)
        }
    }

    private func submitFollowup(_ detail: TaskDetail) async {
        let rawTrim = followupText.trimmingCharacters(in: .whitespacesAndNewlines)
        let atts = pendingAttachments
        guard !rawTrim.isEmpty || !atts.isEmpty else { return }

        isFollowupFocused = false
        KeyboardHelper.dismiss()
        isSendingFollowup = true
        defer { isSendingFollowup = false }

        do {
            if detail.isRunning {
                let isExplicitQueue = rawTrim.lowercased().hasPrefix("/queue")
                let useQueue = (runningSendMode == .queue || isExplicitQueue) && atts.isEmpty
                if useQueue {
                    let qText = isExplicitQueue
                        ? rawTrim.dropFirst(6).trimmingCharacters(in: .whitespacesAndNewlines)
                        : rawTrim
                    guard !qText.isEmpty else { return }
                    try await store.api.enqueueMessage(taskId: detail.id, text: qText)
                    store.showToast("已加入排队续接")
                } else {
                    let body = rawTrim.isEmpty ? TextClean.defaultAttachmentPrompt(for: atts, kind: "supplement") : rawTrim
                    let interrupted = try await store.api.supplementTask(
                        id: detail.id,
                        revision: detail.revision,
                        body: body,
                        attachmentIDs: atts.map(\.id),
                        interrupt: true
                    )
                    store.showToast(interrupted ? "已立即插话并带着补充内容重跑" : "已补充材料到当前任务")
                }
            } else {
                let prompt = rawTrim.isEmpty ? TextClean.defaultAttachmentPrompt(for: atts, kind: "followup") : rawTrim
                let chosenAgent = followupAgent.isEmpty ? detail.agent : followupAgent
                try await store.api.followupTask(
                    id: detail.id,
                    prompt: prompt,
                    revision: detail.revision,
                    agent: chosenAgent,
                    execMode: followupExecMode == .sandbox ? "sandbox" : "full",
                    planMode: followupExecMode == .plan,
                    attachmentIDs: atts.map(\.id),
                    modelParams: followupModelParams
                )
                store.showToast(followupExecMode == .plan ? "已进入 Plan 只读调研" : "已发送追问并继续推进")
            }
            followupText = ""
            pendingAttachments = []
            liveElapsedBase = 0
            liveElapsedAnchor = Date()
            liveStreamText = ""
            liveStreamLine = ""
            liveSteps = []
            liveThinkingBuf = ""
            liveThinkingHint = ""
            Haptics.success()
            await refreshDetailAndStore()
        } catch {
            Haptics.error()
            store.showToast(error.localizedDescription, isError: true)
        }
    }

    private func upsertLiveStep(callID: String, label: String, status: LiveToolStep.Status) {
        if !callID.isEmpty, let idx = liveSteps.lastIndex(where: { $0.callID == callID }) {
            liveSteps[idx].status = status
            if !label.isEmpty { liveSteps[idx].label = label }
            return
        }
        if status != .running, let idx = liveSteps.lastIndex(where: { $0.status == .running && (label.isEmpty || $0.label == label) }) {
            liveSteps[idx].status = status
            if !label.isEmpty { liveSteps[idx].label = label }
            return
        }
        let finalLabel = label.isEmpty ? "执行任务步骤" : label
        liveSteps.append(LiveToolStep(callID: callID, label: finalLabel, status: status))
        if liveSteps.count > 40 {
            liveSteps.removeFirst(liveSteps.count - 40)
        }
    }

    private static func cleanLiveToolLabel(_ raw: String) -> String {
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return "" }
        if trimmed.hasPrefix("mcp__"), let last = trimmed.split(separator: "_").last {
            return String(last)
        }
        return String(trimmed.prefix(72))
    }

    private static func parseSnapshotTools(rawJSON: String) -> [LiveToolStep] {
        guard !rawJSON.isEmpty,
              let data = rawJSON.data(using: .utf8),
              let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let tools = obj["tools"] as? [[String: Any]] else {
            return []
        }
        var out: [LiveToolStep] = []
        for item in tools.suffix(40) {
            let cid = (item["call_id"] as? String) ?? ""
            let rawLbl = (item["label"] as? String) ?? (item["name"] as? String) ?? ""
            let lbl = cleanLiveToolLabel(rawLbl)
            guard !lbl.isEmpty else { continue }
            let stStr = (item["status"] as? String) ?? "ok"
            let st: LiveToolStep.Status = stStr == "running" ? .running : (stStr == "error" ? .error : .ok)
            out.append(LiveToolStep(callID: cid, label: lbl, status: st))
        }
        return out
    }

    private static func extractThinkingHint(from raw: String) -> String {
        let lines = raw
            .split(separator: "\n", omittingEmptySubsequences: true)
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
        guard !lines.isEmpty else { return "" }
        for ln in lines.reversed() {
            if ln.hasPrefix("**") && ln.hasSuffix("**") && ln.count > 4 && ln.count <= 96 {
                let clean = ln.trimmingCharacters(in: CharacterSet(charactersIn: "* "))
                if !clean.isEmpty { return String(clean.prefix(40)) }
            }
        }
        for ln in lines.suffix(6).reversed() {
            if ln.hasPrefix("```") || ln.hasPrefix("{") || ln.hasPrefix("[") || ln.hasPrefix("http") { continue }
            let stripped = ln
                .replacingOccurrences(of: "**", with: "")
                .replacingOccurrences(of: "`", with: "")
                .trimmingCharacters(in: CharacterSet(charactersIn: "#-*•> "))
            if stripped.count >= 4 {
                return String(stripped.prefix(40))
            }
        }
        return ""
    }

    private func submitQuestionAnswer(
        detail: TaskDetail,
        answer: String,
        optionIndex: Int?,
        answers: [[String: String]]? = nil,
        dismissed: Bool = false
    ) async {
        do {
            try await store.api.answerQuestion(
                taskId: detail.id,
                answer: answer,
                optionIndex: optionIndex,
                revision: detail.revision,
                answers: answers,
                dismissed: dismissed
            )
            customQuestionAnswer = ""
            multiQuestionSelections = [:]
            Haptics.success()
            store.showToast(dismissed ? "已跳过并按推荐继续执行" : "已回复并恢复任务执行")
            await refreshDetailAndStore()
        } catch {
            Haptics.error()
            store.showToast(error.localizedDescription, isError: true)
        }
    }

    private func submitPlanDecision(detail: TaskDetail, plan: TaskPlan, decision: String) async {
        do {
            try await store.api.confirmPlan(taskId: detail.id, decision: decision, revision: plan.revision, feedback: planFeedback)
            planFeedback = ""
            showPlanRevise = false
            Haptics.success()
            store.showToast(decision == "approve" ? "已批准计划，开始执行" : "已退回修改计划")
            await refreshDetailAndStore()
        } catch {
            Haptics.error()
            store.showToast(error.localizedDescription, isError: true)
        }
    }

    private func performTaskAction(_ detail: TaskDetail, action: String) async {
        do {
            try await store.api.taskAction(id: detail.id, action: action, revision: detail.revision)
            Haptics.light()
            store.showToast(action == "pause" ? "已暂停任务" : "已恢复执行")
            await refreshDetailAndStore()
        } catch {
            store.showToast(error.localizedDescription, isError: true)
        }
    }

    private func deleteTaskOptimistically() {
        let targetID = taskID
        let targetStore = store
        dismiss()
        Task {
            await targetStore.deleteTask(targetID)
        }
    }

    private func statusLabel(_ d: TaskDetail) -> String {
        if d.archivedAt > 0 { return "已归档" }
        if d.isQuestion { return "待回答" }
        if d.isPlanConfirm { return "待批计划" }
        if d.status == "blocked" { return "需接管" }
        if d.isUnackedDelivery { return "新交付" }
        if d.status == "done" { return "已验收" }
        if d.isRunning {
            if d.status == "queued" { return "排队中" }
            if d.status == "publishing" { return "交付中" }
            return "进行中"
        }
        if d.status == "paused" { return "已暂停" }
        return "等待中"
    }

    private func statusTone(_ d: TaskDetail) -> SemanticTone {
        if d.status == "blocked" { return .danger }
        if d.isQuestion { return .warn }
        if d.isPlanConfirm || d.isRunning { return .info }
        if d.isUnackedDelivery { return .ok }
        return .neutral
    }
}

private struct ConditionalNavTitleModifier: ViewModifier {
    let enabled: Bool
    let title: String

    func body(content: Content) -> some View {
        if enabled {
            content.navigationTitle(title)
        } else {
            content
        }
    }
}

private struct LiveToolStep: Identifiable, Equatable {
    enum Status: Equatable {
        case running
        case ok
        case error
    }
    let id: String = UUID().uuidString
    var callID: String
    var label: String
    var status: Status
}

/// Isolated 1-second timer strip so elapsed-time ticks never invalidate the parent ScrollView.
private struct LiveRunningStripView: View {
    let agentName: String
    let summary: String
    let steps: [LiveToolStep]
    let isResponding: Bool
    let baseElapsedSeconds: Int
    let anchorDate: Date

    private var doneCount: Int {
        steps.filter { $0.status != .running }.count
    }

    private var hasRunningStep: Bool {
        steps.contains { $0.status == .running }
    }

    private var phaseLabel: String {
        if hasRunningStep { return "执行中" }
        if isResponding { return "回复中" }
        if !steps.isEmpty { return "执行中" }
        return "思考中"
    }

    private var phaseTint: Color {
        if hasRunningStep { return VeecoPalette.info }
        if isResponding { return VeecoPalette.ok }
        if !steps.isEmpty { return VeecoPalette.info }
        return .secondary
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack(spacing: 7) {
                ProgressView()
                    .controlSize(.small)
                    .tint(phaseTint)
                Text(agentName)
                    .font(.subheadline.weight(.medium))
                Text(phaseLabel)
                    .font(.caption2.weight(.semibold))
                    .foregroundStyle(phaseTint)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(phaseTint.opacity(0.12), in: RoundedRectangle(cornerRadius: 5, style: .continuous))
                Spacer()
                if doneCount > 0 || hasRunningStep {
                    Text(hasRunningStep ? "第 \(doneCount + 1) 步" : "已完成 \(doneCount) 步")
                        .font(.caption2.monospacedDigit())
                        .foregroundStyle(.secondary)
                }
                TimelineView(.periodic(from: .now, by: 1)) { ctx in
                    let sec = max(baseElapsedSeconds, baseElapsedSeconds + Int(ctx.date.timeIntervalSince(anchorDate)))
                    Text("\(sec)s")
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(.secondary)
                }
            }

            if !steps.isEmpty {
                ScrollViewReader { proxy in
                    ScrollView(.vertical, showsIndicators: true) {
                        VStack(alignment: .leading, spacing: 5) {
                            ForEach(steps) { step in
                                HStack(alignment: .center, spacing: 7) {
                                    Group {
                                        switch step.status {
                                        case .running:
                                            Circle()
                                                .fill(Color.primary.opacity(0.72))
                                                .frame(width: 6, height: 6)
                                                .frame(width: 13, height: 13)
                                        case .ok:
                                            Image(systemName: "checkmark")
                                                .font(.system(size: 10.5, weight: .semibold))
                                                .foregroundStyle(VeecoPalette.ok.opacity(0.88))
                                                .frame(width: 13, height: 13)
                                        case .error:
                                            Image(systemName: "exclamationmark.circle")
                                                .font(.system(size: 11, weight: .medium))
                                                .foregroundStyle(VeecoPalette.warn)
                                                .frame(width: 13, height: 13)
                                        }
                                    }
                                    Text(step.label)
                                        .font(.caption)
                                        .fontWeight(step.status == .running ? .medium : .regular)
                                        .foregroundStyle(step.status == .running ? .primary : .secondary)
                                        .lineLimit(1)
                                }
                                .id(step.id)
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .frame(maxHeight: 124)
                    .padding(.leading, 9)
                    .overlay(alignment: .leading) {
                        Rectangle()
                            .fill(VeecoPalette.separator)
                            .frame(width: 1.5)
                            .padding(.vertical, 2)
                    }
                    .onChange(of: steps.count) { _, _ in
                        if let last = steps.last {
                            withAnimation(.easeOut(duration: 0.16)) {
                                proxy.scrollTo(last.id, anchor: .bottom)
                            }
                        }
                    }
                }
            }

            if !summary.isEmpty && !hasRunningStep {
                Text(summary)
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                    .lineLimit(2)
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 10)
        .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .strokeBorder(VeecoPalette.separator, lineWidth: 0.7)
        )
    }
}

// MARK: - Task Artifacts Sheet (On-Demand Drawer)

private struct TaskArtifactsSheet: View {
    let taskTitle: String
    let artifacts: [ArtifactItem]
    @Environment(\.dismiss) private var dismiss
    @State private var previewArtifact: ArtifactItem?
    @State private var imageGallery: ImageGalleryPresentation?

    private var protoItems: [ArtifactItem] {
        artifacts.filter(\.isHTML)
    }

    private var imageItems: [ArtifactItem] {
        artifacts.filter(\.isImage)
    }

    private var otherItems: [ArtifactItem] {
        artifacts.filter { !$0.isImage && !$0.isHTML }
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 18) {
                    if !protoItems.isEmpty {
                        VStack(alignment: .leading, spacing: 8) {
                            Text("可交互原型 (\(protoItems.count))")
                                .font(.footnote.weight(.semibold))
                                .foregroundStyle(.secondary)
                            VStack(spacing: 0) {
                                ForEach(Array(protoItems.enumerated()), id: \.element.id) { idx, art in
                                    artifactDocRow(art)
                                    if idx < protoItems.count - 1 {
                                        Divider().padding(.leading, 48)
                                    }
                                }
                            }
                            .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                            .overlay(
                                RoundedRectangle(cornerRadius: 14, style: .continuous)
                                    .strokeBorder(VeecoPalette.separator, lineWidth: 0.7)
                            )
                        }
                    }

                    if !imageItems.isEmpty {
                        VStack(alignment: .leading, spacing: 8) {
                            Text("图片产物 (\(imageItems.count))")
                                .font(.footnote.weight(.semibold))
                                .foregroundStyle(.secondary)
                            let cols = Array(repeating: GridItem(.flexible(), spacing: 10), count: 3)
                            LazyVGrid(columns: cols, spacing: 10) {
                                ForEach(imageItems) { art in
                                    Button {
                                        Haptics.light()
                                        let gallery = imageItems.map {
                                            GalleryImageItem(
                                                id: $0.id,
                                                title: $0.name,
                                                path: $0.rawUrl,
                                                subtitle: $0.formattedSize
                                            )
                                        }
                                        imageGallery = ImageGalleryPresentation(items: gallery, initialID: art.id)
                                    } label: {
                                        VStack(alignment: .leading, spacing: 5) {
                                            AuthenticatedRemoteImage(path: art.rawUrl, contentMode: .fill)
                                                .frame(height: 92)
                                                .frame(maxWidth: .infinity)
                                                .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                                            Text(art.name)
                                                .font(.caption2.weight(.medium))
                                                .foregroundStyle(.primary)
                                                .lineLimit(1)
                                        }
                                        .padding(6)
                                        .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                                        .overlay(
                                            RoundedRectangle(cornerRadius: 12, style: .continuous)
                                                .strokeBorder(VeecoPalette.separator, lineWidth: 0.7)
                                        )
                                    }
                                    .buttonStyle(.plain)
                                }
                            }
                        }
                    }

                    if !otherItems.isEmpty {
                        VStack(alignment: .leading, spacing: 8) {
                            Text("文档与数据 (\(otherItems.count))")
                                .font(.footnote.weight(.semibold))
                                .foregroundStyle(.secondary)
                            VStack(spacing: 0) {
                                ForEach(Array(otherItems.enumerated()), id: \.element.id) { idx, art in
                                    artifactDocRow(art)
                                    if idx < otherItems.count - 1 {
                                        Divider().padding(.leading, 48)
                                    }
                                }
                            }
                            .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                            .overlay(
                                RoundedRectangle(cornerRadius: 14, style: .continuous)
                                    .strokeBorder(VeecoPalette.separator, lineWidth: 0.7)
                            )
                        }
                    }
                }
                .padding(16)
            }
            .background(VeecoPalette.canvas)
            .navigationTitle("产物文件 (\(artifacts.count))")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("关闭") { dismiss() }
                }
            }
            .sheet(item: $previewArtifact) { art in
                ArtifactPreviewSheet(artifact: art)
            }
            .fullScreenCover(item: $imageGallery) { presentation in
                ImageGalleryLightbox(items: presentation.items, initialID: presentation.initialID)
            }
        }
    }

    private func artifactDocRow(_ art: ArtifactItem) -> some View {
        Button {
            Haptics.light()
            previewArtifact = art
        } label: {
            HStack(spacing: 12) {
                Image(systemName: art.isHTML ? "safari" : "doc.text")
                    .font(.body.weight(.medium))
                    .foregroundStyle(.secondary)
                    .frame(width: 24)
                VStack(alignment: .leading, spacing: 2) {
                    Text(art.name)
                        .font(.subheadline.weight(.medium))
                        .foregroundStyle(.primary)
                        .lineLimit(1)
                    Text("\(art.formattedSize) · \(art.isHTML ? "可交互原型" : art.kind)")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Spacer()
                Image(systemName: "chevron.right")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.tertiary)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 11)
        }
        .buttonStyle(.plain)
    }
}

// MARK: - Task Steps Sheet (On-Demand Trace Viewer)

private struct TaskStepsSheet: View {
    let steps: [TaskStep]
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            List {
                ForEach(steps) { step in
                    VStack(alignment: .leading, spacing: 6) {
                        HStack {
                            Text(step.phase.isEmpty ? "阶段 \(step.stage + 1)" : step.phase)
                                .font(.subheadline.weight(.semibold))
                            Text("· \(TextClean.agentDisplayName(step.agent))")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                            Spacer()
                            if !step.verdict.isEmpty {
                                StatusPill(text: step.verdict, tone: step.verdict == "pass" ? .ok : .neutral)
                            }
                        }
                        if !step.output.isEmpty {
                            Text(TextClean.markdownPreview(step.output, maxLength: 360))
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                                .textSelection(.enabled)
                        }
                    }
                    .padding(.vertical, 4)
                }
            }
            .listStyle(.insetGrouped)
            .navigationTitle("执行步骤与过程 (\(steps.count))")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("关闭") { dismiss() }
                }
            }
        }
    }
}

// MARK: - Read-Only Code Change & Working Tree Diff Review Sheet

private struct CodeChangeReviewSheet: View {
    let mode: TaskDetailView.DiffReviewSheetMode
    @Environment(WorkbenchStore.self) private var store
    @Environment(\.dismiss) private var dismiss

    @State private var review: CodeChangeReview?
    @State private var selectedRound: String = ""
    @State private var isLoading = true
    @State private var errorMsg = ""

    private var sheetTitle: String {
        switch mode {
        case .task: return "代码改动 Review"
        case .workspace(_, let branch): return branch.isEmpty ? "工作区未提交改动" : "分支 \(branch) 改动"
        }
    }

    var body: some View {
        NavigationStack {
            Group {
                if isLoading && review == nil {
                    ProgressView("加载代码改动…")
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                        .background(VeecoPalette.canvas)
                } else if let review {
                    ScrollView {
                        VStack(alignment: .leading, spacing: 14) {
                            HStack(spacing: 8) {
                                if !review.branch.isEmpty {
                                    Label(review.branch, systemImage: "arrow.triangle.branch")
                                        .font(.caption.weight(.medium))
                                        .foregroundStyle(.secondary)
                                }
                                Text("\(review.filesCount) 文件")
                                    .font(.caption.monospacedDigit())
                                    .foregroundStyle(.secondary)
                                if review.added > 0 {
                                    Text("+\(review.added)")
                                        .font(.caption.weight(.semibold).monospacedDigit())
                                        .foregroundStyle(VeecoPalette.ok)
                                }
                                if review.removed > 0 {
                                    Text("-\(review.removed)")
                                        .font(.caption.weight(.semibold).monospacedDigit())
                                        .foregroundStyle(VeecoPalette.danger)
                                }
                                Spacer()
                            }

                            if review.rounds.count > 1 {
                                ScrollView(.horizontal, showsIndicators: false) {
                                    HStack(spacing: 6) {
                                        roundChip(label: "全部轮次", value: "all")
                                        ForEach(review.rounds) { rnd in
                                            roundChip(label: "第 \(rnd.round) 轮 (\(rnd.filesCount))", value: "\(rnd.round)")
                                        }
                                    }
                                }
                            }

                            if review.files.isEmpty {
                                ContentUnavailableView("当前无代码文件变更", systemImage: "checkmark.circle")
                                    .padding(.top, 24)
                            } else {
                                ForEach(review.files) { file in
                                    fileDiffCard(file)
                                }
                            }
                        }
                        .padding(16)
                    }
                    .background(VeecoPalette.canvas)
                } else {
                    ContentUnavailableView {
                        Label("暂无代码改动记录", systemImage: "doc.text.magnifyingglass")
                    } description: {
                        Text(errorMsg.isEmpty ? "未检索到可用变更" : errorMsg)
                    }
                }
            }
            .navigationTitle(sheetTitle)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("关闭") { dismiss() }
                }
            }
            .task {
                if case .task(_, let initialRound) = mode, let r = initialRound {
                    selectedRound = "\(r)"
                }
                await loadReview()
            }
        }
    }

    private func roundChip(label: String, value: String) -> some View {
        let active = selectedRound == value || (selectedRound.isEmpty && value == "all")
        return Button {
            Haptics.selection()
            selectedRound = value
            Task { await loadReview() }
        } label: {
            Text(label)
                .font(.caption.weight(active ? .semibold : .medium))
                .foregroundStyle(active ? Color(.systemBackground) : .primary)
                .padding(.horizontal, 10)
                .frame(height: 28)
                .background(active ? Color.primary : Color.primary.opacity(0.06), in: Capsule())
        }
        .buttonStyle(.plain)
    }

    private func fileDiffCard(_ file: CodeChangeFile) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 6) {
                Text(file.status)
                    .font(.caption2.weight(.bold).monospaced())
                    .foregroundStyle(file.status == "D" ? VeecoPalette.danger : (file.status == "A" ? VeecoPalette.ok : VeecoPalette.info))
                    .frame(width: 18)
                Text(file.path)
                    .font(.caption.weight(.semibold).monospaced())
                    .foregroundStyle(.primary)
                    .lineLimit(2)
                Spacer()
                if file.added > 0 {
                    Text("+\(file.added)")
                        .font(.caption2.monospacedDigit())
                        .foregroundStyle(VeecoPalette.ok)
                }
                if file.removed > 0 {
                    Text("-\(file.removed)")
                        .font(.caption2.monospacedDigit())
                        .foregroundStyle(VeecoPalette.danger)
                }
            }

            if file.binary {
                Text("二进制文件（略过文本预览）")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            } else if !file.hunks.isEmpty {
                ScrollView(.horizontal, showsIndicators: true) {
                    VStack(alignment: .leading, spacing: 0) {
                        ForEach(Array(file.hunks.enumerated()), id: \.offset) { _, hunk in
                            Text(hunk.header)
                                .font(.caption2.monospaced())
                                .foregroundStyle(VeecoPalette.info)
                                .padding(.vertical, 3)
                            ForEach(Array(hunk.lines.prefix(200).enumerated()), id: \.offset) { _, line in
                                let prefix = line.type == "add" ? "+" : (line.type == "del" ? "-" : " ")
                                let lineBg: Color = line.type == "add"
                                    ? VeecoPalette.ok.opacity(0.11)
                                    : (line.type == "del" ? VeecoPalette.danger.opacity(0.11) : .clear)
                                Text("\(prefix)\(line.text)")
                                    .font(.system(size: 11.5, design: .monospaced))
                                    .foregroundStyle(line.type == "del" ? VeecoPalette.danger : (line.type == "add" ? VeecoPalette.ok : .primary))
                                    .frame(maxWidth: .infinity, alignment: .leading)
                                    .padding(.horizontal, 6)
                                    .padding(.vertical, 1)
                                    .background(lineBg)
                            }
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .padding(8)
                .background(VeecoPalette.cmdStripBg, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
            }
        }
        .padding(12)
        .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .strokeBorder(VeecoPalette.separator, lineWidth: 0.7)
        )
    }

    private func loadReview() async {
        isLoading = true
        defer { isLoading = false }
        do {
            switch mode {
            case .task(let tid, _):
                review = try await store.api.fetchTaskChangeReview(taskId: tid, round: selectedRound)
            case .workspace(let line, _):
                review = try await store.api.fetchLineWorkingTreeDiff(line: line)
            }
            errorMsg = ""
        } catch {
            errorMsg = error.localizedDescription
        }
    }
}
