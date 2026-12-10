import AppKit
import Foundation
import QuartzCore
import WebKit

@MainActor
final class EmbeddedBrowserController: NSObject, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    private final class BrowserTab {
        let id: String
        let webView: WKWebView
        var title: String = "新标签页"
        var url: String = "about:blank"
        var canGoBack: Bool = false
        var canGoForward: Bool = false
        var isLoading: Bool = false
        var observations: [NSKeyValueObservation] = []

        init(id: String, webView: WKWebView) {
            self.id = id
            self.webView = webView
        }
    }

    private final class MenuTarget: NSObject {
        var selectedId: String?
        @objc func handleSelect(_ sender: NSMenuItem) {
            selectedId = sender.representedObject as? String
        }
    }

    weak var parentWebView: WKWebView?
    private let hostView: NSView
    private let dataStore = WKWebsiteDataStore.default()
    private var tabs: [BrowserTab] = []
    private var activeTabId: String = ""
    private var tabSeq: Int = 0
    private var downloadDestinations: [ObjectIdentifier: URL] = [:]
    private var pendingEventWork: DispatchWorkItem?

    override init() {
        self.hostView = NSView(frame: .zero)
        super.init()
        hostView.wantsLayer = true
        hostView.layer?.masksToBounds = true
        hostView.isHidden = true
    }

    func attach(to parent: WKWebView) {
        parentWebView = parent
        if hostView.superview !== parent {
            hostView.removeFromSuperview()
            parent.addSubview(hostView)
        }
    }

    func syncFrame(visible: Bool, x: CGFloat, y: CGFloat, width: CGFloat, height: CGFloat, cornerRadius: CGFloat) {
        guard let parent = parentWebView else { return }
        attach(to: parent)
        if !visible || width < 40 || height < 40 {
            CATransaction.begin()
            CATransaction.setDisableActions(true)
            hostView.isHidden = true
            CATransaction.commit()
            return
        }
        let clampedW = max(40, min(parent.bounds.width, width))
        let clampedH = max(40, min(parent.bounds.height, height))
        let nsY = parent.isFlipped ? y : (parent.bounds.height - y - clampedH)
        let targetFrame = NSRect(x: x, y: nsY, width: clampedW, height: clampedH)
        ensureTab()
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        if hostView.frame != targetFrame {
            hostView.frame = targetFrame
        }
        hostView.layer?.cornerRadius = max(0, cornerRadius)
        if let active = currentTab() {
            let bounds = hostView.bounds
            if active.webView.frame != bounds {
                active.webView.frame = bounds
            }
        }
        hostView.isHidden = false
        CATransaction.commit()
    }

    @discardableResult
    func ensureTab(initialURL: String? = nil) -> [String: Any] {
        if tabs.isEmpty {
            let tab = createTab(configuration: nil, activate: true)
            if let raw = initialURL, !raw.isEmpty, raw != "about:blank" {
                load(urlString: raw, into: tab)
            }
        } else if currentTab() == nil, let first = tabs.first {
            activateTab(id: first.id)
        }
        return snapshotState()
    }

    func navigate(url: String, tabId: String? = nil) -> [String: Any] {
        ensureTab()
        let target: BrowserTab?
        if let tid = tabId, !tid.isEmpty {
            target = tabs.first(where: { $0.id == tid }) ?? currentTab()
        } else {
            target = currentTab()
        }
        guard let tab = target else { return snapshotState() }
        if tab.id != activeTabId {
            activateTab(id: tab.id)
        }
        load(urlString: url, into: tab)
        return snapshotState()
    }

    func newTab(url: String? = nil) -> [String: Any] {
        let tab = createTab(configuration: nil, activate: true)
        if let raw = url, !raw.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty, raw != "about:blank" {
            load(urlString: raw, into: tab)
        }
        scheduleStateEvent()
        return snapshotState()
    }

    @discardableResult
    func activateTab(id: String) -> [String: Any] {
        guard let target = tabs.first(where: { $0.id == id }) else {
            return snapshotState()
        }
        activeTabId = target.id
        for tab in tabs {
            tab.webView.isHidden = (tab.id != target.id)
        }
        target.webView.frame = hostView.bounds
        scheduleStateEvent()
        return snapshotState()
    }

    var isVisible: Bool {
        !hostView.isHidden && hostView.superview != nil
    }

    func closeActiveTabFromShortcut() -> Bool {
        guard isVisible else { return false }
        guard let cur = currentTab() else {
            hostView.isHidden = true
            parentWebView?.evaluateJavaScript(
                "window.__apliotNativeBrowserClosePanel && window.__apliotNativeBrowserClosePanel({reason:'shortcut-empty'})",
                completionHandler: nil
            )
            return true
        }
        let wasLast = tabs.count <= 1
        _ = closeTab(id: cur.id)
        if wasLast {
            hostView.isHidden = true
            parentWebView?.evaluateJavaScript(
                "window.__apliotNativeBrowserClosePanel && window.__apliotNativeBrowserClosePanel({reason:'shortcut-last-tab'})",
                completionHandler: nil
            )
        }
        return true
    }

    func closeTab(id: String) -> [String: Any] {
        guard let idx = tabs.firstIndex(where: { $0.id == id }) else {
            return snapshotState()
        }
        if tabs.count <= 1 {
            let tab = tabs[0]
            tab.url = "about:blank"
            tab.title = "新标签页"
            if let blank = URL(string: "about:blank") {
                tab.webView.load(URLRequest(url: blank))
            }
            scheduleStateEvent()
            return snapshotState()
        }
        let removed = tabs.remove(at: idx)
        removed.observations.removeAll()
        removed.webView.stopLoading()
        removed.webView.removeFromSuperview()
        if activeTabId == removed.id {
            let nextIdx = min(idx, tabs.count - 1)
            activateTab(id: tabs[nextIdx].id)
        } else {
            scheduleStateEvent()
        }
        return snapshotState()
    }

    func nav(op: String) -> [String: Any] {
        guard let tab = currentTab() else { return snapshotState() }
        switch op {
        case "back":
            if tab.webView.canGoBack { tab.webView.goBack() }
        case "forward":
            if tab.webView.canGoForward { tab.webView.goForward() }
        case "reload":
            tab.webView.reload()
        case "stop":
            tab.webView.stopLoading()
        default:
            break
        }
        scheduleStateEvent()
        return snapshotState()
    }

    func resetData(completion: @escaping ([String: Any]) -> Void) {
        let allTypes = WKWebsiteDataStore.allWebsiteDataTypes()
        dataStore.removeData(ofTypes: allTypes, modifiedSince: .distantPast) { [weak self] in
            Task { @MainActor in
                guard let self else {
                    completion([:])
                    return
                }
                for tab in self.tabs {
                    tab.observations.removeAll()
                    tab.webView.stopLoading()
                    tab.webView.removeFromSuperview()
                }
                self.tabs.removeAll()
                self.activeTabId = ""
                let state = self.ensureTab()
                self.scheduleStateEvent()
                completion(state)
            }
        }
    }

    func snapshotState() -> [String: Any] {
        let tabDicts: [[String: Any]] = tabs.map { tab in
            [
                "id": tab.id,
                "title": tab.title.isEmpty ? (tab.url == "about:blank" ? "新标签页" : tab.url) : tab.title,
                "url": tab.url,
                "canGoBack": tab.canGoBack,
                "canGoForward": tab.canGoForward,
                "isLoading": tab.isLoading,
            ]
        }
        let active = currentTab()
        return [
            "mode": "native",
            "tabs": tabDicts,
            "active_tab_id": active?.id ?? activeTabId,
            "canGoBack": active?.canGoBack ?? false,
            "canGoForward": active?.canGoForward ?? false,
            "isLoading": active?.isLoading ?? false,
        ]
    }

    func showPopupMenu(items: [[String: Any]], x: CGFloat, y: CGFloat, completion: @escaping (String?) -> Void) {
        guard let parent = parentWebView else {
            completion(nil)
            return
        }
        let menu = NSMenu()
        menu.autoenablesItems = false
        let target = MenuTarget()
        for item in items {
            let kind = (item["type"] as? String) ?? "item"
            if kind == "separator" {
                menu.addItem(.separator())
                continue
            }
            let title = (item["label"] as? String) ?? ""
            let id = (item["id"] as? String) ?? ""
            let checked = (item["checked"] as? Bool) ?? false
            let disabled = (item["disabled"] as? Bool) ?? false
            let mi = NSMenuItem(title: title, action: #selector(MenuTarget.handleSelect(_:)), keyEquivalent: "")
            mi.target = target
            mi.representedObject = id
            mi.state = checked ? .on : .off
            mi.isEnabled = !disabled
            menu.addItem(mi)
        }
        let nsY = parent.isFlipped ? y : (parent.bounds.height - y)
        menu.popUp(positioning: nil, at: NSPoint(x: x, y: nsY), in: parent)
        completion(target.selectedId)
    }

    private func currentTab() -> BrowserTab? {
        if !activeTabId.isEmpty, let found = tabs.first(where: { $0.id == activeTabId }) {
            return found
        }
        return tabs.first
    }

    private func createTab(configuration: WKWebViewConfiguration?, activate: Bool) -> BrowserTab {
        tabSeq += 1
        let tid = "ntab-\(tabSeq)"
        let cfg = configuration ?? WKWebViewConfiguration()
        if configuration == nil {
            cfg.websiteDataStore = dataStore
            cfg.preferences.setValue(true, forKey: "developerExtrasEnabled")
        }
        let wv = WKWebView(frame: hostView.bounds, configuration: cfg)
        wv.autoresizingMask = [.width, .height]
        wv.allowsBackForwardNavigationGestures = true
        wv.navigationDelegate = self
        wv.uiDelegate = self
        wv.customUserAgent = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15"
        hostView.addSubview(wv)

        let tab = BrowserTab(id: tid, webView: wv)
        observeTab(tab)
        tabs.append(tab)
        if activate || activeTabId.isEmpty {
            activeTabId = tid
            for other in tabs {
                other.webView.isHidden = (other.id != tid)
            }
        } else {
            wv.isHidden = true
        }
        return tab
    }

    private func observeTab(_ tab: BrowserTab) {
        let wv = tab.webView
        let tabId = tab.id
        tab.observations = [
            wv.observe(\.title, options: [.new]) { [weak self] webView, _ in
                Task { @MainActor in
                    guard let self, let tab = self.tabs.first(where: { $0.id == tabId }) else { return }
                    let t = (webView.title ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
                    if !t.isEmpty { tab.title = t }
                    self.scheduleStateEvent()
                }
            },
            wv.observe(\.url, options: [.new]) { [weak self] webView, _ in
                Task { @MainActor in
                    guard let self, let tab = self.tabs.first(where: { $0.id == tabId }) else { return }
                    let u = webView.url?.absoluteString ?? "about:blank"
                    tab.url = u.isEmpty ? "about:blank" : u
                    if tab.url == "about:blank" {
                        tab.title = "新标签页"
                    }
                    self.scheduleStateEvent()
                }
            },
            wv.observe(\.canGoBack, options: [.new]) { [weak self] webView, _ in
                Task { @MainActor in
                    guard let self, let tab = self.tabs.first(where: { $0.id == tabId }) else { return }
                    tab.canGoBack = webView.canGoBack
                    self.scheduleStateEvent()
                }
            },
            wv.observe(\.canGoForward, options: [.new]) { [weak self] webView, _ in
                Task { @MainActor in
                    guard let self, let tab = self.tabs.first(where: { $0.id == tabId }) else { return }
                    tab.canGoForward = webView.canGoForward
                    self.scheduleStateEvent()
                }
            },
            wv.observe(\.isLoading, options: [.new]) { [weak self] webView, _ in
                Task { @MainActor in
                    guard let self, let tab = self.tabs.first(where: { $0.id == tabId }) else { return }
                    tab.isLoading = webView.isLoading
                    self.scheduleStateEvent()
                }
            },
        ]
    }

    private func load(urlString: String, into tab: BrowserTab) {
        guard let targetURL = normalizeURL(urlString) else { return }
        tab.url = targetURL.absoluteString
        if tab.url == "about:blank" {
            tab.title = "新标签页"
        }
        tab.webView.load(URLRequest(url: targetURL))
        scheduleStateEvent()
    }

    private func normalizeURL(_ raw: String) -> URL? {
        let s = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        if s.isEmpty || s == "about:blank" {
            return URL(string: "about:blank")
        }
        if s.contains("://") || s.hasPrefix("about:") {
            return URL(string: s)
        }
        let hostPart = s.split(separator: "/", maxSplits: 1, omittingEmptySubsequences: false).first
            .map(String.init)?.lowercased() ?? ""
        if hostPart == "localhost"
            || hostPart.hasPrefix("localhost:")
            || hostPart == "127.0.0.1"
            || hostPart.hasPrefix("127.0.0.1:")
            || hostPart == "0.0.0.0"
            || hostPart.hasPrefix("0.0.0.0:")
            || hostPart == "[::1]"
            || hostPart.hasPrefix("[::1]:") {
            return URL(string: "http://" + s)
        }
        return URL(string: "https://" + s)
    }

    private func scheduleStateEvent() {
        pendingEventWork?.cancel()
        let work = DispatchWorkItem { [weak self] in
            self?.pushStateEvent()
        }
        pendingEventWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.04, execute: work)
    }

    private func pushStateEvent() {
        guard let parent = parentWebView else { return }
        let payload = snapshotState()
        guard let data = try? JSONSerialization.data(withJSONObject: payload, options: []),
              let json = String(data: data, encoding: .utf8) else {
            return
        }
        parent.evaluateJavaScript("window.__apliotNativeBrowserEvent && window.__apliotNativeBrowserEvent(\(json));", completionHandler: nil)
    }

    // MARK: - WKNavigationDelegate

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        if let tab = tabs.first(where: { $0.webView === webView }) {
            let t = (webView.title ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            if !t.isEmpty { tab.title = t }
            tab.url = webView.url?.absoluteString ?? tab.url
            tab.canGoBack = webView.canGoBack
            tab.canGoForward = webView.canGoForward
            tab.isLoading = false
        }
        scheduleStateEvent()
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if let url = navigationAction.request.url,
           let scheme = url.scheme?.lowercased(),
           !["http", "https", "about", "blob", "data"].contains(scheme) {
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
        let cleanName = suggestedFilename.isEmpty ? "download" : suggestedFilename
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

    // MARK: - WKUIDelegate

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        let tab = createTab(configuration: configuration, activate: true)
        if let url = navigationAction.request.url {
            tab.url = url.absoluteString
        }
        scheduleStateEvent()
        return tab.webView
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        guard let win = parentWebView?.window else {
            completionHandler(nil)
            return
        }
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.canChooseFiles = true
        panel.beginSheetModal(for: win) { resp in
            completionHandler(resp == .OK ? panel.urls : nil)
        }
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        guard let win = parentWebView?.window else {
            completionHandler()
            return
        }
        let alert = NSAlert()
        alert.messageText = frame.request.url?.host ?? "网页提示"
        alert.informativeText = message
        alert.addButton(withTitle: "确定")
        alert.beginSheetModal(for: win) { _ in completionHandler() }
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        guard let win = parentWebView?.window else {
            completionHandler(false)
            return
        }
        let alert = NSAlert()
        alert.messageText = frame.request.url?.host ?? "网页确认"
        alert.informativeText = message
        alert.addButton(withTitle: "确定")
        alert.addButton(withTitle: "取消")
        alert.beginSheetModal(for: win) { resp in
            completionHandler(resp == .alertFirstButtonReturn)
        }
    }
}
