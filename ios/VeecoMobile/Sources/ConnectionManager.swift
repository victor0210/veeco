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
    @ObservationIgnored lazy var api = makeAPIClient()
    private var probeRevision = 0
    private(set) var isPairing = false
    private(set) var needsRelayAddress = false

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

    private func makeAPIClient() -> VeecoAPIClient {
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
                let remote = PairPayload.normalizeBaseURL(argValue("--veeco-sim-remote") ?? "")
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
        // A new link describes its own target. Do not race a previous Mac for this code.
        let next = HostProfile(hostname: parsed.hostname, lanURL: parsed.lanURL,
                               tailscaleURL: parsed.tailscaleURL, certSHA256: parsed.certSHA256,
                               preference: profile?.preference ?? .auto)
        return configure(next, code: parsed.code)
    }

    private func configure(_ next: HostProfile, code: String) -> Bool {
        guard !RelayEndpoint.isInvalid(next.lanURL), !RelayEndpoint.isInvalid(next.remoteURL) else {
            statusMessage = RelayEndpoint.addressHelp
            return false
        }
        guard !isPairing else {
            statusMessage = "正在配对，请稍候"
            return false
        }
        probeRevision += 1
        activeURL = nil
        activeChannel = .offline
        needsRelayAddress = false
        profile = next
        KeychainStore.saveProfile(next)
        let clean = code.trimmingCharacters(in: .whitespacesAndNewlines)
        pendingPairCode = clean.isEmpty ? nil : clean
        requiresPairing = !clean.isEmpty
        statusMessage = "正在连接 \(next.hostname)…"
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
        return configure(next, code: pairCode)
    }

    func submitPairCode(_ code: String) async -> Bool {
        let clean = code.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !clean.isEmpty else {
            statusMessage = "请输入 15 分钟内有效的配对码"
            return false
        }
        guard !isPairing else { return false }
        if let base = activeURL {
            return await pair(clean, at: base)
        }
        pendingPairCode = clean
        await resolveEndpoint(forceReconnect: true)
        return isConnectedAndPaired
    }

    private func pair(_ code: String, at base: URL) async -> Bool {
        guard !isPairing, let target = profile else { return false }
        isPairing = true
        defer { isPairing = false }
        let revision = probeRevision
        pendingPairCode = nil
        do {
            let token = try await api.pair(code: code, at: base, pinnedSHA256: target.normalizedFingerprint)
            guard probeRevision == revision else { return false }
            sessionToken = token
            KeychainStore.saveSessionToken(token)
            requiresPairing = false
            statusMessage = ""
        } catch {
            guard probeRevision == revision else { return false }
            requiresPairing = true
            statusMessage = error.localizedDescription
            return false
        }
        await onReadyForSync?()
        return true
    }

    func switchPreference(_ pref: EndpointPreference) {
        guard var current = profile else { return }
        current.preference = pref
        profile = current
        KeychainStore.saveProfile(current)
        Task { await resolveEndpoint(forceReconnect: true) }
    }

    func unbindProfile() {
        probeRevision += 1
        isProbing = false
        needsRelayAddress = false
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
        guard !isPairing, !isProbing || forceReconnect else { return }
        probeRevision += 1
        let revision = probeRevision
        isProbing = true
        defer {
            if revision == probeRevision {
                isProbing = false
                hasCompletedInitialProbe = true
            }
        }

        let candidates = buildCandidates(for: current)
        let result = await selectEndpoint(candidates, profile: current)
        guard revision == probeRevision, !Task.isCancelled else { return }
        if result.health == .ready, let url = URL(string: result.base) {
            needsRelayAddress = false
            activeChannel = result.channel
            activeURL = url
            lastWorkingBaseURL = url.absoluteString
            statusMessage = ""
            if let code = pendingPairCode, !code.isEmpty {
                _ = await pair(code, at: url)
                return
            }
            if (sessionToken ?? "").isEmpty {
                requiresPairing = true
                statusMessage = "已连通 \(current.hostname)，请输入桌面配对码完成授权"
                return
            }
            await onReadyForSync?()
            return
        }

        activeURL = nil
        activeChannel = .offline
        needsRelayAddress = result.health == .invalidRelay
        switch result.health {
        case .invalidRelay:
            requiresPairing = true
            pendingPairCode = nil
            statusMessage = RelayEndpoint.addressHelp
        case .offline:
            statusMessage = "目标 Mac 当前离线，请检查电脑网络和云中继连接。"
        case .timedOut:
            statusMessage = "连接超时，请重试或切换到局域网。"
        default:
            statusMessage = "无法连回 \(current.hostname)。请确认 Mac 开机联网不休眠；外出请确认远程入口已开启。"
        }
    }

    func handleTransportFailure() async {
        guard profile != nil, !isProbing else { return }
        await resolveEndpoint(forceReconnect: false)
    }

    private struct Probe: Sendable {
        let channel: ActiveChannel
        let base: String
        let health: EndpointHealth
    }

    private func selectEndpoint(_ candidates: [(ActiveChannel, String)], profile: HostProfile) async -> Probe {
        let client = api
        let pin = profile.normalizedFingerprint
        let race = profile.preference == .auto
        // Invalid saved endpoints never enter the race or take the last-working head start.
        let valid = candidates.filter { !RelayEndpoint.isInvalid($0.1) }
        var failure = Probe(channel: .offline, base: "", health: valid.count < candidates.count ? .invalidRelay : .unavailable)
        return await withTaskGroup(of: Probe.self) { group in
            for (index, candidate) in valid.enumerated() {
                let (channel, base) = candidate
                group.addTask {
                    if race && index > 0 {
                        try? await Task.sleep(nanoseconds: UInt64(index) * 140_000_000)
                    }
                    let health = await client.probeHealth(baseURLString: base, pinnedSHA256: pin)
                    return Probe(channel: channel, base: base, health: health)
                }
                if !race, let result = await group.next() {
                    if result.health == .ready { return result }
                    if result.health.failurePriority > failure.health.failurePriority { failure = result }
                }
            }
            for await result in group {
                if result.health == .ready {
                    group.cancelAll()
                    return result
                }
                if result.health.failurePriority > failure.health.failurePriority { failure = result }
            }
            return failure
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
