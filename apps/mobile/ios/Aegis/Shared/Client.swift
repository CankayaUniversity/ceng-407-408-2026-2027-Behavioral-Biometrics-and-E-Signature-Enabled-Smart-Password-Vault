import Foundation
import CryptoKit

enum Problem: Error {
    case invalid, unauthorized, stale, missing
}

struct Entry: Codable, Identifiable, Equatable {
    var record_id = UUID().uuidString.lowercased()
    var id: String { record_id }
    var title = "", username = "", password = "", url = "", notes = ""

    static func check(_ rows: [Entry]) throws {
        guard Set(rows.map(\.id)).count == rows.count,
              rows.allSatisfy({ UUID(uuidString: $0.id)?.uuidString.lowercased() == $0.id &&
                  !$0.title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty })
        else { throw Problem.invalid }
    }

    static func host(_ input: String) -> String? {
        guard let u = URLComponents(string: input), u.scheme?.lowercased() == "https",
              u.user == nil, u.password == nil, u.port == nil || u.port == 443,
              let host = u.host?.lowercased(), !host.isEmpty,
              host.range(of: "^[a-z0-9.-]+$", options: .regularExpression) != nil
        else { return nil }
        return host
    }
}

extension Data {
    var web64: String {
        base64EncodedString().replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "")
    }
}

struct Profile: Codable {
    let origin: URL
    let owner: UUID
    let signing: Data
    let key: Data
}

final class Direct: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) { completionHandler(nil) }
}

struct Client {
    let profile: Profile
    var account: String { profile.owner.uuidString.lowercased() }

    static func device(_ raw: Data) -> String {
        let hex = SHA256.hash(data: raw).prefix(16).map { String(format: "%02x", $0) }.joined()
        return hex.enumerated().map { ([8,12,16,20].contains($0.offset) ? "-" : "") + String($0.element) }.joined()
    }

    struct Login: Decodable {
        struct Session: Decodable { let session_id, user_id, state: String }
        let session: Session
        let access_token: String
        var path: String { "sessions/" + session.session_id }
    }

    func request(_ route: String, _ method: String, token: String? = nil,
                 body: Data? = nil, expected: Int? = nil) async throws -> (Data, HTTPURLResponse) {
        try Task.checkCancellation()
        let endpoint = profile.origin.appendingPathComponent("v1/" + route)
        var r = URLRequest(url: endpoint)
        r.httpMethod = method
        r.httpBody = body
        if let token { r.setValue("Bearer " + token, forHTTPHeaderField: "Authorization") }
        if let expected {
            r.setValue(String(expected), forHTTPHeaderField: "X-Vault-Version")
            r.setValue("application/octet-stream", forHTTPHeaderField: "Content-Type")
        } else if body != nil { r.setValue("application/json", forHTTPHeaderField: "Content-Type") }
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForResource = 12
        config.urlCache = nil
        let network = URLSession(configuration: config, delegate: Direct(), delegateQueue: nil)
        defer { network.finishTasksAndInvalidate() }
        let (data, raw) = try await network.data(for: r)
        guard let response = raw as? HTTPURLResponse, response.url == endpoint else { throw Problem.invalid }
        switch response.statusCode {
        case 200, 201: return (data, response)
        case 204: throw Problem.missing
        case 409: throw Problem.stale
        default: throw Problem.unauthorized
        }
    }

    func login() async throws -> Login {
        let signer = try Curve25519.Signing.PrivateKey(rawRepresentation: profile.signing)
        let device = Self.device(signer.publicKey.rawRepresentation)
        let start = ["device_id":device, "user_id":account, "purpose":"login"]
        let (data, _) = try await request("auth/challenges", "POST", body: JSONEncoder().encode(start))
        struct Challenge: Decodable {
            let challenge_id, device_id, request_id, nonce, user_id, purpose: String
            let version: Int
        }
        struct Reply: Decodable { let challenge: Challenge; let session_id: String }
        let reply = try JSONDecoder().decode(Reply.self, from: data)
        let c = reply.challenge
        guard c.version == 1, c.device_id == device, c.user_id == account, c.purpose == "login"
        else { throw Problem.invalid }
        let payload: [String:Any] = ["nonce":c.nonce, "purpose":"login", "request_id":c.request_id,
                                    "user_id":account, "verified":true]
        var proof: [String:Any] = ["challenge_id":c.challenge_id, "device_id":device,
                                   "payload":payload, "version":1]
        let bytes = try JSONSerialization.data(withJSONObject: proof, options: [.sortedKeys, .withoutEscapingSlashes])
        proof["signature"] = try signer.signature(for: Data("DEVICE_AUTH_V1\0".utf8) + bytes).web64
        let (result, _) = try await request("auth/verify", "POST", body: JSONSerialization.data(withJSONObject: proof))
        let login = try JSONDecoder().decode(Login.self, from: result)
        guard login.session.user_id == account, login.session.state == "TRUSTED",
              login.session.session_id == reply.session_id, UUID(uuidString: reply.session_id) != nil
        else { throw Problem.unauthorized }
        return login
    }

    func close(_ login: Login) async {
        _ = try? await request(login.path + "/revoke", "POST", token: login.access_token)
    }

    func read(_ login: Login) async throws -> ([Entry], Int) {
        let (blob, header) = try await request(login.path + "/vault", "GET", token: login.access_token)
        guard let revision = Int(header.value(forHTTPHeaderField: "X-Vault-Version") ?? "")
        else { throw Problem.invalid }
        let data = try Portable.transform(blob, seal: false, key: profile.key, owner: profile.owner, revision: revision)
        let rows = try JSONDecoder().decode([Entry].self, from: data)
        try Entry.check(rows)
        return (rows, revision)
    }

    func save(_ rows: [Entry], revision: Int, login: Login) async throws {
        try Entry.check(rows)
        let blob = try Portable.transform(JSONEncoder().encode(rows), seal: true, key: profile.key,
                                          owner: profile.owner, revision: revision + 1)
        _ = try await request(login.path + "/vault", "PUT", token: login.access_token,
                              body: blob, expected: revision)
    }
}
