import PhotosUI
import SwiftUI

struct ComposeTaskSheet: View {
    @Environment(WorkbenchStore.self) private var store
    @Environment(\.dismiss) private var dismiss

    @State private var promptBody: String = ""
    @State private var selectedLineID: String = ""
    @State private var selectedAgent: String = ""
    @State private var selectedModelParams = ModelParams()
    @State private var hasInitializedAgent = false
    @State private var hasManuallyPickedAgent = false
    @State private var approvalMode: ApprovalMode = .turbo
    @State private var priority: Int = 1
    @State private var selectedPhotos: [PhotosPickerItem] = []
    @State private var uploadedAttachments: [UploadedAttachment] = []
    @State private var uploadingItems: [UploadingPhotoItem] = []
    @State private var isUploading = false
    @State private var isSubmitting = false
    @State private var requestID = UUID().uuidString
    @State private var imageGallery: ImageGalleryPresentation?
    @State private var videoPlayer: VideoPlayerPresentation?
    @FocusState private var isBodyFocused: Bool

    enum ApprovalMode: String, CaseIterable, Identifiable {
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

        var subtitle: String {
            switch self {
            case .turbo: return "下发后在已授权范围内直接执行"
            case .plan: return "先输出执行方案，等你批准后再动手"
            case .review: return "仅加入「任务 → 待处理」，确认后才执行"
            case .sandbox: return "只读分析与起草，不改动本机文件"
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

    private var effectiveLine: String {
        if !selectedLineID.isEmpty { return selectedLineID }
        return store.defaultLineID
    }

    var body: some View {
        NavigationStack {
            Form {
                Section("任务指令") {
                    TextEditor(text: $promptBody)
                        .frame(minHeight: 110)
                        .focused($isBodyFocused)
                        .overlay(alignment: .topLeading) {
                            if promptBody.isEmpty {
                                Text("描述你想交办的工作、问题或材料…")
                                    .foregroundStyle(.tertiary)
                                    .padding(.top, 8)
                                    .padding(.leading, 4)
                                    .allowsHitTesting(false)
                            }
                        }

                    let attCount = uploadedAttachments.count
                    let remaining = max(0, TextClean.maxAttachments - attCount)
                    let uploadingNow = isUploading
                    PhotosPicker(
                        selection: $selectedPhotos,
                        maxSelectionCount: max(1, remaining),
                        matching: .any(of: [.images, .videos])
                    ) {
                        HStack {
                            Label(
                                attCount == 0
                                    ? "附带图片或视频（最多 \(TextClean.maxAttachments) 个）"
                                    : "已附带 \(attCount) / \(TextClean.maxAttachments) 个附件",
                                systemImage: "photo.on.rectangle"
                            )
                            Spacer()
                            if uploadingNow {
                                ProgressView().controlSize(.small)
                            }
                        }
                    }
                    .disabled(remaining == 0 || uploadingNow)
                    .onChange(of: selectedPhotos) { _, items in
                        guard !items.isEmpty else { return }
                        Task {
                            await uploadSelectedPhotos(items)
                            selectedPhotos = []
                        }
                    }

                    if !uploadedAttachments.isEmpty || !uploadingItems.isEmpty {
                        ScrollView(.horizontal, showsIndicators: false) {
                            HStack(spacing: 8) {
                                ForEach(uploadedAttachments) { att in
                                    ZStack(alignment: .topTrailing) {
                                        if att.isVideo {
                                            Button {
                                                Haptics.light()
                                                videoPlayer = VideoPlayerPresentation(id: att.id, title: att.filename, path: att.resolvedPath)
                                            } label: {
                                                ZStack {
                                                    if let poster = att.posterPath {
                                                        AuthenticatedRemoteImage(path: poster, contentMode: .fill)
                                                    } else {
                                                        Color(.tertiarySystemFill)
                                                        Image(systemName: "video.fill")
                                                            .font(.caption)
                                                            .foregroundStyle(.secondary)
                                                    }
                                                    Circle()
                                                        .fill(Color.black.opacity(0.62))
                                                        .frame(width: 24, height: 24)
                                                        .overlay(
                                                            Image(systemName: "play.fill")
                                                                .font(.system(size: 10, weight: .bold))
                                                                .foregroundStyle(.white)
                                                                .offset(x: 0.5)
                                                        )
                                                }
                                                .frame(width: 64, height: 56)
                                                .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                                                .overlay(alignment: .bottomTrailing) {
                                                    if let dur = att.formattedDuration {
                                                        Text(dur)
                                                            .font(.system(size: 9, weight: .semibold).monospacedDigit())
                                                            .foregroundStyle(.white)
                                                            .padding(.horizontal, 4)
                                                            .padding(.vertical, 1)
                                                            .background(Color.black.opacity(0.7), in: RoundedRectangle(cornerRadius: 4, style: .continuous))
                                                            .padding(3)
                                                    }
                                                }
                                            }
                                            .buttonStyle(.plain)
                                        } else {
                                            Button {
                                                Haptics.light()
                                                let items = uploadedAttachments.filter(\.isImage).map {
                                                    GalleryImageItem(id: $0.id, title: $0.filename, path: $0.resolvedPath)
                                                }
                                                if !items.isEmpty {
                                                    imageGallery = ImageGalleryPresentation(items: items, initialID: att.id)
                                                }
                                            } label: {
                                                AuthenticatedRemoteImage(path: att.resolvedPath, contentMode: .fill)
                                                    .frame(width: 56, height: 56)
                                                    .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                                            }
                                            .buttonStyle(.plain)
                                        }
                                        Button {
                                            uploadedAttachments.removeAll { $0.id == att.id }
                                        } label: {
                                            Image(systemName: "xmark.circle.fill")
                                                .font(.system(size: 16))
                                                .symbolRenderingMode(.palette)
                                                .foregroundStyle(Color(.systemBackground), Color.primary.opacity(0.82))
                                        }
                                        .offset(x: 4, y: -4)
                                        .buttonStyle(.plain)
                                    }
                                    .padding(.top, 5)
                                }

                                ForEach(uploadingItems) { item in
                                    ZStack {
                                        if let preview = item.preview {
                                            Image(uiImage: preview)
                                                .resizable()
                                                .aspectRatio(contentMode: .fill)
                                                .frame(width: 56, height: 56)
                                                .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                                                .overlay(
                                                    RoundedRectangle(cornerRadius: 10, style: .continuous)
                                                        .fill(Color.black.opacity(0.42))
                                                )
                                            VStack(spacing: 2) {
                                                if let p = item.progress, p > 0 {
                                                    ProgressView(value: min(max(p, 0), 1))
                                                        .progressViewStyle(.circular)
                                                        .controlSize(.mini)
                                                        .tint(.white)
                                                } else {
                                                    ProgressView().controlSize(.small).tint(.white)
                                                }
                                                if let label = item.statusLabel, !label.isEmpty {
                                                    Text(label)
                                                        .font(.system(size: 9, weight: .semibold).monospacedDigit())
                                                        .foregroundStyle(.white)
                                                        .lineLimit(1)
                                                }
                                            }
                                        } else {
                                            VStack(spacing: 3) {
                                                ProgressView().controlSize(.small)
                                                if let label = item.statusLabel, !label.isEmpty {
                                                    Text(label)
                                                        .font(.caption2.monospacedDigit())
                                                        .foregroundStyle(.secondary)
                                                        .lineLimit(1)
                                                }
                                            }
                                            .frame(width: 56, height: 56)
                                            .background(Color(.tertiarySystemFill), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                                        }
                                    }
                                    .padding(.top, 5)
                                }
                            }
                        }
                    }
                }

                Section("归属与执行引擎") {
                    if !store.state.lines.isEmpty {
                        Picker("项目组织线", selection: $selectedLineID) {
                            ForEach(store.state.lines) { org in
                                Text(org.name).tag(org.id)
                            }
                        }
                    }

                    Picker("执行引擎", selection: $selectedAgent) {
                        ForEach(store.availableEngines, id: \.self) { eng in
                            Text(store.agentDisplayName(eng)).tag(eng)
                        }
                    }

                    if let spec = store.agentModelSpec(for: selectedAgent) {
                        if !spec.models.isEmpty {
                            Picker("模型", selection: $selectedModelParams.model) {
                                Text(spec.effectiveDefaultModel.isEmpty
                                     ? "默认模型"
                                     : "默认 (\(TextClean.shortModelDisplayName(spec.effectiveDefaultModel)))").tag("")
                                ForEach(spec.models) { m in
                                    Text(m.label).tag(m.id)
                                }
                            }
                        }
                        if !spec.capabilities.efforts.isEmpty {
                            Picker("思考深度", selection: $selectedModelParams.effort) {
                                Text("默认").tag("")
                                ForEach(spec.capabilities.efforts, id: \.self) { eff in
                                    Text(TextClean.effortDisplayName(eff)).tag(eff)
                                }
                            }
                        }
                        if !spec.capabilities.speeds.isEmpty {
                            Picker("推理速度", selection: $selectedModelParams.speed) {
                                Text("默认").tag("")
                                ForEach(spec.capabilities.speeds, id: \.self) { spd in
                                    Text(TextClean.speedDisplayName(spd)).tag(spd)
                                }
                            }
                        }
                    }

                    Picker("优先级", selection: $priority) {
                        Text("低").tag(0)
                        Text("普通").tag(1)
                        Text("高").tag(2)
                    }
                    .pickerStyle(.segmented)
                }

                Section("审批方式") {
                    ForEach(ApprovalMode.allCases) { mode in
                        Button {
                            approvalMode = mode
                            Haptics.selection()
                        } label: {
                            HStack(spacing: 12) {
                                Image(systemName: mode.symbol)
                                    .font(.body.weight(.medium))
                                    .foregroundStyle(approvalMode == mode ? Color.primary : .secondary)
                                    .frame(width: 24)
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(mode.title)
                                        .font(.subheadline.weight(.semibold))
                                        .foregroundStyle(.primary)
                                    Text(mode.subtitle)
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                                Spacer()
                                if approvalMode == mode {
                                    Image(systemName: "checkmark")
                                        .font(.subheadline.weight(.semibold))
                                        .foregroundStyle(.primary)
                                }
                            }
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
            .scrollDismissesKeyboard(.interactively)
            .navigationTitle("新建任务")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("取消") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(approvalMode == .review ? "存入待确认" : "下发执行") {
                        Task { await submit() }
                    }
                    .fontWeight(.semibold)
                    .disabled(isSubmitting || isUploading || (promptBody.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && uploadedAttachments.isEmpty))
                }
                ToolbarItemGroup(placement: .keyboard) {
                    Spacer()
                    Button("收起") {
                        isBodyFocused = false
                        KeyboardHelper.dismiss()
                    }
                }
            }
            .onAppear {
                if selectedLineID.isEmpty {
                    selectedLineID = store.defaultLineID
                }
                if !hasInitializedAgent {
                    selectedAgent = store.defaultAgent(forLine: effectiveLine)
                    selectedModelParams = store.defaultModelParams(forLine: effectiveLine, agent: selectedAgent)
                    hasInitializedAgent = true
                }
            }
            .onChange(of: selectedLineID) { _, newLine in
                if !hasManuallyPickedAgent {
                    selectedAgent = store.defaultAgent(forLine: newLine)
                    selectedModelParams = store.defaultModelParams(forLine: newLine, agent: selectedAgent)
                }
            }
            .onChange(of: selectedAgent) { oldVal, newVal in
                guard hasInitializedAgent, !oldVal.isEmpty, oldVal != newVal else { return }
                hasManuallyPickedAgent = true
                selectedModelParams = store.defaultModelParams(forLine: effectiveLine, agent: newVal)
                store.recordPreferredAgent(newVal, line: effectiveLine, modelParams: selectedModelParams)
            }
            .fullScreenCover(item: $imageGallery) { presentation in
                ImageGalleryLightbox(items: presentation.items, initialID: presentation.initialID)
            }
            .fullScreenCover(item: $videoPlayer) { presentation in
                AuthenticatedVideoPlayerSheet(presentation: presentation)
            }
        }
    }

    private func uploadSelectedPhotos(_ items: [PhotosPickerItem]) async {
        guard !items.isEmpty else { return }
        isUploading = true
        defer {
            isUploading = false
            uploadingItems = []
        }
        await store.uploadPickedPhotos(
            items,
            line: effectiveLine,
            filenamePrefix: "ios",
            existingCount: uploadedAttachments.count,
            onPlaceholdersInit: { placeholders in
                uploadingItems = placeholders
            },
            onPlaceholderPreview: { pid, thumb in
                if let pos = uploadingItems.firstIndex(where: { $0.id == pid }) {
                    uploadingItems[pos].preview = thumb
                }
            },
            onPlaceholderProgress: { pid, label, prog in
                if let pos = uploadingItems.firstIndex(where: { $0.id == pid }) {
                    uploadingItems[pos].statusLabel = label
                    uploadingItems[pos].progress = prog
                }
            },
            onPlaceholderFinished: { pid, att in
                uploadingItems.removeAll { $0.id == pid }
                if let att {
                    uploadedAttachments.append(att)
                }
            }
        )
    }

    private func submit() async {
        isBodyFocused = false
        KeyboardHelper.dismiss()
        let raw = promptBody.trimmingCharacters(in: .whitespacesAndNewlines)
        let body = raw.isEmpty ? TextClean.defaultAttachmentPrompt(for: uploadedAttachments, kind: "analyze") : raw
        let firstLine = raw.components(separatedBy: .newlines).first?
            .trimmingCharacters(in: CharacterSet(charactersIn: "#*- ")) ?? ""
        let emptyTitle = uploadedAttachments.contains(where: \.isVideo) ? "视频交办任务" : "图片交办任务"
        let title = firstLine.count > 36 ? String(firstLine.prefix(35)) + "…" : (firstLine.isEmpty ? emptyTitle : firstLine)
        let chosenAgent = selectedAgent.isEmpty ? store.defaultAgent(forLine: effectiveLine) : selectedAgent

        isSubmitting = true
        defer { isSubmitting = false }
        do {
            _ = try await store.api.submitTask(
                line: effectiveLine,
                title: title,
                body: body,
                agent: chosenAgent,
                execMode: approvalMode == .sandbox ? "sandbox" : "full",
                planMode: approvalMode == .plan,
                priority: priority,
                runImmediately: approvalMode != .review,
                attachmentIDs: uploadedAttachments.map(\.id),
                requestID: requestID,
                modelParams: selectedModelParams
            )
            store.recordPreferredAgent(chosenAgent, line: effectiveLine, modelParams: selectedModelParams)
            Haptics.success()
            store.showToast(approvalMode == .review ? "已加入任务待处理清单" : "已下发到 Mac 工作台执行")
            await store.refresh(force: true)
            dismiss()
        } catch {
            Haptics.error()
            store.showToast(error.localizedDescription, isError: true)
        }
    }
}
