import Foundation
import Network
import SwiftUI

@MainActor
final class ConnectionManager: ObservableObject {
    @Published var profile: HostProfile?
    @Published var activeURL: URL?
    @Published var activeChannel: ActiveChannel = .offline
    @Published var isProbing: Bool = false
    @Published var statusMessage: String = ""
    @Published var discoveredHosts: [DiscoveredBonjourHost] = []
    @Published var pendingPairCode: String?
    @Published var reloadNonce: Int = 0
    @Published var showScanner: Bool = false

    private var bonjourBrowser: NWBrowser?
    private let pathMonitor = NWPathMonitor()
    private let monitorQueue = DispatchQueue(label: "com.veeco.mobile.netmonitor")
    private var lastPathSummary: String = ""

    init() {
        self.profile = KeychainStore.loadProfile()
        startNetworkMonitor()
        startBonjourDiscovery()
        if profile != nil {
            Task { await resolveEndpoint(forceReload: false) }
        }
    }

    deinit {
        bonjourBrowser?.cancel()
        pathMonitor.cancel()
    }

    var isCertPinned: Bool {
        guard let p = profile else { return false }
        return p.normalizedFingerprint.count == 64
    }

    var connectionBridgePayload: [String: Any] {
        [
            "channel": activeChannel.rawValue,
            "channelLabel": activeChannel.displayLabel,
            "pinned": isCertPinned,
            "hostname": profile?.hostname ?? "",
            "lanURL": profile?.lanURL ?? "",
            "tailscaleURL": profile?.tailscaleURL ?? "",
            "preference": profile?.preference.rawValue ?? "auto",
            "activeURL": activeURL?.absoluteString ?? "",
        ]
    }

    func applyPairInput(_ raw: String) -> Bool {
        guard let parsed = PairPayload.parse(raw) else {
            statusMessage = "无法识别配对二维码或链接"
            return false
        }
        var next = profile ?? HostProfile(
            hostname: parsed.hostname,
            lanURL: "",
            tailscaleURL: "",
            certSHA256: "",
            preference: .auto
        )
        if !parsed.hostname.isEmpty { next.hostname = parsed.hostname }
        if !parsed.lanURL.isEmpty { next.lanURL = parsed.lanURL }
        if !parsed.tailscaleURL.isEmpty { next.tailscaleURL = parsed.tailscaleURL }
        if parsed.certSHA256.count == 64 { next.certSHA256 = parsed.certSHA256 }

        profile = next
        KeychainStore.saveProfile(next)
        if !parsed.code.isEmpty {
            pendingPairCode = parsed.code
        }
        statusMessage = "已绑定 \(next.hostname)，正在连接…"
        Task { await resolveEndpoint(forceReload: true) }
        return true
    }

    func saveManualConfig(hostname: String, lanURL: String, tailscaleURL: String, certSHA256: String, pairCode: String) -> Bool {
        let cleanLan = PairPayload.normalizeBaseURL(lanURL)
        let cleanTS = PairPayload.normalizeBaseURL(tailscaleURL)
        guard !cleanLan.isEmpty || !cleanTS.isEmpty else {
            statusMessage = "请至少填写有效的局域网或 Tailscale HTTPS 地址"
            return false
        }
        let host = hostname.trimmingCharacters(in: .whitespacesAndNewlines)
        let cleanFP = certSHA256.lowercased().filter { $0.isHexDigit }
        let next = HostProfile(
            hostname: host.isEmpty ? PairPayload.extractHostLabel(from: cleanLan.isEmpty ? cleanTS : cleanLan) : host,
            lanURL: cleanLan,
            tailscaleURL: cleanTS,
            certSHA256: cleanFP,
            preference: profile?.preference ?? .auto
        )
        profile = next
        KeychainStore.saveProfile(next)
        let code = pairCode.trimmingCharacters(in: .whitespacesAndNewlines)
        if !code.isEmpty {
            pendingPairCode = code
        }
        Task { await resolveEndpoint(forceReload: true) }
        return true
    }

    func switchPreference(_ pref: EndpointPreference) {
        guard var current = profile else { return }
        current.preference = pref
        profile = current
        KeychainStore.saveProfile(current)
        Task { await resolveEndpoint(forceReload: true) }
    }

    func unbindProfile() {
        KeychainStore.clearProfile()
        profile = nil
        activeURL = nil
        activeChannel = .offline
        pendingPairCode = nil
        statusMessage = ""
    }

    func resolveEndpoint(forceReload: Bool) async {
        guard let current = profile, current.hasAnyEndpoint else {
            activeChannel = .offline
            activeURL = nil
            return
        }
        isProbing = true
        defer { isProbing = false }

        let candidates = buildCandidates(for: current)
        for (channel, baseStr) in candidates {
            if await probeHealth(baseURLString: baseStr, pinnedSHA256: current.normalizedFingerprint) {
                let target = buildEntryURL(baseURLString: baseStr, pairCode: pendingPairCode)
                let changed = (activeURL?.host != target?.host) || (activeURL?.port != target?.port) || (pendingPairCode != nil)
                activeChannel = channel
                activeURL = target
                statusMessage = ""
                if pendingPairCode != nil {
                    pendingPairCode = nil
                }
                if forceReload || changed {
                    reloadNonce += 1
                }
                return
            }
        }

        // Keep fallback URL visible if user wants manual retry, mark offline
        activeChannel = .offline
        statusMessage = "当前无法连回 \(current.hostname)。请确认 Mac 开机联网不休眠；外出时请确认已开启 Tailscale。"
    }

    private func buildCandidates(for profile: HostProfile) -> [(ActiveChannel, String)] {
        var list: [(ActiveChannel, String)] = []
        let lan = profile.lanURL.trimmingCharacters(in: .whitespacesAndNewlines)
        let ts = profile.tailscaleURL.trimmingCharacters(in: .whitespacesAndNewlines)

        // Include any Bonjour-discovered host matching our pinned cert prefix or hostname
        let bonjourMatch = discoveredHosts.first { item in
            guard !item.httpsURL.isEmpty else { return false }
            if !profile.normalizedFingerprint.isEmpty && !item.fingerprintPrefix.isEmpty {
                return profile.normalizedFingerprint.hasPrefix(item.fingerprintPrefix)
            }
            return item.name.localizedCaseInsensitiveContains(profile.hostname)
        }

        switch profile.preference {
        case .tailscale:
            if !ts.isEmpty { list.append((.tailscale, ts)) }
            if !lan.isEmpty { list.append((.lan, lan)) }
            if let bj = bonjourMatch, bj.httpsURL != lan { list.append((.bonjour, bj.httpsURL)) }
        case .lan:
            if !lan.isEmpty { list.append((.lan, lan)) }
            if let bj = bonjourMatch, bj.httpsURL != lan { list.append((.bonjour, bj.httpsURL)) }
            if !ts.isEmpty { list.append((.tailscale, ts)) }
        case .auto:
            if !lan.isEmpty { list.append((.lan, lan)) }
            if let bj = bonjourMatch, bj.httpsURL != lan { list.append((.bonjour, bj.httpsURL)) }
            if !ts.isEmpty { list.append((.tailscale, ts)) }
        }
        return list
    }

    private func buildEntryURL(baseURLString: String, pairCode: String?) -> URL? {
        var clean = baseURLString.trimmingCharacters(in: .whitespacesAndNewlines)
        while clean.hasSuffix("/") { clean.removeLast() }
        if let code = pairCode, !code.isEmpty,
           let encoded = code.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) {
            return URL(string: "\(clean)/#pair=\(encoded)")
        }
        return URL(string: "\(clean)/")
    }

    private func probeHealth(baseURLString: String, pinnedSHA256: String) async -> Bool {
        var clean = baseURLString
        while clean.hasSuffix("/") { clean.removeLast() }
        guard let url = URL(string: "\(clean)/health") else { return false }

        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 1.8
        config.timeoutIntervalForResource = 2.5
        let delegate = PinnedProbeDelegate(pinnedSHA256: pinnedSHA256)
        let session = URLSession(configuration: config, delegate: delegate, delegateQueue: nil)
        defer { session.invalidateAndCancel() }

        var request = URLRequest(url: url)
        request.cachePolicy = .reloadIgnoringLocalCacheData
        do {
            let (data, response) = try await session.data(for: request)
            guard let http = response as? HTTPURLResponse, (200...299).contains(http.statusCode) else {
                return false
            }
            if let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
               let ok = obj["ok"] as? Bool {
                return ok
            }
            return true
        } catch {
            return false
        }
    }

    private func startNetworkMonitor() {
        pathMonitor.pathUpdateHandler = { [weak self] path in
            let summary = "\(path.status)-\(path.usesInterfaceType(.wifi))-\(path.usesInterfaceType(.cellular))"
            Task { @MainActor [weak self] in
                guard let self else { return }
                guard summary != self.lastPathSummary else { return }
                self.lastPathSummary = summary
                if path.status == .satisfied && self.profile != nil {
                    await self.resolveEndpoint(forceReload: false)
                }
            }
        }
        pathMonitor.start(queue: monitorQueue)
    }

    private func startBonjourDiscovery() {
        let params = NWParameters.tcp
        params.includePeerToPeer = true
        let browser = NWBrowser(for: .bonjour(type: "_veeco._tcp", domain: "local."), using: params)
        browser.browseResultsChangedHandler = { [weak self] results, _ in
            Task { @MainActor [weak self] in
                guard let self else { return }
                var next: [DiscoveredBonjourHost] = []
                for result in results {
                    guard case let .service(name, _, _, _) = result.endpoint else { continue }
                    var port = 8766
                    var fpPrefix = ""
                    if case let .bonjour(txt) = result.metadata {
                        if let pStr = txt["port"], let pVal = Int(pStr) { port = pVal }
                        if let fStr = txt["fp"] { fpPrefix = fStr.lowercased() }
                    }
                    let existing = self.discoveredHosts.first { $0.id == name }
                    next.append(DiscoveredBonjourHost(
                        id: name,
                        name: name,
                        resolvedHost: existing?.resolvedHost ?? "",
                        port: port,
                        fingerprintPrefix: fpPrefix
                    ))
                    if existing?.resolvedHost.isEmpty ?? true {
                        self.resolveBonjourEndpoint(name: name, endpoint: result.endpoint)
                    }
                }
                self.discoveredHosts = next
            }
        }
        browser.start(queue: monitorQueue)
        bonjourBrowser = browser
    }

    private func resolveBonjourEndpoint(name: String, endpoint: NWEndpoint) {
        let conn = NWConnection(to: endpoint, using: .tcp)
        conn.stateUpdateHandler = { [weak self] state in
            if case .ready = state {
                if let remote = conn.currentPath?.remoteEndpoint,
                   case let .hostPort(host, port) = remote {
                    let hostStr = Self.extractIPv4(from: host)
                    let portVal = Int(port.rawValue)
                    Task { @MainActor [weak self] in
                        guard let self, !hostStr.isEmpty else { return }
                        if let idx = self.discoveredHosts.firstIndex(where: { $0.id == name }) {
                            self.discoveredHosts[idx].resolvedHost = hostStr
                            if portVal > 0 { self.discoveredHosts[idx].port = portVal }
                        }
                    }
                }
                conn.cancel()
            } else if case .failed = state {
                conn.cancel()
            }
        }
        conn.start(queue: monitorQueue)
    }

    private nonisolated static func extractIPv4(from host: NWEndpoint.Host) -> String {
        switch host {
        case .ipv4(let addr):
            return "\(addr)".split(separator: "%").first.map(String.init) ?? ""
        case .name(let name, _):
            return name
        default:
            return ""
        }
    }
}
