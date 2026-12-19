import Observation
import SwiftUI
import UIKit

// MARK: - Models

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

struct LiveStageWindowItem: Identifiable, Hashable, Sendable {
    let id: String
    let owner: String
    let title: String
    let width: Int
    let height: Int

    var shortChipTitle: String {
        let base = owner.isEmpty ? title : owner
        return base.count > 10 ? String(base.prefix(10)) + "…" : base
    }
}

struct LiveStagePreflightResponse: Codable, Sendable {
    let ok: Bool
    let screenRecording: Bool?
    let accessibility: Bool?
    let secureInput: Bool?
    let keepAwakeSupported: Bool?
    let displays: [[String: String]]?
    let windows: [[String: String]]?
    let relay: LiveStageRelayCaps?

    enum CodingKeys: String, CodingKey {
        case ok
        case screenRecording = "screen_recording"
        case accessibility
        case secureInput = "secure_input"
        case keepAwakeSupported = "keep_awake_supported"
        case displays
        case windows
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

enum LiveStagePresentation: Equatable {
    case closed
    case fullscreen
    case pip
    case pipTuckedRight
}

enum LiveStageTouchMode: String, CaseIterable, Identifiable {
    case trackpad
    case direct

    var id: String { rawValue }
    var label: String {
        switch self {
        case .trackpad: return "触控板"
        case .direct: return "直点"
        }
    }
}

// MARK: - Global Resident Controller

@MainActor
@Observable
final class LiveStageController {
    var presentation: LiveStagePresentation = .closed
    var session: LiveStageSession?
    var frameImage: UIImage?
    var mode: String = "desktop"
    var quality: String = "auto"
    var keepAwake: Bool = true
    var selectedWindowId: String = ""
    var selectedWindowTitle: String = ""
    var availableWindows: [LiveStageWindowItem] = []
    var taskId: String = ""
    var lineId: String = "personal"

    var isConnecting: Bool = false
    var isLandscape: Bool = false
    var statusText: String = ""
    var errorMessage: String = ""
    var inputErrorMessage: String = ""

    // Telemetry
    var rttMs: Int = 0
    var fps: Double = 0
    var kbps: Int = 0
    var secureInputActive: Bool = false
    var pilotActive: Bool = false
    var pilotSummary: String = ""

    // Virtual cursor & ergonomic controls
    var cursorX: CGFloat = 0.5
    var cursorY: CGFloat = 0.5
    var isDragLocked: Bool = false
    var isZoomedIn: Bool = false
    var actualZoomScale: CGFloat = 1.0
    var zoomCommandToken: Int = 0
    var lastTapRipple: (id: UUID, x: CGFloat, y: CGFloat)?
    var showTrackpadHint: Bool = true

    private var streamTask: Task<Void, Never>?
    private var telemetryTask: Task<Void, Never>?
    private var lastFrameDecodedAt: TimeInterval = 0
    private var frameCountWindow: Int = 0
    private var bytesWindow: Int = 0
    private var windowStartAt: TimeInterval = 0
    private var highRttStreak: Int = 0
    private var lowRttStreak: Int = 0
    private var telemetryTickCount: Int = 0

    // Single-flight coalesced cursor mover so moves NEVER starve click/pilot HTTP pool
    private var pendingMovePoint: (CGFloat, CGFloat, String)?
    private var moveLoopRunning: Bool = false
    private var lastScrollSendAt: TimeInterval = 0
    private var pendingScrollDX: Double = 0
    private var pendingScrollDY: Double = 0
    private var pendingScrollPoint: (CGFloat, CGFloat)?
    private var scrollFlushTask: Task<Void, Never>?
    private var effectiveQuality: String = "auto"
    private weak var lastAPI: VeecoAPIClient?

    var isActive: Bool { presentation != .closed }

    var sourceLabel: String {
        switch mode {
        case "window":
            if !selectedWindowTitle.isEmpty {
                return selectedWindowTitle.count > 10
                    ? String(selectedWindowTitle.prefix(10)) + "…"
                    : selectedWindowTitle
            }
            return "单窗口"
        case "browser":
            return "浏览器"
        default:
            return "全屏桌面"
        }
    }

    var latencyToneColor: Color {
        if rttMs <= 0 { return .secondary }
        if rttMs < 80 { return VeecoPalette.ok }
        if rttMs < 200 { return VeecoPalette.warn }
        return VeecoPalette.danger
    }

    var telemetryCompactLabel: String {
        if rttMs <= 0 {
            return session != nil ? "已连通" : "离线"
        }
        if fps >= 0.5 {
            return "\(rttMs)ms · \(Int(round(fps)))fps"
        }
        return "\(rttMs)ms"
    }

    func open(taskId: String = "", lineId: String = "personal", api: VeecoAPIClient) {
        self.lastAPI = api
        let effectiveLine = lineId.isEmpty ? "personal" : lineId
        if isActive && session != nil {
            if !taskId.isEmpty { self.taskId = taskId }
            presentation = .fullscreen
            return
        }
        self.taskId = taskId
        self.lineId = effectiveLine
        presentation = .fullscreen
        Task { await startOrRestartSession(api: api) }
    }

    func minimizeToPiP() {
        releaseDragIfNeeded()
        if isLandscape {
            isLandscape = false
            OrientationHelper.setLandscape(false)
        }
        presentation = .pip
    }

    func expandFromPiP() {
        presentation = .fullscreen
    }

    func setLandscape(_ enabled: Bool) {
        guard isLandscape != enabled else {
            OrientationHelper.setLandscape(enabled)
            return
        }
        isLandscape = enabled
        OrientationHelper.setLandscape(enabled)
    }

    func toggleLandscape() {
        setLandscape(!isLandscape)
    }

    func syncZoomScaleFromViewport(_ scale: CGFloat) {
        if abs(actualZoomScale - scale) > 0.01 {
            actualZoomScale = scale
        }
        let nextZoomed = scale > 1.08
        if isZoomedIn != nextZoomed {
            isZoomedIn = nextZoomed
        }
    }

    func resetZoom() {
        isZoomedIn = false
        actualZoomScale = 1.0
        zoomCommandToken += 1
        Haptics.selection()
    }

    func toggleZoom() {
        if isZoomedIn || actualZoomScale > 1.08 {
            resetZoom()
        } else {
            isZoomedIn = true
            zoomCommandToken += 1
            Haptics.selection()
        }
    }

    func toggleDragLock() {
        isDragLocked.toggle()
        Haptics.medium()
        sendMouseState(kind: isDragLocked ? "mouse_down" : "mouse_up", x: cursorX, y: cursorY)
    }

    private func releaseDragIfNeeded() {
        if isDragLocked {
            isDragLocked = false
            sendMouseState(kind: "mouse_up", x: cursorX, y: cursorY)
        }
    }

    func handleScenePhase(_ phase: ScenePhase, api: VeecoAPIClient) {
        self.lastAPI = api
        guard isActive else { return }
        if phase == .background {
            releaseDragIfNeeded()
            streamTask?.cancel()
            streamTask = nil
            telemetryTask?.cancel()
            telemetryTask = nil
        } else if phase == .active, let sid = session?.sessionId {
            startStreamLoop(sessionId: sid, api: api)
            startTelemetryLoop(sessionId: sid, api: api)
        }
    }

    func refreshPreflight(api: VeecoAPIClient) async {
        guard let pf = try? await api.liveStagePreflight() else { return }
        secureInputActive = pf.secureInput ?? false
        let items = (pf.windows ?? []).compactMap { dict -> LiveStageWindowItem? in
            guard let id = dict["id"], !id.isEmpty else { return nil }
            let owner = dict["owner"] ?? ""
            let title = dict["title"] ?? owner
            let w = Int(dict["width"] ?? "") ?? 0
            let h = Int(dict["height"] ?? "") ?? 0
            return LiveStageWindowItem(id: id, owner: owner, title: title, width: w, height: h)
        }
        availableWindows = items
    }

    func startOrRestartSession(api: VeecoAPIClient) async {
        self.lastAPI = api
        streamTask?.cancel()
        telemetryTask?.cancel()
        isConnecting = true
        errorMessage = ""
        inputErrorMessage = ""
        statusText = "正在连接…"
        effectiveQuality = quality

        async let pfTask: Void = refreshPreflight(api: api)
        do {
            let started = try await api.startLiveStage(
                taskId: taskId,
                lineId: lineId,
                mode: mode,
                windowId: mode == "window" ? selectedWindowId : "",
                windowTitle: mode == "window" ? selectedWindowTitle : "",
                quality: quality,
                keepAwake: keepAwake
            )
            await pfTask
            session = started
            statusText = "已连接"
            errorMessage = ""
            startStreamLoop(sessionId: started.sessionId, api: api)
            startTelemetryLoop(sessionId: started.sessionId, api: api)
        } catch {
            await pfTask
            errorMessage = error.localizedDescription
            statusText = "连接失败"
        }
        isConnecting = false
    }

    func switchSource(mode nextMode: String, window: LiveStageWindowItem? = nil, api: VeecoAPIClient) async {
        self.lastAPI = api
        releaseDragIfNeeded()
        mode = nextMode
        if let window {
            selectedWindowId = window.id
            selectedWindowTitle = window.title
        } else if nextMode != "window" {
            selectedWindowId = ""
            selectedWindowTitle = ""
        }
        cursorX = 0.5
        cursorY = 0.5
        isZoomedIn = false
        actualZoomScale = 1.0
        zoomCommandToken += 1
        guard let sid = session?.sessionId else {
            await startOrRestartSession(api: api)
            return
        }
        do {
            let updated = try await api.switchLiveStage(
                sessionId: sid,
                mode: nextMode,
                quality: effectiveQuality,
                windowId: nextMode == "window" ? selectedWindowId : "",
                windowTitle: nextMode == "window" ? selectedWindowTitle : ""
            )
            session = updated
            statusText = "已切换至\(sourceLabel)"
        } catch {
            await startOrRestartSession(api: api)
        }
    }

    func switchQuality(_ nextQuality: String, api: VeecoAPIClient) async {
        quality = nextQuality
        effectiveQuality = nextQuality
        guard let sid = session?.sessionId else { return }
        if let updated = try? await api.switchLiveStage(
            sessionId: sid,
            mode: mode,
            quality: nextQuality,
            windowId: mode == "window" ? selectedWindowId : "",
            windowTitle: mode == "window" ? selectedWindowTitle : ""
        ) {
            session = updated
        }
    }

    func toggleKeepAwake(api: VeecoAPIClient) async {
        keepAwake.toggle()
        await startOrRestartSession(api: api)
    }

    func disconnectAndClose(api: VeecoAPIClient) async {
        releaseDragIfNeeded()
        if isLandscape {
            isLandscape = false
            OrientationHelper.setLandscape(false)
        }
        streamTask?.cancel()
        streamTask = nil
        telemetryTask?.cancel()
        telemetryTask = nil
        let sid = session?.sessionId
        session = nil
        frameImage = nil
        presentation = .closed
        pilotActive = false
        pilotSummary = ""
        rttMs = 0
        fps = 0
        kbps = 0
        taskId = ""
        inputErrorMessage = ""
        if let sid {
            try? await api.stopLiveStage(sessionId: sid)
        }
    }

    func handbackAndClose(api: VeecoAPIClient) async {
        releaseDragIfNeeded()
        if isLandscape {
            isLandscape = false
            OrientationHelper.setLandscape(false)
        }
        let sid = session?.sessionId
        let tid = taskId
        streamTask?.cancel()
        streamTask = nil
        telemetryTask?.cancel()
        telemetryTask = nil
        session = nil
        frameImage = nil
        presentation = .closed
        pilotActive = false
        pilotSummary = ""
        taskId = ""
        inputErrorMessage = ""
        if let sid {
            try? await api.handbackLiveStage(sessionId: sid, taskId: tid)
        }
    }

    private func startStreamLoop(sessionId: String, api: VeecoAPIClient) {
        streamTask?.cancel()
        windowStartAt = Date().timeIntervalSinceReferenceDate
        frameCountWindow = 0
        bytesWindow = 0

        streamTask = Task { @MainActor [weak self] in
            var consecutiveStreamErrors = 0
            while !Task.isCancelled {
                guard let self, self.isActive else { break }
                var receivedAny = false
                do {
                    for try await decoded in api.streamLiveStageFrames(sessionId: sessionId) {
                        if Task.isCancelled { break }
                        receivedAny = true
                        consecutiveStreamErrors = 0
                        self.ingestDecodedFrame(decoded)
                    }
                } catch {
                    consecutiveStreamErrors += 1
                }
                if Task.isCancelled || !self.isActive { break }

                // Fallback single-frame pull if persistent stream ended or timed out.
                do {
                    let data = try await api.fetchLiveStageFrame(sessionId: sessionId)
                    let ready = await Task.detached(priority: .userInitiated) { () -> UIImage? in
                        guard let raw = UIImage(data: data) else { return nil }
                        return raw.preparingForDisplay() ?? raw
                    }.value
                    if let ready {
                        self.ingestDecodedFrame(LiveStageDecodedFrame(image: ready, byteCount: data.count))
                    }
                    consecutiveStreamErrors = 0
                } catch {
                    consecutiveStreamErrors += 1
                    if consecutiveStreamErrors >= 4 {
                        self.statusText = "正在恢复画面…"
                        await self.startOrRestartSession(api: api)
                        return
                    }
                }
                if !receivedAny {
                    try? await Task.sleep(nanoseconds: 240_000_000)
                }
            }
        }
    }

    private func ingestDecodedFrame(_ frame: LiveStageDecodedFrame) {
        let now = Date().timeIntervalSinceReferenceDate
        let isMinimized = (presentation == .pip || presentation == .pipTuckedRight)
        if isMinimized && (now - lastFrameDecodedAt) < 0.45 {
            return
        }
        lastFrameDecodedAt = now
        frameImage = frame.image
        errorMessage = ""

        frameCountWindow += 1
        bytesWindow += frame.byteCount
        let dt = now - windowStartAt
        if dt >= 1.0 {
            fps = Double(frameCountWindow) / dt
            kbps = Int((Double(bytesWindow) * 8.0 / 1000.0) / dt)
            frameCountWindow = 0
            bytesWindow = 0
            windowStartAt = now
        }
    }

    private func startTelemetryLoop(sessionId: String, api: VeecoAPIClient) {
        telemetryTask?.cancel()
        telemetryTickCount = 0
        telemetryTask = Task { @MainActor [weak self] in
            while !Task.isCancelled {
                guard let self, self.isActive else { break }
                self.telemetryTickCount += 1
                if let res = try? await api.pingLiveStage(sessionId: sessionId) {
                    self.rttMs = res.rttMs
                    self.pilotActive = res.pilotActive
                    self.secureInputActive = res.secureInput
                    if !res.pilotSummary.isEmpty {
                        self.pilotSummary = res.pilotSummary
                    }
                    if self.quality == "auto" {
                        if res.rttMs > 240 {
                            self.highRttStreak += 1
                            self.lowRttStreak = 0
                            if self.highRttStreak >= 3 && self.effectiveQuality != "smooth" {
                                self.effectiveQuality = "smooth"
                                _ = try? await api.switchLiveStage(
                                    sessionId: sessionId,
                                    mode: self.mode,
                                    quality: "smooth",
                                    windowId: self.mode == "window" ? self.selectedWindowId : "",
                                    windowTitle: self.mode == "window" ? self.selectedWindowTitle : ""
                                )
                            }
                        } else if res.rttMs < 90 {
                            self.lowRttStreak += 1
                            self.highRttStreak = 0
                            if self.lowRttStreak >= 5 && self.effectiveQuality != "auto" {
                                self.effectiveQuality = "auto"
                                _ = try? await api.switchLiveStage(
                                    sessionId: sessionId,
                                    mode: self.mode,
                                    quality: "auto",
                                    windowId: self.mode == "window" ? self.selectedWindowId : "",
                                    windowTitle: self.mode == "window" ? self.selectedWindowTitle : ""
                                )
                            }
                        } else {
                            self.highRttStreak = 0
                            self.lowRttStreak = 0
                        }
                    }
                }
                if self.telemetryTickCount % 4 == 0 {
                    await self.refreshPreflight(api: api)
                }
                let sleepNs: UInt64 = self.pilotActive ? 1_200_000_000 : 2_500_000_000
                try? await Task.sleep(nanoseconds: sleepNs)
            }
        }
    }

    // MARK: - Coalesced Input Forwarding (Zero Pool Starvation)

    func triggerRipple(x: CGFloat, y: CGFloat) {
        let id = UUID()
        lastTapRipple = (id: id, x: x, y: y)
        Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds: 340_000_000)
            if self?.lastTapRipple?.id == id {
                self?.lastTapRipple = nil
            }
        }
    }

    func moveCursor(toX nx: CGFloat, y ny: CGFloat, sendRemote: Bool = true) {
        let cx = max(0, min(1, nx))
        let cy = max(0, min(1, ny))
        cursorX = cx
        cursorY = cy
        if showTrackpadHint { showTrackpadHint = false }
        guard sendRemote, session?.sessionId != nil, lastAPI != nil else { return }
        pendingMovePoint = (cx, cy, isDragLocked ? "mouse_drag" : "move")
        guard !moveLoopRunning else { return }
        moveLoopRunning = true
        Task { @MainActor [weak self] in
            defer { self?.moveLoopRunning = false }
            while let self, let next = self.pendingMovePoint {
                self.pendingMovePoint = nil
                guard let sid = self.session?.sessionId, let api = self.lastAPI else { break }
                try? await api.sendLiveStageInput(
                    sessionId: sid,
                    payload: ["kind": next.2, "x": Double(next.0), "y": Double(next.1)]
                )
                try? await Task.sleep(nanoseconds: 100_000_000) // max ~8-10Hz remote move
            }
        }
    }

    func sendClick(kind: String = "click", x: CGFloat? = nil, y: CGFloat? = nil) {
        if kind == "click" && isDragLocked {
            isDragLocked = false
            sendMouseState(kind: "mouse_up", x: x ?? cursorX, y: y ?? cursorY)
            return
        }
        let cx = max(0, min(1, x ?? cursorX))
        let cy = max(0, min(1, y ?? cursorY))
        cursorX = cx
        cursorY = cy
        triggerRipple(x: cx, y: cy)
        Haptics.light()
        pendingMovePoint = nil
        guard let sid = session?.sessionId, let api = lastAPI else { return }
        Task { @MainActor [weak self] in
            do {
                try await api.sendLiveStageInput(sessionId: sid, payload: ["kind": kind, "x": Double(cx), "y": Double(cy)])
                self?.inputErrorMessage = ""
            } catch {
                self?.inputErrorMessage = error.localizedDescription
            }
        }
    }

    func sendMouseState(kind: String, x: CGFloat, y: CGFloat) {
        let cx = max(0, min(1, x))
        let cy = max(0, min(1, y))
        cursorX = cx
        cursorY = cy
        guard let sid = session?.sessionId, let api = lastAPI else { return }
        Task { @MainActor [weak self] in
            do {
                try await api.sendLiveStageInput(sessionId: sid, payload: ["kind": kind, "x": Double(cx), "y": Double(cy)])
                self?.inputErrorMessage = ""
            } catch {
                self?.inputErrorMessage = error.localizedDescription
            }
        }
    }

    func sendScroll(dx: Double, dy: Double, atX: CGFloat? = nil, atY: CGFloat? = nil, immediate: Bool = false) {
        pendingScrollDX += dx
        pendingScrollDY += dy
        if let ax = atX, let ay = atY {
            pendingScrollPoint = (max(0, min(1, ax)), max(0, min(1, ay)))
        }
        let now = Date().timeIntervalSinceReferenceDate
        let minInterval: TimeInterval = 0.038
        if !immediate && (now - lastScrollSendAt) < minInterval {
            if scrollFlushTask == nil {
                scrollFlushTask = Task { @MainActor [weak self] in
                    try? await Task.sleep(nanoseconds: 40_000_000)
                    guard let self else { return }
                    self.scrollFlushTask = nil
                    self.flushPendingScroll()
                }
            }
            return
        }
        scrollFlushTask?.cancel()
        scrollFlushTask = nil
        flushPendingScroll()
    }

    private func flushPendingScroll() {
        let sendX = Int(pendingScrollDX.rounded())
        let sendY = Int(pendingScrollDY.rounded())
        let pt = pendingScrollPoint ?? (cursorX, cursorY)
        pendingScrollDX = 0
        pendingScrollDY = 0
        pendingScrollPoint = nil
        guard (sendX != 0 || sendY != 0), let sid = session?.sessionId, let api = lastAPI else { return }
        lastScrollSendAt = Date().timeIntervalSinceReferenceDate
        Task {
            try? await api.sendLiveStageInput(
                sessionId: sid,
                payload: ["kind": "scroll", "dx": sendX, "dy": sendY, "x": Double(pt.0), "y": Double(pt.1)]
            )
        }
    }

    func sendKey(_ key: String, modifiers: [String] = []) {
        Haptics.light()
        guard let sid = session?.sessionId, let api = lastAPI else { return }
        let kind = modifiers.isEmpty ? "key" : "hotkey"
        let mods = modifiers
        Task { @MainActor [weak self] in
            var payload: [String: Any] = ["kind": kind, "key": key]
            if !mods.isEmpty { payload["modifiers"] = mods }
            do {
                try await api.sendLiveStageInput(sessionId: sid, payload: payload)
                self?.inputErrorMessage = ""
            } catch {
                self?.inputErrorMessage = error.localizedDescription
            }
        }
    }

    func sendText(_ text: String, secret: Bool = false) {
        guard !text.isEmpty, let sid = session?.sessionId, let api = lastAPI else { return }
        Haptics.light()
        let kind = secret ? "secret_type" : "type_atomic"
        Task { @MainActor [weak self] in
            do {
                try await api.sendLiveStageInput(sessionId: sid, payload: ["kind": kind, "text": text])
                self?.inputErrorMessage = ""
            } catch {
                self?.inputErrorMessage = error.localizedDescription
            }
        }
    }

    func sendPilot(instruction: String, confirmed: Bool = false) async -> (confirmRequired: Bool, message: String) {
        let cmd = instruction.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cmd.isEmpty, let sid = session?.sessionId, let api = lastAPI else {
            return (false, "当前会话未就绪")
        }
        do {
            let res = try await api.sendLiveStagePilot(sessionId: sid, instruction: cmd, confirmed: confirmed)
            if res["status"] as? String == "confirm_required" {
                return (true, cmd)
            }
            if res["ok"] as? Bool == true {
                pilotActive = true
                pilotSummary = "已下发：\(cmd.prefix(40))"
                return (false, "Pilot 已接收指令")
            }
            let reason = (res["reason"] as? String) ?? "Pilot 暂已避让"
            pilotSummary = reason
            return (false, reason)
        } catch {
            return (false, "指令发送失败")
        }
    }

    func stopPilot() {
        pilotActive = false
        pilotSummary = ""
        guard let sid = session?.sessionId, let api = lastAPI else { return }
        Task { try? await api.stopLiveStagePilot(sessionId: sid) }
    }
}

// MARK: - UIKit UIScrollView Viewport (Zero Snap-Back, 0ms Tap, Exact Image-Space Coords)

struct LiveStageViewport: UIViewRepresentable {
    let image: UIImage?
    let touchMode: LiveStageTouchMode
    let cursorX: CGFloat
    let cursorY: CGFloat
    let isZoomedIn: Bool
    let zoomCommandToken: Int
    let ripple: (id: UUID, x: CGFloat, y: CGFloat)?
    let onMoveCursor: (CGFloat, CGFloat) -> Void
    let onClick: (String, CGFloat, CGFloat) -> Void
    let onScrollAt: (Double, Double, CGFloat?, CGFloat?) -> Void
    let onZoomScaleChanged: (CGFloat) -> Void
    var onAnyTouch: (() -> Void)? = nil

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeUIView(context: Context) -> LiveStageScrollHost {
        let host = LiveStageScrollHost()
        host.scrollView.delegate = context.coordinator
        host.onAnyTouch = { [weak coord = context.coordinator] in
            coord?.parent.onAnyTouch?()
        }
        host.configureGestures(target: context.coordinator)
        return host
    }

    func updateUIView(_ uiView: LiveStageScrollHost, context: Context) {
        context.coordinator.parent = self
        uiView.updateImage(image)
        uiView.setTouchMode(touchMode)
        uiView.applyZoomCommandIfNeeded(token: zoomCommandToken, zoomedIn: isZoomedIn, nx: cursorX, ny: cursorY)
        uiView.updateCursor(visible: touchMode == .trackpad, nx: cursorX, ny: cursorY)
        uiView.updateRipple(ripple)
    }

    final class LiveStageScrollHost: UIView {
        let scrollView = UIScrollView()
        let imageView = UIImageView()
        let cursorView = UIImageView()
        let rippleView = UIView()
        var onAnyTouch: (() -> Void)?

        private var lastRippleID: UUID?
        private var lastZoomToken: Int = 0
        private var lastBoundsSize: CGSize = .zero
        private var lastImageSize: CGSize = .zero
        private var currentTouchMode: LiveStageTouchMode = .trackpad

        var directTap: UITapGestureRecognizer!
        var directLongPress: UILongPressGestureRecognizer!
        var directScrollPan: UIPanGestureRecognizer!
        var directTwoFingerScroll: UIPanGestureRecognizer!
        var trackpadPan: UIPanGestureRecognizer!
        var trackpadTap: UITapGestureRecognizer!
        var trackpadTwoFingerTap: UITapGestureRecognizer!
        var trackpadTwoFingerScroll: UIPanGestureRecognizer!

        override func hitTest(_ point: CGPoint, with event: UIEvent?) -> UIView? {
            let hit = super.hitTest(point, with: event)
            if hit != nil {
                onAnyTouch?()
            }
            return hit
        }

        override init(frame: CGRect) {
            super.init(frame: frame)
            backgroundColor = .clear
            clipsToBounds = true

            scrollView.minimumZoomScale = 1.0
            scrollView.maximumZoomScale = 5.0
            scrollView.showsHorizontalScrollIndicator = false
            scrollView.showsVerticalScrollIndicator = false
            scrollView.bouncesZoom = true
            scrollView.delaysContentTouches = false
            scrollView.canCancelContentTouches = true
            scrollView.decelerationRate = .normal
            scrollView.backgroundColor = .clear
            scrollView.contentInsetAdjustmentBehavior = .never
            addSubview(scrollView)

            imageView.contentMode = .scaleToFill
            imageView.isUserInteractionEnabled = true
            imageView.backgroundColor = .clear
            scrollView.addSubview(imageView)

            let arrowConfig = UIImage.SymbolConfiguration(pointSize: 18, weight: .bold)
            let arrowImg = UIImage(systemName: "cursorarrow", withConfiguration: arrowConfig)?
                .withTintColor(.white, renderingMode: .alwaysOriginal)
            cursorView.image = arrowImg
            cursorView.layer.shadowColor = UIColor.black.cgColor
            cursorView.layer.shadowOpacity = 0.9
            cursorView.layer.shadowRadius = 2.0
            cursorView.layer.shadowOffset = CGSize(width: 0, height: 1)
            cursorView.frame = CGRect(x: 0, y: 0, width: 22, height: 22)
            cursorView.isUserInteractionEnabled = false
            imageView.addSubview(cursorView)

            rippleView.frame = CGRect(x: 0, y: 0, width: 26, height: 26)
            rippleView.layer.cornerRadius = 13
            rippleView.layer.borderColor = UIColor.systemBlue.cgColor
            rippleView.layer.borderWidth = 2.2
            rippleView.backgroundColor = UIColor.systemBlue.withAlphaComponent(0.24)
            rippleView.alpha = 0
            rippleView.isUserInteractionEnabled = false
            imageView.addSubview(rippleView)
        }

        required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

        func configureGestures(target: Coordinator) {
            // Instant 0ms single tap — double-tap detected via timestamp/distance inside handler!
            directTap = UITapGestureRecognizer(target: target, action: #selector(Coordinator.handleDirectTap(_:)))
            directTap.numberOfTapsRequired = 1
            imageView.addGestureRecognizer(directTap)

            directLongPress = UILongPressGestureRecognizer(target: target, action: #selector(Coordinator.handleDirectLongPress(_:)))
            directLongPress.minimumPressDuration = 0.35
            imageView.addGestureRecognizer(directLongPress)

            // In Direct mode at 1x zoom, 1-finger drag directly scrolls the Mac pane under the finger (e.g. Feishu list).
            directScrollPan = UIPanGestureRecognizer(target: target, action: #selector(Coordinator.handleDirectScrollPan(_:)))
            directScrollPan.minimumNumberOfTouches = 1
            directScrollPan.maximumNumberOfTouches = 1
            directScrollPan.delegate = target
            imageView.addGestureRecognizer(directScrollPan)

            // In Direct mode while zoomed in, 2-finger drag still scrolls Mac content.
            directTwoFingerScroll = UIPanGestureRecognizer(target: target, action: #selector(Coordinator.handleDirectTwoFingerScroll(_:)))
            directTwoFingerScroll.minimumNumberOfTouches = 2
            directTwoFingerScroll.maximumNumberOfTouches = 2
            directTwoFingerScroll.delegate = target
            imageView.addGestureRecognizer(directTwoFingerScroll)

            trackpadPan = UIPanGestureRecognizer(target: target, action: #selector(Coordinator.handleTrackpadPan(_:)))
            trackpadPan.minimumNumberOfTouches = 1
            trackpadPan.maximumNumberOfTouches = 1
            trackpadPan.delegate = target
            addGestureRecognizer(trackpadPan)

            trackpadTap = UITapGestureRecognizer(target: target, action: #selector(Coordinator.handleTrackpadTap(_:)))
            trackpadTap.numberOfTapsRequired = 1
            trackpadTap.numberOfTouchesRequired = 1
            addGestureRecognizer(trackpadTap)

            trackpadTwoFingerTap = UITapGestureRecognizer(target: target, action: #selector(Coordinator.handleTrackpadTwoFingerTap(_:)))
            trackpadTwoFingerTap.numberOfTapsRequired = 1
            trackpadTwoFingerTap.numberOfTouchesRequired = 2
            addGestureRecognizer(trackpadTwoFingerTap)

            trackpadTwoFingerScroll = UIPanGestureRecognizer(target: target, action: #selector(Coordinator.handleTrackpadScroll(_:)))
            trackpadTwoFingerScroll.minimumNumberOfTouches = 2
            trackpadTwoFingerScroll.maximumNumberOfTouches = 2
            trackpadTwoFingerScroll.delegate = target
            addGestureRecognizer(trackpadTwoFingerScroll)
        }

        func setTouchMode(_ mode: LiveStageTouchMode) {
            currentTouchMode = mode
            let isTrackpad = (mode == .trackpad)
            directTap.isEnabled = !isTrackpad
            directLongPress.isEnabled = !isTrackpad
            directTwoFingerScroll.isEnabled = !isTrackpad

            trackpadPan.isEnabled = isTrackpad
            trackpadTap.isEnabled = isTrackpad
            trackpadTwoFingerTap.isEnabled = isTrackpad
            trackpadTwoFingerScroll.isEnabled = isTrackpad
            syncPanGesturesForZoom()
        }

        func syncPanGesturesForZoom() {
            let zoomed = scrollView.zoomScale > 1.05
            if currentTouchMode == .direct {
                scrollView.panGestureRecognizer.isEnabled = zoomed
                directScrollPan.isEnabled = !zoomed
            } else {
                scrollView.panGestureRecognizer.isEnabled = false
                directScrollPan.isEnabled = false
            }
        }

        override func layoutSubviews() {
            super.layoutSubviews()
            if scrollView.frame != bounds {
                scrollView.frame = bounds
            }
            if bounds.size != lastBoundsSize {
                lastBoundsSize = bounds.size
                refitImageIfNeeded(force: true)
            }
        }

        func updateImage(_ img: UIImage?) {
            imageView.image = img
            guard let img, img.size.width > 0, img.size.height > 0 else { return }
            if img.size != lastImageSize {
                lastImageSize = img.size
                refitImageIfNeeded(force: false)
            }
        }

        func refitImageIfNeeded(force: Bool) {
            guard bounds.width > 1, bounds.height > 1 else { return }
            let sz = lastImageSize.width > 0 ? lastImageSize : CGSize(width: 16, height: 10)
            let fitScale = min(bounds.width / sz.width, bounds.height / sz.height)
            let fitW = sz.width * fitScale
            let fitH = sz.height * fitScale
            if force || abs(imageView.bounds.width - fitW) > 1 || abs(imageView.bounds.height - fitH) > 1 {
                let prevZoom = scrollView.zoomScale
                scrollView.zoomScale = 1.0
                imageView.frame = CGRect(x: 0, y: 0, width: fitW, height: fitH)
                scrollView.contentSize = CGSize(width: fitW, height: fitH)
                centerContent()
                if prevZoom > 1.02 && !force {
                    scrollView.setZoomScale(min(prevZoom, scrollView.maximumZoomScale), animated: false)
                    centerContent()
                }
            }
        }

        func applyZoomCommandIfNeeded(token: Int, zoomedIn: Bool, nx: CGFloat, ny: CGFloat) {
            guard token != lastZoomToken else { return }
            lastZoomToken = token
            if zoomedIn {
                let w = imageView.bounds.width
                let h = imageView.bounds.height
                guard w > 10, h > 10 else { return }
                let targetScale: CGFloat = 2.2
                let rectW = w / targetScale
                let rectH = h / targetScale
                let cx = max(0, min(w - rectW, nx * w - rectW * 0.5))
                let cy = max(0, min(h - rectH, ny * h - rectH * 0.5))
                scrollView.zoom(to: CGRect(x: cx, y: cy, width: rectW, height: rectH), animated: true)
            } else {
                scrollView.setZoomScale(1.0, animated: true)
            }
        }

        func centerContent() {
            let bSize = scrollView.bounds.size
            let cSize = scrollView.contentSize
            let ox = max(0, (bSize.width - cSize.width) * 0.5)
            let oy = max(0, (bSize.height - cSize.height) * 0.5)
            scrollView.contentInset = UIEdgeInsets(top: oy, left: ox, bottom: oy, right: ox)
        }

        func updateCursor(visible: Bool, nx: CGFloat, ny: CGFloat) {
            cursorView.isHidden = !visible || imageView.bounds.width < 10
            guard !cursorView.isHidden else { return }
            let z = max(1.0, scrollView.zoomScale)
            let inv = 1.0 / z
            cursorView.transform = CGAffineTransform(scaleX: inv, y: inv)
            let px = nx * imageView.bounds.width
            let py = ny * imageView.bounds.height
            let scaled = 22.0 * inv
            cursorView.center = CGPoint(x: px + scaled * 0.25, y: py + scaled * 0.35)
        }

        func updateRipple(_ ripple: (id: UUID, x: CGFloat, y: CGFloat)?) {
            guard let ripple else { return }
            if ripple.id == lastRippleID { return }
            lastRippleID = ripple.id
            let px = ripple.x * imageView.bounds.width
            let py = ripple.y * imageView.bounds.height
            let inv = 1.0 / max(1.0, scrollView.zoomScale)
            rippleView.center = CGPoint(x: px, y: py)
            rippleView.transform = CGAffineTransform(scaleX: 0.4 * inv, y: 0.4 * inv)
            rippleView.alpha = 1.0
            UIView.animate(withDuration: 0.32, delay: 0, options: [.curveEaseOut]) {
                self.rippleView.transform = CGAffineTransform(scaleX: 1.55 * inv, y: 1.55 * inv)
                self.rippleView.alpha = 0
            }
        }

        func edgeAutoPan(nx: CGFloat, ny: CGFloat) {
            guard scrollView.zoomScale > 1.02 else { return }
            let px = nx * imageView.bounds.width * scrollView.zoomScale
            let py = ny * imageView.bounds.height * scrollView.zoomScale
            let vis = CGRect(origin: scrollView.contentOffset, size: scrollView.bounds.size)
            let margin: CGFloat = 34
            var next = scrollView.contentOffset
            if px < vis.minX + margin { next.x -= (vis.minX + margin - px) * 0.35 }
            else if px > vis.maxX - margin { next.x += (px - (vis.maxX - margin)) * 0.35 }
            if py < vis.minY + margin { next.y -= (vis.minY + margin - py) * 0.35 }
            else if py > vis.maxY - margin { next.y += (py - (vis.maxY - margin)) * 0.35 }
            let minX = -scrollView.contentInset.left
            let minY = -scrollView.contentInset.top
            let maxX = max(minX, scrollView.contentSize.width - scrollView.bounds.width + scrollView.contentInset.right)
            let maxY = max(minY, scrollView.contentSize.height - scrollView.bounds.height + scrollView.contentInset.bottom)
            next.x = max(minX, min(maxX, next.x))
            next.y = max(minY, min(maxY, next.y))
            scrollView.setContentOffset(next, animated: false)
        }
    }

    @MainActor
    final class Coordinator: NSObject, UIScrollViewDelegate, UIGestureRecognizerDelegate {
        var parent: LiveStageViewport
        private var lastPanPoint: CGPoint = .zero
        private var lastScrollPoint: CGPoint = .zero
        private var lastDirectScrollPoint: CGPoint = .zero
        private var directScrollAnchor: (CGFloat, CGFloat)?
        private var lastTapTime: TimeInterval = 0
        private var lastTapPoint: CGPoint = .zero

        init(_ parent: LiveStageViewport) {
            self.parent = parent
        }

        func gestureRecognizer(
            _ gestureRecognizer: UIGestureRecognizer,
            shouldRecognizeSimultaneouslyWith otherGestureRecognizer: UIGestureRecognizer
        ) -> Bool {
            if otherGestureRecognizer is UIPinchGestureRecognizer || gestureRecognizer is UIPinchGestureRecognizer {
                return true
            }
            return false
        }

        func viewForZooming(in scrollView: UIScrollView) -> UIView? {
            scrollView.subviews.first
        }

        func scrollViewDidZoom(_ scrollView: UIScrollView) {
            if let host = scrollView.superview as? LiveStageScrollHost {
                host.centerContent()
                host.syncPanGesturesForZoom()
                host.updateCursor(
                    visible: parent.touchMode == .trackpad,
                    nx: parent.cursorX,
                    ny: parent.cursorY
                )
            }
            parent.onZoomScaleChanged(scrollView.zoomScale)
        }

        private func normalizedPoint(from gr: UIGestureRecognizer) -> (CGFloat, CGFloat)? {
            guard let imgView = gr.view else { return nil }
            let pt = gr.location(in: imgView)
            guard imgView.bounds.width > 1, imgView.bounds.height > 1 else { return nil }
            let nx = max(0, min(1, pt.x / imgView.bounds.width))
            let ny = max(0, min(1, pt.y / imgView.bounds.height))
            return (nx, ny)
        }

        @objc func handleDirectTap(_ gr: UITapGestureRecognizer) {
            guard let imgView = gr.view, let (nx, ny) = normalizedPoint(from: gr) else { return }
            let pt = gr.location(in: imgView)
            let now = Date().timeIntervalSinceReferenceDate
            let isDouble = (now - lastTapTime) < 0.30 && hypot(pt.x - lastTapPoint.x, pt.y - lastTapPoint.y) < 28
            lastTapTime = isDouble ? 0 : now
            lastTapPoint = pt
            parent.onClick(isDouble ? "double_click" : "click", nx, ny)
        }

        @objc func handleDirectLongPress(_ gr: UILongPressGestureRecognizer) {
            guard gr.state == .began, let (nx, ny) = normalizedPoint(from: gr) else { return }
            Haptics.medium()
            parent.onClick("right_click", nx, ny)
        }

        @objc func handleDirectScrollPan(_ gr: UIPanGestureRecognizer) {
            guard let imgView = gr.view else { return }
            if let host = imgView.superview?.superview as? LiveStageScrollHost {
                if host.scrollView.isZooming || (host.scrollView.pinchGestureRecognizer?.numberOfTouches ?? 0) >= 2 {
                    directScrollAnchor = nil
                    return
                }
            }
            let loc = gr.location(in: imgView)
            if gr.state == .began {
                lastDirectScrollPoint = loc
                directScrollAnchor = normalizedPoint(from: gr)
                return
            }
            if gr.state == .changed {
                let dx = Double(loc.x - lastDirectScrollPoint.x) * 2.4
                let dy = Double(loc.y - lastDirectScrollPoint.y) * 2.4
                lastDirectScrollPoint = loc
                parent.onScrollAt(dx, dy, directScrollAnchor?.0, directScrollAnchor?.1)
            } else if gr.state == .ended || gr.state == .cancelled {
                directScrollAnchor = nil
            }
        }

        @objc func handleDirectTwoFingerScroll(_ gr: UIPanGestureRecognizer) {
            guard let imgView = gr.view else { return }
            if let host = imgView.superview?.superview as? LiveStageScrollHost, host.scrollView.isZooming {
                return
            }
            let loc = gr.location(in: imgView)
            if gr.state == .began {
                lastDirectScrollPoint = loc
                directScrollAnchor = normalizedPoint(from: gr)
                return
            }
            if gr.state == .changed {
                let dx = Double(loc.x - lastDirectScrollPoint.x) * 2.4
                let dy = Double(loc.y - lastDirectScrollPoint.y) * 2.4
                lastDirectScrollPoint = loc
                parent.onScrollAt(dx, dy, directScrollAnchor?.0, directScrollAnchor?.1)
            } else if gr.state == .ended || gr.state == .cancelled {
                directScrollAnchor = nil
            }
        }

        private func moveByDelta(_ delta: CGPoint, host: LiveStageScrollHost?) {
            let speed = hypot(delta.x, delta.y)
            let accel: CGFloat = min(2.4, max(0.85, 0.9 + speed * 0.04))
            let denomW = max(240, host?.imageView.bounds.width ?? 360) * max(1.0, (host?.scrollView.zoomScale ?? 1.0) * 0.7)
            let denomH = max(160, host?.imageView.bounds.height ?? 240) * max(1.0, (host?.scrollView.zoomScale ?? 1.0) * 0.7)
            let nx = max(0, min(1, parent.cursorX + (delta.x * accel) / denomW))
            let ny = max(0, min(1, parent.cursorY + (delta.y * accel) / denomH))
            parent.onMoveCursor(nx, ny)
            host?.edgeAutoPan(nx: nx, ny: ny)
        }

        @objc func handleTrackpadPan(_ gr: UIPanGestureRecognizer) {
            guard let host = gr.view as? LiveStageScrollHost else { return }
            if host.scrollView.isZooming || (host.scrollView.pinchGestureRecognizer?.numberOfTouches ?? 0) >= 2 {
                return
            }
            let loc = gr.location(in: host)
            if gr.state == .began {
                lastPanPoint = loc
                return
            }
            if gr.state == .changed {
                let d = CGPoint(x: loc.x - lastPanPoint.x, y: loc.y - lastPanPoint.y)
                lastPanPoint = loc
                moveByDelta(d, host: host)
            }
        }

        @objc func handleTrackpadTap(_ gr: UITapGestureRecognizer) {
            parent.onClick("click", parent.cursorX, parent.cursorY)
        }

        @objc func handleTrackpadTwoFingerTap(_ gr: UITapGestureRecognizer) {
            Haptics.medium()
            parent.onClick("right_click", parent.cursorX, parent.cursorY)
        }

        @objc func handleTrackpadScroll(_ gr: UIPanGestureRecognizer) {
            guard let host = gr.view as? LiveStageScrollHost else { return }
            if host.scrollView.isZooming { return }
            let loc = gr.location(in: host)
            if gr.state == .began {
                lastScrollPoint = loc
                return
            }
            if gr.state == .changed {
                let dx = Double(loc.x - lastScrollPoint.x) * 2.4
                let dy = Double(loc.y - lastScrollPoint.y) * 2.4
                lastScrollPoint = loc
                parent.onScrollAt(dx, dy, nil, nil)
            }
        }
    }
}

// MARK: - Dedicated Lower Thumb Trackpad Surface (Zero Competing Multi-Tap LongPress)

struct LiveStageThumbPad: UIViewRepresentable {
    let onMoveDelta: (CGFloat, CGFloat) -> Void
    let onClick: (String) -> Void
    let onScroll: (Double, Double) -> Void

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeUIView(context: Context) -> UIView {
        let v = UIView()
        v.backgroundColor = .clear
        let pan = UIPanGestureRecognizer(target: context.coordinator, action: #selector(Coordinator.handlePan(_:)))
        pan.minimumNumberOfTouches = 1
        pan.maximumNumberOfTouches = 1
        v.addGestureRecognizer(pan)

        let tap = UITapGestureRecognizer(target: context.coordinator, action: #selector(Coordinator.handleTap(_:)))
        tap.numberOfTouchesRequired = 1
        v.addGestureRecognizer(tap)

        let twoTap = UITapGestureRecognizer(target: context.coordinator, action: #selector(Coordinator.handleTwoTap(_:)))
        twoTap.numberOfTouchesRequired = 2
        v.addGestureRecognizer(twoTap)

        let scroll = UIPanGestureRecognizer(target: context.coordinator, action: #selector(Coordinator.handleScroll(_:)))
        scroll.minimumNumberOfTouches = 2
        scroll.maximumNumberOfTouches = 2
        v.addGestureRecognizer(scroll)
        return v
    }

    func updateUIView(_ uiView: UIView, context: Context) {
        context.coordinator.parent = self
    }

    @MainActor
    final class Coordinator: NSObject {
        var parent: LiveStageThumbPad
        private var lastPt: CGPoint = .zero
        private var lastScrollPt: CGPoint = .zero

        init(_ parent: LiveStageThumbPad) { self.parent = parent }

        @objc func handlePan(_ gr: UIPanGestureRecognizer) {
            let loc = gr.location(in: gr.view)
            if gr.state == .began { lastPt = loc; return }
            if gr.state == .changed {
                let d = CGPoint(x: loc.x - lastPt.x, y: loc.y - lastPt.y)
                lastPt = loc
                parent.onMoveDelta(d.x, d.y)
            }
        }

        @objc func handleTap(_ gr: UITapGestureRecognizer) {
            parent.onClick("click")
        }

        @objc func handleTwoTap(_ gr: UITapGestureRecognizer) {
            Haptics.medium()
            parent.onClick("right_click")
        }

        @objc func handleScroll(_ gr: UIPanGestureRecognizer) {
            let loc = gr.location(in: gr.view)
            if gr.state == .began { lastScrollPt = loc; return }
            if gr.state == .changed {
                let dx = Double(loc.x - lastScrollPt.x) * 2.4
                let dy = Double(loc.y - lastScrollPt.y) * 2.4
                lastScrollPt = loc
                parent.onScroll(dx, dy)
            }
        }
    }
}

// MARK: - Dedicated Right-Edge 1-Thumb Scroll Strip

struct LiveStageScrollStrip: UIViewRepresentable {
    let onScrollDelta: (Double) -> Void

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeUIView(context: Context) -> UIView {
        let v = UIView()
        v.backgroundColor = .clear
        let pan = UIPanGestureRecognizer(target: context.coordinator, action: #selector(Coordinator.handlePan(_:)))
        pan.minimumNumberOfTouches = 1
        pan.maximumNumberOfTouches = 1
        v.addGestureRecognizer(pan)
        return v
    }

    func updateUIView(_ uiView: UIView, context: Context) {
        context.coordinator.parent = self
    }

    @MainActor
    final class Coordinator: NSObject {
        var parent: LiveStageScrollStrip
        private var lastY: CGFloat = 0
        init(_ parent: LiveStageScrollStrip) { self.parent = parent }

        @objc func handlePan(_ gr: UIPanGestureRecognizer) {
            let y = gr.location(in: gr.view).y
            if gr.state == .began { lastY = y; return }
            if gr.state == .changed {
                let dy = Double(y - lastY) * 3.0
                lastY = y
                parent.onScrollDelta(dy)
            }
        }
    }
}

// MARK: - Root Resident Overlay (Fullscreen Portrait / Landscape + Magnetic Draggable PiP)

struct LiveStageOverlayView: View {
    @Environment(WorkbenchStore.self) private var store
    @AppStorage("veeco.livestage.touchMode") private var touchModeRaw: String = LiveStageTouchMode.trackpad.rawValue

    @State private var showKeyboardDrawer = false
    @State private var showPilotBar = false
    @State private var macInputText = ""
    @State private var secretMode = false
    @State private var pilotText = ""
    @State private var pendingConfirmInstruction: String?
    @State private var hudDimmed = false
    @State private var hudFadeTask: Task<Void, Never>?

    // PiP position state
    @State private var pipCenter: CGPoint = .zero
    @State private var pipDragStart: CGPoint?
    @State private var keyboardHeight: CGFloat = 0

    private var ls: LiveStageController { store.liveStage }

    private var touchMode: LiveStageTouchMode {
        get { LiveStageTouchMode(rawValue: touchModeRaw) ?? .trackpad }
        nonmutating set { touchModeRaw = newValue.rawValue }
    }

    var body: some View {
        GeometryReader { geo in
            ZStack {
                switch ls.presentation {
                case .closed:
                    EmptyView()
                case .fullscreen:
                    fullscreenStage(geo: geo)
                        .transition(.opacity.combined(with: .scale(scale: 0.96)))
                case .pip:
                    floatingPiP(geo: geo)
                        .transition(.scale(scale: 0.85).combined(with: .opacity))
                case .pipTuckedRight:
                    tuckedRightHandle(geo: geo)
                        .transition(.move(edge: .trailing))
                }
            }
            .animation(.easeOut(duration: 0.2), value: ls.presentation)
            .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillChangeFrameNotification)) { note in
                guard let endFrame = note.userInfo?[UIResponder.keyboardFrameEndUserInfoKey] as? CGRect else { return }
                let screenH = UIScreen.main.bounds.height
                let h = max(0, screenH - endFrame.origin.y)
                withAnimation(.easeOut(duration: 0.22)) {
                    keyboardHeight = h
                }
            }
            .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillHideNotification)) { _ in
                withAnimation(.easeOut(duration: 0.22)) {
                    keyboardHeight = 0
                }
            }
        }
        .alert("确认高危操作", isPresented: Binding(
            get: { pendingConfirmInstruction != nil },
            set: { if !$0 { pendingConfirmInstruction = nil } }
        )) {
            Button("取消", role: .cancel) { pendingConfirmInstruction = nil }
            Button("确认执行", role: .destructive) {
                if let instr = pendingConfirmInstruction {
                    pendingConfirmInstruction = nil
                    Task {
                        let res = await ls.sendPilot(instruction: instr, confirmed: true)
                        store.showToast(res.message)
                    }
                }
            }
        } message: {
            Text(pendingConfirmInstruction ?? "")
        }
    }

    // MARK: - Fullscreen Stage

    @ViewBuilder
    private func fullscreenStage(geo: GeometryProxy) -> some View {
        let isPhone = UIDevice.current.userInterfaceIdiom == .phone
        let isWide = isPhone ? ls.isLandscape : (ls.isLandscape || geo.size.width > geo.size.height)
        ZStack {
            Color.black.ignoresSafeArea()

            if isWide {
                ZStack(alignment: .top) {
                    viewportLayer
                        .ignoresSafeArea(edges: .bottom)

                    landscapeHudPill
                        .padding(.top, 10)
                        .opacity(hudDimmed ? 0.75 : 1.0)
                        .animation(.easeOut(duration: 0.22), value: hudDimmed)
                        .onAppear { bumpLandscapeHud() }
                }
                .overlay(alignment: .bottomTrailing) {
                    Button {
                        Haptics.selection()
                        ls.setLandscape(false)
                    } label: {
                        HStack(spacing: 5) {
                            Image(systemName: "arrow.down.right.and.arrow.up.left")
                                .font(.system(size: 13, weight: .bold))
                            Text("退出全屏")
                                .font(.caption.weight(.semibold))
                        }
                        .foregroundStyle(.white)
                        .padding(.horizontal, 12)
                        .frame(height: 36)
                        .background(Color.black.opacity(0.72), in: Capsule())
                        .overlay(Capsule().strokeBorder(Color.white.opacity(0.25), lineWidth: 0.8))
                    }
                    .buttonStyle(.plain)
                    .padding(14)
                    .accessibilityLabel("退出横屏全屏")
                }
                .overlay(alignment: .bottom) {
                    VStack(spacing: 8) {
                        if showKeyboardDrawer { keyboardDrawer }
                        if showPilotBar { pilotInputBar }
                    }
                    .padding(.horizontal, 24)
                    .padding(.bottom, (showKeyboardDrawer || showPilotBar) ? 54 : 10)
                }
            } else {
                VStack(spacing: 0) {
                    portraitTopBar

                    if !ls.availableWindows.isEmpty {
                        quickWindowStrip
                    }

                    // Screen display: full-height in Direct mode, 44% ergonomic top in Trackpad mode
                    ZStack(alignment: .bottomTrailing) {
                        if touchMode == .direct {
                            viewportLayer
                                .frame(maxWidth: .infinity, maxHeight: .infinity)
                                .background(Color(white: 0.05))
                        } else {
                            let targetH = min(geo.size.height * 0.44, max(230, geo.size.width * 0.65))
                            viewportLayer
                                .frame(maxWidth: .infinity)
                                .frame(height: targetH)
                                .background(Color(white: 0.07))
                        }

                        if ls.frameImage != nil {
                            Button {
                                Haptics.selection()
                                ls.setLandscape(true)
                            } label: {
                                Image(systemName: "arrow.up.left.and.arrow.down.right")
                                    .font(.system(size: 13, weight: .semibold))
                                    .foregroundStyle(.white)
                                    .frame(width: 34, height: 34)
                                    .background(Color.black.opacity(0.62), in: Circle())
                                    .overlay(Circle().strokeBorder(Color.white.opacity(0.2), lineWidth: 0.6))
                            }
                            .padding(10)
                            .accessibilityLabel("横屏全屏查看")
                        }
                    }

                    // Tactile Trackpad Zone (Trackpad mode only)
                    if touchMode == .trackpad {
                        tactileTrackpadSection
                    }

                    if !ls.inputErrorMessage.isEmpty {
                        HStack(spacing: 6) {
                            Image(systemName: "exclamationmark.triangle.fill")
                                .font(.caption2)
                                .foregroundStyle(VeecoPalette.warn)
                            Text(ls.inputErrorMessage)
                                .font(.caption2)
                                .foregroundStyle(.white.opacity(0.9))
                                .lineLimit(1)
                            Spacer()
                            Button("忽略") { ls.inputErrorMessage = "" }
                                .font(.caption2.weight(.semibold))
                                .foregroundStyle(.white.opacity(0.6))
                        }
                        .padding(.horizontal, 14)
                        .padding(.vertical, 5)
                        .background(Color(white: 0.14))
                    }

                    if ls.pilotActive || !ls.pilotSummary.isEmpty {
                        pilotStatusStrip
                    }

                    if !ls.taskId.isEmpty {
                        takeoverStrip
                    }

                    if showKeyboardDrawer {
                        keyboardDrawer
                    }

                    if showPilotBar {
                        pilotInputBar
                    }

                    portraitBottomDock
                }
            }
        }
        .preferredColorScheme(.dark)
    }

    // MARK: - 1-Tap Quick Window Focus Strip

    private var quickWindowStrip: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 6) {
                quickSourceChip(title: "全屏", active: ls.mode == "desktop") {
                    Task { await ls.switchSource(mode: "desktop", api: store.api) }
                }
                ForEach(ls.availableWindows.prefix(6)) { win in
                    let active = ls.mode == "window" && ls.selectedWindowId == win.id
                    quickSourceChip(title: win.shortChipTitle, active: active) {
                        Task { await ls.switchSource(mode: "window", window: win, api: store.api) }
                    }
                }
                quickSourceChip(title: "浏览器", active: ls.mode == "browser") {
                    Task { await ls.switchSource(mode: "browser", api: store.api) }
                }
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 5)
        }
        .background(Color.black)
    }

    private func quickSourceChip(title: String, active: Bool, action: @escaping () -> Void) -> some View {
        Button {
            Haptics.selection()
            action()
        } label: {
            Text(title)
                .font(.caption.weight(active ? .semibold : .medium))
                .foregroundStyle(active ? .black : .white.opacity(0.78))
                .padding(.horizontal, 10)
                .frame(height: 26)
                .background(active ? Color.white : Color.white.opacity(0.12), in: Capsule())
        }
        .buttonStyle(.plain)
    }

    // MARK: - Tactile MacBook-Style Trackpad + Scroll Strip + Mouse Buttons

    private var tactileTrackpadSection: some View {
        VStack(spacing: 8) {
            HStack(spacing: 8) {
                // Main single-thumb cursor pad
                ZStack {
                    RoundedRectangle(cornerRadius: 14, style: .continuous)
                        .fill(Color(white: 0.11))
                        .overlay(
                            RoundedRectangle(cornerRadius: 14, style: .continuous)
                                .strokeBorder(ls.isDragLocked ? VeecoPalette.info.opacity(0.65) : Color.white.opacity(0.08), lineWidth: 1)
                        )
                    LiveStageThumbPad(
                        onMoveDelta: { dx, dy in
                            let speed = hypot(dx, dy)
                            let accel = min(2.4, max(0.9, 0.95 + speed * 0.04))
                            ls.moveCursor(toX: ls.cursorX + (dx * accel) / 360.0, y: ls.cursorY + (dy * accel) / 240.0)
                        },
                        onClick: { kind in ls.sendClick(kind: kind) },
                        onScroll: { dx, dy in ls.sendScroll(dx: dx, dy: dy) }
                    )
                    if ls.isDragLocked {
                        Text("拖拽锁定中 · 移动手指拖动，点左键释放")
                            .font(.caption2.weight(.semibold))
                            .foregroundStyle(VeecoPalette.info)
                            .allowsHitTesting(false)
                    } else if ls.showTrackpadHint {
                        VStack(spacing: 5) {
                            Image(systemName: "hand.draw")
                                .font(.title3.weight(.light))
                                .foregroundStyle(.white.opacity(0.32))
                            Text("单指移光标 · 双指或右侧滚轮滚动")
                                .font(.caption2)
                                .foregroundStyle(.white.opacity(0.38))
                        }
                        .allowsHitTesting(false)
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)

                // Dedicated 1-Thumb Vertical Scroll Strip (▲ tap / slide track / ▼ tap)
                VStack(spacing: 0) {
                    Button {
                        Haptics.selection()
                        ls.sendScroll(dx: 0, dy: 160, immediate: true)
                    } label: {
                        Image(systemName: "chevron.up")
                            .font(.system(size: 12, weight: .bold))
                            .foregroundStyle(.white.opacity(0.8))
                            .frame(maxWidth: .infinity)
                            .frame(height: 34)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("向上滚动")

                    ZStack {
                        Text("滚\n轮")
                            .font(.caption2.weight(.medium))
                            .multilineTextAlignment(.center)
                            .foregroundStyle(.white.opacity(0.45))
                            .allowsHitTesting(false)

                        LiveStageScrollStrip { dy in
                            ls.sendScroll(dx: 0, dy: dy)
                        }
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)

                    Button {
                        Haptics.selection()
                        ls.sendScroll(dx: 0, dy: -160, immediate: true)
                    } label: {
                        Image(systemName: "chevron.down")
                            .font(.system(size: 12, weight: .bold))
                            .foregroundStyle(.white.opacity(0.8))
                            .frame(maxWidth: .infinity)
                            .frame(height: 34)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("向下滚动")
                }
                .background(Color(white: 0.11), in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: 14, style: .continuous)
                        .strokeBorder(Color.white.opacity(0.08), lineWidth: 1)
                )
                .frame(width: 50)
                .frame(maxHeight: .infinity)
            }

            // Tactile Mac Mouse Button Row
            HStack(spacing: 8) {
                Button {
                    ls.sendClick(kind: "click")
                } label: {
                    Text(ls.isDragLocked ? "释放拖拽" : "左键点击")
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(ls.isDragLocked ? .black : .white)
                        .frame(maxWidth: .infinity)
                        .frame(height: 40)
                        .background(ls.isDragLocked ? VeecoPalette.info : Color.white.opacity(0.14), in: RoundedRectangle(cornerRadius: 11, style: .continuous))
                }
                .buttonStyle(.plain)

                Button {
                    ls.sendClick(kind: "right_click")
                } label: {
                    Text("右键")
                        .font(.subheadline.weight(.medium))
                        .foregroundStyle(.white)
                        .frame(width: 68, height: 40)
                        .background(Color.white.opacity(0.14), in: RoundedRectangle(cornerRadius: 11, style: .continuous))
                }
                .buttonStyle(.plain)

                Button {
                    ls.toggleDragLock()
                } label: {
                    HStack(spacing: 3) {
                        Image(systemName: ls.isDragLocked ? "lock.fill" : "hand.point.up.left")
                            .font(.caption)
                        Text("拖拽")
                            .font(.subheadline.weight(.medium))
                    }
                    .foregroundStyle(ls.isDragLocked ? .black : .white)
                    .frame(width: 72, height: 40)
                    .background(ls.isDragLocked ? VeecoPalette.info : Color.white.opacity(0.14), in: RoundedRectangle(cornerRadius: 11, style: .continuous))
                }
                .buttonStyle(.plain)

                Button {
                    ls.toggleZoom()
                } label: {
                    Text(ls.isZoomedIn ? "1×" : "2×")
                        .font(.subheadline.monospacedDigit().weight(.semibold))
                        .foregroundStyle(ls.isZoomedIn ? .black : .white)
                        .frame(width: 48, height: 40)
                        .background(ls.isZoomedIn ? Color.white : Color.white.opacity(0.14), in: RoundedRectangle(cornerRadius: 11, style: .continuous))
                }
                .buttonStyle(.plain)
            }
        }
        .padding(.horizontal, 12)
        .padding(.top, 8)
        .padding(.bottom, 4)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color.black)
    }

    @ViewBuilder
    private var viewportLayer: some View {
        ZStack(alignment: .bottomLeading) {
            ZStack {
                if ls.frameImage != nil {
                    LiveStageViewport(
                        image: ls.frameImage,
                        touchMode: touchMode,
                        cursorX: ls.cursorX,
                        cursorY: ls.cursorY,
                        isZoomedIn: ls.isZoomedIn,
                        zoomCommandToken: ls.zoomCommandToken,
                        ripple: ls.lastTapRipple,
                        onMoveCursor: { nx, ny in ls.moveCursor(toX: nx, y: ny) },
                        onClick: { kind, nx, ny in ls.sendClick(kind: kind, x: nx, y: ny) },
                        onScrollAt: { dx, dy, ax, ay in ls.sendScroll(dx: dx, dy: dy, atX: ax, atY: ay) },
                        onZoomScaleChanged: { scale in ls.syncZoomScaleFromViewport(scale) },
                        onAnyTouch: { bumpLandscapeHud() }
                    )
                } else if !ls.errorMessage.isEmpty {
                    VStack(spacing: 10) {
                        Image(systemName: "desktopcomputer.trianglebadge.exclamationmark")
                            .font(.title2)
                            .foregroundStyle(.white.opacity(0.75))
                        Text(ls.errorMessage)
                            .font(.footnote)
                            .foregroundStyle(.white.opacity(0.75))
                            .multilineTextAlignment(.center)
                            .padding(.horizontal, 24)
                        Button("重试连接") {
                            Task { await ls.startOrRestartSession(api: store.api) }
                        }
                        .buttonStyle(.borderedProminent)
                    }
                } else {
                    VStack(spacing: 8) {
                        ProgressView().tint(.white)
                        Text(ls.statusText.isEmpty ? "正在连接电脑实时画面…" : ls.statusText)
                            .font(.caption)
                            .foregroundStyle(.white.opacity(0.7))
                    }
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)

            if ls.frameImage != nil && ls.isZoomedIn {
                Button {
                    ls.resetZoom()
                } label: {
                    HStack(spacing: 4) {
                        Image(systemName: "minus.magnifyingglass")
                            .font(.system(size: 12, weight: .bold))
                        Text("1× 缩小")
                            .font(.caption.monospacedDigit().weight(.semibold))
                    }
                    .foregroundStyle(.black)
                    .padding(.horizontal, 11)
                    .frame(height: 32)
                    .background(Color.white.opacity(0.92), in: Capsule())
                    .shadow(color: Color.black.opacity(0.32), radius: 6, y: 2)
                }
                .buttonStyle(.plain)
                .padding(10)
                .accessibilityLabel("缩小还原到 1 倍")
            }
        }
    }

    // MARK: - Single Top Bar (Portrait)

    private var portraitTopBar: some View {
        HStack(spacing: 8) {
            Button {
                Haptics.selection()
                ls.minimizeToPiP()
            } label: {
                Image(systemName: "chevron.down")
                    .font(.system(size: 16, weight: .semibold))
                    .foregroundStyle(.white)
                    .frame(width: 40, height: 40)
                    .background(Color.white.opacity(0.12), in: Circle())
            }
            .accessibilityLabel("缩小为悬浮小窗")

            Spacer(minLength: 4)

            sourceAndTelemetryMenu

            Spacer(minLength: 4)

            Button {
                Haptics.light()
                Task { await ls.disconnectAndClose(api: store.api) }
            } label: {
                Image(systemName: "xmark")
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(.white)
                    .frame(width: 40, height: 40)
                    .background(Color.white.opacity(0.12), in: Circle())
            }
            .accessibilityLabel("关闭并断开远程画面")
        }
        .padding(.horizontal, 12)
        .frame(height: 48)
        .background(Color.black)
    }

    private var sourceAndTelemetryMenu: some View {
        Menu {
            Section("画面源") {
                Button {
                    Task { await ls.switchSource(mode: "desktop", api: store.api) }
                } label: {
                    Label("全屏桌面", systemImage: ls.mode == "desktop" ? "checkmark" : "display")
                }
                Button {
                    Task { await ls.switchSource(mode: "browser", api: store.api) }
                } label: {
                    Label("隔离浏览器", systemImage: ls.mode == "browser" ? "checkmark" : "globe")
                }
            }
            if !ls.availableWindows.isEmpty {
                Section("切换打开的窗口") {
                    ForEach(ls.availableWindows.prefix(12)) { win in
                        let selected = ls.mode == "window" && ls.selectedWindowId == win.id
                        Button {
                            Task { await ls.switchSource(mode: "window", window: win, api: store.api) }
                        } label: {
                            Label(win.title, systemImage: selected ? "checkmark" : "macwindow")
                        }
                    }
                }
            }
            Section("画质与帧率") {
                Button { Task { await ls.switchQuality("auto", api: store.api) } } label: {
                    Label("自动智能 (20fps)", systemImage: ls.quality == "auto" ? "checkmark" : "sparkles")
                }
                Button { Task { await ls.switchQuality("ultra", api: store.api) } } label: {
                    Label("高帧顺滑 (24fps)", systemImage: ls.quality == "ultra" ? "checkmark" : "bolt.fill")
                }
                Button { Task { await ls.switchQuality("hd", api: store.api) } } label: {
                    Label("原画高清 (15fps)", systemImage: ls.quality == "hd" ? "checkmark" : "4k.tv")
                }
                Button { Task { await ls.switchQuality("smooth", api: store.api) } } label: {
                    Label("省流流畅 (12fps)", systemImage: ls.quality == "smooth" ? "checkmark" : "speedometer")
                }
                Button { Task { await ls.toggleKeepAwake(api: store.api) } } label: {
                    Label(ls.keepAwake ? "已开启防休眠" : "开启防休眠", systemImage: ls.keepAwake ? "checkmark.circle.fill" : "moon.zzz")
                }
            }
        } label: {
            HStack(spacing: 6) {
                Circle()
                    .fill(ls.latencyToneColor)
                    .frame(width: 7, height: 7)
                Text(ls.sourceLabel)
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(.white)
                    .lineLimit(1)
                Text("·")
                    .foregroundStyle(.white.opacity(0.4))
                Text(ls.telemetryCompactLabel)
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(.white.opacity(0.8))
                    .lineLimit(1)
                Image(systemName: "chevron.down")
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundStyle(.white.opacity(0.6))
            }
            .padding(.horizontal, 12)
            .frame(height: 36)
            .background(Color.white.opacity(0.12), in: Capsule())
        }
        // NOTE: NO .onTapGesture here — attaching it swallows Menu taps in SwiftUI!
    }

    // MARK: - Contextual Strips

    private var pilotStatusStrip: some View {
        HStack(spacing: 8) {
            if ls.pilotActive {
                ProgressView().controlSize(.mini).tint(VeecoPalette.info)
            } else {
                Image(systemName: "sparkles").font(.caption2).foregroundStyle(VeecoPalette.info)
            }
            Text(ls.pilotSummary.isEmpty ? "Pilot 执行中…" : ls.pilotSummary)
                .font(.caption)
                .foregroundStyle(.white.opacity(0.9))
                .lineLimit(1)
            Spacer()
            if ls.pilotActive {
                Button("中止") { ls.stopPilot() }
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.red)
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 6)
        .background(Color(white: 0.11))
    }

    private var takeoverStrip: some View {
        HStack(spacing: 8) {
            Circle().fill(VeecoPalette.warn).frame(width: 6, height: 6)
            Text("任务人工接管中")
                .font(.caption.weight(.medium))
                .foregroundStyle(.white.opacity(0.85))
            Spacer()
            Button {
                Haptics.success()
                Task { await ls.handbackAndClose(api: store.api) }
            } label: {
                Label("交还继续", systemImage: "checkmark")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.black)
                    .padding(.horizontal, 12)
                    .padding(.vertical, 5)
                    .background(VeecoPalette.ok, in: Capsule())
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 6)
        .background(Color(white: 0.10))
    }

    // MARK: - Single Bottom Dock

    private var portraitBottomDock: some View {
        HStack(spacing: 10) {
            HStack(spacing: 2) {
                ForEach(LiveStageTouchMode.allCases) { m in
                    let active = touchMode == m
                    Button {
                        Haptics.selection()
                        touchMode = m
                    } label: {
                        Text(m.label)
                            .font(.caption.weight(active ? .semibold : .medium))
                            .foregroundStyle(active ? Color.black : Color.white.opacity(0.75))
                            .padding(.horizontal, 10)
                            .frame(height: 32)
                            .background(active ? Color.white : Color.clear, in: Capsule())
                    }
                    .buttonStyle(.plain)
                }
            }
            .padding(3)
            .background(Color.white.opacity(0.12), in: Capsule())

            Spacer(minLength: 4)

            Button {
                Haptics.light()
                withAnimation(.easeOut(duration: 0.18)) {
                    showKeyboardDrawer.toggle()
                    if showKeyboardDrawer { showPilotBar = false }
                }
            } label: {
                HStack(spacing: 5) {
                    Image(systemName: ls.secureInputActive ? "lock.fill" : "keyboard")
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(ls.secureInputActive ? VeecoPalette.warn : (showKeyboardDrawer ? .black : .white))
                    Text("键盘")
                        .font(.subheadline.weight(.medium))
                        .foregroundStyle(showKeyboardDrawer ? .black : .white)
                }
                .padding(.horizontal, 12)
                .frame(height: 38)
                .background(showKeyboardDrawer ? Color.white : Color.white.opacity(0.14), in: Capsule())
            }
            .buttonStyle(.plain)

            Button {
                Haptics.light()
                withAnimation(.easeOut(duration: 0.18)) {
                    showPilotBar.toggle()
                    if showPilotBar { showKeyboardDrawer = false }
                }
            } label: {
                HStack(spacing: 5) {
                    Image(systemName: "sparkles")
                        .font(.system(size: 13.5, weight: .semibold))
                        .foregroundStyle(showPilotBar ? .black : VeecoPalette.info)
                    Text("Pilot")
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(showPilotBar ? .black : .white)
                }
                .padding(.horizontal, 13)
                .frame(height: 38)
                .background(showPilotBar ? Color.white : Color.white.opacity(0.14), in: Capsule())
            }
            .buttonStyle(.plain)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(Color.black)
    }

    // MARK: - Inline Mac Keyboard + Dictation + Secure Input Drawer

    private var keyboardDrawer: some View {
        VStack(spacing: 8) {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 6) {
                    hotkeyChip("Esc") { ls.sendKey("escape") }
                    hotkeyChip("Tab") { ls.sendKey("tab") }
                    hotkeyChip("⌘C") { ls.sendKey("c", modifiers: ["cmd"]) }
                    hotkeyChip("⌘V") { ls.sendKey("v", modifiers: ["cmd"]) }
                    hotkeyChip("⌘Z") { ls.sendKey("z", modifiers: ["cmd"]) }
                    hotkeyChip("⌘A") { ls.sendKey("a", modifiers: ["cmd"]) }
                    hotkeyChip("⌫") { ls.sendKey("backspace") }
                    hotkeyChip("⏎") { ls.sendKey("enter") }
                    Button {
                        Haptics.selection()
                        secretMode.toggle()
                    } label: {
                        HStack(spacing: 3) {
                            Image(systemName: secretMode ? "lock.fill" : "lock.open")
                                .font(.caption2)
                            Text(secretMode ? "密码直注" : "普通")
                                .font(.caption.weight(.semibold))
                        }
                        .foregroundStyle(secretMode ? .black : .white)
                        .padding(.horizontal, 10)
                        .frame(height: 30)
                        .background(secretMode ? VeecoPalette.warn : Color.white.opacity(0.14), in: Capsule())
                    }
                    .buttonStyle(.plain)
                }
                .padding(.horizontal, 12)
            }

            HStack(spacing: 6) {
                Group {
                    if secretMode {
                        SecureField("输入密码或验证码（直注 Mac，不进剪贴板）", text: $macInputText)
                    } else {
                        TextField("输入或语音直输 Mac 焦点框…", text: $macInputText)
                    }
                }
                .font(.subheadline)
                .foregroundStyle(.white)
                .padding(.horizontal, 12)
                .frame(height: 38)
                .background(Color.white.opacity(0.12), in: Capsule())
                .submitLabel(.send)
                .onSubmit { flushMacInput() }

                if !secretMode {
                    VoiceMicButton(
                        voice: store.voice,
                        targetID: "ls-keyboard",
                        text: $macInputText,
                        visualSize: 32,
                        hitSize: 38,
                        fillsWhenIdle: true,
                        foregroundColor: .white,
                        accessibilityHintText: "轻点听写或长按直接打字到电脑焦点框",
                        onAutoSend: { txt in
                            ls.sendText(txt, secret: false)
                            macInputText = ""
                        },
                        onNotice: { msg, err in store.showToast(msg, isError: err) }
                    )
                }

                Button {
                    flushMacInput()
                } label: {
                    Image(systemName: "arrow.up")
                        .font(.system(size: 14, weight: .bold))
                        .foregroundStyle(.black)
                        .frame(width: 34, height: 34)
                        .background(macInputText.isEmpty ? Color.white.opacity(0.35) : Color.white, in: Circle())
                }
                .disabled(macInputText.isEmpty)
            }
            .padding(.horizontal, 12)
        }
        .padding(.vertical, 8)
        .background(Color(white: 0.11))
    }

    private func flushMacInput() {
        if store.voice.isRecording && store.voice.activeTargetID == "ls-keyboard" {
            macInputText = store.voice.stop()
        }
        let txt = macInputText
        guard !txt.isEmpty else { return }
        macInputText = ""
        ls.sendText(txt, secret: secretMode)
        if secretMode { store.showToast("已安全直注输入") }
    }

    // MARK: - Inline Pilot Voice/Text Command Bar

    private var pilotInputBar: some View {
        HStack(spacing: 6) {
            TextField("对电脑 Pilot 下语音/文字指令…", text: $pilotText)
                .font(.subheadline)
                .foregroundStyle(.white)
                .padding(.horizontal, 12)
                .frame(height: 38)
                .background(Color.white.opacity(0.12), in: Capsule())
                .submitLabel(.send)
                .onSubmit { flushPilotInput() }

            VoiceMicButton(
                voice: store.voice,
                targetID: "ls-pilot",
                text: $pilotText,
                visualSize: 32,
                hitSize: 38,
                fillsWhenIdle: true,
                foregroundColor: VeecoPalette.info,
                accessibilityHintText: "轻点听写或长按语音指挥 Pilot 操作电脑",
                onAutoSend: { cmd in
                    pilotText = ""
                    Task {
                        let res = await ls.sendPilot(instruction: cmd)
                        if res.confirmRequired {
                            pendingConfirmInstruction = res.message
                        } else {
                            store.showToast(res.message)
                        }
                    }
                },
                onNotice: { msg, err in store.showToast(msg, isError: err) }
            )

            Button {
                flushPilotInput()
            } label: {
                Image(systemName: "paperplane.fill")
                    .font(.system(size: 13.5, weight: .semibold))
                    .foregroundStyle(.black)
                    .frame(width: 34, height: 34)
                    .background(pilotText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? Color.white.opacity(0.35) : VeecoPalette.info, in: Circle())
            }
            .disabled(pilotText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(Color(white: 0.11))
    }

    private func flushPilotInput() {
        if store.voice.isRecording && store.voice.activeTargetID == "ls-pilot" {
            pilotText = store.voice.stop()
        }
        let cmd = pilotText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cmd.isEmpty else { return }
        pilotText = ""
        Task {
            let res = await ls.sendPilot(instruction: cmd)
            if res.confirmRequired {
                pendingConfirmInstruction = res.message
            } else {
                store.showToast(res.message)
            }
        }
    }

    private func hotkeyChip(_ title: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(title)
                .font(.caption.monospaced().weight(.semibold))
                .foregroundStyle(.white)
                .padding(.horizontal, 10)
                .frame(height: 30)
                .background(Color.white.opacity(0.14), in: Capsule())
        }
        .buttonStyle(.plain)
    }

    // MARK: - Landscape Single Floating HUD Pill

    private var landscapeHudPill: some View {
        HStack(spacing: 4) {
            Button {
                bumpLandscapeHud()
                ls.minimizeToPiP()
            } label: {
                Image(systemName: "chevron.down")
                    .font(.system(size: 13.5, weight: .bold))
                    .frame(minWidth: 36, minHeight: 36)
                    .contentShape(Rectangle())
            }
            HStack(spacing: 4) {
                Circle().fill(ls.latencyToneColor).frame(width: 6, height: 6)
                Text(ls.telemetryCompactLabel)
                    .font(.caption2.monospacedDigit().weight(.medium))
            }
            .padding(.horizontal, 4)
            Button {
                bumpLandscapeHud()
                touchMode = (touchMode == .trackpad) ? .direct : .trackpad
            } label: {
                Text(touchMode.label)
                    .font(.caption2.weight(.semibold))
                    .padding(.horizontal, 8)
                    .frame(minHeight: 28)
                    .background(Color.white.opacity(0.2), in: Capsule())
                    .frame(minHeight: 36)
                    .contentShape(Rectangle())
            }
            Button {
                bumpLandscapeHud()
                withAnimation(.easeOut(duration: 0.16)) {
                    showKeyboardDrawer.toggle()
                    if showKeyboardDrawer { showPilotBar = false }
                }
            } label: {
                Image(systemName: ls.secureInputActive ? "lock.fill" : "keyboard")
                    .font(.system(size: 13.5, weight: .semibold))
                    .frame(minWidth: 36, minHeight: 36)
                    .contentShape(Rectangle())
            }
            Button {
                bumpLandscapeHud()
                withAnimation(.easeOut(duration: 0.16)) {
                    showPilotBar.toggle()
                    if showPilotBar { showKeyboardDrawer = false }
                }
            } label: {
                Image(systemName: "sparkles")
                    .font(.system(size: 13.5, weight: .semibold))
                    .foregroundStyle(VeecoPalette.info)
                    .frame(minWidth: 36, minHeight: 36)
                    .contentShape(Rectangle())
            }
            Button {
                Haptics.selection()
                ls.setLandscape(false)
            } label: {
                Image(systemName: "arrow.down.right.and.arrow.up.left")
                    .font(.system(size: 13.5, weight: .semibold))
                    .frame(minWidth: 36, minHeight: 36)
                    .contentShape(Rectangle())
            }
            .accessibilityLabel("退出横屏全屏")
        }
        .buttonStyle(.plain)
        .foregroundStyle(.white)
        .padding(.horizontal, 10)
        .frame(height: 40)
        .background(.ultraThinMaterial.opacity(0.92), in: Capsule())
        .overlay(Capsule().strokeBorder(Color.white.opacity(0.2), lineWidth: 0.6))
    }

    private func bumpLandscapeHud() {
        hudDimmed = false
        hudFadeTask?.cancel()
        hudFadeTask = Task { @MainActor in
            try? await Task.sleep(nanoseconds: 3_000_000_000)
            if !Task.isCancelled {
                hudDimmed = true
            }
        }
    }

    // MARK: - Magnetic Draggable Floating PiP

    private func floatingPiP(geo: GeometryProxy) -> some View {
        let pipW: CGFloat = 168
        let pipH: CGFloat = 105
        let safeTop = max(geo.safeAreaInsets.top, 44) + 54
        let safeBottom = max(geo.size.height - max(keyboardHeight, geo.safeAreaInsets.bottom) - 104, safeTop + pipH)
        let defaultPos = CGPoint(x: geo.size.width - pipW * 0.5 - 12, y: safeTop + pipH * 0.5)
        let rawPos = pipCenter == .zero ? defaultPos : pipCenter
        let effY = (keyboardHeight > 0 && rawPos.y > safeBottom - pipH * 0.5)
            ? (safeTop + pipH * 0.5)
            : min(max(rawPos.y, safeTop + pipH * 0.5), safeBottom - pipH * 0.5)
        let effX = min(max(rawPos.x, 24 + pipW * 0.5), geo.size.width - pipW * 0.5 - 8)

        return ZStack(alignment: .topTrailing) {
            ZStack {
                Color.black
                if let img = ls.frameImage {
                    Image(uiImage: img)
                        .resizable()
                        .aspectRatio(contentMode: .fill)
                } else {
                    ProgressView().controlSize(.small).tint(.white)
                }
            }
            .frame(width: pipW, height: pipH)
            .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .strokeBorder(Color.white.opacity(0.24), lineWidth: 0.9)
            )
            .shadow(color: Color.black.opacity(0.32), radius: 12, y: 5)
            .overlay(alignment: .topLeading) {
                Circle()
                    .fill(ls.latencyToneColor)
                    .frame(width: 7, height: 7)
                    .padding(7)
            }
            .contentShape(Rectangle())
            .onTapGesture {
                Haptics.selection()
                ls.expandFromPiP()
            }

            Button {
                Haptics.light()
                Task { await ls.disconnectAndClose(api: store.api) }
            } label: {
                Image(systemName: "xmark")
                    .font(.system(size: 10, weight: .bold))
                    .foregroundStyle(.white)
                    .frame(width: 22, height: 22)
                    .background(Color.black.opacity(0.65), in: Circle())
                    .frame(width: 36, height: 36)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("关闭悬浮实时画面")
        }
        .position(x: effX, y: effY)
        .gesture(
            DragGesture()
                .onChanged { val in
                    if pipDragStart == nil { pipDragStart = CGPoint(x: effX, y: effY) }
                    let start = pipDragStart ?? defaultPos
                    pipCenter = CGPoint(x: start.x + val.translation.width, y: start.y + val.translation.height)
                }
                .onEnded { val in
                    pipDragStart = nil
                    let endX = (pipCenter == .zero ? defaultPos.x : pipCenter.x)
                    if endX > geo.size.width - pipW * 0.18 || val.predictedEndTranslation.width > 90 {
                        Haptics.selection()
                        ls.presentation = .pipTuckedRight
                    } else {
                        let snapX = endX < geo.size.width * 0.5
                            ? (24 + pipW * 0.5)
                            : (geo.size.width - pipW * 0.5 - 12)
                        withAnimation(.spring(response: 0.25, dampingFraction: 0.85)) {
                            pipCenter = CGPoint(x: snapX, y: effY)
                        }
                    }
                }
        )
    }

    private func tuckedRightHandle(geo: GeometryProxy) -> some View {
        let safeY = max(geo.safeAreaInsets.top + 110, min(pipCenter.y == 0 ? 220 : pipCenter.y, geo.size.height - 160))
        return Button {
            Haptics.selection()
            ls.presentation = .pip
        } label: {
            VStack(spacing: 4) {
                Circle().fill(ls.latencyToneColor).frame(width: 6, height: 6)
                Image(systemName: "chevron.left")
                    .font(.system(size: 11, weight: .bold))
                    .foregroundStyle(.white)
            }
            .frame(width: 28, height: 64)
            .background(Color.black.opacity(0.84), in: UnevenRoundedRectangle(topLeadingRadius: 12, bottomLeadingRadius: 12))
            .overlay(
                UnevenRoundedRectangle(topLeadingRadius: 12, bottomLeadingRadius: 12)
                    .strokeBorder(Color.white.opacity(0.22), lineWidth: 0.7)
            )
            .shadow(color: Color.black.opacity(0.28), radius: 8, x: -2, y: 2)
        }
        .buttonStyle(.plain)
        .position(x: geo.size.width - 14, y: safeY)
        .accessibilityLabel("展开电脑实时小窗")
    }
}

// MARK: - Compatibility Wrapper

struct LiveStageSheet: View {
    @Environment(WorkbenchStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    let taskId: String
    let lineId: String

    init(taskId: String = "", lineId: String = "personal") {
        self.taskId = taskId
        self.lineId = lineId
    }

    var body: some View {
        Color.clear.onAppear {
            store.liveStage.open(taskId: taskId, lineId: lineId, api: store.api)
            dismiss()
        }
    }
}
