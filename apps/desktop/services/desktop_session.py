"""One private authority for desktop login and behavioral session ownership."""

from base64 import urlsafe_b64decode
from dataclasses import asdict
from datetime import datetime, timezone
from uuid import uuid4

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from packages.device_protocol.protocol.challenge import AuthenticationChallenge
from packages.device_protocol.protocol.response import build_signed_message
from packages.device_protocol.protocol.signing import DeviceSigner
from packages.device_protocol.protocol.reauthentication import (
    ReauthenticationAttempt,
    ReauthenticationContext,
)


RECOVERABLE_STATES = {"SUSPICIOUS", "REAUTH_REQUIRED"}


def _error_code(response):
    body = response.json()
    error = body.get("error") if isinstance(body, dict) else None
    if not isinstance(error, dict) or not isinstance(error.get("code"), str):
        raise ValueError("Invalid error response")
    return error["code"]


class DesktopSession:
    def __init__(self, enrollment, client):
        self.enrollment = enrollment
        self.client = client
        self.session = None
        self.token = None
        self.challenge = None
        self.pending_session_id = None
        self.reauth_context = None
        self.reauth_handle = None
        self.reauth_proof_sent = False
        self.state = "SIGNED_OUT"
        self.reason = "NOT_SIGNED_IN"
        self.expires_at = None
        self.on_clear = lambda: None

    @staticmethod
    def future(value):
        if not isinstance(value, str):
            return False
        try:
            expiry = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return expiry.tzinfo is not None and expiry > datetime.now(timezone.utc)
        except ValueError:
            return False

    @property
    def device_ready(self):
        worker = self.enrollment
        return bool(worker.paired and worker.enrolled and not worker.uncertain
                    and worker.device is not None and worker.registration is not None
                    and worker.slot is not None)

    def clear(self, state="SIGNED_OUT", reason="NOT_SIGNED_IN"):
        self.session = self.token = self.challenge = self.pending_session_id = None
        self.reauth_context = self.reauth_handle = None
        self.reauth_proof_sent = False
        self.expires_at = None
        self.state, self.reason = state, reason
        self.on_clear()

    def snapshot(self):
        if self.expires_at and not self.future(self.expires_at):
            self.clear("EXPIRED", "SESSION_EXPIRED")
        return {"schema_version": 1, "state": self.state, "reason": self.reason,
                "authenticated": self.state == "TRUSTED", "device_ready": self.device_ready,
                "expires_at": self.expires_at, "mode": "simulator"}

    def linked_devices(self, data):
        if not self.authorized():
            return {"ok": False}
        sid = self.session["session_id"]
        url = f"/v1/sessions/{sid}/devices"
        headers = {"Authorization": f"Bearer {self.token}"}
        try:
            if data["action"] == "list":
                response = self.client.get(url, headers=headers)
            elif data.get("session") != sid:
                return {"ok": False}
            elif data["action"] == "approve":
                response = self.client.post(
                    url, headers=headers, json={"public_key": data["public_key"]}
                )
            elif data["action"] == "revoke":
                from uuid import UUID
                device = UUID(data["device_id"])
                response = self.client.post(f"{url}/{device}/revoke", headers=headers)
            else:
                return {"ok": False}
            if response.status_code in (200, 201):
                return {"ok": True, "session": sid, "data": response.json()}
        except (KeyError, ValueError, httpx.RequestError):
            pass
        return {"ok": False}

    def logout(self):
        session, token = self.session, self.token
        self.clear("SIGNED_OUT", "SIGNED_OUT")
        if session and token:
            try:
                response = self.client.post(
                    f"/v1/sessions/{session['session_id']}/revoke",
                    headers={"Authorization": f"Bearer {token}"})
                if response.status_code not in (200, 401):
                    self.reason = "REVOKE_UNCONFIRMED"
            except httpx.RequestError:
                self.reason = "REVOKE_UNCONFIRMED"
        return self.snapshot()

    def authorized(self, *, confirmed_reauth=None):
        if self.session is None or not self.token:
            return False
        if not self.device_ready:
            self.clear("FAILED", "DEVICE_UNAVAILABLE")
            return False
        if not self.future(self.session["expires_at"]):
            self.clear("EXPIRED", "SESSION_EXPIRED")
            return False
        try:
            response = self.client.get(
                f"/v1/sessions/{self.session['session_id']}",
                headers={"Authorization": f"Bearer {self.token}"})
            if response.status_code != 200:
                # 401 cannot distinguish revocation from server-side expiry.
                # Report rejection rather than inventing an authoritative state.
                if response.status_code >= 500:
                    self.clear("UNAVAILABLE", "BACKEND_UNAVAILABLE")
                else:
                    self.clear("FAILED", "SESSION_REJECTED")
                return False
            data = response.json()
            if (data["session_id"] != self.session["session_id"]
                    or data["user_id"] != self.session["user_id"]):
                self.clear("FAILED", "SESSION_CONTEXT_MISMATCH")
                return False
            if not self.future(data["expires_at"]):
                self.clear("EXPIRED", "SESSION_EXPIRED")
                return False
            if data["state"] in RECOVERABLE_STATES and data.get("revoked_at") is None:
                # Keep the original bearer private for BE-12 recovery and logout.
                newly_restricted = self.state not in RECOVERABLE_STATES
                self.session = data
                self.expires_at = data["expires_at"]
                self.state, self.reason = data["state"], "SESSION_RESTRICTED"
                if newly_restricted:
                    self.reauth_context = self.reauth_handle = None
                    self.reauth_proof_sent = False
                    self.on_clear()
                return False
            if data["state"] != "TRUSTED" or data.get("revoked_at") is not None:
                state = "REVOKED" if data.get("revoked_at") is not None else data["state"]
                if state not in {"REVOKED", "EXPIRED", "LOCKED"}:
                    state = "FAILED"
                self.clear(state, "SESSION_RESTRICTED")
                if state == "LOCKED":
                    self.expires_at = data["expires_at"]
                return False
            # Polling alone cannot grant a new vault binding after restriction.
            if self.state in RECOVERABLE_STATES and (
                confirmed_reauth is None or data.get("last_reauth_at") != confirmed_reauth
            ):
                return False
            self.session = data
            self.expires_at = data["expires_at"]
            self.state, self.reason = "TRUSTED", "SESSION_CONFIRMED"
            return True
        except httpx.RequestError:
            self.clear("UNAVAILABLE", "BACKEND_UNAVAILABLE")
        except (ValueError, TypeError, KeyError):
            self.clear("FAILED", "INVALID_SESSION_RESPONSE")
        return False

    def status(self):
        if self.session is not None:
            self.authorized()
        return self.snapshot()

    def begin(self):
        self.logout()
        if not self.device_ready:
            self.clear("FAILED", "RE_ENROLLMENT_REQUIRED")
            return self.snapshot()
        worker = self.enrollment
        try:
            response = self.client.post("/v1/auth/challenges", json={
                "user_id": worker.registration["user_id"],
                "device_id": worker.device.device_id, "purpose": "login"})
            if response.status_code != 201:
                self.clear("FAILED", "CHALLENGE_REJECTED")
                return self.snapshot()
            issuance = response.json()
            challenge = AuthenticationChallenge(**issuance["challenge"])
            if (type(challenge.version) is not int or challenge.version != 1
                    or challenge.user_id != worker.registration["user_id"]
                    or challenge.device_id != worker.device.device_id
                    or challenge.purpose != "login"
                    or not all(isinstance(value, str) and value.strip() for value in
                               (challenge.challenge_id, challenge.request_id, challenge.nonce, issuance["session_id"]))):
                raise ValueError()
            if not self.future(challenge.expires_at):
                self.clear("EXPIRED", "CHALLENGE_EXPIRED")
                return self.snapshot()
            self.challenge, self.pending_session_id = challenge, issuance["session_id"]
            self.expires_at = challenge.expires_at
            self.state, self.reason = "AUTH_PENDING", "CHALLENGE_ISSUED"
        except httpx.RequestError:
            self.clear("UNAVAILABLE", "BACKEND_UNAVAILABLE")
        except (ValueError, TypeError, KeyError):
            self.clear("FAILED", "INVALID_CHALLENGE_RESPONSE")
        return self.snapshot()

    def complete(self, scan_success):
        if type(scan_success) is not bool:
            self.clear("FAILED", "INVALID_SCAN_REQUEST")
            return self.snapshot()
        if self.challenge is None:
            if self.session is not None:
                self.logout()
            if self.state != "EXPIRED":
                self.clear("FAILED", "NO_PENDING_LOGIN")
            return self.snapshot()
        if not self.device_ready:
            self.clear("FAILED", "DEVICE_UNAVAILABLE")
            return self.snapshot()
        challenge, pending_id = self.challenge, self.pending_session_id
        if not self.future(challenge.expires_at):
            self.clear("EXPIRED", "CHALLENGE_EXPIRED")
            return self.snapshot()
        # Consume the local attempt once; retry always starts a fresh challenge.
        self.clear("FAILED", "LOGIN_FAILED")
        try:
            signed = self.enrollment.sign_login_challenge(challenge, scan_success=scan_success)
            response = self.client.post("/v1/auth/verify", json=asdict(signed))
            if response.status_code >= 500:
                self.clear("UNAVAILABLE", "OUTCOME_UNKNOWN")
                return self.snapshot()
            if response.status_code != 200:
                codes = {"EXPIRED_CHALLENGE": ("EXPIRED", "CHALLENGE_EXPIRED"),
                         "REPLAY_DETECTED": ("FAILED", "REPLAY_REJECTED"),
                         "DEVICE_MISMATCH": ("FAILED", "DEVICE_MISMATCH"),
                         "VERIFICATION_FAILED": ("FAILED", "SCAN_REJECTED")}
                state, reason = codes.get(_error_code(response), ("FAILED", "LOGIN_REJECTED"))
                self.clear(state, reason)
                return self.snapshot()
            data = response.json()
            session, token = data["session"], data["access_token"]
            if (data.get("token_type") != "bearer" or not isinstance(token, str) or not token
                    or session["session_id"] != pending_id
                    or session["user_id"] != challenge.user_id
                    or session["state"] != "TRUSTED" or session.get("revoked_at") is not None
                    or not self.future(session["expires_at"])):
                raise ValueError()
            self.session, self.token = session, token
            # A success reply alone is insufficient; confirm its private credential.
            self.authorized()
        except httpx.RequestError:
            self.clear("UNAVAILABLE", "OUTCOME_UNKNOWN")
        except (ValueError, TypeError, KeyError):
            self.clear("FAILED", "INVALID_LOGIN_RESPONSE")
        return self.snapshot()

    def login(self, scan_success):
        if self.begin()["state"] == "AUTH_PENDING":
            return self.complete(scan_success)
        return self.snapshot()

    def reauth_begin(self):
        self.status()
        if self.state not in RECOVERABLE_STATES or not self.session or not self.token:
            return {"result": "unavailable"}
        session, worker = self.session, self.enrollment
        if self.reauth_context is None:
            self.reauth_context = ReauthenticationContext(
                session_id=session["session_id"],
                user_id=session["user_id"],
                device_id=worker.device.device_id,
            )
        context = self.reauth_context
        context.invalidate()
        self.reauth_handle = None
        try:
            response = self.client.post("/v1/auth/challenges", json={
                "purpose": "reauthentication",
                "session_id": context.session_id,
                "user_id": context.user_id,
                "device_id": context.device_id,
            }, headers={"Authorization": f"Bearer {self.token}"})
            if response.status_code == 429:
                if _error_code(response) == "REAUTH_ATTEMPT_LIMIT_REACHED":
                    return {"result": "limit_reached"}
            if response.status_code != 201:
                self.status()
                return {"result": "unavailable"}
            data = response.json()
            attempt = ReauthenticationAttempt(
                data["session_id"], AuthenticationChallenge(**data["challenge"])
            )
            context.activate(attempt)
            expires = datetime.fromisoformat(attempt.challenge.expires_at.replace("Z", "+00:00"))
            self.reauth_handle = uuid4().hex
            reply = {"attemptId": self.reauth_handle, "expiresAt": int(expires.timestamp() * 1000)}
            if worker.three_finger:
                reply["threeFinger"] = True
            return reply
        except httpx.RequestError:
            return {"result": "unavailable"}
        except (ValueError, TypeError, KeyError):
            return {"result": "failed"}

    def reauth_verify(self, handle, scans=None):
        context = self.reauth_context
        if handle is None or handle != self.reauth_handle or context is None or context.active is None:
            return {"result": "failed"}
        if not self.device_ready:
            self.clear("FAILED", "DEVICE_UNAVAILABLE")
            return {"result": "unavailable"}
        self.reauth_handle = None
        try:
            challenge = context.active.challenge
            attempt = context.consume(challenge_id=challenge.challenge_id, request_id=challenge.request_id)
            proof = self.enrollment.sign_reauthentication_challenge(
                attempt,
                session_id=context.session_id,
                active_challenge_id=challenge.challenge_id,
                active_request_id=challenge.request_id,
                scan_success=True,
                scans=scans,
            )
            self.reauth_proof_sent = True
            response = self.client.post("/v1/auth/verify", json=asdict(proof),
                                        headers={"Authorization": f"Bearer {self.token}"})
            if response.status_code >= 500:
                self.logout()
                return {"result": "unavailable"}
            if response.status_code != 200:
                self.reauth_proof_sent = False
                error = _error_code(response)
                return {"result": "expired" if error == "EXPIRED_CHALLENGE" else "failed"}

            result = response.json()["session"]
            last_reauth = result["last_reauth_at"]
            if (
                result["session_id"] != context.session_id
                or result["user_id"] != context.user_id
                or result["state"] != "TRUSTED"
                or result.get("revoked_at") is not None
                or result["expires_at"] != self.session["expires_at"]
                or not isinstance(last_reauth, str)
                or not last_reauth
                or not self.authorized(confirmed_reauth=last_reauth)
            ):
                self.logout()
                return {"result": "failed"}
            return {"result": "verified"}
        except httpx.RequestError:
            self.logout()
            return {"result": "unavailable"}
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            if self.reauth_proof_sent:
                self.logout()
            return {"result": "expired" if str(exc) == "EXPIRED_CHALLENGE" else "failed"}

    def reauth_cancel(self):
        if self.reauth_proof_sent:
            return self.logout()
        if self.reauth_context is not None:
            self.reauth_context.invalidate()
        self.reauth_handle = None
        return self.snapshot()

    def step_up(self):
        """Ask the backend for a fresh fingerprint. This only restricts the session."""
        if not self.authorized():
            return self.snapshot()
        try:
            self.client.post(
                f"/v1/sessions/{self.session['session_id']}/step-up",
                headers={"Authorization": f"Bearer {self.token}"})
        except httpx.RequestError:
            self.clear("UNAVAILABLE", "BACKEND_UNAVAILABLE")
            return self.snapshot()
        # The backend is the authority: read the state back instead of assuming it.
        self.authorized()
        return self.snapshot()

    def confirm_fill(self, scan_success):
        """Check one fingerprint for one autofill.

        The device signs a fresh local challenge. The session stays as it is, so
        the vault remains open and the backend records nothing about the fill.
        """
        if type(scan_success) is not bool or not self.authorized():
            return {"result": "unavailable"}
        worker = self.enrollment
        try:
            challenge = AuthenticationChallenge.create(
                request_id=str(uuid4()),
                user_id=worker.registration["user_id"],
                device_id=worker.device.device_id,
                purpose="autofill",
            )
            proof = worker.sign_autofill_challenge(challenge, scan_success=scan_success)
            expected = {
                "request_id": challenge.request_id,
                "user_id": challenge.user_id,
                "purpose": "autofill",
                "nonce": challenge.nonce,
                "verified": True,
            }
            message = build_signed_message(
                version=challenge.version,
                challenge_id=challenge.challenge_id,
                device_id=challenge.device_id,
                payload=expected,
            )
            signature = urlsafe_b64decode(proof.signature + "=" * (-len(proof.signature) % 4))
            key = Ed25519PublicKey.from_public_bytes(worker.device.export_public_key())
            if self.future(challenge.expires_at) and DeviceSigner.verify(key, message, signature):
                return {"result": "confirmed"}
        except (ValueError, TypeError, KeyError, AttributeError):
            pass
        return {"result": "failed"}

    def handle(self, command, data=None):
        if command == "confirm_fill":
            return self.confirm_fill(data.get("scanSuccess") if isinstance(data, dict) else None)
        if command == "step_up":
            return self.step_up()
        if command == "begin":
            return self.begin()
        if command == "complete":
            return self.complete(data.get("scanSuccess") if isinstance(data, dict) else None)
        if command == "status":
            return self.status()
        if command == "logout":
            return self.logout()
        if command == "reauth_begin":
            return self.reauth_begin()
        if command == "reauth_verify":
            if not isinstance(data, dict):
                return {"result": "failed"}
            return self.reauth_verify(data.get("attemptId"), data.get("scans"))
        if command == "reauth_cancel":
            return self.reauth_cancel()
        return {**self.snapshot(), "reason": "INVALID_COMMAND"}
