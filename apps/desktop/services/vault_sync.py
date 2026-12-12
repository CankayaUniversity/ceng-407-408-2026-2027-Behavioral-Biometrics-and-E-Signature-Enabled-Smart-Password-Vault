"""Explicit transfer operations for a private desktop session."""
from uuid import UUID


class VersionConflict(Exception):
    """Keep the local edit and fetch the competing snapshot for review."""


def request(authority, method, **kwargs):
    if not authority.authorized():
        raise PermissionError("Trusted desktop session required")
    sid = authority.session["session_id"]
    headers = {"Authorization": "Bearer " + authority.token, **kwargs.pop("headers", {})}
    response = authority.client.request(method, f"/v1/sessions/{sid}/vault",
                                        headers=headers, follow_redirects=False, **kwargs)
    if response.status_code == 409:
        raise VersionConflict()
    response.raise_for_status()
    if not authority.authorized() or authority.session["session_id"] != sid:
        raise PermissionError("Session changed")
    return response


def download(authority, key):
    from packages.security.vault.portable import open_snapshot

    response = request(authority, "GET")
    if response.status_code == 204:
        return 0, []
    revision = int(response.headers["X-Vault-Version"])
    rows = open_snapshot(response.content, key, UUID(authority.session["user_id"]), revision)
    return revision, rows


def publish(authority, vault, key, expected):
    from packages.security.vault.portable import export_snapshot

    if not authority.authorized():
        raise PermissionError("Trusted desktop session required")
    session = authority.session.copy()
    blob = export_snapshot(vault, key, UUID(session["user_id"]), expected + 1)
    if not authority.session or authority.session["session_id"] != session["session_id"]:
        raise PermissionError("Session changed")
    response = request(authority, "PUT", content=blob, headers={
        "Content-Type": "application/octet-stream", "X-Vault-Version": str(expected),
    })
    return response.json()["revision"]
