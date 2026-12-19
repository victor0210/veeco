import SwiftUI
import UIKit

struct LiveStageSession: Codable, Identifiable, Sendable {
    var id: String { sessionId }
    let sessionId: String
    let taskId: String?
    let lineId: String?
    let mode: String
    let quality: String?
    let remainingSec: Int?
    let pilotActive: Bool?

    enum CodingKeys: String, CodingKey {
        case sessionId = "session_id"
        case taskId = "task_id"
        case lineId = "line_id"
        case mode
        case quality
        case remainingSec = "remaining_sec"
        case pilotActive = "pilot_active"
    }
}

struct LiveStageStartResponse: Codable, Sendable {
    let session: LiveStageSession
}

struct LiveStagePreflightResponse: Codable, Sendable {
    let ok: Bool
    let screenRecording: Bool?
    let accessibility: Bool?
    let secureInput: Bool?
    let keepAwakeSupported: Bool?
    let relay: LiveStageRelayCaps?

    enum CodingKeys: String, CodingKey {
        case ok
        case screenRecording = "screen_recording"
        case accessibility
        case secureInput = "secure_input"
        case keepAwakeSupported = "keep_awake_supported"
        case relay
    }
}

struct LiveStageRelayCaps: Codable, Sendable {
    let version: Int?
    let liveStage: Bool?

    enum CodingKeys: String, CodingKey {
        case version
        case liveStage = "live_stage"
    }
}

struct LiveStageSheet: View {
    @Environment(WorkbenchStore.self) private var store
    @Environment(\.dismiss) private var dismiss

    let taskId: String
    let lineId: String

    @State private var mode: String = "desktop"
    @State private var quality: String = "auto"
    @State private var session: LiveStageSession?
    @State private var frameImage: UIImage?
    @State private var isLoading: Bool = false
    @State private var statusText: String = "正在连接全屏实时界面…"
    @State private var errorMessage: String = ""
    @State private var keepAwake: Bool = true
    @State private var rightClickMode: Bool = false

    @State private var zoomScale: CGFloat = 1.0
    @State private var panOffset: CGSize = .zero

    @State private var pilotText: String = ""
    @State private var showSecretSheet: Bool = false
    @State private var secretInputText: String = ""
    @State private var pendingConfirmInstruction: String?
    @State private var pollTask: Task<Void, Never>?

    init(taskId: String = "", lineId: String = "personal") {
        self.taskId = taskId
        self.lineId = lineId
    }

    var body: some View {
        NavigationStack {
            VStack(spacing: 10) {
                Picker("画面模式", selection: $mode) {
                    Text("全屏桌面").tag("desktop")
                    Text("单窗口").tag("window")
                    Text("浏览器").tag("browser")
                }
                .pickerStyle(.segmented)
                .padding(.horizontal, 16)
                .onChange(of: mode) { _, next in
                    Task { await switchMode(next) }
                }

                // Live Canvas Viewer with Pinch-Zoom & Tap Coordinate Forwarding
                GeometryReader { geo in
                    ZStack {
                        RoundedRectangle(cornerRadius: 12)
                            .fill(Color(.secondarySystemBackground))
                        if let img = frameImage {
                            Image(uiImage: img)
                                .resizable()
                                .aspectRatio(contentMode: .fit)
                                .scaleEffect(zoomScale)
                                .offset(panOffset)
                                .gesture(
                                    MagnificationGesture()
                                        .onChanged { val in
                                            zoomScale = max(1.0, min(4.0, val))
                                        }
                                )
                                .simultaneousGesture(
                                    DragGesture()
                                        .onChanged { val in
                                            if zoomScale > 1.05 {
                                                panOffset = val.translation
                                            }
                                        }
                                        .onEnded { _ in
                                            if zoomScale <= 1.05 {
                                                panOffset = .zero
                                            }
                                        }
                                )
                                .contentShape(Rectangle())
                                .onTapGesture { loc in
                                    let imgSize = img.size
                                    let boxSize = geo.size
                                    guard imgSize.width > 0, imgSize.height > 0, boxSize.width > 0, boxSize.height > 0 else { return }
                                    let fitScale = min(boxSize.width / imgSize.width, boxSize.height / imgSize.height)
                                    let drawW = imgSize.width * fitScale
                                    let drawH = imgSize.height * fitScale
                                    let ox = (boxSize.width - drawW) / 2.0
                                    let oy = (boxSize.height - drawH) / 2.0
                                    let unzoomedX = ((loc.x - ox - panOffset.width) - drawW / 2.0) / max(1.0, zoomScale) + drawW / 2.0
                                    let unzoomedY = ((loc.y - oy - panOffset.height) - drawH / 2.0) / max(1.0, zoomScale) + drawH / 2.0
                                    let nx = max(0, min(1, unzoomedX / max(1, drawW)))
                                    let ny = max(0, min(1, unzoomedY / max(1, drawH)))
                                    Task { await sendTap(nx: nx, ny: ny) }
                                }
                        } else if !errorMessage.isEmpty {
                            VStack(spacing: 8) {
                                Image(systemName: "desktopcomputer.trianglebadge.exclamationmark")
                                    .font(.title2)
                                    .foregroundStyle(.secondary)
                                Text(errorMessage)
                                    .font(.footnote)
                                    .foregroundStyle(.secondary)
                                    .multilineTextAlignment(.center)
                                    .padding(.horizontal, 20)
                                Button("重试连接") {
                                    Task { await startSession() }
                                }
                                .buttonStyle(.borderedProminent)
                            }
                        } else {
                            ProgressView(statusText)
                                .font(.footnote)
                        }
                    }
                    .clipShape(RoundedRectangle(cornerRadius: 12))
                    .padding(.horizontal, 12)
                }

                // Control Bar: Keybar, Right-Click toggle, Secret Input, Zoom reset
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 8) {
                        Button(rightClickMode ? "右键中" : "左键") {
                            rightClickMode.toggle()
                        }
                        .buttonStyle(.bordered)
                        .tint(rightClickMode ? .orange : .accentColor)

                        Button("Enter") { Task { await sendKey("enter") } }
                            .buttonStyle(.bordered)
                        Button("Esc") { Task { await sendKey("escape") } }
                            .buttonStyle(.bordered)
                        Button("Tab") { Task { await sendKey("tab") } }
                            .buttonStyle(.bordered)
                        Button("上滚") { Task { await sendScroll(dy: 220) } }
                            .buttonStyle(.bordered)
                        Button("下滚") { Task { await sendScroll(dy: -220) } }
                            .buttonStyle(.bordered)
                        Button("安全输入") { showSecretSheet = true }
                            .buttonStyle(.bordered)
                        if zoomScale > 1.05 {
                            Button("重置缩放") {
                                zoomScale = 1.0
                                panOffset = .zero
                            }
                            .buttonStyle(.bordered)
                        }
                    }
                    .padding(.horizontal, 16)
                }

                // Voice/Text Pilot Bar
                HStack(spacing: 8) {
                    TextField("输入指令交由电脑端 Pilot 执行…", text: $pilotText)
                        .textFieldStyle(.roundedBorder)
                        .submitLabel(.send)
                        .onSubmit {
                            Task { await sendPilot(confirmed: false) }
                        }
                    Button("发送") {
                        Task { await sendPilot(confirmed: false) }
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(pilotText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || session == nil)
                }
                .padding(.horizontal, 16)

                HStack {
                    Text(statusText)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                    Spacer()
                    Button("交还 Agent") {
                        Task { await handbackAndClose() }
                    }
                    .buttonStyle(.bordered)
                    .tint(.green)
                }
                .padding(.horizontal, 16)
                .padding(.bottom, 10)
            }
            .navigationTitle("电脑实时界面")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("关闭") {
                        Task {
                            await stopSession()
                            dismiss()
                        }
                    }
                }
                ToolbarItem(placement: .primaryAction) {
                    Menu {
                        Button("自动画质") { quality = "auto"; Task { await switchQuality("auto") } }
                        Button("高清画质") { quality = "hd"; Task { await switchQuality("hd") } }
                        Button("流畅省流") { quality = "smooth"; Task { await switchQuality("smooth") } }
                    } label: {
                        Image(systemName: "slider.horizontal.3")
                    }
                }
            }
            .sheet(isPresented: $showSecretSheet) {
                NavigationStack {
                    Form {
                        Section {
                            SecureField("输入密码或验证码（直传，不进剪贴板与日志）", text: $secretInputText)
                        } footer: {
                            Text("内容仅通过安全键盘事件注入电脑端当前焦点输入框。")
                        }
                    }
                    .navigationTitle("安全输入")
                    .toolbar {
                        ToolbarItem(placement: .cancellationAction) {
                            Button("取消") {
                                secretInputText = ""
                                showSecretSheet = false
                            }
                        }
                        ToolbarItem(placement: .confirmationAction) {
                            Button("发送") {
                                let txt = secretInputText
                                secretInputText = ""
                                showSecretSheet = false
                                Task { await sendSecret(txt) }
                            }
                            .disabled(secretInputText.isEmpty)
                        }
                    }
                }
                .presentationDetents([.fraction(0.35)])
            }
            .alert("确认高危操作", isPresented: Binding(
                get: { pendingConfirmInstruction != nil },
                set: { if !$0 { pendingConfirmInstruction = nil } }
            )) {
                Button("取消", role: .cancel) { pendingConfirmInstruction = nil }
                Button("确认执行", role: .destructive) {
                    if let instr = pendingConfirmInstruction {
                        pilotText = instr
                        pendingConfirmInstruction = nil
                        Task { await sendPilot(confirmed: true) }
                    }
                }
            } message: {
                Text(pendingConfirmInstruction ?? "")
            }
        }
        .task {
            await startSession()
        }
        .onDisappear {
            pollTask?.cancel()
            pollTask = nil
            if let sid = session?.sessionId {
                session = nil
                Task { try? await store.api.stopLiveStage(sessionId: sid) }
            }
        }
    }

    private func startSession() async {
        isLoading = true
        errorMessage = ""
        statusText = "正在开启\(mode == "desktop" ? "全屏" : mode)实时画面…"
        do {
            let started = try await store.api.startLiveStage(
                taskId: taskId,
                lineId: lineId,
                mode: mode,
                quality: quality,
                keepAwake: keepAwake
            )
            session = started
            statusText = "已连接 · \(mode == "desktop" ? "全屏桌面" : (mode == "window" ? "单窗口" : "浏览器"))"
            startPolling(sessionId: started.sessionId)
        } catch {
            errorMessage = error.localizedDescription
            statusText = "连接失败"
        }
        isLoading = false
    }

    private func startPolling(sessionId: String) {
        pollTask?.cancel()
        pollTask = Task {
            while !Task.isCancelled {
                do {
                    let data = try await store.api.fetchLiveStageFrame(sessionId: sessionId)
                    if let ui = UIImage(data: data) {
                        frameImage = ui
                        errorMessage = ""
                    }
                } catch {
                    if errorMessage.isEmpty {
                        statusText = "帧更新等待中…"
                    }
                }
                try? await Task.sleep(nanoseconds: 350_000_000)
            }
        }
    }

    private func switchMode(_ next: String) async {
        guard let sid = session?.sessionId else { return }
        do {
            let updated = try await store.api.switchLiveStage(sessionId: sid, mode: next, quality: quality)
            session = updated
            statusText = "已切换至\(next == "desktop" ? "全屏桌面" : (next == "window" ? "单窗口" : "浏览器"))"
        } catch {
            statusText = "切换失败"
        }
    }

    private func switchQuality(_ next: String) async {
        guard let sid = session?.sessionId else { return }
        do {
            session = try await store.api.switchLiveStage(sessionId: sid, mode: mode, quality: next)
            statusText = "画质：\(next)"
        } catch {}
    }

    private func sendTap(nx: Double, ny: Double) async {
        guard let sid = session?.sessionId else { return }
        let kind = rightClickMode ? "right_click" : "click"
        try? await store.api.sendLiveStageInput(sessionId: sid, payload: ["kind": kind, "x": nx, "y": ny])
    }

    private func sendKey(_ key: String) async {
        guard let sid = session?.sessionId else { return }
        try? await store.api.sendLiveStageInput(sessionId: sid, payload: ["kind": "key", "key": key])
    }

    private func sendScroll(dy: Int) async {
        guard let sid = session?.sessionId else { return }
        try? await store.api.sendLiveStageInput(sessionId: sid, payload: ["kind": "scroll", "dy": dy])
    }

    private func sendSecret(_ text: String) async {
        guard let sid = session?.sessionId else { return }
        try? await store.api.sendLiveStageInput(sessionId: sid, payload: ["kind": "secret_type", "text": text])
        statusText = "已安全注入输入"
    }

    private func sendPilot(confirmed: Bool) async {
        guard let sid = session?.sessionId else { return }
        let cmd = pilotText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cmd.isEmpty else { return }
        do {
            let res = try await store.api.sendLiveStagePilot(sessionId: sid, instruction: cmd, confirmed: confirmed)
            if res["status"] as? String == "confirm_required" {
                pendingConfirmInstruction = cmd
            } else if res["ok"] as? Bool == true {
                pilotText = ""
                statusText = "Pilot 已接收指令"
            } else {
                statusText = (res["reason"] as? String) ?? "Pilot 暂已避让"
            }
        } catch {
            statusText = "指令发送失败"
        }
    }

    private func stopSession() async {
        pollTask?.cancel()
        pollTask = nil
        if let sid = session?.sessionId {
            try? await store.api.stopLiveStage(sessionId: sid)
            session = nil
        }
    }

    private func handbackAndClose() async {
        pollTask?.cancel()
        pollTask = nil
        if let sid = session?.sessionId {
            try? await store.api.handbackLiveStage(sessionId: sid, taskId: taskId)
        }
        dismiss()
    }
}
