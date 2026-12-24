import Foundation
import Network
import Observation
import SwiftUI

@MainActor
@Observable
final class ConnectionManager {
    var profile: HostProfile?
    var savedHosts: [HostProfile] = []
    var activeHostID: String = ""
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
    var onHostSwitched: (@MainActor () -> Void)?
    let p2p = VeecoP2PBridge()
    @ObservationIgnored private var isUpgradingP2P: Bool = false
    @ObservationIgnored private var pathDebounceTask: Task<Void, Never>?
    @ObservationIgnored private var lastWasCellularOnly: Bool?
    @ObservationIgnored private var clientsByHostID: [String: VeecoAPIClient] = [:]
    @ObservationIgnored private lazy var fallbackClient: VeecoAPIClient = makeScopedAPIClient(for: "__fallback__")
    var api: VeecoAPIClient {
        guard let hid = profile?.stableID, !hid.isEmpty else { return fallbackClient }
        if let existing = clientsByHostID[hid] { return existing }
        let created = makeScopedAPIClient(for: hid)
        clientsByHostID[hid] = created
        return created
    }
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
        let roster = KeychainStore.loadHostsRoster()
        self.savedHosts = roster.hosts
        let activeProf = roster.hosts.first(where: { $0.stableID == roster.activeID }) ?? roster.hosts.first
        self.profile = activeProf
        self.activeHostID = activeProf?.stableID ?? ""
        if let hid = activeProf?.stableID {
            self.sessionToken = KeychainStore.loadSessionToken(for: hid) ?? KeychainStore.loadSessionToken()
        } else {
            self.sessionToken = KeychainStore.loadSessionToken()
        }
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

    private func hostProfile(for hostID: String) -> HostProfile? {
        if profile?.stableID == hostID { return profile }
        return savedHosts.first(where: { $0.stableID == hostID })
    }

    private func makeScopedAPIClient(for fixedHostID: String, fixedBaseURL: URL? = nil) -> VeecoAPIClient {
        VeecoAPIClient(
            baseURLProvider: { [weak self] in
                if let fixedBaseURL { return fixedBaseURL }
                guard let self, self.profile?.stableID == fixedHostID else { return nil }
                return self.activeURL
            },
            pinProvider: { [weak self] in
                self?.hostProfile(for: fixedHostID)?.normalizedFingerprint ?? ""
            },
            tokenProvider: { [weak self] in
                guard let self else { return nil }
                if self.profile?.stableID == fixedHostID {
                    return self.sessionToken
                }
                return KeychainStore.loadSessionToken(for: fixedHostID)
            },
            onTokenCaptured: { [weak self] token in
                Task { @MainActor [weak self] in
                    guard let self else { return }
                    KeychainStore.saveSessionToken(token, for: fixedHostID)
                    if self.profile?.stableID == fixedHostID {
                        self.sessionToken = token
                        self.requiresPairing = false
                        KeychainStore.saveSessionToken(token)
                    }
                }
            },
            onUnauthorized: { [weak self] in
                Task { @MainActor [weak self] in
                    guard let self else { return }
                    KeychainStore.clearSessionToken(for: fixedHostID)
                    if self.profile?.stableID == fixedHostID {
                        self.sessionToken = nil
                        self.requiresPairing = true
                        KeychainStore.clearSessionToken()
                    }
                }
            }
        )
    }

    private func upsertHostInRoster(_ host: HostProfile) -> HostProfile {
        var resolved = host
        if let idx = savedHosts.firstIndex(where: { existing in
            if existing.stableID == host.stableID { return true }
            if !existing.normalizedFingerprint.isEmpty && !host.normalizedFingerprint.isEmpty {
                return existing.normalizedFingerprint == host.normalizedFingerprint
            }
            if !existing.lanURL.isEmpty && existing.lanURL.caseInsensitiveCompare(host.lanURL) == .orderedSame {
                return true
            }
            if !existing.tailscaleURL.isEmpty && existing.tailscaleURL.caseInsensitiveCompare(host.tailscaleURL) == .orderedSame {
                return true
            }
            return false
        }) {
            resolved.hostID = savedHosts[idx].stableID
            savedHosts[idx] = resolved
        } else {
            savedHosts.append(resolved)
        }
        activeHostID = resolved.stableID
        KeychainStore.saveHosts(savedHosts)
        KeychainStore.saveActiveHostID(resolved.stableID)
        KeychainStore.saveProfile(resolved)
        return resolved
    }

    func switchHost(_ hostID: String) {
        guard let target = savedHosts.first(where: { $0.stableID == hostID }) else { return }
        guard profile?.stableID != target.stableID else { return }
        probeRevision += 1
        p2p.stop()
        isProbing = true
        needsRelayAddress = false
        activeURL = nil
        activeChannel = .offline
        pendingPairCode = nil
        profile = target
        activeHostID = target.stableID
        let savedTok = KeychainStore.loadSessionToken(for: target.stableID)
        sessionToken = savedTok
        requiresPairing = (savedTok ?? "").isEmpty
        KeychainStore.saveActiveHostID(target.stableID)
        KeychainStore.saveProfile(target)
        if let savedTok, !savedTok.isEmpty {
            KeychainStore.saveSessionToken(savedTok)
        } else {
            KeychainStore.clearSessionToken()
        }
        statusMessage = "正在切换至 \(target.displayHostname)…"
        onHostSwitched?()
        Task { await resolveEndpoint(forceReconnect: true) }
    }

    func removeHost(_ hostID: String) {
        savedHosts.removeAll { $0.stableID == hostID }
        clientsByHostID.removeValue(forKey: hostID)
        KeychainStore.clearSessionToken(for: hostID)
        KeychainStore.saveHosts(savedHosts)
        if profile?.stableID == hostID {
            if let next = savedHosts.first {
                switchHost(next.stableID)
            } else {
                unbindProfile()
            }
        }
    }

    func pollOtherHostsAttention() async -> [CrossHostAttentionItem] {
        let currentID = profile?.stableID ?? ""
        let others = savedHosts.filter { $0.stableID != currentID && $0.hasAnyEndpoint }
        guard !others.isEmpty else { return [] }
        return await withTaskGroup(of: [CrossHostAttentionItem].self) { group in
            for host in others {
                let hid = host.stableID
                guard let tok = KeychainStore.loadSessionToken(for: hid), !tok.isEmpty else { continue }
                let candidates = buildCandidates(for: host)
                group.addTask { [weak self] in
                    guard let self else { return [] }
                    let probe = await self.selectEndpoint(candidates, profile: host)
                    guard probe.health == .ready, let baseURL = URL(string: probe.base) else { return [] }
                    let tempClient = await MainActor.run {
                        self.makeScopedAPIClient(for: hid, fixedBaseURL: baseURL)
                    }
                    guard let res = try? await tempClient.fetchState(etag: nil, timeout: 5),
                          let st = res.state else { return [] }
                    var items: [CrossHostAttentionItem] = []
                    for t in st.tasks where !t.isArchived && t.needsDecision {
                        let badge = t.reason == "plan_confirm" ? "方案待批" : (t.status == "blocked" ? "需接管" : "待回答")
                        let sub = t.pendingQuestion?.prompt ?? t.bodyExcerpt
                        items.append(CrossHostAttentionItem(
                            hostID: hid,
                            hostName: st.terminal?.hostname ?? host.displayHostname,
                            kind: "task",
                            itemID: t.id,
                            title: t.title,
                            subtitle: sub,
                            badge: badge,
                            updatedAt: t.sortTimestamp
                        ))
                    }
                    for c in st.candidates where c.archivedAt == 0 {
                        items.append(CrossHostAttentionItem(
                            hostID: hid,
                            hostName: st.terminal?.hostname ?? host.displayHostname,
                            kind: "candidate",
                            itemID: c.id,
                            title: c.title,
                            subtitle: c.body,
                            badge: "待拍板",
                            updatedAt: c.created
                        ))
                    }
                    return items
                }
            }
            var merged: [CrossHostAttentionItem] = []
            for await chunk in group {
                merged.append(contentsOf: chunk)
            }
            return merged.sorted { $0.updatedAt > $1.updatedAt }
        }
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
        let previousHostID = profile?.stableID
        let saved = upsertHostInRoster(next)
        profile = saved
        let clean = code.trimmingCharacters(in: .whitespacesAndNewlines)
        if !clean.isEmpty {
            sessionToken = nil
            pendingPairCode = clean
            requiresPairing = true
        } else {
            let existingTok = KeychainStore.loadSessionToken(for: saved.stableID)
            sessionToken = existingTok
            pendingPairCode = nil
            requiresPairing = (existingTok ?? "").isEmpty
        }
        if previousHostID != nil && previousHostID != saved.stableID {
            onHostSwitched?()
        }
        statusMessage = "正在连接 \(saved.displayHostname)…"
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
            KeychainStore.saveSessionToken(token, for: target.stableID)
            KeychainStore.saveSessionToken(token)
            requiresPairing = false
            statusMessage = ""
        } catch {
            guard probeRevision == revision else { return false }
            requiresPairing = true
            statusMessage = RelayEndpoint.displayError(error.localizedDescription)
            return false
        }
        await onReadyForSync?()
        Task { @MainActor [weak self] in
            await self?.triggerBackgroundP2PUpgradeIfOnRelay()
        }
        return true
    }

    func switchPreference(_ pref: EndpointPreference) {
        guard var current = profile else { return }
        current.preference = pref
        let saved = upsertHostInRoster(current)
        profile = saved
        Task { await resolveEndpoint(forceReconnect: true) }
    }

    /// Auto-heal drifted LAN IP / cert fingerprint learned from an authenticated state payload
    /// and silently upgrade from Cloud Relay to LAN when reachable.
    func syncAuthenticatedTerminalInfo(_ term: TerminalInfo?) {
        guard let term, term.lanListening, !term.lanURL.isEmpty, var current = profile else { return }
        let cleanLan = PairPayload.normalizeBaseURL(term.lanURL)
        guard !cleanLan.isEmpty, !RelayEndpoint.isInvalid(cleanLan) else { return }
        let cleanFP = term.lanCertSHA256.lowercased().filter { $0.isHexDigit }
        let lanChanged = current.lanURL.caseInsensitiveCompare(cleanLan) != .orderedSame
        let fpChanged = (cleanFP.count == 64 && current.normalizedFingerprint != cleanFP)
        if lanChanged || fpChanged {
            current.lanURL = cleanLan
            if cleanFP.count == 64 {
                current.certSHA256 = cleanFP
            }
            profile = upsertHostInRoster(current)
        }
        guard current.preference != .tailscale, activeChannel != .lan, !isProbing else { return }
        let probePin = (cleanFP.count == 64 ? cleanFP : current.normalizedFingerprint)
        let probeRev = probeRevision
        let client = api
        Task { @MainActor [weak self] in
            let health = await client.probeHealth(baseURLString: cleanLan, pinnedSHA256: probePin)
            guard let self, self.probeRevision == probeRev, health == .ready,
                  self.profile?.preference != .tailscale,
                  let nextURL = URL(string: cleanLan) else { return }
            self.activeURL = nextURL
            self.activeChannel = .lan
            self.lastWorkingBaseURL = cleanLan
            self.p2p.stop()
        }
    }

    /// Actively check if direct LAN / Bonjour is reachable and upgrade off Cloud Relay.
    /// Fetches uncached `/api/state` once if current LAN candidates fail, auto-healing drifted IPs.
    func upgradeToLANIfReachable() async -> Bool {
        guard var current = profile, current.preference != .tailscale, !isOnCellularOnly, !isProbing else {
            return activeChannel == .lan || activeChannel == .bonjour || activeChannel == .local
        }
        if activeChannel == .lan || activeChannel == .bonjour || activeChannel == .local {
            return true
        }
        let rev = probeRevision
        let client = api

        func probeLANCandidates(for p: HostProfile) async -> (ActiveChannel, URL)? {
            let lan = p.lanURL.trimmingCharacters(in: .whitespacesAndNewlines)
            let pin = p.normalizedFingerprint
            var checks: [(ActiveChannel, String)] = []
            if !lan.isEmpty && !RelayEndpoint.isInvalid(lan) {
                let kind: ActiveChannel = (lan.contains("127.0.0.1") || lan.contains("localhost")) ? .local : .lan
                checks.append((kind, lan))
            }
            if let bj = discoveredHosts.first(where: { item in
                guard !item.httpsURL.isEmpty else { return false }
                if !pin.isEmpty && !item.fingerprintPrefix.isEmpty {
                    return pin.hasPrefix(item.fingerprintPrefix)
                }
                return item.name.localizedCaseInsensitiveContains(p.hostname)
            }), bj.httpsURL != lan {
                checks.append((.bonjour, bj.httpsURL))
            }
            for (ch, base) in checks {
                let h = await client.probeHealth(baseURLString: base, pinnedSHA256: pin)
                if h == .ready, let url = URL(string: base) {
                    return (ch, url)
                }
            }
            return nil
        }

        if let (ch, url) = await probeLANCandidates(for: current) {
            guard probeRevision == rev else { return false }
            activeURL = url
            activeChannel = ch
            lastWorkingBaseURL = url.absoluteString
            p2p.stop()
            return true
        }

        // Fast LAN probe missed — fetch uncached state once to learn any drifted Mac IP or cert fingerprint.
        if let fetched = try? await client.fetchState(etag: nil, timeout: 4),
           let term = fetched.state?.terminal,
           term.lanListening,
           !term.lanURL.isEmpty {
            let cleanLan = PairPayload.normalizeBaseURL(term.lanURL)
            if !cleanLan.isEmpty, !RelayEndpoint.isInvalid(cleanLan) {
                let cleanFP = term.lanCertSHA256.lowercased().filter { $0.isHexDigit }
                let lanChanged = current.lanURL.caseInsensitiveCompare(cleanLan) != .orderedSame
                let fpChanged = (cleanFP.count == 64 && current.normalizedFingerprint != cleanFP)
                if lanChanged || fpChanged {
                    current.lanURL = cleanLan
                    if cleanFP.count == 64 { current.certSHA256 = cleanFP }
                    current = upsertHostInRoster(current)
                    profile = current
                }
                if let (ch, url) = await probeLANCandidates(for: current) {
                    guard probeRevision == rev else { return false }
                    activeURL = url
                    activeChannel = ch
                    lastWorkingBaseURL = url.absoluteString
                    return true
                }
            }
        }
        return false
    }

    func verifyOrReconnectOnForeground() async {
        guard let current = profile, current.hasAnyEndpoint, !isPairing else { return }
        guard isConnectedAndPaired, let url = activeURL else {
            await resolveEndpoint(forceReconnect: false)
            return
        }
        let pin = activeChannel == .p2p ? "" : current.normalizedFingerprint
        let health = await api.probeHealth(baseURLString: url.absoluteString, pinnedSHA256: pin)
        if health == .ready {
            if activeChannel == .relay || activeChannel == .cloudflare {
                Task { @MainActor [weak self] in
                    await self?.triggerBackgroundP2PUpgradeIfOnRelay()
                }
            }
            return
        }
        if activeChannel == .p2p {
            p2p.stop()
        }
        await resolveEndpoint(forceReconnect: true)
    }

    func triggerBackgroundP2PUpgradeIfOnRelay() async {
        guard activeChannel == .relay || activeChannel == .cloudflare,
              !(sessionToken ?? "").isEmpty,
              !requiresPairing else { return }
        guard let info = try? await api.fetchP2PInfo(), info.ready == true else { return }
        _ = await upgradeToP2PIfAvailable(info)
    }

    /// Progressive P2P accelerator: when currently on Cloud Relay, dial the Mac over iroh QUIC
    /// and promote `activeChannel = .p2p` ONLY after a verified direct UDP path passes `/health`.
    func upgradeToP2PIfAvailable(_ info: P2PPeerInfo) async -> Bool {
        guard !isUpgradingP2P, !isProbing else { return activeChannel == .p2p }
        if activeChannel == .lan || activeChannel == .bonjour || activeChannel == .local {
            return false
        }
        if activeChannel == .p2p && p2p.isConnected && p2p.isDirect {
            return true
        }
        guard activeChannel == .relay || activeChannel == .cloudflare else {
            return false
        }
        guard info.ready == true else { return false }
        isUpgradingP2P = true
        defer { isUpgradingP2P = false }
        let rev = probeRevision
        guard let p2pURL = await p2p.connectAndWaitForDirect(info: info, timeoutSec: 12.0) else {
            if let snap = p2p.readStatusSnapshot() {
                p2p.isActive = snap.active ?? false
                p2p.isConnected = snap.connected ?? false
                p2p.isDirect = snap.isDirect ?? false
                p2p.path = snap.path ?? "relay"
                p2p.rttMs = max(0, snap.rttMs ?? 0)
                p2p.lastError = snap.error ?? ""
            }
            return false
        }
        guard probeRevision == rev,
              activeChannel == .relay || activeChannel == .cloudflare else {
            return false
        }
        let h = await api.probeHealth(baseURLString: p2pURL.absoluteString, pinnedSHA256: "")
        guard h == .ready, probeRevision == rev else {
            p2p.stop()
            return false
        }
        activeURL = p2pURL
        activeChannel = .p2p
        statusMessage = p2p.rttMs > 0 ? "P2P 直连（\(p2p.rttMs)ms）" : "P2P 直连"
        p2p.startMonitor { [weak self] in
            guard let self, self.activeChannel == .p2p else { return }
            self.p2p.stop()
            await self.resolveEndpoint(forceReconnect: false)
        }
        return true
    }

    func unbindProfile() {
        let curID = profile?.stableID ?? ""
        if !curID.isEmpty && savedHosts.count > 1 {
            removeHost(curID)
            return
        }
        probeRevision += 1
        p2p.stop()
        isProbing = false
        needsRelayAddress = false
        lastWorkingBaseURL = nil
        if !curID.isEmpty {
            KeychainStore.clearSessionToken(for: curID)
            clientsByHostID.removeValue(forKey: curID)
        }
        savedHosts.removeAll()
        activeHostID = ""
        KeychainStore.saveHosts([])
        KeychainStore.saveActiveHostID("")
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
                statusMessage = "已连通 \(current.displayHostname)，请输入桌面配对码完成授权"
                return
            }
            await onReadyForSync?()
            Task { @MainActor [weak self] in
                await self?.triggerBackgroundP2PUpgradeIfOnRelay()
            }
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
            statusMessage = "无法连回 \(current.displayHostname)。请确认 Mac 开机联网不休眠；外出请确认远程入口已开启。"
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
                        try? await Task.sleep(nanoseconds: UInt64(index) * 90_000_000)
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
                // On Wi-Fi always prefer direct LAN / Bonjour ahead of Cloud Relay so
                // a previous away-from-home relay session never pins LAN users onto relay.
                if !lan.isEmpty { list.append((lanKind, lan)) }
                if let bj = bonjourMatch, bj.httpsURL != lan { list.append((.bonjour, bj.httpsURL)) }
                if !remote.isEmpty { list.append((remoteKind, remote)) }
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
            let satisfied = path.status == .satisfied
            Task { @MainActor [weak self] in
                guard let self else { return }
                self.isOnCellularOnly = cellularOnly
                let wasEmptySummary = self.lastPathSummary.isEmpty
                guard summary != self.lastPathSummary else { return }
                self.lastPathSummary = summary
                let prevCellular = self.lastWasCellularOnly
                self.lastWasCellularOnly = cellularOnly
                if wasEmptySummary && (self.isProbing || self.isConnectedAndPaired) {
                    return
                }
                guard satisfied, self.profile != nil else { return }
                let switchedToWiFi = (prevCellular == true && !cellularOnly)
                self.pathDebounceTask?.cancel()
                self.pathDebounceTask = Task { @MainActor [weak self] in
                    try? await Task.sleep(nanoseconds: 1_500_000_000)
                    guard !Task.isCancelled, let self, let current = self.profile else { return }
                    if !switchedToWiFi, self.isConnectedAndPaired, let url = self.activeURL {
                        let pin = self.activeChannel == .p2p ? "" : current.normalizedFingerprint
                        let h = await self.api.probeHealth(baseURLString: url.absoluteString, pinnedSHA256: pin)
                        if h == .ready {
                            return
                        }
                    }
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
