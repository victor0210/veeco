import SwiftUI

// MARK: - Delivery Task Card (Shared by "待处理" & "已交付" in Unified Tasks Hub)

struct DeliveryTaskCardView: View {
    @Environment(WorkbenchStore.self) private var store
    let task: TaskSummary
    let isBusyAck: Bool
    let onAck: () -> Void

    var body: some View {
        let isNew = task.ackedAt == 0
        let excerpt = task.cleanDeliveryPreview

        VeecoCard(borderColor: isNew ? VeecoPalette.ok.opacity(0.32) : VeecoPalette.separator) {
            VStack(alignment: .leading, spacing: 10) {
                HStack(spacing: 6) {
                    Text(store.lineName(for: task.line))
                        .font(.caption.weight(.medium))
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                    if task.sortTimestamp > 0 {
                        Text("·")
                            .font(.caption)
                            .foregroundStyle(.tertiary)
                        Text(TextClean.relativeTime(from: task.sortTimestamp))
                            .font(.caption)
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                    }
                    Spacer(minLength: 6)
                    if task.artifactsCount > 0 {
                        StatusPill(text: "\(task.artifactsCount) 个产物", tone: .neutral)
                    }
                    StatusPill(text: isNew ? "新交付" : "已验收", tone: isNew ? .ok : .neutral, showDot: isNew)
                }

                NavigationLink(value: InboxDestination.task(task.id)) {
                    VStack(alignment: .leading, spacing: 6) {
                        Text(task.title)
                            .font(.headline)
                            .foregroundStyle(.primary)
                            .multilineTextAlignment(.leading)

                        if !excerpt.isEmpty {
                            Text(excerpt)
                                .font(.subheadline)
                                .foregroundStyle(.secondary)
                                .lineLimit(3)
                                .multilineTextAlignment(.leading)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .buttonStyle(.plain)

                if isNew {
                    Divider().opacity(0.5)
                    HStack(spacing: 10) {
                        if !task.deliveryAgent.isEmpty {
                            Text(TextClean.agentDisplayName(task.deliveryAgent))
                                .font(.caption)
                                .foregroundStyle(.tertiary)
                        }
                        Spacer()
                        NavigationLink(value: InboxDestination.task(task.id)) {
                            Text("阅读全文")
                                .font(.subheadline.weight(.medium))
                                .foregroundStyle(.primary)
                                .padding(.horizontal, 13)
                                .frame(height: 36)
                                .background(Color.primary.opacity(0.07), in: Capsule())
                        }
                        .buttonStyle(.plain)

                        PrimaryCapsuleButton(
                            title: "验收通过",
                            systemImage: "checkmark",
                            isBusy: isBusyAck,
                            action: onAck
                        )
                    }
                }
            }
        }
        .contextMenu {
            if isNew {
                Button {
                    onAck()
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
    }
}

// MARK: - Archived Tasks Sheet (Accessed via Tasks "···" Overflow Menu)

struct ArchivedTasksSheet: View {
    @Environment(WorkbenchStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    @State private var searchText: String = ""

    private var archivedTasks: [TaskSummary] {
        let q = searchText.trimmingCharacters(in: .whitespacesAndNewlines)
        return store.scopedTasks
            .filter { task in
                guard task.isArchived else { return false }
                guard !q.isEmpty else { return true }
                return task.title.localizedCaseInsensitiveContains(q)
                    || task.bodyExcerpt.localizedCaseInsensitiveContains(q)
                    || task.deliveryExcerpt.localizedCaseInsensitiveContains(q)
            }
            .sorted { $0.archivedAt > $1.archivedAt }
    }

    var body: some View {
        NavigationStack {
            Group {
                if archivedTasks.isEmpty {
                    ContentUnavailableView {
                        Label("没有已归档任务", systemImage: "archivebox")
                    } description: {
                        Text("归档的历史任务会收拢在这里，随时可以查看或恢复。")
                    }
                } else {
                    List {
                        ForEach(archivedTasks) { task in
                            NavigationLink {
                                TaskDetailView(taskID: task.id)
                            } label: {
                                HStack(spacing: 12) {
                                    Image(systemName: task.statusSymbol)
                                        .font(.system(size: 16, weight: .medium))
                                        .foregroundStyle(task.statusTone.color)
                                        .frame(width: 22)

                                    VStack(alignment: .leading, spacing: 3) {
                                        Text(task.title)
                                            .font(.subheadline.weight(.medium))
                                            .foregroundStyle(.primary)
                                            .lineLimit(1)

                                        HStack(spacing: 6) {
                                            Text(store.lineName(for: task.line))
                                            if task.archivedAt > 0 {
                                                Text("·")
                                                Text("归档于 \(TextClean.relativeTime(from: task.archivedAt))")
                                            }
                                        }
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                    }

                                    Spacer(minLength: 6)
                                    StatusPill(text: task.statusDisplayText, tone: task.statusTone)
                                }
                                .padding(.vertical, 2)
                            }
                            .swipeActions(edge: .trailing, allowsFullSwipe: true) {
                                Button {
                                    Task { await store.toggleArchive(kind: "task", id: task.id, currentlyArchived: true) }
                                } label: {
                                    Label("恢复", systemImage: "arrow.uturn.backward")
                                }
                                .tint(VeecoPalette.info)
                            }
                            .contextMenu {
                                Button {
                                    Task { await store.toggleArchive(kind: "task", id: task.id, currentlyArchived: true) }
                                } label: {
                                    Label("恢复显示", systemImage: "arrow.uturn.backward")
                                }
                            }
                        }
                    }
                    .listStyle(.insetGrouped)
                }
            }
            .navigationTitle("已归档任务")
            .navigationBarTitleDisplayMode(.inline)
            .searchable(text: $searchText, prompt: "搜索已归档任务")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("关闭") { dismiss() }
                }
            }
        }
    }
}
