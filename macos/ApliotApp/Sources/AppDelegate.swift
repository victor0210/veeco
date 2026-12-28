import AppKit
import Foundation
import UserNotifications
import WebKit

final class ApliotWindow: NSWindow {
    override func cancelOperation(_ sender: Any?) {
        // Escape belongs to in-page popovers, dialogs, briefings, and IME —
        // never exit macOS native full screen on Escape.
        if styleMask.contains(.fullScreen) {
            return
        }
        super.cancelOperation(sender)
    }

    override func keyDown(with event: NSEvent) {
        if event.keyCode == 53, styleMask.contains(.fullScreen) {
            return
        }
        super.keyDown(with: event)
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate, UNUserNotificationCenterDelegate {
    private let supervisor = BackendSupervisor()
    private let notchPet = NotchPetController()
    private let embeddedBrowser = EmbeddedBrowserController()
    private var bridge: NativeBridge!
    private var window: NSWindow!
    private var webView: WKWebView!
    private var statusItem: NSStatusItem!
    private var statusMenuItem: NSMenuItem!
    private var notchMenuItem: NSMenuItem!
    private var notchAutoExpandMenuItem: NSMenuItem!
    private var downloadDestinations: [ObjectIdentifier: URL] = [:]
    private var preZoomFrame: NSRect?
    private var hideAfterExitFullScreen = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        setupMainMenu()
        setupStatusBar()
        setupWindowAndWebView()
        setupNotifications()

        loadLoadingPlaceholder()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)

        bridge.onRetryBackend = { [weak self] in
            self?.retryBackendLaunch()
        }
        bridge.onToggleNotchPet = { [weak self] enabled in
            self?.notchPet.setEnabled(enabled, syncBackend: false)
        }
        bridge.onToggleNotchAutoExpand = { [weak self] autoExpand in
            self?.notchPet.setAutoExpand(autoExpand, syncBackend: false)
        }
        bridge.onWindowZoom = { [weak self] in
            self?.toggleWindowFillScreen()
        }
        notchPet.onEnabledChanged = { [weak self] enabled in
            self?.notchMenuItem?.state = enabled ? .on : .off
            self?.notchAutoExpandMenuItem?.isEnabled = enabled
        }
        notchPet.onAutoExpandChanged = { [weak self] autoExpand in
            self?.notchAutoExpandMenuItem?.state = autoExpand ? .on : .off
        }
        notchPet.onSelectTask = { [weak self] taskId, kind in
            guard let self else { return }
            self.showMainWindow()
            if !taskId.isEmpty,
               let data = try? JSONSerialization.data(withJSONObject: [taskId, kind], options: []),
               let arr = String(data: data, encoding: .utf8) {
                let args = String(arr.dropFirst().dropLast())
                Task { @MainActor in
                    _ = try? await self.webView.evaluateJavaScript("window.__apliotNativeNavigateTask && window.__apliotNativeNavigateTask(\(args));")
                }
            }
        }
        startOrConnectBackend()
    }

    @objc private func retryBackendLaunch() {
        loadLoadingPlaceholder()
        startOrConnectBackend()
    }

    private func startOrConnectBackend() {
        statusMenuItem.title = "本地服务：正在启动检测…"
        supervisor.ensureBackendRunning { [weak self] ok, owned in
            Task { @MainActor in
                guard let self else { return }
                self.updateBackendStatusLabel(running: ok, owned: owned)
                if ok {
                    self.webView.load(URLRequest(url: self.supervisor.baseURL))
                    self.notchPet.start(baseURL: self.supervisor.baseURL)
                } else {
                    self.notchPet.stop()
                    self.loadFailurePlaceholder(detail: self.supervisor.lastError)
                }
            }
        }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag {
            showMainWindow()
        }
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        supervisor.stopIfOwned()
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        hideMainWindow()
        return false
    }

    private func setupMainMenu() {
        let mainMenu = NSMenu()

        let appItem = NSMenuItem()
        mainMenu.addItem(appItem)
        let appMenu = NSMenu()
        appItem.submenu = appMenu
        appMenu.addItem(withTitle: "关于 Veeco", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "隐藏 Veeco", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "退出 Veeco", action: #selector(quitApp), keyEquivalent: "q")

        let fileItem = NSMenuItem()
        mainMenu.addItem(fileItem)
        let fileMenu = NSMenu(title: "文件")
        fileItem.submenu = fileMenu
        fileMenu.addItem(withTitle: "新建会话", action: #selector(handleNewSessionShortcut), keyEquivalent: "n")
        fileMenu.addItem(.separator())
        fileMenu.addItem(withTitle: "打开产物目录…", action: #selector(openArtifactsFolder), keyEquivalent: "o")
        fileMenu.addItem(withTitle: "返回上一页", action: #selector(goBackWebView), keyEquivalent: "[")
        let homeItem = NSMenuItem(title: "返回工作台首页", action: #selector(goHomeWebView), keyEquivalent: "H")
        homeItem.keyEquivalentModifierMask = [.command, .shift]
        fileMenu.addItem(homeItem)
        fileMenu.addItem(withTitle: "重新加载工作台", action: #selector(reloadWorkbench), keyEquivalent: "r")
        fileMenu.addItem(.separator())
        fileMenu.addItem(withTitle: "关闭面板 / 标签页", action: #selector(handleCloseShortcut), keyEquivalent: "w")
        let closeWinItem = NSMenuItem(title: "关闭窗口", action: #selector(hideMainWindow), keyEquivalent: "W")
        closeWinItem.keyEquivalentModifierMask = [.command, .shift]
        fileMenu.addItem(closeWinItem)

        // Critical for WKWebView: programmatic AppKit apps need an Edit menu for Cmd+C/V/X/A/Z.
        let editItem = NSMenuItem()
        mainMenu.addItem(editItem)
        let editMenu = NSMenu(title: "编辑")
        editItem.submenu = editMenu
        editMenu.addItem(withTitle: "撤销", action: Selector(("undo:")), keyEquivalent: "z")
        editMenu.addItem(withTitle: "重做", action: Selector(("redo:")), keyEquivalent: "Z")
        editMenu.addItem(.separator())
        editMenu.addItem(withTitle: "剪切", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "拷贝", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "粘贴", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "全选", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")

        let winItem = NSMenuItem()
        mainMenu.addItem(winItem)
        let winMenu = NSMenu(title: "窗口")
        winItem.submenu = winMenu
        winMenu.addItem(withTitle: "最小化", action: #selector(NSWindow.miniaturize(_:)), keyEquivalent: "m")
        winMenu.addItem(withTitle: "缩放适配屏幕", action: #selector(toggleWindowFillScreen), keyEquivalent: "")
        winMenu.addItem(withTitle: "显示工作台", action: #selector(showMainWindow), keyEquivalent: "")
        let fsItem = NSMenuItem(title: "进入/退出全屏", action: #selector(NSWindow.toggleFullScreen(_:)), keyEquivalent: "f")
        fsItem.keyEquivalentModifierMask = [.control, .command]
        winMenu.addItem(fsItem)

        NSApp.mainMenu = mainMenu
    }

    private func makeStatusBarLogoImage() -> NSImage {
        let size = NSSize(width: 18, height: 18)
        let img = NSImage(size: size, flipped: true) { rect in
            let s = rect.width / 24.0
            let pt: (CGFloat, CGFloat) -> NSPoint = { x, y in NSPoint(x: x * s, y: y * s) }
            let path = NSBezierPath()
            path.move(to: pt(3.8, 6.2))
            path.line(to: pt(7.9, 6.2))
            path.curve(to: pt(9.5, 7.2), controlPoint1: pt(8.6, 6.2), controlPoint2: pt(9.2, 6.6))
            path.line(to: pt(12.4, 13.7))
            path.line(to: pt(15.4, 9.2))
            path.line(to: pt(15.4, 4.5))
            path.curve(to: pt(17.4, 3.4), controlPoint1: pt(15.4, 3.4), controlPoint2: pt(16.5, 2.8))
            path.line(to: pt(21.3, 6.1))
            path.curve(to: pt(21.8, 8.0), controlPoint1: pt(21.9, 6.5), controlPoint2: pt(22.1, 7.3))
            path.line(to: pt(16.0, 19.8))
            path.curve(to: pt(14.1, 21.0), controlPoint1: pt(15.6, 20.5), controlPoint2: pt(14.9, 21.0))
            path.line(to: pt(9.7, 21.0))
            path.curve(to: pt(7.8, 19.8), controlPoint1: pt(8.9, 21.0), controlPoint2: pt(8.2, 20.5))
            path.line(to: pt(2.3, 8.4))
            path.curve(to: pt(3.8, 6.2), controlPoint1: pt(1.8, 7.3), controlPoint2: pt(2.6, 6.2))
            path.close()

            // Diagonal folded-wing slit
            path.move(to: pt(21.5, 7.2))
            path.line(to: pt(15.7, 9.6))
            path.line(to: pt(9.7, 20.5))
            path.line(to: pt(16.2, 10.6))
            path.close()

            path.windingRule = .evenOdd
            NSColor.labelColor.setFill()
            path.fill()
            return true
        }
        img.isTemplate = true
        img.accessibilityDescription = "Veeco"
        return img
    }

    private func setupStatusBar() {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        if let btn = statusItem.button {
            btn.image = makeStatusBarLogoImage()
            btn.toolTip = "Veeco · 个人 AI 工作台"
        }
        let menu = NSMenu()
        statusMenuItem = NSMenuItem(title: "本地服务：检测中…", action: nil, keyEquivalent: "")
        statusMenuItem.isEnabled = false
        menu.addItem(statusMenuItem)
        menu.addItem(.separator())
        menu.addItem(withTitle: "打开 Veeco 工作台", action: #selector(showMainWindow), keyEquivalent: "")
        notchMenuItem = NSMenuItem(title: "显示刘海屏 Agent 桌宠", action: #selector(toggleNotchPetFromMenu), keyEquivalent: "")
        notchMenuItem.state = notchPet.isEnabled ? .on : .off
        menu.addItem(notchMenuItem)
        notchAutoExpandMenuItem = NSMenuItem(title: "新消息与任务完成自动展开", action: #selector(toggleNotchAutoExpandFromMenu), keyEquivalent: "")
        notchAutoExpandMenuItem.state = notchPet.isAutoExpandEnabled ? .on : .off
        notchAutoExpandMenuItem.isEnabled = notchPet.isEnabled
        menu.addItem(notchAutoExpandMenuItem)
        menu.addItem(withTitle: "在 Finder 打开任务产物目录", action: #selector(openArtifactsFolder), keyEquivalent: "")
        menu.addItem(withTitle: "重新加载界面", action: #selector(reloadWorkbench), keyEquivalent: "")
        menu.addItem(withTitle: "重试启动本地服务", action: #selector(retryBackendLaunch), keyEquivalent: "")
        menu.addItem(.separator())
        menu.addItem(withTitle: "退出 Veeco", action: #selector(quitApp), keyEquivalent: "")
        statusItem.menu = menu
    }

    private func updateBackendStatusLabel(running: Bool, owned: Bool) {
        if running {
            statusMenuItem.title = owned ? "本地服务：已随应用启动 (:8765)" : "本地服务：已连接后台常驻 (:8765)"
        } else {
            statusMenuItem.title = "本地服务：启动失败（查看 service.log）"
        }
    }

    private func setupWindowAndWebView() {
        let hostScript = """
        window.__APLIOT_NATIVE_HOST__ = {
          platform: "macos",
          version: "1.0.0",
          capabilities: {
            revealInFolder: true,
            openPath: true,
            quickLook: true,
            startDrag: true,
            pickDirectory: true,
            clipboardPaths: true,
            notify: true,
            notchPet: true,
            windowZoom: true,
            embeddedBrowser: true
          }
        };
        """
        let ucc = WKUserContentController()
        ucc.addUserScript(WKUserScript(source: hostScript, injectionTime: .atDocumentStart, forMainFrameOnly: true))

        bridge = NativeBridge(supervisor: supervisor, embeddedBrowser: embeddedBrowser)
        ucc.add(bridge, name: "apliotNative")

        let cfg = WKWebViewConfiguration()
        cfg.userContentController = ucc
        cfg.preferences.setValue(true, forKey: "developerExtrasEnabled")

        let frame = NSRect(x: 0, y: 0, width: 1360, height: 860)
        window = ApliotWindow(
            contentRect: frame,
            styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
            backing: .buffered,
            defer: false
        )
        window.title = "Veeco"
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.isMovableByWindowBackground = false
        window.minSize = NSSize(width: 900, height: 620)
        window.center()
        window.setFrameAutosaveName("ApliotMainWindow")
        window.delegate = self

        webView = WKWebView(frame: frame, configuration: cfg)
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.allowsBackForwardNavigationGestures = true
        webView.setValue(false, forKey: "drawsBackground")

        bridge.webView = webView
        bridge.window = window
        embeddedBrowser.attach(to: webView)
        window.contentView = webView
    }

    private func setupNotifications() {
        guard Bundle.main.bundleIdentifier != nil else { return }
        let center = UNUserNotificationCenter.current()
        center.delegate = self
        center.requestAuthorization(options: [.alert, .sound, .badge]) { _, _ in }
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        didReceive response: UNNotificationResponse,
        withCompletionHandler completionHandler: @escaping () -> Void
    ) {
        let userInfo = response.notification.request.content.userInfo
        let taskId = (userInfo["taskId"] as? String) ?? ""
        let peerId = (userInfo["peerId"] as? String) ?? ""
        let kind = (userInfo["kind"] as? String) ?? "task"
        let revision = (userInfo["revision"] as? String) ?? ""
        Task { @MainActor in
            self.showMainWindow()
            if !taskId.isEmpty,
               let data = try? JSONSerialization.data(withJSONObject: [taskId, kind, peerId, revision], options: []),
               let arr = String(data: data, encoding: .utf8) {
                let arg = String(arr.dropFirst().dropLast())
                _ = try? await self.webView.evaluateJavaScript("window.__apliotNativeNavigateTask && window.__apliotNativeNavigateTask(\(arg));")
            }
        }
        completionHandler()
    }

    private func loadLoadingPlaceholder() {
        let html = """
        <!doctype html><meta charset="utf-8"><style>
        body{margin:0;height:100vh;display:grid;place-items:center;background:#111318;color:#E4E4E7;font-family:-apple-system,"PingFang SC",sans-serif}
        .box{text-align:center}.t{font-size:18px;font-weight:600;letter-spacing:.02em}.s{font-size:13px;color:#A1A1AA;margin-top:8px}
        </style><div class="box"><div class="t">Veeco</div><div class="s">正在连接本地工作台服务…</div></div>
        """
        webView.loadHTMLString(html, baseURL: nil)
    }

    private func escapeHTML(_ text: String) -> String {
        text.replacingOccurrences(of: "&", with: "&amp;")
            .replacingOccurrences(of: "<", with: "&lt;")
            .replacingOccurrences(of: ">", with: "&gt;")
            .replacingOccurrences(of: "\"", with: "&quot;")
    }

    private func loadFailurePlaceholder(detail: String = "") {
        let logPath = escapeHTML(supervisor.serviceLogURL.path)
        let pyPath = escapeHTML(supervisor.resolvedPythonPath.isEmpty ? "未找到 Python 3.11+" : supervisor.resolvedPythonPath)
        let errBlock = detail.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            ? ""
            : "<pre class=\"err\">\(escapeHTML(detail))</pre>"
        let html = """
        <!doctype html><meta charset="utf-8"><style>
        *{box-sizing:border-box}
        body{margin:0;height:100vh;display:grid;place-items:center;padding:24px;background:#111318;color:#E4E4E7;font-family:-apple-system,"PingFang SC",sans-serif}
        .box{width:min(560px,100%);padding:24px 26px;border:1px solid rgba(255,255,255,.12);border-radius:16px;background:#181B22;display:grid;gap:12px}
        h2{margin:0;font-size:17px;font-weight:600;color:#F4F4F5}
        p{margin:0;font-size:13px;color:#A1A1AA;line-height:1.6}
        code{color:#E4E4E7;word-break:break-all;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px}
        .err{margin:0;padding:11px 12px;border-radius:10px;background:#111318;border:1px solid rgba(255,255,255,.08);color:#FCA5A5;font:12px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace;white-space:pre-wrap;word-break:break-word;max-height:180px;overflow:auto}
        .meta{font-size:12px;color:#71717A}
        .acts{display:flex;gap:10px;flex-wrap:wrap;padding-top:4px}
        button{height:36px;padding:0 15px;border-radius:9px;border:1px solid rgba(255,255,255,.14);background:rgba(255,255,255,.06);color:#F4F4F5;font:500 13px -apple-system,"PingFang SC",sans-serif;cursor:pointer}
        button:hover{background:rgba(255,255,255,.12)}
        button.primary{background:#F4F4F5;color:#111318;border-color:#F4F4F5;font-weight:600}
        button.primary:hover{background:#FFFFFF}
        </style><div class="box">
          <h2>无法连接 Veeco 本地服务</h2>
          <p>桌面端已自动尝试启动本机后端但未能就绪。任何可选模型或消息通道都不会阻塞启动；通常是 Python 3.11+ 环境或端口冲突导致。</p>
          \(errBlock)
          <div class="meta">检测 Python：<code>\(pyPath)</code><br>日志文件：<code>\(logPath)</code></div>
          <div class="acts">
            <button class="primary" onclick="window.webkit.messageHandlers.apliotNative.postMessage({id:'retry',action:'retryBackend',params:{}})">重新尝试启动</button>
            <button onclick="window.webkit.messageHandlers.apliotNative.postMessage({id:'log',action:'openServiceLog',params:{}})">在 Finder 查看日志</button>
          </div>
        </div>
        """
        webView.loadHTMLString(html, baseURL: nil)
    }

    @objc private func handleNewSessionShortcut() {
        if window == nil || !window.isVisible {
            showMainWindow()
        }
        let js = "window.__apliotOnNewSession && window.__apliotOnNewSession({source:'menu'});"
        webView?.evaluateJavaScript(js, completionHandler: nil)
    }

    @objc private func handleCloseShortcut() {
        if embeddedBrowser.closeActiveTabFromShortcut() {
            return
        }
        let isRepeat = (NSApp.currentEvent?.type == .keyDown) && (NSApp.currentEvent?.isARepeat == true)
        guard let wv = webView else {
            if !isRepeat { hideMainWindow() }
            return
        }
        let js = "Boolean(window.__apliotNativeCloseSurface && window.__apliotNativeCloseSurface({source:'shortcut'})?.handled)"
        wv.evaluateJavaScript(js) { [weak self] result, _ in
            let handled = (result as? Bool) ?? ((result as? NSNumber)?.boolValue ?? false)
            if !handled && !isRepeat {
                self?.hideMainWindow()
            }
        }
    }

    @objc private func hideMainWindow() {
        guard let win = window else { return }
        if win.styleMask.contains(.fullScreen) {
            hideAfterExitFullScreen = true
            win.toggleFullScreen(nil)
            return
        }
        hideAfterExitFullScreen = false
        win.orderOut(nil)
    }

    @objc private func showMainWindow() {
        hideAfterExitFullScreen = false
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    @objc private func toggleWindowFillScreen() {
        guard let win = window, !win.styleMask.contains(.fullScreen) else { return }
        guard let visible = (win.screen ?? NSScreen.main)?.visibleFrame else { return }
        let cur = win.frame
        let nearlyEqual: (NSRect, NSRect) -> Bool = { a, b in
            abs(a.minX - b.minX) <= 6
                && abs(a.minY - b.minY) <= 6
                && abs(a.width - b.width) <= 6
                && abs(a.height - b.height) <= 6
        }
        if !nearlyEqual(cur, visible) {
            preZoomFrame = cur
            win.setFrame(visible, display: true, animate: true)
            return
        }
        let fallbackW = min(visible.width, 1360)
        let fallbackH = min(visible.height, 860)
        var target = NSRect(
            x: visible.midX - fallbackW / 2,
            y: visible.midY - fallbackH / 2,
            width: fallbackW,
            height: fallbackH
        )
        if let saved = preZoomFrame, !nearlyEqual(saved, visible) {
            let w = min(visible.width, max(win.minSize.width, saved.width))
            let h = min(visible.height, max(win.minSize.height, saved.height))
            let x = min(max(saved.minX, visible.minX), visible.maxX - w)
            let y = min(max(saved.minY, visible.minY), visible.maxY - h)
            target = NSRect(x: x, y: y, width: w, height: h)
        }
        preZoomFrame = nil
        win.setFrame(target, display: true, animate: true)
    }

    private func syncFullScreenStateToWebView(_ isFullScreen: Bool) {
        let js = "window.__apliotSetNativeFullScreen && window.__apliotSetNativeFullScreen(\(isFullScreen ? "true" : "false"));"
        webView?.evaluateJavaScript(js, completionHandler: nil)
    }

    func windowWillEnterFullScreen(_ notification: Notification) {
        syncFullScreenStateToWebView(true)
    }

    func windowDidEnterFullScreen(_ notification: Notification) {
        syncFullScreenStateToWebView(true)
    }

    func windowWillExitFullScreen(_ notification: Notification) {
        syncFullScreenStateToWebView(false)
    }

    func windowDidExitFullScreen(_ notification: Notification) {
        syncFullScreenStateToWebView(false)
        if hideAfterExitFullScreen {
            hideAfterExitFullScreen = false
            window?.orderOut(nil)
        }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        syncFullScreenStateToWebView(window?.styleMask.contains(.fullScreen) == true)
    }

    @objc private func toggleNotchPetFromMenu() {
        notchPet.setEnabled(!notchPet.isEnabled, syncBackend: true)
    }

    @objc private func toggleNotchAutoExpandFromMenu() {
        notchPet.setAutoExpand(!notchPet.isAutoExpandEnabled, syncBackend: true)
    }

    @objc private func reloadWorkbench() {
        if webView.url?.host == "127.0.0.1" || webView.url?.host == "localhost", isMainAppLocalPath(webView.url!) {
            webView.reload()
        } else {
            webView.load(URLRequest(url: supervisor.baseURL))
        }
    }

    @objc private func goBackWebView() {
        if webView.canGoBack {
            webView.goBack()
        } else {
            webView.load(URLRequest(url: supervisor.baseURL))
        }
    }

    @objc private func goHomeWebView() {
        webView.load(URLRequest(url: supervisor.baseURL))
    }

    private func isMainAppLocalPath(_ url: URL) -> Bool {
        let p = url.path
        if p.isEmpty || p == "/" || p == "/index.html" {
            return true
        }
        return false
    }

    @objc private func openArtifactsFolder() {
        try? FileManager.default.createDirectory(at: supervisor.artifactsRoot, withIntermediateDirectories: true)
        NSWorkspace.shared.activateFileViewerSelecting([supervisor.artifactsRoot])
    }

    @objc private func quitApp() {
        notchPet.stop()
        supervisor.stopIfOwned()
        NSApp.terminate(nil)
    }

    // MARK: - WKNavigationDelegate & Downloads

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = navigationAction.request.url else {
            decisionHandler(.allow)
            return
        }
        let scheme = url.scheme?.lowercased() ?? ""
        if scheme == "about" || scheme == "data" {
            decisionHandler(.allow)
            return
        }
        let host = url.host?.lowercased() ?? ""
        let isLocal = (host == "127.0.0.1" || host == "localhost") && url.port == 8765
        if !isLocal {
            NSWorkspace.shared.open(url)
            decisionHandler(.cancel)
            return
        }
        if navigationAction.navigationType == .linkActivated, !isMainAppLocalPath(url), !navigationAction.shouldPerformDownload {
            NSWorkspace.shared.open(url)
            decisionHandler(.cancel)
            return
        }
        if navigationAction.shouldPerformDownload {
            decisionHandler(.download)
            return
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse, decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        if let http = navigationResponse.response as? HTTPURLResponse,
           let disp = http.value(forHTTPHeaderField: "Content-Disposition")?.lowercased(),
           disp.contains("attachment") {
            decisionHandler(.download)
            return
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        let downloadsDir = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first
            ?? FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Downloads")
        let cleanName = suggestedFilename.isEmpty ? "veeco-artifact" : suggestedFilename
        var dest = downloadsDir.appendingPathComponent(cleanName)
        let stem = dest.deletingPathExtension().lastPathComponent
        let ext = dest.pathExtension
        var idx = 1
        while FileManager.default.fileExists(atPath: dest.path) {
            let nextName = ext.isEmpty ? "\(stem)-\(idx)" : "\(stem)-\(idx).\(ext)"
            dest = downloadsDir.appendingPathComponent(nextName)
            idx += 1
        }
        downloadDestinations[ObjectIdentifier(download)] = dest
        completionHandler(dest)
    }

    func downloadDidFinish(_ download: WKDownload) {
        if let dest = downloadDestinations.removeValue(forKey: ObjectIdentifier(download)) {
            NSWorkspace.shared.activateFileViewerSelecting([dest])
        }
    }

    // MARK: - WKUIDelegate (Open Panels & target="_blank")

    func webView(
        _ webView: WKWebView,
        runOpenPanelWith parameters: WKOpenPanelParameters,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping ([URL]?) -> Void
    ) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.canChooseFiles = true
        panel.beginSheetModal(for: window) { response in
            completionHandler(response == .OK ? panel.urls : nil)
        }
    }

    func webView(
        _ webView: WKWebView,
        createWebViewWith configuration: WKWebViewConfiguration,
        for navigationAction: WKNavigationAction,
        windowFeatures: WKWindowFeatures
    ) -> WKWebView? {
        if let url = navigationAction.request.url {
            let host = url.host?.lowercased() ?? ""
            if (host == "127.0.0.1" || host == "localhost") && url.port == 8765 && isMainAppLocalPath(url) {
                webView.load(URLRequest(url: url))
            } else {
                NSWorkspace.shared.open(url)
            }
        }
        return nil
    }
}
