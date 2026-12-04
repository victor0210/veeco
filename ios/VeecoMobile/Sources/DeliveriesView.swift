import SwiftUI

struct DeliveriesView: View {
    @Environment(WorkbenchStore.self) private var store
    @State private var filter: DeliveryFilter = .unacked
    @State private var busyAckIDs: Set<String> = []
    @State private var showArtifacts = false

    enum DeliveryFilter: String, CaseIterable, Identifiable {
        case unacked = "待验收"
        case all = "全部交付"
        case artifacts = "含产物"
        var id: String { rawValue }
    }

    private var doneTasks: [TaskSummary] {
        store.scopedTasks
            .filter { !$0.isArchived && $0.status == "done" }
            .sorted { $0.sortTimestamp > $1.sortTimestamp }
    }

    private var unackedTasks: [TaskSummary] {
        doneTasks.filter { $0.ackedAt == 0 }
    }

    private var artifactTasks: [TaskSummary] {
        doneTasks.filter { $0.artifactsCount > 0 }
    }

    private var effectiveFilter: DeliveryFilter {
        if filter == .unacked && unackedTasks.isEmpty && !doneTasks.isEmpty {
            return .all
        }
        return filter
    }

    private var displayedTasks: [TaskSummary] {
        switch effectiveFilter {
        case .unacked: return unackedTasks
        case .all: return doneTasks
        case .artifacts: return artifactTasks
        }
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 14) {
                    Picker("交付筛选", selection: $filter) {
                        Text(unackedTasks.isEmpty ? "待验收" : "待验收 \(unackedTasks.count)")
                            .tag(DeliveryFilter.unacked)
                        Text("全部 \(doneTasks.count)")
                            .tag(DeliveryFilter.all)
                        Text("含产物 \(artifactTasks.count)")
                            .tag(DeliveryFilter.artifacts)
                    }
                    .pickerStyle(.segmented)
                    .padding(.top, 4)
                    .onChange(of: filter) { _, _ in Haptics.selection() }

                    if displayedTasks.isEmpty {
                        emptyView
                    } else {
                        ForEach(displayedTasks) { task in
                            deliveryCard(task)
                        }
                    }
                }
                .padding(.horizontal, 16)
                .padding(.bottom, 28)
            }
            .background(VeecoPalette.canvas)
            .navigationTitle("交付")
            .refreshable {
                await store.refresh(force: true)
            }
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        Haptics.light()
                        showArtifacts = true
                    } label: {
                        Label("产物库", systemImage: "folder")
                            .labelStyle(.titleAndIcon)
                            .font(.subheadline.weight(.medium))
                    }
                }
            }
            .navigationDestination(for: String.self) { taskID in
                TaskDetailView(taskID: taskID)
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
        }
    }

    private func deliveryCard(_ task: TaskSummary) -> some View {
        let isNew = task.ackedAt == 0
        let excerpt = task.cleanDeliveryPreview

        return VeecoCard(borderColor: isNew ? VeecoPalette.ok.opacity(0.32) : VeecoPalette.separator) {
            VStack(alignment: .leading, spacing: 10) {
                HStack(spacing: 8) {
                    Text(store.lineName(for: task.line))
                        .font(.caption.weight(.medium))
                        .foregroundStyle(.secondary)
                    if task.sortTimestamp > 0 {
                        Text("·")
                            .font(.caption)
                            .foregroundStyle(.tertiary)
                        Text(TextClean.relativeTime(from: task.sortTimestamp))
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    Spacer()
                    if task.artifactsCount > 0 {
                        StatusPill(text: "\(task.artifactsCount) 个产物", tone: .neutral)
                    }
                    StatusPill(text: isNew ? "新交付" : "已验收", tone: isNew ? .ok : .neutral, showDot: isNew)
                }

                NavigationLink(value: task.id) {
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
                        NavigationLink(value: task.id) {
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
                            isBusy: busyAckIDs.contains(task.id)
                        ) {
                            Task {
                                busyAckIDs.insert(task.id)
                                await store.ackTask(task)
                                busyAckIDs.remove(task.id)
                            }
                        }
                    }
                }
            }
        }
    }

    private var emptyView: some View {
        ContentUnavailableView {
            Label(
                effectiveFilter == .unacked ? "所有交付均已验收" : (effectiveFilter == .artifacts ? "暂无带产物的交付" : "还没有完成的交付"),
                systemImage: "doc.text.magnifyingglass"
            )
        } description: {
            Text("桌面端完成任务后，报告正文与产物文件会自动汇总在这里。")
        } actions: {
            SecondaryCapsuleButton(title: "浏览产物库", systemImage: "folder") {
                showArtifacts = true
            }
        }
        .padding(.top, 48)
    }
}
