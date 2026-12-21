import SwiftUI
import UIKit

enum InboxDestination: Hashable {
    case task(String)
    case candidate(CandidateItem)
}

struct InboxView: View {
    @Environment(WorkbenchStore.self) private var store
    @State private var openTaskID: String?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.colorScheme) private var colorScheme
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
            VStack(spacing: 8) {
                boardHeader
                if showSearch {
                    VeecoSearchBar(text: $searchText, prompt: "搜索任务、交付或专项", focusOnAppear: true)
                        .padding(.horizontal, 16)
                }
                filters
                    .onChange(of: segment) { _, _ in openTaskID = nil; Haptics.selection() }

                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 20) {
                        switch segment {
                        case .all: overview
                        case .pending: pendingContent
                        case .active: runningContent
                        case .delivered: deliveredContent
                        case .goals: goalsContent
                        }
                    }
                    .padding(.top, 6)
                    .padding(.bottom, 84)
                }
                .id(segment)
                .modifier(ScrollCloseSwipeModifier(openTaskID: $openTaskID))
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
                    openTaskID = nil
                    Task { await store.deleteTask(task.id) }
                }
            } message: { task in
                Text(
                    task.isRunning
                        ? "「\(task.title)」正在执行，删除后将立即中止且无法恢复。"
                        : "「\(task.title)」删除后无法恢复。"
                )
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
                    if let idx = args.firstIndex(of: "--veeco-sim-open-swipe"), idx + 1 < args.count {
                        let targetID = args[idx + 1]
                        if !targetID.isEmpty {
                            try? await Task.sleep(nanoseconds: 280_000_000)
                            openTaskID = targetID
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
        ScrollView(.horizontal, showsIndicators: false) {
            filterItems
                .padding(.horizontal, 16)
                .padding(.vertical, 2)
        }
    }

    private func segmentBadgeCount(for item: TasksSegment) -> Int {
        switch item {
        case .pending:
            return pendingGates.count + decisionTasks.count + activeCandidates.count
        case .active:
            return runningTasks.count
        default:
            return 0
        }
    }

    private var filterItems: some View {
        let activeFill = colorScheme == .dark ? Color.white.opacity(0.14) : VeecoPalette.surface
        let activeStroke = Color.primary.opacity(colorScheme == .dark ? 0.14 : 0.06)
        return HStack(spacing: 6) {
            ForEach(TasksSegment.allCases) { item in
                let selected = segment == item
                let count = segmentBadgeCount(for: item)
                Button {
                    withAnimation(reduceMotion ? nil : .easeOut(duration: 0.16)) { segment = item }
                } label: {
                    HStack(spacing: 4) {
                        Text(item.rawValue)
                            .font(.subheadline.weight(selected ? .semibold : .medium))
                            .foregroundStyle(selected ? Color.primary : Color.secondary)
                        if count > 0 {
                            Text("\(count)")
                                .font(.caption2.monospacedDigit().weight(.medium))
                                .foregroundStyle(selected ? Color.secondary : Color.secondary.opacity(0.75))
                        }
                    }
                    .lineLimit(1)
                    .padding(.horizontal, 12)
                    .frame(height: 32)
                    .background(selected ? activeFill : Color.clear, in: Capsule())
                    .overlay(
                        Capsule()
                            .strokeBorder(selected ? activeStroke : Color.clear, lineWidth: 0.6)
                    )
                    .shadow(
                        color: selected && colorScheme != .dark ? Color.black.opacity(0.04) : .clear,
                        radius: 4,
                        x: 0,
                        y: 1
                    )
                    .frame(minHeight: 40)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(selected ? .isSelected : [])
            }
        }
    }

    private var headerActionBackground: Color {
        colorScheme == .dark ? Color.white.opacity(0.09) : VeecoPalette.surface
    }

    private var headerActionBorder: Color {
        Color.primary.opacity(colorScheme == .dark ? 0.10 : 0.05)
    }

    private var boardHeader: some View {
        HStack(spacing: 2) {
            lineFilterMenu
            Spacer(minLength: 4)
            Button {
                showSearch.toggle()
                if !showSearch { searchText = "" }
            } label: {
                Image(systemName: showSearch ? "xmark" : "magnifyingglass")
                    .font(.system(size: 15.5, weight: .medium, design: .rounded))
                    .frame(width: 34, height: 34)
                    .background(headerActionBackground, in: Circle())
                    .overlay(Circle().strokeBorder(headerActionBorder, lineWidth: 0.6))
                    .frame(width: 44, height: 44)
                    .contentShape(Rectangle())
            }
            .accessibilityLabel(showSearch ? "关闭搜索" : "搜索看板")
            Button {
                Haptics.light()
                showCompose = true
            } label: {
                Image(systemName: "plus")
                    .font(.system(size: 16.5, weight: .medium, design: .rounded))
                    .frame(width: 34, height: 34)
                    .background(headerActionBackground, in: Circle())
                    .overlay(Circle().strokeBorder(headerActionBorder, lineWidth: 0.6))
                    .frame(width: 44, height: 44)
                    .contentShape(Rectangle())
            }
            .accessibilityLabel("新建任务")
            overflowMenu
        }
        .foregroundStyle(.primary)
        .buttonStyle(.plain)
        .padding(.leading, 16)
        .padding(.trailing, 8)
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
                Haptics.selection()
                store.liveStage.open(lineId: store.selectedLineID.isEmpty ? "personal" : store.selectedLineID, api: store.api)
            } label: {
                Label(
                    store.liveStage.isActive ? "展开电脑实时画面（常驻中）" : "电脑实时画面",
                    systemImage: "display"
                )
            }

            Divider()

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
                .font(.system(size: 16, weight: .medium, design: .rounded))
                .frame(width: 34, height: 34)
                .background(headerActionBackground, in: Circle())
                .overlay(Circle().strokeBorder(headerActionBorder, lineWidth: 0.6))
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
            VStack(alignment: .leading, spacing: 8) {
                Button {
                    deliveryFilter = .all
                    segment = .delivered
                } label: {
                    HStack(spacing: 4) {
                        sectionHeader(title: "近期完成", count: nil, dotColor: nil)
                        Text("查看全部").font(.footnote)
                        Image(systemName: "chevron.right").font(.caption2.bold())
                    }
                    .foregroundStyle(.secondary)
                    .frame(minHeight: 32)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .padding(.horizontal, 16)

                VStack(spacing: 8) {
                    ForEach(recent.prefix(searching ? recent.count : 2)) { task in
                        recentDeliveryRow(task)
                    }
                }
            }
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

    private func recentDeliveryRow(_ task: TaskSummary) -> some View {
        NavigationLink(value: InboxDestination.task(task.id)) {
            HStack(spacing: 10) {
                Image(systemName: task.isUnackedDelivery ? "circle.dashed" : "checkmark.circle.fill")
                    .font(.system(size: 17, weight: .medium, design: .rounded))
                    .foregroundStyle(VeecoPalette.ok)
                    .accessibilityHidden(true)
                Text(task.title)
                    .font(.callout.weight(.medium))
                    .foregroundStyle(.primary)
                    .lineLimit(1)
                if task.isPinned {
                    Image(systemName: "pin.fill")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                }
                Spacer(minLength: 6)
                if task.isUnackedDelivery {
                    StatusPill(text: "待验收", tone: .ok, showDot: false)
                } else {
                    Text(TextClean.relativeTime(from: task.deliveredAt > 0 ? task.deliveredAt : task.sortTimestamp))
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(.secondary)
                        .layoutPriority(1)
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
            .frame(maxWidth: .infinity, minHeight: 50, alignment: .leading)
            .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 14, style: .continuous)
                    .strokeBorder(
                        Color.primary.opacity(colorScheme == .dark ? 0.10 : 0.05),
                        lineWidth: 0.65
                    )
            )
            .shadow(
                color: colorScheme == .dark ? .clear : Color.black.opacity(0.028),
                radius: 5,
                x: 0,
                y: 2
            )
            .contentShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
        }
        .buttonStyle(BoardLinkStyle())
        .padding(.horizontal, 16)
        .modifier(swipeActions(task, includeComplete: true))
        .transition(.asymmetric(insertion: .opacity, removal: .opacity.combined(with: .move(edge: .trailing))))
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
        LazyVStack(alignment: .leading, spacing: 10) {
            sectionHeader(
                title: "待确认",
                count: pendingGates.count + decisionTasks.count + activeCandidates.count,
                dotColor: VeecoPalette.warn
            )
            .padding(.horizontal, 16)

            ForEach(pendingGates) { gate in
                workflowGateCard(gate)
                    .padding(.horizontal, 16)
            }

            ForEach(decisionTasks) { task in
                decisionTaskCard(task)
            }

            ForEach(activeCandidates) { cand in
                candidateCard(cand)
                    .padding(.horizontal, 16)
            }
        }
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
                LazyVStack(alignment: .leading, spacing: 10) {
                    sectionHeader(
                        title: "进行中",
                        count: runningTasks.count,
                        dotColor: VeecoPalette.info,
                        isLiveDot: true
                    )
                    .padding(.horizontal, 16)

                    ForEach(runningTasks) { task in
                        runningTaskCard(task)
                    }
                }
            }

            if !pausedTasks.isEmpty {
                LazyVStack(alignment: .leading, spacing: 10) {
                    sectionHeader(
                        title: "已暂停",
                        count: pausedTasks.count,
                        dotColor: nil
                    )
                    .padding(.horizontal, 16)

                    ForEach(pausedTasks) { task in
                        runningTaskCard(task)
                    }
                }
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
            VeecoCard {
                VStack(alignment: .leading, spacing: 7) {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        if task.isExecutingNow {
                            LivePulseDot(color: VeecoPalette.info, size: 6)
                                .alignmentGuide(.firstTextBaseline) { d in d[VerticalAlignment.center] + 3 }
                        }
                        if task.isPinned {
                            Image(systemName: "pin.fill")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                        Text(title)
                            .font(.callout.weight(.medium))
                            .foregroundStyle(.primary)
                            .lineLimit(2)
                        Spacer(minLength: 8)
                        if task.sortTimestamp > 0 {
                            Text(TextClean.relativeTime(from: task.sortTimestamp))
                                .font(.caption.monospacedDigit())
                                .foregroundStyle(.secondary)
                                .layoutPriority(1)
                        }
                    }

                    if let detail {
                        Text(detail)
                            .foregroundStyle(VeecoPalette.proseSubInk)
                            .font(.system(size: summarySize))
                            .lineLimit(2)
                    }

                    HStack(spacing: 6) {
                        if task.status == "queued" {
                            Text(task.statusDisplayText)
                                .font(.caption.weight(.semibold))
                                .foregroundStyle(task.statusTone.color)
                            Text("·")
                        }
                        Text(store.lineName(for: task.line))
                            .lineLimit(1)
                        Text("·")
                        Text(TextClean.agentDisplayName(task.agent))
                            .lineLimit(1)
                        Spacer(minLength: 6)
                        if let tr = task.track, tr.subtasksTotal > 0 {
                            Text("步骤 \(tr.subtasksDone)/\(tr.subtasksTotal)")
                                .font(.caption.monospacedDigit())
                                .foregroundStyle(.secondary)
                        }
                        if !task.queuedMessages.isEmpty {
                            Text("\(task.queuedMessages.count) 条待续")
                                .font(.caption.weight(.medium))
                                .foregroundStyle(VeecoPalette.info)
                        }
                    }
                    .foregroundStyle(.secondary)
                    .font(.footnote)
                    .lineLimit(1)
                }
                .multilineTextAlignment(.leading)
            }
            .contentShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
        }
        .buttonStyle(BoardLinkStyle())
        .padding(.horizontal, 16)
        .modifier(swipeActions(task, includeComplete: false))
        .transition(.asymmetric(insertion: .opacity, removal: .opacity.combined(with: .move(edge: .trailing))))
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

        LazyVStack(alignment: .leading, spacing: 10) {
            if !allDone.isEmpty {
                deliveredFilterPills(
                    allCount: allDone.count,
                    unackedCount: unackedCount,
                    artifactCount: artifactCount
                )
                .padding(.horizontal, 16)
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
                .padding(.horizontal, 16)
            } else {
                ForEach(visibleSlice) { task in
                    DeliveryTaskCardView(
                        task: task,
                        isBusyAck: busyAckIDs.contains(task.id)
                    ) {
                        ackDelivery(task)
                    }
                    .padding(.horizontal, 16)
                    .modifier(swipeActions(task, includeComplete: false))
                    .transition(.asymmetric(insertion: .opacity, removal: .opacity.combined(with: .move(edge: .trailing))))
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
                    .padding(.horizontal, 16)
                    .padding(.top, 4)
                }
            }
        }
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
            LazyVStack(alignment: .leading, spacing: 10) {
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
        .padding(.horizontal, 16)
        .modifier(swipeActions(task, includeComplete: false))
        .transition(.asymmetric(insertion: .opacity, removal: .opacity.combined(with: .move(edge: .trailing))))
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

    private func swipeActions(_ task: TaskSummary, includeComplete: Bool = false) -> TaskSwipeActions {
        TaskSwipeActions(
            task: task,
            includeComplete: includeComplete,
            openID: $openTaskID,
            onComplete: { ackDelivery(task) },
            onDelete: { deleteTarget = task }
        )
    }

    private func ackDelivery(_ task: TaskSummary) {
        guard busyAckIDs.insert(task.id).inserted else { return }
        Task {
            await store.ackTask(task)
            busyAckIDs.remove(task.id)
        }
    }
}

private struct ScrollCloseSwipeModifier: ViewModifier {
    @Binding var openTaskID: String?

    func body(content: Content) -> some View {
        if #available(iOS 18.0, *) {
            content.onScrollPhaseChange { _, newPhase in
                if newPhase == .interacting, openTaskID != nil {
                    openTaskID = nil
                }
            }
        } else {
            content
        }
    }
}

// Only the label keeps its contrast. The link must still cancel navigation during a drag.
struct BoardLinkStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .environment(\.isEnabled, true)
            .opacity(configuration.isPressed ? 0.94 : 1)
    }
}

// ScrollView cards cannot use List.swipeActions. Push the whole card left with zero rebound or stutter.
private struct TaskSwipeActions: ViewModifier {
    @Environment(WorkbenchStore.self) private var store
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.colorScheme) private var colorScheme
    let task: TaskSummary
    let includeComplete: Bool
    @Binding var openID: String?
    let onComplete: () -> Void
    let onDelete: () -> Void

    @State private var offset: CGFloat = 0
    @State private var dragStartOffset: CGFloat = 0
    @State private var isDragging = false

    private var showComplete: Bool {
        includeComplete && task.isUnackedDelivery
    }

    private var canArchive: Bool {
        !showComplete && !task.isRunning && task.status != "remote"
    }

    private var actionCount: Int {
        2 + (showComplete ? 1 : 0) + (canArchive ? 1 : 0)
    }

    private var actionWidth: CGFloat {
        let buttonsWidth = CGFloat(actionCount) * 44 + CGFloat(max(0, actionCount - 1)) * 6
        return buttonsWidth + 10
    }

    private var settleMotion: Animation? {
        reduceMotion ? nil : .snappy(duration: 0.18, extraBounce: 0)
    }

    func body(content: Content) -> some View {
        let open = openID == task.id
        let width = actionWidth
        let reveal = max(0, -offset)
        let progress = min(1, reveal / max(1, width))

        ZStack(alignment: .trailing) {
            if open || reveal > 0.5 {
                HStack(spacing: 6) {
                    if showComplete {
                        action("完成验收", .done, VeecoPalette.ok, perform: onComplete)
                    }
                    action(task.isPinned ? "取消置顶" : "置顶", task.isPinned ? .unpin : .pin, VeecoPalette.info) {
                        Task { await store.togglePin(kind: "task", id: task.id, currentlyPinned: task.isPinned) }
                    }
                    if canArchive {
                        action("归档", .archive, VeecoPalette.proseSubInk, isNeutral: true) {
                            Task { await store.toggleArchive(kind: "task", id: task.id, currentlyArchived: false) }
                        }
                    }
                    action("删除", .delete, VeecoPalette.danger, perform: onDelete)
                }
                .padding(.trailing, 16)
                .opacity(min(1, reveal / 22))
                .scaleEffect(0.88 + 0.12 * progress, anchor: .trailing)
                .allowsHitTesting(open && !isDragging)
                .accessibilityHidden(!open)
            }

            content
                .allowsHitTesting(!open && !isDragging)
                .overlay {
                    if open {
                        Color.clear
                            .contentShape(Rectangle())
                            .onTapGesture {
                                openID = nil
                            }
                    }
                }
                .offset(x: offset)
        }
        .contentShape(Rectangle())
        .modifier(
            SwipeGestureBridge(
                isOpen: open,
                onBegan: handleDragBegan,
                onChanged: { tx in handleDragChanged(tx, width: width) },
                onEnded: { vx in handleDragEnded(velocityX: vx, width: width) }
            )
        )
        .onAppear {
            offset = open ? -width : 0
        }
        .onChange(of: openID) { _, newValue in
            let target = (newValue == task.id) ? -width : 0
            if !isDragging && abs(offset - target) > 0.5 {
                withAnimation(settleMotion) {
                    offset = target
                }
            }
        }
        .accessibilityAction(named: open ? "收起操作" : "显示任务操作") {
            openID = open ? nil : task.id
        }
    }

    private func handleDragBegan() {
        if openID != nil && openID != task.id {
            openID = nil
        }
        dragStartOffset = offset
        isDragging = true
    }

    private func handleDragChanged(_ translationX: CGFloat, width: CGFloat) {
        let raw = dragStartOffset + translationX
        if raw > 0 {
            offset = 0
        } else if raw < -width {
            let over = -raw - width
            offset = -(width + over * 0.22)
        } else {
            offset = raw
        }
    }

    private func handleDragEnded(velocityX: CGFloat, width: CGFloat) {
        let isCurrentlyOpen = openID == task.id
        let threshold = min(42, width * 0.30)
        let shouldOpen: Bool
        if velocityX < -260 {
            shouldOpen = true
        } else if velocityX > 260 {
            shouldOpen = false
        } else if isCurrentlyOpen {
            shouldOpen = offset < -(width - threshold)
        } else {
            shouldOpen = offset < -threshold
        }

        if isCurrentlyOpen != shouldOpen {
            Haptics.selection()
        }
        openID = shouldOpen ? task.id : nil
        withAnimation(settleMotion) {
            offset = shouldOpen ? -width : 0
        }
        DispatchQueue.main.async {
            isDragging = false
        }
    }

    private func action(
        _ title: String,
        _ symbol: BoardGlyph,
        _ color: Color,
        isNeutral: Bool = false,
        perform: @escaping () -> Void
    ) -> some View {
        let fillColor: Color = {
            if isNeutral {
                return Color.primary.opacity(colorScheme == .dark ? 0.14 : 0.08)
            }
            return color.opacity(colorScheme == .dark ? 0.22 : 0.11)
        }()
        return Button {
            openID = nil
            perform()
        } label: {
            symbol.stroke(style: StrokeStyle(lineWidth: 1.75, lineCap: .round, lineJoin: .round))
                .frame(width: 21, height: 21)
                .foregroundStyle(isNeutral ? Color.primary : color)
                .frame(width: 44, height: 44)
                .background(fillColor, in: Circle())
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(title)
    }
}

private struct SwipeGestureBridge: ViewModifier {
    let isOpen: Bool
    let onBegan: () -> Void
    let onChanged: (CGFloat) -> Void
    let onEnded: (CGFloat) -> Void

    @State private var fallbackBegan = false
    @State private var fallbackAxisLock: Bool?

    func body(content: Content) -> some View {
        if #available(iOS 18.0, *) {
            content.gesture(
                HorizontalSwipePanGesture(
                    isOpen: isOpen,
                    onBegan: onBegan,
                    onChanged: onChanged,
                    onEnded: onEnded
                )
            )
        } else {
            content.simultaneousGesture(
                DragGesture(minimumDistance: 12, coordinateSpace: .local)
                    .onChanged { value in
                        let d = value.translation
                        if fallbackAxisLock == nil {
                            let isHoriz = abs(d.width) > abs(d.height) * 1.15 && (isOpen || d.width < 0)
                            fallbackAxisLock = isHoriz
                            if isHoriz {
                                fallbackBegan = true
                                onBegan()
                            }
                        }
                        if fallbackAxisLock == true {
                            onChanged(d.width)
                        }
                    }
                    .onEnded { value in
                        let wasHoriz = fallbackAxisLock == true && fallbackBegan
                        fallbackAxisLock = nil
                        fallbackBegan = false
                        if wasHoriz {
                            onEnded(value.velocity.width)
                        }
                    }
            )
        }
    }
}

@available(iOS 18.0, *)
private struct HorizontalSwipePanGesture: UIGestureRecognizerRepresentable {
    let isOpen: Bool
    let onBegan: () -> Void
    let onChanged: (CGFloat) -> Void
    let onEnded: (CGFloat) -> Void

    @MainActor
    final class Coordinator: NSObject, UIGestureRecognizerDelegate {
        var isOpen: Bool
        init(isOpen: Bool) { self.isOpen = isOpen }

        func gestureRecognizerShouldBegin(_ gestureRecognizer: UIGestureRecognizer) -> Bool {
            guard let pan = gestureRecognizer as? UIPanGestureRecognizer else { return false }
            let v = pan.velocity(in: pan.view)
            guard abs(v.x) > abs(v.y) * 1.15, abs(v.x) > 10 else { return false }
            if !isOpen && v.x > 0 { return false }
            return true
        }

        func gestureRecognizer(
            _ gestureRecognizer: UIGestureRecognizer,
            shouldRecognizeSimultaneouslyWith otherGestureRecognizer: UIGestureRecognizer
        ) -> Bool {
            false
        }
    }

    func makeCoordinator(converter: CoordinateSpaceConverter) -> Coordinator {
        Coordinator(isOpen: isOpen)
    }

    func makeUIGestureRecognizer(context: Context) -> UIPanGestureRecognizer {
        let pan = UIPanGestureRecognizer()
        pan.delegate = context.coordinator
        pan.cancelsTouchesInView = true
        pan.maximumNumberOfTouches = 1
        return pan
    }

    func updateUIGestureRecognizer(_ recognizer: UIPanGestureRecognizer, context: Context) {
        context.coordinator.isOpen = isOpen
    }

    func handleUIGestureRecognizerAction(_ recognizer: UIPanGestureRecognizer, context: Context) {
        let tx = recognizer.translation(in: recognizer.view).x
        let vx = recognizer.velocity(in: recognizer.view).x
        switch recognizer.state {
        case .began:
            onBegan()
        case .changed:
            onChanged(tx)
        case .ended, .cancelled, .failed:
            onEnded(vx)
        default:
            break
        }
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
    var embeddedFill: Color? = nil
    var embeddedBorder: Color? = nil
    @ScaledMetric(relativeTo: .subheadline) private var summarySize: CGFloat = 14

    var body: some View {
        let pct = goal.effectiveProgress
        let isCompleted = pct >= 100 || goal.status.lowercased() == "done"
        let summary = TextClean.markdownPreview(goal.summary, maxLength: 140)

        VeecoCard(borderColor: embeddedBorder, fillColor: embeddedFill) {
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 6) {
                    StatusPill(
                        text: goal.statusDisplayLabel,
                        tone: isCompleted ? .ok : goal.statusTone,
                        showDot: !isCompleted
                    )
                    Text(lineName)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                    Spacer(minLength: 6)
                    if goal.updated > 0 {
                        Text(TextClean.relativeTime(from: goal.updated))
                            .font(.caption.monospacedDigit())
                            .foregroundStyle(.secondary)
                            .layoutPriority(1)
                    }
                }

                Text(goal.title)
                    .font(.callout.weight(.medium))
                    .foregroundStyle(.primary)
                    .lineLimit(3)
                    .multilineTextAlignment(.leading)

                if !summary.isEmpty && summary != goal.title {
                    Text(summary)
                        .font(.system(size: summarySize))
                        .foregroundStyle(.secondary)
                        .lineLimit(2)
                        .multilineTextAlignment(.leading)
                }

                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        Text(goal.totalTasks > 0 ? "已完成 \(goal.doneTasks) / \(goal.totalTasks) 项" : "整体进度")
                        Spacer()
                        Text("\(pct)%")
                            .monospacedDigit()
                            .fontWeight(.medium)
                    }
                    .font(.caption)
                    .foregroundStyle(.secondary)

                    GeometryReader { geo in
                        let ratio = max(0, min(1, CGFloat(pct) / 100.0))
                        ZStack(alignment: .leading) {
                            Capsule()
                                .fill(Color.primary.opacity(0.08))
                            Capsule()
                                .fill(isCompleted ? VeecoPalette.ok : VeecoPalette.info)
                                .frame(width: ratio > 0 ? max(5, geo.size.width * ratio) : 0)
                        }
                    }
                    .frame(height: 5)
                    .accessibilityLabel("整体进度")
                    .accessibilityValue("\(pct)%")
                }
                .padding(.top, 2)
            }
        }
    }
}
