// Veeco v0.7.0 Native macOS Live Stage Screen & Controlled Input Helper.
// Compiled lazily via `swiftc -O` outside SQLite transactions with graceful fallback
// to `cua-driver` + `screencapture` when unavailable.
//
// Subcommands:
//   preflight
//   stream --mode desktop|window [--display <id>] [--window <title>] [--fps 4] [--max-dim 1440] [--quality 0.72]
//   input  --json '<action-json>'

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
        let bounds = (w[kCGWindowBounds as String] as? [String: Any]) ?? [:]
        let bw = Int((bounds["Width"] as? Double) ?? 0)
        let bh = Int((bounds["Height"] as? Double) ?? 0)
        if bw < 80 || bh < 60 { continue }
        out.append([
            "id": String(wid),
            "owner": owner,
            "title": name.isEmpty ? owner : "\(owner) · \(name)",
            "width": String(bw),
            "height": String(bh),
        ])
        if out.count >= limit { break }
    }
    return out
}

func encodeJPEG(_ cgImage: CGImage, maxDim: Int, quality: Double) -> Data? {
    var img = cgImage
    let w = cgImage.width
    let h = cgImage.height
    let longest = max(w, h)
    if maxDim > 0 && longest > maxDim {
        let scale = Double(maxDim) / Double(longest)
        let nw = max(1, Int(Double(w) * scale))
        let nh = max(1, Int(Double(h) * scale))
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

func captureFrame(mode: String, displayId: CGDirectDisplayID, windowId: CGWindowID) -> CGImage? {
    if #available(macOS 14.0, *) {
        final class Box: @unchecked Sendable {
            let lock = NSLock()
            var image: CGImage?
        }
        let box = Box()
        let sem = DispatchSemaphore(value: 0)
        Task.detached {
            defer { sem.signal() }
            guard let content = try? await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true) else {
                return
            }
            let filter: SCContentFilter
            let cfg = SCStreamConfiguration()
            if mode == "window", windowId > 0,
               let win = content.windows.first(where: { $0.windowID == windowId }) {
                filter = SCContentFilter(desktopIndependentWindow: win)
                cfg.width = max(1, Int(win.frame.width))
                cfg.height = max(1, Int(win.frame.height))
            } else if let disp = content.displays.first(where: { $0.displayID == displayId }) ?? content.displays.first {
                filter = SCContentFilter(display: disp, excludingWindows: [])
                cfg.width = max(1, disp.width)
                cfg.height = max(1, disp.height)
            } else {
                return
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
        codec_caps: ["jpeg", "h264_vt_ready"],
        displays: listDisplays(),
        windows: listWindows()
    )
    let enc = JSONEncoder()
    if let data = try? enc.encode(payload) {
        FileHandle.standardOutput.write(data)
        FileHandle.standardOutput.write(Data([0x0a]))
    }
}

func runStream(args: [String]) {
    var mode = "desktop"
    var displayId = CGMainDisplayID()
    var windowId: CGWindowID = 0
    var fps = 4.0
    var maxDim = 1440
    var quality = 0.72
    var i = 0
    while i < args.count {
        let a = args[i]
        let next = (i + 1 < args.count) ? args[i + 1] : ""
        switch a {
        case "--mode": mode = next; i += 2
        case "--display": displayId = CGDirectDisplayID(UInt32(next) ?? CGMainDisplayID()); i += 2
        case "--window": windowId = CGWindowID(UInt32(next) ?? 0); i += 2
        case "--fps": fps = max(0.5, min(12.0, Double(next) ?? 4.0)); i += 2
        case "--max-dim": maxDim = max(320, min(2560, Int(next) ?? 1440)); i += 2
        case "--quality": quality = max(0.25, min(0.95, Double(next) ?? 0.72)); i += 2
        default: i += 1
        }
    }
    let interval = 1.0 / fps
    let out = FileHandle.standardOutput
    while true {
        let t0 = CFAbsoluteTimeGetCurrent()
        if let cg = captureFrame(mode: mode, displayId: displayId, windowId: windowId),
           let jpg = encodeJPEG(cg, maxDim: maxDim, quality: quality) {
            var lenBE = UInt32(jpg.count).bigEndian
            let hdr = Data(bytes: &lenBE, count: 4)
            out.write(hdr)
            out.write(jpg)
        }
        let elapsed = CFAbsoluteTimeGetCurrent() - t0
        let wait = interval - elapsed
        if wait > 0.005 {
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
    case "enter", "return": return 36
    case "tab": return 48
    case "space": return 49
    case "escape", "esc": return 53
    case "backspace", "delete": return 51
    case "up": return 126
    case "down": return 125
    case "left": return 123
    case "right": return 124
    case "home": return 115
    case "end": return 119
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
    let mainBounds = CGDisplayBounds(CGMainDisplayID())
    func resolvePoint(_ ox: Any?, _ oy: Any?) -> CGPoint {
        let nx = (ox as? Double) ?? Double((ox as? Int) ?? 0)
        let ny = (oy as? Double) ?? Double((oy as? Int) ?? 0)
        if nx >= 0 && nx <= 1.0 && ny >= 0 && ny <= 1.0 {
            return CGPoint(x: mainBounds.origin.x + nx * mainBounds.width, y: mainBounds.origin.y + ny * mainBounds.height)
        }
        return CGPoint(x: nx, y: ny)
    }

    switch kind {
    case "move":
        let pt = resolvePoint(obj["x"], obj["y"])
        CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: pt, mouseButton: .left)?.post(tap: .cghidEventTap)
        emitJson(["ok": true, "kind": kind])
    case "click", "double_click", "right_click":
        let pt = resolvePoint(obj["x"], obj["y"])
        let btn: CGMouseButton = (kind == "right_click") ? .right : .left
        let downType: CGEventType = (kind == "right_click") ? .rightMouseDown : .leftMouseDown
        let upType: CGEventType = (kind == "right_click") ? .rightMouseUp : .leftMouseUp
        let taps = (kind == "double_click") ? 2 : 1
        for c in 1...taps {
            let down = CGEvent(mouseEventSource: nil, mouseType: downType, mouseCursorPosition: pt, mouseButton: btn)
            let up = CGEvent(mouseEventSource: nil, mouseType: upType, mouseCursorPosition: pt, mouseButton: btn)
            down?.setIntegerValueField(.mouseEventClickState, value: Int64(c))
            up?.setIntegerValueField(.mouseEventClickState, value: Int64(c))
            down?.post(tap: .cghidEventTap)
            up?.post(tap: .cghidEventTap)
        }
        emitJson(["ok": true, "kind": kind])
    case "scroll":
        let dy = Int32((obj["dy"] as? Int) ?? Int((obj["dy"] as? Double) ?? 0))
        let dx = Int32((obj["dx"] as? Int) ?? Int((obj["dx"] as? Double) ?? 0))
        CGEvent(scrollWheelEvent2Source: nil, units: .pixel, wheelCount: 2, wheel1: dy, wheel2: dx, wheel3: 0)?.post(tap: .cghidEventTap)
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
            let down = CGEvent(keyboardEventSource: nil, virtualKey: 0, keyDown: true)
            let up = CGEvent(keyboardEventSource: nil, virtualKey: 0, keyDown: false)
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
            let down = CGEvent(keyboardEventSource: nil, virtualKey: code, keyDown: true)
            let up = CGEvent(keyboardEventSource: nil, virtualKey: code, keyDown: false)
            down?.flags = flags
            up?.flags = flags
            down?.post(tap: .cghidEventTap)
            up?.post(tap: .cghidEventTap)
            emitJson(["ok": true, "kind": kind])
        } else if kname.count == 1 {
            var u = Array(kname.utf16)
            let down = CGEvent(keyboardEventSource: nil, virtualKey: 0, keyDown: true)
            let up = CGEvent(keyboardEventSource: nil, virtualKey: 0, keyDown: false)
            down?.flags = flags
            up?.flags = flags
            down?.keyboardSetUnicodeString(stringLength: u.count, unicodeString: &u)
            up?.keyboardSetUnicodeString(stringLength: u.count, unicodeString: &u)
            down?.post(tap: .cghidEventTap)
            up?.post(tap: .cghidEventTap)
            emitJson(["ok": true, "kind": kind])
        } else {
            emitJson(["ok": false, "error": "unsupported_key"])
        }
    case "release_modifiers":
        // Safety release of all modifier keys on pilot stop/expiry.
        for code: CGKeyCode in [55, 56, 58, 59, 60, 61, 62] {
            CGEvent(keyboardEventSource: nil, virtualKey: code, keyDown: false)?.post(tap: .cghidEventTap)
        }
        emitJson(["ok": true, "kind": kind])
    default:
        emitJson(["ok": false, "error": "unsupported_kind"])
    }
}

let argv = Array(CommandLine.arguments.dropFirst())
if argv.first == "preflight" {
    runPreflight()
} else if argv.first == "stream" {
    runStream(args: Array(argv.dropFirst()))
} else if argv.first == "input" {
    runInput(args: Array(argv.dropFirst()))
} else {
    emitJson(["ok": false, "error": "usage: veeco-screen-helper preflight|stream|input"])
    exit(2)
}
