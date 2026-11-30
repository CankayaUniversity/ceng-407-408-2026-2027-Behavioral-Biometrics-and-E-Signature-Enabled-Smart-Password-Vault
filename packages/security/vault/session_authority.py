"""VLT-04: trusted-process adapter for backend session authorization.

The renderer must not supply session IDs, Bearer tokens, or trust flags.
Bind this adapter once from the trusted desktop process after authentication.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import httpx


class BackendSessionAuthority:
    """Fail-closed view of one authenticated backend session.

    Session identity is fixed at construction. Generation is an identity hint,
    not a substitute for immediate restriction notifications: an old session
    could theoretically change state twice between two backend observations.
    """

    def __init__(
        self,
        *,
        client: httpx.Client,
        session_id: str,
        user_id: str,
        bearer_token: str,
    ) -> None:
        if not all(isinstance(x, str) and x.strip() for x in (session_id, user_id, bearer_token)):
            raise ValueError("Trusted session identity and credential are required")
        origin = client.base_url
        if origin.scheme != "https" and not (origin.scheme == "http" and origin.host in {"localhost", "127.0.0.1", "::1"}):
            raise ValueError("Session bearer tokens require HTTPS or loopback HTTP")
        self._client = client
        self._session_id = session_id
        self._user_id = user_id
        self._token = bearer_token

    @staticmethod
    def _aware_utc(value: Any) -> datetime:
        if not isinstance(value, str):
            raise ValueError("Invalid session timestamp")
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None or dt.utcoffset() is None:
            raise ValueError("Session timestamp requires a timezone")
        return dt.astimezone(timezone.utc)

    def _trusted_snapshot(self) -> dict[str, Any] | None:
        if not self._token:
            return None
        try:
            response = self._client.get(
                f"/v1/sessions/{self._session_id}",
                headers={"Authorization": f"Bearer {self._token}"},
                follow_redirects=False,
            )
            if response.status_code != 200:
                return None
            data = response.json()
            if not isinstance(data, dict):
                return None
            if data.get("session_id") != self._session_id or data.get("user_id") != self._user_id:
                return None
            if data.get("state") != "TRUSTED" or data.get("revoked_at") is not None:
                return None
            expires_at = self._aware_utc(data.get("expires_at"))
            created_at = self._aware_utc(data.get("created_at"))
            if expires_at <= datetime.now(timezone.utc) or created_at > datetime.now(timezone.utc):
                return None
            last_reauth = data.get("last_reauth_at")
            if last_reauth is not None:
                self._aware_utc(last_reauth)
            return data
        except (httpx.HTTPError, ValueError, TypeError, KeyError, OverflowError):
            return None

    def permitted(self) -> bool:
        return self._trusted_snapshot() is not None

    def generation(self) -> tuple[str, str, str]:
        data = self._trusted_snapshot()
        if data is None:
            raise PermissionError("Session is not currently trusted")
        # Avoid accepting stale reauthentication results from a different session.
        generation = (
            data["session_id"],
            data["created_at"],
            data.get("last_reauth_at") or "",
        )
        return generation

    def close(self) -> None:
        """Drop the in-memory token reference when the session ends.

        This is best effort: immutable Python strings cannot be securely wiped.
        Caller also MUST revoke the session and call AuthorizedVault.restrict_session().
        """
        self._token = ""
