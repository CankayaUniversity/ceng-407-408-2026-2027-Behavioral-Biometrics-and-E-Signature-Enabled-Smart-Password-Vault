import SwiftUI
import CryptoKit
import LocalAuthentication
import UniformTypeIdentifiers

@main
struct HeisenbergApp: App {
    var body: some Scene { WindowGroup { Home().tint(.mint).preferredColorScheme(.dark) } }
}

@MainActor
final class Store: ObservableObject {
    @Published var paired = Secrets.enrolled
    @Published var rows = [Entry]()
    @Published var busy = false
    @Published var message = ""
    @Published var revision = 0
    @Published var draft: Entry?
    @Published var search = ""
    @Published var signing = Curve25519.Signing.PrivateKey()
    private var current: (Client, Client.Login)?
    private var epoch = UUID()
    private var timeout: Task<Void,Never>?
    private var work: Task<Void,Never>?

    func lock(keepPermit: Bool = false) {
        if !keepPermit { Secrets.remove("fill") }
        epoch = UUID()
        work?.cancel()
        timeout?.cancel()
        if let (api, login) = current { Task { await api.close(login) } }
        current = nil
        draft = nil
        rows = []
        search = ""
        revision = 0
        busy = false
        message = ""
    }

    func open(_ setup: Profile? = nil) {
        guard !busy else { return }
        lock()
        busy = true
        let stamp = epoch
        work = Task {
            do {
                let profile: Profile
                if let setup {
                    guard try await LAContext().evaluatePolicy(.deviceOwnerAuthenticationWithBiometrics,
                          localizedReason: "Protect this vault with biometrics") else { throw Problem.unauthorized }
                    profile = setup
                } else { profile = try await Secrets.unlock() }
                let api = Client(profile: profile)
                let login = try await api.login()
                guard stamp == epoch else { Task { await api.close(login) }; return }
                current = (api, login)
                let (items, version) = try await api.read(login)
                guard stamp == epoch else { return }
                if setup != nil {
                    try Secrets.enroll(profile)
                    signing = Curve25519.Signing.PrivateKey()
                    paired = true
                }
                rows = items
                revision = version
                busy = false
                timeout = Task {
                    for _ in 0..<12 {
                        do {
                            try await Task.sleep(nanoseconds: 10_000_000_000)
                            let (data, _) = try await api.request(login.path, "GET", token: login.access_token)
                            let state = try JSONDecoder().decode(Client.Login.Session.self, from: data)
                            guard state.state == "TRUSTED", state.session_id == login.session.session_id,
                                  state.user_id == api.account else { throw Problem.unauthorized }
                        } catch { break }
                    }
                    if epoch == stamp { lock(); message = "Session ended. Unlock again." }
                }
            } catch {
                guard stamp == epoch else { return }
                lock()
                message = "Could not unlock. Check approval, biometrics, server and transfer key."
            }
        }
    }

    /// Fallback while the AutoFill provider cannot be signed: copy one value after a fresh
    /// biometric check. The pasteboard item stays on this device and expires on its own.
    func copy(_ row: Entry, password: Bool) {
        guard revision > 0, !busy, rows.contains(where: { $0.id == row.id }) else { return }
        let value = password ? row.password : row.username
        guard !value.isEmpty else { message = "Nothing to copy."; return }
        let stamp = epoch
        Task {
            let allowed = (try? await LAContext().evaluatePolicy(.deviceOwnerAuthenticationWithBiometrics,
                           localizedReason: password ? "Copy this password" : "Copy this username")) ?? false
            guard stamp == epoch, revision > 0, allowed else { message = "Not copied. Biometrics were not confirmed."; return }
            let seconds = password ? Store.passwordSeconds : Store.usernameSeconds
            UIPasteboard.general.setItems([[UTType.utf8PlainText.identifier: value]],
                options: [.localOnly: true, .expirationDate: Date().addingTimeInterval(seconds)])
            message = (password ? "Password" : "Username") + " copied. It clears in \(Int(seconds)) seconds."
        }
    }
    static let passwordSeconds = 30.0
    static let usernameSeconds = 120.0

    func save(_ row: Entry, delete: Bool = false) {
        guard let (api, login) = current, !busy else { return }
        var next = rows.filter { $0.id != row.id }
        if !delete { next.append(row) }
        busy = true
        let stamp = epoch
        work = Task {
            do {
                try await api.save(next, revision: revision, login: login)
                guard stamp == epoch else { return }
                rows = next
                revision += 1
                draft = nil
                busy = false
            } catch {
                guard stamp == epoch else { return }
                lock()
                message = error as? Problem == .stale ? "Another device saved first. Unlock and reapply your edit." :
                    "Save unconfirmed. Unlock to check the latest version."
            }
        }
    }
}

struct Home: View {
    @StateObject private var store = Store()
    @Environment(\.scenePhase) private var phase
    @State private var reset = false
    var body: some View {
        NavigationStack {
            Group {
                if store.revision > 0 { library }
                else if store.paired {
                    VStack(spacing: 22) {
                        Image(systemName: "lock.shield.fill").font(.system(size: 76)).foregroundStyle(.mint)
                        Text("Your vault is locked").font(.title2.bold())
                        Button("Unlock with biometrics") { store.open() }.buttonStyle(.borderedProminent)
                        Button("Remove local pairing", role: .destructive) { reset = true }
                            .confirmationDialog("Revoke this phone on desktop first. Remove local access?", isPresented: $reset) {
                                Button("Remove from iPhone", role: .destructive) {
                                    store.lock()
                                    Secrets.remove("profile")
                                    store.paired = Secrets.enrolled
                                }
                            }
                    }
                } else { Pairing(store: store) }
            }
            .disabled(store.busy)
            .navigationTitle("Heisenberg")
            .overlay { if store.busy { ProgressView().padding().background(.regularMaterial, in: Capsule()) } }
            .safeAreaInset(edge: .bottom) { Text(store.message).font(.footnote).padding() }
            .sheet(item: $store.draft) { Editor(store: store, entry: $0) }
        }
        .onChange(of: phase) { value in
            if value == .background { store.lock(keepPermit: true) }
        }
    }

    private var library: some View {
        List {
            Section {
                Button { do {
                    try Secrets.allowFill()
                    store.message = "One AutoFill allowed for 60 seconds. Switch to the login form."
                } catch { store.message = "Cannot enable AutoFill." } }
                label: { Label("Allow one AutoFill", systemImage: "key.fill") }
            } header: { Text("Encrypted · revision \(store.revision)") }
            footer: { Text("Key button: copy the password after Face ID. Swipe a row left to copy the username. The copy clears itself and stays on this iPhone.") }
            Section("Passwords") {
                ForEach(store.rows.filter { store.search.isEmpty ||
                    ($0.title + " " + $0.username + " " + $0.url).localizedCaseInsensitiveContains(store.search)
                }) { row in
                    HStack {
                        Button { store.draft = row } label: {
                            HStack {
                                Image(systemName: "lock.fill").padding(10).background(.mint.opacity(0.14), in: Circle())
                                VStack(alignment: .leading) {
                                    Text(row.title).font(.headline).foregroundColor(.primary)
                                    Text(row.username).font(.subheadline).foregroundColor(.secondary)
                                }
                                Spacer()
                            }
                        }.buttonStyle(.borderless)
                        Button { store.copy(row, password: true) } label: { Image(systemName: "key.horizontal.fill") }
                            .buttonStyle(.borderless).accessibilityLabel("Copy password for \(row.title)")
                    }
                    .swipeActions(edge: .trailing) {
                        Button { store.copy(row, password: false) } label: { Label("Username", systemImage: "person.fill") }
                    }
                }
            }
        }
        .searchable(text: $store.search)
        .toolbar {
            ToolbarItem(placement: .navigationBarLeading) { Button("Lock") { store.lock() } }
            ToolbarItem(placement: .navigationBarTrailing) {
                Button { store.draft = Entry() } label: { Label("Add", systemImage: "plus") }
            }
        }
    }
}

struct Pairing: View {
    @ObservedObject var store: Store
    @State private var endpoint = ""
    @State private var account = ""
    @State private var transfer = ""
    var body: some View {
        Form {
            Section("1 · Approve this phone on desktop") {
                Text("Copy the public key. Use ⌘⇧D or Ctrl+Shift+D on desktop and compare the full device ID.")
                Text(store.signing.publicKey.rawRepresentation.web64).textSelection(.enabled).font(.body.monospaced())
                Text(Client.device(store.signing.publicKey.rawRepresentation)).foregroundStyle(.mint)
            }
            Section("2 · Connect your vault") {
                TextField("https://server.example", text: $endpoint).keyboardType(.URL)
                TextField("Account UUID", text: $account)
                SecureField("Transfer key from desktop", text: $transfer)
                Button("Verify and pair") {
                    defer { transfer = "" }
                    guard let url = URL(string: endpoint), url.scheme == "https", url.host != nil,
                          url.user == nil, url.password == nil, url.query == nil, url.fragment == nil,
                          ["", "/"].contains(url.path), let owner = UUID(uuidString: account),
                          let key = Data(base64Encoded: transfer), key.count == 32
                    else { store.message = "Check the HTTPS origin, account ID and key."; return }
                    store.open(Profile(origin: url, owner: owner, signing: store.signing.rawRepresentation, key: key))
                }
            }
        }.textInputAutocapitalization(.never).autocorrectionDisabled()
    }
}

struct Editor: View {
    @ObservedObject var store: Store
    @State var entry: Entry
    @State private var confirm = false
    @Environment(\.dismiss) private var dismiss
    var body: some View {
        NavigationStack {
            Form {
                TextField("Title", text: $entry.title)
                TextField("Username", text: $entry.username)
                SecureField("Password", text: $entry.password)
                TextField("HTTPS login URL", text: $entry.url).keyboardType(.URL)
                TextField("Notes", text: $entry.notes, axis: .vertical)
                if store.rows.contains(where: { $0.id == entry.id }) {
                    Button("Delete password", role: .destructive) { confirm = true }
                        .confirmationDialog("Delete this record from the shared snapshot?", isPresented: $confirm) {
                            Button("Delete", role: .destructive) { store.save(entry, delete: true) }
                        }
                }
            }
            .navigationTitle("Password")
            .textInputAutocapitalization(.never).autocorrectionDisabled()
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") { store.save(entry) }
                        .disabled(entry.title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || entry.password.isEmpty)
                }
            }
        }.disabled(store.busy).interactiveDismissDisabled(store.busy)
    }
}
