import SwiftUI

enum InboxDestination: Hashable {
    case task(String)
    case candidate(CandidateItem)
}

struct InboxView: View {
    @Environment(WorkbenchStore.self) private var store
    @State private var segment: TasksSegment = .pending
    @State private var deliveryFilter: DeliveredSubfilter = .all
    @State private var searchText: String = ""
    @State private var showCompose = false
    @State private var showArtifacts = false
    @State private var showArchived = false
    @State private var busyGateIDs: Set<String> = []
    @State private var busyCandidateIDs: Set<String> = []
    @State private var busyAckIDs: Set<String> = []

    enum TasksSegment: String, CaseIterable, Identifiable {
        case pending = "待处理"
        case active = "进行中"
        case delivered = "已交付"
        case all = "全部"
        var id: String { rawValue }
    }

    enum DeliveredSubfilter: String, CaseIterable, Identifiable {
        case all = "全部交付"
        case unacked = "待验收"
        case artifacts = "含产物"
        var id: String { rawValue }
    }

    // MARK: - Filtered Collections

    private var activeCandidates: [CandidateItem] {
        store.scopedCandidates
            .filter { $0.archivedAt == 0 && matchesSearch($0.title, $0.body) }
            .sorted { $0.created > $1.created }
    }

    private var pendingGates: [WorkflowGateItem] {
        store.scopedWorkflowGates
            .filter { matchesSearch($0.workflowName, $0.gatePrompt) }
            .sorted { $0.startedAt > $1.startedAt }
    }

    private var decisionTasks: [TaskSummary] {
        store.scopedTasks
            .filter { $0.needsDecision && matchesSearch($0.title, $0.bodyExcerpt) }
            .sorted { $0.sortTimestamp > $1.sortTimestamp }
    }

    private var doneTasks: [TaskSummary] {
        store.scopedTasks
            .filter { !$0.isArchived && $0.status == "done" && matchesSearch($0.title, $0.deliveryExcerpt, $0.bodyExcerpt) }
            .sorted { $0.sortTimestamp > $1.sortTimestamp }
    }

    private var unackedDeliveries: [TaskSummary] {
        doneTasks.filter { $0.ackedAt == 0 }
    }

    private var artifactDeliveries: [TaskSummary] {
        doneTasks.filter { $0.artifactsCount > 0 }
    }

    private var filteredDeliveredTasks: [TaskSummary] {
        switch deliveryFilter {
        case .all: return doneTasks
        case .unacked: return unackedDeliveries
        case .artifacts: return artifactDeliveries
        }
    }

    private var runningTasks: [TaskSummary] {
        store.scopedTasks
            .filter { !$0.isArchived && $0.isRunning && matchesSearch($0.title, $0.liveSummary) }
            .sorted { $0.sortTimestamp > $1.sortTimestamp }
    }

    /// Deduplicated activity list: excludes items already shown in Action Deck when in `.all` mode.
    private var recentTasks: [TaskSummary] {
        let decisionIDs = Set(decisionTasks.map(\.id))
        return store.scopedTasks
            .filter { !$0.isArchived && matchesSearch($0.title, $0.deliveryExcerpt, $0.bodyExcerpt) }
            .filter { segment == .all ? !decisionIDs.contains($0.id) : true }
            .sorted { lhs, rhs in
                if lhs.isPinned != rhs.isPinned { return lhs.isPinned }
                return lhs.sortTimestamp > rhs.sortTimestamp
            }
    }

    private var archivedTasksCount: Int {
        store.scopedTasks.filter { $0.isArchived }.count
    }

    private func matchesSearch(_ fields: String...) -> Bool {
        let q = searchText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !q.isEmpty else { return true }
        return fields.contains { $0.localizedCaseInsensitiveContains(q) }
    }

    private var hasAnyDecision: Bool {
        !pendingGates.isEmpty || !decisionTasks.isEmpty || !activeCandidates.isEmpty
    }

    private var hasAnyPendingAction: Bool {
        hasAnyDecision || !unackedDeliveries.isEmpty
    }

    // MARK: - Body

    var body: some View {
        NavigationStack {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 16) {
                    VeecoSearchBar(text: $searchText, prompt: "搜索任务、审批或交付")
                        .padding(.horizontal, 16)
                        .padding(.top, 4)

                    segmentControl
                        .padding(.horizontal, 16)

                    switch segment {
                    case .pending:
                        pendingContent
                    case .active:
                        runningContent
                    case .delivered:
                        deliveredContent
                    case .all:
                        allContent
                    }
                }
                .padding(.bottom, 28)
            }
            .scrollDismissesKeyboard(.interactively)
            .background(VeecoPalette.canvas)
            .navigationTitle("任务")
            .navigationBarTitleDisplayMode(.large)
            .veecoRefreshable {
                await store.pullToRefresh()
            }
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    lineFilterMenu
                }
                ToolbarItemGroup(placement: .topBarTrailing) {
                    Button {
                        Haptics.light()
                        showCompose = true
                    } label: {
                        Image(systemName: "square.and.pencil")
                            .font(.body.weight(.medium))
                    }
                    .accessibilityLabel("新建任务")

                    overflowMenu
                }
            }
            .navigationDestination(for: InboxDestination.self) { dest in
                switch dest {
                case .task(let id):
                    TaskDetailView(taskID: id)
                case .candidate(let cand):
                    CandidateDetailView(candidate: cand)
                }
            }
            .sheet(isPresented: $showCompose) {
                ComposeTaskSheet()
            }
            .sheet(isPresented: $showArtifacts) {
                NavigationStack {
                    ArtifactsBrowserView()
                        .toolbar {
                            ToolbarItem(placement: .cancellationAction) {
                                Button("关闭") { showArtifacts = false }
                            }
                        }
                }
            }
            .sheet(isPresented: $showArchived) {
                ArchivedTasksSheet()
            }
            .task {
                #if targetEnvironment(simulator)
                let args = ProcessInfo.processInfo.arguments
                if let idx = args.firstIndex(of: "--veeco-sim-tasks-segment"), idx + 1 < args.count {
                    switch args[idx + 1] {
                    case "pending": segment = .pending
                    case "active": segment = .active
                    case "delivered": segment = .delivered
                    case "all": segment = .all
                    default: break
                    }
                }
                #endif
            }
        }
    }

    // MARK: - Top Controls

    private var lineFilterMenu: some View {
        Menu {
            Button {
                store.selectedLineID = ""
                Haptics.selection()
            } label: {
                Label("全部项目", systemImage: store.selectedLineID.isEmpty ? "checkmark" : "square.grid.2x2")
            }

            if !store.state.lines.isEmpty {
                Divider()
                ForEach(store.state.lines) { org in
                    Button {
                        store.selectedLineID = org.id
                        Haptics.selection()
                    } label: {
                        Label(org.name, systemImage: store.selectedLineID == org.id ? "checkmark" : "folder")
                    }
                }
            }
        } label: {
            HStack(spacing: 5) {
                Circle()
                    .fill(store.connection.activeChannel.isOnline ? VeecoPalette.ok : VeecoPalette.warn)
                    .frame(width: 7, height: 7)
                Text(store.lineName(for: store.selectedLineID))
                    .font(.subheadline.weight(.medium))
                    .lineLimit(1)
                Image(systemName: "chevron.down")
                    .font(.caption2.weight(.semibold))
                    .foregroundStyle(.secondary)
            }
            .foregroundStyle(.primary)
            .padding(.horizontal, 10)
            .padding(.vertical, 5)
            .background(Color.primary.opacity(0.06), in: Capsule())
        }
    }

    private var overflowMenu: some View {
        Menu {
            Button {
                Haptics.light()
                showArtifacts = true
            } label: {
                Label("产物文件库", systemImage: "folder")
            }

            Button {
                Haptics.light()
                showArchived = true
            } label: {
                Label(
                    archivedTasksCount > 0 ? "已归档任务 (\(archivedTasksCount))" : "已归档任务",
                    systemImage: "archivebox"
                )
            }
        } label: {
            Image(systemName: "ellipsis.circle")
                .font(.body.weight(.medium))
        }
        .accessibilityLabel("更多操作")
    }

    private var segmentControl: some View {
        Picker("视图筛选", selection: $segment) {
            ForEach(TasksSegment.allCases) { item in
                Text(segmentLabel(item)).tag(item)
            }
        }
        .pickerStyle(.segmented)
        .onChange(of: segment) { _, _ in
            Haptics.selection()
        }
    }

    private func segmentLabel(_ item: TasksSegment) -> String {
        switch item {
        case .pending:
            let n = store.actionableTasksCount
            return n > 0 ? "待处理 \(n)" : "待处理"
        case .active:
            let n = store.runningTasksCount
            return n > 0 ? "进行中 \(n)" : "进行中"
        case .delivered:
            return "已交付"
        case .all:
            return "全部"
        }
    }

    // MARK: - 1. Pending (待处理: 待拍板 + 待验收交付 + 正在推进)

    @ViewBuilder
    private var pendingContent: some View {
        if hasAnyDecision {
            decisionDeckSection
        }

        if !unackedDeliveries.isEmpty {
            unackedDeliveriesSection
        }

        if !hasAnyPendingAction {
            ContentUnavailableView {
                Label("暂无待处理事项", systemImage: "checkmark.circle")
            } description: {
                Text("需要人工拍板的任务、审批门禁与待验收交付都会汇总在这里。")
            } actions: {
                PrimaryCapsuleButton(title: "新建任务", systemImage: "plus") {
                    showCompose = true
                }
            }
            .padding(.top, runningTasks.isEmpty ? 48 : 20)
        }

        if !runningTasks.isEmpty {
            activitySection(title: "正在推进 (\(runningTasks.count))", tasks: runningTasks, isRunningGroup: true)
        }
    }

    private var decisionDeckSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            sectionHeader(
                title: "待你拍板",
                count: pendingGates.count + decisionTasks.count + activeCandidates.count,
                dotColor: VeecoPalette.warn
            )

            ForEach(pendingGates) { gate in
                workflowGateCard(gate)
            }

            ForEach(decisionTasks) { task in
                decisionTaskCard(task)
            }

            ForEach(activeCandidates) { cand in
                candidateCard(cand)
            }
        }
        .padding(.horizontal, 16)
    }

    private var unackedDeliveriesSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            sectionHeader(
                title: "待验收交付",
                count: unackedDeliveries.count,
                dotColor: VeecoPalette.ok
            )

            ForEach(unackedDeliveries) { task in
                DeliveryTaskCardView(
                    task: task,
                    isBusyAck: busyAckIDs.contains(task.id)
                ) {
                    ackDelivery(task)
                }
            }
        }
        .padding(.horizontal, 16)
    }

    // MARK: - 2. Running (进行中)

    @ViewBuilder
    private var runningContent: some View {
        if runningTasks.isEmpty {
            ContentUnavailableView {
                Label("当前无执行中任务", systemImage: "bolt.horizontal.circle")
            } description: {
                Text("确认待办或新建任务后，Mac 上的执行进度会实时同步在这里。")
            }
            .padding(.top, 48)
        } else {
            activitySection(title: "进行中", tasks: runningTasks, isRunningGroup: true)
        }
    }

    // MARK: - 3. Delivered (已交付)

    @ViewBuilder
    private var deliveredContent: some View {
        VStack(alignment: .leading, spacing: 12) {
            if !doneTasks.isEmpty {
                deliveredFilterPills
            }

            if filteredDeliveredTasks.isEmpty {
                ContentUnavailableView {
                    Label(
                        deliveryFilter == .unacked
                            ? "所有交付均已验收"
                            : (deliveryFilter == .artifacts ? "暂无含产物的交付" : "还没有已交付成果"),
                        systemImage: "doc.text.magnifyingglass"
                    )
                } description: {
                    Text("桌面端完成任务后，报告正文与产物文件会自动汇总在这里。")
                } actions: {
                    SecondaryCapsuleButton(title: "浏览产物库", systemImage: "folder") {
                        showArtifacts = true
                    }
                }
                .padding(.top, 36)
            } else {
                ForEach(filteredDeliveredTasks) { task in
                    DeliveryTaskCardView(
                        task: task,
                        isBusyAck: busyAckIDs.contains(task.id)
                    ) {
                        ackDelivery(task)
                    }
                }
            }
        }
        .padding(.horizontal, 16)
    }

    private var deliveredFilterPills: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                deliveryFilterChip(.all, label: "全部 \(doneTasks.count)")
                deliveryFilterChip(.unacked, label: unackedDeliveries.isEmpty ? "待验收" : "待验收 \(unackedDeliveries.count)")
                deliveryFilterChip(.artifacts, label: "仅看含产物 \(artifactDeliveries.count)")
            }
            .padding(.vertical, 1)
        }
    }

    private func deliveryFilterChip(_ target: DeliveredSubfilter, label: String) -> some View {
        let isSelected = deliveryFilter == target
        return Button {
            Haptics.selection()
            deliveryFilter = target
        } label: {
            Text(label)
                .font(.footnote.weight(isSelected ? .semibold : .medium))
                .foregroundStyle(isSelected ? Color(.systemBackground) : .primary)
                .padding(.horizontal, 12)
                .frame(height: 30)
                .background(
                    isSelected ? Color.primary : Color.primary.opacity(0.06),
                    in: Capsule()
                )
        }
        .buttonStyle(.plain)
    }

    // MARK: - 4. All (全部)

    @ViewBuilder
    private var allContent: some View {
        if hasAnyDecision {
            decisionDeckSection
        }
        activitySection(title: "近期任务", tasks: recentTasks)
    }

    // MARK: - Decision Cards

    private func workflowGateCard(_ gate: WorkflowGateItem) -> some View {
        VeecoCard(borderColor: VeecoPalette.warn.opacity(0.35)) {
            VStack(alignment: .leading, spacing: 10) {
                HStack(alignment: .center) {
                    StatusPill(text: "流程门禁", tone: .warn, showDot: true)
                    Spacer()
                    Text(store.lineName(for: gate.line))
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }

                VStack(alignment: .leading, spacing: 4) {
                    Text(gate.workflowName)
                        .font(.headline)
                        .foregroundStyle(.primary)
                    Text(gate.gatePrompt)
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                        .lineLimit(3)
                }

                HStack(spacing: 10) {
                    Spacer()
                    SecondaryCapsuleButton(title: "驳回") {
                        Task {
                            busyGateIDs.insert(gate.id)
                            await store.rejectWorkflowGate(gate)
                            busyGateIDs.remove(gate.id)
                        }
                    }
                    PrimaryCapsuleButton(
                        title: "放行继续",
                        systemImage: "checkmark",
                        isBusy: busyGateIDs.contains(gate.id)
                    ) {
                        Task {
                            busyGateIDs.insert(gate.id)
                            await store.approveWorkflowGate(gate)
                            busyGateIDs.remove(gate.id)
                        }
                    }
                }
                .padding(.top, 2)
            }
        }
    }

    private func decisionTaskCard(_ task: TaskSummary) -> some View {
        let tagText = task.isBlocked ? "需人工接管" : (task.isQuestion ? "子代理提问" : "待批计划")
        let ctaText = task.isBlocked ? "去处理" : (task.isQuestion ? "立即回复" : "审阅计划")
        let ctaIcon = task.isBlocked ? "wrench.and.screwdriver" : (task.isQuestion ? "bubble.left" : "list.clipboard")
        let subText: String = {
            if let q = task.pendingQuestion?.prompt, !q.isEmpty { return q }
            if let p = task.plan?.summary, !p.isEmpty { return p }
            if !task.reason.isEmpty && task.reason != "agent_question" && task.reason != "plan_confirm" {
                return task.reason
            }
            return task.isPlanConfirm ? "只读调研已完成，请审阅执行计划后放行。" : "任务等待你的确认或回复。"
        }()

        return NavigationLink(value: InboxDestination.task(task.id)) {
            VeecoCard(borderColor: task.statusTone.color.opacity(0.32)) {
                VStack(alignment: .leading, spacing: 10) {
                    HStack {
                        StatusPill(text: tagText, tone: task.statusTone, showDot: true)
                        Spacer()
                        Text(store.lineName(for: task.line))
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }

                    VStack(alignment: .leading, spacing: 4) {
                        Text(task.title)
                            .font(.headline)
                            .foregroundStyle(.primary)
                            .multilineTextAlignment(.leading)
                        Text(subText)
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                            .lineLimit(2)
                            .multilineTextAlignment(.leading)
                    }

                    HStack {
                        Text(TextClean.relativeTime(from: task.sortTimestamp))
                            .font(.caption)
                            .foregroundStyle(.tertiary)
                        Spacer()
                        HStack(spacing: 5) {
                            Image(systemName: ctaIcon)
                                .font(.caption.weight(.semibold))
                            Text(ctaText)
                                .font(.subheadline.weight(.semibold))
                        }
                        .foregroundStyle(Color(.systemBackground))
                        .padding(.horizontal, 14)
                        .frame(height: 34)
                        .background(Color.primary, in: Capsule())
                    }
                    .padding(.top, 2)
                }
            }
        }
        .buttonStyle(.plain)
    }

    private func candidateCard(_ cand: CandidateItem) -> some View {
        VeecoCard(borderColor: VeecoPalette.info.opacity(0.28)) {
            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    StatusPill(text: "待确认任务", tone: .info, showDot: true)
                    Spacer()
                    Text(store.lineName(for: cand.line))
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }

                NavigationLink(value: InboxDestination.candidate(cand)) {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(cand.title)
                            .font(.headline)
                            .foregroundStyle(.primary)
                            .multilineTextAlignment(.leading)
                        if !cand.body.isEmpty {
                            Text(TextClean.markdownPreview(cand.body, maxLength: 90))
                                .font(.subheadline)
                                .foregroundStyle(.secondary)
                                .lineLimit(2)
                                .multilineTextAlignment(.leading)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .buttonStyle(.plain)

                HStack(spacing: 10) {
                    Text(TextClean.agentDisplayName(cand.agent))
                        .font(.caption)
                        .foregroundStyle(.tertiary)
                    Spacer()
                    NavigationLink(value: InboxDestination.candidate(cand)) {
                        Text("详情")
                            .font(.subheadline.weight(.medium))
                            .foregroundStyle(.primary)
                            .padding(.horizontal, 13)
                            .frame(height: 36)
                            .background(Color.primary.opacity(0.07), in: Capsule())
                    }
                    .buttonStyle(.plain)

                    PrimaryCapsuleButton(
                        title: "确认执行",
                        systemImage: "play.fill",
                        isBusy: busyCandidateIDs.contains(cand.id)
                    ) {
                        Task {
                            busyCandidateIDs.insert(cand.id)
                            await store.confirmCandidate(cand)
                            busyCandidateIDs.remove(cand.id)
                        }
                    }
                }
                .padding(.top, 2)
            }
        }
    }

    // MARK: - Grouped Activity List

    private func activitySection(title: String, tasks: [TaskSummary], isRunningGroup: Bool = false) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            if !tasks.isEmpty {
                sectionHeader(
                    title: title,
                    count: nil,
                    dotColor: isRunningGroup ? VeecoPalette.info : nil,
                    isLiveDot: isRunningGroup
                )
                VStack(spacing: 0) {
                    ForEach(Array(tasks.enumerated()), id: \.element.id) { idx, task in
                        NavigationLink(value: InboxDestination.task(task.id)) {
                            taskListRow(task)
                        }
                        .buttonStyle(.plain)
                        .contextMenu {
                            if task.isUnackedDelivery {
                                Button {
                                    ackDelivery(task)
                                } label: {
                                    Label("验收通过", systemImage: "checkmark.circle")
                                }
                            }
                            Button {
                                Task { await store.togglePin(kind: "task", id: task.id, currentlyPinned: task.isPinned) }
                            } label: {
                                Label(task.isPinned ? "取消置顶" : "置顶", systemImage: task.isPinned ? "pin.slash" : "pin")
                            }
                            Button {
                                Task { await store.toggleArchive(kind: "task", id: task.id, currentlyArchived: task.isArchived) }
                            } label: {
                                Label(task.isArchived ? "恢复显示" : "归档", systemImage: task.isArchived ? "arrow.uturn.backward" : "archivebox")
                            }
                        }

                        if idx < tasks.count - 1 {
                            Divider()
                                .padding(.leading, 46)
                        }
                    }
                }
                .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: 16, style: .continuous)
                        .strokeBorder(VeecoPalette.separator, lineWidth: 0.75)
                )
            } else if segment == .all && !hasAnyDecision {
                ContentUnavailableView {
                    Label("工作台暂无记录", systemImage: "tray")
                } description: {
                    Text("点击右上角新建任务，或在「对话」中让 Veeco 协助起草。")
                }
                .padding(.top, 48)
            }
        }
        .padding(.horizontal, 16)
    }

    private func taskListRow(_ task: TaskSummary) -> some View {
        HStack(spacing: 12) {
            TaskStatusIconView(task: task, style: .plain(size: 24, iconSize: 17))

            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 5) {
                    if task.isPinned {
                        Image(systemName: "pin.fill")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }
                    Text(task.title)
                        .font(.subheadline.weight(.medium))
                        .foregroundStyle(.primary)
                        .lineLimit(1)
                }

                HStack(spacing: 6) {
                    Text(store.lineName(for: task.line))
                    if !task.liveSummary.isEmpty && task.isRunning {
                        Text("·")
                        Text(task.liveSummary)
                            .lineLimit(1)
                    } else if task.sortTimestamp > 0 {
                        Text("·")
                        Text(TextClean.relativeTime(from: task.sortTimestamp))
                    }
                }
                .font(.caption)
                .foregroundStyle(.secondary)
            }

            Spacer(minLength: 8)

            StatusPill(text: task.statusDisplayText, tone: task.statusTone, isLive: task.isRunning)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 12)
        .contentShape(Rectangle())
    }

    private func sectionHeader(title: String, count: Int?, dotColor: Color?, isLiveDot: Bool = false) -> some View {
        HStack(spacing: 6) {
            if let dotColor {
                if isLiveDot {
                    LivePulseDot(color: dotColor, size: 7)
                } else {
                    Circle()
                        .fill(dotColor)
                        .frame(width: 7, height: 7)
                }
            }
            Text(count.map { "\(title) (\($0))" } ?? title)
                .font(.footnote.weight(.semibold))
                .foregroundStyle(.secondary)
            Spacer()
        }
        .padding(.horizontal, 2)
    }

    private func ackDelivery(_ task: TaskSummary) {
        Task {
            busyAckIDs.insert(task.id)
            await store.ackTask(task)
            busyAckIDs.remove(task.id)
        }
    }
}
