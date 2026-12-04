import Foundation

enum EndpointPreference: String, Codable, CaseIterable {
    case auto
    case lan
    case tailscale
}

enum ActiveChannel: String, Codable {
    case lan
    case bonjour
    case tailscale
    case offline

    var displayLabel: String {
        switch self {
        case .lan: return "局域网直连"
        case .bonjour: return "局域网自动发现"
        case .tailscale: return "Tailscale 远程"
        case .offline: return "未连接"
        }
    }
}

struct HostProfile: Codable, Equatable {
    var hostname: String
    var lanURL: String
    var tailscaleURL: String
    var certSHA256: String
    var preference: EndpointPreference

    var hasAnyEndpoint: Bool {
        !lanURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            || !tailscaleURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    var normalizedFingerprint: String {
        certSHA256
            .lowercased()
            .filter { $0.isHexDigit }
    }
}

struct PairPayload: Equatable {
    var code: String
    var hostname: String
    var lanURL: String
    var tailscaleURL: String
    var certSHA256: String

    static func parse(_ rawInput: String) -> PairPayload? {
        let trimmed = rawInput.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return nil }

        // 1. Unified Veeco native pairing URI: veeco://pair?code=...&lan=...&ts=...&fp=...&host=...
        if trimmed.lowercased().hasPrefix("veeco://"),
           let comps = URLComponents(string: trimmed) {
            let items = Dictionary(
                (comps.queryItems ?? []).compactMap { item -> (String, String)? in
                    guard let val = item.value, !val.isEmpty else { return nil }
                    return (item.name.lowercased(), val)
                },
                uniquingKeysWith: { _, latest in latest }
            )
            let code = items["code"] ?? items["pair"] ?? ""
            let lan = normalizeBaseURL(items["lan"] ?? "")
            let ts = normalizeBaseURL(items["ts"] ?? items["tailscale"] ?? "")
            let fp = (items["fp"] ?? "").lowercased().filter { $0.isHexDigit }
            let host = items["host"] ?? extractHostLabel(from: lan.isEmpty ? ts : lan)
            guard !lan.isEmpty || !ts.isEmpty else { return nil }
            return PairPayload(code: code, hostname: host, lanURL: lan, tailscaleURL: ts, certSHA256: fp)
        }

        // 2. Web pairing URL: https://<ip>:8766/#pair=<code> or https://<host>.ts.net/#pair=<code>
        if let comps = URLComponents(string: trimmed),
           let scheme = comps.scheme?.lowercased(),
           scheme == "https" || scheme == "http",
           let host = comps.host, !host.isEmpty {
            var baseComps = URLComponents()
            baseComps.scheme = scheme
            baseComps.host = host
            baseComps.port = comps.port
            let base = normalizeBaseURL(baseComps.string ?? "")
            var code = ""
            if let frag = comps.fragment {
                for part in frag.split(separator: "&") {
                    let kv = part.split(separator: "=", maxSplits: 1)
                    if kv.count == 2 && kv[0] == "pair" {
                        code = String(kv[1]).removingPercentEncoding ?? String(kv[1])
                    }
                }
            }
            let isTS = host.lowercased().hasSuffix(".ts.net")
            return PairPayload(
                code: code,
                hostname: host,
                lanURL: isTS ? "" : base,
                tailscaleURL: isTS ? base : "",
                certSHA256: ""
            )
        }

        return nil
    }

    static func normalizeBaseURL(_ raw: String) -> String {
        var s = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        while s.hasSuffix("/") { s.removeLast() }
        guard let comps = URLComponents(string: s),
              let scheme = comps.scheme?.lowercased(),
              scheme == "https" || scheme == "http",
              let host = comps.host, !host.isEmpty else {
            return ""
        }
        return s
    }

    static func extractHostLabel(from rawURL: String) -> String {
        URLComponents(string: rawURL)?.host ?? "Veeco Mac"
    }
}

struct DiscoveredBonjourHost: Identifiable, Equatable {
    let id: String
    let name: String
    var resolvedHost: String
    var port: Int
    var fingerprintPrefix: String

    var httpsURL: String {
        guard !resolvedHost.isEmpty else { return "" }
        return "https://\(resolvedHost):\(port)"
    }
}
