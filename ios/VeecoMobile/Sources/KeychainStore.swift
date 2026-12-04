import Foundation
import Security

enum KeychainStore {
    private static let service = "com.veeco.mobile.profile"
    private static let profileAccount = "primary-host-profile"
    private static let sessionAccount = "primary-session-cookie"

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
        guard let data = readData(account: sessionAccount),
              let str = String(data: data, encoding: .utf8),
              !str.isEmpty else {
            return nil
        }
        return str
    }

    static func saveSessionToken(_ token: String) {
        let clean = token.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !clean.isEmpty, let data = clean.data(using: .utf8) else { return }
        writeData(data, account: sessionAccount)
    }

    static func clearSessionToken() {
        deleteData(account: sessionAccount)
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
