# SYNC-01 · Encrypted snapshot demo

Merge VLT-08 first for the desktop and phone codecs. Run
`python -m services.backend.app.database.init_db` before starting the backend
to add vault_snapshots. Use only synthetic accounts. Follow mobile-pairing.md
and allow GET and PUT on /v1/sessions/{session_id}/vault through the same
private HTTPS proxy. Preserve X-Vault-Version and Authorization headers.

1. Unlock a desktop vault with at least one test entry. Press Cmd/Ctrl+Shift+Y
   and confirm the first publication. The app generates a random transfer key
   protected locally with Electron safeStorage. Decline if the OS store is
   unavailable. Reveal only in private and close the dialog immediately.
2. On each linked phone open /phone/ and enter the same account ID and private
   transfer key. Choose Review and edit a title, select by number and rename.
   Cancel to inspect titles without uploading. Do not use real secrets.
3. Repeat the shortcut on desktop. Review each changed title and confirm to
   update it locally. Refresh the vault view. Other local fields stay intact.

The server stores one opaque body per owner. A trusted bearer is required.
GET returns 204 initially, otherwise binary AV01 data plus X-Vault-Version.
PUT requires application/octet-stream and the last observed version (initially
zero). Encrypt for the next revision. A 409 means refresh and manually reconcile.
There is no automatic retry. Clients authenticate the contents, not the server.

This is an initial desktop publication and phone-to-desktop title round trip.
The Python publish/download helpers support later explicit versions. Desktop
UI republishing, deletion, field merging, offline queues, anti-rollback history,
key recovery and native mobile sync UI are not implemented. Protect the key:
device revocation blocks server access but cannot erase downloaded copies.
