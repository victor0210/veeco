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
import Foundation
import ImageIO
import ScreenCaptureKit
import UniformTypeIdentifiers

struct PreflightPayload: Codable {
    var ok: Bool
    var screen_recording: Bool
    var accessibility: Bool
    var secure_input: Bool
    var hid_idle_ms: Int
    var codec_caps: [String]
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

func listWindows(limit: Int = 25) -> [[String: String]] {
    guard let info = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] else {
        return []
    }
    var out: [[String: String]] = []
    for w in info {
        let layer = (w[kCGWindowLayer as String] as? Int) ?? 0
        if layer != 0 { continue }
        let owner = (w[kCGWindowOwnerName as String] as? String) ?? ""
        let name = (w[kCGWindowName as String] as? String) ?? ""
        let wid = (w[kCGWindowNumber as String] as? Int) ?? 0
        if wid <= 0 || owner.isEmpty { continue }
        if owner == "Window Server" || owner == "Dock" || owner == "Control Center" { continue }
        let bounds = (w[kCGWindowBounds as String] as? [String: Any]) ?? [:]
        let bx = Int((bounds["X"] as? Double) ?? 0)
        let by = Int((bounds["Y"] as? Double) ?? 0)
        let bw = Int((bounds["Width"] as? Double) ?? 0)
        let bh = Int((bounds["Height"] as? Double) ?? 0)
        if bw < 120 || bh < 90 { continue }
        out.append([
            "id": String(wid),
            "owner": owner,
            "title": name.isEmpty ? owner : "\(owner) · \(name)",
            "x": String(bx),
            "y": String(by),
            "width": String(bw),
            "height": String(bh),
        ])
        if out.count >= limit { break }
    }
    return out
}

func windowBounds(for windowId: CGWindowID) -> CGRect? {
    guard windowId > 0 else { return nil }
    guard let info = CGWindowListCopyWindowInfo([.optionIncludingWindow], windowId) as? [[String: Any]],
          let w = info.first,
          let bounds = w[kCGWindowBounds as String] as? [String: Any] else {
        return nil
    }
    var rect = CGRect.zero
    if CGRectMakeWithDictionaryRepresentation(bounds as CFDictionary, &rect), rect.width > 1, rect.height > 1 {
        return rect
    }
    return nil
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
        guard let fresh = try? await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true) else {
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
        }
        let cache = (contentCache as? ShareableContentCache) ?? ShareableContentCache()
        let box = Box()
        let sem = DispatchSemaphore(value: 0)
        Task.detached {
            defer { sem.signal() }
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
                cfg.width = sw
                cfg.height = sh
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
                cfg.width = sw
                cfg.height = sh
            }
            cfg.showsCursor = true
            let img = try? await SCScreenshotManager.captureImage(contentFilter: filter, configuration: cfg)
            box.lock.lock()
            box.image = img
            box.lock.unlock()
        }
        _ = sem.wait(timeout: .now() + 2.5)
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
    let payload = PreflightPayload(
        ok: true,
        screen_recording: screenOk,
        accessibility: axOk,
        secure_input: secureInput,
        hid_idle_ms: currentHidIdleMs(),
        codec_caps: ["jpeg", "stream_bin"],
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
    var fps = 8.0
    var maxDim = 1440
    var quality = 0.72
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
        case "--fps": opts.fps = max(0.5, min(15.0, Double(next) ?? 8.0)); i += 2
        case "--max-dim": opts.maxDim = max(320, min(2560, Int(next) ?? 1440)); i += 2
        case "--quality": opts.quality = max(0.25, min(0.95, Double(next) ?? 0.72)); i += 2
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

func runStream(args: [String]) {
    let opts = parseStreamOptions(args)
    let interval = 1.0 / opts.fps
    let out = FileHandle.standardOutput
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
            // Fast lightweight content fingerprint (size + sampled bytes) for static-screen dedup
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
            let h = hasher.finalize()
            let unchanged = emittedAny && h == lastFrameHash && jpg.count == lastFrameSize && (now - lastEmitTime) < 1.0
            if !unchanged {
                var lenBE = UInt32(jpg.count).bigEndian
                let hdr = Data(bytes: &lenBE, count: 4)
                out.write(hdr)
                out.write(jpg)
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
    let kind = ((obj["kind"] as? String) ?? "").lowercased()
    if kind == "last_hid_idle_ms" {
        emitJson(["ok": true, "hid_idle_ms": currentHidIdleMs(), "secure_input": IsSecureEventInputEnabled()])
        return
    }
    if kind == "locate_input" {
        let sys = AXUIElementCreateSystemWide()
        var focused: CFTypeRef?
        let err = AXUIElementCopyAttributeValue(sys, kAXFocusedUIElementAttribute as CFString, &focused)
        if err == .success, let el = focused {
            let axEl = el as! AXUIElement
            var role: CFTypeRef?
            var pos: CFTypeRef?
            var size: CFTypeRef?
            AXUIElementCopyAttributeValue(axEl, kAXRoleAttribute as CFString, &role)
            AXUIElementCopyAttributeValue(axEl, kAXPositionAttribute as CFString, &pos)
            AXUIElementCopyAttributeValue(axEl, kAXSizeAttribute as CFString, &size)
            var pt = CGPoint.zero
            var sz = CGSize.zero
            if let pv = pos { AXValueGetValue(pv as! AXValue, .cgPoint, &pt) }
            if let sv = size { AXValueGetValue(sv as! AXValue, .cgSize, &sz) }
            emitJson(["ok": true, "role": (role as? String) ?? "", "x": pt.x, "y": pt.y, "w": sz.width, "h": sz.height])
        } else {
            emitJson(["ok": false, "error": "no_focused_element"])
        }
        return
    }
    guard AXIsProcessTrusted() else {
        emitJson(["ok": false, "error": "accessibility_permission_required"])
        return
    }

    let mode = ((obj["mode"] as? String) ?? "desktop").lowercased()
    let rawDisp = (obj["display_id"] as? String) ?? String((obj["display_id"] as? Int) ?? 0)
    let rawWin = (obj["window_id"] as? String) ?? String((obj["window_id"] as? Int) ?? 0)
    let dispId = CGDirectDisplayID(UInt32(rawDisp) ?? 0)
    let winId = CGWindowID(UInt32(rawWin) ?? 0)

    let targetBounds: CGRect = {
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

    let evSrc = CGEventSource(stateID: .hidSystemState)
    switch kind {
    case "move":
        let pt = resolvePoint(obj["x"], obj["y"])
        CGEvent(mouseEventSource: evSrc, mouseType: .mouseMoved, mouseCursorPosition: pt, mouseButton: .left)?.post(tap: .cghidEventTap)
        emitJson(["ok": true, "kind": kind])
    case "click", "double_click", "right_click":
        let pt = resolvePoint(obj["x"], obj["y"])
        let btn: CGMouseButton = (kind == "right_click") ? .right : .left
        let downType: CGEventType = (kind == "right_click") ? .rightMouseDown : .leftMouseDown
        let upType: CGEventType = (kind == "right_click") ? .rightMouseUp : .leftMouseUp
        let taps = (kind == "double_click") ? 2 : 1
        CGEvent(mouseEventSource: evSrc, mouseType: .mouseMoved, mouseCursorPosition: pt, mouseButton: btn)?.post(tap: .cghidEventTap)
        Thread.sleep(forTimeInterval: 0.008)
        for c in 1...taps {
            let down = CGEvent(mouseEventSource: evSrc, mouseType: downType, mouseCursorPosition: pt, mouseButton: btn)
            let up = CGEvent(mouseEventSource: evSrc, mouseType: upType, mouseCursorPosition: pt, mouseButton: btn)
            down?.setIntegerValueField(.mouseEventClickState, value: Int64(c))
            up?.setIntegerValueField(.mouseEventClickState, value: Int64(c))
            down?.post(tap: .cghidEventTap)
            Thread.sleep(forTimeInterval: 0.010)
            up?.post(tap: .cghidEventTap)
            if c < taps { Thread.sleep(forTimeInterval: 0.020) }
        }
        emitJson(["ok": true, "kind": kind, "px": Int(pt.x), "py": Int(pt.y)])
    case "mouse_down":
        let pt = resolvePoint(obj["x"], obj["y"])
        CGEvent(mouseEventSource: evSrc, mouseType: .leftMouseDown, mouseCursorPosition: pt, mouseButton: .left)?.post(tap: .cghidEventTap)
        emitJson(["ok": true, "kind": kind])
    case "mouse_drag":
        let pt = resolvePoint(obj["x"], obj["y"])
        CGEvent(mouseEventSource: evSrc, mouseType: .leftMouseDragged, mouseCursorPosition: pt, mouseButton: .left)?.post(tap: .cghidEventTap)
        emitJson(["ok": true, "kind": kind])
    case "mouse_up":
        let pt = resolvePoint(obj["x"], obj["y"])
        CGEvent(mouseEventSource: evSrc, mouseType: .leftMouseUp, mouseCursorPosition: pt, mouseButton: .left)?.post(tap: .cghidEventTap)
        emitJson(["ok": true, "kind": kind])
    case "drag":
        let startPt = resolvePoint(obj["from_x"] ?? obj["x"], obj["from_y"] ?? obj["y"])
        let endPt = resolvePoint(obj["to_x"] ?? obj["x"], obj["to_y"] ?? obj["y"])
        CGEvent(mouseEventSource: evSrc, mouseType: .mouseMoved, mouseCursorPosition: startPt, mouseButton: .left)?.post(tap: .cghidEventTap)
        CGEvent(mouseEventSource: evSrc, mouseType: .leftMouseDown, mouseCursorPosition: startPt, mouseButton: .left)?.post(tap: .cghidEventTap)
        let steps = 6
        for s in 1...steps {
            let t = Double(s) / Double(steps)
            let p = CGPoint(x: startPt.x + (endPt.x - startPt.x) * t, y: startPt.y + (endPt.y - startPt.y) * t)
            CGEvent(mouseEventSource: evSrc, mouseType: .leftMouseDragged, mouseCursorPosition: p, mouseButton: .left)?.post(tap: .cghidEventTap)
            Thread.sleep(forTimeInterval: 0.012)
        }
        CGEvent(mouseEventSource: evSrc, mouseType: .leftMouseUp, mouseCursorPosition: endPt, mouseButton: .left)?.post(tap: .cghidEventTap)
        emitJson(["ok": true, "kind": kind])
    case "scroll":
        if obj["x"] != nil && obj["y"] != nil {
            let pt = resolvePoint(obj["x"], obj["y"])
            CGEvent(mouseEventSource: evSrc, mouseType: .mouseMoved, mouseCursorPosition: pt, mouseButton: .left)?.post(tap: .cghidEventTap)
        }
        let dy = Int32(parseDouble(obj["dy"]) ?? 0.0)
        let dx = Int32(parseDouble(obj["dx"]) ?? 0.0)
        CGEvent(scrollWheelEvent2Source: evSrc, units: .pixel, wheelCount: 2, wheel1: dy, wheel2: dx, wheel3: 0)?.post(tap: .cghidEventTap)
        emitJson(["ok": true, "kind": kind])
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
            down?.post(tap: .cghidEventTap)
            up?.post(tap: .cghidEventTap)
            idx = end
        }
        emitJson(["ok": true, "kind": kind, "len": utf16.count])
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
            let down = CGEvent(keyboardEventSource: evSrc, virtualKey: code, keyDown: true)
            let up = CGEvent(keyboardEventSource: evSrc, virtualKey: code, keyDown: false)
            down?.flags = flags
            up?.flags = flags
            down?.post(tap: .cghidEventTap)
            Thread.sleep(forTimeInterval: 0.008)
            up?.post(tap: .cghidEventTap)
            emitJson(["ok": true, "kind": kind])
        } else if kname.count == 1 {
            var u = Array(kname.utf16)
            let down = CGEvent(keyboardEventSource: evSrc, virtualKey: 0, keyDown: true)
            let up = CGEvent(keyboardEventSource: evSrc, virtualKey: 0, keyDown: false)
            down?.flags = flags
            up?.flags = flags
            down?.keyboardSetUnicodeString(stringLength: u.count, unicodeString: &u)
            up?.keyboardSetUnicodeString(stringLength: u.count, unicodeString: &u)
            down?.post(tap: .cghidEventTap)
            Thread.sleep(forTimeInterval: 0.008)
            up?.post(tap: .cghidEventTap)
            emitJson(["ok": true, "kind": kind])
        } else {
            emitJson(["ok": false, "error": "unsupported_key"])
        }
    case "release_modifiers":
        // Safety release of all modifier keys and any dangling left mouse button on pilot stop/expiry.
        for code: CGKeyCode in [55, 56, 58, 59, 60, 61, 62] {
            CGEvent(keyboardEventSource: evSrc, virtualKey: code, keyDown: false)?.post(tap: .cghidEventTap)
        }
        let loc = CGEvent(source: evSrc)?.location ?? .zero
        CGEvent(mouseEventSource: evSrc, mouseType: .leftMouseUp, mouseCursorPosition: loc, mouseButton: .left)?.post(tap: .cghidEventTap)
        emitJson(["ok": true, "kind": kind])
    default:
        emitJson(["ok": false, "error": "unsupported_kind"])
    }
}

let argv = Array(CommandLine.arguments.dropFirst())
if argv.first == "preflight" {
    runPreflight()
} else if argv.first == "snapshot" {
    runSnapshot(args: Array(argv.dropFirst()))
} else if argv.first == "stream" {
    runStream(args: Array(argv.dropFirst()))
} else if argv.first == "input" {
    runInput(args: Array(argv.dropFirst()))
} else {
    emitJson(["ok": false, "error": "usage: veeco-screen-helper preflight|snapshot|stream|input"])
    exit(2)
}
