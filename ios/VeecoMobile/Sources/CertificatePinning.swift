import CryptoKit
import Foundation
import Security

enum CertificatePinning {
    static func certSHA256Hex(_ cert: SecCertificate) -> String {
        let der = SecCertificateCopyData(cert) as Data
        let digest = SHA256.hash(data: der)
        return digest.map { String(format: "%02x", $0) }.joined()
    }

    static func leafSHA256Hex(from serverTrust: SecTrust) -> String? {
        guard let chain = SecTrustCopyCertificateChain(serverTrust) as? [SecCertificate],
              let leaf = chain.first else {
            return nil
        }
        return certSHA256Hex(leaf)
    }

    static func isPrivateLANHost(_ host: String) -> Bool {
        let h = host.lowercased()
        if h == "localhost" || h == "127.0.0.1" || h.hasSuffix(".local") {
            return true
        }
        let parts = h.split(separator: ".").compactMap { Int($0) }
        guard parts.count == 4 else { return false }
        if parts[0] == 10 { return true }
        if parts[0] == 192 && parts[1] == 168 { return true }
        if parts[0] == 172 && (16...31).contains(parts[1]) { return true }
        return false
    }

    /// Evaluate TLS challenge strictly:
    /// - Public/Relay/Tailscale hosts must pass standard Apple OS trust evaluation.
    /// - Private LAN hosts match either the exact pinned leaf SHA-256 (legacy) or
    ///   a leaf cryptographically signed by the pinned local Root CA SHA-256.
    static func evaluate(
        serverTrust: SecTrust,
        host: String,
        pinnedSHA256: String
    ) -> Bool {
        let normalizedPin = pinnedSHA256.lowercased().filter { $0.isHexDigit }

        // First try standard OS trust (always succeeds for valid Relay/Tailscale/CA certs).
        var cfError: CFError?
        if SecTrustEvaluateWithError(serverTrust, &cfError) {
            return true
        }

        // Only allow self-signed / local-CA pinning on private LAN hosts when a 64-char SHA-256 pin is bound.
        guard isPrivateLANHost(host),
              normalizedPin.count == 64,
              let chain = SecTrustCopyCertificateChain(serverTrust) as? [SecCertificate],
              let leaf = chain.first else {
            return false
        }
        if constantTimeEqual(certSHA256Hex(leaf), normalizedPin) {
            return true
        }
        for anchor in chain.dropFirst() {
            if constantTimeEqual(certSHA256Hex(anchor), normalizedPin) {
                var anchoredTrust: SecTrust?
                let policy = SecPolicyCreateSSL(true, host as CFString)
                let status = SecTrustCreateWithCertificates(chain as CFArray, policy, &anchoredTrust)
                if status == errSecSuccess, let trust = anchoredTrust {
                    SecTrustSetAnchorCertificates(trust, [anchor] as CFArray)
                    SecTrustSetAnchorCertificatesOnly(trust, true)
                    var anchorErr: CFError?
                    if SecTrustEvaluateWithError(trust, &anchorErr) {
                        return true
                    }
                }
            }
        }
        return false
    }

    private static func constantTimeEqual(_ a: String, _ b: String) -> Bool {
        let ab = Array(a.utf8)
        let bb = Array(b.utf8)
        guard ab.count == bb.count else { return false }
        var diff: UInt8 = 0
        for i in 0..<ab.count {
            diff |= ab[i] ^ bb[i]
        }
        return diff == 0
    }
}

final class PinnedProbeDelegate: NSObject, URLSessionDelegate, @unchecked Sendable {
    private let pinProvider: @Sendable () -> String

    init(pinnedSHA256: String) {
        self.pinProvider = { pinnedSHA256 }
    }

    init(pinProvider: @escaping @Sendable () -> String) {
        self.pinProvider = pinProvider
    }

    func urlSession(
        _ session: URLSession,
        didReceive challenge: URLAuthenticationChallenge,
        completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void
    ) {
        guard challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust,
              let trust = challenge.protectionSpace.serverTrust else {
            completionHandler(.performDefaultHandling, nil)
            return
        }
        let host = challenge.protectionSpace.host
        let currentPin = pinProvider()
        if CertificatePinning.evaluate(serverTrust: trust, host: host, pinnedSHA256: currentPin) {
            completionHandler(.useCredential, URLCredential(trust: trust))
        } else {
            completionHandler(.cancelAuthenticationChallenge, nil)
        }
    }
}
