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
                            Label(TextClean.agentDisplayName(candidate.agent), systemImage: "sparkles")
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
    @Environment(WorkbenchStore.self) private var store
    @Environment(\.dismiss) private var dismiss

    @State private var detail: TaskDetail?
    @State private var isLoading = true
    @State private var errorMessage = ""
    @State private var followupText = ""
    @State private var isSendingFollowup = false
    @State private var customQuestionAnswer = ""
    @State private var planFeedback = ""
    @State private var showPlanRevise = false
    @State private var showSteps = false
    @State private var showDeleteAlert = false
    @State private var previewArtifact: ArtifactItem?
    @State private var liveStreamLine: String = ""
    @State private var liveStreamText: String = ""
    @State private var elapsedSeconds: Int = 0

    private var liveStreamKey: String {
        "\(taskID)-\(detail?.isRunning == true)-\(detail?.revision ?? 0)"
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
        .navigationTitle(detail?.title ?? "任务详情")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if let detail {
                ToolbarItem(placement: .topBarTrailing) {
                    taskActionMenu(detail)
                }
            }
        }
        .task(id: taskID) {
            await loadDetail()
        }
        .task(id: liveStreamKey) {
            guard detail?.isRunning == true else {
                liveStreamText = ""
                liveStreamLine = ""
                return
            }
            await observeLiveUpdatesIfNeeded()
        }
        .task(id: liveStreamKey) {
            guard detail?.isRunning == true else { return }
            while !Task.isCancelled && detail?.isRunning == true {
                try? await Task.sleep(nanoseconds: 1_000_000_000)
                if Task.isCancelled { break }
                elapsedSeconds += 1
            }
        }
        .sheet(item: $previewArtifact) { art in
            ArtifactPreviewSheet(artifact: art)
        }
        .alert("确认删除此任务？", isPresented: $showDeleteAlert) {
            Button("取消", role: .cancel) {}
            Button("删除", role: .destructive) {
                Task { await deleteTask() }
            }
        } message: {
            Text("删除后将从 Mac 工作台移除该任务及其记录，无法恢复。")
        }
    }

    private func contentView(_ detail: TaskDetail) -> some View {
        VStack(spacing: 0) {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 16) {
                    headerStrip(detail)

                    // 1. Minimal 2-line inline live status when running (VEECO-UI-004)
                    if detail.isRunning {
                        liveRunningStrip(detail)
                    }

                    // 2. Plan Confirmation Card
                    if detail.isPlanConfirm, let plan = detail.plan {
                        planConfirmCard(detail: detail, plan: plan)
                    }

                    // 3. Pending Agent Question Card
                    if detail.isQuestion, let q = detail.pendingQuestion {
                        agentQuestionCard(detail: detail, question: q)
                    }

                    // 4. Unacked Delivery Banner
                    if detail.isUnackedDelivery {
                        unackedDeliveryBanner(detail)
                    }

                    // 5. Conversation Turns (or original prompt + delivery)
                    turnsSection(detail)

                    // 5b. Live streaming token output while task is executing
                    if detail.isRunning && !liveStreamText.isEmpty {
                        VStack(alignment: .leading, spacing: 8) {
                            MarkdownContentView(markdown: liveStreamText)
                            HStack(spacing: 6) {
                                ProgressView()
                                    .controlSize(.mini)
                                Text("实时输出中…")
                                    .font(.caption2)
                                    .foregroundStyle(.tertiary)
                            }
                        }
                    }

                    // 6. Artifacts list
                    if !detail.artifacts.isEmpty {
                        artifactsSection(detail.artifacts)
                    }

                    // 7. Collapsible Execution Steps (VEECO-UI-007)
                    if !detail.steps.isEmpty {
                        stepsDisclosure(detail.steps)
                    }

                    // 8. Queued follow-up messages
                    if !detail.queuedMessages.isEmpty {
                        queuedMessagesSection(detail.queuedMessages)
                    }
                }
                .padding(16)
            }
            .scrollDismissesKeyboard(.interactively)
            .refreshable {
                await loadDetail()
            }

            // Sticky Follow-up / Queue Composer
            if !detail.isPlanConfirm && !detail.isQuestion {
                followupComposer(detail)
            }
        }
        .background(Color(.systemBackground))
    }

    // MARK: - Subviews

    private func headerStrip(_ detail: TaskDetail) -> some View {
        HStack(spacing: 8) {
            StatusPill(text: statusLabel(detail), tone: statusTone(detail), showDot: true)
            Text(store.lineName(for: detail.line))
                .font(.caption.weight(.medium))
                .foregroundStyle(.secondary)
            Text("·")
                .foregroundStyle(.tertiary)
            Text(TextClean.agentDisplayName(detail.agent))
                .font(.caption)
                .foregroundStyle(.secondary)
            Spacer()
            Text(TextClean.relativeTime(from: detail.updated))
                .font(.caption)
                .foregroundStyle(.tertiary)
        }
    }

    private func liveRunningStrip(_ detail: TaskDetail) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack(spacing: 8) {
                Circle()
                    .fill(VeecoPalette.info)
                    .frame(width: 7, height: 7)
                Text("\(TextClean.agentDisplayName(detail.liveActivity?.agent.isEmpty == false ? detail.liveActivity!.agent : detail.agent)) 思考与执行中")
                    .font(.subheadline.weight(.medium))
                Spacer()
                Text("\(max(elapsedSeconds, detail.liveActivity?.elapsedSeconds ?? 0))s")
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(.secondary)
            }
            let summary = !liveStreamLine.isEmpty
                ? liveStreamLine
                : (detail.liveActivity?.summary.isEmpty == false ? detail.liveActivity!.summary : "正在同步桌面终端实时动态…")
            Text(summary)
                .font(.footnote)
                .foregroundStyle(.secondary)
                .lineLimit(2)
        }
        .padding(.vertical, 6)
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
                        .padding(10)
                        .background(VeecoPalette.canvas, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                }

                HStack(spacing: 10) {
                    SecondaryCapsuleButton(title: showPlanRevise ? "提交修改意见" : "退回修改") {
                        if showPlanRevise {
                            Task { await submitPlanDecision(detail: detail, plan: plan, decision: "revise") }
                        } else {
                            withAnimation { showPlanRevise = true }
                        }
                    }
                    Spacer()
                    PrimaryCapsuleButton(title: "批准并执行", systemImage: "checkmark") {
                        Task { await submitPlanDecision(detail: detail, plan: plan, decision: "approve") }
                    }
                }
            }
        }
    }

    private func agentQuestionCard(detail: TaskDetail, question: PendingQuestion) -> some View {
        VeecoCard(borderColor: VeecoPalette.warn.opacity(0.38)) {
            VStack(alignment: .leading, spacing: 12) {
                StatusPill(text: "子代理等待你的回复", tone: .warn, showDot: true)

                Text(question.prompt.isEmpty ? "请确认下一步处理方式" : question.prompt)
                    .font(.subheadline.weight(.medium))

                if !question.options.isEmpty {
                    VStack(spacing: 8) {
                        ForEach(Array(question.options.enumerated()), id: \.offset) { idx, opt in
                            Button {
                                Task { await submitQuestionAnswer(detail: detail, answer: opt, optionIndex: idx) }
                            } label: {
                                HStack {
                                    Text(opt)
                                        .font(.subheadline)
                                        .foregroundStyle(.primary)
                                        .multilineTextAlignment(.leading)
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

                HStack(spacing: 8) {
                    TextField("输入自定义回复…", text: $customQuestionAnswer)
                        .font(.subheadline)
                        .padding(.horizontal, 12)
                        .frame(height: 38)
                        .background(VeecoPalette.canvas, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                    PrimaryCapsuleButton(title: "回复") {
                        let txt = customQuestionAnswer.trimmingCharacters(in: .whitespacesAndNewlines)
                        guard !txt.isEmpty else { return }
                        Task { await submitQuestionAnswer(detail: detail, answer: txt, optionIndex: nil) }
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

    @ViewBuilder
    private func turnsSection(_ detail: TaskDetail) -> some View {
        if !detail.turns.isEmpty {
            ForEach(detail.turns) { turn in
                if turn.role == "user" {
                    HStack {
                        Spacer(minLength: 36)
                        Text(turn.text)
                            .font(.body)
                            .padding(.horizontal, 14)
                            .padding(.vertical, 10)
                            .background(Color.primary.opacity(0.07), in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                            .textSelection(.enabled)
                    }
                } else {
                    VStack(alignment: .leading, spacing: 8) {
                        MarkdownContentView(markdown: turn.text)
                        HStack(spacing: 8) {
                            if !turn.agent.isEmpty {
                                Text(TextClean.agentDisplayName(turn.agent))
                            }
                            if turn.at > 0 {
                                Text("·")
                                Text(TextClean.relativeTime(from: turn.at))
                            }
                            Spacer()
                            Button {
                                UIPasteboard.general.string = turn.text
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
        } else {
            if !detail.body.isEmpty {
                HStack {
                    Spacer(minLength: 36)
                    Text(detail.body)
                        .font(.body)
                        .padding(.horizontal, 14)
                        .padding(.vertical, 10)
                        .background(Color.primary.opacity(0.07), in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                        .textSelection(.enabled)
                }
            }
            if let deliv = detail.delivery, !deliv.body.isEmpty {
                MarkdownContentView(markdown: deliv.body)
            }
        }
    }

    private func artifactsSection(_ items: [ArtifactItem]) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("产物文件 (\(items.count))")
                .font(.footnote.weight(.semibold))
                .foregroundStyle(.secondary)

            VStack(spacing: 0) {
                ForEach(Array(items.enumerated()), id: \.element.id) { idx, art in
                    Button {
                        Haptics.light()
                        previewArtifact = art
                    } label: {
                        HStack(spacing: 12) {
                            Image(systemName: art.isHTML ? "safari" : (art.isImage ? "photo" : "doc.text"))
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
                    if idx < items.count - 1 {
                        Divider().padding(.leading, 48)
                    }
                }
            }
            .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 14, style: .continuous)
                    .strokeBorder(VeecoPalette.separator, lineWidth: 0.75)
            )
        }
    }

    private func stepsDisclosure(_ steps: [TaskStep]) -> some View {
        DisclosureGroup(isExpanded: $showSteps) {
            VStack(alignment: .leading, spacing: 10) {
                ForEach(steps) { step in
                    VStack(alignment: .leading, spacing: 4) {
                        HStack {
                            Text(step.phase.isEmpty ? "阶段 \(step.stage + 1)" : step.phase)
                                .font(.caption.weight(.semibold))
                            Text("· \(TextClean.agentDisplayName(step.agent))")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                            Spacer()
                            if !step.verdict.isEmpty {
                                StatusPill(text: step.verdict, tone: step.verdict == "pass" ? .ok : .neutral)
                            }
                        }
                        if !step.output.isEmpty {
                            Text(TextClean.markdownPreview(step.output, maxLength: 180))
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                    }
                    .padding(.vertical, 4)
                }
            }
            .padding(.top, 8)
        } label: {
            Label("执行步骤与过程 (\(steps.count))", systemImage: "clock.arrow.circlepath")
                .font(.footnote.weight(.medium))
                .foregroundStyle(.secondary)
        }
        .padding(12)
        .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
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

    private func followupComposer(_ detail: TaskDetail) -> some View {
        let placeholder = detail.isRunning ? "执行中排队插话（本轮结束后自动续接）…" : "继续追问或补充材料…"
        let canSend = !followupText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty

        return HStack(alignment: .bottom, spacing: 8) {
            TextField(placeholder, text: $followupText, axis: .vertical)
                .font(.body)
                .lineLimit(1...4)
                .padding(.vertical, 8)
                .padding(.leading, 14)

            Button {
                Task { await submitFollowup(detail) }
            } label: {
                Group {
                    if isSendingFollowup {
                        ProgressView()
                            .controlSize(.small)
                            .tint(Color(.systemBackground))
                    } else {
                        Image(systemName: "arrow.up")
                            .font(.system(size: 15, weight: .bold))
                            .foregroundStyle(canSend ? Color(.systemBackground) : .secondary)
                    }
                }
                .frame(width: 34, height: 34)
                .background(canSend ? Color.primary : Color.primary.opacity(0.08), in: Circle())
            }
            .buttonStyle(.plain)
            .disabled(!canSend || isSendingFollowup)
            .padding(4)
        }
        .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 22, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 22, style: .continuous)
                .strokeBorder(VeecoPalette.separator, lineWidth: 0.8)
        )
        .padding(.horizontal, 16)
        .padding(.vertical, 10)
        .background(Color(.systemBackground))
        .overlay(alignment: .top) { Divider().opacity(0.5) }
    }

    // MARK: - Toolbar Menu

    private func taskActionMenu(_ detail: TaskDetail) -> some View {
        Menu {
            if detail.isRunning {
                Button {
                    Task { await performTaskAction(detail, action: "pause") }
                } label: {
                    Label("暂停执行", systemImage: "pause.circle")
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
            let loaded = try await store.api.fetchTaskDetail(id: taskID)
            detail = loaded
            errorMessage = ""
            if let liveSec = loaded.liveActivity?.elapsedSeconds, liveSec > 0 {
                elapsedSeconds = max(elapsedSeconds, liveSec)
            } else if !loaded.isRunning {
                elapsedSeconds = 0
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
                case "stage_start":
                    liveStreamText = ""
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
                case "tool_start":
                    if let lbl = ev.data["label"] ?? ev.data["name"], !lbl.isEmpty {
                        liveStreamLine = "执行中：\(lbl)"
                    }
                case "tool_end":
                    if let lbl = ev.data["label"] ?? ev.data["name"], !lbl.isEmpty {
                        liveStreamLine = lbl
                    }
                case "status":
                    if let text = ev.data["line"] ?? ev.data["current"] ?? ev.data["summary"] ?? ev.data["detail"], !text.isEmpty {
                        liveStreamLine = text
                    }
                case "done", "error":
                    liveStreamText = ""
                    liveStreamLine = ""
                    await refreshDetailAndStore()
                    return
                default:
                    if let text = ev.data["summary"] ?? ev.data["line"] ?? ev.data["detail"], !text.isEmpty {
                        liveStreamLine = text
                    }
                }
            }
        } catch {
            // Fall back silently to store polling
        }
    }

    private func submitFollowup(_ detail: TaskDetail) async {
        let txt = followupText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !txt.isEmpty else { return }
        isSendingFollowup = true
        defer { isSendingFollowup = false }
        do {
            if detail.isRunning {
                try await store.api.enqueueMessage(taskId: detail.id, text: txt)
                store.showToast("已加入排队补充指令")
            } else {
                try await store.api.followupTask(id: detail.id, prompt: txt, revision: detail.revision)
                store.showToast("已发送追问并继续推进")
            }
            followupText = ""
            elapsedSeconds = 0
            liveStreamText = ""
            liveStreamLine = ""
            Haptics.success()
            await refreshDetailAndStore()
        } catch {
            Haptics.error()
            store.showToast(error.localizedDescription, isError: true)
        }
    }

    private func submitQuestionAnswer(detail: TaskDetail, answer: String, optionIndex: Int?) async {
        do {
            try await store.api.answerQuestion(taskId: detail.id, answer: answer, optionIndex: optionIndex, revision: detail.revision)
            customQuestionAnswer = ""
            Haptics.success()
            store.showToast("已回复并恢复任务执行")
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

    private func deleteTask() async {
        do {
            try await store.api.deleteItem(kind: "task", id: taskID)
            Haptics.warning()
            store.showToast("已删除任务")
            await store.refresh(force: true)
            dismiss()
        } catch {
            store.showToast(error.localizedDescription, isError: true)
        }
    }

    private func statusLabel(_ d: TaskDetail) -> String {
        if d.archivedAt > 0 { return "已归档" }
        if d.isQuestion { return "待回答" }
        if d.isPlanConfirm { return "待批计划" }
        if d.status == "blocked" { return "需接管" }
        if d.isUnackedDelivery { return "新交付" }
        if d.status == "done" { return "已验收" }
        if d.isRunning { return "进行中" }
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
