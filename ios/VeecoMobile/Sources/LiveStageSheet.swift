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
    let fps: Int?
    let remainingSec: Int?
    let pilotActive: Bool?

    enum CodingKeys: String, CodingKey {
        case sessionId = "session_id"
        case taskId = "task_id"
        case lineId = "line_id"
        case mode
        case quality
        case fps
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

struct LiveStagePilotEngineInfo: Codable, Identifiable, Sendable {
    let ready: Bool?
    let kind: String?
    let id: String?
    let label: String?
    let restricted: Bool?
    let restrictReason: String?

    var idString: String { id ?? label ?? UUID().uuidString }

    enum CodingKeys: String, CodingKey {
        case ready
        case kind
        case id
        case label
        case restricted
        case restrictReason = "restrict_reason"
    }
}

struct LiveStagePreflightResponse: Codable, Sendable {
    let ok: Bool
    let screenRecording: Bool?
    let accessibility: Bool?
    let secureInput: Bool?
    let keepAwakeSupported: Bool?
    let codecCaps: [String]?
    let displays: [[String: String]]?
    let windows: [[String: String]]?
    let relay: LiveStageRelayCaps?
    let p2p: P2PPeerInfo?
    let pilotEngine: LiveStagePilotEngineInfo?
    let pilotEngines: [LiveStagePilotEngineInfo]?

    enum CodingKeys: String, CodingKey {
        case ok
        case screenRecording = "screen_recording"
        case accessibility
        case secureInput = "secure_input"
        case keepAwakeSupported = "keep_awake_supported"
        case codecCaps = "codec_caps"
        case displays
        case windows
        case relay
        case p2p
        case pilotEngine = "pilot_engine"
        case pilotEngines = "pilot_engines"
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
    case direct
    case trackpad

    var id: String { rawValue }
    var label: String {
        switch self {
        case .direct: return "触控"
        case .trackpad: return "鼠标"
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
    @ObservationIgnored private var latestFrameImage: UIImage?
    @ObservationIgnored var directFrameSink: ((UIImage) -> Void)?
    @ObservationIgnored private var pendingDroppedFrames: Int = 0
    @ObservationIgnored private var lastDecodedV264Seq: UInt32 = 0
    @ObservationIgnored private var lastLagFlushAt: TimeInterval = 0
    var currentDisplayImage: UIImage? { latestFrameImage ?? frameImage }
    var mode: String = "desktop"
    var quality: String = "auto"
    var activeCodec: String = "h264"
    private var currentBitrateKbps: Int = 2200
    var targetFps: Int = {
        let saved = UserDefaults.standard.integer(forKey: "veeco.livestage.fps.v2")
        return [10, 20, 30].contains(saved) ? saved : 20
    }()
    var keepAwake: Bool = true
    var autoPopupKeyboardOnInput: Bool = {
        if UserDefaults.standard.object(forKey: "veeco.livestage.autoPopupKeyboard") == nil { return true }
        return UserDefaults.standard.bool(forKey: "veeco.livestage.autoPopupKeyboard")
    }()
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
    var rateState: String = "steady"
    var rateBitrateKbps: Int = 0
    var rateFps: Int = 0
    var localYieldMessage: String = ""
    var remoteControlPaused: Bool = false
    @ObservationIgnored private var localYieldClearTask: Task<Void, Never>?
    var secureInputActive: Bool = false
    var pilotActive: Bool = false
    var pilotStatus: String = "idle"
    var pilotRunToken: Int = 0
    var pilotSpeakText: String = ""
    var pilotSummary: String = ""
    var pilotEngineLabel: String = ""
    var autoPilotEngineLabel: String = ""
    var availablePilotEngines: [LiveStagePilotEngineInfo] = []
    var selectedPilotEngine: String = UserDefaults.standard.string(forKey: "veeco.livestage.pilotEngine") ?? ""
    var pendingConfirmPrompt: (id: String, instruction: String, summary: String)?
    private var lastHandledConfirmId: String = ""

    var effectivePilotLabel: String {
        if !selectedPilotEngine.isEmpty,
           let matched = availablePilotEngines.first(where: { ($0.id ?? "") == selectedPilotEngine }),
           let lbl = matched.label, !lbl.isEmpty {
            return lbl
        }
        if !pilotEngineLabel.isEmpty { return pilotEngineLabel }
        if !autoPilotEngineLabel.isEmpty { return autoPilotEngineLabel }
        return "自动"
    }

    var pilotShortBadge: String {
        let eid = selectedPilotEngine.isEmpty
            ? (availablePilotEngines.first(where: { ($0.label ?? "") == effectivePilotLabel })?.id ?? "")
            : selectedPilotEngine
        switch eid.lowercased() {
        case "antigravity": return "AGY"
        case "claude": return "Claude"
        case "codex": return "Codex"
        default:
            let lbl = effectivePilotLabel
            return lbl.count > 5 ? String(lbl.prefix(5)) : lbl
        }
    }

    func selectPilotEngine(_ engineId: String) {
        selectedPilotEngine = engineId
        UserDefaults.standard.set(engineId, forKey: "veeco.livestage.pilotEngine")
        if engineId.isEmpty {
            pilotEngineLabel = autoPilotEngineLabel
        } else if let matched = availablePilotEngines.first(where: { ($0.id ?? "") == engineId }),
                  let lbl = matched.label, !lbl.isEmpty {
            pilotEngineLabel = lbl
        }
        Haptics.selection()
    }

    // Virtual cursor, iPad-style direct touch & live keyboard streaming
    var cursorX: CGFloat = 0.5
    var cursorY: CGFloat = 0.5
    var isDragLocked: Bool = false
    var isDirectDragMode: Bool = false
    var isDirectDraggingNow: Bool = false
    var isLiveKeyboardFocused: Bool = false
    var liveInputIsSecure: Bool = false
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
    private var consecutivePingFailures: Int = 0

    // Single-flight coalesced cursor mover so moves NEVER starve click/pilot HTTP pool
    private var pendingMovePoint: (CGFloat, CGFloat, String)?
    private var moveLoopRunning: Bool = false
    private var directDragStartTask: Task<Void, Never>?
    private var lastScrollSendAt: TimeInterval = 0
    private var pendingScrollDX: Double = 0
    private var pendingScrollDY: Double = 0
    private var pendingScrollPoint: (CGFloat, CGFloat)?
    private var scrollFlushTask: Task<Void, Never>?
    private var liveKeyQueue: [(kind: String, text: String, key: String, secret: Bool)] = []
    private var liveKeyLoopRunning: Bool = false
    private var effectiveQuality: String = "auto"
    private weak var lastAPI: VeecoAPIClient?
    weak var connection: ConnectionManager?
    private var lastLanUpgradeAttemptAt: TimeInterval = 0
    private var lastP2PUpgradeAttemptAt: TimeInterval = 0
    private var streamOpenedBaseURL: String = ""

    private var isOnCloudRelay: Bool {
        guard let ch = connection?.activeChannel else { return false }
        return ch == .relay || ch == .cloudflare
    }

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
        let chPrefix: String = {
            switch connection?.activeChannel {
            case .p2p: return "P2P · "
            case .lan, .bonjour, .local: return ""
            case .relay: return "中继 · "
            default: return ""
            }
        }()
        if rttMs <= 0 {
            return session != nil ? "\(chPrefix)已连通 · \(targetFps)fps" : "离线"
        }
        if fps >= 0.5 {
            return "\(chPrefix)\(rttMs)ms · \(Int(round(fps)))fps"
        }
        return "\(chPrefix)\(rttMs)ms · 空闲"
    }

    func open(taskId: String = "", lineId: String = "personal", api: VeecoAPIClient) {
        self.lastAPI = api
        let effectiveLine = lineId.isEmpty ? "personal" : lineId
        if isActive && session != nil {
            if !taskId.isEmpty { self.taskId = taskId }
            presentation = .fullscreen
            if let sid = session?.sessionId, isOnCloudRelay {
                attemptLANUpgrade(sessionId: sid, api: api)
            }
            return
        }
        self.taskId = taskId
        self.lineId = effectiveLine
        presentation = .fullscreen
        Task { await startOrRestartSession(api: api) }
    }

    func minimizeToPiP() {
        releaseDragIfNeeded()
        if let latest = latestFrameImage {
            frameImage = latest
        }
        if isLandscape {
            isLandscape = false
            OrientationHelper.setLandscape(false)
        }
        presentation = .pip
    }

    func expandFromPiP() {
        if let latest = latestFrameImage {
            frameImage = latest
        }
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
        if isDirectDraggingNow {
            isDirectDraggingNow = false
            endDirectDrag(atX: cursorX, y: cursorY)
        }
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
            Task { @MainActor [weak self] in
                await self?.connection?.verifyOrReconnectOnForeground()
                guard let self, self.isActive, self.session?.sessionId == sid else { return }
                self.startStreamLoop(sessionId: sid, api: api)
                self.startTelemetryLoop(sessionId: sid, api: api)
                if self.isOnCloudRelay {
                    self.attemptLANUpgrade(sessionId: sid, api: api)
                }
            }
        }
    }

    func refreshPreflight(api: VeecoAPIClient) async {
        guard let pf = try? await api.liveStagePreflight() else { return }
        secureInputActive = pf.secureInput ?? false
        if let caps = pf.codecCaps, !caps.isEmpty {
            activeCodec = caps.contains("h264") ? "h264" : "jpeg"
        }
        if let list = pf.pilotEngines {
            availablePilotEngines = list
            if !selectedPilotEngine.isEmpty && !list.contains(where: { ($0.id ?? "") == selectedPilotEngine }) {
                selectedPilotEngine = ""
                UserDefaults.standard.set("", forKey: "veeco.livestage.pilotEngine")
            }
        }
        if let eng = pf.pilotEngine, eng.ready == true, let lbl = eng.label, !lbl.isEmpty {
            autoPilotEngineLabel = lbl
            if selectedPilotEngine.isEmpty {
                pilotEngineLabel = lbl
            }
        }
        let items = (pf.windows ?? []).compactMap { dict -> LiveStageWindowItem? in
            guard let id = dict["id"], !id.isEmpty else { return nil }
            let owner = dict["owner"] ?? ""
            let title = dict["title"] ?? owner
            let w = Int(dict["width"] ?? "") ?? 0
            let h = Int(dict["height"] ?? "") ?? 0
            return LiveStageWindowItem(id: id, owner: owner, title: title, width: w, height: h)
        }
        availableWindows = items
        if let p2pInfo = pf.p2p, p2pInfo.ready == true, isOnCloudRelay, let conn = connection {
            let now = Date().timeIntervalSinceReferenceDate
            if (now - lastP2PUpgradeAttemptAt) >= 8.0 {
                lastP2PUpgradeAttemptAt = now
                Task { @MainActor [weak self] in
                    let upgraded = await conn.upgradeToP2PIfAvailable(p2pInfo)
                    guard let self, upgraded, self.isActive, let sid = self.session?.sessionId else { return }
                    self.startStreamLoop(sessionId: sid, api: api)
                    if self.quality == "auto" && self.effectiveQuality != "auto" {
                        self.effectiveQuality = "auto"
                        _ = try? await api.switchLiveStage(
                            sessionId: sid,
                            mode: self.mode,
                            quality: "auto",
                            fps: self.targetFps,
                            codec: self.activeCodec,
                            windowId: self.mode == "window" ? self.selectedWindowId : "",
                            windowTitle: self.mode == "window" ? self.selectedWindowTitle : ""
                        )
                    }
                }
            }
        }
    }

    func startOrRestartSession(api: VeecoAPIClient) async {
        self.lastAPI = api
        streamTask?.cancel()
        telemetryTask?.cancel()
        lastDecodedV264Seq = 0
        isConnecting = true
        errorMessage = ""
        inputErrorMessage = ""
        statusText = "正在连接…"
        effectiveQuality = (quality == "auto" && isOnCloudRelay) ? "smooth" : quality

        let prevSid = session?.sessionId ?? ""
        async let pfTask: Void = refreshPreflight(api: api)
        do {
            let started = try await api.startLiveStage(
                taskId: taskId,
                lineId: lineId,
                mode: mode,
                windowId: mode == "window" ? selectedWindowId : "",
                windowTitle: mode == "window" ? selectedWindowTitle : "",
                quality: effectiveQuality,
                fps: targetFps,
                codec: activeCodec,
                keepAwake: keepAwake,
                replaceSessionId: prevSid
            )
            await pfTask
            session = started
            statusText = "已连接"
            errorMessage = ""
            startStreamLoop(sessionId: started.sessionId, api: api)
            startTelemetryLoop(sessionId: started.sessionId, api: api)
            if isOnCloudRelay {
                attemptLANUpgrade(sessionId: started.sessionId, api: api)
            }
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
        fps = 0
        lastFrameDecodedAt = 0
        lastDecodedV264Seq = 0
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
                fps: targetFps,
                codec: activeCodec,
                windowId: nextMode == "window" ? selectedWindowId : "",
                windowTitle: nextMode == "window" ? selectedWindowTitle : ""
            )
            session = updated
            statusText = "已切换至\(sourceLabel)"
            Task { @MainActor [weak self] in
                try? await Task.sleep(nanoseconds: 450_000_000)
                guard let self, self.isActive else { return }
                await self.refreshPreflight(api: api)
            }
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
            fps: targetFps,
            codec: activeCodec,
            windowId: mode == "window" ? selectedWindowId : "",
            windowTitle: mode == "window" ? selectedWindowTitle : ""
        ) {
            session = updated
        }
    }

    func switchFps(_ nextFps: Int, api: VeecoAPIClient) async {
        let clamped = max(1, min(30, nextFps))
        targetFps = clamped
        UserDefaults.standard.set(clamped, forKey: "veeco.livestage.fps.v2")
        guard let sid = session?.sessionId else { return }
        if let updated = try? await api.switchLiveStage(
            sessionId: sid,
            mode: mode,
            quality: effectiveQuality,
            fps: clamped,
            codec: activeCodec,
            windowId: mode == "window" ? selectedWindowId : "",
            windowTitle: mode == "window" ? selectedWindowTitle : ""
        ) {
            session = updated
        }
    }

    func toggleAutoPopupKeyboard() {
        autoPopupKeyboardOnInput.toggle()
        UserDefaults.standard.set(autoPopupKeyboardOnInput, forKey: "veeco.livestage.autoPopupKeyboard")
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
        latestFrameImage = nil
        pendingDroppedFrames = 0
        lastDecodedV264Seq = 0
        directFrameSink = nil
        presentation = .closed
        pilotActive = false
        pilotStatus = "idle"
        pilotRunToken = 0
        pilotSpeakText = ""
        pilotSummary = ""
        rttMs = 0
        fps = 0
        kbps = 0
        rateState = "steady"
        rateBitrateKbps = 0
        rateFps = 0
        localYieldMessage = ""
        remoteControlPaused = false
        localYieldClearTask?.cancel()
        localYieldClearTask = nil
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
        latestFrameImage = nil
        pendingDroppedFrames = 0
        lastDecodedV264Seq = 0
        directFrameSink = nil
        presentation = .closed
        pilotActive = false
        pilotStatus = "idle"
        pilotRunToken = 0
        pilotSpeakText = ""
        pilotSummary = ""
        rateState = "steady"
        rateBitrateKbps = 0
        rateFps = 0
        localYieldMessage = ""
        remoteControlPaused = false
        localYieldClearTask?.cancel()
        localYieldClearTask = nil
        taskId = ""
        inputErrorMessage = ""
        if let sid {
            try? await api.handbackLiveStage(sessionId: sid, taskId: tid)
        }
    }

    private func startStreamLoop(sessionId: String, api: VeecoAPIClient) {
        streamTask?.cancel()
        streamOpenedBaseURL = connection?.activeURL?.absoluteString ?? ""
        lastDecodedV264Seq = 0
        windowStartAt = Date().timeIntervalSinceReferenceDate
        frameCountWindow = 0
        bytesWindow = 0

        streamTask = Task { @MainActor [weak self] in
            var consecutiveStreamErrors = 0
            while !Task.isCancelled {
                guard let self, self.isActive else { break }
                var receivedAny = false
                do {
                    for try await decoded in api.streamLiveStageFrames(
                        sessionId: sessionId,
                        onNeedKeyframe: {
                            Task { try? await api.requestLiveStageKeyframe(sessionId: sessionId) }
                        },
                        onDropped: { [weak self] count in
                            Task { @MainActor [weak self] in
                                self?.recordDroppedFrames(count)
                            }
                        }
                    ) {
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

    func recordDroppedFrames(_ count: Int) {
        if count > 0 {
            pendingDroppedFrames += count
        }
    }

    private func ingestDecodedFrame(_ frame: LiveStageDecodedFrame) {
        let now = Date().timeIntervalSinceReferenceDate
        let isMinimized = (presentation == .pip || presentation == .pipTuckedRight)
        if isMinimized && (now - lastFrameDecodedAt) < 0.45 {
            return
        }
        lastFrameDecodedAt = now
        if frame.v264Seq > 0 {
            lastDecodedV264Seq = frame.v264Seq
        }
        latestFrameImage = frame.image
        if presentation == .fullscreen, let sink = directFrameSink {
            // Zero-SwiftUI-diff hot path: push decoded frame straight to UIImageView.
            sink(frame.image)
            if frameImage == nil {
                frameImage = frame.image
            }
        } else {
            frameImage = frame.image
        }
        if !errorMessage.isEmpty {
            errorMessage = ""
        }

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

    private func attemptLANUpgrade(sessionId: String, api: VeecoAPIClient) {
        guard let conn = connection, isOnCloudRelay else { return }
        let now = Date().timeIntervalSinceReferenceDate
        guard (now - lastLanUpgradeAttemptAt) >= 4.0 else { return }
        lastLanUpgradeAttemptAt = now
        Task { @MainActor [weak self] in
            let upgraded = await conn.upgradeToLANIfReachable()
            guard let self, upgraded, self.isActive, self.session?.sessionId == sessionId else { return }
            self.startStreamLoop(sessionId: sessionId, api: api)
            if self.quality == "auto" && self.effectiveQuality != "auto" {
                self.effectiveQuality = "auto"
                _ = try? await api.switchLiveStage(
                    sessionId: sessionId,
                    mode: self.mode,
                    quality: "auto",
                    fps: self.targetFps,
                    windowId: self.mode == "window" ? self.selectedWindowId : "",
                    windowTitle: self.mode == "window" ? self.selectedWindowTitle : ""
                )
            }
        }
    }

    private func startTelemetryLoop(sessionId: String, api: VeecoAPIClient) {
        telemetryTask?.cancel()
        telemetryTickCount = 0
        telemetryTask = Task { @MainActor [weak self] in
            while !Task.isCancelled {
                guard let self, self.isActive else { break }
                self.telemetryTickCount += 1
                if let curBase = self.connection?.activeURL?.absoluteString,
                   !curBase.isEmpty,
                   !self.streamOpenedBaseURL.isEmpty,
                   curBase != self.streamOpenedBaseURL {
                    self.startStreamLoop(sessionId: sessionId, api: api)
                    if !self.isOnCloudRelay && self.quality == "auto" && self.effectiveQuality != "auto" {
                        self.effectiveQuality = "auto"
                        _ = try? await api.switchLiveStage(
                            sessionId: sessionId,
                            mode: self.mode,
                            quality: "auto",
                            fps: self.targetFps,
                            windowId: self.mode == "window" ? self.selectedWindowId : "",
                            windowTitle: self.mode == "window" ? self.selectedWindowTitle : ""
                        )
                    }
                }
                let sendDropped = self.pendingDroppedFrames
                self.pendingDroppedFrames = 0
                do {
                    let res = try await api.pingLiveStage(
                        sessionId: sessionId,
                        lastRttMs: self.rttMs,
                        dropped: sendDropped,
                        clientV264Seq: Int(self.lastDecodedV264Seq)
                    )
                    self.consecutivePingFailures = 0
                    if self.lastFrameDecodedAt > 0 && (Date().timeIntervalSinceReferenceDate - self.lastFrameDecodedAt) > 1.8 {
                        self.fps = 0
                    }
                    let nowTs = Date().timeIntervalSinceReferenceDate
                    if res.lagFrames >= 24 && (nowTs - self.lastLagFlushAt) >= 4.0 {
                        self.lastLagFlushAt = nowTs
                        self.startStreamLoop(sessionId: sessionId, api: api)
                    }
                    let wasPilotActive = self.pilotActive
                    var sourceChanged = false
                    self.rttMs = res.rttMs
                    self.pilotActive = res.pilotActive
                    self.pilotStatus = res.pilotStatus
                    self.pilotRunToken = res.pilotRunToken
                    self.pilotSpeakText = res.speakText
                    self.rateState = res.rateState
                    self.rateBitrateKbps = res.rateBitrateKbps
                    self.rateFps = res.rateFps
                    self.remoteControlPaused = !res.allowControl
                    self.secureInputActive = res.secureInput
                    if !res.mode.isEmpty && res.mode != self.mode {
                        self.mode = res.mode
                        sourceChanged = true
                    }
                    if self.mode == "window" && !res.windowId.isEmpty && res.windowId != self.selectedWindowId {
                        self.selectedWindowId = res.windowId
                        if !res.windowTitle.isEmpty {
                            self.selectedWindowTitle = res.windowTitle
                        }
                        sourceChanged = true
                    }
                    if sourceChanged || (wasPilotActive && !res.pilotActive) {
                        await self.refreshPreflight(api: api)
                    }
                    if !res.pilotSummary.isEmpty {
                        self.pilotSummary = res.pilotSummary
                    }
                    if !res.pilotEngineLabel.isEmpty {
                        self.pilotEngineLabel = res.pilotEngineLabel
                    }
                    if res.pilotStatus == "confirm_required",
                       !res.pilotConfirmId.isEmpty,
                       res.pilotConfirmId != self.lastHandledConfirmId {
                        self.lastHandledConfirmId = res.pilotConfirmId
                        let instr = res.pilotInstruction.isEmpty ? res.pilotSummary : res.pilotInstruction
                        self.pendingConfirmPrompt = (
                            id: res.pilotConfirmId,
                            instruction: instr,
                            summary: res.pilotSummary
                        )
                    }
                    if self.quality == "auto" && self.activeCodec != "h264" {
                        if res.rttMs > 240 {
                            self.highRttStreak += 1
                            self.lowRttStreak = 0
                            if self.highRttStreak >= 3 && self.effectiveQuality != "smooth" {
                                self.effectiveQuality = "smooth"
                                _ = try? await api.switchLiveStage(
                                    sessionId: sessionId,
                                    mode: self.mode,
                                    quality: "smooth",
                                    fps: self.targetFps,
                                    codec: self.activeCodec,
                                    windowId: self.mode == "window" ? self.selectedWindowId : "",
                                    windowTitle: self.mode == "window" ? self.selectedWindowTitle : ""
                                )
                            }
                        } else if res.rttMs < 90 && !self.isOnCloudRelay {
                            self.lowRttStreak += 1
                            self.highRttStreak = 0
                            if self.lowRttStreak >= 5 && self.effectiveQuality != "auto" {
                                self.effectiveQuality = "auto"
                                _ = try? await api.switchLiveStage(
                                    sessionId: sessionId,
                                    mode: self.mode,
                                    quality: "auto",
                                    fps: self.targetFps,
                                    codec: self.activeCodec,
                                    windowId: self.mode == "window" ? self.selectedWindowId : "",
                                    windowTitle: self.mode == "window" ? self.selectedWindowTitle : ""
                                )
                            }
                        } else {
                            self.highRttStreak = 0
                            self.lowRttStreak = 0
                        }
                    }
                } catch is CancellationError {
                    break
                } catch VeecoAPIError.serverError(let status, _) where status == 410 || status == 404 {
                    self.statusText = "会话已过期，正在重连…"
                    await self.startOrRestartSession(api: api)
                    return
                } catch {
                    self.consecutivePingFailures += 1
                    if self.consecutivePingFailures >= 3 {
                        self.consecutivePingFailures = 0
                        await self.connection?.verifyOrReconnectOnForeground()
                        if self.isActive && self.session?.sessionId == sessionId {
                            self.startStreamLoop(sessionId: sessionId, api: api)
                        }
                    }
                }
                if self.telemetryTickCount % 4 == 0 {
                    await self.refreshPreflight(api: api)
                    if self.isOnCloudRelay {
                        self.attemptLANUpgrade(sessionId: sessionId, api: api)
                    }
                }
                let sleepNs: UInt64 = self.pilotActive ? 500_000_000 : 1_500_000_000
                try? await Task.sleep(nanoseconds: sleepNs)
            }
        }
    }

    // MARK: - Coalesced Input Forwarding (Zero Pool Starvation)

    private func handleInputResponse(_ res: [String: Any]) {
        if (res["error"] as? String) == "remote_control_paused" {
            remoteControlPaused = true
            localYieldMessage = ""
            return
        }
        if remoteControlPaused, (res["ok"] as? Bool) == true {
            remoteControlPaused = false
        }
        if (res["yielded"] as? Bool) == true {
            localYieldMessage = "电脑本地操作中，已礼让暂停"
            localYieldClearTask?.cancel()
            localYieldClearTask = Task { @MainActor [weak self] in
                try? await Task.sleep(nanoseconds: 3_200_000_000)
                guard !Task.isCancelled else { return }
                self?.localYieldMessage = ""
            }
        }
    }

    func retryForceTakeover() {
        localYieldClearTask?.cancel()
        localYieldClearTask = nil
        localYieldMessage = ""
        guard let sid = session?.sessionId, let api = lastAPI else { return }
        Task { @MainActor [weak self] in
            if let res = try? await api.sendLiveStageInput(
                sessionId: sid,
                payload: ["kind": "move", "x": Double(self?.cursorX ?? 0.5), "y": Double(self?.cursorY ?? 0.5), "force_takeover": true]
            ) {
                self?.handleInputResponse(res)
            }
        }
    }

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
        let isDragging = isDragLocked || isDirectDraggingNow
        pendingMovePoint = (cx, cy, isDragging ? "mouse_drag" : "move")
        guard !moveLoopRunning else { return }
        moveLoopRunning = true
        Task { @MainActor [weak self] in
            defer { self?.moveLoopRunning = false }
            while let self, let next = self.pendingMovePoint {
                self.pendingMovePoint = nil
                guard let sid = self.session?.sessionId, let api = self.lastAPI else { break }
                if let res = try? await api.sendLiveStageInput(
                    sessionId: sid,
                    payload: ["kind": next.2, "x": Double(next.0), "y": Double(next.1)]
                ) {
                    self.handleInputResponse(res)
                }
                let delayNs: UInt64 = (self.isDragLocked || self.isDirectDraggingNow) ? 28_000_000 : 55_000_000
                try? await Task.sleep(nanoseconds: delayNs)
            }
        }
    }

    func beginDirectDrag(atX nx: CGFloat, y ny: CGFloat) {
        let cx = max(0, min(1, nx))
        let cy = max(0, min(1, ny))
        cursorX = cx
        cursorY = cy
        isDirectDraggingNow = true
        pendingMovePoint = nil
        Haptics.medium()
        guard let sid = session?.sessionId, let api = lastAPI else { return }
        directDragStartTask = Task { @MainActor [weak self] in
            do {
                try await api.sendLiveStageInput(sessionId: sid, payload: ["kind": "mouse_down", "x": Double(cx), "y": Double(cy)])
                self?.inputErrorMessage = ""
            } catch {
                self?.inputErrorMessage = error.localizedDescription
            }
        }
    }

    func updateDirectDrag(toX nx: CGFloat, y ny: CGFloat) {
        let cx = max(0, min(1, nx))
        let cy = max(0, min(1, ny))
        cursorX = cx
        cursorY = cy
        pendingMovePoint = (cx, cy, "mouse_drag")
        guard !moveLoopRunning else { return }
        moveLoopRunning = true
        Task { @MainActor [weak self] in
            defer { self?.moveLoopRunning = false }
            if let startTask = self?.directDragStartTask {
                await startTask.value
            }
            while let self, let next = self.pendingMovePoint {
                self.pendingMovePoint = nil
                guard let sid = self.session?.sessionId, let api = self.lastAPI else { break }
                if let res = try? await api.sendLiveStageInput(
                    sessionId: sid,
                    payload: ["kind": next.2, "x": Double(next.0), "y": Double(next.1)]
                ) {
                    self.handleInputResponse(res)
                }
                try? await Task.sleep(nanoseconds: 28_000_000)
            }
        }
    }

    func endDirectDrag(atX nx: CGFloat, y ny: CGFloat) {
        let cx = max(0, min(1, nx))
        let cy = max(0, min(1, ny))
        cursorX = cx
        cursorY = cy
        isDirectDraggingNow = false
        pendingMovePoint = nil
        let startTask = directDragStartTask
        directDragStartTask = nil
        guard let sid = session?.sessionId, let api = lastAPI else { return }
        Task { @MainActor [weak self] in
            if let startTask { await startTask.value }
            try? await api.sendLiveStageInput(sessionId: sid, payload: ["kind": "mouse_up", "x": Double(cx), "y": Double(cy)])
            self?.inputErrorMessage = ""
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
                let res = try await api.sendLiveStageInput(sessionId: sid, payload: ["kind": kind, "x": Double(cx), "y": Double(cy)])
                guard let self else { return }
                self.inputErrorMessage = ""
                self.handleInputResponse(res)
                if (kind == "click" || kind == "double_click"),
                   let focused = res["focused_input"] as? Bool {
                    if focused && self.autoPopupKeyboardOnInput {
                        self.liveInputIsSecure = (res["secure_field"] as? Bool) ?? false
                        self.isLiveKeyboardFocused = true
                    } else if !focused && self.isLiveKeyboardFocused {
                        self.isLiveKeyboardFocused = false
                    }
                }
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
                let res = try await api.sendLiveStageInput(sessionId: sid, payload: ["kind": kind, "x": Double(cx), "y": Double(cy)])
                self?.inputErrorMessage = ""
                self?.handleInputResponse(res)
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
        Task { @MainActor [weak self] in
            if let res = try? await api.sendLiveStageInput(
                sessionId: sid,
                payload: ["kind": "scroll", "dx": sendX, "dy": sendY, "x": Double(pt.0), "y": Double(pt.1)]
            ) {
                self?.handleInputResponse(res)
            }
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
                let res = try await api.sendLiveStageInput(sessionId: sid, payload: payload)
                self?.inputErrorMessage = ""
                self?.handleInputResponse(res)
            } catch {
                self?.inputErrorMessage = error.localizedDescription
            }
        }
    }

    func enqueueLiveText(_ text: String, secret: Bool = false) {
        guard !text.isEmpty else { return }
        // Split newlines so Enter submits naturally on Mac inputs/chats.
        let parts = text.components(separatedBy: "\n")
        for (idx, chunk) in parts.enumerated() {
            if !chunk.isEmpty {
                liveKeyQueue.append((kind: "text", text: chunk, key: "", secret: secret))
            }
            if idx < parts.count - 1 {
                liveKeyQueue.append((kind: "key", text: "", key: "enter", secret: false))
            }
        }
        drainLiveKeyQueue()
    }

    func enqueueLiveKey(_ key: String) {
        guard !key.isEmpty else { return }
        liveKeyQueue.append((kind: "key", text: "", key: key, secret: false))
        drainLiveKeyQueue()
    }

    private func drainLiveKeyQueue() {
        guard !liveKeyLoopRunning else { return }
        liveKeyLoopRunning = true
        Task { @MainActor [weak self] in
            defer { self?.liveKeyLoopRunning = false }
            while let self, !self.liveKeyQueue.isEmpty {
                let item = self.liveKeyQueue.removeFirst()
                guard let sid = self.session?.sessionId, let api = self.lastAPI else {
                    self.liveKeyQueue.removeAll()
                    break
                }
                if item.kind == "key" {
                    try? await api.sendLiveStageInput(sessionId: sid, payload: ["kind": "key", "key": item.key])
                } else {
                    let k = item.secret ? "secret_type" : "type_atomic"
                    try? await api.sendLiveStageInput(sessionId: sid, payload: ["kind": k, "text": item.text])
                }
            }
        }
    }

    func sendText(_ text: String, secret: Bool = false) {
        guard !text.isEmpty, let sid = session?.sessionId, let api = lastAPI else { return }
        Haptics.light()
        let kind = secret ? "secret_type" : "type_atomic"
        Task { @MainActor [weak self] in
            do {
                let res = try await api.sendLiveStageInput(sessionId: sid, payload: ["kind": kind, "text": text])
                self?.inputErrorMessage = ""
                self?.handleInputResponse(res)
            } catch {
                self?.inputErrorMessage = error.localizedDescription
            }
        }
    }

    func sendPilot(instruction: String, confirmed: Bool = false, bargeIn: Bool = false) async -> (confirmRequired: Bool, message: String) {
        let cmd = instruction.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cmd.isEmpty, let sid = session?.sessionId, let api = lastAPI else {
            return (false, "当前会话未就绪")
        }
        do {
            let res = try await api.sendLiveStagePilot(
                sessionId: sid,
                instruction: cmd,
                confirmed: confirmed,
                engine: selectedPilotEngine,
                bargeIn: bargeIn
            )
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
    let isDirectDragMode: Bool
    let cursorX: CGFloat
    let cursorY: CGFloat
    let isZoomedIn: Bool
    let zoomCommandToken: Int
    let ripple: (id: UUID, x: CGFloat, y: CGFloat)?
    let onMoveCursor: (CGFloat, CGFloat) -> Void
    let onClick: (String, CGFloat, CGFloat) -> Void
    let onScrollAt: (Double, Double, CGFloat?, CGFloat?) -> Void
    let onDirectDragBegin: (CGFloat, CGFloat) -> Void
    let onDirectDragMove: (CGFloat, CGFloat) -> Void
    let onDirectDragEnd: (CGFloat, CGFloat) -> Void
    let onZoomScaleChanged: (CGFloat) -> Void
    var onAnyTouch: (() -> Void)? = nil
    var onHostReady: ((LiveStageScrollHost) -> Void)? = nil
    var onHostDismantle: (() -> Void)? = nil

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeUIView(context: Context) -> LiveStageScrollHost {
        let host = LiveStageScrollHost()
        host.scrollView.delegate = context.coordinator
        host.onAnyTouch = { [weak coord = context.coordinator] in
            coord?.parent.onAnyTouch?()
        }
        host.configureGestures(target: context.coordinator)
        onHostReady?(host)
        return host
    }

    static func dismantleUIView(_ uiView: LiveStageScrollHost, coordinator: Coordinator) {
        coordinator.parent.onHostDismantle?()
    }

    func updateUIView(_ uiView: LiveStageScrollHost, context: Context) {
        context.coordinator.parent = self
        if uiView.imageView.image == nil {
            uiView.updateImage(image)
        }
        uiView.setTouchMode(touchMode, directDragMode: isDirectDragMode)
        uiView.applyZoomCommandIfNeeded(token: zoomCommandToken, zoomedIn: isZoomedIn, nx: cursorX, ny: cursorY)
        uiView.updateCursor(visible: touchMode == .trackpad, nx: cursorX, ny: cursorY)
        uiView.updateRipple(ripple)
    }

    final class LiveStageScrollHost: UIView {
        let scrollView = UIScrollView()
        let imageView = UIImageView()
        let cursorView = UIView()
        let rippleView = UIView()
        var onAnyTouch: (() -> Void)?

        private var lastRippleID: UUID?
        private var lastZoomToken: Int = 0
        private var lastBoundsSize: CGSize = .zero
        private var lastImageSize: CGSize = .zero
        private var currentTouchMode: LiveStageTouchMode = .direct
        private var currentDirectDragMode: Bool = false

        var directTap: UITapGestureRecognizer!
        var directTwoFingerTap: UITapGestureRecognizer!
        var directHoldDrag: UILongPressGestureRecognizer!
        var directExplicitDragPan: UIPanGestureRecognizer!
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

            // Subtle iPadOS-style pointer ring so it never doubles up with SCStream's native macOS cursor arrow.
            cursorView.frame = CGRect(x: 0, y: 0, width: 16, height: 16)
            cursorView.layer.cornerRadius = 8
            cursorView.backgroundColor = UIColor.white.withAlphaComponent(0.28)
            cursorView.layer.borderColor = UIColor.white.withAlphaComponent(0.88).cgColor
            cursorView.layer.borderWidth = 1.6
            cursorView.layer.shadowColor = UIColor.black.cgColor
            cursorView.layer.shadowOpacity = 0.72
            cursorView.layer.shadowRadius = 2.5
            cursorView.layer.shadowOffset = CGSize(width: 0, height: 1)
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
            // Instant 0ms single tap — double-tap detected via timestamp/distance inside handler.
            directTap = UITapGestureRecognizer(target: target, action: #selector(Coordinator.handleDirectTap(_:)))
            directTap.numberOfTapsRequired = 1
            imageView.addGestureRecognizer(directTap)

            // iPadOS-style 2-finger tap = right click (frees 1-finger hold for live slider dragging!).
            directTwoFingerTap = UITapGestureRecognizer(target: target, action: #selector(Coordinator.handleDirectTwoFingerTap(_:)))
            directTwoFingerTap.numberOfTapsRequired = 1
            directTwoFingerTap.numberOfTouchesRequired = 2
            imageView.addGestureRecognizer(directTwoFingerTap)

            // Press-hold 0.28s = instant 1:1 live mouse_down -> mouse_drag -> mouse_up (sliders, selection, window move).
            directHoldDrag = UILongPressGestureRecognizer(target: target, action: #selector(Coordinator.handleDirectHoldDrag(_:)))
            directHoldDrag.minimumPressDuration = 0.28
            directHoldDrag.allowableMovement = 10
            directHoldDrag.delegate = target
            imageView.addGestureRecognizer(directHoldDrag)

            // Explicit 0ms Drag mode (for time-sensitive anti-bot slider unlock toggles).
            directExplicitDragPan = UIPanGestureRecognizer(target: target, action: #selector(Coordinator.handleDirectExplicitDragPan(_:)))
            directExplicitDragPan.minimumNumberOfTouches = 1
            directExplicitDragPan.maximumNumberOfTouches = 1
            directExplicitDragPan.delegate = target
            imageView.addGestureRecognizer(directExplicitDragPan)

            // In Direct mode at 1x zoom (non-drag mode), 1-finger swipe scrolls 2D (vertical + horizontal).
            directScrollPan = UIPanGestureRecognizer(target: target, action: #selector(Coordinator.handleDirectScrollPan(_:)))
            directScrollPan.minimumNumberOfTouches = 1
            directScrollPan.maximumNumberOfTouches = 1
            directScrollPan.delegate = target
            imageView.addGestureRecognizer(directScrollPan)

            // In Direct mode while zoomed in, 2-finger drag scrolls Mac content in 2D.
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

        func setTouchMode(_ mode: LiveStageTouchMode, directDragMode: Bool = false) {
            currentTouchMode = mode
            currentDirectDragMode = directDragMode
            let isTrackpad = (mode == .trackpad)
            directTap.isEnabled = !isTrackpad && !directDragMode
            directTwoFingerTap.isEnabled = !isTrackpad
            directHoldDrag.isEnabled = !isTrackpad && !directDragMode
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
                if currentDirectDragMode {
                    directExplicitDragPan.isEnabled = true
                    scrollView.panGestureRecognizer.isEnabled = false
                    directScrollPan.isEnabled = false
                } else {
                    directExplicitDragPan.isEnabled = false
                    scrollView.panGestureRecognizer.isEnabled = zoomed
                    directScrollPan.isEnabled = !zoomed
                }
            } else {
                directExplicitDragPan.isEnabled = false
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
            cursorView.center = CGPoint(x: px, y: py)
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

        func gestureRecognizerShouldBegin(_ gestureRecognizer: UIGestureRecognizer) -> Bool {
            if let imgView = gestureRecognizer.view,
               let host = imgView.superview?.superview as? LiveStageScrollHost,
               gestureRecognizer === host.directScrollPan {
                if host.directHoldDrag.state == .began || host.directHoldDrag.state == .changed {
                    return false
                }
            }
            return true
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

        @objc func handleDirectTwoFingerTap(_ gr: UITapGestureRecognizer) {
            guard let (nx, ny) = normalizedPoint(from: gr) else { return }
            Haptics.medium()
            parent.onClick("right_click", nx, ny)
        }

        @objc func handleDirectHoldDrag(_ gr: UILongPressGestureRecognizer) {
            guard let (nx, ny) = normalizedPoint(from: gr) else { return }
            switch gr.state {
            case .began:
                (gr.view?.superview?.superview as? LiveStageScrollHost)?.updateRipple((id: UUID(), x: nx, y: ny))
                parent.onDirectDragBegin(nx, ny)
            case .changed:
                parent.onDirectDragMove(nx, ny)
            case .ended, .cancelled, .failed:
                parent.onDirectDragEnd(nx, ny)
            default:
                break
            }
        }

        @objc func handleDirectExplicitDragPan(_ gr: UIPanGestureRecognizer) {
            guard let (nx, ny) = normalizedPoint(from: gr) else { return }
            switch gr.state {
            case .began:
                parent.onDirectDragBegin(nx, ny)
            case .changed:
                parent.onDirectDragMove(nx, ny)
            case .ended, .cancelled, .failed:
                parent.onDirectDragEnd(nx, ny)
            default:
                break
            }
        }

        private func handleDirectScrollCommon(_ gr: UIPanGestureRecognizer, checkPinchTouches: Bool) {
            guard let imgView = gr.view else { return }
            if let host = imgView.superview?.superview as? LiveStageScrollHost {
                if host.scrollView.isZooming || (checkPinchTouches && (host.scrollView.pinchGestureRecognizer?.numberOfTouches ?? 0) >= 2) {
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

        @objc func handleDirectScrollPan(_ gr: UIPanGestureRecognizer) {
            handleDirectScrollCommon(gr, checkPinchTouches: true)
        }

        @objc func handleDirectTwoFingerScroll(_ gr: UIPanGestureRecognizer) {
            handleDirectScrollCommon(gr, checkPinchTouches: false)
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

// MARK: - Dedicated Right-Edge 2D Scroll Pad (Vertical + Horizontal)

struct LiveStageScrollStrip: UIViewRepresentable {
    let onScrollDelta: (Double, Double) -> Void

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
        private var lastPt: CGPoint = .zero
        init(_ parent: LiveStageScrollStrip) { self.parent = parent }

        @objc func handlePan(_ gr: UIPanGestureRecognizer) {
            let pt = gr.location(in: gr.view)
            if gr.state == .began { lastPt = pt; return }
            if gr.state == .changed {
                let dx = Double(pt.x - lastPt.x) * 3.0
                let dy = Double(pt.y - lastPt.y) * 3.0
                lastPt = pt
                parent.onScrollDelta(dx, dy)
            }
        }
    }
}

// MARK: - Direct Live System Keyboard Proxy (Streams Keystrokes + IME Pinyin to Mac)

final class DirectProxyTextView: UITextView {
    var onDeleteBackwardAtSentinel: (() -> Void)?

    override func deleteBackward() {
        let cur = text ?? ""
        if cur.count <= 2 {
            onDeleteBackwardAtSentinel?()
        }
        super.deleteBackward()
    }
}

struct LiveDirectKeyInputProxy: UIViewRepresentable {
    @Binding var isFocused: Bool
    let isSecure: Bool
    let onCommitText: (String, Bool) -> Void
    let onKey: (String) -> Void

    private static let sentinel = "\u{200B}\u{200B}"

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeUIView(context: Context) -> DirectProxyTextView {
        let tv = DirectProxyTextView()
        tv.delegate = context.coordinator
        tv.autocorrectionType = .no
        tv.autocapitalizationType = .none
        tv.smartQuotesType = .no
        tv.smartDashesType = .no
        tv.smartInsertDeleteType = .no
        tv.spellCheckingType = .no
        tv.backgroundColor = .clear
        tv.textColor = .clear
        tv.tintColor = .clear
        tv.text = Self.sentinel
        tv.onDeleteBackwardAtSentinel = { [weak coord = context.coordinator] in
            coord?.handleEmptyBackspace()
        }
        return tv
    }

    func updateUIView(_ uiView: DirectProxyTextView, context: Context) {
        context.coordinator.parent = self
        if uiView.isSecureTextEntry != isSecure {
            uiView.isSecureTextEntry = isSecure
        }
        if isFocused && !uiView.isFirstResponder {
            DispatchQueue.main.async {
                if uiView.window != nil && self.isFocused && !uiView.isFirstResponder {
                    uiView.text = Self.sentinel
                    uiView.becomeFirstResponder()
                }
            }
        } else if !isFocused && uiView.isFirstResponder {
            DispatchQueue.main.async {
                if !self.isFocused && uiView.isFirstResponder {
                    uiView.resignFirstResponder()
                }
            }
        }
    }

    @MainActor
    final class Coordinator: NSObject, UITextViewDelegate {
        var parent: LiveDirectKeyInputProxy
        private var suppressChange = false
        private var lastBackspaceAt: TimeInterval = 0

        init(_ parent: LiveDirectKeyInputProxy) {
            self.parent = parent
        }

        func handleEmptyBackspace() {
            lastBackspaceAt = Date().timeIntervalSinceReferenceDate
            parent.onKey("backspace")
        }

        func textViewDidChange(_ textView: UITextView) {
            guard !suppressChange else { return }
            // Wait for Chinese Pinyin / Japanese IME composition to commit before sending to Mac.
            if textView.markedTextRange != nil { return }
            let cur = textView.text ?? ""
            let sentinel = LiveDirectKeyInputProxy.sentinel
            if cur == sentinel { return }

            let cleaned = cur.replacingOccurrences(of: "\u{200B}", with: "")
            if !cleaned.isEmpty {
                parent.onCommitText(cleaned, parent.isSecure)
            } else if cur.count < sentinel.count {
                let now = Date().timeIntervalSinceReferenceDate
                if (now - lastBackspaceAt) > 0.04 {
                    parent.onKey("backspace")
                }
            }
            suppressChange = true
            textView.text = sentinel
            suppressChange = false
        }

        func textViewDidEndEditing(_ textView: UITextView) {
            if parent.isFocused {
                DispatchQueue.main.async {
                    self.parent.isFocused = false
                }
            }
        }
    }
}

// MARK: - Isolated 15Hz Voice Waveform (Prevents Root Viewport Redraws)

private struct LiveVoiceWaveformBars: View {
    let voice: VoiceInputController
    let color: Color

    var body: some View {
        let level = voice.audioLevel
        HStack(spacing: 2.5) {
            ForEach(0..<4, id: \.self) { idx in
                let factor: CGFloat = idx == 0 ? 0.55 : (idx == 1 ? 1.0 : (idx == 2 ? 0.8 : 0.45))
                Capsule()
                    .fill(color)
                    .frame(width: 3, height: max(5, min(18, 6 + level * 14 * factor)))
                    .animation(.easeOut(duration: 0.08), value: level)
            }
        }
        .frame(height: 18)
    }
}

// MARK: - Root Resident Overlay (Fullscreen Portrait / Landscape + Magnetic Draggable PiP)

struct LiveStageOverlayView: View {
    @Environment(WorkbenchStore.self) private var store
    @AppStorage("veeco.livestage.mode.v2") private var touchModeRaw: String = LiveStageTouchMode.direct.rawValue

    @State private var showKeyboardDrawer = false
    @State private var showPilotBar = false
    @State private var macInputText = ""
    @State private var secretMode = false
    @State private var pilotText = ""
    @State private var handsFreePilot = false
    @State private var voiceSpeaker = LiveVoiceSpeaker()
    @State private var lastSpokenKey = ""
    @State private var pendingConfirmInstruction: String?
    @State private var pendingConfirmSummary: String = ""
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
                let sceneH = UIApplication.shared.connectedScenes
                    .compactMap({ $0 as? UIWindowScene })
                    .flatMap(\.windows)
                    .first(where: \.isKeyWindow)?.bounds.height ?? geo.size.height
                let h = max(0, sceneH - endFrame.origin.y)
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
        .onChange(of: ls.pendingConfirmPrompt?.id) { _, newId in
            guard newId != nil, let prompt = ls.pendingConfirmPrompt else { return }
            pendingConfirmInstruction = prompt.instruction
            pendingConfirmSummary = prompt.summary
            ls.pendingConfirmPrompt = nil
        }
        .onChange(of: ls.pilotActive) { _, isActive in
            if handsFreePilot && store.voice.isRecording && store.voice.activeTargetID == "ls-pilot" {
                store.voice.updateTiming(
                    silenceSendDelay: isActive ? 0.50 : 0.72,
                    minEffectiveChars: 1
                )
            } else {
                syncHandsFreeListening()
            }
        }
        .onChange(of: "\(ls.pilotRunToken):\(ls.pilotStatus)") { _, _ in
            guard handsFreePilot, !voiceSpeaker.isMuted else { return }
            let st = ls.pilotStatus
            guard st == "done" || st == "error" || st == "cancelled" || st == "confirm_required" else { return }
            let key = "\(ls.pilotRunToken):\(st)"
            guard key != lastSpokenKey else { return }
            let rawText = ls.pilotSpeakText.isEmpty ? ls.pilotSummary : ls.pilotSpeakText
            guard !rawText.isEmpty else { return }
            lastSpokenKey = key
            voiceSpeaker.speak(st == "confirm_required" ? "高危操作，请说确认或取消。\(rawText)" : rawText)
        }
        .onChange(of: showPilotBar) { _, isShown in
            if !isShown {
                handsFreePilot = false
                voiceSpeaker.stop()
            }
            syncHandsFreeListening()
        }
        .onChange(of: ls.presentation) { _, next in
            if next != .fullscreen {
                handsFreePilot = false
                voiceSpeaker.stop()
            }
            syncHandsFreeListening()
        }
        .onChange(of: ls.isLiveKeyboardFocused) { _, _ in syncHandsFreeListening() }
        .onChange(of: showKeyboardDrawer) { _, _ in syncHandsFreeListening() }
        .alert("确认高危操作", isPresented: Binding(
            get: { pendingConfirmInstruction != nil },
            set: { if !$0 { pendingConfirmInstruction = nil; pendingConfirmSummary = "" } }
        )) {
            Button("取消", role: .cancel) {
                pendingConfirmInstruction = nil
                pendingConfirmSummary = ""
                ls.stopPilot()
            }
            Button("确认执行", role: .destructive) {
                if let instr = pendingConfirmInstruction {
                    pendingConfirmInstruction = nil
                    pendingConfirmSummary = ""
                    Task {
                        let res = await ls.sendPilot(instruction: instr, confirmed: true)
                        store.showToast(res.message)
                    }
                }
            }
        } message: {
            Text(pendingConfirmSummary.isEmpty ? (pendingConfirmInstruction ?? "") : "\(pendingConfirmSummary)\n\n指令：\(pendingConfirmInstruction ?? "")")
        }
    }

    // MARK: - Fullscreen Stage

    @ViewBuilder
    private func fullscreenStage(geo: GeometryProxy) -> some View {
        let isPhone = UIDevice.current.userInterfaceIdiom == .phone
        let isWide = isPhone ? ls.isLandscape : (ls.isLandscape || geo.size.width > geo.size.height)
        ZStack {
            Color.black.ignoresSafeArea()

            // Hidden zero-size text proxy that captures real-time iOS keyboard & Pinyin IME input directly for Mac!
            LiveDirectKeyInputProxy(
                isFocused: Binding(
                    get: { ls.isLiveKeyboardFocused },
                    set: { ls.isLiveKeyboardFocused = $0 }
                ),
                isSecure: ls.liveInputIsSecure || secretMode,
                onCommitText: { txt, sec in
                    ls.enqueueLiveText(txt, secret: sec)
                },
                onKey: { key in
                    ls.enqueueLiveKey(key)
                }
            )
            .frame(width: 1, height: 1)
            .opacity(0.01)
            .allowsHitTesting(false)

            if isWide {
                ZStack(alignment: .top) {
                    viewportLayer
                        .ignoresSafeArea(edges: .bottom)

                    landscapeHudPill
                        .padding(.top, 10)
                        .opacity(hudDimmed ? 0.82 : 1.0)
                        .animation(.easeOut(duration: 0.22), value: hudDimmed)
                        .onAppear { bumpLandscapeHud() }
                }
                .overlay(alignment: .bottom) {
                    VStack(spacing: 8) {
                        if !ls.inputErrorMessage.isEmpty {
                            HStack(spacing: 6) {
                                Image(systemName: "exclamationmark.triangle.fill")
                                    .font(.caption2)
                                    .foregroundStyle(VeecoPalette.warn)
                                Text(ls.inputErrorMessage)
                                    .font(.caption2)
                                    .foregroundStyle(.white)
                                    .lineLimit(1)
                                Spacer()
                                Button("忽略") { ls.inputErrorMessage = "" }
                                    .font(.caption2.weight(.semibold))
                                    .foregroundStyle(.white.opacity(0.65))
                            }
                            .padding(.horizontal, 12)
                            .padding(.vertical, 6)
                            .background(Color(red: 0.10, green: 0.10, blue: 0.11).opacity(0.92), in: Capsule())
                        }
                        if ls.remoteControlPaused || !ls.localYieldMessage.isEmpty {
                            policyOrYieldBanner
                                .clipShape(Capsule())
                                .overlay(Capsule().strokeBorder(Color.white.opacity(0.16), lineWidth: 0.6))
                        }
                        if handsFreePilot {
                            liveVoiceHudStrip
                        } else if ls.pilotActive || !ls.pilotSummary.isEmpty {
                            pilotStatusStrip
                                .clipShape(Capsule())
                                .overlay(Capsule().strokeBorder(Color.white.opacity(0.16), lineWidth: 0.6))
                        }
                        if ls.isLiveKeyboardFocused && !showKeyboardDrawer { liveKeyAccessoryBar }
                        if showKeyboardDrawer { keyboardDrawer }
                        if showPilotBar { pilotInputBar }
                    }
                    .frame(maxWidth: 520)
                    .padding(.horizontal, 16)
                    .padding(.bottom, 12)
                }
            } else {
                VStack(spacing: 0) {
                    portraitTopBar

                    if !ls.availableWindows.isEmpty {
                        quickWindowStrip
                    }

                    // Screen display: full-height in Touch mode (or when iOS keyboard is open), 44% top in Mouse mode
                    ZStack(alignment: .bottomTrailing) {
                        if touchMode == .direct || keyboardHeight > 60 {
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

                        if touchMode == .direct && ls.isDirectDragMode {
                            HStack(spacing: 4) {
                                Image(systemName: "hand.draw.fill").font(.caption2)
                                Text("拖拽模式 · 直接按住滑块拖动")
                                    .font(.caption2.weight(.semibold))
                            }
                            .foregroundStyle(.white)
                            .padding(.horizontal, 10)
                            .frame(height: 26)
                            .background(VeecoPalette.info.opacity(0.92), in: Capsule())
                            .padding(.top, 8)
                            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
                            .allowsHitTesting(false)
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
                                    .background(Color(red: 0.10, green: 0.10, blue: 0.11).opacity(0.84), in: Circle())
                                    .overlay(Circle().strokeBorder(Color.white.opacity(0.22), lineWidth: 0.6))
                            }
                            .padding(10)
                            .accessibilityLabel("横屏全屏查看")
                        }
                    }

                    // Tactile Trackpad Zone (Mouse mode only, auto-hidden while iOS keyboard is open!)
                    if touchMode == .trackpad && keyboardHeight <= 60 {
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

                    if ls.remoteControlPaused || !ls.localYieldMessage.isEmpty {
                        policyOrYieldBanner
                    }

                    if handsFreePilot {
                        liveVoiceHudStrip
                    } else if ls.pilotActive || !ls.pilotSummary.isEmpty {
                        pilotStatusStrip
                    }

                    if !ls.taskId.isEmpty {
                        takeoverStrip
                    }

                    if ls.isLiveKeyboardFocused && !showKeyboardDrawer {
                        liveKeyAccessoryBar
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
        let topWindows = Array(ls.availableWindows.prefix(10))
        let ownerCounts = Dictionary(grouping: topWindows, by: { $0.owner.lowercased() }).mapValues(\.count)
        return ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 6) {
                quickSourceChip(title: "全屏", active: ls.mode == "desktop") {
                    Task { await ls.switchSource(mode: "desktop", api: store.api) }
                }
                ForEach(topWindows) { win in
                    let active = ls.mode == "window" && ls.selectedWindowId == win.id
                    let dup = (ownerCounts[win.owner.lowercased()] ?? 0) > 1
                    let label = dup ? disambiguatedChipTitle(win) : win.shortChipTitle
                    quickSourceChip(title: label, active: active) {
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

    private func disambiguatedChipTitle(_ win: LiveStageWindowItem) -> String {
        let sep = win.title.range(of: " · ")
        let suffix = sep.map { String(win.title[$0.upperBound...]) } ?? ""
        let trimmed = suffix.trimmingCharacters(in: .whitespacesAndNewlines)
        if !trimmed.isEmpty {
            let shortOwner = win.owner.count > 6 ? String(win.owner.prefix(6)) : win.owner
            let shortSub = trimmed.count > 6 ? String(trimmed.prefix(6)) + "…" : trimmed
            return "\(shortOwner)·\(shortSub)"
        }
        return "\(win.shortChipTitle)·\(win.id.suffix(2))"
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

                // Dedicated 2D Scroll Pad (▲ tap / smooth graphic thumb / ▼ tap — zero truncated Chinese text!)
                VStack(spacing: 0) {
                    Button {
                        Haptics.selection()
                        ls.sendScroll(dx: 0, dy: 160, immediate: true)
                    } label: {
                        Image(systemName: "chevron.up")
                            .font(.system(size: 12, weight: .bold))
                            .foregroundStyle(.white.opacity(0.84))
                            .frame(maxWidth: .infinity)
                            .frame(height: 32)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("向上滚动")

                    ZStack {
                        RoundedRectangle(cornerRadius: 3, style: .continuous)
                            .fill(Color.white.opacity(0.10))
                            .frame(width: 6)
                            .padding(.vertical, 8)
                            .allowsHitTesting(false)

                        RoundedRectangle(cornerRadius: 4, style: .continuous)
                            .fill(Color.white.opacity(0.36))
                            .frame(width: 10, height: 28)
                            .allowsHitTesting(false)

                        LiveStageScrollStrip { dx, dy in
                            ls.sendScroll(dx: dx, dy: dy)
                        }
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)

                    Button {
                        Haptics.selection()
                        ls.sendScroll(dx: 0, dy: -160, immediate: true)
                    } label: {
                        Image(systemName: "chevron.down")
                            .font(.system(size: 12, weight: .bold))
                            .foregroundStyle(.white.opacity(0.84))
                            .frame(maxWidth: .infinity)
                            .frame(height: 32)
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
                .frame(width: 48)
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
                        isDirectDragMode: ls.isDirectDragMode,
                        cursorX: ls.cursorX,
                        cursorY: ls.cursorY,
                        isZoomedIn: ls.isZoomedIn,
                        zoomCommandToken: ls.zoomCommandToken,
                        ripple: ls.lastTapRipple,
                        onMoveCursor: { nx, ny in ls.moveCursor(toX: nx, y: ny) },
                        onClick: { kind, nx, ny in ls.sendClick(kind: kind, x: nx, y: ny) },
                        onScrollAt: { dx, dy, ax, ay in ls.sendScroll(dx: dx, dy: dy, atX: ax, atY: ay) },
                        onDirectDragBegin: { nx, ny in ls.beginDirectDrag(atX: nx, y: ny) },
                        onDirectDragMove: { nx, ny in ls.updateDirectDrag(toX: nx, y: ny) },
                        onDirectDragEnd: { nx, ny in ls.endDirectDrag(atX: nx, y: ny) },
                        onZoomScaleChanged: { scale in ls.syncZoomScaleFromViewport(scale) },
                        onAnyTouch: { bumpLandscapeHud() },
                        onHostReady: { host in
                            let controller = ls
                            if let cur = controller.currentDisplayImage {
                                host.updateImage(cur)
                            }
                            controller.directFrameSink = { [weak host] img in
                                host?.updateImage(img)
                            }
                        },
                        onHostDismantle: {
                            ls.directFrameSink = nil
                        }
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
            Section("帧率 (FPS)") {
                ForEach([10, 20, 30], id: \.self) { val in
                    let label = val == 10 ? "10 FPS（默认省流）" : (val == 20 ? "20 FPS（流畅均衡）" : "30 FPS（高刷顺滑）")
                    Button {
                        Task { await ls.switchFps(val, api: store.api) }
                    } label: {
                        Label(label, systemImage: ls.targetFps == val ? "checkmark" : "gauge.with.dots.needle.67percent")
                    }
                }
            }
            Section("连接通道") {
                if let ch = ls.connection?.activeChannel {
                    Label(ch.displayLabel, systemImage: ch == .p2p ? "bolt.horizontal.fill" : (ch == .lan || ch == .bonjour ? "wifi" : "cloud"))
                }
                if let p2p = ls.connection?.p2p {
                    let p2pText: String = {
                        if p2p.isConnected && p2p.isDirect {
                            return p2p.rttMs > 0 ? "P2P 已直连（\(p2p.rttMs)ms）" : "P2P 已直连"
                        }
                        if p2p.path == "connecting" { return "P2P 正在打洞…" }
                        if p2p.path == "relay" {
                            return p2p.rttMs > 0 ? "P2P 未直通（中继 \(p2p.rttMs)ms · 可能对称 NAT）" : "P2P 未直通（当前走中继）"
                        }
                        if !p2p.lastError.isEmpty { return "P2P 异常：\(p2p.lastError.prefix(40))" }
                        return "P2P 待触发（仅 5G/外网启用）"
                    }()
                    Label(p2pText, systemImage: p2p.isDirect ? "checkmark.circle.fill" : "antenna.radiowaves.left.and.right")
                    if let ch = ls.connection?.activeChannel, ch == .relay || ch == .cloudflare {
                        Button {
                            Task {
                                store.showToast("正在尝试 P2P 直连打洞…")
                                await ls.connection?.triggerBackgroundP2PUpgradeIfOnRelay()
                                if ls.connection?.activeChannel == .p2p {
                                    store.showToast("已切换至 P2P 直连！")
                                    await ls.refreshPreflight(api: store.api)
                                } else {
                                    let detail = ls.connection?.p2p.path == "relay" ? "未打通直连（对称 NAT），继续走中继" : "暂未打通，继续走云中继"
                                    store.showToast(detail)
                                }
                            }
                        } label: {
                            Label("重试 P2P 直连", systemImage: "arrow.triangle.2.circlepath")
                        }
                    }
                }
            }
            Section("画质与输入") {
                Button { Task { await ls.switchQuality("auto", api: store.api) } } label: {
                    Label("自动画质", systemImage: ls.quality == "auto" ? "checkmark" : "sparkles")
                }
                Button { Task { await ls.switchQuality("hd", api: store.api) } } label: {
                    Label("原画高清", systemImage: ls.quality == "hd" ? "checkmark" : "4k.tv")
                }
                Button { Task { await ls.switchQuality("smooth", api: store.api) } } label: {
                    Label("弱网省流", systemImage: ls.quality == "smooth" ? "checkmark" : "speedometer")
                }
                Button { ls.toggleAutoPopupKeyboard() } label: {
                    Label(ls.autoPopupKeyboardOnInput ? "点输入框自动弹键盘" : "手动开关键盘", systemImage: ls.autoPopupKeyboardOnInput ? "checkmark.circle.fill" : "keyboard")
                }
                Button { Task { await ls.toggleKeepAwake(api: store.api) } } label: {
                    Label(ls.keepAwake ? "已开启防休眠" : "开启防休眠", systemImage: ls.keepAwake ? "checkmark.circle.fill" : "moon.zzz")
                }
            }
        } label: {
            HStack(spacing: 6) {
                Circle()
                    .fill(ls.rateState == "throttled" ? VeecoPalette.warn : ls.latencyToneColor)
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

    private var policyOrYieldBanner: some View {
        HStack(spacing: 8) {
            Image(systemName: ls.remoteControlPaused ? "eye.fill" : "hand.raised.fill")
                .font(.caption2)
                .foregroundStyle(VeecoPalette.warn)
            Text(ls.remoteControlPaused ? "电脑端已切换为仅观看模式" : ls.localYieldMessage)
                .font(.caption)
                .foregroundStyle(.white.opacity(0.92))
                .lineLimit(1)
            Spacer()
            if !ls.remoteControlPaused && !ls.localYieldMessage.isEmpty {
                Button("强制接管") {
                    Haptics.medium()
                    ls.retryForceTakeover()
                }
                .font(.caption.weight(.semibold))
                .foregroundStyle(VeecoPalette.info)
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 6)
        .background(Color(white: 0.14))
    }

    private var liveVoiceHudStrip: some View {
        let isConfirm = pendingConfirmInstruction != nil || ls.pilotStatus == "confirm_required"
        let barColor: Color = isConfirm ? VeecoPalette.warn : (ls.pilotActive ? VeecoPalette.info : VeecoPalette.ok)
        let statusLabel: String = {
            if isConfirm { return "高危确认 · 说「确认」或「取消」" }
            if ls.pilotActive { return "执行中 · 说话可打断" }
            if voiceSpeaker.isSpeaking { return "播报中 · 说话可打断" }
            return "实时语音 · 聆听中"
        }()
        let displayMain: String = {
            let trimmed = pilotText.trimmingCharacters(in: .whitespacesAndNewlines)
            if !trimmed.isEmpty { return trimmed }
            if !ls.pilotSummary.isEmpty { return ls.pilotSummary }
            return statusLabel
        }()
        return HStack(spacing: 10) {
            LiveVoiceWaveformBars(voice: store.voice, color: barColor)

            VStack(alignment: .leading, spacing: 1) {
                Text(displayMain)
                    .font(.caption.weight(.medium))
                    .foregroundStyle(.white.opacity(0.95))
                    .lineLimit(1)
                if !pilotText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                    Text(statusLabel)
                        .font(.caption2)
                        .foregroundStyle(.white.opacity(0.58))
                        .lineLimit(1)
                }
            }
            Spacer(minLength: 4)
            Button {
                Haptics.selection()
                voiceSpeaker.isMuted.toggle()
                if voiceSpeaker.isMuted { voiceSpeaker.stop() }
            } label: {
                Image(systemName: voiceSpeaker.isMuted ? "speaker.slash.fill" : "speaker.wave.2.fill")
                    .font(.system(size: 12.5, weight: .semibold))
                    .foregroundStyle(voiceSpeaker.isMuted ? .white.opacity(0.55) : VeecoPalette.ok)
                    .frame(width: 28, height: 28)
                    .background(Color.white.opacity(0.10), in: Circle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(voiceSpeaker.isMuted ? "开启语音播报" : "静音语音播报")

            if ls.pilotActive {
                Button("中止") { ls.stopPilot() }
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.red)
            }
            Button {
                Haptics.light()
                handsFreePilot = false
                voiceSpeaker.stop()
                syncHandsFreeListening()
            } label: {
                Image(systemName: "xmark")
                    .font(.system(size: 11, weight: .bold))
                    .foregroundStyle(.white.opacity(0.7))
                    .frame(width: 24, height: 24)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("关闭实时语音")
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 7)
        .background(Color(red: 0.09, green: 0.10, blue: 0.12).opacity(0.94), in: Capsule())
        .overlay(Capsule().strokeBorder(isConfirm ? VeecoPalette.warn.opacity(0.6) : Color.white.opacity(0.18), lineWidth: 0.8))
        .padding(.horizontal, 10)
    }

    private var pilotStatusStrip: some View {
        let fallbackText = handsFreePilot
            ? (ls.pilotActive ? "连麦中 · 说话可随时打断" : "连麦待命 · 直接说出指令")
            : "Pilot 执行中…"
        let statusText: String = {
            if handsFreePilot && ls.pilotActive {
                return ls.pilotSummary.isEmpty ? "连麦中 · 说话可随时打断" : "连麦中 · \(ls.pilotSummary)"
            }
            if !ls.pilotSummary.isEmpty { return ls.pilotSummary }
            return fallbackText
        }()
        return HStack(spacing: 8) {
            if ls.pilotActive {
                ProgressView().controlSize(.mini).tint(VeecoPalette.info)
            } else if handsFreePilot {
                Circle().fill(VeecoPalette.ok).frame(width: 7, height: 7)
            } else {
                Image(systemName: "sparkles").font(.caption2).foregroundStyle(VeecoPalette.info)
            }
            Text(statusText)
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

            if touchMode == .direct {
                Button {
                    Haptics.selection()
                    ls.isDirectDragMode.toggle()
                } label: {
                    HStack(spacing: 4) {
                        Image(systemName: ls.isDirectDragMode ? "lock.fill" : "hand.draw")
                            .font(.system(size: 13, weight: .semibold))
                        Text("拖拽")
                            .font(.caption.weight(.semibold))
                    }
                    .foregroundStyle(ls.isDirectDragMode ? .black : .white)
                    .padding(.horizontal, 10)
                    .frame(height: 36)
                    .background(ls.isDirectDragMode ? VeecoPalette.info : Color.white.opacity(0.14), in: Capsule())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("切换滑块拖拽模式")
            }

            Button {
                Haptics.light()
                showPilotBar = false
                if showKeyboardDrawer {
                    showKeyboardDrawer = false
                } else {
                    ls.isLiveKeyboardFocused.toggle()
                }
            } label: {
                let kbActive = ls.isLiveKeyboardFocused || showKeyboardDrawer
                HStack(spacing: 5) {
                    Image(systemName: ls.secureInputActive ? "lock.fill" : "keyboard")
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(ls.secureInputActive ? VeecoPalette.warn : (kbActive ? .black : .white))
                    Text("键盘")
                        .font(.subheadline.weight(.medium))
                        .foregroundStyle(kbActive ? .black : .white)
                }
                .padding(.horizontal, 11)
                .frame(height: 36)
                .background(kbActive ? Color.white : Color.white.opacity(0.14), in: Capsule())
            }
            .buttonStyle(.plain)

            Button {
                Haptics.light()
                withAnimation(.easeOut(duration: 0.18)) {
                    showPilotBar.toggle()
                    if showPilotBar {
                        showKeyboardDrawer = false
                        ls.isLiveKeyboardFocused = false
                    }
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
                .padding(.horizontal, 12)
                .frame(height: 36)
                .background(showPilotBar ? Color.white : Color.white.opacity(0.14), in: Capsule())
            }
            .buttonStyle(.plain)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(Color.black)
    }

    // MARK: - Live Keyboard Accessory Bar (Direct Streaming to Mac Focus)

    private var liveKeyAccessoryBar: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 6) {
                HStack(spacing: 4) {
                    Circle().fill(VeecoPalette.ok).frame(width: 6, height: 6)
                    Text(ls.liveInputIsSecure || secretMode ? "密码直输" : "直输中")
                        .font(.caption2.weight(.semibold))
                }
                .foregroundStyle(.white.opacity(0.9))
                .padding(.horizontal, 8)
                .frame(height: 28)
                .background(Color.white.opacity(0.10), in: Capsule())

                hotkeyChip("Esc") { ls.enqueueLiveKey("escape") }
                hotkeyChip("Tab") { ls.enqueueLiveKey("tab") }
                hotkeyChip("⌘A") { ls.sendKey("a", modifiers: ["cmd"]) }
                hotkeyChip("⌘C") { ls.sendKey("c", modifiers: ["cmd"]) }
                hotkeyChip("⌘V") { ls.sendKey("v", modifiers: ["cmd"]) }
                hotkeyChip("⏎") { ls.enqueueLiveKey("enter") }
                hotkeyChip("批量输入") {
                    ls.isLiveKeyboardFocused = false
                    showKeyboardDrawer = true
                }
                Button {
                    ls.isLiveKeyboardFocused = false
                } label: {
                    Image(systemName: "keyboard.chevron.compact.down")
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(.white)
                        .frame(width: 34, height: 28)
                        .background(Color.white.opacity(0.18), in: Capsule())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("收起键盘")
            }
            .padding(.horizontal, 10)
        }
        .frame(height: 38)
        .background(Color(red: 0.10, green: 0.10, blue: 0.11).opacity(0.96))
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
        HStack(spacing: 4) {
            Menu {
                Button {
                    ls.selectPilotEngine("")
                } label: {
                    let autoLbl = ls.autoPilotEngineLabel.isEmpty ? "跟随工作台" : ls.autoPilotEngineLabel
                    Label("自动（\(autoLbl)）", systemImage: ls.selectedPilotEngine.isEmpty ? "checkmark" : "sparkles")
                }
                if !ls.availablePilotEngines.isEmpty {
                    Divider()
                    ForEach(ls.availablePilotEngines, id: \.idString) { eng in
                        let eid = eng.id ?? ""
                        let baseLbl = eng.label ?? eid
                        let title = eng.restricted == true ? "\(baseLbl)（额度受限）" : baseLbl
                        Button {
                            ls.selectPilotEngine(eid)
                        } label: {
                            Label(
                                title,
                                systemImage: ls.selectedPilotEngine == eid ? "checkmark" : (eng.restricted == true ? "exclamationmark.triangle" : "cpu")
                            )
                        }
                    }
                }
            } label: {
                HStack(spacing: 3) {
                    Text(ls.isLandscape ? ls.effectivePilotLabel : ls.pilotShortBadge)
                        .font(.caption2.weight(.semibold))
                        .lineLimit(1)
                    Image(systemName: "chevron.down")
                        .font(.system(size: 8, weight: .bold))
                }
                .foregroundStyle(.white.opacity(0.92))
                .padding(.horizontal, ls.isLandscape ? 10 : 7)
                .frame(height: 30)
                .background(Color.white.opacity(0.14), in: Capsule())
                .frame(minWidth: 44, minHeight: 38)
            }
            .accessibilityLabel("切换 Pilot 引擎，当前 \(ls.effectivePilotLabel)")

            TextField(
                "输入或语音下达操作（如：打开飞书）…",
                text: $pilotText
            )
                .font(.subheadline)
                .foregroundStyle(.white)
                .padding(.leading, 4)
                .padding(.trailing, 4)
                .frame(height: 38)
                .submitLabel(.send)
                .onSubmit { flushPilotInput() }

            VoiceMicButton(
                voice: store.voice,
                targetID: "ls-pilot",
                text: $pilotText,
                visualSize: 30,
                hitSize: 34,
                fillsWhenIdle: true,
                foregroundColor: VeecoPalette.info,
                autoSendOnSilence: true,
                silenceSendDelay: 1.2,
                tapStopAutoSends: true,
                onBeforeStart: {
                    if ls.pilotActive {
                        ls.stopPilot()
                    }
                },
                accessibilityHintText: "轻点说话停顿自动发送，执行中点麦可打断",
                onAutoSend: { cmd in
                    let wasRunning = ls.pilotActive
                    pilotText = ""
                    submitPilotInstruction(cmd, bargeIn: wasRunning)
                },
                onNotice: { msg, err in store.showToast(msg, isError: err) }
            )

            if !pilotText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                Button {
                    flushPilotInput()
                } label: {
                    Image(systemName: "paperplane.fill")
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(.black)
                        .frame(width: 32, height: 32)
                        .background(VeecoPalette.info, in: Circle())
                }
                .accessibilityLabel("发送 Pilot 指令")
            } else {
                Button {
                    Haptics.selection()
                    handsFreePilot.toggle()
                    if !handsFreePilot { voiceSpeaker.stop() }
                    store.showToast(handsFreePilot ? "已开启全双工实时语音：说话即达，随时打断" : "已关闭实时语音")
                    syncHandsFreeListening()
                } label: {
                    Image(systemName: "dot.radiowaves.left.and.right")
                        .font(.system(size: 13.5, weight: .semibold))
                        .foregroundStyle(handsFreePilot ? .black : .white.opacity(0.85))
                        .frame(width: 32, height: 32)
                        .background(handsFreePilot ? VeecoPalette.ok : Color.white.opacity(0.14), in: Circle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(handsFreePilot ? "关闭连麦语音打断" : "开启连麦语音打断")
            }

            Button {
                withAnimation(.easeOut(duration: 0.16)) { showPilotBar = false }
            } label: {
                Image(systemName: "xmark")
                    .font(.system(size: 11, weight: .bold))
                    .foregroundStyle(.white.opacity(0.65))
                    .frame(width: 26, height: 26)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("收起 Pilot 输入栏")
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 5)
        .background(Color(red: 0.10, green: 0.10, blue: 0.11).opacity(0.95), in: Capsule())
        .overlay(Capsule().strokeBorder(Color.white.opacity(0.18), lineWidth: 0.8))
        .shadow(color: Color.black.opacity(0.45), radius: 12, y: 4)
        .padding(.horizontal, 10)
        .padding(.vertical, 4)
    }

    private func syncHandsFreeListening() {
        let allowed = handsFreePilot
            && showPilotBar
            && ls.presentation == .fullscreen
            && !ls.isLiveKeyboardFocused
            && !showKeyboardDrawer
        guard allowed else {
            voiceSpeaker.stop()
            if store.voice.isRecording && store.voice.activeTargetID == "ls-pilot" {
                _ = store.voice.stop()
            }
            return
        }
        if store.voice.isRecording && store.voice.activeTargetID == "ls-pilot" {
            store.voice.updateTiming(
                silenceSendDelay: ls.pilotActive ? 0.50 : 0.72,
                minEffectiveChars: 1
            )
            return
        }
        Task { @MainActor in
            let ok = await store.voice.start(
                targetID: "ls-pilot",
                existingPrefix: "",
                initialMode: .streamingDictation,
                silenceSendDelay: ls.pilotActive ? 0.50 : 0.72,
                minEffectiveChars: 1,
                fullDuplexVoiceChat: true,
                continuousStream: true,
                onSilenceAutoSend: { cmd in
                    let wasRunning = ls.pilotActive
                    pilotText = ""
                    voiceSpeaker.stop()
                    if wasRunning {
                        ls.stopPilot()
                    }
                    submitPilotInstruction(cmd, bargeIn: wasRunning)
                },
                onSpeechDetected: { _ in
                    // Instant voice barge-in over TTS playback.
                    voiceSpeaker.stop()
                },
                onTranscript: { updated in pilotText = updated },
                onInterrupted: { _ in
                    handsFreePilot = false
                    voiceSpeaker.stop()
                }
            )
            if !ok {
                handsFreePilot = false
                voiceSpeaker.stop()
                if !store.voice.errorMessage.isEmpty {
                    store.showToast(store.voice.errorMessage, isError: true)
                }
            }
        }
    }

    private func submitPilotInstruction(_ raw: String, bargeIn: Bool = false) {
        let cmd = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cmd.isEmpty else { return }
        pendingConfirmInstruction = nil
        pendingConfirmSummary = ""
        Task {
            let res = await ls.sendPilot(instruction: cmd, bargeIn: bargeIn)
            if res.confirmRequired {
                pendingConfirmInstruction = res.message
                pendingConfirmSummary = "检测到删除、不可逆或高危操作，请二次确认后再执行"
            } else {
                store.showToast(res.message)
            }
        }
    }

    private func flushPilotInput() {
        if store.voice.isRecording && store.voice.activeTargetID == "ls-pilot" {
            pilotText = store.voice.stop()
        }
        let cmd = pilotText
        pilotText = ""
        submitPilotInstruction(cmd)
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
                Circle().fill(ls.rateState == "throttled" ? VeecoPalette.warn : ls.latencyToneColor).frame(width: 6, height: 6)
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
            if touchMode == .direct {
                Button {
                    bumpLandscapeHud()
                    Haptics.selection()
                    ls.isDirectDragMode.toggle()
                } label: {
                    Image(systemName: ls.isDirectDragMode ? "lock.fill" : "hand.draw")
                        .font(.system(size: 13.5, weight: .semibold))
                        .foregroundStyle(ls.isDirectDragMode ? .black : .white)
                        .frame(width: 32, height: 28)
                        .background(ls.isDirectDragMode ? VeecoPalette.info : Color.clear, in: Capsule())
                        .frame(minWidth: 36, minHeight: 36)
                        .contentShape(Rectangle())
                }
                .accessibilityLabel(ls.isDirectDragMode ? "退出拖拽模式" : "开启拖拽模式")
            }
            Button {
                bumpLandscapeHud()
                showPilotBar = false
                if showKeyboardDrawer {
                    showKeyboardDrawer = false
                } else {
                    ls.isLiveKeyboardFocused.toggle()
                }
            } label: {
                Image(systemName: ls.secureInputActive ? "lock.fill" : "keyboard")
                    .font(.system(size: 13.5, weight: .semibold))
                    .foregroundStyle(ls.isLiveKeyboardFocused ? VeecoPalette.ok : .white)
                    .frame(minWidth: 36, minHeight: 36)
                    .contentShape(Rectangle())
            }
            Button {
                bumpLandscapeHud()
                withAnimation(.easeOut(duration: 0.16)) {
                    showPilotBar.toggle()
                    if showPilotBar {
                        showKeyboardDrawer = false
                        ls.isLiveKeyboardFocused = false
                    }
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
        .background(Color(red: 0.10, green: 0.10, blue: 0.11).opacity(0.92), in: Capsule())
        .overlay(Capsule().strokeBorder(Color.white.opacity(0.22), lineWidth: 0.8))
        .shadow(color: Color.black.opacity(0.38), radius: 10, y: 3)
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
                    .fill(ls.rateState == "throttled" ? VeecoPalette.warn : ls.latencyToneColor)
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
