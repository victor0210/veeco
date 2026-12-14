import Foundation
import Security

enum KeychainStore {
    private static let service = "com.veeco.mobile.profile"
    private static let profileAccount = "primary-host-profile"
    private static let sessionAccount = "primary-session-cookie"
    private static let rosterAccount = "saved-hosts-roster-v2"
    private static let activeHostAccount = "active-host-id-v2"

    private static func tokenAccount(for hostID: String) -> String {
        "session-cookie-v2-\(hostID)"
    }

    static func loadHostsRoster() -> (hosts: [HostProfile], activeID: String?) {
        if let data = readData(account: rosterAccount),
           let decoded = try? JSONDecoder().decode([HostProfile].self, from: data),
           !decoded.isEmpty {
            let activeRaw = loadString(account: activeHostAccount)
            let activeID = decoded.contains(where: { $0.stableID == activeRaw })
                ? activeRaw
                : decoded.first?.stableID
            return (decoded, activeID)
        }
        // Lossless migration from single-host v0.1..v0.4 Keychain slots
        if let legacy = loadProfile() {
            let hid = legacy.stableID
            if let legacyTok = loadSessionToken(), !legacyTok.isEmpty {
                saveSessionToken(legacyTok, for: hid)
            }
            saveHosts([legacy])
            saveActiveHostID(hid)
            return ([legacy], hid)
        }
        return ([], nil)
    }

    static func saveHosts(_ hosts: [HostProfile]) {
        if hosts.isEmpty {
            deleteData(account: rosterAccount)
            return
        }
        guard let data = try? JSONEncoder().encode(hosts) else { return }
        writeData(data, account: rosterAccount)
    }

    static func loadActiveHostID() -> String? {
        loadString(account: activeHostAccount)
    }

    static func saveActiveHostID(_ hostID: String) {
        let clean = hostID.trimmingCharacters(in: .whitespacesAndNewlines)
        if clean.isEmpty {
            deleteData(account: activeHostAccount)
            return
        }
        saveString(clean, account: activeHostAccount)
    }

    static func loadSessionToken(for hostID: String) -> String? {
        let clean = hostID.trimmingCharacters(in: .whitespacesAndNewlines)
        if !clean.isEmpty, let tok = loadString(account: tokenAccount(for: clean)) {
            return tok
        }
        return nil
    }

    static func saveSessionToken(_ token: String, for hostID: String) {
        let cleanID = hostID.trimmingCharacters(in: .whitespacesAndNewlines)
        let cleanTok = token.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cleanID.isEmpty, !cleanTok.isEmpty else { return }
        saveString(cleanTok, account: tokenAccount(for: cleanID))
    }

    static func clearSessionToken(for hostID: String) {
        let cleanID = hostID.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cleanID.isEmpty else { return }
        deleteData(account: tokenAccount(for: cleanID))
    }

    static func loadProfile() -> HostProfile? {
        guard let data = readData(account: profileAccount) else { return nil }
        return try? JSONDecoder().decode(HostProfile.self, from: data)
    }

    static func saveProfile(_ profile: HostProfile) {
        guard let data = try? JSONEncoder().encode(profile) else { return }
        writeData(data, account: profileAccount)
    }

    static func clearProfile() {
        deleteData(account: profileAccount)
        deleteData(account: sessionAccount)
    }

    static func loadSessionToken() -> String? {
        loadString(account: sessionAccount)
    }

    static func saveSessionToken(_ token: String) {
        let clean = token.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !clean.isEmpty else { return }
        saveString(clean, account: sessionAccount)
    }

    static func clearSessionToken() {
        deleteData(account: sessionAccount)
    }

    private static func loadString(account: String) -> String? {
        guard let data = readData(account: account),
              let str = String(data: data, encoding: .utf8),
              !str.isEmpty else {
            return nil
        }
        return str
    }

    private static func saveString(_ value: String, account: String) {
        guard let data = value.data(using: .utf8) else { return }
        writeData(data, account: account)
    }

    private static func readData(account: String) -> Data? {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var result: AnyObject?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        guard status == errSecSuccess, let data = result as? Data else {
            return nil
        }
        return data
    }

    private static func writeData(_ data: Data, account: String) {
        let baseQuery: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
        let attributes: [String: Any] = [
            kSecValueData as String: data,
            kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly,
        ]
        let status = SecItemUpdate(baseQuery as CFDictionary, attributes as CFDictionary)
        if status == errSecItemNotFound {
            var addQuery = baseQuery
            addQuery[kSecValueData as String] = data
            addQuery[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
            SecItemAdd(addQuery as CFDictionary, nil)
        }
    }

    private static func deleteData(account: String) {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
        SecItemDelete(query as CFDictionary)
    }
}
