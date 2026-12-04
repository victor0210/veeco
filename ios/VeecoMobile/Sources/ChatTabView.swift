import SwiftUI

struct ChatTabView: View {
    @Environment(WorkbenchStore.self) private var store
    @State private var draftText: String = ""
    @State private var selectedAgent: String = "auto"
    @State private var chatLineID: String = ""
    @State private var showComposeSheet = false
    @FocusState private var isComposerFocused: Bool

    private var effectiveLineID: String {
        if !chatLineID.isEmpty { return chatLineID }
        if let tLine = store.activeThread?.line, !tLine.isEmpty { return tLine }
        return store.defaultLineID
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
            .toolbar {
                ToolbarItem(placement: .principal) {
                    threadSwitcherMenu
                }
                ToolbarItem(placement: .topBarLeading) {
                    Button {
                        Haptics.light()
                        store.startNewThreadDraft()
                    } label: {
                        Image(systemName: "plus.bubble")
                            .font(.body.weight(.medium))
                    }
                    .accessibilityLabel("新建对话")
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        Haptics.light()
                        showComposeSheet = true
                    } label: {
                        Image(systemName: "square.and.pencil")
                            .font(.body.weight(.medium))
                    }
                    .accessibilityLabel("表单交办")
                }
            }
            .sheet(isPresented: $showComposeSheet) {
                ComposeTaskSheet()
            }
            .task {
                if store.activeThread == nil, let latest = store.scopedThreads.first {
                    await store.loadThread(id: latest.id)
                }
            }
        }
    }

    // MARK: - Header Thread Menu

    private var threadSwitcherMenu: some View {
        Menu {
            Button {
                Haptics.selection()
                store.startNewThreadDraft()
            } label: {
                Label("新建对话", systemImage: "plus")
            }

            if !store.scopedThreads.isEmpty {
                Section("最近对话") {
                    ForEach(store.scopedThreads.prefix(10)) { th in
                        Button {
                            Haptics.selection()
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
                Text(store.activeThread?.title ?? "新对话")
                    .font(.headline)
                    .foregroundStyle(.primary)
                    .lineLimit(1)
                Image(systemName: "chevron.down")
                    .font(.caption2.weight(.semibold))
                    .foregroundStyle(.secondary)
            }
        }
    }

    // MARK: - Empty Canvas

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

                    Text("你好，接下来推进什么？")
                        .font(.title2.weight(.bold))
                        .foregroundStyle(.primary)

                    Text("直接描述需求、梳理待办，或让 Agent 起草可一键确认的任务。")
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
        }
        .scrollDismissesKeyboard(.interactively)
    }

    // MARK: - Conversation Stream (Borderless Assistant Canvas)

    private func conversationStream(_ thread: AgentThreadDetail) -> some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 18) {
                    ForEach(thread.messages) { msg in
                        messageRow(msg)
                            .id(msg.id)
                    }

                    if store.isSendingChat {
                        HStack(spacing: 8) {
                            ProgressView()
                                .controlSize(.small)
                            Text("\(TextClean.agentDisplayName(selectedAgent)) 思考与整理中…")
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
    private func messageRow(_ msg: AgentMessage) -> some View {
        if msg.role == "user" {
            HStack {
                Spacer(minLength: 48)
                Text(msg.content)
                    .font(.body)
                    .foregroundStyle(.primary)
                    .padding(.horizontal, 14)
                    .padding(.vertical, 10)
                    .background(Color.primary.opacity(0.08), in: RoundedRectangle(cornerRadius: 18, style: .continuous))
                    .textSelection(.enabled)
            }
            .padding(.horizontal, 16)
        } else {
            // Flat on canvas (matching Style D VEECO-UI-004: no double card border on assistant replies)
            VStack(alignment: .leading, spacing: 10) {
                if !msg.content.isEmpty {
                    MarkdownContentView(markdown: msg.content)
                }

                if !msg.cards.isEmpty {
                    VStack(spacing: 10) {
                        ForEach(msg.cards) { card in
                            inlineProposalCard(card)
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

    private func inlineProposalCard(_ card: AgentInlineCard) -> some View {
        let isProposal = card.kind.contains("proposal")
        let isConfirmed = card.status == "confirmed" || card.status == "done"

        return VeecoCard(borderColor: VeecoPalette.info.opacity(0.3)) {
            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    StatusPill(
                        text: isProposal ? "待确认提案" : (card.kind == "candidate" ? "待确认任务" : "工作台卡片"),
                        tone: isConfirmed ? .ok : .info,
                        showDot: !isConfirmed
                    )
                    Spacer()
                    if !card.line.isEmpty {
                        Text(store.lineName(for: card.line))
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }

                if !card.title.isEmpty {
                    Text(card.title)
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(.primary)
                }
                if !card.summary.isEmpty {
                    Text(TextClean.markdownPreview(card.summary, maxLength: 120))
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                        .lineLimit(3)
                }

                if isProposal && !isConfirmed && !card.proposalId.isEmpty {
                    HStack(spacing: 10) {
                        Spacer()
                        SecondaryCapsuleButton(title: "忽略") {
                            Task { await store.dismissProposal(id: card.proposalId) }
                        }
                        PrimaryCapsuleButton(title: "确认并派工", systemImage: "checkmark") {
                            Task { await store.confirmProposal(id: card.proposalId) }
                        }
                    }
                    .padding(.top, 2)
                }
            }
        }
    }

    // MARK: - Composer Bar (Clean SF Symbols + Real Arrow-Up Send Button)

    private var composerBar: some View {
        VStack(spacing: 8) {
            // Compact context chips row
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) {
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
                        HStack(spacing: 5) {
                            Image(systemName: "folder")
                                .font(.caption.weight(.medium))
                            Text(store.lineName(for: effectiveLineID))
                                .font(.caption.weight(.medium))
                            Image(systemName: "chevron.down")
                                .font(.system(size: 9, weight: .semibold))
                                .foregroundStyle(.secondary)
                        }
                        .foregroundStyle(.primary)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 6)
                        .background(VeecoPalette.surface, in: Capsule())
                        .overlay(Capsule().strokeBorder(VeecoPalette.separator, lineWidth: 0.75))
                    }

                    Menu {
                        ForEach(store.availableEngines, id: \.self) { eng in
                            Button {
                                selectedAgent = eng
                                Haptics.selection()
                            } label: {
                                Label(
                                    TextClean.agentDisplayName(eng),
                                    systemImage: selectedAgent == eng ? "checkmark" : "sparkles"
                                )
                            }
                        }
                    } label: {
                        HStack(spacing: 5) {
                            Image(systemName: "sparkles")
                                .font(.caption.weight(.medium))
                            Text(TextClean.agentDisplayName(selectedAgent))
                                .font(.caption.weight(.medium))
                            Image(systemName: "chevron.down")
                                .font(.system(size: 9, weight: .semibold))
                                .foregroundStyle(.secondary)
                        }
                        .foregroundStyle(.primary)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 6)
                        .background(VeecoPalette.surface, in: Capsule())
                        .overlay(Capsule().strokeBorder(VeecoPalette.separator, lineWidth: 0.75))
                    }
                }
                .padding(.horizontal, 16)
            }

            // Input Capsule
            HStack(alignment: .bottom, spacing: 8) {
                TextField("向 Veeco 提问、起草任务或查询进度…", text: $draftText, axis: .vertical)
                    .font(.body)
                    .lineLimit(1...5)
                    .focused($isComposerFocused)
                    .padding(.vertical, 8)
                    .padding(.leading, 14)

                Button {
                    sendCurrentDraft()
                } label: {
                    Group {
                        if store.isSendingChat {
                            ProgressView()
                                .controlSize(.small)
                                .tint(Color(.systemBackground))
                        } else {
                            Image(systemName: "arrow.up")
                                .font(.system(size: 15, weight: .bold))
                                .foregroundStyle(canSend ? Color(.systemBackground) : Color.secondary)
                        }
                    }
                    .frame(width: 34, height: 34)
                    .background(canSend ? Color.primary : Color.primary.opacity(0.08), in: Circle())
                }
                .buttonStyle(.plain)
                .disabled(!canSend || store.isSendingChat)
                .padding(4)
                .accessibilityLabel("发送消息")
            }
            .background(VeecoPalette.surface, in: RoundedRectangle(cornerRadius: 22, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 22, style: .continuous)
                    .strokeBorder(VeecoPalette.separator, lineWidth: 0.8)
            )
            .padding(.horizontal, 16)
            .padding(.bottom, 10)
        }
        .padding(.top, 8)
        .background(Color(.systemBackground))
        .overlay(alignment: .top) {
            Divider().opacity(0.5)
        }
    }

    private var canSend: Bool {
        !draftText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    private func sendCurrentDraft() {
        let text = draftText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        draftText = ""
        isComposerFocused = false
        Task {
            await store.sendChatMessage(text, line: effectiveLineID, agent: selectedAgent)
        }
    }
}
