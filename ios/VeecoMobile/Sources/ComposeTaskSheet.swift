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
    @State private var uploadedAttachmentIDs: [String] = []
    @State private var isUploading = false
    @State private var isSubmitting = false
    @State private var requestID = UUID().uuidString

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
            case .review: return "仅加入「待拍板」清单，确认后才执行"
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
                        .overlay(alignment: .topLeading) {
                            if promptBody.isEmpty {
                                Text("描述你想交办的工作、问题或材料…")
                                    .foregroundStyle(.tertiary)
                                    .padding(.top, 8)
                                    .padding(.leading, 4)
                                    .allowsHitTesting(false)
                            }
                        }

                    let attCount = uploadedAttachmentIDs.count
                    let uploadingNow = isUploading
                    PhotosPicker(
                        selection: $selectedPhotos,
                        maxSelectionCount: 4,
                        matching: .images
                    ) {
                        HStack {
                            Label(
                                attCount == 0 ? "附带图片（最多 4 张）" : "已附带 \(attCount) 张图片",
                                systemImage: "photo.on.rectangle"
                            )
                            Spacer()
                            if uploadingNow {
                                ProgressView().controlSize(.small)
                            }
                        }
                    }
                    .onChange(of: selectedPhotos) { _, items in
                        Task { await uploadSelectedPhotos(items) }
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
                    .disabled(isSubmitting || isUploading || (promptBody.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && uploadedAttachmentIDs.isEmpty))
                }
            }
            .onAppear {
                if selectedLineID.isEmpty {
                    selectedLineID = store.defaultLineID
                }
            }
        }
    }

    private func uploadSelectedPhotos(_ items: [PhotosPickerItem]) async {
        guard !items.isEmpty else { return }
        isUploading = true
        defer { isUploading = false }
        var ids: [String] = []
        for (index, item) in items.enumerated() {
            if let data = try? await item.loadTransferable(type: Data.self) {
                if let aid = try? await store.api.uploadImage(line: effectiveLine, filename: "ios_\(index + 1).jpg", data: data) {
                    ids.append(aid)
                }
            }
        }
        uploadedAttachmentIDs = ids
    }

    private func submit() async {
        let raw = promptBody.trimmingCharacters(in: .whitespacesAndNewlines)
        let body = raw.isEmpty ? "分析所附图片内容并给出结论" : raw
        let firstLine = body.components(separatedBy: .newlines).first?
            .trimmingCharacters(in: CharacterSet(charactersIn: "#*- ")) ?? ""
        let title = firstLine.count > 36 ? String(firstLine.prefix(35)) + "…" : (firstLine.isEmpty ? "移动端交办任务" : firstLine)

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
                attachmentIDs: uploadedAttachmentIDs,
                requestID: requestID
            )
            Haptics.success()
            store.showToast(approvalMode == .review ? "已加入待拍板清单" : "已下发到 Mac 工作台执行")
            await store.refresh(force: true)
            dismiss()
        } catch {
            Haptics.error()
            store.showToast(error.localizedDescription, isError: true)
        }
    }
}
