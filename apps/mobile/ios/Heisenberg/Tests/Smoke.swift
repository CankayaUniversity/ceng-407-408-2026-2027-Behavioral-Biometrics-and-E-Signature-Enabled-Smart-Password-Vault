import Foundation
import CryptoKit

@main
struct Smoke {
    static func main() throws {
        let bytes = Data(0..<32)
        let user = UUID(uuidString: "00000000-0000-0000-0000-000000000001")!
        let source = FileHandle.standardInput.readDataToEndOfFile()
        let json = try Portable.transform(source, seal: false, key: bytes, owner: user, revision: 1)
        var damaged = source
        damaged[damaged.count - 21] ^= 1  // Ciphertext before the GCM tag.
        for (blob, key, owner) in [(source, Data(repeating: 0, count: 32), user),
                                   (damaged, bytes, user), (source, bytes, UUID())] {
            do {
                _ = try Portable.transform(blob, seal: false, key: key, owner: owner, revision: 1)
                preconditionFailure("Unauthenticated snapshot accepted")
            } catch CryptoKitError.authenticationFailure {}
        }
        let empty = try Portable.transform(Data("[]".utf8), seal: true, key: bytes, owner: user, revision: 1)
        let clear = try Portable.transform(empty, seal: false, key: bytes, owner: user, revision: 1)
        let entries = try JSONDecoder().decode([Entry].self, from: clear)
        try Entry.check(entries)
        precondition(entries.isEmpty)
        var rows = try JSONDecoder().decode([Entry].self, from: json)
        try Entry.check(rows)
        precondition(rows.count == 1)
        precondition((try? Entry.check(rows + rows)) == nil)
        precondition((try? Portable.transform(source, seal: false, key: bytes, owner: user, revision: 2)) == nil)
        precondition(Entry.host("https://EXAMPLE.com/a") == "example.com")
        for target in ["http://example.com", "https://example.com@other.com", "https://example.com:8000"] {
            precondition(Entry.host(target) == nil)
        }
        rows[0].title = "iOS ✓"
        let output = try Portable.transform(JSONEncoder().encode(rows), seal: true, key: bytes, owner: user, revision: 2)
        FileHandle.standardOutput.write(output)
    }
}
