import Foundation
import CryptoKit

@main
struct ClientSmoke {
    static func main() async throws {
        let profile = try JSONDecoder().decode(Profile.self, from: FileHandle.standardInput.readDataToEndOfFile())
        let client = Client(profile: profile)
        let login = try await client.login()
        let (rows, version) = try await client.read(login)
        guard version == 1, rows.map(\.title) == ["Şifre", "Second"] else { throw Problem.invalid }
        var edited = rows
        edited[0].title = "Updated ✓"
        try await client.save(edited, revision: version, login: login)
        await client.close(login)
        do {
            _ = try await client.read(login)
            throw Problem.invalid
        } catch Problem.unauthorized {}
        let reopened = try await client.login()
        let (updated, revision) = try await client.read(reopened)
        guard updated == edited, revision == 2 else { throw Problem.invalid }
        await client.close(reopened)
    }
}
