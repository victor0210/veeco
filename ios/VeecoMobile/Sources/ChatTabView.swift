import PhotosUI
import SwiftUI

enum ChatRoute: Hashable {
    case newChat
    case thread(String)
    case task(String)
}

// MARK: - Chat Tab Root: Native Conversation Hub (Zero Bottom Stacking with iOS 26 TabBar)

struct ChatTabView: View {
    @Environment(WorkbenchStore.self) private var store
    @State private var chatPath: [ChatRoute] = []
    @State private var searchText: String = ""
    @State private var showComposeSheet = false
    @State private var showSessionSwitcher = false

    private var activeRoute: ChatRoute? {
        chatPath.last
    }

    private func matchesSearch(_ fields: String...) -> Bool {
        let q = searchText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !q.isEmpty else { return true }
        return fields.contains { $0.localizedCaseInsensitiveContains(q) }
    }

    private var runningTaskSessions: [TaskSummary] {
        store.recentActiveTasks.filter {
            $0.isRunning && matchesSearch($0.title, $0.liveSummary, $0.bodyExcerpt, store.lineName(for: $0.line))
        }
    }

    private var recentTaskSessions: [TaskSummary] {
        let runningIDs = Set(runningTaskSessions.map(\.id))
        return store.recentActiveTasks.filter {
            !runningIDs.contains($0.id)
                && matchesSearch($0.title, $0.deliveryExcerpt, $0.bodyExcerpt, store.lineName(for: $0.line))
        }
    }

    private var filteredThreads: [AgentThreadSummary] {
        store.scopedThreads
            .filter { matchesSearch($0.title, $0.lastExcerpt, store.lineName(for: $0.line)) }
            .sorted { lhs, rhs in
                if (lhs.pinnedAt > 0) != (rhs.pinnedAt > 0) { return lhs.pinnedAt > 0 }
                return max(lhs.updated, lhs.created) > max(rhs.updated, rhs.created)
            }
    }

    var body: some View {
        NavigationStack(path: $chatPath) {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 18) {
                    VeecoSearchBar(text: $searchText, prompt: "搜索任务会话或对话记录")
                        .padding(.horizontal, 16)
                        .padding(.top, 4)

                    quickStartRow
                        .padding(.horizontal, 16)

                    if !runningTaskSessions.isEmpty {
                        runningSessionsSection
                    }

                    if !recentTaskSessions.isEmpty {
                        recentTasksSection
                    }

                    if !filteredThreads.isEmpty {
                        threadsSection
                    }

                    if runningTaskSessions.isEmpty && recentTaskSessions.isEmpty && filteredThreads.isEmpty {
                        emptyHubState
                            .padding(.top, 28)
                    }
                }
                .padding(.bottom, 28)
            }
            .scrollDismissesKeyboard(.interactively)
            .background(VeecoPalette.canvas)
            .navigationTitle("对话")
            .navigationBarTitleDisplayMode(.large)
            .veecoRefreshable {
                await store.pullToRefresh()
            }
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    lineFilterMenu
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        Haptics.light()
                        openRoute(.newChat)
                    } label: {
                        Image(systemName: "square.and.pencil")
                            .font(.body.weight(.medium))
                    }
                    .accessibilityLabel("开启新会话")
                }
            }
            .navigationDestination(for: ChatRoute.self) { route in
                switch route {
                case .newChat:
                    ChatConversationView(
                        threadID: nil,
                        onSwitchRoute: { replaceActiveRoute($0) },
                        onOpenSwitcher: { showSessionSwitcher = true }
                    )
                case .thread(let tid):
                    ChatConversationView(
                        threadID: tid,
                        onSwitchRoute: { replaceActiveRoute($0) },
                        onOpenSwitcher: { showSessionSwitcher = true }
                    )
                    .id("thread-\(tid)")
                case .task(let tid):
                    TaskDetailView(
                        taskID: tid,
                        embeddedInChat: true,
                        onOpenSessionSwitcher: { showSessionSwitcher = true }
                    )
                    .id("task-\(tid)")
                }
            }
        }
        .sheet(isPresented: $showComposeSheet) {
            ComposeTaskSheet()
        }
        .sheet(isPresented: $showSessionSwitcher) {
            SessionSwitcherSheet(activeRoute: activeRoute) { nextRoute in
                showSessionSwitcher = false
                replaceActiveRoute(nextRoute)
            }
            .presentationDetents([.fraction(0.75), .large])
            .presentationDragIndicator(.visible)
        }
        .onChange(of: store.activeChatTaskID) { _, newTaskID in
            if let tid = newTaskID, !tid.isEmpty {
                if chatPath.last != .task(tid) {
                    chatPath = [.task(tid)]
                }
            }
        }
        .onChange(of: chatPath) { _, newPath in
            if newPath.isEmpty {
                store.activeChatTaskID = nil
            }
        }
        #if targetEnvironment(simulator)
        .task {
            let args = ProcessInfo.processInfo.arguments
            if args.contains("--veeco-sim-newchat") {
                try? await Task.sleep(nanoseconds: 250_000_000)
                openRoute(.newChat)
            } else if let idx = args.firstIndex(of: "--veeco-sim-task"), idx + 1 < args.count {
                let tid = args[idx + 1]
                if !tid.isEmpty {
                    try? await Task.sleep(nanoseconds: 250_000_000)
                    openRoute(.task(tid))
                }
            }
            if args.contains("--veeco-sim-switcher") {
                if chatPath.isEmpty {
                    openRoute(.newChat)
                }
                try? await Task.sleep(nanoseconds: 450_000_000)
                showSessionSwitcher = true
            }
        }
        #endif
    }

    // MARK: - Route Transitions

    private func openRoute(_ route: ChatRoute) {
        syncStore(for: route)
        chatPath = [route]
    }

    private func replaceActiveRoute(_ route: ChatRoute) {
        syncStore(for: route)
        chatPath = [route]
    }

    private func syncStore(for route: ChatRoute) {
        switch route {
        case .newChat:
            store.startNewThreadDraft()
        case .thread(let tid):
            store.activeChatTaskID = nil
            if store.activeThreadID != tid {
                Task { await store.loadThread(id: tid) }
            }
        case .task(let tid):
            store.openTaskInChat(id: tid)
        }
    }

    // MARK: - Hub Subviews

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

    private var quickStartRow: some View {
        HStack(spacing: 10) {
            Button {
                Haptics.light()
                openRoute(.newChat)
            } label: {
                HStack(spacing: 12) {
                    VeecoBrandBadge(size: 38, cornerRadius: 11, iconSize: 21)

                    VStack(alignment: .leading, spacing: 2) {
                        Text("开启新会话")
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(.primary)
                        Text("输入需求、附图或直接派工")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                    }

                    Spacer(minLength: 4)

                    Image(systemName: "chevron.right")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(.tertiary)
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 12)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: 16, style: .continuous)
                        .strokeBorder(VeecoPalette.separator, lineWidth: 0.75)
                )
            }
            .buttonStyle(.plain)

            Button {
                Haptics.light()
                showComposeSheet = true
            } label: {
                VStack(spacing: 4) {
                    Image(systemName: "slider.horizontal.3")
                        .font(.system(size: 15, weight: .medium))
                        .foregroundStyle(.primary)
                    Text("表单")
                        .font(.caption2.weight(.medium))
                        .foregroundStyle(.secondary)
                }
                .frame(width: 62, height: 62)
                .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: 16, style: .continuous)
                        .strokeBorder(VeecoPalette.separator, lineWidth: 0.75)
                )
            }
            .buttonStyle(.plain)
            .accessibilityLabel("表单交办")
        }
    }

    private var runningSessionsSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 6) {
                LivePulseDot(color: VeecoPalette.info, size: 7)
                Text("正在推进")
                    .font(.footnote.weight(.semibold))
                    .foregroundStyle(.secondary)
                Text("\(runningTaskSessions.count)")
                    .font(.caption2.weight(.semibold).monospacedDigit())
                    .foregroundStyle(VeecoPalette.info)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 1.5)
                    .background(VeecoPalette.info.opacity(0.12), in: Capsule())
            }
            .padding(.horizontal, 20)

            VStack(spacing: 0) {
                ForEach(Array(runningTaskSessions.enumerated()), id: \.element.id) { idx, task in
                    taskSessionRow(task)
                    if idx < runningTaskSessions.count - 1 {
                        Divider().padding(.leading, 56)
                    }
                }
            }
            .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 16, style: .continuous)
                    .strokeBorder(VeecoPalette.info.opacity(0.26), lineWidth: 0.85)
            )
            .padding(.horizontal, 16)
        }
    }

    private var recentTasksSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("最近任务会话")
                    .font(.footnote.weight(.semibold))
                    .foregroundStyle(.secondary)
                Spacer()
                Text("\(recentTaskSessions.count)")
                    .font(.caption2.monospacedDigit())
                    .foregroundStyle(.tertiary)
            }
            .padding(.horizontal, 20)

            VStack(spacing: 0) {
                let items = Array(recentTaskSessions.prefix(24))
                ForEach(Array(items.enumerated()), id: \.element.id) { idx, task in
                    taskSessionRow(task)
                    if idx < items.count - 1 {
                        Divider().padding(.leading, 56)
                    }
                }
            }
            .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 16, style: .continuous)
                    .strokeBorder(VeecoPalette.separator, lineWidth: 0.75)
            )
            .padding(.horizontal, 16)
        }
    }

    private var threadsSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("对话助手记录")
                    .font(.footnote.weight(.semibold))
                    .foregroundStyle(.secondary)
                Spacer()
                Text("\(filteredThreads.count)")
                    .font(.caption2.monospacedDigit())
                    .foregroundStyle(.tertiary)
            }
            .padding(.horizontal, 20)

            VStack(spacing: 0) {
                let items = Array(filteredThreads.prefix(16))
                ForEach(Array(items.enumerated()), id: \.element.id) { idx, thread in
                    threadSessionRow(thread)
                    if idx < items.count - 1 {
                        Divider().padding(.leading, 56)
                    }
                }
            }
            .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 16, style: .continuous)
                    .strokeBorder(VeecoPalette.separator, lineWidth: 0.75)
            )
            .padding(.horizontal, 16)
        }
    }

    private func taskSessionRow(_ task: TaskSummary) -> some View {
        let previewText: String = {
            if task.isRunning && !task.liveSummary.isEmpty {
                return task.liveSummary
            }
            return task.cleanDeliveryPreview
        }()

        return Button {
            Haptics.light()
            openRoute(.task(task.id))
        } label: {
            HStack(alignment: .top, spacing: 12) {
                TaskStatusIconView(task: task, style: .circleBadge(size: 32, iconSize: 14))
                    .padding(.top, 2)

                VStack(alignment: .leading, spacing: 4) {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Text(task.title)
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(.primary)
                            .lineLimit(2)
                            .multilineTextAlignment(.leading)

                        Spacer(minLength: 4)

                        if task.isPinned {
                            Image(systemName: "pin.fill")
                                .font(.caption2)
                                .foregroundStyle(.tertiary)
                        }

                        if task.sortTimestamp > 0 {
                            Text(TextClean.relativeTime(from: task.sortTimestamp))
                                .font(.caption2)
                                .foregroundStyle(.tertiary)
                                .lineLimit(1)
                        }
                    }

                    if !previewText.isEmpty {
                        Text(previewText)
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                            .multilineTextAlignment(.leading)
                    }

                    HStack(spacing: 6) {
                        Text(store.lineName(for: task.line))
                            .font(.caption2.weight(.medium))
                            .foregroundStyle(.secondary)
                            .padding(.horizontal, 6)
                            .padding(.vertical, 2)
                            .background(Color.primary.opacity(0.055), in: Capsule())

                        if task.isRunning || task.needsDecision || task.isUnackedDelivery {
                            Text(task.statusDisplayText)
                                .font(.caption2.weight(.semibold))
                                .foregroundStyle(task.statusTone.color)
                        }

                        if task.artifactsCount > 0 {
                            HStack(spacing: 2.5) {
                                Image(systemName: "folder")
                                    .font(.system(size: 9.5, weight: .medium))
                                Text("\(task.artifactsCount)")
                                    .font(.caption2.monospacedDigit())
                            }
                            .foregroundStyle(.secondary)
                        }

                        if task.turnsCount > 1 {
                            Text("\(task.turnsCount) 轮")
                                .font(.caption2.monospacedDigit())
                                .foregroundStyle(.tertiary)
                        }
                    }
                    .padding(.top, 1)
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .contextMenu {
            Button {
                Task { await store.togglePin(kind: "task", id: task.id, currentlyPinned: task.isPinned) }
            } label: {
                Label(task.isPinned ? "取消置顶" : "置顶会话", systemImage: task.isPinned ? "pin.slash" : "pin")
            }

            if task.isUnackedDelivery {
                Button {
                    Task { await store.ackTask(task) }
                } label: {
                    Label("验收通过", systemImage: "checkmark.circle")
                }
            }

            Button(role: .destructive) {
                Task { await store.toggleArchive(kind: "task", id: task.id, currentlyArchived: task.isArchived) }
            } label: {
                Label("归档", systemImage: "archivebox")
            }
        }
    }

    private func threadSessionRow(_ thread: AgentThreadSummary) -> some View {
        let preview = TextClean.markdownPreview(thread.lastExcerpt, maxLength: 90)
        let ts = max(thread.updated, thread.created)

        return Button {
            Haptics.light()
            openRoute(.thread(thread.id))
        } label: {
            HStack(alignment: .top, spacing: 12) {
                ZStack {
                    Circle()
                        .fill(Color.primary.opacity(0.06))
                        .frame(width: 32, height: 32)
                    Image(systemName: "bubble.left")
                        .font(.system(size: 13.5, weight: .medium))
                        .foregroundStyle(.secondary)
                }
                .padding(.top, 2)

                VStack(alignment: .leading, spacing: 4) {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Text(thread.title)
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(.primary)
                            .lineLimit(2)
                            .multilineTextAlignment(.leading)

                        Spacer(minLength: 4)

                        if ts > 0 {
                            Text(TextClean.relativeTime(from: ts))
                                .font(.caption2)
                                .foregroundStyle(.tertiary)
                                .lineLimit(1)
                        }
                    }

                    if !preview.isEmpty {
                        Text(preview)
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                    }

                    HStack(spacing: 6) {
                        if !thread.line.isEmpty {
                            Text(store.lineName(for: thread.line))
                                .font(.caption2.weight(.medium))
                                .foregroundStyle(.secondary)
                                .padding(.horizontal, 6)
                                .padding(.vertical, 2)
                                .background(Color.primary.opacity(0.055), in: Capsule())
                        }
                        if thread.msgCount > 0 {
                            Text("\(thread.msgCount) 条消息")
                                .font(.caption2.monospacedDigit())
                                .foregroundStyle(.tertiary)
                        }
                    }
                    .padding(.top, 1)
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }

    private var emptyHubState: some View {
        ContentUnavailableView {
            Label(
                searchText.isEmpty ? "还没有会话记录" : "没有匹配的会话",
                systemImage: searchText.isEmpty ? "bubble.left.and.bubble.right" : "magnifyingglass"
            )
        } description: {
            Text(searchText.isEmpty ? "点击上方「开启新会话」，直接发需求给 Mac 工作台执行。" : "换个关键词或切换左上角项目筛选再试试。")
        } actions: {
            if searchText.isEmpty {
                PrimaryCapsuleButton(title: "开启新会话", systemImage: "square.and.pencil") {
                    openRoute(.newChat)
                }
            }
        }
    }
}

// MARK: - High-Contrast Native Session Switcher Sheet (Replaces Unreadable Translucent Menu)

struct SessionSwitcherSheet: View {
    let activeRoute: ChatRoute?
    let onSelect: (ChatRoute) -> Void

    @Environment(WorkbenchStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    @State private var query: String = ""

    private func matches(_ fields: String...) -> Bool {
        let q = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !q.isEmpty else { return true }
        return fields.contains { $0.localizedCaseInsensitiveContains(q) }
    }

    private var filteredTasks: [TaskSummary] {
        store.recentActiveTasks.filter {
            matches($0.title, $0.deliveryExcerpt, $0.bodyExcerpt, store.lineName(for: $0.line))
        }
    }

    private var filteredThreads: [AgentThreadSummary] {
        store.scopedThreads
            .filter { matches($0.title, $0.lastExcerpt, store.lineName(for: $0.line)) }
            .sorted { max($0.updated, $0.created) > max($1.updated, $1.created) }
    }

    var body: some View {
        NavigationStack {
            List {
                Section {
                    Button {
                        Haptics.selection()
                        onSelect(.newChat)
                    } label: {
                        HStack(spacing: 12) {
                            ZStack {
                                RoundedRectangle(cornerRadius: 9, style: .continuous)
                                    .fill(Color(.label))
                                    .frame(width: 30, height: 30)
                                Image(systemName: "plus")
                                    .font(.system(size: 14, weight: .bold))
                                    .foregroundStyle(Color(.systemBackground))
                            }
                            VStack(alignment: .leading, spacing: 2) {
                                Text("开启新会话")
                                    .font(.subheadline.weight(.semibold))
                                    .foregroundStyle(.primary)
                                Text("发起新任务或开启空白对话")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                            Spacer()
                            if activeRoute == .newChat {
                                Image(systemName: "checkmark")
                                    .font(.footnote.weight(.bold))
                                    .foregroundStyle(VeecoPalette.info)
                            }
                        }
                        .padding(.vertical, 2)
                    }
                    .buttonStyle(.plain)
                }

                if !filteredTasks.isEmpty {
                    Section("最近任务会话") {
                        ForEach(filteredTasks.prefix(24)) { task in
                            let isCurrent = activeRoute == .task(task.id)
                            Button {
                                Haptics.selection()
                                onSelect(.task(task.id))
                            } label: {
                                HStack(alignment: .top, spacing: 11) {
                                    TaskStatusIconView(task: task, style: .plain(size: 22, iconSize: 15))
                                        .padding(.top, 2)

                                    VStack(alignment: .leading, spacing: 4) {
                                        Text(task.title)
                                            .font(.subheadline.weight(isCurrent ? .bold : .medium))
                                            .foregroundStyle(.primary)
                                            .lineLimit(2)
                                            .multilineTextAlignment(.leading)

                                        HStack(spacing: 6) {
                                            Text(store.lineName(for: task.line))
                                                .foregroundStyle(.secondary)
                                            Text("·")
                                                .foregroundStyle(.quaternary)
                                            Text(task.statusDisplayText)
                                                .foregroundStyle(
                                                    (task.isRunning || task.needsDecision || task.isUnackedDelivery)
                                                        ? task.statusTone.color
                                                        : .secondary
                                                )
                                            if task.artifactsCount > 0 {
                                                Text("·")
                                                    .foregroundStyle(.quaternary)
                                                HStack(spacing: 2.5) {
                                                    Image(systemName: "folder")
                                                        .font(.system(size: 10, weight: .medium))
                                                    Text("\(task.artifactsCount)")
                                                        .monospacedDigit()
                                                }
                                                .foregroundStyle(.secondary)
                                            }
                                            if task.sortTimestamp > 0 {
                                                Spacer(minLength: 4)
                                                Text(TextClean.relativeTime(from: task.sortTimestamp))
                                                    .foregroundStyle(.tertiary)
                                            }
                                        }
                                        .font(.caption)
                                    }

                                    if isCurrent {
                                        Image(systemName: "checkmark")
                                            .font(.footnote.weight(.bold))
                                            .foregroundStyle(VeecoPalette.info)
                                            .padding(.top, 3)
                                    }
                                }
                                .padding(.vertical, 3)
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }

                if !filteredThreads.isEmpty {
                    Section("对话助手记录") {
                        ForEach(filteredThreads.prefix(16)) { th in
                            let isCurrent = activeRoute == .thread(th.id)
                            let ts = max(th.updated, th.created)
                            Button {
                                Haptics.selection()
                                onSelect(.thread(th.id))
                            } label: {
                                HStack(alignment: .top, spacing: 11) {
                                    Image(systemName: "bubble.left")
                                        .font(.system(size: 14, weight: .medium))
                                        .foregroundStyle(.secondary)
                                        .frame(width: 22)
                                        .padding(.top, 2)

                                    VStack(alignment: .leading, spacing: 4) {
                                        Text(th.title)
                                            .font(.subheadline.weight(isCurrent ? .bold : .medium))
                                            .foregroundStyle(.primary)
                                            .lineLimit(2)
                                            .multilineTextAlignment(.leading)

                                        HStack(spacing: 6) {
                                            if !th.line.isEmpty {
                                                Text(store.lineName(for: th.line))
                                            }
                                            if th.msgCount > 0 {
                                                if !th.line.isEmpty { Text("·").foregroundStyle(.quaternary) }
                                                Text("\(th.msgCount) 条消息")
                                            }
                                            if ts > 0 {
                                                Spacer(minLength: 4)
                                                Text(TextClean.relativeTime(from: ts))
                                                    .foregroundStyle(.tertiary)
                                            }
                                        }
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                    }

                                    if isCurrent {
                                        Image(systemName: "checkmark")
                                            .font(.footnote.weight(.bold))
                                            .foregroundStyle(VeecoPalette.info)
                                            .padding(.top, 3)
                                    }
                                }
                                .padding(.vertical, 3)
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }

                if filteredTasks.isEmpty && filteredThreads.isEmpty && !query.isEmpty {
                    Section {
                        ContentUnavailableView.search(text: query)
                    }
                }
            }
            .listStyle(.insetGrouped)
            .scrollContentBackground(.hidden)
            .background(VeecoPalette.canvas)
            .navigationTitle("切换会话")
            .navigationBarTitleDisplayMode(.inline)
            .searchable(
                text: $query,
                placement: .navigationBarDrawer(displayMode: .always),
                prompt: "搜索任务会话或对话"
            )
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("关闭") {
                        dismiss()
                    }
                    .fontWeight(.semibold)
                }
            }
        }
    }
}

// MARK: - Pushed Full-Screen Chat / New Session View (TabBar Hidden -> Zero Bottom Stacking)

struct ChatConversationView: View {
    let threadID: String?
    let onSwitchRoute: (ChatRoute) -> Void
    let onOpenSwitcher: () -> Void

    @Environment(WorkbenchStore.self) private var store
    @State private var draftText: String = ""
    @State private var selectedAgent: String = ""
    @State private var selectedModelParams = ModelParams()
    @State private var execMode: NewChatExecMode = .turbo
    @State private var chatLineID: String = ""
    @State private var showComposeSheet = false
    @State private var selectedPhotos: [PhotosPickerItem] = []
    @State private var pendingAttachments: [UploadedAttachment] = []
    @State private var uploadingItems: [UploadingPhotoItem] = []
    @State private var isUploadingAttachments = false
    @State private var isDispatchingTask = false
    @State private var visibleMessageLimit: Int = 40
    @FocusState private var isComposerFocused: Bool

    enum NewChatExecMode: String, CaseIterable, Identifiable {
        case turbo
        case plan
        case review
        case sandbox

        var id: String { rawValue }

        var title: String {
            switch self {
            case .turbo: return "自动推进"
            case .plan: return "先规划确认"
            case .review: return "先存待确认"
            case .sandbox: return "沙盒只读"
            }
        }

        var shortTitle: String {
            switch self {
            case .turbo: return "自动"
            case .plan: return "先规划"
            case .review: return "待确认"
            case .sandbox: return "只读"
            }
        }

        var symbol: String {
            switch self {
            case .turbo: return "bolt.fill"
            case .plan: return "list.clipboard"
            case .review: return "hand.raised"
            case .sandbox: return "lock.shield"
            }
        }
    }

    private var effectiveLineID: String {
        if !chatLineID.isEmpty { return chatLineID }
        if let tLine = store.activeThread?.line, !tLine.isEmpty { return tLine }
        return store.defaultLineID
    }

    private var effectiveAgent: String {
        selectedAgent.isEmpty ? store.defaultAgent(forLine: effectiveLineID) : selectedAgent
    }

    private var isInExistingThread: Bool {
        store.activeThread != nil && !(store.activeThread?.messages.isEmpty ?? true)
    }

    private var headerTitle: String {
        if let th = store.activeThread, !th.title.isEmpty { return th.title }
        return "新会话"
    }

    private var quickPrompts: [(icon: String, text: String)] {
        var list: [(String, String)] = []
        let blockedCount = store.scopedTasks.filter { !$0.isArchived && $0.isBlocked }.count
        if blockedCount > 0 {
            list.append(("exclamationmark.triangle", "排查当前 \(blockedCount) 项停靠任务并给处理建议"))
        }
        list.append(("checklist", "梳理本周待确认与待验收事项"))
        list.append(("doc.text", "帮我起草一项新任务并整理验收标准"))
        list.append(("cpu", "核对本机 Agent 引擎与工作台状态"))
        return Array(list.prefix(3))
    }

    var body: some View {
        VStack(spacing: 0) {
            if let thread = store.activeThread, !thread.messages.isEmpty {
                conversationStream(thread)
            } else if store.isLoadingThread {
                Spacer()
                ProgressView("加载对话中…")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                Spacer()
            } else {
                emptyChatCanvas
            }

            composerBar
        }
        .background(Color(.systemBackground))
        .navigationBarTitleDisplayMode(.inline)
        .toolbar(.hidden, for: .tabBar)
        .toolbar {
            ToolbarItem(placement: .principal) {
                Button {
                    Haptics.light()
                    isComposerFocused = false
                    KeyboardHelper.dismiss()
                    onOpenSwitcher()
                } label: {
                    HStack(spacing: 4) {
                        Text(headerTitle)
                            .font(.headline)
                            .foregroundStyle(.primary)
                            .lineLimit(1)
                        Image(systemName: "chevron.down")
                            .font(.caption2.weight(.semibold))
                            .foregroundStyle(.secondary)
                    }
                    .padding(.horizontal, 8)
                    .padding(.vertical, 4)
                    .frame(maxWidth: 200)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("切换会话")
            }

            ToolbarItem(placement: .topBarTrailing) {
                if isInExistingThread {
                    Button {
                        Haptics.light()
                        isComposerFocused = false
                        KeyboardHelper.dismiss()
                        onSwitchRoute(.newChat)
                    } label: {
                        Image(systemName: "square.and.pencil")
                            .font(.body.weight(.medium))
                    }
                    .accessibilityLabel("开启新会话")
                } else {
                    Button {
                        Haptics.light()
                        isComposerFocused = false
                        KeyboardHelper.dismiss()
                        showComposeSheet = true
                    } label: {
                        Image(systemName: "slider.horizontal.3")
                            .font(.body.weight(.medium))
                    }
                    .accessibilityLabel("表单交办")
                }
            }
        }
        .sheet(isPresented: $showComposeSheet) {
            ComposeTaskSheet()
        }
        .task(id: threadID) {
            visibleMessageLimit = 40
            if let tid = threadID, !tid.isEmpty {
                if store.activeThreadID != tid || store.activeThread == nil {
                    await store.loadThread(id: tid)
                }
            } else {
                store.startNewThreadDraft()
            }
            #if targetEnvironment(simulator)
            let args = ProcessInfo.processInfo.arguments
            if let idx = args.firstIndex(of: "--veeco-sim-draft"), idx + 1 < args.count {
                draftText = args[idx + 1]
            }
            if args.contains("--veeco-sim-focus") {
                try? await Task.sleep(nanoseconds: 450_000_000)
                isComposerFocused = true
            }
            #endif
        }
    }

    // MARK: - Empty New Chat Canvas

    private var emptyChatCanvas: some View {
        ScrollView {
            VStack(spacing: 24) {
                Spacer(minLength: 48)

                VStack(spacing: 12) {
                    VeecoBrandMark(size: 44)

                    Text("新会话")
                        .font(.title2.weight(.bold))
                        .foregroundStyle(.primary)

                    Text(
                        effectiveAgent == "chat"
                            ? "轻量对话起草任务、接入知识库或查询工作台状态。"
                            : "直接输入需求或附图，发送即由 \(TextClean.agentDisplayName(effectiveAgent)) 在 Mac 工作台执行并实时回传。"
                    )
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
                    .padding(.horizontal, 28)
                }

                VStack(spacing: 8) {
                    ForEach(quickPrompts, id: \.text) { prompt in
                        Button {
                            Haptics.light()
                            draftText = prompt.text
                            sendCurrentDraft()
                        } label: {
                            HStack(spacing: 12) {
                                Image(systemName: prompt.icon)
                                    .font(.subheadline.weight(.medium))
                                    .foregroundStyle(.secondary)
                                    .frame(width: 22)
                                Text(prompt.text)
                                    .font(.subheadline)
                                    .foregroundStyle(.primary)
                                    .lineLimit(1)
                                Spacer()
                                Image(systemName: "arrow.up.right")
                                    .font(.caption.weight(.medium))
                                    .foregroundStyle(.tertiary)
                            }
                            .padding(.horizontal, 14)
                            .padding(.vertical, 12)
                            .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                            .overlay(
                                RoundedRectangle(cornerRadius: 14, style: .continuous)
                                    .strokeBorder(VeecoPalette.separator, lineWidth: 0.75)
                            )
                        }
                        .buttonStyle(.plain)
                    }
                }
                .padding(.horizontal, 16)
                .padding(.top, 10)
            }
            .frame(maxWidth: .infinity)
        }
        .scrollDismissesKeyboard(.interactively)
        .dismissKeyboardOnTap()
    }

    // MARK: - Conversation Stream (Agent Thread)

    private func conversationStream(_ thread: AgentThreadDetail) -> some View {
        let hiddenMessagesCount = max(0, thread.messages.count - visibleMessageLimit)
        let visibleMessages = hiddenMessagesCount > 0
            ? Array(thread.messages.suffix(visibleMessageLimit))
            : thread.messages
        let threadGalleryImages: [GalleryImageItem] = {
            var seen = Set<String>()
            var result: [GalleryImageItem] = []
            for msg in thread.messages {
                for att in msg.attachments where att.isImage && seen.insert(att.id).inserted {
                    result.append(GalleryImageItem(id: att.id, title: att.filename, path: att.resolvedPath))
                }
            }
            return result
        }()

        return ScrollViewReader { proxy in
            ScrollView {
                // Non-lazy VStack prevents variable-height Markdown virtualization jitter & bottom bounce loop.
                VStack(alignment: .leading, spacing: 18) {
                    if hiddenMessagesCount > 0 {
                        Button {
                            Haptics.light()
                            visibleMessageLimit += 40
                        } label: {
                            HStack(spacing: 6) {
                                Image(systemName: "clock.arrow.circlepath")
                                    .font(.caption.weight(.medium))
                                Text("展开更早的 \(hiddenMessagesCount) 条消息")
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

                    ForEach(visibleMessages) { msg in
                        messageRow(msg, galleryImages: threadGalleryImages)
                            .id(msg.id)
                    }

                    if store.isSendingChat {
                        HStack(spacing: 8) {
                            ProgressView()
                                .controlSize(.small)
                            Text("\(TextClean.agentDisplayName(effectiveAgent == "auto" ? "chat" : effectiveAgent)) 思考与整理中…")
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                        }
                        .padding(.horizontal, 16)
                        .id("sending-indicator")
                    }

                    Color.clear
                        .frame(height: 1)
                        .id("chat-bottom-anchor")
                }
                .padding(.vertical, 16)
            }
            .id(thread.id)
            .initialBottomScrollAnchor()
            .scrollDismissesKeyboard(.interactively)
            .dismissKeyboardOnTap()
            .onAppear {
                if #unavailable(iOS 18.0) {
                    proxy.scrollTo("chat-bottom-anchor", anchor: .bottom)
                }
            }
            .onChange(of: thread.messages.count) { oldCount, newCount in
                guard newCount > oldCount else { return }
                withAnimation(.easeOut(duration: 0.2)) {
                    proxy.scrollTo("chat-bottom-anchor", anchor: .bottom)
                }
            }
            .onChange(of: store.isSendingChat) { _, sending in
                if sending {
                    withAnimation(.easeOut(duration: 0.2)) {
                        proxy.scrollTo("chat-bottom-anchor", anchor: .bottom)
                    }
                }
            }
            .onChange(of: isComposerFocused) { _, focused in
                if focused {
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.12) {
                        withAnimation(.easeOut(duration: 0.2)) {
                            proxy.scrollTo("chat-bottom-anchor", anchor: .bottom)
                        }
                    }
                }
            }
        }
    }

    @ViewBuilder
    private func messageRow(_ msg: AgentMessage, galleryImages: [GalleryImageItem]) -> some View {
        if msg.role == "user" {
            let visibleText = TextClean.cleanUserDisplayText(msg.content, hasAttachments: !msg.attachments.isEmpty)
            VStack(alignment: .trailing, spacing: 6) {
                if !msg.attachments.isEmpty {
                    HStack {
                        Spacer(minLength: 48)
                        MessageAttachmentsView(
                            attachments: msg.attachments,
                            alignRight: true,
                            galleryImages: galleryImages
                        )
                    }
                }
                if !visibleText.isEmpty {
                    HStack {
                        Spacer(minLength: 48)
                        Text(visibleText)
                            .font(.body)
                            .foregroundStyle(.primary)
                            .padding(.horizontal, 14)
                            .padding(.vertical, 10)
                            .background(Color.primary.opacity(0.08), in: RoundedRectangle(cornerRadius: 18, style: .continuous))
                            .textSelection(.enabled)
                    }
                }
            }
            .padding(.horizontal, 16)
        } else {
            VStack(alignment: .leading, spacing: 10) {
                if !msg.content.isEmpty {
                    MarkdownContentView(markdown: msg.content)
                        .equatable()
                }

                if !msg.cards.isEmpty {
                    VStack(spacing: 10) {
                        ForEach(msg.cards) { card in
                            inlineCardView(card)
                        }
                    }
                }

                HStack(spacing: 8) {
                    if !msg.model.isEmpty {
                        Text(msg.model)
                    } else if !msg.runtime.isEmpty {
                        Text(msg.runtime)
                    }
                    if msg.created > 0 {
                        Text("·")
                        Text(TextClean.relativeTime(from: msg.created))
                    }
                    Spacer()
                    Button {
                        UIPasteboard.general.string = msg.content
                        Haptics.light()
                        store.showToast("已复制回复内容")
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
            .padding(.horizontal, 16)
        }
    }

    @ViewBuilder
    private func inlineCardView(_ card: AgentInlineCard) -> some View {
        let isProposal = card.kind.contains("proposal")
        let proposal = store.state.agentProposals[card.proposalId]

        if isProposal {
            if let proposal, proposal.isDismissed {
                HStack(spacing: 6) {
                    Image(systemName: "minus.circle")
                        .font(.caption)
                    Text("已取消该\(proposal.kindBadgeTitle)提案")
                        .font(.caption)
                }
                .foregroundStyle(.secondary)
                .padding(.horizontal, 12)
                .padding(.vertical, 8)
                .background(VeecoPalette.surface, in: Capsule())
                .overlay(Capsule().strokeBorder(VeecoPalette.separator, lineWidth: 0.7))
            } else {
                let isConfirmed = proposal?.isConfirmed ?? (card.status == "confirmed" || card.status == "done")
                let cardTitle = {
                    if let t = proposal?.displayTitle, !t.isEmpty { return t }
                    return card.title.isEmpty ? "待确认提案" : card.title
                }()
                let cardSubtitle = {
                    if let s = proposal?.displaySubtitle, !s.isEmpty { return s }
                    return card.summary
                }()
                let cardLine = {
                    if let l = proposal?.effectiveLine, !l.isEmpty { return l }
                    return card.line
                }()
                let badgeLabel = isConfirmed
                    ? "已确认"
                    : (proposal?.kindBadgeTitle ?? "待确认提案")
                let confirmLabel = proposal?.confirmButtonTitle ?? "确认并派工"

                VeecoCard(borderColor: isConfirmed ? VeecoPalette.ok.opacity(0.32) : VeecoPalette.info.opacity(0.3)) {
                    VStack(alignment: .leading, spacing: 8) {
                        HStack {
                            StatusPill(
                                text: badgeLabel,
                                tone: isConfirmed ? .ok : .info,
                                showDot: !isConfirmed
                            )
                            Spacer()
                            if !cardLine.isEmpty {
                                Text(store.lineName(for: cardLine))
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                        }

                        Text(cardTitle)
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(.primary)

                        if !cardSubtitle.isEmpty {
                            Text(TextClean.markdownPreview(cardSubtitle, maxLength: 140))
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                                .lineLimit(3)
                        }

                        if !isConfirmed && !card.proposalId.isEmpty {
                            HStack(spacing: 10) {
                                Spacer()
                                SecondaryCapsuleButton(title: "取消") {
                                    Task { await store.dismissProposal(id: card.proposalId) }
                                }
                                PrimaryCapsuleButton(title: confirmLabel, systemImage: "checkmark") {
                                    Task { await store.confirmProposal(id: card.proposalId) }
                                }
                            }
                            .padding(.top, 2)
                        }
                    }
                }
            }
        } else if card.kind == "task" || card.kind == "deliverable" || card.kind == "exception" || card.kind == "candidate" {
            let linkedTask = store.state.tasks.first(where: { $0.id == card.id || $0.id == card.taskId })
            if let task = linkedTask {
                Button {
                    Haptics.light()
                    onSwitchRoute(.task(task.id))
                } label: {
                    VeecoCard(borderColor: task.statusTone.color.opacity(0.3)) {
                        HStack(spacing: 10) {
                            VStack(alignment: .leading, spacing: 4) {
                                HStack(spacing: 6) {
                                    StatusPill(text: task.statusDisplayText, tone: task.statusTone, showDot: true)
                                    Text(store.lineName(for: task.line))
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                                Text(task.title)
                                    .font(.subheadline.weight(.semibold))
                                    .foregroundStyle(.primary)
                                    .lineLimit(2)
                                    .multilineTextAlignment(.leading)
                            }
                            Spacer()
                            Image(systemName: "chevron.right")
                                .font(.caption.weight(.semibold))
                                .foregroundStyle(.tertiary)
                        }
                    }
                }
                .buttonStyle(.plain)
            } else if let cand = store.state.candidates.first(where: { $0.id == card.id || $0.id == card.candidateId }) {
                VeecoCard(borderColor: VeecoPalette.info.opacity(0.3)) {
                    VStack(alignment: .leading, spacing: 8) {
                        HStack {
                            StatusPill(text: "待确认任务", tone: .info, showDot: true)
                            Spacer()
                            Text(store.lineName(for: cand.line))
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                        Text(cand.title)
                            .font(.subheadline.weight(.semibold))
                        if !cand.body.isEmpty {
                            Text(TextClean.markdownPreview(cand.body, maxLength: 100))
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                                .lineLimit(2)
                        }
                        HStack {
                            Spacer()
                            SecondaryCapsuleButton(title: "忽略") {
                                Task { await store.ignoreCandidate(cand) }
                            }
                            PrimaryCapsuleButton(title: "确认并派工", systemImage: "play.fill") {
                                Task { await store.confirmCandidate(cand) }
                            }
                        }
                    }
                }
            }
        }
    }

    // MARK: - Unified Elevated Native Composer Card (Concentric Corners, Borderless Inline Toolbar)

    private var composerBar: some View {
        let slotsLeft = max(0, TextClean.maxAttachments - pendingAttachments.count - uploadingItems.count)
        let hasAttachments = !pendingAttachments.isEmpty || isUploadingAttachments || !uploadingItems.isEmpty

        return VeecoComposerShell(isFocused: isComposerFocused, bottomPadding: isComposerFocused ? 6 : 8) {
            VStack(alignment: .leading, spacing: 0) {
                ComposerAttachmentsStrip(
                    attachments: pendingAttachments,
                    isUploading: isUploadingAttachments,
                    uploadingItems: uploadingItems,
                    horizontalPadding: 14
                ) { removeID in
                    pendingAttachments.removeAll { $0.id == removeID }
                }

                TextField(
                    effectiveAgent == "chat" ? "向对话助手提问或起草提案…" : "输入需求、交办任务或附带图片/视频…",
                    text: $draftText,
                    axis: .vertical
                )
                .font(.system(size: 16))
                .lineLimit(1...5)
                .focused($isComposerFocused)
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
                            await uploadPickedPhotos(items)
                            selectedPhotos = []
                        }
                    }

                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 1) {
                            Menu {
                                ForEach(store.state.lines) { org in
                                    Button {
                                        chatLineID = org.id
                                        Haptics.selection()
                                    } label: {
                                        Label(org.name, systemImage: effectiveLineID == org.id ? "checkmark" : "folder")
                                    }
                                }
                            } label: {
                                ComposerInlineSelector(
                                    icon: "folder",
                                    label: store.lineName(for: effectiveLineID),
                                    maxLabelWidth: 68
                                )
                            }

                            ComposerInlineDivider()

                            ComposerEngineModelMenu(
                                activeAgent: effectiveAgent,
                                engines: store.availableEngines,
                                spec: store.agentModelSpec(for: effectiveAgent),
                                params: $selectedModelParams,
                                agentFullName: { store.agentDisplayName($0) },
                                onSelectAgent: { eng in
                                    selectedAgent = eng
                                    selectedModelParams = store.defaultModelParams(forLine: effectiveLineID, agent: eng)
                                    store.recordPreferredAgent(eng, line: effectiveLineID, modelParams: selectedModelParams)
                                },
                                maxLabelWidth: 88
                            )

                            if !isInExistingThread && effectiveAgent != "chat" {
                                ComposerInlineDivider()

                                Menu {
                                    ForEach(NewChatExecMode.allCases) { m in
                                        Button {
                                            execMode = m
                                            Haptics.selection()
                                        } label: {
                                            Label(m.title, systemImage: execMode == m ? "checkmark" : m.symbol)
                                        }
                                    }
                                } label: {
                                    ComposerInlineSelector(
                                        icon: execMode.symbol,
                                        label: execMode.shortTitle,
                                        highlighted: execMode != .turbo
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

                    if isComposerFocused {
                        Button {
                            Haptics.light()
                            isComposerFocused = false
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

                    Button {
                        sendCurrentDraft()
                    } label: {
                        ComposerActionCircle(
                            mode: (store.isSendingChat || isDispatchingTask)
                                ? .loading
                                : .send(enabled: canSend)
                        )
                    }
                    .buttonStyle(.plain)
                    .disabled(!canSend || store.isSendingChat || isDispatchingTask || isUploadingAttachments)
                    .accessibilityLabel("发送消息")
                }
                .padding(.horizontal, 10)
                .padding(.bottom, 9)
            }
        }
    }

    private var canSend: Bool {
        !draftText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !pendingAttachments.isEmpty
    }

    private func uploadPickedPhotos(_ items: [PhotosPickerItem]) async {
        isUploadingAttachments = true
        defer {
            isUploadingAttachments = false
            uploadingItems = []
        }
        await store.uploadPickedPhotos(
            items,
            line: effectiveLineID,
            filenamePrefix: "chat",
            existingCount: pendingAttachments.count,
            onPlaceholdersInit: { placeholders in
                uploadingItems = placeholders
            },
            onPlaceholderPreview: { pid, thumb in
                if let pos = uploadingItems.firstIndex(where: { $0.id == pid }) {
                    uploadingItems[pos].preview = thumb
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

    private func sendCurrentDraft() {
        let trimmed = draftText.trimmingCharacters(in: .whitespacesAndNewlines)
        let atts = pendingAttachments
        guard !trimmed.isEmpty || !atts.isEmpty else { return }
        guard !store.isSendingChat && !isDispatchingTask else { return }

        let chosenAgent = effectiveAgent
        draftText = ""
        pendingAttachments = []
        isComposerFocused = false
        KeyboardHelper.dismiss()

        let willDispatchTask = !isInExistingThread && chosenAgent != "chat"
        let activeParams = selectedModelParams.isEmpty
            ? store.defaultModelParams(forLine: effectiveLineID, agent: chosenAgent)
            : selectedModelParams
        if willDispatchTask {
            Task {
                isDispatchingTask = true
                defer { isDispatchingTask = false }
                let body = trimmed.isEmpty ? TextClean.defaultAttachmentPrompt(for: atts, kind: "analyze") : trimmed
                let firstLine = trimmed.components(separatedBy: .newlines).first?
                    .trimmingCharacters(in: CharacterSet(charactersIn: "#*- ")) ?? ""
                let emptyTitle = atts.contains(where: \.isVideo) ? "视频交办任务" : "图片交办任务"
                let title = firstLine.count > 36
                    ? String(firstLine.prefix(35)) + "…"
                    : (firstLine.isEmpty ? emptyTitle : firstLine)
                let runImmediately = execMode != .review
                do {
                    let newID = try await store.api.submitTask(
                        line: effectiveLineID,
                        title: title,
                        body: body,
                        agent: chosenAgent,
                        execMode: execMode == .sandbox ? "sandbox" : "full",
                        planMode: execMode == .plan,
                        priority: 1,
                        runImmediately: runImmediately,
                        attachmentIDs: atts.map(\.id),
                        requestID: UUID().uuidString,
                        modelParams: activeParams
                    )
                    store.recordPreferredAgent(chosenAgent, line: effectiveLineID, modelParams: activeParams)
                    Haptics.success()
                    if runImmediately, let newID, !newID.isEmpty {
                        onSwitchRoute(.task(newID))
                    } else {
                        store.showToast("已加入任务待处理清单")
                    }
                    await store.refresh(force: true)
                } catch {
                    draftText = trimmed
                    pendingAttachments = atts
                    Haptics.error()
                    store.showToast(error.localizedDescription, isError: true)
                }
            }
        } else {
            Task {
                await store.sendChatMessage(
                    trimmed,
                    line: effectiveLineID,
                    agent: chosenAgent,
                    attachments: atts,
                    modelParams: activeParams
                )
            }
        }
    }
}
