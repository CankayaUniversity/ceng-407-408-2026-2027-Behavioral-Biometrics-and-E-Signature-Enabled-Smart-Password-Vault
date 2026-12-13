import Foundation
import LocalAuthentication
import Security

enum Secrets {
    private static func query(_ name: String) throws -> [String:Any] {
        guard let group = Bundle.main.object(forInfoDictionaryKey: "SharedGroup") as? String,
              !group.isEmpty else { throw Problem.invalid }
        return [kSecClass as String:kSecClassGenericPassword,
                kSecAttrAccessGroup as String:group, kSecAttrService as String:"Heisenberg.MOB02",
                kSecAttrAccount as String:name]
    }

    static var enrolled: Bool {
        guard var item = try? query("profile") else { return true }
        let context = LAContext()
        context.interactionNotAllowed = true
        item[kSecUseAuthenticationContext as String] = context
        return SecItemCopyMatching(item as CFDictionary, nil) != errSecItemNotFound
    }

    static func enroll(_ profile: Profile) throws {
        var item = try query("profile")
        guard let acl = SecAccessControlCreateWithFlags(nil, kSecAttrAccessibleWhenPasscodeSetThisDeviceOnly,
                                                        .biometryCurrentSet, nil) else { throw Problem.invalid }
        item[kSecAttrAccessControl as String] = acl
        item[kSecValueData as String] = try JSONEncoder().encode(profile)
        guard SecItemAdd(item as CFDictionary, nil) == errSecSuccess else { throw Problem.unauthorized }
    }

    static func unlock() async throws -> Profile {
        let context = LAContext()
        guard try await context.evaluatePolicy(.deviceOwnerAuthenticationWithBiometrics,
                                               localizedReason: "Unlock Heisenberg passwords") else { throw Problem.unauthorized }
        var item = try query("profile")
        item[kSecUseAuthenticationContext as String] = context
        item[kSecReturnData as String] = true
        var result: CFTypeRef?
        guard SecItemCopyMatching(item as CFDictionary, &result) == errSecSuccess,
              let data = result as? Data else { throw Problem.unauthorized }
        return try JSONDecoder().decode(Profile.self, from: data)
    }

    static func remove(_ name: String) {
        if let item = try? query(name) { SecItemDelete(item as CFDictionary) }
    }

    // Short, explicit one-use AutoFill authorization, independent of app memory.
    static func allowFill() throws {
        remove("fill")
        var item = try query("fill")
        item[kSecAttrAccessible as String] = kSecAttrAccessibleWhenPasscodeSetThisDeviceOnly
        item[kSecValueData as String] = try JSONEncoder().encode(Date().addingTimeInterval(60))
        guard SecItemAdd(item as CFDictionary, nil) == errSecSuccess else { throw Problem.invalid }
    }

    static func permit(consume: Bool = false) -> Date? {
        guard var item = try? query("fill") else { return nil }
        item[kSecReturnData as String] = true
        var result: CFTypeRef?
        guard SecItemCopyMatching(item as CFDictionary, &result) == errSecSuccess,
              let raw = result as? Data, let expiry = try? JSONDecoder().decode(Date.self, from: raw),
              expiry.timeIntervalSinceNow > 0, expiry.timeIntervalSinceNow <= 60 else { return nil }
        if consume {
            item.removeValue(forKey: kSecReturnData as String)
            guard SecItemDelete(item as CFDictionary) == errSecSuccess else { return nil }
        }
        return expiry
    }
}
