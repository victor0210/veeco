// Veeco v0.7.0 Native macOS Live Stage Screen & Controlled Input Helper.
// Compiled lazily via `swiftc -O` outside SQLite transactions with graceful fallback
// to `cua-driver` + `screencapture` when unavailable.
//
// Subcommands:
//   preflight
//   snapshot --mode desktop|window [--display <id>] [--window <id>] [--max-dim 1440] [--quality 0.72]
//   stream   --mode desktop|window [--display <id>] [--window <id>] [--fps 8] [--max-dim 1440] [--quality 0.72]
//   input    --stdin | --json '<action-json>'

import AppKit
import ApplicationServices
import Carbon
import CoreGraphics
import CoreImage
import CoreMedia
import Foundation
import ImageIO
import ScreenCaptureKit
import UniformTypeIdentifiers
import VideoToolbox

struct PreflightPayload: Codable {
    var ok: Bool
    var screen_recording: Bool
    var accessibility: Bool
    var secure_input: Bool
    var hid_idle_ms: Int
    var codec_caps: [String]
    var frontmost_pid: Int
    var frontmost_owner: String
    var displays: [[String: String]]
    var windows: [[String: String]]
}

func currentHidIdleMs() -> Int {
    let anyInput = CGEventType(rawValue: ~0)!
    let secs = CGEventSource.secondsSinceLastEventType(.hidSystemState, eventType: anyInput)
    if secs.isNaN || secs.isInfinite || secs < 0 { return 0 }
    return Int(min(secs * 1000.0, 86_400_000.0))
}

func listDisplays() -> [[String: String]] {
    var count: UInt32 = 0
    CGGetActiveDisplayList(0, nil, &count)
    if count == 0 { return [] }
    var ids = [CGDirectDisplayID](repeating: 0, count: Int(count))
    CGGetActiveDisplayList(count, &ids, &count)
    return ids.map { id in
        let b = CGDisplayBounds(id)
        return [
            "id": String(id),
            "name": id == CGMainDisplayID() ? "主显示器" : "显示器 \(id)",
            "width": String(Int(b.width)),
            "height": String(Int(b.height)),
            "main": id == CGMainDisplayID() ? "1" : "0",
        ]
    }
}

private let blockedWindowOwners: Set<String> = [
    "window server",
    "dock",
    "control center",
    "notification center",
    "systemuiserver",
    "wallpaper",
    "spotlight",
    "cua driver",
    "cursoruiviewservice",
    "textinputmenuagent",
    "autofill",
    "universalaccessauthwarn",
    "osduihelper",
    "axvisualsupportagent",
]

private let blockedWindowBundleIDs: Set<String> = [
    "com.trycua.driver",
    "com.apple.controlcenter",
    "com.apple.notificationcenterui",
    "com.apple.spotlight",
    "com.apple.dock",
]

func capturableWindowInfo(_ w: [String: Any], allowOffScreen: Bool = false) -> (wid: Int, pid: Int, owner: String, name: String, x: Int, y: Int, width: Int, height: Int)? {
    let layer = (w[kCGWindowLayer as String] as? Int) ?? 0
    if layer != 0 { return nil }
    if let alpha = (w[kCGWindowAlpha as String] as? Double) ?? (w[kCGWindowAlpha as String] as? NSNumber)?.doubleValue,
       alpha <= 0.05 {
        return nil
    }
    if !allowOffScreen, let onScreen = w[kCGWindowIsOnscreen as String] as? Bool, !onScreen {
        return nil
    }
    let owner = (w[kCGWindowOwnerName as String] as? String) ?? ""
    let name = (w[kCGWindowName as String] as? String) ?? ""
    let wid = (w[kCGWindowNumber as String] as? Int) ?? 0
    let pid = (w[kCGWindowOwnerPID as String] as? Int) ?? 0
    if wid <= 0 || owner.isEmpty { return nil }
    if blockedWindowOwners.contains(owner.lowercased()) { return nil }
    let bounds = (w[kCGWindowBounds as String] as? [String: Any]) ?? [:]
    let bx = Int((bounds["X"] as? Double) ?? 0)
    let by = Int((bounds["Y"] as? Double) ?? 0)
    let bw = Int((bounds["Width"] as? Double) ?? 0)
    let bh = Int((bounds["Height"] as? Double) ?? 0)
    if bw < 120 || bh < 90 { return nil }
    if pid > 0, let app = NSRunningApplication(processIdentifier: pid_t(pid)) {
        if app.activationPolicy == .prohibited { return nil }
        if let bid = app.bundleIdentifier?.lowercased(), blockedWindowBundleIDs.contains(bid) {
            return nil
        }
        if app.activationPolicy == .accessory && name.isEmpty {
            let mainBounds = CGDisplayBounds(CGMainDisplayID())
            if bw >= Int(mainBounds.width * 0.95) && bh >= Int(mainBounds.height * 0.95) {
                return nil
            }
        }
    }
    return (wid: wid, pid: pid, owner: owner, name: name, x: bx, y: by, width: bw, height: bh)
}

func listWindows(limit: Int = 25) -> [[String: String]] {
    var out: [[String: String]] = []
    var seenWids = Set<Int>()
    var seenPids = Set<Int>()

    // Pass 1: Current Space in exact front-to-back z-order, 2-pass ghost dedup.
    var seenOwners = Set<String>()
    if let info = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] {
        let parsed = info.compactMap { capturableWindowInfo($0, allowOffScreen: false) }
        let titledPids = Set(parsed.filter { !$0.name.isEmpty && $0.pid > 0 }.map(\.pid))
        for item in parsed {
            if item.name.isEmpty && titledPids.contains(item.pid) {
                continue
            }
            if seenWids.contains(item.wid) { continue }
            seenWids.insert(item.wid)
            if item.pid > 0 { seenPids.insert(item.pid) }
            seenOwners.insert(item.owner.lowercased())
            out.append([
                "id": String(item.wid),
                "pid": String(item.pid),
                "owner": item.owner,
                "title": item.name.isEmpty ? item.owner : "\(item.owner) · \(item.name)",
                "x": String(item.x),
                "y": String(item.y),
                "width": String(item.width),
                "height": String(item.height),
                "space": "current",
            ])
            if out.count >= limit { return out }
        }
    }

    // Pass 2: Off-Space primary windows (e.g. Desktop apps while Chrome is in Full-Screen Space, or vice versa).
    if let allInfo = CGWindowListCopyWindowInfo([.optionAll, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] {
        var bestByPid: [Int: (wid: Int, pid: Int, owner: String, name: String, x: Int, y: Int, width: Int, height: Int)] = [:]
        var pidOrder: [Int] = []
        for w in allInfo {
            guard let item = capturableWindowInfo(w, allowOffScreen: true) else { continue }
            if item.pid <= 0 || seenWids.contains(item.wid) || seenPids.contains(item.pid) { continue }
            if item.owner.lowercased() == "veeco" && seenOwners.contains("veeco") { continue }
            if item.name.isEmpty || item.width < 360 || item.height < 240 { continue }
            if let app = NSRunningApplication(processIdentifier: pid_t(item.pid)) {
                if app.activationPolicy != .regular && item.owner != "Veeco" { continue }
            }
            if let prev = bestByPid[item.pid] {
                if item.width * item.height > prev.width * prev.height {
                    bestByPid[item.pid] = item
                }
            } else {
                bestByPid[item.pid] = item
                pidOrder.append(item.pid)
            }
        }
        for pid in pidOrder {
            guard let item = bestByPid[pid] else { continue }
            out.append([
                "id": String(item.wid),
                "pid": String(item.pid),
                "owner": item.owner,
                "title": item.name.isEmpty ? item.owner : "\(item.owner) · \(item.name)",
                "x": String(item.x),
                "y": String(item.y),
                "width": String(item.width),
                "height": String(item.height),
                "space": "other",
            ])
            if out.count >= limit { break }
        }
    }
    return out
}

func windowOwnerAndBounds(for windowId: CGWindowID) -> (pid: pid_t, bounds: CGRect)? {
    guard windowId > 0 else { return nil }
    guard let info = CGWindowListCopyWindowInfo([.optionIncludingWindow], windowId) as? [[String: Any]],
          let w = info.first,
          let bounds = w[kCGWindowBounds as String] as? [String: Any] else {
        return nil
    }
    var rect = CGRect.zero
    guard CGRectMakeWithDictionaryRepresentation(bounds as CFDictionary, &rect), rect.width > 1, rect.height > 1 else {
        return nil
    }
    let pid = pid_t((w[kCGWindowOwnerPID as String] as? Int) ?? 0)
    return (pid: pid, bounds: rect)
}

func windowBounds(for windowId: CGWindowID) -> CGRect? {
    return windowOwnerAndBounds(for: windowId)?.bounds
}

func isTopmostLayer0Window(_ windowId: CGWindowID, pid: pid_t) -> Bool {
    guard NSWorkspace.shared.frontmostApplication?.processIdentifier == pid else {
        return false
    }
    guard let info = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] else {
        return false
    }
    for w in info {
        guard let item = capturableWindowInfo(w) else { continue }
        return item.wid == Int(windowId)
    }
    return false
}

func ensureWindowFrontmost(_ windowId: CGWindowID) -> Bool {
    guard windowId > 0, let info = windowOwnerAndBounds(for: windowId), info.pid > 0 else {
        return false
    }
    if isTopmostLayer0Window(windowId, pid: info.pid) {
        return true
    }
    let appSwitched = (NSWorkspace.shared.frontmostApplication?.processIdentifier != info.pid)
    if let app = NSRunningApplication(processIdentifier: info.pid) {
        _ = app.activate()
        if appSwitched, let url = app.bundleURL {
            let cfg = NSWorkspace.OpenConfiguration()
            cfg.activates = true
            cfg.createsNewApplicationInstance = false
            NSWorkspace.shared.openApplication(at: url, configuration: cfg) { _, _ in }
        }
    }
    let axApp = AXUIElementCreateApplication(info.pid)
    _ = AXUIElementSetAttributeValue(axApp, kAXFrontmostAttribute as CFString, kCFBooleanTrue)

    var axWinRef: CFTypeRef?
    if AXUIElementCopyAttributeValue(axApp, kAXWindowsAttribute as CFString, &axWinRef) == .success,
       let axWindows = axWinRef as? [AXUIElement], !axWindows.isEmpty {
        var bestWin: AXUIElement?
        var bestScore = Double.greatestFiniteMagnitude
        for candidate in axWindows {
            var posRef: CFTypeRef?
            var sizeRef: CFTypeRef?
            var pt = CGPoint.zero
            var sz = CGSize.zero
            if AXUIElementCopyAttributeValue(candidate, kAXPositionAttribute as CFString, &posRef) == .success,
               let pv = posRef {
                AXValueGetValue(pv as! AXValue, .cgPoint, &pt)
            }
            if AXUIElementCopyAttributeValue(candidate, kAXSizeAttribute as CFString, &sizeRef) == .success,
               let sv = sizeRef {
                AXValueGetValue(sv as! AXValue, .cgSize, &sz)
            }
            let score = abs(Double(pt.x - info.bounds.origin.x))
                + abs(Double(pt.y - info.bounds.origin.y))
                + abs(Double(sz.width - info.bounds.size.width))
                + abs(Double(sz.height - info.bounds.size.height))
            if score < bestScore {
                bestScore = score
                bestWin = candidate
            }
        }
        if let targetWin = bestWin ?? axWindows.first {
            _ = AXUIElementPerformAction(targetWin, kAXRaiseAction as CFString)
            _ = AXUIElementSetAttributeValue(targetWin, kAXMainAttribute as CFString, kCFBooleanTrue)
            _ = AXUIElementSetAttributeValue(targetWin, kAXFocusedAttribute as CFString, kCFBooleanTrue)
        }
    }
    Thread.sleep(forTimeInterval: appSwitched ? 0.08 : 0.032)
    return true
}

func scaledDimensions(width: Int, height: Int, maxDim: Int) -> (Int, Int) {
    let w = max(1, width)
    let h = max(1, height)
    let longest = max(w, h)
    guard maxDim > 0 && longest > maxDim else {
        return (w, h)
    }
    let scale = Double(maxDim) / Double(longest)
    // Align to even pixel dimensions for optimal GPU/JPEG chroma subsampling
    let nw = max(2, (Int(Double(w) * scale) / 2) * 2)
    let nh = max(2, (Int(Double(h) * scale) / 2) * 2)
    return (nw, nh)
}

func encodeJPEG(_ cgImage: CGImage, maxDim: Int, quality: Double) -> Data? {
    var img = cgImage
    let w = cgImage.width
    let h = cgImage.height
    if maxDim > 0 && max(w, h) > maxDim {
        let (nw, nh) = scaledDimensions(width: w, height: h, maxDim: maxDim)
        if let ctx = CGContext(
            data: nil,
            width: nw,
            height: nh,
            bitsPerComponent: 8,
            bytesPerRow: 0,
            space: CGColorSpaceCreateDeviceRGB(),
            bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue
        ) {
            ctx.interpolationQuality = .medium
            ctx.draw(cgImage, in: CGRect(x: 0, y: 0, width: nw, height: nh))
            if let scaled = ctx.makeImage() {
                img = scaled
            }
        }
    }
    let data = NSMutableData()
    guard let dest = CGImageDestinationCreateWithData(data, UTType.jpeg.identifier as CFString, 1, nil) else {
        return nil
    }
    let opts: [CFString: Any] = [kCGImageDestinationLossyCompressionQuality: max(0.25, min(0.95, quality))]
    CGImageDestinationAddImage(dest, img, opts as CFDictionary)
    guard CGImageDestinationFinalize(dest) else { return nil }
    return data as Data
}

@available(macOS 14.0, *)
final class ShareableContentCache: @unchecked Sendable {
    private let lock = NSLock()
    private var cached: SCShareableContent?
    private var cachedAt: CFAbsoluteTime = 0
    private let ttl: CFAbsoluteTime = 2.5

    func get(forceRefresh: Bool = false) async -> SCShareableContent? {
        let now = CFAbsoluteTimeGetCurrent()
        if !forceRefresh {
            lock.lock()
            let hit = cached
            let age = now - cachedAt
            lock.unlock()
            if let hit, age < ttl {
                return hit
            }
        }
        guard let fresh = try? await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false) else {
            return nil
        }
        lock.lock()
        cached = fresh
        cachedAt = CFAbsoluteTimeGetCurrent()
        lock.unlock()
        return fresh
    }
}

func captureFrame(
    mode: String,
    displayId: CGDirectDisplayID,
    windowId: CGWindowID,
    maxDim: Int,
    contentCache: Any? = nil
) -> CGImage? {
    if #available(macOS 14.0, *) {
        final class Box: @unchecked Sendable {
            let lock = NSLock()
            var image: CGImage?
            var finished: Bool = false
        }
        // Ensure CoreGraphics server connection is initialized before SCContentFilter on CLI startup.
        _ = CGMainDisplayID()
        let cache = (contentCache as? ShareableContentCache) ?? ShareableContentCache()
        let box = Box()
        let sem = DispatchSemaphore(value: 0)
        Task.detached {
            defer {
                box.lock.lock()
                box.finished = true
                box.lock.unlock()
                sem.signal()
            }
            var content = await cache.get(forceRefresh: false)
            if content == nil { return }
            let filter: SCContentFilter
            let cfg = SCStreamConfiguration()
            if mode == "window", windowId > 0 {
                var win = content?.windows.first(where: { $0.windowID == windowId })
                if win == nil {
                    content = await cache.get(forceRefresh: true)
                    win = content?.windows.first(where: { $0.windowID == windowId })
                }
                guard let targetWin = win else { return }
                filter = SCContentFilter(desktopIndependentWindow: targetWin)
                let (sw, sh) = scaledDimensions(
                    width: max(2, Int(targetWin.frame.width * 2)),
                    height: max(2, Int(targetWin.frame.height * 2)),
                    maxDim: maxDim
                )
                cfg.width = max(2, sw & ~1)
                cfg.height = max(2, sh & ~1)
            } else {
                var disp = content?.displays.first(where: { $0.displayID == displayId }) ?? content?.displays.first
                if disp == nil {
                    content = await cache.get(forceRefresh: true)
                    disp = content?.displays.first(where: { $0.displayID == displayId }) ?? content?.displays.first
                }
                guard let targetDisp = disp else { return }
                filter = SCContentFilter(display: targetDisp, excludingWindows: [])
                let (sw, sh) = scaledDimensions(
                    width: max(2, targetDisp.width * 2),
                    height: max(2, targetDisp.height * 2),
                    maxDim: maxDim
                )
                cfg.width = max(2, sw & ~1)
                cfg.height = max(2, sh & ~1)
            }
            cfg.showsCursor = true
            let img = try? await SCScreenshotManager.captureImage(contentFilter: filter, configuration: cfg)
            box.lock.lock()
            box.image = img
            box.lock.unlock()
        }
        // CRITICAL: SCScreenshotManager internally hops to DispatchQueue.main, so blocking the
        // main thread on sem.wait() deadlocks for the full 2.5s timeout! Pump RunLoop.main instead.
        if Thread.isMainThread {
            let deadline = Date(timeIntervalSinceNow: 2.5)
            while Date() < deadline {
                box.lock.lock()
                let isDone = box.finished
                box.lock.unlock()
                if isDone { break }
                RunLoop.main.run(mode: .default, before: Date(timeIntervalSinceNow: 0.005))
            }
        } else {
            _ = sem.wait(timeout: .now() + 2.5)
        }
        box.lock.lock()
        let result = box.image
        box.lock.unlock()
        return result
    }
    return nil
}

func runPreflight() {
    let screenOk = CGPreflightScreenCaptureAccess()
    let axOk = AXIsProcessTrusted()
    let secureInput = IsSecureEventInputEnabled()
    let frontApp = NSWorkspace.shared.frontmostApplication
    let validFront = (frontApp != nil && frontApp!.activationPolicy != .prohibited)
    let frontPid = validFront ? Int(frontApp!.processIdentifier) : 0
    let frontOwner = validFront ? (frontApp!.localizedName ?? "") : ""
    let payload = PreflightPayload(
        ok: true,
        screen_recording: screenOk,
        accessibility: axOk,
        secure_input: secureInput,
        hid_idle_ms: currentHidIdleMs(),
        codec_caps: ["h264", "jpeg", "stream_bin", "scstream_gpu"],
        frontmost_pid: frontPid,
        frontmost_owner: frontOwner,
        displays: listDisplays(),
        windows: listWindows()
    )
    let enc = JSONEncoder()
    if let data = try? enc.encode(payload) {
        FileHandle.standardOutput.write(data)
        FileHandle.standardOutput.write(Data([0x0a]))
    }
}

struct StreamOptions {
    var mode = "desktop"
    var displayId = CGMainDisplayID()
    var windowId: CGWindowID = 0
    var fps = 10.0
    var maxDim = 1440
    var quality = 0.72
    var codec = "jpeg"
    var bitrateKbps = 1800
}

func parseStreamOptions(_ args: [String]) -> StreamOptions {
    var opts = StreamOptions()
    var i = 0
    while i < args.count {
        let a = args[i]
        let next = (i + 1 < args.count) ? args[i + 1] : ""
        switch a {
        case "--mode": opts.mode = next; i += 2
        case "--display": opts.displayId = CGDirectDisplayID(UInt32(next) ?? CGMainDisplayID()); i += 2
        case "--window": opts.windowId = CGWindowID(UInt32(next) ?? 0); i += 2
        case "--fps": opts.fps = max(0.5, min(30.0, Double(next) ?? 10.0)); i += 2
        case "--max-dim": opts.maxDim = max(320, min(2560, Int(next) ?? 1440)); i += 2
        case "--quality": opts.quality = max(0.25, min(0.95, Double(next) ?? 0.72)); i += 2
        case "--codec":
            let c = next.lowercased()
            opts.codec = (c == "h264") ? "h264" : "jpeg"
            i += 2
        case "--bitrate":
            opts.bitrateKbps = max(250, min(12000, Int(next) ?? 1800))
            i += 2
        default: i += 1
        }
    }
    return opts
}

func runSnapshot(args: [String]) {
    let opts = parseStreamOptions(args)
    if let cg = captureFrame(mode: opts.mode, displayId: opts.displayId, windowId: opts.windowId, maxDim: opts.maxDim),
       let jpg = encodeJPEG(cg, maxDim: opts.maxDim, quality: opts.quality) {
        FileHandle.standardOutput.write(jpg)
    } else {
        exit(1)
    }
}

func frameFingerprint(_ jpg: Data) -> Int {
    var hasher = Hasher()
    hasher.combine(jpg.count)
    let step = max(1, jpg.count / 96)
    jpg.withUnsafeBytes { raw in
        var idx = 0
        while idx < raw.count {
            hasher.combine(raw[idx])
            idx += step
        }
    }
    return hasher.finalize()
}

@discardableResult
func writeLengthPrefixedFrame(_ jpg: Data, to out: FileHandle) -> Bool {
    var lenBE = UInt32(jpg.count).bigEndian
    let hdr = Data(bytes: &lenBE, count: 4)
    do {
        try out.write(contentsOf: hdr)
        try out.write(contentsOf: jpg)
        return true
    } catch {
        exit(0)
    }
}

@available(macOS 14.0, *)
final class HardwareH264Encoder: @unchecked Sendable {
    private let out: FileHandle
    private var fps: Double
    private var bitrateKbps: Int
    private var session: VTCompressionSession?
    private var width: Int = 0
    private var height: Int = 0
    private var seq: UInt32 = 0
    private var ptsCounter: Int64 = 0
    private var forceNextKeyframe = true
    private var flushNextKeyframe = false
    private let lock = NSLock()
    private let onEmitted: (() -> Void)?

    init(out: FileHandle, fps: Double, bitrateKbps: Int, onEmitted: (() -> Void)? = nil) {
        self.out = out
        self.fps = max(1.0, min(60.0, fps))
        self.bitrateKbps = max(250, min(12000, bitrateKbps))
        self.onEmitted = onEmitted
    }

    deinit {
        invalidate()
    }

    func requestKeyframe(flush: Bool = false) {
        lock.lock()
        forceNextKeyframe = true
        if flush { flushNextKeyframe = true }
        lock.unlock()
    }

    func updateFps(_ newFps: Double) {
        let clamped = max(1.0, min(60.0, newFps))
        lock.lock()
        fps = clamped
        let s = session
        lock.unlock()
        guard let s else { return }
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_ExpectedFrameRate, value: clamped as CFNumber)
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_MaxKeyFrameInterval, value: max(15, Int(clamped * 2.0)) as CFNumber)
    }

    func updateBitrate(_ kbps: Int) {
        let clamped = max(250, min(12000, kbps))
        lock.lock()
        bitrateKbps = clamped
        let s = session
        lock.unlock()
        guard let s else { return }
        applyBitrate(session: s, kbps: clamped)
    }

    private func applyBitrate(session s: VTCompressionSession, kbps: Int) {
        let bps = kbps * 1000
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_AverageBitRate, value: bps as CFNumber)
        let bytesPerSecLimit = max(32_000, Int(Double(bps) / 8.0 * 1.4))
        let limits: [NSNumber] = [NSNumber(value: bytesPerSecLimit), NSNumber(value: 1)]
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_DataRateLimits, value: limits as CFArray)
    }

    private func configureIfNeeded(width rawW: Int, height rawH: Int) -> VTCompressionSession? {
        let evenW = max(2, rawW & ~1)
        let evenH = max(2, rawH & ~1)
        lock.lock()
        defer { lock.unlock() }
        if let existing = session, self.width == evenW, self.height == evenH {
            return existing
        }
        if let old = session {
            VTCompressionSessionCompleteFrames(old, untilPresentationTimeStamp: .invalid)
            VTCompressionSessionInvalidate(old)
            session = nil
        }
        var newSession: VTCompressionSession?
        let spec: [CFString: Any] = [
            kVTVideoEncoderSpecification_EnableHardwareAcceleratedVideoEncoder: kCFBooleanTrue!,
        ]
        let status = VTCompressionSessionCreate(
            allocator: kCFAllocatorDefault,
            width: Int32(evenW),
            height: Int32(evenH),
            codecType: kCMVideoCodecType_H264,
            encoderSpecification: spec as CFDictionary,
            imageBufferAttributes: nil,
            compressedDataAllocator: nil,
            outputCallback: nil,
            refcon: nil,
            compressionSessionOut: &newSession
        )
        guard status == noErr, let s = newSession else {
            return nil
        }
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_RealTime, value: kCFBooleanTrue)
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_ProfileLevel, value: kVTProfileLevel_H264_High_AutoLevel)
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_AllowFrameReordering, value: kCFBooleanFalse)
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_MaxFrameDelayCount, value: 1 as CFNumber)
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_ExpectedFrameRate, value: fps as CFNumber)
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_MaxKeyFrameIntervalDuration, value: 2.0 as CFNumber)
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_MaxKeyFrameInterval, value: max(15, Int(fps * 2.0)) as CFNumber)
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_ColorPrimaries, value: kCVImageBufferColorPrimaries_ITU_R_709_2)
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_TransferFunction, value: kCVImageBufferTransferFunction_ITU_R_709_2)
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_YCbCrMatrix, value: kCVImageBufferYCbCrMatrix_ITU_R_709_2)
        applyBitrate(session: s, kbps: bitrateKbps)
        VTCompressionSessionPrepareToEncodeFrames(s)
        self.session = s
        self.width = evenW
        self.height = evenH
        self.forceNextKeyframe = true
        return s
    }

    func encode(_ pb: CVPixelBuffer, forceKey: Bool = false, flush: Bool = false) {
        let w = CVPixelBufferGetWidth(pb)
        let h = CVPixelBufferGetHeight(pb)
        guard w >= 2, h >= 2, let s = configureIfNeeded(width: w, height: h) else { return }

        lock.lock()
        let wantKey = forceKey || forceNextKeyframe || seq == 0
        let shouldFlush = flush || flushNextKeyframe
        forceNextKeyframe = false
        flushNextKeyframe = false
        let ptsVal = ptsCounter
        ptsCounter += 1
        lock.unlock()

        let timescale = CMTimeScale(max(1, Int(fps.rounded())))
        let pts = CMTime(value: ptsVal, timescale: timescale)
        let dur = CMTime(value: 1, timescale: timescale)
        let props: CFDictionary? = wantKey
            ? ([kVTEncodeFrameOptionKey_ForceKeyFrame: kCFBooleanTrue!] as CFDictionary)
            : nil

        VTCompressionSessionEncodeFrame(
            s,
            imageBuffer: pb,
            presentationTimeStamp: pts,
            duration: dur,
            frameProperties: props,
            infoFlagsOut: nil
        ) { [weak self] status, _, sampleBuffer in
            guard let self, status == noErr, let sb = sampleBuffer, CMSampleBufferDataIsReady(sb) else {
                return
            }
            self.emitEncodedSample(sb)
        }
        if shouldFlush {
            VTCompressionSessionCompleteFrames(s, untilPresentationTimeStamp: .invalid)
        }
    }

    @discardableResult
    func encodeCGImage(_ cg: CGImage, forceKey: Bool = true) -> CVPixelBuffer? {
        let w = max(2, cg.width & ~1)
        let h = max(2, cg.height & ~1)
        var pbOpt: CVPixelBuffer?
        let attrs: [CFString: Any] = [
            kCVPixelBufferCGImageCompatibilityKey: kCFBooleanTrue!,
            kCVPixelBufferCGBitmapContextCompatibilityKey: kCFBooleanTrue!,
            kCVPixelBufferIOSurfacePropertiesKey: [:] as [String: Any],
        ]
        guard CVPixelBufferCreate(kCFAllocatorDefault, w, h, kCVPixelFormatType_32BGRA, attrs as CFDictionary, &pbOpt) == kCVReturnSuccess,
              let pb = pbOpt else {
            return nil
        }
        CVPixelBufferLockBaseAddress(pb, [])
        if let base = CVPixelBufferGetBaseAddress(pb) {
            let bpr = CVPixelBufferGetBytesPerRow(pb)
            if let ctx = CGContext(
                data: base,
                width: w,
                height: h,
                bitsPerComponent: 8,
                bytesPerRow: bpr,
                space: CGColorSpaceCreateDeviceRGB(),
                bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue
            ) {
                ctx.interpolationQuality = .medium
                ctx.draw(cg, in: CGRect(x: 0, y: 0, width: w, height: h))
            }
        }
        CVPixelBufferUnlockBaseAddress(pb, [])
        encode(pb, forceKey: forceKey, flush: true)
        return pb
    }

    private func emitEncodedSample(_ sb: CMSampleBuffer) {
        guard let dataBuf = CMSampleBufferGetDataBuffer(sb) else { return }
        let totalLen = CMBlockBufferGetDataLength(dataBuf)
        guard totalLen > 0 else { return }

        var isKey = false
        if let attArr = CMSampleBufferGetSampleAttachmentsArray(sb, createIfNecessary: false) as? [[CFString: Any]],
           let first = attArr.first {
            let notSync = (first[kCMSampleAttachmentKey_NotSync] as? Bool) ?? false
            isKey = !notSync
        } else {
            isKey = true
        }

        var spsData: Data?
        var ppsData: Data?
        if isKey, let fmt = CMSampleBufferGetFormatDescription(sb) {
            var spsPtr: UnsafePointer<UInt8>?
            var spsLen = 0
            var ppsPtr: UnsafePointer<UInt8>?
            var ppsLen = 0
            if CMVideoFormatDescriptionGetH264ParameterSetAtIndex(fmt, parameterSetIndex: 0, parameterSetPointerOut: &spsPtr, parameterSetSizeOut: &spsLen, parameterSetCountOut: nil, nalUnitHeaderLengthOut: nil) == noErr,
               let sp = spsPtr, spsLen > 0, spsLen <= 65535,
               CMVideoFormatDescriptionGetH264ParameterSetAtIndex(fmt, parameterSetIndex: 1, parameterSetPointerOut: &ppsPtr, parameterSetSizeOut: &ppsLen, parameterSetCountOut: nil, nalUnitHeaderLengthOut: nil) == noErr,
               let pp = ppsPtr, ppsLen > 0, ppsLen <= 65535 {
                spsData = Data(bytes: sp, count: spsLen)
                ppsData = Data(bytes: pp, count: ppsLen)
            }
        }

        var avcc = Data(count: totalLen)
        let copyStatus = avcc.withUnsafeMutableBytes { raw -> OSStatus in
            guard let ptr = raw.baseAddress else { return -1 }
            return CMBlockBufferCopyDataBytes(dataBuf, atOffset: 0, dataLength: totalLen, destination: ptr)
        }
        guard copyStatus == kCMBlockBufferNoErr else { return }

        lock.lock()
        seq = (seq % 0xFFFFFF) + 1
        let curSeq = seq
        lock.unlock()

        let hasParamSets = (spsData != nil && ppsData != nil)
        var flags: UInt8 = 0
        if isKey { flags |= 0x01 }
        if hasParamSets { flags |= 0x02 }

        var packet = Data(capacity: 8 + (hasParamSets ? (4 + (spsData?.count ?? 0) + (ppsData?.count ?? 0)) : 0) + avcc.count)
        packet.append(contentsOf: [0x56, 0x32, 0x36, 0x34]) // "V264"
        packet.append(flags)
        packet.append(UInt8((curSeq >> 16) & 0xFF))
        packet.append(UInt8((curSeq >> 8) & 0xFF))
        packet.append(UInt8(curSeq & 0xFF))
        if let sps = spsData, let pps = ppsData {
            var sl = UInt16(sps.count).bigEndian
            var pl = UInt16(pps.count).bigEndian
            packet.append(Data(bytes: &sl, count: 2))
            packet.append(sps)
            packet.append(Data(bytes: &pl, count: 2))
            packet.append(pps)
        }
        packet.append(avcc)

        writeLengthPrefixedFrame(packet, to: out)
        onEmitted?()
    }

    func invalidate() {
        lock.lock()
        let s = session
        session = nil
        lock.unlock()
        if let s {
            VTCompressionSessionCompleteFrames(s, untilPresentationTimeStamp: .invalid)
            VTCompressionSessionInvalidate(s)
        }
    }
}

@available(macOS 14.0, *)
final class PersistentSCStreamRunner: NSObject, SCStreamOutput, SCStreamDelegate {
    private var opts: StreamOptions
    private let out: FileHandle
    private let ciContext = CIContext(options: [.useSoftwareRenderer: false, .cacheIntermediates: false])
    private let colorSpace = CGColorSpaceCreateDeviceRGB()
    private var jpegOpts: [CIImageRepresentationOption: Any]
    private var minEmitInterval: CFAbsoluteTime
    private let sampleQueue = DispatchQueue(label: "veeco.scstream.gpu", qos: .userInteractive)
    private let stateLock = NSLock()
    private let contentCache = ShareableContentCache()
    private var hotSwitchGen: Int = 0
    private var lastFrameHash: Int = 0
    private var lastFrameSize: Int = 0
    private var lastEmitTime: CFAbsoluteTime = 0
    private var emittedAny: Bool = false
    private var pendingPixelBuffer: CVPixelBuffer? = nil
    private var lastPixelBuffer: CVPixelBuffer? = nil
    private var trailingFlushScheduled: Bool = false
    private var h264Encoder: HardwareH264Encoder?
    private var stream: SCStream?
    private let stopSem = DispatchSemaphore(value: 0)
    private var failed = false

    init(opts: StreamOptions, out: FileHandle) {
        self.opts = opts
        self.out = out
        self.minEmitInterval = 0.72 / max(0.5, opts.fps)
        self.jpegOpts = [
            CIImageRepresentationOption(rawValue: kCGImageDestinationLossyCompressionQuality as String): max(0.25, min(0.95, opts.quality))
        ]
        super.init()
        if opts.codec == "h264" {
            self.h264Encoder = HardwareH264Encoder(
                out: out,
                fps: opts.fps,
                bitrateKbps: opts.bitrateKbps,
                onEmitted: { [weak self] in
                    guard let self else { return }
                    self.stateLock.lock()
                    self.lastEmitTime = CFAbsoluteTimeGetCurrent()
                    self.emittedAny = true
                    self.stateLock.unlock()
                }
            )
        }
    }

    func emitIfChanged(_ jpg: Data) {
        let now = CFAbsoluteTimeGetCurrent()
        let h = frameFingerprint(jpg)
        stateLock.lock()
        let unchanged = emittedAny && h == lastFrameHash && jpg.count == lastFrameSize && (now - lastEmitTime) < 1.0
        if unchanged {
            stateLock.unlock()
            return
        }
        lastFrameHash = h
        lastFrameSize = jpg.count
        lastEmitTime = now
        emittedAny = true
        stateLock.unlock()
        writeLengthPrefixedFrame(jpg, to: out)
    }

    private func performHotSwitch(
        mode: String,
        displayId: CGDirectDisplayID,
        windowId: CGWindowID,
        maxDim: Int,
        fps: Double,
        bitrateKbps: Int,
        quality: Double
    ) {
        let clampedFps = max(0.5, min(30.0, fps))
        let clampedDim = max(320, min(2560, maxDim))
        let clampedQ = max(0.25, min(0.95, quality))
        let clampedBr = max(250, min(12000, bitrateKbps))

        stateLock.lock()
        opts.mode = mode
        opts.displayId = displayId
        opts.windowId = windowId
        opts.maxDim = clampedDim
        opts.fps = clampedFps
        opts.bitrateKbps = clampedBr
        opts.quality = clampedQ
        minEmitInterval = 0.72 / clampedFps
        jpegOpts = [CIImageRepresentationOption(rawValue: kCGImageDestinationLossyCompressionQuality as String): clampedQ]
        hotSwitchGen += 1
        let myGen = hotSwitchGen
        lastEmitTime = 0
        emittedAny = false
        lastFrameHash = 0
        lastFrameSize = 0
        pendingPixelBuffer = nil
        lastPixelBuffer = nil
        let scStream = stream
        stateLock.unlock()

        h264Encoder?.updateBitrate(clampedBr)
        h264Encoder?.updateFps(clampedFps)
        h264Encoder?.requestKeyframe(flush: true)

        guard let scStream else { return }
        let cache = self.contentCache
        Task.detached { [weak self] in
            guard let self else { return }
            var appliedFilter: SCContentFilter?
            var appliedCfg: SCStreamConfiguration?
            for attempt in 0..<3 {
                self.stateLock.lock()
                let isStale = (self.hotSwitchGen != myGen)
                self.stateLock.unlock()
                if isStale { return }

                var content = await cache.get(forceRefresh: attempt > 0)
                guard content != nil else {
                    try? await Task.sleep(nanoseconds: 150_000_000)
                    continue
                }
                let filter: SCContentFilter
                let cfg = SCStreamConfiguration()
                if mode == "window", windowId > 0 {
                    var win = content?.windows.first(where: { $0.windowID == windowId })
                    if win == nil {
                        content = await cache.get(forceRefresh: true)
                        win = content?.windows.first(where: { $0.windowID == windowId })
                    }
                    guard let targetWin = win else {
                        try? await Task.sleep(nanoseconds: 150_000_000)
                        continue
                    }
                    filter = SCContentFilter(desktopIndependentWindow: targetWin)
                    let (sw, sh) = scaledDimensions(
                        width: max(2, Int(targetWin.frame.width * 2)),
                        height: max(2, Int(targetWin.frame.height * 2)),
                        maxDim: clampedDim
                    )
                    cfg.width = max(2, sw & ~1)
                    cfg.height = max(2, sh & ~1)
                } else {
                    var disp = content?.displays.first(where: { $0.displayID == displayId }) ?? content?.displays.first
                    if disp == nil {
                        content = await cache.get(forceRefresh: true)
                        disp = content?.displays.first(where: { $0.displayID == displayId }) ?? content?.displays.first
                    }
                    guard let targetDisp = disp else { return }
                    filter = SCContentFilter(display: targetDisp, excludingWindows: [])
                    let (sw, sh) = scaledDimensions(
                        width: max(2, targetDisp.width * 2),
                        height: max(2, targetDisp.height * 2),
                        maxDim: clampedDim
                    )
                    cfg.width = max(2, sw & ~1)
                    cfg.height = max(2, sh & ~1)
                }
                cfg.minimumFrameInterval = CMTime(value: 1, timescale: CMTimeScale(max(1, Int(clampedFps.rounded()))))
                cfg.queueDepth = 3
                cfg.pixelFormat = kCVPixelFormatType_32BGRA
                cfg.showsCursor = true
                do {
                    try await scStream.updateContentFilter(filter)
                    try await scStream.updateConfiguration(cfg)
                    appliedFilter = filter
                    appliedCfg = cfg
                    break
                } catch {
                    try? await Task.sleep(nanoseconds: 150_000_000)
                }
            }
            // Fallback for 100% static windows that don't repaint within 140ms of hot-switch.
            if let f = appliedFilter, let c = appliedCfg {
                try? await Task.sleep(nanoseconds: 140_000_000)
                self.stateLock.lock()
                let needSnapshot = (self.hotSwitchGen == myGen && !self.emittedAny)
                self.stateLock.unlock()
                if needSnapshot, let img = try? await SCScreenshotManager.captureImage(contentFilter: f, configuration: c) {
                    if let enc = self.h264Encoder {
                        if let pb = enc.encodeCGImage(img, forceKey: true) {
                            self.stateLock.lock()
                            if self.hotSwitchGen == myGen {
                                self.lastPixelBuffer = pb
                            }
                            self.stateLock.unlock()
                        }
                    } else if let jpg = encodeJPEG(img, maxDim: clampedDim, quality: clampedQ) {
                        self.emitIfChanged(jpg)
                    }
                }
            }
        }
    }

    private func startStdinControlReader() {
        let thread = Thread { [weak self] in
            while let line = readLine(strippingNewline: true) {
                guard let self else { return }
                let trimmed = line.trimmingCharacters(in: .whitespacesAndNewlines)
                if trimmed == "K" {
                    self.h264Encoder?.requestKeyframe(flush: true)
                    self.sampleQueue.async { [weak self] in
                        guard let self, let enc = self.h264Encoder else { return }
                        self.stateLock.lock()
                        let latest = self.lastPixelBuffer
                        self.stateLock.unlock()
                        if let latest {
                            enc.encode(latest, forceKey: true, flush: true)
                        }
                    }
                } else if trimmed.hasPrefix("B ") {
                    let valStr = String(trimmed.dropFirst(2)).trimmingCharacters(in: .whitespaces)
                    if let kbps = Int(valStr) {
                        self.h264Encoder?.updateBitrate(kbps)
                    }
                } else if trimmed.hasPrefix("F ") {
                    let valStr = String(trimmed.dropFirst(2)).trimmingCharacters(in: .whitespaces)
                    if let rawFps = Double(valStr) {
                        let clamped = max(1.0, min(60.0, rawFps))
                        self.stateLock.lock()
                        self.minEmitInterval = 1.0 / clamped
                        self.stateLock.unlock()
                        self.h264Encoder?.updateFps(clamped)
                    }
                } else if trimmed.hasPrefix("S ") {
                    // Format: S <mode> <displayId> <windowId> <maxDim> <fps> <bitrateKbps> <quality>
                    let parts = trimmed.split(separator: " ")
                    if parts.count >= 8 {
                        let m = String(parts[1]).lowercased() == "window" ? "window" : "desktop"
                        let did = CGDirectDisplayID(UInt32(parts[2]) ?? CGMainDisplayID())
                        let wid = CGWindowID(UInt32(parts[3]) ?? 0)
                        let md = Int(parts[4]) ?? 1440
                        let fp = Double(parts[5]) ?? 20.0
                        let br = Int(parts[6]) ?? 1800
                        let q = Double(parts[7]) ?? 0.60
                        self.performHotSwitch(mode: m, displayId: did, windowId: wid, maxDim: md, fps: fp, bitrateKbps: br, quality: q)
                    }
                }
            }
        }
        thread.name = "veeco.stream.ctrl"
        thread.start()
    }

    func run() -> Bool {
        startStdinControlReader()

        // Emit Frame #1 immediately so static screens appear in <100ms.
        let cache = self.contentCache
        if let cg = captureFrame(mode: opts.mode, displayId: opts.displayId, windowId: opts.windowId, maxDim: opts.maxDim, contentCache: cache) {
            if let enc = h264Encoder {
                if let pb = enc.encodeCGImage(cg, forceKey: true) {
                    stateLock.lock()
                    lastPixelBuffer = pb
                    stateLock.unlock()
                }
            } else if let jpg = encodeJPEG(cg, maxDim: opts.maxDim, quality: opts.quality) {
                emitIfChanged(jpg)
            }
        }

        let startSem = DispatchSemaphore(value: 0)
        var started = false
        Task.detached { [weak self] in
            guard let self else { startSem.signal(); return }
            let maxAttempts = (self.opts.mode == "window") ? 3 : 1
            for attempt in 0..<maxAttempts {
                do {
                    guard let content = await cache.get(forceRefresh: attempt > 0) else {
                        if attempt + 1 < maxAttempts {
                            try? await Task.sleep(nanoseconds: 180_000_000)
                            continue
                        }
                        break
                    }
                    let filter: SCContentFilter
                    let cfg = SCStreamConfiguration()
                    if self.opts.mode == "window", self.opts.windowId > 0 {
                        let targetWin = content.windows.first(where: { $0.windowID == self.opts.windowId })
                        guard let win = targetWin else {
                            if attempt + 1 < maxAttempts {
                                try? await Task.sleep(nanoseconds: 180_000_000)
                                continue
                            }
                            break
                        }
                        filter = SCContentFilter(desktopIndependentWindow: win)
                        let (sw, sh) = scaledDimensions(
                            width: max(2, Int(win.frame.width * 2)),
                            height: max(2, Int(win.frame.height * 2)),
                            maxDim: self.opts.maxDim
                        )
                        cfg.width = max(2, sw & ~1)
                        cfg.height = max(2, sh & ~1)
                    } else {
                        let targetDisp = content.displays.first(where: { $0.displayID == self.opts.displayId }) ?? content.displays.first
                        guard let disp = targetDisp else {
                            break
                        }
                        filter = SCContentFilter(display: disp, excludingWindows: [])
                        let (sw, sh) = scaledDimensions(
                            width: max(2, disp.width * 2),
                            height: max(2, disp.height * 2),
                            maxDim: self.opts.maxDim
                        )
                        cfg.width = max(2, sw & ~1)
                        cfg.height = max(2, sh & ~1)
                    }
                    cfg.minimumFrameInterval = CMTime(value: 1, timescale: CMTimeScale(max(1, Int(self.opts.fps.rounded()))))
                    cfg.queueDepth = 3
                    cfg.pixelFormat = kCVPixelFormatType_32BGRA
                    cfg.showsCursor = true

                    let scStream = SCStream(filter: filter, configuration: cfg, delegate: self)
                    try scStream.addStreamOutput(self, type: .screen, sampleHandlerQueue: self.sampleQueue)
                    try await scStream.startCapture()
                    self.stream = scStream
                    started = true
                    break
                } catch {
                    started = false
                    if attempt + 1 < maxAttempts {
                        try? await Task.sleep(nanoseconds: 180_000_000)
                    }
                }
            }
            startSem.signal()
        }
        _ = startSem.wait(timeout: .now() + 3.5)
        guard started else {
            h264Encoder?.invalidate()
            return false
        }
        stopSem.wait()
        h264Encoder?.invalidate()
        return !failed
    }

    private func encodeAndEmit(_ pb: CVPixelBuffer) {
        stateLock.lock()
        lastPixelBuffer = pb
        stateLock.unlock()
        if let enc = h264Encoder {
            enc.encode(pb)
            return
        }
        autoreleasepool {
            let ciImg = CIImage(cvImageBuffer: pb)
            if let jpg = ciContext.jpegRepresentation(of: ciImg, colorSpace: colorSpace, options: jpegOpts) {
                emitIfChanged(jpg)
            }
        }
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer sampleBuffer: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .screen else { return }
        if let att = CMSampleBufferGetSampleAttachmentsArray(sampleBuffer, createIfNecessary: false) as? [[SCStreamFrameInfo: Any]],
           let raw = att.first?[.status] as? Int,
           let st = SCFrameStatus(rawValue: raw), st != .complete {
            return
        }
        guard let pb = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }
        let now = CFAbsoluteTimeGetCurrent()
        stateLock.lock()
        let elapsed = now - lastEmitTime
        let tooSoon = emittedAny && elapsed < minEmitInterval
        stateLock.unlock()
        if tooSoon {
            // Guaranteed trailing-frame flush: keep the latest pixel buffer so when
            // SCStream transitions to .idle after a scroll/click burst, the final state is sent.
            pendingPixelBuffer = pb
            if !trailingFlushScheduled {
                trailingFlushScheduled = true
                let delay = max(0.008, minEmitInterval - elapsed)
                sampleQueue.asyncAfter(deadline: .now() + delay) { [weak self] in
                    guard let self else { return }
                    self.trailingFlushScheduled = false
                    guard let latest = self.pendingPixelBuffer else { return }
                    self.pendingPixelBuffer = nil
                    self.encodeAndEmit(latest)
                }
            }
            return
        }
        pendingPixelBuffer = nil
        encodeAndEmit(pb)
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        failed = true
        stopSem.signal()
    }
}

func runStreamPollingFallback(opts: StreamOptions, out: FileHandle) {
    let interval = 1.0 / opts.fps
    var cacheObj: Any? = nil
    if #available(macOS 14.0, *) {
        cacheObj = ShareableContentCache()
    }
    var lastFrameHash: Int = 0
    var lastFrameSize: Int = 0
    var lastEmitTime: CFAbsoluteTime = 0
    var emittedAny = false

    while true {
        let t0 = CFAbsoluteTimeGetCurrent()
        if let cg = captureFrame(mode: opts.mode, displayId: opts.displayId, windowId: opts.windowId, maxDim: opts.maxDim, contentCache: cacheObj),
           let jpg = encodeJPEG(cg, maxDim: opts.maxDim, quality: opts.quality) {
            let now = CFAbsoluteTimeGetCurrent()
            let h = frameFingerprint(jpg)
            let unchanged = emittedAny && h == lastFrameHash && jpg.count == lastFrameSize && (now - lastEmitTime) < 1.0
            if !unchanged {
                writeLengthPrefixedFrame(jpg, to: out)
                lastFrameHash = h
                lastFrameSize = jpg.count
                lastEmitTime = now
                emittedAny = true
            }
        }
        let elapsed = CFAbsoluteTimeGetCurrent() - t0
        let wait = interval - elapsed
        if wait > 0.004 {
            Thread.sleep(forTimeInterval: wait)
        }
    }
}

func runStream(args: [String]) {
    let opts = parseStreamOptions(args)
    let out = FileHandle.standardOutput
    if #available(macOS 14.0, *) {
        let runner = PersistentSCStreamRunner(opts: opts, out: out)
        if runner.run() {
            return
        }
    }
    runStreamPollingFallback(opts: opts, out: out)
}

func emitJson(_ obj: [String: Any]) {
    if let data = try? JSONSerialization.data(withJSONObject: obj, options: []) {
        FileHandle.standardOutput.write(data)
        FileHandle.standardOutput.write(Data([0x0a]))
    }
}

func keyCode(for name: String) -> CGKeyCode? {
    switch name.lowercased() {
    // Control / navigation
    case "enter", "return": return 36
    case "tab": return 48
    case "space": return 49
    case "escape", "esc": return 53
    case "backspace", "delete": return 51
    case "forward_delete", "del": return 117
    case "up": return 126
    case "down": return 125
    case "left": return 123
    case "right": return 124
    case "home": return 115
    case "end": return 119
    case "page_up", "pageup": return 116
    case "page_down", "pagedown": return 121
    // Letters (US ANSI)
    case "a": return 0
    case "s": return 1
    case "d": return 2
    case "f": return 3
    case "h": return 4
    case "g": return 5
    case "z": return 6
    case "x": return 7
    case "c": return 8
    case "v": return 9
    case "b": return 11
    case "q": return 12
    case "w": return 13
    case "e": return 14
    case "r": return 15
    case "y": return 16
    case "t": return 17
    case "o": return 31
    case "u": return 32
    case "i": return 34
    case "p": return 35
    case "l": return 37
    case "j": return 38
    case "k": return 40
    case "n": return 45
    case "m": return 46
    // Digits
    case "1": return 18
    case "2": return 19
    case "3": return 20
    case "4": return 21
    case "6": return 22
    case "5": return 23
    case "9": return 25
    case "7": return 26
    case "8": return 28
    case "0": return 29
    // Punctuation
    case "=": return 24
    case "-": return 27
    case "]": return 30
    case "[": return 33
    case "'": return 39
    case ";": return 41
    case "\\": return 42
    case ",": return 43
    case "/": return 44
    case ".": return 47
    case "`": return 50
    default: return nil
    }
}

func detectFocusedTextInput() -> (focused: Bool, secure: Bool, role: String, pos: CGPoint, size: CGSize) {
    let sysSecure = IsSecureEventInputEnabled()
    var focused: CFTypeRef?
    if let frontPid = NSWorkspace.shared.frontmostApplication?.processIdentifier, frontPid > 0 {
        let axApp = AXUIElementCreateApplication(frontPid)
        // Enable lazy accessibility tree in Electron / Chromium apps (Feishu, Chrome, Cursor, etc.).
        _ = AXUIElementSetAttributeValue(axApp, "AXManualAccessibility" as CFString, kCFBooleanTrue)
        let err = AXUIElementCopyAttributeValue(axApp, kAXFocusedUIElementAttribute as CFString, &focused)
        if err != .success || focused == nil {
            focused = nil
        }
    }
    if focused == nil {
        let sys = AXUIElementCreateSystemWide()
        _ = AXUIElementCopyAttributeValue(sys, kAXFocusedUIElementAttribute as CFString, &focused)
    }
    guard let el = focused else {
        // Never force-open the mobile keyboard when no actual text element has AX focus
        // (e.g. Terminal Secure Keyboard Entry keeps IsSecureEventInputEnabled() == true globally).
        return (false, sysSecure, "", .zero, .zero)
    }
    let axEl = el as! AXUIElement
    var roleRef: CFTypeRef?
    var subroleRef: CFTypeRef?
    var editableRef: CFTypeRef?
    var posRef: CFTypeRef?
    var sizeRef: CFTypeRef?
    AXUIElementCopyAttributeValue(axEl, kAXRoleAttribute as CFString, &roleRef)
    AXUIElementCopyAttributeValue(axEl, kAXSubroleAttribute as CFString, &subroleRef)
    AXUIElementCopyAttributeValue(axEl, "AXEditable" as CFString, &editableRef)
    AXUIElementCopyAttributeValue(axEl, kAXPositionAttribute as CFString, &posRef)
    AXUIElementCopyAttributeValue(axEl, kAXSizeAttribute as CFString, &sizeRef)
    var pt = CGPoint.zero
    var sz = CGSize.zero
    if let pv = posRef { AXValueGetValue(pv as! AXValue, .cgPoint, &pt) }
    if let sv = sizeRef { AXValueGetValue(sv as! AXValue, .cgSize, &sz) }
    let roleStr = (roleRef as? String) ?? ""
    let subroleStr = (subroleRef as? String) ?? ""
    let editableBool = (editableRef as? Bool) ?? ((editableRef as? NSNumber)?.boolValue ?? false)
    var valueSettable = DarwinBoolean(false)
    _ = AXUIElementIsAttributeSettable(axEl, kAXValueAttribute as CFString, &valueSettable)
    let textRoles: Set<String> = ["AXTextField", "AXTextArea", "AXSearchField", "AXComboBox"]
    let isSecure = sysSecure && (textRoles.contains(roleStr) || subroleStr == "AXSecureTextField" || editableBool)
        || subroleStr == "AXSecureTextField"
    let isInput = isSecure
        || textRoles.contains(roleStr)
        || editableBool
    return (isInput, isSecure, roleStr, pt, sz)
}

private let VEECO_SYNTHETIC_EVENT_TAG: Int64 = 0x56454543  // "VEEC"

@inline(__always)
func postSyntheticEvent(_ ev: CGEvent?) {
    guard let ev = ev else { return }
    ev.setIntegerValueField(.eventSourceUserData, value: VEECO_SYNTHETIC_EVENT_TAG)
    ev.post(tap: .cghidEventTap)
}

func releaseAllModifiersAndButtons(evSrc: CGEventSource? = CGEventSource(stateID: .privateState)) {
    guard AXIsProcessTrusted() else { return }
    for code: CGKeyCode in [54, 55, 56, 58, 59, 60, 61, 62] {
        postSyntheticEvent(CGEvent(keyboardEventSource: evSrc, virtualKey: code, keyDown: false))
    }
    let loc = CGEvent(source: evSrc)?.location ?? .zero
    postSyntheticEvent(CGEvent(mouseEventSource: evSrc, mouseType: .leftMouseUp, mouseCursorPosition: loc, mouseButton: .left))
}

final class DirtyInputTracker {
    private let lock = NSLock()
    private var dirty: Bool = false
    private var lastDirtyTs: CFAbsoluteTime = 0

    func markDirty() {
        lock.lock()
        dirty = true
        lastDirtyTs = CFAbsoluteTimeGetCurrent()
        lock.unlock()
    }

    func clear() {
        lock.lock()
        dirty = false
        lastDirtyTs = 0
        lock.unlock()
    }

    func shouldAutoRelease(timeoutSec: Double) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        guard dirty && lastDirtyTs > 0 else { return false }
        if (CFAbsoluteTimeGetCurrent() - lastDirtyTs) > timeoutSec {
            dirty = false
            lastDirtyTs = 0
            return true
        }
        return false
    }

    func consumeDirty() -> Bool {
        lock.lock()
        defer { lock.unlock() }
        guard dirty else { return false }
        dirty = false
        lastDirtyTs = 0
        return true
    }
}

final class PhysicalHidMonitor {
    private let lock = NSLock()
    private var thread: Thread?
    private var runLoop: CFRunLoop?
    fileprivate var eventTap: CFMachPort?
    private var tapSource: CFRunLoopSource?
    private var started: Bool = false
    private var stopped: Bool = false
    private var tapActive: Bool = false
    private var lastPhysicalInputTs: CFAbsoluteTime = 0
    private var lastPhysicalPt: CGPoint? = nil
    private var lastPhysicalEscTs: CFAbsoluteTime = 0
    private var physicalEscCount: Int = 0

    func start() {
        lock.lock()
        guard !started && !stopped else {
            lock.unlock()
            return
        }
        started = true
        lock.unlock()

        let t = Thread { [weak self] in
            self?.runTapLoop()
        }
        t.name = "veeco-physical-hid-tap"
        t.qualityOfService = .userInteractive
        lock.lock()
        thread = t
        lock.unlock()
        t.start()
    }

    private func runTapLoop() {
        let mask: CGEventMask =
            (1 << CGEventType.keyDown.rawValue) |
            (1 << CGEventType.leftMouseDown.rawValue) |
            (1 << CGEventType.rightMouseDown.rawValue) |
            (1 << CGEventType.otherMouseDown.rawValue) |
            (1 << CGEventType.mouseMoved.rawValue) |
            (1 << CGEventType.leftMouseDragged.rawValue) |
            (1 << CGEventType.scrollWheel.rawValue)

        let refcon = Unmanaged.passUnretained(self).toOpaque()
        let callback: CGEventTapCallBack = { _, type, event, userInfo in
            guard let userInfo = userInfo else {
                return Unmanaged.passUnretained(event)
            }
            let monitor = Unmanaged<PhysicalHidMonitor>.fromOpaque(userInfo).takeUnretainedValue()
            monitor.handleEvent(type: type, event: event)
            return Unmanaged.passUnretained(event)
        }

        guard let tap = CGEvent.tapCreate(
            tap: .cgSessionEventTap,
            place: .headInsertEventTap,
            options: .listenOnly,
            eventsOfInterest: mask,
            callback: callback,
            userInfo: refcon
        ) else {
            lock.lock()
            tapActive = false
            lock.unlock()
            return
        }

        guard let src = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, tap, 0) else {
            CFMachPortInvalidate(tap)
            lock.lock()
            tapActive = false
            lock.unlock()
            return
        }

        let rl = CFRunLoopGetCurrent()
        lock.lock()
        if stopped {
            lock.unlock()
            CFMachPortInvalidate(tap)
            return
        }
        eventTap = tap
        tapSource = src
        runLoop = rl
        tapActive = true
        lock.unlock()

        CFRunLoopAddSource(rl, src, .commonModes)
        CGEvent.tapEnable(tap: tap, enable: true)
        CFRunLoopRun()

        CGEvent.tapEnable(tap: tap, enable: false)
        CFRunLoopRemoveSource(rl, src, .commonModes)
        CFMachPortInvalidate(tap)
        lock.lock()
        tapActive = false
        eventTap = nil
        tapSource = nil
        runLoop = nil
        lock.unlock()
    }

    private func handleEvent(type: CGEventType, event: CGEvent) {
        if type == .tapDisabledByTimeout || type == .tapDisabledByUserInput {
            lock.lock()
            let tap = eventTap
            lock.unlock()
            if let tap = tap {
                CGEvent.tapEnable(tap: tap, enable: true)
            }
            return
        }
        // Filter out all synthetic events (Veeco-tagged and any process-injected CGEvent).
        if event.getIntegerValueField(.eventSourceUserData) == VEECO_SYNTHETIC_EVENT_TAG {
            return
        }
        if event.getIntegerValueField(.eventSourceUnixProcessID) > 0 {
            return
        }

        let now = CFAbsoluteTimeGetCurrent()
        lock.lock()
        defer { lock.unlock() }
        switch type {
        case .mouseMoved:
            let cur = event.location
            if let prev = lastPhysicalPt {
                if hypot(cur.x - prev.x, cur.y - prev.y) > 28.0 {
                    lastPhysicalPt = cur
                    lastPhysicalInputTs = now
                }
            } else {
                lastPhysicalPt = cur
            }
        case .leftMouseDown, .rightMouseDown, .otherMouseDown, .leftMouseDragged, .scrollWheel:
            lastPhysicalPt = event.location
            lastPhysicalInputTs = now
        case .keyDown:
            lastPhysicalInputTs = now
            let keycode = event.getIntegerValueField(.keyboardEventKeycode)
            if keycode == 53 && event.flags.intersection([.maskCommand, .maskAlternate, .maskControl]).isEmpty {
                lastPhysicalEscTs = now
                physicalEscCount += 1
            }
        default:
            break
        }
    }

    func snapshot() -> (tapActive: Bool, physicalIdleMs: Int, physicalEscTs: Double, physicalEscCount: Int) {
        lock.lock()
        defer { lock.unlock() }
        let idleMs: Int
        if tapActive && lastPhysicalInputTs > 0 {
            idleMs = max(0, Int((CFAbsoluteTimeGetCurrent() - lastPhysicalInputTs) * 1000.0))
        } else {
            idleMs = 999_999
        }
        return (tapActive, idleMs, lastPhysicalEscTs, physicalEscCount)
    }

    func stop() {
        lock.lock()
        stopped = true
        let rl = runLoop
        let tap = eventTap
        lock.unlock()
        if let tap = tap {
            CGEvent.tapEnable(tap: tap, enable: false)
        }
        if let rl = rl {
            CFRunLoopStop(rl)
        }
    }
}

struct LocalYieldState {
    var lastSyntheticTs: CFAbsoluteTime = 0
    var lastSyntheticPt: CGPoint? = nil
    var yieldUntil: CFAbsoluteTime = 0
    var hasDirtyInput: Bool = false
}

func executeInputObject(
    _ obj: [String: Any],
    cachedFocus: inout (wid: CGWindowID, ts: CFAbsoluteTime),
    yieldState: inout LocalYieldState,
    monitor: PhysicalHidMonitor? = nil,
    dirtyTracker: DirtyInputTracker? = nil
) -> [String: Any] {
    let kind = ((obj["kind"] as? String) ?? "").lowercased()
    if kind == "hid_status" || kind == "last_hid_idle_ms" {
        let snap = monitor?.snapshot() ?? (tapActive: false, physicalIdleMs: currentHidIdleMs(), physicalEscTs: 0.0, physicalEscCount: 0)
        return [
            "ok": true,
            "hid_idle_ms": currentHidIdleMs(),
            "physical_idle_ms": snap.tapActive ? snap.physicalIdleMs : currentHidIdleMs(),
            "tap_active": snap.tapActive,
            "physical_esc_ts": snap.physicalEscTs,
            "physical_esc_count": snap.physicalEscCount,
            "secure_input": IsSecureEventInputEnabled(),
        ]
    }
    if kind == "locate_input" {
        let info = detectFocusedTextInput()
        if !info.role.isEmpty || info.focused {
            return [
                "ok": true,
                "role": info.role,
                "focused_input": info.focused,
                "secure_field": info.secure,
                "x": info.pos.x,
                "y": info.pos.y,
                "w": info.size.width,
                "h": info.size.height,
            ]
        }
        return ["ok": false, "error": "no_focused_element", "focused_input": false, "secure_field": false]
    }
    guard AXIsProcessTrusted() else {
        return ["ok": false, "error": "accessibility_permission_required"]
    }

    let yieldCheckKinds: Set<String> = [
        "move", "click", "double_click", "right_click", "mouse_down", "mouse_drag",
        "mouse_up", "drag", "scroll", "type_atomic", "secret_type", "key", "hotkey",
    ]
    let yieldEnabled = (obj["local_yield_enabled"] as? Bool) ?? false
    let forceTakeover = (obj["force_takeover"] as? Bool) ?? false
    if yieldCheckKinds.contains(kind) {
        if forceTakeover {
            yieldState.yieldUntil = 0
        } else if yieldEnabled {
            let now = CFAbsoluteTimeGetCurrent()
            let triggered: Bool
            if let snap = monitor?.snapshot(), snap.tapActive {
                triggered = snap.physicalIdleMs < 600
            } else {
                let idleMs = currentHidIdleMs()
                let caseA = idleMs < 600 && (now - yieldState.lastSyntheticTs) > 0.65
                var caseB = false
                if let lastPt = yieldState.lastSyntheticPt,
                   (now - yieldState.lastSyntheticTs) < 2.5,
                   idleMs < 450,
                   let curPt = CGEvent(source: nil)?.location {
                    let dist = hypot(curPt.x - lastPt.x, curPt.y - lastPt.y)
                    caseB = dist > 28.0
                }
                triggered = caseA || caseB
            }
            if triggered {
                yieldState.yieldUntil = max(yieldState.yieldUntil, now + 3.0)
            }
            if now < yieldState.yieldUntil {
                return [
                    "ok": true,
                    "kind": kind,
                    "yielded": true,
                    "reason": "local_user_active",
                    "retry_after_ms": Int((yieldState.yieldUntil - now) * 1000.0),
                ]
            }
        }
    }

    func markSynthetic(point: CGPoint? = nil, dirty: Bool = false) {
        yieldState.lastSyntheticTs = CFAbsoluteTimeGetCurrent()
        if let p = point {
            yieldState.lastSyntheticPt = CGEvent(source: nil)?.location ?? p
        }
        if dirty {
            yieldState.hasDirtyInput = true
            dirtyTracker?.markDirty()
        }
    }

    let mode = ((obj["mode"] as? String) ?? "desktop").lowercased()
    let rawDisp = (obj["display_id"] as? String) ?? String((obj["display_id"] as? Int) ?? 0)
    let rawWin = (obj["window_id"] as? String) ?? String((obj["window_id"] as? Int) ?? 0)
    let dispId = CGDirectDisplayID(UInt32(rawDisp) ?? 0)
    let winId = CGWindowID(UInt32(rawWin) ?? 0)

    var targetBounds: CGRect = {
        if mode == "window", winId > 0, let wb = windowBounds(for: winId) {
            return wb
        }
        if dispId > 0 {
            let db = CGDisplayBounds(dispId)
            if db.width > 1 && db.height > 1 { return db }
        }
        return CGDisplayBounds(CGMainDisplayID())
    }()

    func parseDouble(_ v: Any?) -> Double? {
        if let d = v as? Double { return d }
        if let n = v as? NSNumber { return n.doubleValue }
        if let s = v as? String { return Double(s) }
        return nil
    }

    func resolvePoint(_ ox: Any?, _ oy: Any?) -> CGPoint {
        let nx = parseDouble(ox) ?? 0.0
        let ny = parseDouble(oy) ?? 0.0
        if nx >= 0.0 && nx <= 1.0 && ny >= 0.0 && ny <= 1.0 {
            return CGPoint(
                x: targetBounds.origin.x + nx * targetBounds.width,
                y: targetBounds.origin.y + ny * targetBounds.height
            )
        }
        return CGPoint(x: nx, y: ny)
    }

    if kind == "focus_window" {
        let ok = ensureWindowFrontmost(winId)
        if ok {
            cachedFocus = (wid: winId, ts: CFAbsoluteTimeGetCurrent())
        }
        return ["ok": ok, "kind": kind, "window_id": Int(winId)]
    }

    let interactiveKinds: Set<String> = [
        "click", "double_click", "right_click", "mouse_down", "drag",
        "scroll", "type_atomic", "secret_type", "key", "hotkey"
    ]
    let burstCacheKinds: Set<String> = ["scroll", "mouse_drag", "mouse_up", "move"]
    if mode == "window", winId > 0, interactiveKinds.contains(kind) {
        let nowTs = CFAbsoluteTimeGetCurrent()
        let focusIsFresh = burstCacheKinds.contains(kind)
            && cachedFocus.wid == winId
            && (nowTs - cachedFocus.ts) < 1.2
        if !focusIsFresh {
            if ensureWindowFrontmost(winId) {
                cachedFocus = (wid: winId, ts: nowTs)
            }
        }
        if let wb = windowBounds(for: winId) {
            targetBounds = wb
        }
    }

    let evSrc = CGEventSource(stateID: .privateState)
    switch kind {
    case "move":
        let pt = resolvePoint(obj["x"], obj["y"])
        postSyntheticEvent(CGEvent(mouseEventSource: evSrc, mouseType: .mouseMoved, mouseCursorPosition: pt, mouseButton: .left))
        markSynthetic(point: pt)
        return ["ok": true, "kind": kind]
    case "click", "double_click", "right_click":
        let pt = resolvePoint(obj["x"], obj["y"])
        let btn: CGMouseButton = (kind == "right_click") ? .right : .left
        let downType: CGEventType = (kind == "right_click") ? .rightMouseDown : .leftMouseDown
        let upType: CGEventType = (kind == "right_click") ? .rightMouseUp : .leftMouseUp
        let taps = (kind == "double_click") ? 2 : 1
        postSyntheticEvent(CGEvent(mouseEventSource: evSrc, mouseType: .mouseMoved, mouseCursorPosition: pt, mouseButton: btn))
        Thread.sleep(forTimeInterval: 0.008)
        for c in 1...taps {
            let down = CGEvent(mouseEventSource: evSrc, mouseType: downType, mouseCursorPosition: pt, mouseButton: btn)
            let up = CGEvent(mouseEventSource: evSrc, mouseType: upType, mouseCursorPosition: pt, mouseButton: btn)
            down?.setIntegerValueField(.mouseEventClickState, value: Int64(c))
            up?.setIntegerValueField(.mouseEventClickState, value: Int64(c))
            postSyntheticEvent(down)
            Thread.sleep(forTimeInterval: 0.010)
            postSyntheticEvent(up)
            if c < taps { Thread.sleep(forTimeInterval: 0.020) }
        }
        markSynthetic(point: pt)
        if kind != "right_click" {
            Thread.sleep(forTimeInterval: 0.035)
            let focusInfo = detectFocusedTextInput()
            return [
                "ok": true,
                "kind": kind,
                "px": Int(pt.x),
                "py": Int(pt.y),
                "focused_input": focusInfo.focused,
                "secure_field": focusInfo.secure,
                "focused_role": focusInfo.role,
            ]
        }
        return ["ok": true, "kind": kind, "px": Int(pt.x), "py": Int(pt.y)]
    case "mouse_down":
        let pt = resolvePoint(obj["x"], obj["y"])
        postSyntheticEvent(CGEvent(mouseEventSource: evSrc, mouseType: .mouseMoved, mouseCursorPosition: pt, mouseButton: .left))
        Thread.sleep(forTimeInterval: 0.004)
        let ev = CGEvent(mouseEventSource: evSrc, mouseType: .leftMouseDown, mouseCursorPosition: pt, mouseButton: .left)
        ev?.setIntegerValueField(.mouseEventClickState, value: 1)
        postSyntheticEvent(ev)
        markSynthetic(point: pt, dirty: true)
        return ["ok": true, "kind": kind]
    case "mouse_drag":
        let pt = resolvePoint(obj["x"], obj["y"])
        let ev = CGEvent(mouseEventSource: evSrc, mouseType: .leftMouseDragged, mouseCursorPosition: pt, mouseButton: .left)
        ev?.setIntegerValueField(.mouseEventClickState, value: 1)
        postSyntheticEvent(ev)
        markSynthetic(point: pt, dirty: true)
        return ["ok": true, "kind": kind]
    case "mouse_up":
        let pt = resolvePoint(obj["x"], obj["y"])
        let ev = CGEvent(mouseEventSource: evSrc, mouseType: .leftMouseUp, mouseCursorPosition: pt, mouseButton: .left)
        ev?.setIntegerValueField(.mouseEventClickState, value: 1)
        postSyntheticEvent(ev)
        markSynthetic(point: pt)
        yieldState.hasDirtyInput = false
        dirtyTracker?.clear()
        return ["ok": true, "kind": kind]
    case "drag":
        let startPt = resolvePoint(obj["from_x"] ?? obj["x"], obj["from_y"] ?? obj["y"])
        let endPt = resolvePoint(obj["to_x"] ?? obj["x"], obj["to_y"] ?? obj["y"])
        markSynthetic(point: startPt, dirty: true)
        postSyntheticEvent(CGEvent(mouseEventSource: evSrc, mouseType: .mouseMoved, mouseCursorPosition: startPt, mouseButton: .left))
        postSyntheticEvent(CGEvent(mouseEventSource: evSrc, mouseType: .leftMouseDown, mouseCursorPosition: startPt, mouseButton: .left))
        let steps = 6
        for s in 1...steps {
            let t = Double(s) / Double(steps)
            let p = CGPoint(x: startPt.x + (endPt.x - startPt.x) * t, y: startPt.y + (endPt.y - startPt.y) * t)
            postSyntheticEvent(CGEvent(mouseEventSource: evSrc, mouseType: .leftMouseDragged, mouseCursorPosition: p, mouseButton: .left))
            Thread.sleep(forTimeInterval: 0.012)
        }
        postSyntheticEvent(CGEvent(mouseEventSource: evSrc, mouseType: .leftMouseUp, mouseCursorPosition: endPt, mouseButton: .left))
        markSynthetic(point: endPt)
        yieldState.hasDirtyInput = false
        dirtyTracker?.clear()
        return ["ok": true, "kind": kind]
    case "scroll":
        let pt: CGPoint = (obj["x"] != nil && obj["y"] != nil)
            ? resolvePoint(obj["x"], obj["y"])
            : CGPoint(x: targetBounds.midX, y: targetBounds.midY)
        postSyntheticEvent(CGEvent(mouseEventSource: evSrc, mouseType: .mouseMoved, mouseCursorPosition: pt, mouseButton: .left))
        Thread.sleep(forTimeInterval: 0.004)
        let dy = Int32(parseDouble(obj["dy"]) ?? 0.0)
        let dx = Int32(parseDouble(obj["dx"]) ?? 0.0)
        if let ev = CGEvent(scrollWheelEvent2Source: evSrc, units: .pixel, wheelCount: 2, wheel1: dy, wheel2: dx, wheel3: 0) {
            ev.location = pt
            ev.setIntegerValueField(.scrollWheelEventIsContinuous, value: 1)
            ev.setIntegerValueField(.scrollWheelEventPointDeltaAxis1, value: Int64(dy))
            ev.setIntegerValueField(.scrollWheelEventPointDeltaAxis2, value: Int64(dx))
            ev.setIntegerValueField(.scrollWheelEventFixedPtDeltaAxis1, value: Int64(dy) << 16)
            ev.setIntegerValueField(.scrollWheelEventFixedPtDeltaAxis2, value: Int64(dx) << 16)
            let lineY: Int64 = dy == 0 ? 0 : (dy > 0 ? max(1, Int64(dy / 10)) : min(-1, Int64(dy / 10)))
            let lineX: Int64 = dx == 0 ? 0 : (dx > 0 ? max(1, Int64(dx / 10)) : min(-1, Int64(dx / 10)))
            ev.setIntegerValueField(.scrollWheelEventDeltaAxis1, value: lineY)
            ev.setIntegerValueField(.scrollWheelEventDeltaAxis2, value: lineX)
            postSyntheticEvent(ev)
        }
        markSynthetic(point: pt)
        return ["ok": true, "kind": kind, "px": Int(pt.x), "py": Int(pt.y)]
    case "type_atomic", "secret_type":
        // Type Unicode directly via CGEvent keyboard events — never touches clipboard or logs text.
        let txt = (obj["text"] as? String) ?? ""
        let utf16 = Array(txt.utf16)
        let chunk = 16
        var idx = 0
        while idx < utf16.count {
            let end = min(utf16.count, idx + chunk)
            var slice = Array(utf16[idx..<end])
            let down = CGEvent(keyboardEventSource: evSrc, virtualKey: 0, keyDown: true)
            let up = CGEvent(keyboardEventSource: evSrc, virtualKey: 0, keyDown: false)
            down?.keyboardSetUnicodeString(stringLength: slice.count, unicodeString: &slice)
            up?.keyboardSetUnicodeString(stringLength: slice.count, unicodeString: &slice)
            postSyntheticEvent(down)
            postSyntheticEvent(up)
            idx = end
        }
        markSynthetic()
        return ["ok": true, "kind": kind, "len": utf16.count]
    case "key", "hotkey":
        let kname = (obj["key"] as? String) ?? ""
        let mods = (obj["modifiers"] as? [String]) ?? []
        var flags: CGEventFlags = []
        for m in mods {
            switch m.lowercased() {
            case "cmd", "command", "meta": flags.insert(.maskCommand)
            case "ctrl", "control": flags.insert(.maskControl)
            case "alt", "option": flags.insert(.maskAlternate)
            case "shift": flags.insert(.maskShift)
            default: break
            }
        }
        if let code = keyCode(for: kname) {
            markSynthetic(dirty: true)
            let down = CGEvent(keyboardEventSource: evSrc, virtualKey: code, keyDown: true)
            let up = CGEvent(keyboardEventSource: evSrc, virtualKey: code, keyDown: false)
            down?.flags = flags
            up?.flags = flags
            postSyntheticEvent(down)
            Thread.sleep(forTimeInterval: 0.008)
            postSyntheticEvent(up)
            markSynthetic()
            return ["ok": true, "kind": kind]
        } else if kname.count == 1 {
            markSynthetic(dirty: true)
            var u = Array(kname.utf16)
            let down = CGEvent(keyboardEventSource: evSrc, virtualKey: 0, keyDown: true)
            let up = CGEvent(keyboardEventSource: evSrc, virtualKey: 0, keyDown: false)
            down?.flags = flags
            up?.flags = flags
            down?.keyboardSetUnicodeString(stringLength: u.count, unicodeString: &u)
            up?.keyboardSetUnicodeString(stringLength: u.count, unicodeString: &u)
            postSyntheticEvent(down)
            Thread.sleep(forTimeInterval: 0.008)
            postSyntheticEvent(up)
            markSynthetic()
            return ["ok": true, "kind": kind]
        }
        return ["ok": false, "error": "unsupported_key"]
    case "release_modifiers":
        // Safety release of all modifier keys and any dangling left mouse button on pilot stop/expiry.
        releaseAllModifiersAndButtons(evSrc: evSrc)
        yieldState.hasDirtyInput = false
        dirtyTracker?.clear()
        return ["ok": true, "kind": kind]
    default:
        return ["ok": false, "error": "unsupported_kind"]
    }
}

func runInput(args: [String]) {
    let raw: Data
    if args.contains("--stdin") {
        raw = FileHandle.standardInput.readDataToEndOfFile()
    } else if let idx = args.firstIndex(of: "--json"), idx + 1 < args.count,
              let d = args[idx + 1].data(using: .utf8) {
        raw = d
    } else {
        emitJson(["ok": false, "error": "invalid_json"])
        return
    }
    guard let obj = try? JSONSerialization.jsonObject(with: raw) as? [String: Any] else {
        emitJson(["ok": false, "error": "invalid_json"])
        return
    }
    var cachedFocus: (wid: CGWindowID, ts: CFAbsoluteTime) = (0, 0)
    var yieldState = LocalYieldState()
    emitJson(executeInputObject(obj, cachedFocus: &cachedFocus, yieldState: &yieldState))
}

func runInputLoop() {
    var cachedFocus: (wid: CGWindowID, ts: CFAbsoluteTime) = (0, 0)
    var yieldState = LocalYieldState()
    let monitor = PhysicalHidMonitor()
    let dirtyTracker = DirtyInputTracker()
    monitor.start()

    let watchdogQueue = DispatchQueue(label: "veeco-input-watchdog")
    let watchdog = DispatchSource.makeTimerSource(queue: watchdogQueue)
    watchdog.schedule(deadline: .now() + 3.0, repeating: 3.0)
    watchdog.setEventHandler {
        if dirtyTracker.shouldAutoRelease(timeoutSec: 15.0) {
            releaseAllModifiersAndButtons()
        }
    }
    watchdog.resume()

    let cleanupOnceLock = NSLock()
    var cleanedUp = false
    func cleanup() {
        cleanupOnceLock.lock()
        let shouldRun = !cleanedUp
        cleanedUp = true
        cleanupOnceLock.unlock()
        guard shouldRun else { return }
        watchdog.cancel()
        if dirtyTracker.consumeDirty() {
            releaseAllModifiersAndButtons()
        }
        monitor.stop()
    }

    signal(SIGINT, SIG_IGN)
    signal(SIGTERM, SIG_IGN)
    let sigIntSrc = DispatchSource.makeSignalSource(signal: SIGINT, queue: watchdogQueue)
    sigIntSrc.setEventHandler {
        cleanup()
        exit(0)
    }
    sigIntSrc.resume()
    let sigTermSrc = DispatchSource.makeSignalSource(signal: SIGTERM, queue: watchdogQueue)
    sigTermSrc.setEventHandler {
        cleanup()
        exit(0)
    }
    sigTermSrc.resume()

    defer {
        sigIntSrc.cancel()
        sigTermSrc.cancel()
        cleanup()
        fflush(stdout)
    }

    while let line = readLine(strippingNewline: true) {
        autoreleasepool {
            guard !line.isEmpty,
                  let data = line.data(using: .utf8),
                  let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
                emitJson(["ok": false, "error": "invalid_json"])
                fflush(stdout)
                return
            }
            emitJson(executeInputObject(obj, cachedFocus: &cachedFocus, yieldState: &yieldState, monitor: monitor, dirtyTracker: dirtyTracker))
            fflush(stdout)
        }
    }
}

signal(SIGPIPE, SIG_IGN)
let argv = Array(CommandLine.arguments.dropFirst())
if argv.first == "preflight" {
    runPreflight()
} else if argv.first == "snapshot" {
    runSnapshot(args: Array(argv.dropFirst()))
} else if argv.first == "stream" {
    runStream(args: Array(argv.dropFirst()))
} else if argv.first == "input" {
    runInput(args: Array(argv.dropFirst()))
} else if argv.first == "input-loop" {
    runInputLoop()
} else {
    emitJson(["ok": false, "error": "usage: veeco-screen-helper preflight|snapshot|stream|input|input-loop"])
    exit(2)
}
