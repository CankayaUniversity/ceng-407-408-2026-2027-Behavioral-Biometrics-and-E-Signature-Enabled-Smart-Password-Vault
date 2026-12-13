import AuthenticationServices
import UIKit

final class PasswordProvider: ASCredentialProviderViewController, UITableViewDataSource, UITableViewDelegate {
    private let table = UITableView(frame: .zero, style: .insetGrouped)
    private let status = UILabel()
    private var matches = [Entry]()
    private var host = ""
    private var access: (Client, Client.Login, Date)?
    private var work: Task<Void,Never>?
    private var deadline: Task<Void,Never>?

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemBackground
        status.numberOfLines = 0
        status.textAlignment = .center
        status.text = "Allow AutoFill in Heisenberg first."
        let cancel = UIButton(type: .system)
        cancel.setTitle("Cancel", for: .normal)
        cancel.addTarget(self, action: #selector(stop), for: .touchUpInside)
        table.dataSource = self
        table.delegate = self
        let stack = UIStackView(arrangedSubviews: [cancel, status, table])
        stack.axis = .vertical
        stack.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor),
            stack.bottomAnchor.constraint(equalTo: view.bottomAnchor),
            stack.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            stack.trailingAnchor.constraint(equalTo: view.trailingAnchor)
        ])
    }

    override func prepareCredentialList(for serviceIdentifiers: [ASCredentialServiceIdentifier]) {
        loadViewIfNeeded()
        clear()
        let hosts = Set(serviceIdentifiers.compactMap { service -> String? in
            switch service.type {
            case .URL: return Entry.host(service.identifier)
            case .domain:
                let name = service.identifier.lowercased()
                return Entry.host("https://" + name) == name ? name : nil
            @unknown default: return nil
            }
        })
        guard hosts.count == 1, let target = hosts.first, let expiry = Secrets.permit() else {
            status.text = "No eligible target or AutoFill permission. Open Heisenberg."
            return
        }
        host = target
        status.text = "Confirm access for " + target
        deadline = Task {
            try? await Task.sleep(nanoseconds: UInt64(max(0, expiry.timeIntervalSinceNow) * 1e9))
            if !Task.isCancelled { stop() }
        }
        work = Task {
            do {
                let api = Client(profile: try await Secrets.unlock())
                try Task.checkCancellation()
                let login = try await api.login()
                guard !Task.isCancelled else { Task { await api.close(login) }; return }
                access = (api, login, expiry)
                let (rows, _) = try await api.read(login)
                try Task.checkCancellation()
                guard Secrets.permit() == expiry else { throw Problem.unauthorized }
                matches = rows.filter { Entry.host($0.url) == target && !$0.password.isEmpty }
                status.text = matches.isEmpty ? "No matching passwords for " + target : "Sign in to " + target
                table.reloadData()
            } catch { if !Task.isCancelled { stop() } }
        }
    }

    func tableView(_ tableView: UITableView, numberOfRowsInSection section: Int) -> Int { matches.count }
    func tableView(_ tableView: UITableView, cellForRowAt indexPath: IndexPath) -> UITableViewCell {
        let item = matches[indexPath.row]
        let cell = UITableViewCell(style: .subtitle, reuseIdentifier: nil)
        cell.textLabel?.text = item.title
        cell.detailTextLabel?.text = item.username
        return cell
    }

    func tableView(_ tableView: UITableView, didSelectRowAt indexPath: IndexPath) {
        guard table.isUserInteractionEnabled, let (api, login, expiry) = access else { return }
        table.isUserInteractionEnabled = false
        let choice = matches[indexPath.row]
        work = Task {
            do {
                let (latest, _) = try await api.read(login)
                try Task.checkCancellation()
                guard latest.contains(choice), Entry.host(choice.url) == host,
                      expiry > Date(), Secrets.permit(consume: true) == expiry else { throw Problem.unauthorized }
                let result = ASPasswordCredential(user: choice.username, password: choice.password)
                clear()
                extensionContext.completeRequest(withSelectedCredential: result, completionHandler: nil)
            } catch { if !Task.isCancelled { stop() } }
        }
    }

    private func clear() {
        work?.cancel()
        deadline?.cancel()
        if let (api, login, _) = access { Task { await api.close(login) } }
        access = nil
        matches = []
        table.reloadData()
        table.isUserInteractionEnabled = true
    }

    @objc private func stop() {
        Secrets.remove("fill")
        clear()
        extensionContext.cancelRequest(withError: NSError(domain: ASExtensionErrorDomain,
                                                          code: ASExtensionError.userCanceled.rawValue))
    }

    override func viewDidDisappear(_ animated: Bool) {
        super.viewDidDisappear(animated)
        clear()
    }
}
