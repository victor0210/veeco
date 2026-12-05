import PhotosUI
import SwiftUI

struct ChatTabView: View {
    @Environment(WorkbenchStore.self) private var store
    @State private var draftText: String = ""
    @State private var selectedAgent: String = "auto"
    @State private var execMode: NewChatExecMode = .turbo
    @State private var chatLineID: String = ""
    @State private var showComposeSheet = false
    @State private var selectedPhotos: [PhotosPickerItem] = []
    @State private var pendingAttachments: [UploadedAttachment] = []
    @State private var isUploadingAttachments = false
    @State private var isDispatchingTask = false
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

    private var isInExistingThread: Bool {
        store.activeThread != nil && !(store.activeThread?.messages.isEmpty ?? true)
    }

    private var activeTaskTitle: String? {
        guard let tid = store.activeChatTaskID else { return nil }
        return store.state.tasks.first(where: { $0.id == tid })?.title ?? "任务会话"
    }

    private var headerTitle: String {
        if let t = activeTaskTitle { return t }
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
        NavigationStack {
            Group {
                if let activeTaskID = store.activeChatTaskID {
                    TaskDetailView(taskID: activeTaskID, embeddedInChat: true)
                        .id(activeTaskID)
                } else {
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
                    .toolbar(isComposerFocused ? .hidden : .visible, for: .tabBar)
                }
            }
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .principal) {
                    sessionSwitcherMenu
                }
                ToolbarItem(placement: .topBarLeading) {
                    Button {
                        Haptics.light()
                        isComposerFocused = false
                        KeyboardHelper.dismiss()
                        store.startNewThreadDraft()
                    } label: {
                        Image(systemName: "square.and.pencil")
                            .font(.body.weight(.medium))
                    }
                    .accessibilityLabel("新会话")
                }
                if store.activeChatTaskID == nil {
                    ToolbarItem(placement: .topBarTrailing) {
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
            #if targetEnvironment(simulator)
            .task {
                let args = ProcessInfo.processInfo.arguments
                if store.activeChatTaskID == nil {
                    if let idx = args.firstIndex(of: "--veeco-sim-draft"), idx + 1 < args.count {
                        draftText = args[idx + 1]
                    }
                    if args.contains("--veeco-sim-focus") {
                        try? await Task.sleep(nanoseconds: 500_000_000)
                        isComposerFocused = true
                    }
                }
            }
            #endif
        }
    }

    // MARK: - Unified Session Switcher (New Chat + Recent Tasks + Recent Threads)

    private var sessionSwitcherMenu: some View {
        Menu {
            Button {
                Haptics.selection()
                isComposerFocused = false
                KeyboardHelper.dismiss()
                store.startNewThreadDraft()
            } label: {
                Label("新会话", systemImage: "plus")
            }

            if !store.recentActiveTasks.isEmpty {
                Section("最近任务会话") {
                    ForEach(store.recentActiveTasks.prefix(12)) { task in
                        Button {
                            Haptics.selection()
                            isComposerFocused = false
                            KeyboardHelper.dismiss()
                            store.openTaskInChat(id: task.id)
                        } label: {
                            Label(
                                task.title,
                                systemImage: store.activeChatTaskID == task.id ? "checkmark" : task.statusSymbol
                            )
                        }
                    }
                }
            }

            if !store.scopedThreads.isEmpty {
                Section("对话助手记录") {
                    ForEach(store.scopedThreads.prefix(8)) { th in
                        Button {
                            Haptics.selection()
                            isComposerFocused = false
                            KeyboardHelper.dismiss()
                            Task { await store.loadThread(id: th.id) }
                        } label: {
                            Label(
                                th.title,
                                systemImage: store.activeThreadID == th.id ? "checkmark" : "bubble.left"
                            )
                        }
                    }
                }
            }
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
            .frame(maxWidth: 220)
        }
    }

    // MARK: - Empty New Chat Canvas

    private var emptyChatCanvas: some View {
        ScrollView {
            VStack(spacing: 24) {
                Spacer(minLength: 42)

                VStack(spacing: 10) {
                    ZStack {
                        RoundedRectangle(cornerRadius: 16, style: .continuous)
                            .fill(Color.primary)
                            .frame(width: 48, height: 48)
                        Image(systemName: "sparkles")
                            .font(.system(size: 22, weight: .semibold))
                            .foregroundStyle(Color(.systemBackground))
                    }

                    Text("新会话")
                        .font(.title2.weight(.bold))
                        .foregroundStyle(.primary)

                    Text(
                        selectedAgent == "chat"
                            ? "轻量对话起草任务、接入知识库或查询工作台状态。"
                            : "直接输入需求或附图，发送即由 \(TextClean.agentDisplayName(selectedAgent)) 在 Mac 工作台执行并实时回传。"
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
                LazyVStack(alignment: .leading, spacing: 18) {
                    ForEach(thread.messages) { msg in
                        messageRow(msg, galleryImages: threadGalleryImages)
                            .id(msg.id)
                    }

                    if store.isSendingChat {
                        HStack(spacing: 8) {
                            ProgressView()
                                .controlSize(.small)
                            Text("\(TextClean.agentDisplayName(selectedAgent == "auto" ? "chat" : selectedAgent)) 思考与整理中…")
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                        }
                        .padding(.horizontal, 16)
                        .id("sending-indicator")
                    }
                }
                .padding(.vertical, 16)
            }
            .scrollDismissesKeyboard(.interactively)
            .dismissKeyboardOnTap()
            .onAppear {
                if let lastID = thread.messages.last?.id {
                    proxy.scrollTo(lastID, anchor: .bottom)
                }
            }
            .onChange(of: thread.messages.count) { _, _ in
                if let lastID = thread.messages.last?.id {
                    withAnimation(.easeOut(duration: 0.2)) {
                        proxy.scrollTo(lastID, anchor: .bottom)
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
                    store.openTaskInChat(id: task.id)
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

    // MARK: - Unified Native Composer Card (Attachments + TextField + Controls)

    private var composerBar: some View {
        let slotsLeft = max(0, TextClean.maxAttachments - pendingAttachments.count)
        let hasAttachments = !pendingAttachments.isEmpty || isUploadingAttachments

        return VStack(alignment: .leading, spacing: 0) {
            ComposerAttachmentsStrip(
                attachments: pendingAttachments,
                isUploading: isUploadingAttachments,
                horizontalPadding: 12
            ) { removeID in
                pendingAttachments.removeAll { $0.id == removeID }
            }

            TextField(
                selectedAgent == "chat" ? "向对话助手提问或起草提案…" : "输入需求、交办任务或附带图片…",
                text: $draftText,
                axis: .vertical
            )
            .font(.body)
            .lineLimit(1...5)
            .focused($isComposerFocused)
            .padding(.horizontal, 14)
            .padding(.top, hasAttachments ? 6 : 11)
            .padding(.bottom, 6)

            // Integrated Bottom Action Row
            HStack(spacing: 6) {
                PhotosPicker(
                    selection: $selectedPhotos,
                    maxSelectionCount: max(1, slotsLeft),
                    matching: .images
                ) {
                    Image(systemName: "plus")
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(slotsLeft > 0 ? .primary : .tertiary)
                        .frame(width: 30, height: 30)
                        .background(VeecoPalette.composerChipFill, in: Circle())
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
                    HStack(spacing: 5) {
                        // Project / org line menu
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
                            composerChip(icon: "folder", label: store.lineName(for: effectiveLineID))
                        }

                        // Engine menu
                        Menu {
                            ForEach(store.availableEngines, id: \.self) { eng in
                                Button {
                                    selectedAgent = eng
                                    Haptics.selection()
                                } label: {
                                    Label(
                                        TextClean.agentDisplayName(eng),
                                        systemImage: selectedAgent == eng ? "checkmark" : (eng == "chat" ? "bubble.left" : "sparkles")
                                    )
                                }
                            }
                        } label: {
                            composerChip(
                                icon: selectedAgent == "chat" ? "bubble.left" : "sparkles",
                                label: TextClean.agentDisplayName(selectedAgent)
                            )
                        }

                        // Execution mode menu (when dispatching a task from New Chat)
                        if !isInExistingThread && selectedAgent != "chat" {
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
                                composerChip(icon: execMode.symbol, label: execMode.shortTitle)
                            }
                        }
                    }
                }

                if isComposerFocused {
                    Button {
                        Haptics.light()
                        isComposerFocused = false
                        KeyboardHelper.dismiss()
                    } label: {
                        Image(systemName: "keyboard.chevron.compact.down")
                            .font(.system(size: 13, weight: .medium))
                            .foregroundStyle(.secondary)
                            .frame(width: 30, height: 30)
                            .background(VeecoPalette.composerChipFill, in: Circle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("收起键盘")
                    .transition(.scale(scale: 0.85).combined(with: .opacity))
                }

                Button {
                    sendCurrentDraft()
                } label: {
                    Group {
                        if store.isSendingChat || isDispatchingTask {
                            ProgressView()
                                .controlSize(.small)
                                .tint(Color(.systemBackground))
                        } else {
                            Image(systemName: "arrow.up")
                                .font(.system(size: 14, weight: .bold))
                                .foregroundStyle(canSend ? Color(.systemBackground) : Color.secondary)
                        }
                    }
                    .frame(width: 32, height: 32)
                    .background(canSend ? Color.primary : Color.primary.opacity(0.08), in: Circle())
                }
                .buttonStyle(.plain)
                .disabled(!canSend || store.isSendingChat || isDispatchingTask || isUploadingAttachments)
                .accessibilityLabel("发送消息")
            }
            .padding(.horizontal, 8)
            .padding(.bottom, 7)
        }
        .background(VeecoPalette.composerFill, in: RoundedRectangle(cornerRadius: 22, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 22, style: .continuous)
                .strokeBorder(
                    isComposerFocused ? VeecoPalette.composerFocusedBorder : VeecoPalette.composerBorder,
                    lineWidth: 0.8
                )
        )
        .padding(.horizontal, 12)
        .padding(.top, 6)
        .padding(.bottom, isComposerFocused ? 6 : 8)
        .background(Color(.systemBackground))
        .animation(.snappy(duration: 0.18), value: isComposerFocused)
    }

    private func composerChip(icon: String, label: String) -> some View {
        HStack(spacing: 3.5) {
            Image(systemName: icon)
                .font(.system(size: 10.5, weight: .medium))
            Text(label)
                .font(.caption.weight(.medium))
                .lineLimit(1)
            Image(systemName: "chevron.down")
                .font(.system(size: 8, weight: .semibold))
                .foregroundStyle(.secondary)
        }
        .foregroundStyle(.primary)
        .padding(.horizontal, 8)
        .frame(height: 28)
        .background(VeecoPalette.composerChipFill, in: Capsule())
    }

    private var canSend: Bool {
        !draftText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !pendingAttachments.isEmpty
    }

    private func uploadPickedPhotos(_ items: [PhotosPickerItem]) async {
        let slotsLeft = max(0, TextClean.maxAttachments - pendingAttachments.count)
        guard slotsLeft > 0 else {
            store.showToast("单条消息最多附带 \(TextClean.maxAttachments) 张图片", isError: true)
            return
        }
        isUploadingAttachments = true
        defer { isUploadingAttachments = false }
        var added = 0
        for (idx, item) in items.prefix(slotsLeft).enumerated() {
            if let data = try? await item.loadTransferable(type: Data.self) {
                do {
                    let att = try await store.api.uploadImage(
                        line: effectiveLineID,
                        filename: "chat_\(pendingAttachments.count + idx + 1).jpg",
                        data: data
                    )
                    pendingAttachments.append(att)
                    added += 1
                } catch {
                    store.showToast(error.localizedDescription, isError: true)
                }
            }
        }
        if added > 0 { Haptics.light() }
    }

    private func sendCurrentDraft() {
        let trimmed = draftText.trimmingCharacters(in: .whitespacesAndNewlines)
        let atts = pendingAttachments
        guard !trimmed.isEmpty || !atts.isEmpty else { return }
        guard !store.isSendingChat && !isDispatchingTask else { return }

        draftText = ""
        pendingAttachments = []
        isComposerFocused = false
        KeyboardHelper.dismiss()

        // Match Web agentForm routing:
        // In New Chat, non-"chat" engines dispatch directly as a Task Session and open it live.
        let willDispatchTask = !isInExistingThread && selectedAgent != "chat"
        if willDispatchTask {
            Task {
                isDispatchingTask = true
                defer { isDispatchingTask = false }
                let body = trimmed.isEmpty ? "分析所附图片内容并给出结论" : trimmed
                let firstLine = trimmed.components(separatedBy: .newlines).first?
                    .trimmingCharacters(in: CharacterSet(charactersIn: "#*- ")) ?? ""
                let title = firstLine.count > 36
                    ? String(firstLine.prefix(35)) + "…"
                    : (firstLine.isEmpty ? "图片交办任务" : firstLine)
                let runImmediately = execMode != .review
                do {
                    let newID = try await store.api.submitTask(
                        line: effectiveLineID,
                        title: title,
                        body: body,
                        agent: selectedAgent,
                        execMode: execMode == .sandbox ? "sandbox" : "full",
                        planMode: execMode == .plan,
                        priority: 1,
                        runImmediately: runImmediately,
                        attachmentIDs: atts.map(\.id),
                        requestID: UUID().uuidString
                    )
                    Haptics.success()
                    if runImmediately, let newID, !newID.isEmpty {
                        store.openTaskInChat(id: newID)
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
                await store.sendChatMessage(trimmed, line: effectiveLineID, agent: selectedAgent, attachments: atts)
            }
        }
    }
}
