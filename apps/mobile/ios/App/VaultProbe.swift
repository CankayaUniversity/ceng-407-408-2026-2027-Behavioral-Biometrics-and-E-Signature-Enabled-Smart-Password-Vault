import SwiftUI
import LocalAuthentication

struct Health: Decodable {
    let status: String
    let database: String
}

struct ProbeView: View {
    @State private var server = ""
    @State private var network = "Not checked"
    @State private var biometric = "Not checked"
    @State private var busy = false

    var body: some View {
        NavigationStack {
            Form {
                Section("Backend") {
                    TextField("https://server.example", text: $server)
                        .keyboardType(.URL).textInputAutocapitalization(.never)
                        .autocorrectionDisabled().disabled(busy)
                        .onChange(of: server) { _ in network = "Not checked" }
                    Button("Check connection") {
                        busy = true
                        Task { await checkServer() }
                    }.disabled(busy)
                    Text(network)
                }
                Section("Device") {
                    Button("Test biometrics") {
                        Task { await checkBiometrics() }
                    }
                    Text(biometric)
                }
                Section("Password AutoFill") {
                    Text("Enable VaultProvider in AutoFill settings. Open a login form and choose this provider. The test returns no password.")
                }
            }.navigationTitle("Vault diagnostics")
        }
    }

    @MainActor
    private func checkServer() async {
        defer { busy = false }
        guard let url = URL(string: server), url.scheme == "https",
              url.host != nil, url.user == nil, url.password == nil,
              url.query == nil, url.fragment == nil, ["", "/"].contains(url.path)
        else { network = "Enter an HTTPS origin."; return }
        network = "Checking…"
        do {
            let endpoint = url.appendingPathComponent("health")
            let config = URLSessionConfiguration.ephemeral
            config.timeoutIntervalForResource = 8
            let session = URLSession(configuration: config)
            defer { session.invalidateAndCancel() }
            let (data, response) = try await session.data(from: endpoint)
            guard (response as? HTTPURLResponse)?.statusCode == 200,
                  response.url == endpoint else { network = "Service unavailable"; return }
            let health = try JSONDecoder().decode(Health.self, from: data)
            network = health.status == "ok" && health.database == "ok"
                ? "Backend and database ready" : "Service unavailable"
        } catch { network = "Cannot verify backend" }
    }

    @MainActor
    private func checkBiometrics() async {
        let context = LAContext()
        let policy = LAPolicy.deviceOwnerAuthenticationWithBiometrics
        guard context.canEvaluatePolicy(policy, error: nil) else {
            biometric = "No enrolled biometrics available"
            return
        }
        biometric = "Waiting for confirmation…"
        do {
            let ok = try await context.evaluatePolicy(policy, localizedReason: "Test vault confirmation")
            biometric = ok ? "Biometrics confirmed" : "Not confirmed"
        } catch { biometric = "Cancelled or not confirmed" }
    }
}

@main
struct VaultProbe: App {
    var body: some Scene { WindowGroup { ProbeView() } }
}
