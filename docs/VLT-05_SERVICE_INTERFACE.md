# VLT-05 Vault service interface

Issue #74 defines the local contract between the trusted Electron main process and the Python vault. The adapter uses the existing credential DTOs, `AuthorizedVault`, `BackendSessionAuthority`, and `JsonVaultStorage` from main.

## Transport and trust

Use a child process with private, binary stdin and stdout pipes, consistent with the existing Electron Python workers. Launch a trusted Python executable from the application's installed code with the fixed module invocation below. Pass individual arguments through the process API with shell execution disabled.

```
python -u -m apps.desktop.services.vault_worker <absolute-vault-file> <backend-origin>
```

The host chooses a fixed vault file in its private application data directory, creates the parent directory, and keeps it under the current user's control. Storage retains its existing ACL, permission, reparse-point, symlink, and atomic update checks. The configured backend origin uses HTTPS or approved loopback HTTP for local development. The worker uses a five-second HTTP timeout, disables proxy and credential configuration from the environment, and uses the existing authority's redirect policy.

One process binds to one authenticated session. Send a versioned bootstrap message as the first line from Electron main, after it has obtained the authoritative authentication result. This message travels only on the private pipe, including the Bearer token. Keep bootstrap data out of process arguments, renderer IPC, and logs.

```json
{"version":1,"session_id":"synthetic-session","user_id":"synthetic-user","bearer_token":"synthetic-test-token"}
```

Bootstrap acknowledges configuration with a success response whose `id` is null. The worker verifies the live backend session on protected operations. A bootstrap acknowledgment carries no session authorization. The worker exposes a fixed dispatch table over the pipe and opens no listening socket.

## Version 1 requests and responses

Each frame is a single UTF-8 JSON object terminated by LF. Requests have exactly `version`, `id`, `operation`, and `payload`. Electron main generates unique request IDs using 1–64 ASCII letters, digits, underscores, or hyphens. Use one ordinary request in flight. Host lifecycle messages may run while it is pending.

```json
{"version":1,"id":"req-1","operation":"get_vault_status","payload":{}}
{"version":1,"id":"req-1","ok":true,"result":{"state":"locked"}}
{"version":1,"id":"req-2","ok":false,"error":{"code":"VAULT_LOCKED"}}
```

Valid requests preserve their response ID. Invalid frames without a validated ID and bootstrap responses use null. Result-less operations return a null result. Responses can arrive out of order when a host control overlaps an operation.

| Operation | Payload | Successful result |
| --- | --- | --- |
| `create_vault` | `master_password` | `vault_id` as a string. The new vault starts locked. |
| `unlock_vault` | `master_password` | null |
| `lock_vault` | Empty object | null. Keeps the current binding. |
| `get_vault_status` | Empty object | `state` of `not_created`, `locked`, or `unlocked`. Vault state is separate from session state. |
| `add_credential` | Credential fields | `record_id` as a string |
| `get_credential` | `record_id` | `record_id`, `title`, `username`, `url`, `password`, and `notes` |
| `update_credential` | `record_id` and all required credential fields | null. Replaces the entire record. |
| `delete_credential` | `record_id` | null |
| `list_credentials` | Empty object | Array of summaries with `record_id`, `title`, `username`, and `url` |
| `restrict_session`, `logout`, `shutdown` | Empty object, host only | null after retirement and lock. Worker then exits. |

A credential requires string `title`, `username`, and `password`. Optional string `url` and `notes` default to empty. Title must contain a non-whitespace character. IDs use canonical lowercase hyphenated UUID strings. The master password is a nonempty string. The parser rejects duplicate keys, unexpected fields, coercions, malformed JSON, and invalid UTF-8.

The request frame limit is 64 KiB before LF to bound pipe ingestion and JSON decoding. An oversized or unterminated frame closes the worker after a sanitized failure. UTF-8 byte limits are 512 for title, 1,024 for username, 4,096 for each password, 2,048 for URL, and 8,192 for notes. These limits bound desktop input and should be reviewed with the UI owner. Lists reflect the vault's existing unpaginated contract. The host should continuously drain stdout, validate response shape and correlation, and apply an agreed response budget.

| Error code | Meaning |
| --- | --- |
| `INVALID_REQUEST` | Invalid message, input, or startup configuration |
| `UNSUPPORTED_VERSION`, `UNSUPPORTED_OPERATION` | Version or operation outside the allowlist |
| `REQUEST_TOO_LARGE`, `BUSY` | Input exceeded its size limit or another ordinary operation is pending |
| `UNAUTHORIZED_SESSION` | Current authority denied access, authorization changed, or the binding was retired |
| `VAULT_LOCKED`, `VAULT_ALREADY_EXISTS` | Operation requires an unlocked vault or creation would overwrite a vault |
| `UNLOCK_FAILED` | The envelope could not be authenticated. An incorrect password and damaged authenticated envelope can produce the same failure. |
| `CREDENTIAL_NOT_FOUND` | Requested record is missing |
| `INTEGRITY_FAILURE`, `STORAGE_FAILURE` | Stored data failed format or integrity checks, or I/O failed |
| `INTERNAL_ERROR` | Unexpected failure. Discard the response payload and handle as a service failure. |

## Desktop and Backend handoff

- **Desktop main and preload.** Register explicit IPC methods for the nine vault operations. Validate sender, origin, window, and main frame using the existing pattern. Build the envelope and copy only the selected operation's fields. Bootstrap, options, worker paths, lifecycle messages, and session state remain host-owned. Route a UI logout intent through the trusted logout flow. Avoid logging pipe traffic or caching plaintext replies. Only credential detail reads intentionally return password and notes.
- **Backend authority.** Keep `GET /v1/sessions/{session_id}` authenticated by the matching bearer credential. The existing authority requires the matching user and a live, unrevoked `TRUSTED` session and denies on connection errors. The backend remains responsible for issuance and revocation. On logout, Electron main invalidates local delivery immediately, retires the worker, and calls the existing authenticated backend session revoke endpoint. Local lock and retirement apply even when remote revocation fails. The Backend owner should confirm how the trusted host learns about remote restrictions and how it handles failed revocations.
- **Outstanding operations.** Advance a host-owned generation and discard pending replies before sending restriction, logout, or shutdown. Associate each reply with the current child, generation, outstanding ID, and active renderer window before delivery. On navigation, window close, lost pipe, timeout, or shutdown, discard pending results and retire or terminate the old child. Start a fresh binding only from a newly verified trusted session and require a fresh password unlock. The worker checks VLT-04 authorization at the operation return checkpoint and invalidates pending work when a control arrives. A reply already buffered in the pipe requires the host's delivery check.
- **Limits.** A local write already committed can survive revocation. Backend polling cannot establish a restriction that starts and clears between observations. The adapter retires local access and releases references on a best-effort basis. Python offers no guaranteed memory zeroization. Releasing data already delivered to the renderer is the Desktop owner's responsibility.

## Issue #74 coverage

| Acceptance criterion | Evidence |
| --- | --- |
| All required operations available through the local interface | `test_lifecycle_crud_and_reopen`, `test_subprocess_framing`. Electron wiring and interface approval remain open. |
| Keys and arbitrary filesystem or execution operations excluded | Explicit result fields in `test_lifecycle_crud_and_reopen` and the rejection matrix in `test_invalid_message`. |
| Malformed, unauthorized, and locked requests rejected | `test_invalid_message`, `test_backend_restrictions_deny_and_clear_access`, `test_untrusted_create_and_logout_are_fail_closed`, and `test_lifecycle_crud_and_reopen`. |
| Sanitized errors and session invalidation | `test_errors_never_return_exception_text`, `test_host_control_locks_and_retires_active_binding`, `test_pending_operation_is_denied_at_return_checkpoint`, and `test_pipe_logout_interrupts_pending_unlock`. |
| Contract documented and locally tested | This document and the commands below. Windows and Linux validation use the existing workflow. |

```sh
python -m pytest -q tests/unit/security/test_vault_messages.py tests/integration/security/test_vault_adapter.py
python -m pytest -q tests/unit/security tests/integration/security tests/security
```

Adapter tests use real cryptography and storage with simulated backend HTTP. The subprocess test verifies process framing. Live Electron and Backend integration, cross-platform CI for this branch, and approval from the Desktop and Backend owners remain open.
