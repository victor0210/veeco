import SwiftUI
import UIKit
@preconcurrency import WebKit

// MARK: - Workflows View

struct WorkflowsView: View {
    @Environment(WorkbenchStore.self) private var store
    @State private var busyID: String?

    var body: some View {
        List {
            if !store.scopedWorkflowGates.isEmpty {
                Section("待人工放行门禁") {
                    ForEach(store.scopedWorkflowGates) { gate in
                        VStack(alignment: .leading, spacing: 8) {
                            HStack {
                                StatusPill(text: gate.nodeTitle, tone: .warn, showDot: true)
                                Spacer()
                                Text(store.lineName(for: gate.line))
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                            Text(gate.workflowName)
                                .font(.subheadline.weight(.semibold))
                            Text(gate.gatePrompt)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                            HStack(spacing: 10) {
                                Spacer()
                                SecondaryCapsuleButton(title: "驳回") {
                                    Task { await store.rejectWorkflowGate(gate) }
                                }
                                PrimaryCapsuleButton(title: "放行继续", systemImage: "checkmark") {
                                    Task { await store.approveWorkflowGate(gate) }
                                }
                            }
                        }
                        .padding(.vertical, 4)
                    }
                }
            }

            Section("全部工作流 (\(store.state.myWorkflows.count))") {
                if store.state.myWorkflows.isEmpty {
                    ContentUnavailableView {
                        Label("暂无自定义工作流", systemImage: "arrow.triangle.branch")
                    } description: {
                        Text("在桌面端编排的工作流会自动同步到这里，可一键触发与审批。")
                    }
                    .listRowBackground(Color.clear)
                } else {
                    ForEach(store.state.myWorkflows) { wf in
                        HStack(spacing: 12) {
                            VStack(alignment: .leading, spacing: 3) {
                                Text(wf.name)
                                    .font(.subheadline.weight(.semibold))
                                HStack(spacing: 6) {
                                    Text(store.lineName(for: wf.line))
                                    Text("·")
                                    Text("\(wf.nodeCount) 个节点")
                                    if let st = wf.lastRun?.status, !st.isEmpty {
                                        Text("·")
                                        Text(st)
                                    }
                                }
                                .font(.caption)
                                .foregroundStyle(.secondary)
                            }
                            Spacer()
                            Button {
                                Task {
                                    busyID = wf.id
                                    defer { busyID = nil }
                                    do {
                                        try await store.api.runWorkflow(workflowId: wf.id, input: "手机端手动触发")
                                        Haptics.success()
                                        store.showToast("已触发工作流：\(wf.name)")
                                        await store.refresh(force: true)
                                    } catch {
                                        Haptics.error()
                                        store.showToast(error.localizedDescription, isError: true)
                                    }
                                }
                            } label: {
                                if busyID == wf.id {
                                    ProgressView().controlSize(.small)
                                } else {
                                    Image(systemName: "play.fill")
                                        .font(.caption.weight(.semibold))
                                        .foregroundStyle(.primary)
                                        .frame(width: 32, height: 32)
                                        .background(Color.primary.opacity(0.08), in: Circle())
                                }
                            }
                            .buttonStyle(.plain)
                        }
                        .padding(.vertical, 4)
                    }
                }
            }
        }
        .listStyle(.insetGrouped)
        .navigationTitle("我的工作流")
        .navigationBarTitleDisplayMode(.inline)
        .veecoRefreshable { await store.pullToRefresh() }
    }
}

// MARK: - Goals View

struct GoalsView: View {
    @Environment(WorkbenchStore.self) private var store

    var body: some View {
        List {
            if store.scopedGoals.isEmpty {
                ContentUnavailableView {
                    Label("暂无专项与里程碑", systemImage: "flag")
                } description: {
                    Text("将跨阶段工作立为专项后，可在此随时追踪里程碑进度与验收状态。")
                }
                .listRowBackground(Color.clear)
            } else {
                ForEach(store.scopedGoals) { goal in
                    let pct = goal.effectiveProgress
                    VStack(alignment: .leading, spacing: 8) {
                        HStack {
                            Text(goal.title)
                                .font(.subheadline.weight(.semibold))
                            Spacer()
                            StatusPill(
                                text: goal.statusDisplayLabel,
                                tone: goal.statusTone
                            )
                        }
                        if !goal.summary.isEmpty {
                            Text(TextClean.markdownPreview(goal.summary, maxLength: 140))
                                .font(.caption)
                                .foregroundStyle(.secondary)
                                .lineLimit(2)
                        }
                        HStack(spacing: 10) {
                            ProgressView(value: Double(pct), total: 100)
                                .tint(pct >= 100 ? VeecoPalette.ok : .primary)
                            Text(goal.totalTasks > 0 ? "\(goal.doneTasks)/\(goal.totalTasks) · \(pct)%" : "\(pct)%")
                                .font(.caption.monospacedDigit())
                                .foregroundStyle(.secondary)
                        }
                        HStack {
                            Text(store.lineName(for: goal.line))
                                .font(.caption2)
                                .foregroundStyle(.tertiary)
                            Spacer()
                            if goal.updated > 0 {
                                Text(TextClean.relativeTime(from: goal.updated))
                                    .font(.caption2)
                                    .foregroundStyle(.tertiary)
                            }
                        }
                    }
                    .padding(.vertical, 4)
                }
            }
        }
        .listStyle(.insetGrouped)
        .navigationTitle("专项与里程碑")
        .navigationBarTitleDisplayMode(.inline)
        .veecoRefreshable { await store.pullToRefresh() }
    }
}

// MARK: - Schedules View

struct SchedulesView: View {
    @Environment(WorkbenchStore.self) private var store

    var body: some View {
        List {
            if store.state.schedules.isEmpty {
                ContentUnavailableView {
                    Label("暂无定时任务", systemImage: "calendar.badge.clock")
                } description: {
                    Text("桌面端配置的周期巡检与汇报任务会同步展示在这里。")
                }
                .listRowBackground(Color.clear)
            } else {
                ForEach(store.state.schedules) { sched in
                    HStack(spacing: 12) {
                        VStack(alignment: .leading, spacing: 4) {
                            Text(sched.title)
                                .font(.subheadline.weight(.semibold))
                            HStack(spacing: 6) {
                                Text(store.lineName(for: sched.line))
                                if !sched.cronExpr.isEmpty {
                                    Text("·")
                                    Text(sched.cronExpr)
                                        .font(.caption.monospaced())
                                }
                            }
                            .font(.caption)
                            .foregroundStyle(.secondary)
                        }
                        Spacer()
                        StatusPill(text: sched.enabled ? "已启用" : "已暂停", tone: sched.enabled ? .ok : .neutral, showDot: sched.enabled)
                    }
                    .padding(.vertical, 4)
                }
            }
        }
        .listStyle(.insetGrouped)
        .navigationTitle("定时任务")
        .navigationBarTitleDisplayMode(.inline)
        .veecoRefreshable { await store.pullToRefresh() }
    }
}

// MARK: - Knowledge View

struct KnowledgeView: View {
    @Environment(WorkbenchStore.self) private var store

    var body: some View {
        List {
            Section("知识源 (\(store.state.knowledgeSources.count))") {
                if store.state.knowledgeSources.isEmpty {
                    Text("暂未绑定知识源")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                } else {
                    ForEach(store.state.knowledgeSources) { src in
                        HStack {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(src.name)
                                    .font(.subheadline.weight(.medium))
                                Text("\(src.kind) · \(src.docCount) 篇文档")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                            Spacer()
                            StatusPill(text: src.status, tone: src.status == "ready" ? .ok : .neutral)
                        }
                    }
                }
            }

            Section("沉淀经验 (\(store.state.tips.filter(\.enabled).count))") {
                let activeTips = store.state.tips.filter(\.enabled)
                if activeTips.isEmpty {
                    Text("暂无已启用的经验条目")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                } else {
                    ForEach(activeTips.prefix(30)) { tip in
                        VStack(alignment: .leading, spacing: 4) {
                            Text(tip.body)
                                .font(.subheadline)
                            Text(store.lineName(for: tip.line))
                                .font(.caption)
                                .foregroundStyle(.tertiary)
                        }
                        .padding(.vertical, 2)
                    }
                }
            }
        }
        .listStyle(.insetGrouped)
        .navigationTitle("上下文与知识库")
        .navigationBarTitleDisplayMode(.inline)
        .veecoRefreshable { await store.pullToRefresh() }
    }
}

// MARK: - Artifacts Browser & Native Preview Sheet

struct ArtifactsBrowserView: View {
    @Environment(WorkbenchStore.self) private var store
    @State private var items: [ArtifactItem] = []
    @State private var query: String = ""
    @State private var isLoading = true
    @State private var selectedArtifact: ArtifactItem?
    @State private var imageGallery: ImageGalleryPresentation?

    var body: some View {
        Group {
            if isLoading && items.isEmpty {
                ProgressView("加载产物列表…")
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else if items.isEmpty {
                ContentUnavailableView {
                    Label("暂无产物文件", systemImage: "folder")
                } description: {
                    Text("任务产出的报告、表格、图片与交互原型会统一收纳在这里。")
                }
            } else {
                List(items) { art in
                    Button {
                        Haptics.light()
                        if art.isImage {
                            let gallery = items.filter(\.isImage).map {
                                GalleryImageItem(
                                    id: $0.id,
                                    title: $0.name,
                                    path: $0.rawUrl,
                                    subtitle: $0.formattedSize
                                )
                            }
                            imageGallery = ImageGalleryPresentation(items: gallery, initialID: art.id)
                        } else {
                            selectedArtifact = art
                        }
                    } label: {
                        HStack(spacing: 12) {
                            Image(systemName: art.isHTML ? "safari" : (art.isImage ? "photo" : "doc.text"))
                                .font(.body.weight(.medium))
                                .foregroundStyle(.secondary)
                                .frame(width: 24)
                            VStack(alignment: .leading, spacing: 3) {
                                Text(art.name)
                                    .font(.subheadline.weight(.medium))
                                    .foregroundStyle(.primary)
                                    .lineLimit(1)
                                HStack(spacing: 6) {
                                    Text(store.lineName(for: art.line))
                                    Text("·")
                                    Text(art.formattedSize)
                                    if art.created > 0 {
                                        Text("·")
                                        Text(TextClean.relativeTime(from: art.created))
                                    }
                                }
                                .font(.caption)
                                .foregroundStyle(.secondary)
                            }
                            Spacer()
                            Image(systemName: "chevron.right")
                                .font(.caption.weight(.semibold))
                                .foregroundStyle(.tertiary)
                        }
                    }
                    .buttonStyle(.plain)
                }
                .listStyle(.insetGrouped)
            }
        }
        .navigationTitle("产物文件库")
        .navigationBarTitleDisplayMode(.inline)
        .searchable(text: $query, prompt: "搜索产物文件名")
        .onSubmit(of: .search) {
            Task { await loadArtifacts() }
        }
        .veecoRefreshable { await loadArtifacts() }
        .task { await loadArtifacts() }
        .sheet(item: $selectedArtifact) { art in
            ArtifactPreviewSheet(artifact: art)
        }
        .fullScreenCover(item: $imageGallery) { presentation in
            ImageGalleryLightbox(items: presentation.items, initialID: presentation.initialID)
        }
    }

    private func loadArtifacts() async {
        isLoading = true
        defer { isLoading = false }
        if let fetched = try? await store.api.fetchArtifacts(line: store.selectedLineID, query: query) {
            items = fetched
        }
    }
}

struct ArtifactPreviewSheet: View {
    let artifact: ArtifactItem
    @Environment(WorkbenchStore.self) private var store
    @Environment(\.dismiss) private var dismiss

    @State private var previewText: String = ""
    @State private var imageData: Data?
    @State private var htmlContent: String?
    @State private var isLoading = true
    @State private var errorMsg = ""

    var body: some View {
        NavigationStack {
            Group {
                if isLoading {
                    ProgressView("正在载入预览…")
                } else if !errorMsg.isEmpty {
                    ContentUnavailableView {
                        Label("暂不支持直接预览", systemImage: "doc")
                    } description: {
                        Text(errorMsg)
                    }
                } else if let data = imageData, let uiImg = UIImage(data: data) {
                    ZStack {
                        Color.black.ignoresSafeArea()
                        ZoomableImageView(image: uiImg)
                    }
                } else if let html = htmlContent {
                    SandboxedHTMLPreview(html: html)
                        .ignoresSafeArea(edges: .bottom)
                } else {
                    ScrollView {
                        MarkdownContentView(markdown: previewText)
                            .padding(16)
                    }
                }
            }
            .navigationTitle(artifact.name)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("关闭") { dismiss() }
                }
                if !previewText.isEmpty {
                    ToolbarItem(placement: .topBarTrailing) {
                        ShareLink(item: previewText, subject: Text(artifact.name)) {
                            Image(systemName: "square.and.arrow.up")
                        }
                    }
                } else if let data = imageData, let uiImg = UIImage(data: data) {
                    let previewImage = Image(uiImage: uiImg)
                    ToolbarItem(placement: .topBarTrailing) {
                        ShareLink(
                            item: previewImage,
                            preview: SharePreview(artifact.name, image: previewImage)
                        ) {
                            Image(systemName: "square.and.arrow.up")
                        }
                    }
                }
            }
            .task { await loadPreview() }
        }
    }

    private func loadPreview() async {
        isLoading = true
        defer { isLoading = false }
        do {
            if artifact.isImage {
                imageData = try await store.api.fetchArtifactRawData(id: artifact.id)
            } else if artifact.isHTML {
                let raw = try await store.api.fetchArtifactRawData(id: artifact.id)
                htmlContent = String(data: raw, encoding: .utf8) ?? ""
            } else {
                let p = try await store.api.fetchArtifactPreview(id: artifact.id)
                previewText = p.content
            }
        } catch {
            errorMsg = error.localizedDescription
        }
    }
}

/// Isolated HTML-only prototype viewer (never used for the main workbench UI).
private struct SandboxedHTMLPreview: UIViewRepresentable {
    let html: String

    func makeUIView(context: Context) -> WKWebView {
        let cfg = WKWebViewConfiguration()
        cfg.websiteDataStore = .nonPersistent()
        let wv = WKWebView(frame: .zero, configuration: cfg)
        wv.isOpaque = false
        wv.backgroundColor = .systemBackground
        wv.loadHTMLString(html, baseURL: nil)
        return wv
    }

    func updateUIView(_ uiView: WKWebView, context: Context) {}
}

// MARK: - Paired Devices & Security View

struct PairedDevicesView: View {
    @Environment(WorkbenchStore.self) private var store
    @State private var generatedPair: PairCodeResponse?
    @State private var isGenerating = false

    var body: some View {
        List {
            if let fp = store.connection.profile?.normalizedFingerprint, !fp.isEmpty {
                Section("TLS 证书指纹（已锁定）") {
                    Text(fp)
                        .font(.caption.monospaced())
                        .foregroundStyle(.secondary)
                        .textSelection(.enabled)
                }
            }

            Section("生成新配对码") {
                Button {
                    Task {
                        isGenerating = true
                        defer { isGenerating = false }
                        do {
                            generatedPair = try await store.api.createPairCode()
                            Haptics.success()
                        } catch {
                            store.showToast(error.localizedDescription, isError: true)
                        }
                    }
                } label: {
                    HStack {
                        Label("生成 15 分钟有效配对码", systemImage: "key.horizontal")
                        Spacer()
                        if isGenerating { ProgressView().controlSize(.small) }
                    }
                }

                if let pair = generatedPair {
                    VStack(alignment: .leading, spacing: 6) {
                        Text(pair.code)
                            .font(.title3.weight(.bold).monospaced())
                            .textSelection(.enabled)
                        Text("可用于绑定其他手机或浏览器，15 分钟内单次有效。")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    .padding(.vertical, 4)
                }
            }

            Section("已配对设备 (\(store.state.devices.count))") {
                ForEach(store.state.devices) { dev in
                    HStack {
                        VStack(alignment: .leading, spacing: 2) {
                            HStack(spacing: 6) {
                                Text(dev.name)
                                    .font(.subheadline.weight(.medium))
                                if dev.current {
                                    StatusPill(text: "当前设备", tone: .ok)
                                }
                            }
                            if dev.until > 0 {
                                Text("有效期至 \(formatDate(dev.until))")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                        }
                        Spacer()
                        if !dev.current {
                            Button("断开", role: .destructive) {
                                Task {
                                    try? await store.api.revokeDevice(id: dev.id)
                                    await store.refresh(force: true)
                                    store.showToast("已断开该设备会话")
                                }
                            }
                            .font(.caption.weight(.medium))
                        }
                    }
                }
            }
        }
        .listStyle(.insetGrouped)
        .navigationTitle("配对与设备安全")
        .navigationBarTitleDisplayMode(.inline)
    }

    private func formatDate(_ unix: Int) -> String {
        let df = DateFormatter()
        df.locale = Locale(identifier: "zh_CN")
        df.dateFormat = "M月d日 HH:mm"
        return df.string(from: Date(timeIntervalSince1970: TimeInterval(unix)))
    }
}
