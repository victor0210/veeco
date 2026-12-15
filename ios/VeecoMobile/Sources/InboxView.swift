import SwiftUI

enum InboxDestination: Hashable {
    case task(String)
    case candidate(CandidateItem)
}

struct InboxView: View {
    @Environment(WorkbenchStore.self) private var store
    @State private var openTaskID: String?
    @State private var deleteTarget: TaskSummary?
    @State private var segment: TasksSegment = .all
    @State private var showSearch = false
    @State private var deliveryFilter: DeliveredSubfilter = .all
    @State private var searchText: String = ""
    @State private var showCompose = false
    @State private var showArtifacts = false
    @State private var showArchived = false
    @State private var busyGateIDs: Set<String> = []
    @State private var busyCandidateIDs: Set<String> = []
    @State private var busyAckIDs: Set<String> = []
    @State private var visibleDeliveredLimit: Int = 30

    enum TasksSegment: String, CaseIterable, Identifiable {
        case all = "全部"
        case delivered = "已完成"
        case pending = "待确认"
        case active = "进行中"
        case goals = "专项"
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
            .filter { $0.archivedAt == 0 && matchesSearch($0.title, $0.body, store.lineName(for: $0.line)) }
            .sorted { $0.created > $1.created }
    }

    private var pendingGates: [WorkflowGateItem] {
        store.scopedWorkflowGates
            .filter { matchesSearch($0.workflowName, $0.gatePrompt, store.lineName(for: $0.line)) }
            .sorted { $0.startedAt > $1.startedAt }
    }

    private var decisionTasks: [TaskSummary] {
        store.scopedTasks
            .filter { $0.needsDecision && matchesSearch($0.title, $0.bodyExcerpt, store.lineName(for: $0.line)) }
            .sorted { $0.sortTimestamp > $1.sortTimestamp }
    }

    private var matchingDeliveries: [TaskSummary] {
        store.scopedTasks
            .filter {
                !$0.isArchived
                    && $0.status == "done"
                    && matchesSearch($0.title, $0.deliveryExcerpt, $0.bodyExcerpt, store.lineName(for: $0.line))
            }
    }

    private var doneTasks: [TaskSummary] {
        matchingDeliveries
            .sorted { lhs, rhs in
                if lhs.isUnackedDelivery != rhs.isUnackedDelivery {
                    return lhs.isUnackedDelivery
                }
                if lhs.isPinned != rhs.isPinned {
                    return lhs.isPinned
                }
                return lhs.sortTimestamp > rhs.sortTimestamp
            }
    }

    private var unackedDeliveries: [TaskSummary] {
        doneTasks.filter { $0.ackedAt == 0 }
    }

    private var runningTasks: [TaskSummary] {
        store.scopedTasks
            .filter {
                !$0.isArchived
                    && $0.isRunning
                    && matchesSearch($0.title, $0.currentTitle, $0.liveSummary, store.lineName(for: $0.line))
            }
            .sorted { lhs, rhs in
                if lhs.isExecutingNow != rhs.isExecutingNow {
                    return lhs.isExecutingNow
                }
                if lhs.isPinned != rhs.isPinned {
                    return lhs.isPinned
                }
                return lhs.sortTimestamp > rhs.sortTimestamp
            }
    }

    private var pausedTasks: [TaskSummary] {
        store.scopedTasks
            .filter {
                !$0.isArchived
                    && $0.status == "paused"
                    && matchesSearch($0.title, $0.bodyExcerpt, store.lineName(for: $0.line))
            }
            .sorted { $0.sortTimestamp > $1.sortTimestamp }
    }

    private var filteredGoals: [GoalItem] {
        store.scopedGoals
            .filter { $0.status != "archived" && matchesSearch($0.title, $0.summary, store.lineName(for: $0.line)) }
            .sorted { lhs, rhs in
                let lhsDone = lhs.status.lowercased() == "done"
                let rhsDone = rhs.status.lowercased() == "done"
                if lhsDone != rhsDone { return !lhsDone }
                return lhs.updated > rhs.updated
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

    // MARK: - Body

    var body: some View {
        NavigationStack {
            VStack(spacing: 10) {
                boardHeader
                if showSearch {
                    VeecoSearchBar(text: $searchText, prompt: "搜索任务、交付或专项", focusOnAppear: true)
                        .padding(.horizontal, 16)
                }
                Picker("看板视图", selection: $segment) {
                    ForEach(TasksSegment.allCases) { item in
                        Text(item.rawValue).tag(item)
                    }
                }
                .pickerStyle(.segmented)
                .padding(.horizontal, 16)
                .onChange(of: segment) { _, _ in openTaskID = nil; Haptics.selection() }

                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 18) {
                        switch segment {
                        case .all: overview
                        case .pending: pendingContent
                        case .active: runningContent
                        case .delivered: deliveredContent
                        case .goals: goalsContent
                        }
                    }
                    .padding(.vertical, 6)
                    .padding(.bottom, 22)
                }
                .id(segment)
                .veecoRefreshable {
                    await store.pullToRefresh()
                }
            }
            .padding(.top, 4)
            .scrollDismissesKeyboard(.interactively)
            .background(VeecoPalette.canvas)
            .navigationTitle("看板")
            .toolbar(.hidden, for: .navigationBar)
            .toolbar(.visible, for: .tabBar)
            .navigationDestination(for: InboxDestination.self) { dest in
                switch dest {
                case .task(let id):
                    TaskDetailView(taskID: id)
                case .candidate(let cand):
                    CandidateDetailView(candidate: cand)
                }
            }
            .onDisappear { openTaskID = nil }
            .alert("确认删除任务？", isPresented: Binding(
                get: { deleteTarget != nil },
                set: { if !$0 { deleteTarget = nil } }
            ), presenting: deleteTarget) { task in
                Button("取消", role: .cancel) {}
                Button(task.isRunning ? "中止并删除" : "确认删除", role: .destructive) {
                    Task { await store.deleteTask(task.id) }
                }
            } message: { task in
                Text("「\(task.title)」删除后无法恢复。正在执行的任务将被中止。")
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
                    case "goals": segment = .goals
                    case "all": segment = .all
                    default: break
                    }
                }
                #endif
            }
            .onChange(of: deliveryFilter) { _, _ in
                openTaskID = nil
                visibleDeliveredLimit = 30
            }
            .onChange(of: searchText) { _, _ in
                openTaskID = nil
                visibleDeliveredLimit = 30
            }
            .onChange(of: store.selectedLineID) { _, _ in
                openTaskID = nil
                segment = .all
                searchText = ""
                showSearch = false
                deliveryFilter = .all
                visibleDeliveredLimit = 30
            }
        }
    }

    // MARK: - Top Controls

    private var boardHeader: some View {
        HStack(spacing: 0) {
            lineFilterMenu
            Spacer(minLength: 4)
            Button {
                showSearch.toggle()
                if !showSearch { searchText = "" }
            } label: {
                Image(systemName: showSearch ? "xmark" : "magnifyingglass")
                    .frame(width: 44, height: 44)
                    .contentShape(Rectangle())
            }
            .accessibilityLabel(showSearch ? "关闭搜索" : "搜索看板")
            Button {
                Haptics.light()
                showCompose = true
            } label: {
                Image(systemName: "plus")
                    .frame(width: 44, height: 44)
                    .contentShape(Rectangle())
            }
            .accessibilityLabel("新建任务")
            overflowMenu
        }
        .font(.system(size: 19, weight: .medium))
        .buttonStyle(.plain)
        .padding(.leading, 16)
        .padding(.trailing, 6)
    }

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

            if store.connection.savedHosts.count > 1 {
                Divider()
                Section("切换已连接电脑") {
                    ForEach(store.connection.savedHosts) { host in
                        let isCur = store.connection.profile?.stableID == host.stableID
                        Button {
                            Haptics.selection()
                            store.connection.switchHost(host.stableID)
                        } label: {
                            Label(host.displayHostname, systemImage: isCur ? "checkmark.circle.fill" : "laptopcomputer")
                        }
                    }
                }
            }
        } label: {
            HStack(spacing: 6) {
                Text(store.lineName(for: store.selectedLineID))
                    .font(.title3.bold())
                    .lineLimit(1)
                Image(systemName: "chevron.down")
                    .font(.footnote.weight(.semibold))
                    .foregroundStyle(.secondary)
                    .fixedSize()
            }
            .frame(minHeight: 44)
            .contentShape(Rectangle())
        }
        .accessibilityHint("筛选项目")
    }

    private var overflowMenu: some View {
        Menu {
            Button {
                Haptics.light()
                store.requestedTab = .chat
            } label: {
                Label("唤醒 Bot 协助调度", systemImage: "sparkles")
            }

            Divider()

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
            Image(systemName: "ellipsis")
                .frame(width: 44, height: 44)
                .contentShape(Rectangle())
        }
        .accessibilityLabel("更多操作")
    }

    @ViewBuilder
    private var overview: some View {
        let recent = matchingDeliveries.sorted {
            ($0.deliveredAt > 0 ? $0.deliveredAt : $0.sortTimestamp) >
            ($1.deliveredAt > 0 ? $1.deliveredAt : $1.sortTimestamp)
        }
        let hasActive = !runningTasks.isEmpty || !pausedTasks.isEmpty
        let searching = !searchText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty

        if !store.crossHostAttention.isEmpty && !searching {
            crossHostAttentionSection
        }

        if !recent.isEmpty {
            VStack(spacing: 8) {
                Button {
                    deliveryFilter = .all
                    segment = .delivered
                } label: {
                    HStack {
                        sectionHeader(title: "近期完成", count: nil, dotColor: VeecoPalette.ok)
                        Text("查看全部").font(.footnote)
                        Image(systemName: "chevron.right").font(.caption2.bold())
                    }
                    .foregroundStyle(.secondary)
                    .frame(minHeight: 32)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                VeecoCard {
                    VStack(spacing: 0) {
                        ForEach(recent.prefix(searching ? recent.count : 2)) { task in
                            if task.id != recent.first?.id { Divider() }
                            NavigationLink(value: InboxDestination.task(task.id)) {
                                HStack(spacing: 8) {
                                    Text(task.title)
                                        .font(.subheadline.weight(.medium))
                                        .lineLimit(1)
                                    Spacer(minLength: 0)
                                    if openTaskID != task.id {
                                        if task.isUnackedDelivery {
                                            Text("待验收").foregroundStyle(VeecoPalette.ok)
                                        } else {
                                            Text(TextClean.relativeTime(from: task.deliveredAt > 0 ? task.deliveredAt : task.sortTimestamp))
                                                .foregroundStyle(.secondary)
                                        }
                                        Image(systemName: "chevron.right").foregroundStyle(.tertiary)
                                    }
                                }
                                .font(.caption)
                                .frame(minHeight: 44)
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                            .modifier(swipeActions(task, compact: true))
                        }
                    }
                }
            }
            .padding(.horizontal, 16)
        }
        if hasAnyDecision { decisionDeckSection }
        if hasActive { runningContent }
        if !filteredGoals.isEmpty { goalsContent }

        if recent.isEmpty && !hasAnyDecision && !hasActive && filteredGoals.isEmpty {
            ContentUnavailableView {
                Label(searching ? "没有匹配的内容" : "暂无任务或专项",
                      systemImage: searching ? "magnifyingglass" : "checklist")
            } actions: {
                if searching {
                    Button("清除搜索") { searchText = "" }
                } else {
                    PrimaryCapsuleButton(title: "新建任务", systemImage: "plus") { showCompose = true }
                }
            }
            .padding(.top, 44)
        }
    }

    private var crossHostAttentionSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            sectionHeader(title: "其他电脑待拍板", count: store.crossHostAttention.count, dotColor: VeecoPalette.warn)
            VeecoCard {
                VStack(spacing: 0) {
                    ForEach(Array(store.crossHostAttention.prefix(6).enumerated()), id: \.element.id) { idx, item in
                        if idx > 0 { Divider() }
                        Button {
                            Haptics.selection()
                            store.connection.switchHost(item.hostID)
                        } label: {
                            HStack(spacing: 10) {
                                VStack(alignment: .leading, spacing: 3) {
                                    HStack(spacing: 6) {
                                        Text(item.hostName)
                                            .font(.caption2.weight(.semibold))
                                            .padding(.horizontal, 6)
                                            .padding(.vertical, 2)
                                            .background(Color.primary.opacity(0.08), in: Capsule())
                                        Text(item.badge)
                                            .font(.caption2.weight(.semibold))
                                            .foregroundStyle(VeecoPalette.warn)
                                    }
                                    Text(item.title)
                                        .font(.subheadline.weight(.medium))
                                        .foregroundStyle(.primary)
                                        .lineLimit(1)
                                    if !item.subtitle.isEmpty {
                                        Text(item.subtitle)
                                            .font(.caption)
                                            .foregroundStyle(.secondary)
                                            .lineLimit(1)
                                    }
                                }
                                Spacer(minLength: 4)
                                Text("切换处理")
                                    .font(.caption.weight(.medium))
                                    .foregroundStyle(.secondary)
                                Image(systemName: "chevron.right")
                                    .font(.caption2.weight(.semibold))
                                    .foregroundStyle(.tertiary)
                            }
                            .padding(.vertical, 8)
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
        }
        .padding(.horizontal, 16)
    }

    // MARK: - 1. Pending (待拍板: Action Deck — candidates, questions, plan/blocked, workflow gates)

    @ViewBuilder
    private var pendingContent: some View {
        if !store.crossHostAttention.isEmpty {
            crossHostAttentionSection
        }
        if hasAnyDecision {
            decisionDeckSection
        } else if store.crossHostAttention.isEmpty {
            ContentUnavailableView {
                Label("暂无待确认任务", systemImage: "checkmark.circle")
            } description: {
                Text("新任务手动确认、Agent 提问与流程审批门禁都会实时汇总在这里。")
            } actions: {
                HStack(spacing: 10) {
                    if !unackedDeliveries.isEmpty {
                        SecondaryCapsuleButton(
                            title: "查看 \(unackedDeliveries.count) 项新交付",
                            systemImage: "checkmark.seal"
                        ) {
                            Haptics.selection()
                            segment = .delivered
                        }
                    }
                    PrimaryCapsuleButton(title: "新建任务", systemImage: "plus") {
                        showCompose = true
                    }
                }
            }
            .padding(.top, 44)
        }
    }

    private var decisionDeckSection: some View {
        LazyVStack(alignment: .leading, spacing: 12) {
            sectionHeader(
                title: "待确认",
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

    // MARK: - 2. Active (推进中: running/queued tasks with live step summary)

    @ViewBuilder
    private var runningContent: some View {
        if runningTasks.isEmpty && pausedTasks.isEmpty {
            ContentUnavailableView {
                Label("暂无进行中任务", systemImage: "bolt.horizontal.circle")
            } description: {
                Text("确认拍板或交办新任务后，Mac 上的实时步骤与进度会同步展示在这里。")
            } actions: {
                SecondaryCapsuleButton(title: "向 Bot 交办任务", systemImage: "sparkles") {
                    store.requestedTab = .chat
                }
            }
            .padding(.top, 44)
        } else {
            if !runningTasks.isEmpty {
                LazyVStack(alignment: .leading, spacing: 12) {
                    sectionHeader(
                        title: "进行中",
                        count: runningTasks.count,
                        dotColor: VeecoPalette.info,
                        isLiveDot: true
                    )

                    ForEach(runningTasks) { task in
                        runningTaskCard(task)
                    }
                }
                .padding(.horizontal, 16)
            }

            if !pausedTasks.isEmpty {
                LazyVStack(alignment: .leading, spacing: 10) {
                    sectionHeader(
                        title: "已暂停",
                        count: pausedTasks.count,
                        dotColor: nil
                    )

                    ForEach(pausedTasks) { task in
                        runningTaskCard(task)
                    }
                }
                .padding(.horizontal, 16)
            }
        }
    }

    private func runningTaskCard(_ task: TaskSummary) -> some View {
        let displayTitle = task.currentTitle.isEmpty ? task.title : task.currentTitle
        let liveStepText: String = {
            let live = TextClean.markdownPreview(task.liveSummary, maxLength: 120)
            if !live.isEmpty { return live }
            if let trackPreview = task.track?.shortPreview, !trackPreview.isEmpty {
                return trackPreview
            }
            if task.status == "queued" {
                return "已入队，等待 Mac 执行引擎接手…"
            }
            if task.status == "publishing" {
                return "执行完毕，正在整理交付摘要与产物…"
            }
            if task.status == "paused" {
                return "任务当前处于暂停状态，点按进入可继续推进。"
            }
            return "Mac 工作台正在执行当前步骤…"
        }()

        return NavigationLink(value: InboxDestination.task(task.id)) {
            VeecoCard(borderColor: task.isRunning ? VeecoPalette.info.opacity(0.28) : VeecoPalette.separator) {
                VStack(alignment: .leading, spacing: 10) {
                    HStack(spacing: 8) {
                        StatusPill(
                            text: task.statusDisplayText,
                            tone: task.statusTone,
                            showDot: !task.isRunning,
                            isLive: task.isRunning
                        )

                        Text(store.lineName(for: task.line))
                            .font(.caption.weight(.medium))
                            .foregroundStyle(.secondary)
                            .lineLimit(1)

                        Spacer(minLength: 4)

                        if task.isPinned {
                            Image(systemName: "pin.fill")
                                .font(.caption2)
                                .foregroundStyle(.tertiary)
                        }

                        if task.sortTimestamp > 0 {
                            Text(TextClean.relativeTime(from: task.sortTimestamp))
                                .font(.caption)
                                .foregroundStyle(.tertiary)
                        }
                    }

                    VStack(alignment: .leading, spacing: 5) {
                        Text(displayTitle)
                            .font(.headline)
                            .foregroundStyle(.primary)
                            .multilineTextAlignment(.leading)
                            .lineLimit(2)

                        Text(liveStepText)
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                            .multilineTextAlignment(.leading)
                            .lineLimit(2)
                    }

                    HStack(spacing: 8) {
                        AgentVendorIcon(
                            agent: task.agent,
                            hint: TextClean.agentDisplayName(task.agent),
                            size: 12.5,
                            monochromeTint: .secondary
                        )
                        Text(TextClean.agentDisplayName(task.agent))
                            .font(.caption)
                            .foregroundStyle(.secondary)

                        if let tr = task.track, tr.subtasksTotal > 0 {
                            Text("·")
                                .font(.caption)
                                .foregroundStyle(.quaternary)
                            Text("步骤 \(tr.subtasksDone)/\(tr.subtasksTotal)")
                                .font(.caption.monospacedDigit())
                                .foregroundStyle(.secondary)
                        }

                        if !task.queuedMessages.isEmpty {
                            Text("·")
                                .font(.caption)
                                .foregroundStyle(.quaternary)
                            Text("\(task.queuedMessages.count) 条待续指令")
                                .font(.caption)
                                .foregroundStyle(VeecoPalette.info)
                        }

                        Spacer()

                        Image(systemName: "chevron.right")
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(.tertiary)
                    }
                    .padding(.top, 2)
                }
            }
        }
        .buttonStyle(.plain)
        .modifier(swipeActions(task))
    }

    // MARK: - 3. Delivered (新交付: unacked & completed deliveries with one-tap 验收通过 + artifact badge)

    @ViewBuilder
    private var deliveredContent: some View {
        let allDone = doneTasks
        let unackedCount = allDone.reduce(0) { $0 + ($1.ackedAt == 0 ? 1 : 0) }
        let artifactCount = allDone.reduce(0) { $0 + ($1.artifactsCount > 0 ? 1 : 0) }
        let displayed: [TaskSummary] = {
            switch deliveryFilter {
            case .all: return allDone
            case .unacked: return allDone.filter { $0.ackedAt == 0 }
            case .artifacts: return allDone.filter { $0.artifactsCount > 0 }
            }
        }()
        let visibleSlice = Array(displayed.prefix(visibleDeliveredLimit))
        let remainingCount = max(0, displayed.count - visibleSlice.count)

        LazyVStack(alignment: .leading, spacing: 12) {
            if !allDone.isEmpty {
                deliveredFilterPills(
                    allCount: allDone.count,
                    unackedCount: unackedCount,
                    artifactCount: artifactCount
                )
            }

            if displayed.isEmpty {
                ContentUnavailableView {
                    Label(
                        deliveryFilter == .unacked
                            ? "所有交付均已验收"
                            : (deliveryFilter == .artifacts ? "暂无含产物的交付" : "还没有新交付成果"),
                        systemImage: "doc.text.magnifyingglass"
                    )
                } description: {
                    Text("Mac 工作台完成任务后，交付摘要与产物文件会自动汇总在这里。")
                } actions: {
                    SecondaryCapsuleButton(title: "浏览产物文件库", systemImage: "folder") {
                        showArtifacts = true
                    }
                }
                .padding(.top, 36)
            } else {
                ForEach(visibleSlice) { task in
                    DeliveryTaskCardView(
                        task: task,
                        isBusyAck: busyAckIDs.contains(task.id)
                    ) {
                        ackDelivery(task)
                    }
                    .modifier(swipeActions(task))
                }

                if remainingCount > 0 {
                    Button {
                        Haptics.light()
                        visibleDeliveredLimit += 30
                    } label: {
                        Text("加载更多交付（还有 \(remainingCount) 条）")
                            .font(.subheadline.weight(.medium))
                            .foregroundStyle(.secondary)
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 12)
                            .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                            .overlay(
                                RoundedRectangle(cornerRadius: 12, style: .continuous)
                                    .strokeBorder(VeecoPalette.separator, lineWidth: 0.75)
                            )
                    }
                    .buttonStyle(.plain)
                    .padding(.top, 4)
                }
            }
        }
        .padding(.horizontal, 16)
    }

    private func deliveredFilterPills(allCount: Int, unackedCount: Int, artifactCount: Int) -> some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                deliveryFilterChip(.all, label: "全部 \(allCount)")
                deliveryFilterChip(.unacked, label: unackedCount == 0 ? "待验收" : "待验收 \(unackedCount)")
                deliveryFilterChip(.artifacts, label: "含产物 \(artifactCount)")
            }
            .padding(.vertical, 1)
        }
    }

    private func deliveryFilterChip(_ target: DeliveredSubfilter, label: String) -> some View {
        let isSelected = deliveryFilter == target
        return Button {
            Haptics.selection()
            segment = .delivered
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

    // MARK: - 4. Goals (目标树: scopedGoals cards with progress bar, status pill, summary & empty state)

    @ViewBuilder
    private var goalsContent: some View {
        if filteredGoals.isEmpty {
            ContentUnavailableView {
                Label(
                    searchText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? "暂无专项" : "没有匹配的专项",
                    systemImage: "flag"
                )
            } description: {
                Text(
                    searchText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                        ? "在工作台或向 Bot 发起跨阶段专项后，里程碑进度与子任务完成度会实时展示在这里。"
                        : "换个关键词或切换左上角项目筛选再试试。"
                )
            } actions: {
                if searchText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                    SecondaryCapsuleButton(title: "向 Bot 发起专项", systemImage: "sparkles") {
                        store.requestedTab = .chat
                    }
                }
            }
            .padding(.top, 44)
        } else {
            LazyVStack(alignment: .leading, spacing: 12) {
                sectionHeader(
                    title: "专项与里程碑",
                    count: filteredGoals.count,
                    dotColor: nil
                )

                ForEach(filteredGoals) { goal in
                    GoalTreeCardView(
                        goal: goal,
                        lineName: store.lineName(for: goal.line)
                    )
                }
            }
            .padding(.horizontal, 16)
        }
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
        .modifier(swipeActions(task))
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

    private func swipeActions(_ task: TaskSummary, compact: Bool = false) -> TaskSwipeActions {
        TaskSwipeActions(task: task, compact: compact, openID: $openTaskID, onComplete: { ackDelivery(task) },
                         onDelete: { deleteTarget = task })
    }

    private func ackDelivery(_ task: TaskSummary) {
        guard busyAckIDs.insert(task.id).inserted else { return }
        Task {
            await store.ackTask(task)
            busyAckIDs.remove(task.id)
        }
    }
}

// ScrollView cards cannot use List.swipeActions. Track horizontal motion alongside scrolling.
private struct TaskSwipeActions: ViewModifier {
    @Environment(WorkbenchStore.self) private var store
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let task: TaskSummary
    let compact: Bool
    @Binding var openID: String?
    let onComplete: () -> Void
    let onDelete: () -> Void
    @GestureState private var drag: CGFloat?

    func body(content: Content) -> some View {
        let open = openID == task.id
        let canArchive = !task.isRunning && task.status != "remote"
        let width: CGFloat = 56 * (2 + (canArchive ? 1 : 0) + (task.isUnackedDelivery ? 1 : 0))
        let offset = min(0, max(-width, (open ? -width : 0) + (drag ?? 0)))
        content
            .disabled(open || (drag ?? 0) != 0)
            .overlay {
                if open {
                    Color.clear.contentShape(Rectangle()).onTapGesture { openID = nil }
                }
            }
            .padding(.trailing, compact ? -offset : 0)
            .offset(x: compact ? 0 : offset)
            .overlay(alignment: .trailing) {
                if open || offset < 0 {
                    HStack(spacing: 0) {
                        if task.isUnackedDelivery {
                            action("完成", "checkmark", hint: "完成验收", perform: onComplete)
                        }
                        action(task.isPinned ? "取消置顶" : "置顶", task.isPinned ? "pin.slash" : "pin") {
                            Task { await store.togglePin(kind: "task", id: task.id, currentlyPinned: task.isPinned) }
                        }
                        if canArchive {
                            action("归档", "archivebox") {
                                Task { await store.toggleArchive(kind: "task", id: task.id, currentlyArchived: false) }
                            }
                        }
                        action("删除", "trash", color: VeecoPalette.danger, perform: onDelete)
                    }
                    .frame(width: width)
                    .offset(x: width + offset)
                    .disabled((drag ?? 0) != 0)
                    .allowsHitTesting(open)
                    .accessibilityHidden(!open)
                }
            }
            .clipped()
            .contentShape(Rectangle())
            .simultaneousGesture(
                DragGesture(minimumDistance: 14, coordinateSpace: .global)
                    .updating($drag) { value, state, _ in
                        let d = value.translation
                        if state == nil && abs(d.width) <= abs(d.height) * 1.5 { state = 0 }
                        else if state != 0 { state = d.width }
                    }
                    .onEnded { value in
                        let d = value.translation
                        guard drag != 0, abs(d.width) > max(36, abs(d.height) * 1.5) else { return }
                        openID = d.width < 0 ? task.id : nil
                    }
            )
            .animation(reduceMotion ? nil : .snappy(duration: 0.2), value: open)
            .animation(reduceMotion ? nil : .snappy(duration: 0.2), value: drag == nil)
            .accessibilityAction(named: open ? "收起操作" : "显示任务操作") { openID = open ? nil : task.id }
    }

    private func action(_ title: String, _ icon: String, color: Color = .primary,
                        hint: String? = nil, perform: @escaping () -> Void) -> some View {
        Button {
            openID = nil
            perform()
        } label: {
            VStack(spacing: 3) {
                Image(systemName: icon).font(.subheadline)
                Text(title).font(.caption).lineLimit(1).minimumScaleFactor(0.8)
            }
            .foregroundStyle(color)
            .frame(width: 52, height: 44)
            .background(color.opacity(0.08), in: RoundedRectangle(cornerRadius: 12))
            .frame(width: 56)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(hint ?? title)
    }
}

// MARK: - Shared Goal Tree Card (Used in Kanban "目标树" & Workbench "目标与里程碑")

struct GoalTreeCardView: View {
    let goal: GoalItem
    let lineName: String

    var body: some View {
        let pct = goal.effectiveProgress
        let isCompleted = pct >= 100 || goal.status.lowercased() == "done"

        VeecoCard(borderColor: goal.status.lowercased() == "blocked" ? VeecoPalette.danger.opacity(0.32) : VeecoPalette.separator) {
            VStack(alignment: .leading, spacing: 10) {
                HStack(alignment: .top, spacing: 10) {
                    Text(goal.title)
                        .font(.headline)
                        .foregroundStyle(.primary)
                        .multilineTextAlignment(.leading)

                    Spacer(minLength: 6)

                    StatusPill(
                        text: goal.statusDisplayLabel,
                        tone: goal.statusTone,
                        showDot: goal.status.lowercased() == "blocked" || goal.status.lowercased() == "active" || goal.status.lowercased() == "running"
                    )
                }

                if !goal.summary.isEmpty {
                    Text(TextClean.markdownPreview(goal.summary, maxLength: 160))
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                        .lineLimit(3)
                        .multilineTextAlignment(.leading)
                }

                VStack(alignment: .leading, spacing: 6) {
                    HStack(alignment: .firstTextBaseline) {
                        if goal.totalTasks > 0 {
                            Text("已完成 \(goal.doneTasks) / \(goal.totalTasks) 项子任务")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        } else {
                            Text(isCompleted ? "目标已达成" : "整体推进度")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }

                        Spacer()

                        Text("\(pct)%")
                            .font(.caption.weight(.semibold).monospacedDigit())
                            .foregroundStyle(isCompleted ? VeecoPalette.ok : .primary)
                    }

                    GeometryReader { geo in
                        let width = max(0, geo.size.width)
                        let fillWidth = width * CGFloat(pct) / 100.0
                        ZStack(alignment: .leading) {
                            Capsule()
                                .fill(Color.primary.opacity(0.08))
                                .frame(height: 6)
                            if fillWidth > 0 {
                                Capsule()
                                    .fill(isCompleted ? VeecoPalette.ok : Color.primary)
                                    .frame(width: max(6, fillWidth), height: 6)
                            }
                        }
                    }
                    .frame(height: 6)
                }
                .padding(.top, 2)

                HStack(spacing: 6) {
                    Text(lineName)
                        .font(.caption2.weight(.medium))
                        .foregroundStyle(.secondary)
                        .padding(.horizontal, 7)
                        .padding(.vertical, 2.5)
                        .background(Color.primary.opacity(0.055), in: Capsule())

                    Spacer()

                    if goal.updated > 0 {
                        Text("更新于 \(TextClean.relativeTime(from: goal.updated))")
                            .font(.caption2)
                            .foregroundStyle(.tertiary)
                    }
                }
            }
        }
    }
}
