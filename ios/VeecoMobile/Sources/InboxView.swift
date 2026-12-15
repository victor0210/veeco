import SwiftUI

enum InboxDestination: Hashable {
    case task(String)
    case candidate(CandidateItem)
}

struct InboxView: View {
    @Environment(WorkbenchStore.self) private var store
    @State private var openTaskID: String?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.dynamicTypeSize) private var textSize
    @Namespace private var filterIndicator
    @ScaledMetric(relativeTo: .headline) private var sectionTitleSize: CGFloat = 19
    @ScaledMetric(relativeTo: .subheadline) private var summarySize: CGFloat = 14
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
                filters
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
                    .padding(.bottom, 36)
                }
                .id(segment)
                .veecoRefreshable {
                    await store.pullToRefresh()
                }
            }
            .padding(.top, 4)
            .scrollDismissesKeyboard(.interactively)
            .background(Color(.systemBackground))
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

    @ViewBuilder private var filters: some View {
        Group {
            if textSize.isAccessibilitySize {
                ScrollView(.horizontal, showsIndicators: false) { filterItems }
            } else {
                filterItems
            }
        }
        .overlay(alignment: .bottom) { Divider().opacity(0.5) }
        .padding(.horizontal, 18)
    }

    private var filterItems: some View {
        HStack(spacing: 0) {
            ForEach(TasksSegment.allCases) { item in
                let selected = segment == item
                Button {
                    withAnimation(reduceMotion ? nil : .easeOut(duration: 0.16)) { segment = item }
                } label: {
                    Text(item.rawValue)
                        .font(.subheadline.weight(selected ? .semibold : .regular))
                        .foregroundStyle(selected ? Color.primary : Color.secondary)
                        .lineLimit(1)
                        .minimumScaleFactor(0.8)
                        .padding(.horizontal, textSize.isAccessibilitySize ? 12 : 0)
                        .frame(minHeight: 44)
                        .overlay(alignment: .bottom) {
                            if selected {
                                Capsule().frame(height: 2.5)
                                    .matchedGeometryEffect(id: "filter", in: filterIndicator)
                            }
                        }
                        .frame(minWidth: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(selected ? .isSelected : [])
                if item != .goals { Spacer(minLength: 0) }
            }
        }
    }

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
        .font(.system(size: 18, weight: .medium, design: .rounded))
        .buttonStyle(.plain)
        .padding(.leading, 18)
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
                    .font(.title2.bold())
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
            VStack(spacing: 0) {
                Button {
                    deliveryFilter = .all
                    segment = .delivered
                } label: {
                    HStack {
                        sectionHeader(title: "近期完成", count: nil, dotColor: nil)
                        Text("查看全部").font(.footnote)
                        Image(systemName: "chevron.right").font(.caption2.bold())
                    }
                    .foregroundStyle(.secondary)
                    .frame(minHeight: 32)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                ForEach(recent.prefix(searching ? recent.count : 2)) { task in
                    NavigationLink(value: InboxDestination.task(task.id)) {
                        HStack(spacing: 10) {
                            Image(systemName: task.isUnackedDelivery ? "circle.dashed" : "checkmark.circle")
                                .font(.system(size: 17, weight: .medium, design: .rounded))
                                .foregroundStyle(VeecoPalette.ok)
                                .accessibilityHidden(true)
                            Text(task.title)
                                .font(.callout.weight(.medium))
                                .lineLimit(1)
                            if task.isPinned {
                                Image(systemName: "pin.fill").font(.caption2).foregroundStyle(.secondary)
                            }
                            Spacer(minLength: 0)
                            if task.isUnackedDelivery {
                                Text("待验收").foregroundStyle(VeecoPalette.ok)
                            } else {
                                Text(TextClean.relativeTime(from: task.deliveredAt > 0 ? task.deliveredAt : task.sortTimestamp))
                                    .foregroundStyle(.secondary)
                            }
                        }
                        .font(.footnote)
                        .frame(minHeight: 54)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(BoardLinkStyle())
                    .modifier(swipeActions(task))
                    Divider().opacity(0.48)
                }
            }
            .padding(.horizontal, 18)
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
                LazyVStack(alignment: .leading, spacing: 0) {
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
                .padding(.horizontal, 18)
            }

            if !pausedTasks.isEmpty {
                LazyVStack(alignment: .leading, spacing: 0) {
                    sectionHeader(
                        title: "已暂停",
                        count: pausedTasks.count,
                        dotColor: nil
                    )

                    ForEach(pausedTasks) { task in
                        runningTaskCard(task)
                    }
                }
                .padding(.horizontal, 18)
            }
        }
    }

    private func runningTaskCard(_ task: TaskSummary) -> some View {
        let title = task.currentTitle.isEmpty ? task.title : task.currentTitle
        let preview = TextClean.markdownPreview(task.liveSummary, maxLength: 120)
        let detail = [preview, task.track?.shortPreview ?? ""].first {
            !$0.isEmpty && $0.trimmingCharacters(in: .whitespacesAndNewlines) != title.trimmingCharacters(in: .whitespacesAndNewlines)
        }
        return NavigationLink(value: InboxDestination.task(task.id)) {
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 6) {
                    if task.isPinned { Image(systemName: "pin.fill").font(.caption).foregroundStyle(.secondary) }
                    Text(title)
                        .font(.callout.weight(.medium))
                        .lineLimit(2)
                }
                if let detail {
                    Text(detail).foregroundStyle(VeecoPalette.proseSubInk).font(.system(size: summarySize)).lineLimit(2)
                }
                HStack(spacing: 5) {
                    if task.status != "paused" {
                        Text(task.statusDisplayText).foregroundStyle(task.statusTone.color)
                    }
                    Text(store.lineName(for: task.line))
                    Text("·")
                    Text(TextClean.agentDisplayName(task.agent))
                    Spacer(minLength: 4)
                    if task.sortTimestamp > 0 {
                        Text(TextClean.relativeTime(from: task.sortTimestamp)).layoutPriority(1)
                    }
                }
                .foregroundStyle(.secondary)
                .font(.footnote)
                .lineLimit(1)
                if let tr = task.track, tr.subtasksTotal > 0 {
                    Text("步骤 \(tr.subtasksDone)/\(tr.subtasksTotal)").font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                }
                if !task.queuedMessages.isEmpty {
                    Text("\(task.queuedMessages.count) 条待续指令").font(.caption).foregroundStyle(VeecoPalette.info)
                }
            }
            .multilineTextAlignment(.leading)
            .padding(.vertical, 14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(BoardLinkStyle())
        .modifier(swipeActions(task))
        .overlay(alignment: .bottom) { Divider().opacity(0.48) }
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
            LazyVStack(alignment: .leading, spacing: 0) {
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
            .padding(.horizontal, 18)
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
                        .font(.callout.weight(.medium))
                        .foregroundStyle(.primary)
                    Text(gate.gatePrompt)
                        .font(.system(size: summarySize))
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
                            .font(.callout.weight(.medium))
                            .foregroundStyle(.primary)
                            .multilineTextAlignment(.leading)
                        Text(subText)
                            .font(.system(size: summarySize))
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
        .buttonStyle(BoardLinkStyle())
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
                            .font(.callout.weight(.medium))
                            .foregroundStyle(.primary)
                            .multilineTextAlignment(.leading)
                        if !cand.body.isEmpty {
                            Text(TextClean.markdownPreview(cand.body, maxLength: 90))
                                .font(.system(size: summarySize))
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
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            if let dotColor {
                if isLiveDot {
                    LivePulseDot(color: dotColor, size: 7)
                } else {
                    Circle()
                        .fill(dotColor)
                        .frame(width: 7, height: 7)
                }
            }
            Text(title).font(.system(size: sectionTitleSize, weight: .bold)).foregroundStyle(.primary)
                .accessibilityAddTraits(.isHeader)
            if let count { Text(String(count)).font(.footnote.monospacedDigit()).foregroundStyle(.secondary) }
            Spacer()
        }
        .padding(.vertical, 4)
    }

    private func swipeActions(_ task: TaskSummary) -> TaskSwipeActions {
        TaskSwipeActions(task: task, openID: $openTaskID, onComplete: { ackDelivery(task) },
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

// Only the label keeps its contrast. The link must still cancel navigation during a drag.
struct BoardLinkStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .environment(\.isEnabled, true)
            .opacity(configuration.isPressed ? 0.92 : 1)
    }
}

// ScrollView cards cannot use List.swipeActions. Track horizontal motion alongside scrolling.
private struct TaskSwipeActions: ViewModifier {
    @Environment(WorkbenchStore.self) private var store
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let task: TaskSummary
    @Binding var openID: String?
    let onComplete: () -> Void
    let onDelete: () -> Void
    @GestureState private var drag: CGFloat?

    func body(content: Content) -> some View {
        let open = openID == task.id
        let canArchive = !task.isRunning && task.status != "remote"
        let count = 2 + (canArchive ? 1 : 0) + (task.isUnackedDelivery ? 1 : 0)
        let width = CGFloat(count) * 50 + 10
        let reveal = min(width, max(0, (open ? width : 0) - (drag ?? 0)))
        let motion: Animation? = reduceMotion ? nil : .easeOut(duration: 0.17)
        content
            .disabled((drag ?? 0) != 0)
            .allowsHitTesting(!open)
            .overlay {
                if open {
                    Color.clear.contentShape(Rectangle()).onTapGesture { openID = nil }
                }
            }
            .overlay(alignment: .trailing) {
                if open || reveal > 0 {
                    HStack(spacing: 0) {
                        LinearGradient(colors: [.clear, Color(.systemBackground)], startPoint: .leading, endPoint: .trailing)
                            .frame(width: 16)
                        HStack(spacing: 6) {
                            if task.isUnackedDelivery {
                                action("完成验收", .done, VeecoPalette.ok, perform: onComplete)
                            }
                            action(task.isPinned ? "取消置顶" : "置顶", task.isPinned ? .unpin : .pin, VeecoPalette.info) {
                                Task { await store.togglePin(kind: "task", id: task.id, currentlyPinned: task.isPinned) }
                            }
                            if canArchive {
                                action("归档", .archive, VeecoPalette.proseSubInk) {
                                    Task { await store.toggleArchive(kind: "task", id: task.id, currentlyArchived: false) }
                                }
                            }
                            action("删除", .delete, VeecoPalette.danger, perform: onDelete)
                        }
                        .frame(maxHeight: .infinity)
                        .background(Color(.systemBackground))
                    }
                    .offset(x: width - reveal)
                    .allowsHitTesting(open && drag == nil)
                    .accessibilityHidden(!open)
                    .transition(reduceMotion ? .identity : .move(edge: .trailing))
                }
            }
            .clipped()
            .contentShape(Rectangle())
            .simultaneousGesture(
                DragGesture(minimumDistance: 12, coordinateSpace: .global)
                    .updating($drag) { value, state, transaction in
                        let d = value.translation
                        transaction.animation = nil
                        if state == nil && abs(d.width) <= abs(d.height) * 1.5 { state = 0 }
                        else if state != 0 { state = d.width }
                    }
                    .onEnded { value in
                        let d = value.translation
                        guard drag != 0, abs(d.width) > abs(d.height) * 1.5 else { return }
                        let projected = value.predictedEndTranslation.width
                        guard abs(d.width) > 36 || (abs(d.width) >= 18 && abs(projected) > 76) else { return }
                        let next = d.width < 0 ? task.id : nil
                        if openID != next { Haptics.selection() }
                        openID = next
                    }
            )
            .animation(motion, value: open)
            .animation(drag == nil ? motion : nil, value: drag == nil)
            .accessibilityAction(named: open ? "收起操作" : "显示任务操作") { openID = open ? nil : task.id }
    }

    private func action(_ title: String, _ symbol: BoardGlyph, _ color: Color,
                        perform: @escaping () -> Void) -> some View {
        Button {
            openID = nil
            perform()
        } label: {
            symbol.stroke(style: StrokeStyle(lineWidth: 1.75, lineCap: .round, lineJoin: .round))
                .frame(width: 22, height: 22)
                .foregroundStyle(color)
                .frame(width: 44, height: 44)
                .background(color.opacity(0.10), in: Circle())
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(title)
    }
}

private enum BoardGlyph: Shape {
    case pin, unpin, archive, delete, done

    func path(in rect: CGRect) -> Path {
        var p = Path()
        func line(_ x: CGFloat, _ y: CGFloat, _ a: CGFloat, _ b: CGFloat) {
            p.move(to: CGPoint(x: x, y: y))
            p.addLine(to: CGPoint(x: a, y: b))
        }
        switch self {
        case .pin, .unpin:
            p.addRoundedRect(in: CGRect(x: 7, y: 3, width: 10, height: 3), cornerSize: CGSize(width: 1.5, height: 1.5))
            p.move(to: CGPoint(x: 8.5, y: 6))
            p.addLine(to: CGPoint(x: 8, y: 11))
            p.addQuadCurve(to: CGPoint(x: 5, y: 15.5), control: CGPoint(x: 5, y: 12.5))
            p.addLine(to: CGPoint(x: 19, y: 15.5))
            p.addQuadCurve(to: CGPoint(x: 16, y: 11), control: CGPoint(x: 19, y: 12.5))
            p.addLine(to: CGPoint(x: 15.5, y: 6))
            line(12, 16, 12, 21)
            if self == .unpin { line(3, 3, 21, 21) }
        case .archive:
            p.addRoundedRect(in: CGRect(x: 2.5, y: 4, width: 19, height: 5), cornerSize: CGSize(width: 2, height: 2))
            p.addRoundedRect(in: CGRect(x: 4, y: 9, width: 16, height: 11.5), cornerSize: CGSize(width: 2.5, height: 2.5))
            line(10, 13, 14, 13)
        case .delete:
            line(3.5, 6, 20.5, 6)
            p.addRoundedRect(in: CGRect(x: 5.5, y: 6, width: 13, height: 15), cornerSize: CGSize(width: 3, height: 3))
            p.addRoundedRect(in: CGRect(x: 9, y: 2.5, width: 6, height: 3.5), cornerSize: CGSize(width: 1.5, height: 1.5))
            line(10, 10, 10, 17)
            line(14, 10, 14, 17)
        case .done:
            line(4, 12, 10, 18)
            p.addLine(to: CGPoint(x: 20, y: 6))
        }
        return p.applying(CGAffineTransform(scaleX: rect.width / 24, y: rect.height / 24))
    }
}

struct GoalTreeCardView: View {
    let goal: GoalItem
    let lineName: String
    @ScaledMetric(relativeTo: .subheadline) private var summarySize: CGFloat = 14

    var body: some View {
        let pct = goal.effectiveProgress
        let isCompleted = pct >= 100 || goal.status.lowercased() == "done"

        let summary = TextClean.markdownPreview(goal.summary, maxLength: 140)
        VStack(alignment: .leading, spacing: 7) {
            HStack(spacing: 5) {
                Text(goal.statusDisplayLabel)
                    .foregroundStyle(isCompleted ? VeecoPalette.ok : goal.statusTone.color)
                Text("·")
                Text(lineName).lineLimit(1)
                Spacer(minLength: 6)
                if goal.updated > 0 { Text(TextClean.relativeTime(from: goal.updated)) }
            }
            .font(.footnote)
            .foregroundStyle(.secondary)
            Text(goal.title)
                .font(.callout.weight(.medium))
                .lineLimit(3)
                .multilineTextAlignment(.leading)
            if !summary.isEmpty && summary != goal.title {
                Text(summary).font(.system(size: summarySize)).foregroundStyle(.secondary).lineLimit(2)
            }
            HStack {
                Text(goal.totalTasks > 0 ? "已完成 \(goal.doneTasks) / \(goal.totalTasks) 项" : "整体进度")
                Spacer()
                Text("\(pct)%").monospacedDigit()
            }
            .font(.caption)
            .foregroundStyle(.secondary)
            ProgressView(value: Double(pct), total: 100)
                .tint(isCompleted ? VeecoPalette.ok : VeecoPalette.info)
                .accessibilityLabel("整体进度")
        }
        .padding(.vertical, 14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .overlay(alignment: .bottom) { Divider().opacity(0.48) }
    }
}
