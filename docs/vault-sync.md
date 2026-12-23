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

## Automatic publication from the desktop

After the first publication, the desktop keeps the snapshot current on its own.
It publishes shortly after an entry is added, changed or deleted, and after the
vault is unlocked, only while the session is trusted and the vault is open. The
phone shows the new records the next time it unlocks.

The desktop keeps a keyed fingerprint (HMAC with the transfer key) of each entry
it published, and merges with the current snapshot:

- An entry the desktop changed since the last publication replaces the phone copy.
- An entry the desktop did not change keeps the phone's edit or deletion.
- An entry deleted on the desktop is removed from the snapshot.
- An entry added on the phone stays in the snapshot.

Nothing is written into the desktop vault by this step. Entries added or deleted
on the phone do not reach the desktop. Cmd/Ctrl+Shift+Y still reviews title
changes. A failed publication is logged without details and tried again after
the next change or unlock.

UI merging of other fields into the desktop vault, offline queues, anti-rollback
history, key recovery and native mobile sync UI are not implemented. Protect the
key: device revocation blocks server access but cannot erase downloaded copies.
