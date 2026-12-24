import Foundation
import Observation

struct VeecoP2PStatusPayload: Decodable, Sendable {
    let active: Bool?
    let connected: Bool?
    let isDirect: Bool?
    let path: String?
    let remoteAddr: String?
    let rttMs: Int?
    let localPort: Int?
    let error: String?

    enum CodingKeys: String, CodingKey {
        case active
        case connected
        case isDirect = "is_direct"
        case path
        case remoteAddr = "remote_addr"
        case rttMs = "rtt_ms"
        case localPort = "local_port"
        case error
    }
}

/// Thin Swift wrapper over the statically linked Rust `iroh` QUIC P2P engine (`libveeco_p2p.a`).
/// Exposes an authenticated local loopback URL (`http://127.0.0.1:<local_port>`) that tunnels
/// directly to the paired Mac over E2EE UDP hole-punching when a direct path is established.
@MainActor
@Observable
final class VeecoP2PBridge {
    var isActive: Bool = false
    var isConnected: Bool = false
    var isDirect: Bool = false
    var path: String = "idle"
    var rttMs: Int = 0
    var localPort: Int = 0
    var remoteAddr: String = ""
    var lastError: String = ""

    @ObservationIgnored private var activeNodeId: String = ""
    @ObservationIgnored private var activeAuthToken: String = ""
    @ObservationIgnored private var monitorTask: Task<Void, Never>?

    var loopbackURL: URL? {
        guard isActive, localPort > 0 else { return nil }
        return URL(string: "http://127.0.0.1:\(localPort)")
    }

    func readStatusSnapshot() -> VeecoP2PStatusPayload? {
        guard let rawPtr = veeco_p2p_status_json() else { return nil }
        defer { veeco_p2p_free_string(rawPtr) }
        let jsonStr = String(cString: rawPtr)
        guard let data = jsonStr.data(using: .utf8) else { return nil }
        return try? JSONDecoder().decode(VeecoP2PStatusPayload.self, from: data)
    }

    private func applySnapshot(_ snap: VeecoP2PStatusPayload) {
        isActive = snap.active ?? false
        isConnected = snap.connected ?? false
        isDirect = snap.isDirect ?? false
        path = snap.path ?? "idle"
        rttMs = max(0, snap.rttMs ?? 0)
        localPort = snap.localPort ?? 0
        remoteAddr = snap.remoteAddr ?? ""
        lastError = snap.error ?? ""
    }

    /// Starts (or reuses) the Rust P2P client and waits up to `timeoutSec` for a verified
    /// direct UDP path (`is_direct == true`). Returns the loopback URL only once direct is ready.
    func connectAndWaitForDirect(info: P2PPeerInfo, timeoutSec: TimeInterval = 12.0) async -> URL? {
        guard info.ready == true,
              let nodeId = info.nodeId, !nodeId.isEmpty,
              let authToken = info.authToken, !authToken.isEmpty else {
            return nil
        }

        if isActive && activeNodeId == nodeId && activeAuthToken == authToken && localPort > 0 {
            if isConnected && isDirect, let url = loopbackURL {
                return url
            }
        } else {
            let relayStr = info.relayUrl ?? ""
            let alpnStr = (info.alpn?.isEmpty == false ? info.alpn! : "veeco/p2p/1")
            let directsArr = info.directAddrs ?? []
            let directsJSON: String = {
                guard let data = try? JSONEncoder().encode(directsArr),
                      let s = String(data: data, encoding: .utf8) else { return "[]" }
                return s
            }()

            let port: Int32 = nodeId.withCString { nidPtr in
                relayStr.withCString { relPtr in
                    directsJSON.withCString { dirPtr in
                        authToken.withCString { tokPtr in
                            alpnStr.withCString { alpnPtr in
                                veeco_p2p_start_client(nidPtr, relPtr, dirPtr, tokPtr, alpnPtr)
                            }
                        }
                    }
                }
            }
            guard port > 0 else {
                if let snap = readStatusSnapshot() {
                    applySnapshot(snap)
                }
                return nil
            }
            activeNodeId = nodeId
            activeAuthToken = authToken
            localPort = Int(port)
            isActive = true
            isConnected = false
            isDirect = false
            path = "connecting"
        }

        let deadline = Date().timeIntervalSinceReferenceDate + max(2.0, timeoutSec)
        while Date().timeIntervalSinceReferenceDate < deadline && !Task.isCancelled {
            if let snap = readStatusSnapshot() {
                applySnapshot(snap)
                if snap.active == false {
                    return nil
                }
                if (snap.connected ?? false) && (snap.isDirect ?? false), let url = loopbackURL {
                    return url
                }
            }
            try? await Task.sleep(nanoseconds: 350_000_000)
        }
        return nil
    }

    func startMonitor(onDirectLost: @escaping @MainActor () async -> Void) {
        monitorTask?.cancel()
        monitorTask = Task { @MainActor [weak self] in
            var disconnectedStreak = 0
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 1_500_000_000)
                guard let self, self.isActive else { break }
                guard let snap = self.readStatusSnapshot() else { continue }
                self.applySnapshot(snap)
                if !(snap.active ?? false) {
                    disconnectedStreak += 4
                } else if !(snap.connected ?? false) {
                    disconnectedStreak += 1
                } else {
                    // Keep the local loopback alive while connected (including brief relay bounce during 5G/NAT re-punch).
                    disconnectedStreak = 0
                }
                if disconnectedStreak >= 8 {
                    await onDirectLost()
                    break
                }
            }
        }
    }

    func stop() {
        monitorTask?.cancel()
        monitorTask = nil
        veeco_p2p_stop_client()
        activeNodeId = ""
        activeAuthToken = ""
        isActive = false
        isConnected = false
        isDirect = false
        path = "idle"
        rttMs = 0
        localPort = 0
        remoteAddr = ""
        lastError = ""
    }
}
