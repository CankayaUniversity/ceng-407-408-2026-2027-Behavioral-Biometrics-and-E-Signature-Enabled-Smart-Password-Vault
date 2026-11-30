"""Scoped timing verification bound to a privately authenticated device session.

Credentials, signing and profile identity stay in this process. AI output is
never used to grant a session or vault permission.
"""

from dataclasses import asdict
from datetime import datetime, timezone
from uuid import uuid4

import httpx

from packages.device_protocol.protocol.challenge import AuthenticationChallenge
from packages.behavioral_ai.realtime.service import MonitoringService, ProfileStore


class LiveBehaviorSession:
    def __init__(self, enrollment, client, directory):
        self.enrollment = enrollment
        self.client = client
        self.service = MonitoringService(ProfileStore(directory), threshold=3.0)
        self.session = None
        self.token = None

    def result(self, status=None, observation=None):
        result = dict(observation or self.service.result(status or "ready"))
        if status:
            result["status"] = status
        result["authenticated"] = self.session is not None
        result["capture_active"] = self.service.active
        return result

    def clear(self):
        self.service.logout()
        self.session = self.token = None

    @staticmethod
    def current(data):
        expiry = datetime.fromisoformat(data["expires_at"].replace("Z", "+00:00"))
        return (data["state"] == "TRUSTED" and data.get("revoked_at") is None
                and expiry.tzinfo is not None and expiry > datetime.now(timezone.utc))

    def authorized(self):
        if self.session is None or not self.token:
            return False
        try:
            response = self.client.get(
                f"/v1/sessions/{self.session['session_id']}",
                headers={"Authorization": f"Bearer {self.token}"},
            )
            data = response.json()
            valid = (response.status_code == 200
                     and data["session_id"] == self.session["session_id"]
                     and data["user_id"] == self.session["user_id"]
                     and self.current(data))
        except (httpx.RequestError, ValueError, KeyError, TypeError):
            valid = False
        if not valid:
            self.clear()
        return valid

    def logout(self):
        session, token = self.session, self.token
        # Stop collection and drop all behavioral state before any network call.
        self.clear()
        confirmed = True
        if session and token:
            try:
                response = self.client.post(
                    f"/v1/sessions/{session['session_id']}/revoke",
                    headers={"Authorization": f"Bearer {token}"},
                )
                confirmed = response.status_code in (200, 401)
            except httpx.RequestError:
                confirmed = False
        return self.result("stopped" if confirmed else "stopped_revoke_unconfirmed")

    def login(self, scan_success):
        self.logout()
        worker = self.enrollment
        if type(scan_success) is not bool:
            return self.result("invalid_command")
        if not worker.paired or worker.registration is None or worker.device is None:
            return self.result("re_enrollment_required")
        try:
            issuance_response = self.client.post("/v1/auth/challenges", json={
                "user_id": worker.registration["user_id"],
                "device_id": worker.device.device_id, "purpose": "login",
            })
            if issuance_response.status_code != 201:
                return self.result("login_failed")
            issuance = issuance_response.json()
            challenge = AuthenticationChallenge(**issuance["challenge"])
            signed = worker.sign_login_challenge(challenge, scan_success=scan_success)
            response = self.client.post("/v1/auth/verify", json=asdict(signed))
            if response.status_code != 200:
                return self.result("login_failed")
            data = response.json()
            session, token = data["session"], data["access_token"]
            # Keep received credentials private, including when context validation fails.
            self.session, self.token = session, token
            if (not isinstance(token, str) or not token
                    or session["session_id"] != issuance["session_id"]
                    or session["user_id"] != worker.registration["user_id"]
                    or not self.current(session) or not self.authorized()):
                self.logout()
                return self.result("login_failed")
            result = self.service.bind(session["user_id"], "scoped-input")
            return self.result(observation=result)
        except (httpx.RequestError, KeyError, TypeError, ValueError):
            self.clear()
            return self.result("login_failed")

    def handle(self, command, data=None):
        data = data if isinstance(data, dict) else {}
        if command == "login":
            return self.login(data.get("scanSuccess"))
        if command == "logout":
            return self.logout()
        if not self.authorized():
            return self.result("session_required")
        if command == "status":
            return self.result("collecting" if self.service.active else "ready" if self.service.profile else "model_not_ready")
        if command == "pause":
            return self.result(observation=self.service.pause())
        if command == "delete":
            return self.result(observation=self.service.delete())
        if command == "finish":
            return self.result(observation=self.service.finish_enrollment())
        if command == "start":
            result = self.service.start(str(uuid4()), data.get("mode"), consent=data.get("consent"))
            return self.result(observation=result)
        if command == "samples":
            result = self.service.ingest(data.get("samples"))
            # Each enrollment recording contributes one complete window. A new
            # explicit recording gets a fresh ID; partial recordings never join.
            if result["status"] == "enrollment_recorded":
                self.service.pause()
            return self.result(observation=result)
        self.service.pause()
        return self.result("invalid_command")
