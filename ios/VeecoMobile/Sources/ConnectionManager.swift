import Foundation
import Network
import Observation
import SwiftUI

@MainActor
@Observable
final class ConnectionManager {
    var profile: HostProfile?
    var activeURL: URL?
    var activeChannel: ActiveChannel = .offline
    var isProbing: Bool = false
    var hasCompletedInitialProbe: Bool = false
    var statusMessage: String = ""
    var discoveredHosts: [DiscoveredBonjourHost] = []
    var pendingPairCode: String?
    var sessionToken: String?
    var requiresPairing: Bool = false
    var showScanner: Bool = false
    var showManualConfig: Bool = false

    private var bonjourBrowser: NWBrowser?
    private let pathMonitor = NWPathMonitor()
    private let monitorQueue = DispatchQueue(label: "com.veeco.mobile.netmonitor")
    private var lastPathSummary: String = ""
    private var isOnCellularOnly: Bool = false

    var onReadyForSync: (@MainActor () async -> Void)?
    var onProfileUnbound: (@MainActor () -> Void)?
    var healthProbeHandler: (@Sendable (String, String) async -> Bool)?

    private var lastWorkingBaseURL: String? {
        get {
            guard let key = workingURLDefaultsKey else { return nil }
            return UserDefaults.standard.string(forKey: key)
        }
        set {
            guard let key = workingURLDefaultsKey else { return }
            if let newValue, !newValue.isEmpty {
                UserDefaults.standard.set(newValue, forKey: key)
            } else {
                UserDefaults.standard.removeObject(forKey: key)
            }
        }
    }

    private var workingURLDefaultsKey: String? {
        guard let p = profile else { return nil }
        return "veeco.ios.last_channel.\(p.hostname).\(p.normalizedFingerprint.prefix(16))"
    }

    init() {
        self.profile = KeychainStore.loadProfile()
        self.sessionToken = KeychainStore.loadSessionToken()
        #if targetEnvironment(simulator)
        applySimulatorLaunchOverridesIfPresent()
        #endif
        startNetworkMonitor()
        startBonjourDiscovery()
        if profile != nil {
            self.isProbing = true
            Task { await resolveEndpoint(forceReconnect: true) }
        } else {
            self.hasCompletedInitialProbe = true
        }
    }

    var isCertPinned: Bool {
        guard let p = profile else { return false }
        return p.normalizedFingerprint.count == 64
    }

    var isConnectedAndPaired: Bool {
        profile != nil
            && activeChannel.isOnline
            && activeURL != nil
            && !(sessionToken ?? "").isEmpty
            && !requiresPairing
    }

    var shouldShowOfflineBanner: Bool {
        profile != nil && !activeChannel.isOnline && !isProbing && hasCompletedInitialProbe
    }

    func makeAPIClient() -> VeecoAPIClient {
        VeecoAPIClient(
            baseURLProvider: { [weak self] in
                self?.activeURL
            },
            pinProvider: { [weak self] in
                self?.profile?.normalizedFingerprint ?? ""
            },
            tokenProvider: { [weak self] in
                self?.sessionToken
            },
            onTokenCaptured: { [weak self] token in
                Task { @MainActor [weak self] in
                    guard let self else { return }
                    self.sessionToken = token
                    self.requiresPairing = false
                    KeychainStore.saveSessionToken(token)
                }
            },
            onUnauthorized: { [weak self] in
                Task { @MainActor [weak self] in
                    guard let self else { return }
                    self.sessionToken = nil
                    self.requiresPairing = true
                    KeychainStore.clearSessionToken()
                }
            }
        )
    }

    #if targetEnvironment(simulator)
    private func applySimulatorLaunchOverridesIfPresent() {
        let args = ProcessInfo.processInfo.arguments
        func argValue(_ flag: String) -> String? {
            guard let idx = args.firstIndex(of: flag), idx + 1 < args.count else { return nil }
            return args[idx + 1]
        }
        if let simURL = argValue("--veeco-sim-url"), !simURL.isEmpty {
            let clean = PairPayload.normalizeBaseURL(simURL)
            if !clean.isEmpty {
                let host = argValue("--veeco-sim-host") ?? "MacBook Pro"
                let remote = argValue("--veeco-sim-remote") ?? ""
                let next = HostProfile(
                    hostname: host,
                    lanURL: clean,
                    tailscaleURL: remote,
                    certSHA256: "",
                    preference: .auto
                )
                profile = next
                // Keep simulator CLI overrides ephemeral so test ports never poison saved Keychain profiles.
            }
        }
        if let simCode = argValue("--veeco-sim-code"), !simCode.isEmpty {
            pendingPairCode = simCode
            sessionToken = nil
        }
    }
    #endif

    @discardableResult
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
        requiresPairing = false
        statusMessage = "已绑定 \(next.hostname)，正在建立连接…"
        Task { await resolveEndpoint(forceReconnect: true) }
        return true
    }

    @discardableResult
    func saveManualConfig(
        hostname: String,
        lanURL: String,
        remoteURL: String,
        certSHA256: String,
        pairCode: String
    ) -> Bool {
        let cleanLan = PairPayload.normalizeBaseURL(lanURL)
        let cleanRemote = PairPayload.normalizeBaseURL(remoteURL)
        guard !cleanLan.isEmpty || !cleanRemote.isEmpty else {
            statusMessage = "请至少填写一个有效的局域网或远程地址"
            return false
        }
        let host = hostname.trimmingCharacters(in: .whitespacesAndNewlines)
        let cleanFP = certSHA256.lowercased().filter { $0.isHexDigit }
        let next = HostProfile(
            hostname: host.isEmpty ? PairPayload.extractHostLabel(from: cleanLan.isEmpty ? cleanRemote : cleanLan) : host,
            lanURL: cleanLan,
            tailscaleURL: cleanRemote,
            certSHA256: cleanFP,
            preference: profile?.preference ?? .auto
        )
        profile = next
        KeychainStore.saveProfile(next)
        let code = pairCode.trimmingCharacters(in: .whitespacesAndNewlines)
        if !code.isEmpty {
            pendingPairCode = code
        }
        requiresPairing = false
        Task { await resolveEndpoint(forceReconnect: true) }
        return true
    }

    func submitPairCode(_ code: String) async -> Bool {
        let clean = code.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !clean.isEmpty else {
            statusMessage = "请输入 15 分钟内有效的配对码"
            return false
        }
        if activeURL == nil {
            pendingPairCode = clean
            await resolveEndpoint(forceReconnect: true)
            return isConnectedAndPaired
        }
        let client = makeAPIClient()
        do {
            try await client.pair(code: clean)
            pendingPairCode = nil
            requiresPairing = false
            statusMessage = ""
            await onReadyForSync?()
            return true
        } catch {
            statusMessage = error.localizedDescription
            return false
        }
    }

    func switchPreference(_ pref: EndpointPreference) {
        guard var current = profile else { return }
        current.preference = pref
        profile = current
        KeychainStore.saveProfile(current)
        Task { await resolveEndpoint(forceReconnect: true) }
    }

    func unbindProfile() {
        lastWorkingBaseURL = nil
        KeychainStore.clearProfile()
        profile = nil
        activeURL = nil
        activeChannel = .offline
        pendingPairCode = nil
        sessionToken = nil
        requiresPairing = false
        statusMessage = ""
        onProfileUnbound?()
    }

    func resolveEndpoint(forceReconnect: Bool) async {
        guard let current = profile, current.hasAnyEndpoint else {
            activeChannel = .offline
            activeURL = nil
            hasCompletedInitialProbe = true
            return
        }
        if isProbing && !forceReconnect {
            return
        }
        isProbing = true
        defer {
            isProbing = false
            hasCompletedInitialProbe = true
        }

        let candidates = buildCandidates(for: current)
        let winner: (ActiveChannel, URL)?
        if current.preference == .auto, candidates.count > 1 {
            winner = await raceCandidates(candidates, pinnedSHA256: current.normalizedFingerprint)
        } else {
            winner = await probeSequentially(candidates, pinnedSHA256: current.normalizedFingerprint)
        }

        if let (channel, url) = winner {
            activeChannel = channel
            activeURL = url
            lastWorkingBaseURL = url.absoluteString
            statusMessage = ""

            if let code = pendingPairCode, !code.isEmpty {
                // Atomically consume one-time pair code before network await to prevent duplicate POST /api/pair.
                pendingPairCode = nil
                let client = makeAPIClient()
                do {
                    try await client.pair(code: code)
                    requiresPairing = false
                } catch {
                    if (sessionToken ?? "").isEmpty {
                        requiresPairing = true
                        statusMessage = error.localizedDescription
                        return
                    }
                }
            } else if (sessionToken ?? "").isEmpty {
                requiresPairing = true
                statusMessage = "已连通 \(current.hostname)，请输入桌面配对码完成授权"
                return
            }

            await onReadyForSync?()
            return
        }

        activeURL = nil
        activeChannel = .offline
        statusMessage = "无法连回 \(current.hostname)。请确认 Mac 开机联网不休眠；外出请确认远程入口已开启。"
    }

    func handleTransportFailure() async {
        guard profile != nil, !isProbing else { return }
        await resolveEndpoint(forceReconnect: false)
    }

    private func probeSequentially(
        _ candidates: [(ActiveChannel, String)],
        pinnedSHA256: String
    ) async -> (ActiveChannel, URL)? {
        let probe = healthProbeHandler ?? Self.probeHealthStatic
        for (channel, baseStr) in candidates {
            if await probe(baseStr, pinnedSHA256),
               let url = URL(string: baseStr) {
                return (channel, url)
            }
        }
        return nil
    }

    /// Happy-Eyeballs race: gives the primary candidate a 140ms head-start, then races fallbacks in parallel
    /// so cellular/away users connect via Cloudflare/Tailscale in ~250ms instead of waiting for a 2s LAN timeout.
    private func raceCandidates(
        _ candidates: [(ActiveChannel, String)],
        pinnedSHA256: String
    ) async -> (ActiveChannel, URL)? {
        let probe = healthProbeHandler ?? Self.probeHealthStatic
        return await withTaskGroup(of: (ActiveChannel, URL)?.self) { group in
            for (index, item) in candidates.enumerated() {
                let (channel, baseStr) = item
                group.addTask {
                    if index > 0 {
                        try? await Task.sleep(nanoseconds: UInt64(index) * 140_000_000)
                        if Task.isCancelled { return nil }
                    }
                    let ok = await probe(baseStr, pinnedSHA256)
                    if ok, let url = URL(string: baseStr) {
                        return (channel, url)
                    }
                    return nil
                }
            }
            for await result in group {
                if let winner = result {
                    group.cancelAll()
                    return winner
                }
            }
            return nil
        }
    }

    private func buildCandidates(for profile: HostProfile) -> [(ActiveChannel, String)] {
        var list: [(ActiveChannel, String)] = []
        let lan = profile.lanURL.trimmingCharacters(in: .whitespacesAndNewlines)
        let remote = profile.tailscaleURL.trimmingCharacters(in: .whitespacesAndNewlines)
        let remoteKind = profile.remoteChannelKind

        let lanKind: ActiveChannel = (lan.contains("127.0.0.1") || lan.contains("localhost")) ? .local : .lan

        let bonjourMatch = discoveredHosts.first { item in
            guard !item.httpsURL.isEmpty else { return false }
            if !profile.normalizedFingerprint.isEmpty && !item.fingerprintPrefix.isEmpty {
                return profile.normalizedFingerprint.hasPrefix(item.fingerprintPrefix)
            }
            return item.name.localizedCaseInsensitiveContains(profile.hostname)
        }

        switch profile.preference {
        case .tailscale:
            if !remote.isEmpty { list.append((remoteKind, remote)) }
            if !lan.isEmpty { list.append((lanKind, lan)) }
            if let bj = bonjourMatch, bj.httpsURL != lan { list.append((.bonjour, bj.httpsURL)) }
        case .lan:
            if !lan.isEmpty { list.append((lanKind, lan)) }
            if let bj = bonjourMatch, bj.httpsURL != lan { list.append((.bonjour, bj.httpsURL)) }
            if !remote.isEmpty { list.append((remoteKind, remote)) }
        case .auto:
            if isOnCellularOnly {
                if !remote.isEmpty { list.append((remoteKind, remote)) }
                if !lan.isEmpty { list.append((lanKind, lan)) }
                if let bj = bonjourMatch, bj.httpsURL != lan { list.append((.bonjour, bj.httpsURL)) }
            } else {
                if !lan.isEmpty { list.append((lanKind, lan)) }
                if let bj = bonjourMatch, bj.httpsURL != lan { list.append((.bonjour, bj.httpsURL)) }
                if !remote.isEmpty { list.append((remoteKind, remote)) }
                // Put the last working URL first if it's remote so repeated away-from-home launches win immediately
                if let lastWorking = lastWorkingBaseURL,
                   lastWorking == remote,
                   let idx = list.firstIndex(where: { $0.1 == remote }),
                   idx > 0 {
                    let chosen = list.remove(at: idx)
                    list.insert(chosen, at: 0)
                }
            }
        }
        return list
    }

    private func probeHealth(baseURLString: String, pinnedSHA256: String) async -> Bool {
        await Self.probeHealthStatic(baseURLString: baseURLString, pinnedSHA256: pinnedSHA256)
    }

    private nonisolated static func probeHealthStatic(baseURLString: String, pinnedSHA256: String) async -> Bool {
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
            let cellularOnly = !path.usesInterfaceType(.wifi) && path.usesInterfaceType(.cellular)
            let ifaces = path.availableInterfaces.map(\.name).sorted().joined(separator: ",")
            let gateways = path.gateways.map { "\($0)" }.sorted().joined(separator: ",")
            let summary = "\(path.status)-\(path.usesInterfaceType(.wifi))-\(path.usesInterfaceType(.cellular))-\(ifaces)-\(gateways)"
            Task { @MainActor [weak self] in
                guard let self else { return }
                self.isOnCellularOnly = cellularOnly
                let wasEmptySummary = self.lastPathSummary.isEmpty
                guard summary != self.lastPathSummary else { return }
                self.lastPathSummary = summary
                if wasEmptySummary && (self.isProbing || self.isConnectedAndPaired) {
                    return
                }
                if path.status == .satisfied && self.profile != nil {
                    await self.resolveEndpoint(forceReconnect: false)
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
