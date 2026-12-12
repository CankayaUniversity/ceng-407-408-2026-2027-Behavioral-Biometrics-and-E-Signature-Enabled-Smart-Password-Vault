import Foundation
import CryptoKit
import Security

enum Portable {
    enum Failure: Error { case invalid, unavailable }
    static func transform(_ input: Data, seal: Bool, key: Data, owner: UUID, revision: Int) throws -> Data {
        let magic = Data("AV01".utf8)
        guard key.count == 32, (1...9007199254740991).contains(revision),
              input.count >= (seal ? 2 : 34), input.count <= (seal ? 1048544 : 1048576)
        else { throw Failure.invalid }
        let aad = Data("AV01:\(owner.uuidString.lowercased()):\(revision)".utf8)
        let secret = SymmetricKey(data: key)
        if seal {
            guard let body = try AES.GCM.seal(input, using: secret, authenticating: aad).combined
            else { throw Failure.invalid }
            return magic + body
        }
        guard input.starts(with: magic) else { throw Failure.invalid }
        let box = try AES.GCM.SealedBox(combined: input.dropFirst(4))
        return try AES.GCM.open(box, using: secret, authenticating: aad)
    }

    private static func query(_ owner: UUID) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: "edu.cankaya.vault.av01",
         kSecAttrAccount as String: owner.uuidString]
    }

    static func enroll(_ key: Data, owner: UUID) throws {
        guard key.count == 32, let access = SecAccessControlCreateWithFlags(nil,
            kSecAttrAccessibleWhenPasscodeSetThisDeviceOnly, .biometryCurrentSet, nil)
        else { throw Failure.unavailable }
        var item = query(owner)
        item[kSecAttrAccessControl as String] = access
        item[kSecValueData as String] = key
        guard SecItemAdd(item as CFDictionary, nil) == errSecSuccess else { throw Failure.unavailable }
    }

    static func retrieve(owner: UUID) throws -> Data {
        var item = query(owner)
        item[kSecReturnData as String] = true
        var result: CFTypeRef?
        guard SecItemCopyMatching(item as CFDictionary, &result) == errSecSuccess,
              let key = result as? Data, key.count == 32 else { throw Failure.unavailable }
        return key
    }
}
