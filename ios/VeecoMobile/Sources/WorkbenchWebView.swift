import SwiftUI
import UIKit
import UserNotifications
@preconcurrency import WebKit

struct WorkbenchWebView: UIViewRepresentable {
    @ObservedObject var manager: ConnectionManager

    func makeCoordinator() -> Coordinator {
        Coordinator(manager: manager)
    }

    func makeUIView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .default()
        config.allowsInlineMediaPlayback = true

        let ucc = WKUserContentController()
        let bootstrapJS = buildBootstrapScript(payload: manager.connectionBridgePayload)
        ucc.addUserScript(WKUserScript(source: bootstrapJS, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        ucc.add(context.coordinator, name: "apliotNative")
        config.userContentController = ucc

        let webView = WKWebView(frame: .zero, configuration: config)
        webView.navigationDelegate = context.coordinator
        webView.uiDelegate = context.coordinator
        webView.allowsBackForwardNavigationGestures = true
        webView.scrollView.contentInsetAdjustmentBehavior = .never
        webView.isOpaque = false
        webView.backgroundColor = .systemBackground

        let refresh = UIRefreshControl()
        refresh.addTarget(context.coordinator, action: #selector(Coordinator.handlePullToRefresh(_:)), for: .valueChanged)
        webView.scrollView.refreshControl = refresh

        context.coordinator.webView = webView
        if let url = manager.activeURL {
            context.coordinator.lastLoadedURL = url
            context.coordinator.lastReloadNonce = manager.reloadNonce
            webView.load(URLRequest(url: url))
        }
        return webView
    }

    func updateUIView(_ webView: WKWebView, context: Context) {
        context.coordinator.manager = manager
        if let url = manager.activeURL {
            if context.coordinator.lastReloadNonce != manager.reloadNonce
                || context.coordinator.lastLoadedURL?.host != url.host
                || context.coordinator.lastLoadedURL?.port != url.port {
                context.coordinator.lastLoadedURL = url
                context.coordinator.lastReloadNonce = manager.reloadNonce
                webView.load(URLRequest(url: url))
            }
        }
        context.coordinator.pushConnectionStateToJS()
    }

    private func buildBootstrapScript(payload: [String: Any]) -> String {
        let jsonData = (try? JSONSerialization.data(withJSONObject: payload)) ?? Data("{}".utf8)
        let jsonStr = String(data: jsonData, encoding: .utf8) ?? "{}"
        return """
        window.__APLIOT_NATIVE_HOST__ = {
          platform: 'ios',
          capabilities: {
            haptics: true,
            qrScan: true,
            share: true,
            dualChannel: true,
            certPinning: true,
            pushReady: true
          },
          connection: \(jsonStr)
        };
        """
    }

    @MainActor
    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
        var manager: ConnectionManager
        weak var webView: WKWebView?
        var lastLoadedURL: URL?
        var lastReloadNonce: Int = -1

        init(manager: ConnectionManager) {
            self.manager = manager
        }

        @objc func handlePullToRefresh(_ sender: UIRefreshControl) {
            webView?.reload()
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) {
                sender.endRefreshing()
            }
        }

        func pushConnectionStateToJS() {
            guard let webView,
                  let data = try? JSONSerialization.data(withJSONObject: manager.connectionBridgePayload),
                  let json = String(data: data, encoding: .utf8) else { return }
            webView.evaluateJavaScript("window.__apliotOnMobileConnection && window.__apliotOnMobileConnection(\(json));", completionHandler: nil)
        }

        func webView(
            _ webView: WKWebView,
            didReceive challenge: URLAuthenticationChallenge,
            completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void
        ) {
            guard challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust,
                  let trust = challenge.protectionSpace.serverTrust else {
                completionHandler(.performDefaultHandling, nil)
                return
            }
            let host = challenge.protectionSpace.host
            let pin = manager.profile?.normalizedFingerprint ?? ""
            if CertificatePinning.evaluate(serverTrust: trust, host: host, pinnedSHA256: pin) {
                completionHandler(.useCredential, URLCredential(trust: trust))
            } else {
                completionHandler(.cancelAuthenticationChallenge, nil)
            }
        }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            pushConnectionStateToJS()
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            let nsErr = error as NSError
            if nsErr.code == NSURLErrorCancelled { return }
            Task { @MainActor in
                await manager.resolveEndpoint(forceReload: false)
            }
        }

        func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
            guard message.name == "apliotNative",
                  let body = message.body as? [String: Any],
                  let reqId = body["id"] as? String,
                  let action = body["action"] as? String else {
                return
            }
            let params = body["params"] as? [String: Any] ?? [:]

            switch action {
            case "haptic":
                triggerHaptic(style: params["style"] as? String ?? "light")
                resolveCallback(reqId: reqId, ok: true, payload: ["ok": true])

            case "scanPairQr":
                manager.showScanner = true
                resolveCallback(reqId: reqId, ok: true, payload: ["ok": true])

            case "connectionInfo":
                resolveCallback(reqId: reqId, ok: true, payload: manager.connectionBridgePayload)

            case "switchEndpoint":
                let modeRaw = (params["mode"] as? String ?? "auto").lowercased()
                let pref = EndpointPreference(rawValue: modeRaw) ?? .auto
                manager.switchPreference(pref)
                resolveCallback(reqId: reqId, ok: true, payload: ["ok": true, "mode": pref.rawValue])

            case "share":
                let title = params["title"] as? String ?? "Veeco"
                let text = params["text"] as? String ?? ""
                let urlStr = params["url"] as? String ?? ""
                presentShare(title: title, text: text, urlString: urlStr)
                resolveCallback(reqId: reqId, ok: true, payload: ["ok": true])

            case "openExternal":
                if let urlStr = params["url"] as? String, let url = URL(string: urlStr) {
                    UIApplication.shared.open(url)
                }
                resolveCallback(reqId: reqId, ok: true, payload: ["ok": true])

            case "requestPushPermission":
                UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .badge, .sound]) { granted, err in
                    Task { @MainActor in
                        if let err {
                            self.resolveCallback(reqId: reqId, ok: false, payload: ["error": err.localizedDescription])
                        } else {
                            if granted { UIApplication.shared.registerForRemoteNotifications() }
                            self.resolveCallback(reqId: reqId, ok: true, payload: ["granted": granted])
                        }
                    }
                }

            default:
                resolveCallback(reqId: reqId, ok: false, payload: ["error": "iOS 暂不支持原生指令: \(action)"])
            }
        }

        private func triggerHaptic(style: String) {
            switch style {
            case "selection":
                UISelectionFeedbackGenerator().selectionChanged()
            case "success":
                UINotificationFeedbackGenerator().notificationOccurred(.success)
            case "warning":
                UINotificationFeedbackGenerator().notificationOccurred(.warning)
            case "error":
                UINotificationFeedbackGenerator().notificationOccurred(.error)
            case "medium":
                UIImpactFeedbackGenerator(style: .medium).impactOccurred()
            default:
                UIImpactFeedbackGenerator(style: .light).impactOccurred()
            }
        }

        private func presentShare(title: String, text: String, urlString: String) {
            var items: [Any] = []
            if !text.isEmpty { items.append(text) }
            else if !title.isEmpty { items.append(title) }
            if let url = URL(string: urlString), !urlString.isEmpty { items.append(url) }
            guard !items.isEmpty,
                  let scene = UIApplication.shared.connectedScenes.first as? UIWindowScene,
                  let root = scene.windows.first(where: { $0.isKeyWindow })?.rootViewController else {
                return
            }
            let vc = UIActivityViewController(activityItems: items, applicationActivities: nil)
            root.present(vc, animated: true)
        }

        private func resolveCallback(reqId: String, ok: Bool, payload: [String: Any]) {
            guard let webView,
                  let data = try? JSONSerialization.data(withJSONObject: payload),
                  let json = String(data: data, encoding: .utf8) else {
                return
            }
            let escapedId = reqId.replacingOccurrences(of: "'", with: "\\'")
            let js = "window.__apliotNativeCallback && window.__apliotNativeCallback('\(escapedId)', \(ok ? "true" : "false"), \(json));"
            webView.evaluateJavaScript(js, completionHandler: nil)
        }
    }
}
