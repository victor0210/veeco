import AppKit
import Foundation
import UserNotifications
import WebKit

@MainActor
final class NativeBridge: NSObject, WKScriptMessageHandler, NSDraggingSource {
    weak var webView: WKWebView?
    weak var window: NSWindow?
    private let supervisor: BackendSupervisor
    private let embeddedBrowser: EmbeddedBrowserController?
    var onOpenArtifactsRoot: (() -> Void)?
    var onRetryBackend: (() -> Void)?
    var onToggleNotchPet: ((Bool) -> Void)?
    var onToggleNotchAutoExpand: ((Bool) -> Void)?
    var onWindowZoom: (() -> Void)?

    init(supervisor: BackendSupervisor, embeddedBrowser: EmbeddedBrowserController? = nil) {
        self.supervisor = supervisor
        self.embeddedBrowser = embeddedBrowser
        super.init()
    }

    nonisolated func draggingSession(
        _ session: NSDraggingSession,
        sourceOperationMaskFor context: NSDraggingContext
    ) -> NSDragOperation {
        return .copy
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let body = message.body as? [String: Any],
              let reqId = body["id"] as? String,
              let action = body["action"] as? String else {
            return
        }
        let params = (body["params"] as? [String: Any]) ?? [:]
        handleAction(reqId: reqId, action: action, params: params)
    }

    private func handleAction(reqId: String, action: String, params: [String: Any]) {
        switch action {
        case "revealInFolder":
            let rawPath = params["path"] as? String ?? ""
            switch PathGuard.validateResolved(rawPath, projectRoot: supervisor.projectRoot, artifactsRoot: supervisor.artifactsRoot, forOpen: false) {
            case .open(let url), .revealOnly(let url):
                NSWorkspace.shared.activateFileViewerSelecting([url])
                reply(reqId, ok: true, payload: ["ok": true, "path": url.path])
            case .rejected(let reason):
                reply(reqId, ok: false, payload: ["error": reason])
            }

        case "openPath":
            let rawPath = params["path"] as? String ?? ""
            switch PathGuard.validateResolved(rawPath, projectRoot: supervisor.projectRoot, artifactsRoot: supervisor.artifactsRoot, forOpen: true) {
            case .open(let url):
                let opened = NSWorkspace.shared.open(url)
                reply(reqId, ok: opened, payload: opened ? ["ok": true, "path": url.path] : ["error": "系统无法直接打开该文件"])
            case .revealOnly(let url):
                NSWorkspace.shared.activateFileViewerSelecting([url])
                reply(reqId, ok: true, payload: ["ok": true, "revealed": true, "path": url.path])
            case .rejected(let reason):
                reply(reqId, ok: false, payload: ["error": reason])
            }

        case "quickLook":
            let rawPath = params["path"] as? String ?? ""
            switch PathGuard.validateResolved(rawPath, projectRoot: supervisor.projectRoot, artifactsRoot: supervisor.artifactsRoot, forOpen: false) {
            case .open(let url), .revealOnly(let url):
                QuickLookController.shared.preview(url: url)
                reply(reqId, ok: true, payload: ["ok": true, "path": url.path])
            case .rejected(let reason):
                reply(reqId, ok: false, payload: ["error": reason])
            }

        case "startDrag":
            let rawPath = params["path"] as? String ?? ""
            switch PathGuard.validateResolved(rawPath, projectRoot: supervisor.projectRoot, artifactsRoot: supervisor.artifactsRoot, forOpen: false) {
            case .open(let url), .revealOnly(let url):
                guard let wv = webView, let ev = NSApp.currentEvent else {
                    NSWorkspace.shared.activateFileViewerSelecting([url])
                    reply(reqId, ok: true, payload: ["ok": true, "fallback": "reveal"])
                    return
                }
                let item = NSDraggingItem(pasteboardWriter: url as NSURL)
                let icon = NSWorkspace.shared.icon(forFile: url.path)
                icon.size = NSSize(width: 48, height: 48)
                let pt = wv.convert(ev.locationInWindow, from: nil)
                item.setDraggingFrame(NSRect(x: pt.x - 24, y: pt.y - 24, width: 48, height: 48), contents: icon)
                wv.beginDraggingSession(with: [item], event: ev, source: self)
                reply(reqId, ok: true, payload: ["ok": true, "path": url.path])
            case .rejected(let reason):
                reply(reqId, ok: false, payload: ["error": reason])
            }

        case "pickDirectory":
            let panel = NSOpenPanel()
            panel.canChooseDirectories = true
            panel.canChooseFiles = false
            panel.allowsMultipleSelection = false
            panel.prompt = "选择"
            panel.message = (params["title"] as? String) ?? "选择目录"
            if let win = window {
                panel.beginSheetModal(for: win) { [weak self] resp in
                    guard let self else { return }
                    if resp == .OK, let url = panel.url {
                        self.reply(reqId, ok: true, payload: ["ok": true, "path": url.path])
                    } else {
                        self.reply(reqId, ok: true, payload: ["ok": false, "cancelled": true])
                    }
                }
            } else {
                let resp = panel.runModal()
                if resp == .OK, let url = panel.url {
                    reply(reqId, ok: true, payload: ["ok": true, "path": url.path])
                } else {
                    reply(reqId, ok: true, payload: ["ok": false, "cancelled": true])
                }
            }

        case "readClipboardPaths":
            var items: [[String: Any]] = []
            let pb = NSPasteboard.general
            if let urls = pb.readObjects(forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL] {
                var seen = Set<String>()
                let fm = FileManager.default
                for url in urls.prefix(16) {
                    let resolved = url.standardizedFileURL.resolvingSymlinksInPath()
                    let p = resolved.path
                    if p.isEmpty || seen.contains(p) { continue }
                    seen.insert(p)
                    var isDir: ObjCBool = false
                    guard fm.fileExists(atPath: p, isDirectory: &isDir) else { continue }
                    let attrs = try? fm.attributesOfItem(atPath: p)
                    let size = isDir.boolValue ? 0 : Int((attrs?[.size] as? NSNumber)?.int64Value ?? 0)
                    items.append([
                        "raw": p,
                        "path": p,
                        "name": resolved.lastPathComponent.isEmpty ? p : resolved.lastPathComponent,
                        "exists": true,
                        "is_dir": isDir.boolValue,
                        "is_file": !isDir.boolValue,
                        "size": size,
                    ])
                }
            }
            reply(reqId, ok: true, payload: ["ok": true, "items": items])

        case "notify":
            let title = (params["title"] as? String) ?? "Veeco"
            let body = (params["body"] as? String) ?? ""
            let taskId = (params["taskId"] as? String) ?? ""
            postNotification(title: title, body: body, taskId: taskId, peerId: (params["peerId"] as? String) ?? "", kind: (params["kind"] as? String) ?? "task", revision: (params["revision"] as? String) ?? "")
            reply(reqId, ok: true, payload: ["ok": true])

        case "openExternal":
            let rawURL = (params["url"] as? String) ?? ""
            if let url = URL(string: rawURL), ["http", "https"].contains(url.scheme?.lowercased() ?? "") {
                NSWorkspace.shared.open(url)
                reply(reqId, ok: true, payload: ["ok": true])
            } else {
                reply(reqId, ok: false, payload: ["error": "无效的外部链接"])
            }

        case "windowDrag":
            if let win = window, let ev = NSApp.currentEvent {
                if ev.type == .leftMouseDown && ev.clickCount >= 2 {
                    onWindowZoom?()
                } else if ev.type == .leftMouseDown || ev.type == .leftMouseDragged {
                    win.performDrag(with: ev)
                }
            }
            reply(reqId, ok: true, payload: ["ok": true])

        case "windowZoom":
            onWindowZoom?()
            reply(reqId, ok: true, payload: ["ok": true])

        case "retryBackend":
            onRetryBackend?()
            reply(reqId, ok: true, payload: ["ok": true])

        case "setNotchPet":
            let enabled = (params["enabled"] as? Bool) ?? true
            onToggleNotchPet?(enabled)
            if let autoExpand = params["auto_expand"] as? Bool {
                onToggleNotchAutoExpand?(autoExpand)
            }
            reply(reqId, ok: true, payload: ["ok": true, "enabled": enabled])

        case "setNotchConfig":
            if let enabled = params["enabled"] as? Bool {
                onToggleNotchPet?(enabled)
            }
            if let autoExpand = params["auto_expand"] as? Bool {
                onToggleNotchAutoExpand?(autoExpand)
            }
            reply(reqId, ok: true, payload: ["ok": true])

        case "notchRefresh":
            reply(reqId, ok: true, payload: ["ok": true])

        case "openServiceLog":
            let logURL = supervisor.serviceLogURL
            if FileManager.default.fileExists(atPath: logURL.path) {
                NSWorkspace.shared.activateFileViewerSelecting([logURL])
            } else {
                NSWorkspace.shared.activateFileViewerSelecting([supervisor.projectRoot])
            }
            reply(reqId, ok: true, payload: ["ok": true])

        case "browserSync":
            guard let browser = embeddedBrowser else {
                reply(reqId, ok: false, payload: ["error": "内嵌原生浏览器不可用"])
                return
            }
            let visible = (params["visible"] as? Bool) ?? false
            let x = cgFloatParam(params, "x")
            let y = cgFloatParam(params, "y")
            let width = cgFloatParam(params, "width")
            let height = cgFloatParam(params, "height")
            let radius = cgFloatParam(params, "cornerRadius")
            browser.syncFrame(visible: visible, x: x, y: y, width: width, height: height, cornerRadius: radius)
            reply(reqId, ok: true, payload: browser.snapshotState())

        case "browserNavigate":
            guard let browser = embeddedBrowser else {
                reply(reqId, ok: false, payload: ["error": "内嵌原生浏览器不可用"])
                return
            }
            let url = (params["url"] as? String) ?? ""
            let tabId = params["tabId"] as? String
            reply(reqId, ok: true, payload: browser.navigate(url: url, tabId: tabId))

        case "browserNewTab":
            guard let browser = embeddedBrowser else {
                reply(reqId, ok: false, payload: ["error": "内嵌原生浏览器不可用"])
                return
            }
            let url = params["url"] as? String
            reply(reqId, ok: true, payload: browser.newTab(url: url))

        case "browserActivateTab":
            guard let browser = embeddedBrowser else {
                reply(reqId, ok: false, payload: ["error": "内嵌原生浏览器不可用"])
                return
            }
            let tabId = (params["tabId"] as? String) ?? ""
            reply(reqId, ok: true, payload: browser.activateTab(id: tabId))

        case "browserCloseTab":
            guard let browser = embeddedBrowser else {
                reply(reqId, ok: false, payload: ["error": "内嵌原生浏览器不可用"])
                return
            }
            let tabId = (params["tabId"] as? String) ?? ""
            reply(reqId, ok: true, payload: browser.closeTab(id: tabId))

        case "browserNav":
            guard let browser = embeddedBrowser else {
                reply(reqId, ok: false, payload: ["error": "内嵌原生浏览器不可用"])
                return
            }
            let op = (params["op"] as? String) ?? ""
            reply(reqId, ok: true, payload: browser.nav(op: op))

        case "browserReset":
            guard let browser = embeddedBrowser else {
                reply(reqId, ok: false, payload: ["error": "内嵌原生浏览器不可用"])
                return
            }
            browser.resetData { [weak self] state in
                self?.reply(reqId, ok: true, payload: state)
            }

        case "browserState":
            guard let browser = embeddedBrowser else {
                reply(reqId, ok: false, payload: ["error": "内嵌原生浏览器不可用"])
                return
            }
            reply(reqId, ok: true, payload: browser.snapshotState())

        case "browserPopupMenu":
            guard let browser = embeddedBrowser else {
                reply(reqId, ok: false, payload: ["error": "内嵌原生浏览器不可用"])
                return
            }
            let items = (params["items"] as? [[String: Any]]) ?? []
            let x = cgFloatParam(params, "x")
            let y = cgFloatParam(params, "y")
            browser.showPopupMenu(items: items, x: x, y: y) { [weak self] selectedId in
                self?.reply(reqId, ok: true, payload: ["selectedId": selectedId ?? ""])
            }

        default:
            reply(reqId, ok: false, payload: ["error": "未知原生能力：\(action)"])
        }
    }

    private func cgFloatParam(_ params: [String: Any], _ key: String, default def: CGFloat = 0) -> CGFloat {
        if let n = params[key] as? NSNumber {
            return CGFloat(truncating: n)
        }
        return def
    }

    private func postNotification(title: String, body: String, taskId: String, peerId: String, kind: String, revision: String) {
        guard Bundle.main.bundleIdentifier != nil else { return }
        let center = UNUserNotificationCenter.current()
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        content.sound = .default
        if !taskId.isEmpty {
            content.userInfo = ["taskId": taskId, "peerId": peerId, "kind": kind, "revision": revision]
        }
        let req = UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil)
        center.add(req, withCompletionHandler: nil)
    }

    private func reply(_ reqId: String, ok: Bool, payload: [String: Any]) {
        guard let wv = webView,
              let idData = try? JSONSerialization.data(withJSONObject: [reqId], options: []),
              let idJsonArr = String(data: idData, encoding: .utf8),
              let payData = try? JSONSerialization.data(withJSONObject: payload, options: []),
              let payJson = String(data: payData, encoding: .utf8) else {
            return
        }
        let cleanId = String(idJsonArr.dropFirst().dropLast())
        let js = "window.__apliotNativeCallback && window.__apliotNativeCallback(\(cleanId), \(ok ? "true" : "false"), \(payJson));"
        wv.evaluateJavaScript(js, completionHandler: nil)
    }
}
