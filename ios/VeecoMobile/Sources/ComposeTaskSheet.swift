import PhotosUI
import SwiftUI

struct ComposeTaskSheet: View {
    @Environment(WorkbenchStore.self) private var store
    @Environment(\.dismiss) private var dismiss

    @State private var promptBody: String = ""
    @State private var selectedLineID: String = ""
    @State private var selectedAgent: String = "auto"
    @State private var approvalMode: ApprovalMode = .turbo
    @State private var priority: Int = 1
    @State private var selectedPhotos: [PhotosPickerItem] = []
    @State private var uploadedAttachments: [UploadedAttachment] = []
    @State private var isUploading = false
    @State private var isSubmitting = false
    @State private var requestID = UUID().uuidString
    @State private var imageGallery: ImageGalleryPresentation?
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
                        matching: .images
                    ) {
                        HStack {
                            Label(
                                attCount == 0
                                    ? "附带图片（最多 \(TextClean.maxAttachments) 张）"
                                    : "已附带 \(attCount) / \(TextClean.maxAttachments) 张图片",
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

                    if !uploadedAttachments.isEmpty {
                        ScrollView(.horizontal, showsIndicators: false) {
                            HStack(spacing: 8) {
                                ForEach(uploadedAttachments) { att in
                                    ZStack(alignment: .topTrailing) {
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
                            Text(TextClean.agentDisplayName(eng)).tag(eng)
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
            }
            .fullScreenCover(item: $imageGallery) { presentation in
                ImageGalleryLightbox(items: presentation.items, initialID: presentation.initialID)
            }
        }
    }

    private func uploadSelectedPhotos(_ items: [PhotosPickerItem]) async {
        guard !items.isEmpty else { return }
        let slotsLeft = max(0, TextClean.maxAttachments - uploadedAttachments.count)
        guard slotsLeft > 0 else {
            store.showToast("单条任务最多附带 \(TextClean.maxAttachments) 张图片", isError: true)
            return
        }
        isUploading = true
        defer { isUploading = false }
        var added = 0
        for (index, item) in items.prefix(slotsLeft).enumerated() {
            if let data = try? await item.loadTransferable(type: Data.self) {
                do {
                    let att = try await store.api.uploadImage(line: effectiveLine, filename: "ios_\(uploadedAttachments.count + index + 1).jpg", data: data)
                    uploadedAttachments.append(att)
                    added += 1
                } catch {
                    store.showToast(error.localizedDescription, isError: true)
                }
            }
        }
        if added > 0 { Haptics.light() }
    }

    private func submit() async {
        isBodyFocused = false
        KeyboardHelper.dismiss()
        let raw = promptBody.trimmingCharacters(in: .whitespacesAndNewlines)
        let body = raw.isEmpty ? "分析所附图片内容并给出结论" : raw
        let firstLine = raw.components(separatedBy: .newlines).first?
            .trimmingCharacters(in: CharacterSet(charactersIn: "#*- ")) ?? ""
        let title = firstLine.count > 36 ? String(firstLine.prefix(35)) + "…" : (firstLine.isEmpty ? "图片交办任务" : firstLine)

        isSubmitting = true
        defer { isSubmitting = false }
        do {
            _ = try await store.api.submitTask(
                line: effectiveLine,
                title: title,
                body: body,
                agent: selectedAgent,
                execMode: approvalMode == .sandbox ? "sandbox" : "full",
                planMode: approvalMode == .plan,
                priority: priority,
                runImmediately: approvalMode != .review,
                attachmentIDs: uploadedAttachments.map(\.id),
                requestID: requestID
            )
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
