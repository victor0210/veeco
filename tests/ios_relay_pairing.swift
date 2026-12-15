// macOS: xcrun swiftc ios/VeecoMobile/Sources/{Models,CertificatePinning}.swift tests/ios_relay_pairing.swift -o /tmp/veeco-relay-test && /tmp/veeco-relay-test
import Foundation

// Models.swift references this UI-only type from DesignSystem.swift (UIKit).
enum SemanticTone { case neutral, ok, info, warn, danger }

@main
struct RelayPairingTests {
    static func main() {
        let origin = "https://m.veeco.dev"
        let prefix = origin + "/t/"
        let node = "Ab_c-123Ab_c-123"
        let base = prefix + node

        let cn = "https://veeco-test.oneday.xin"
        precondition(RelayEndpoint.region(for: base) == "US")
        precondition(RelayEndpoint.region(for: cn + "/t/" + node) == "CN")
        let masked = RelayEndpoint.displayError("Failed to connect to " + cn + "/t/" + node)
        precondition(masked.contains("CN") && !masked.contains("oneday.xin") && !masked.contains(node))
        precondition(RelayEndpoint.displayError("Invalid code") == "Invalid code")
        precondition(RelayEndpoint.isInvalid(cn))
        precondition(!RelayEndpoint.isInvalid(cn + "/t/" + node))
        precondition(RelayEndpoint.region(for: cn + ".example.org/t/" + node) == nil)
        for length in [15, 16, 64, 65] {
            let address = prefix + String(repeating: "a", count: length)
            precondition(RelayEndpoint.isInvalid(address) == !(16...64).contains(length))
        }
        for address in [origin, origin + "/", "https://M.VEECO.DEV.", prefix, base + "/api/pair",
                        base + "?q=test", base + "#pair=test", base + "%2Fa", base + "!",
                        "http://m.veeco.dev/t/" + node, "https://user@m.veeco.dev/t/" + node] {
            precondition(RelayEndpoint.isInvalid(address))
        }
        for address in [base, base + "/", "https://example.net/proxy/t/" + node,
                        "https://desk.ts.net", "https://192.168.1.2:8766", "http://127.0.0.1:8788"] {
            precondition(!RelayEndpoint.isInvalid(address))
        }
        precondition(RelayEndpoint.isRelay("https://example.net/proxy/t/" + node))
        precondition(!RelayEndpoint.isRelay("https://desk.ts.net"))
        let native = PairPayload.parse("veeco://pair?ts=https%3A%2F%2Fm.veeco.dev%2Ft%2F" + node)
        precondition(native?.tailscaleURL == base)
        let web = PairPayload.parse(base + "/#pair=demo")
        precondition(web?.tailscaleURL == base && web?.code == "demo")

        func health(_ body: String, status: Int = 200) -> EndpointHealth {
            .classify(status: status, data: Data(body.utf8))
        }
        precondition(health(#"{"ok":true,"service":"veeco-relay"}"#) == .invalidRelay)
        precondition(health(#"{"ok":true,"remote_gateway":true}"#) == .ready)
        precondition(health(#"{"ok":true}"#) == .ready)
        precondition(health(#"{"offline":true}"#, status: 503) == .offline)
        precondition(health(#"{"ok":true}"#, status: 404) == .unavailable)
        for body in ["", "<html/>", "{}", #"{"ok":false}"#, #"{"ok":1}"#] {
            precondition(health(body) == .unavailable)
        }
        precondition(EndpointHealth.invalidRelay.failurePriority > EndpointHealth.offline.failurePriority)
        precondition(EndpointHealth.offline.failurePriority > EndpointHealth.timedOut.failurePriority)
        precondition(EndpointHealth.timedOut.failurePriority > EndpointHealth.unavailable.failurePriority)
        print("PASS iOS relay address, binding link and health response checks")
    }
}
