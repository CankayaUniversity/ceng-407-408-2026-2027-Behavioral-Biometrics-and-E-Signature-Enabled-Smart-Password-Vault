"""Scoped timing verification bound to a privately authenticated device session.

Credentials, signing and profile identity stay in this process. AI output is
never used to grant a session or vault permission.
"""

from uuid import uuid4

from apps.desktop.services.desktop_session import DesktopSession
from packages.behavioral_ai.realtime.service import MonitoringService, ProfileStore


class LiveBehaviorSession:
    def __init__(self, enrollment, client, directory, authority=None):
        self.enrollment = enrollment
        self.client = client
        self.service = MonitoringService(ProfileStore(directory), threshold=3.0)
        self.authority = authority or DesktopSession(enrollment, client)
        self.authority.on_clear = self.service.logout

    @property
    def session(self):
        return self.authority.session

    @property
    def token(self):
        return self.authority.token

    def result(self, status=None, observation=None):
        result = dict(observation or self.service.result(status or "ready"))
        if status:
            result["status"] = status
        result["authenticated"] = self.authority.snapshot()["authenticated"]
        if not result["authenticated"]:
            result["verification"] = result["quality"] = None
            if result["status"] == "verified":
                result["status"] = "session_required"
        result["capture_active"] = self.service.active
        return result

    def authorized(self):
        # The shared authority is used by login, dashboard and timing commands.
        # Updating the client also supports the existing offline integration test.
        self.authority.client = self.client
        if not self.authority.authorized():
            return False
        user = self.authority.session["user_id"]
        if self.service.user != user:
            self.service.bind(user, "scoped-input")
        return True

    def logout(self):
        result = self.authority.logout()
        return self.result("stopped_revoke_unconfirmed" if result["reason"] == "REVOKE_UNCONFIRMED" else "stopped")

    def login(self, scan_success):
        result = self.authority.login(scan_success)
        if not result["authenticated"]:
            return self.result("re_enrollment_required" if result["reason"] == "RE_ENROLLMENT_REQUIRED" else "login_failed")
        bound = self.service.bind(self.authority.session["user_id"], "scoped-input")
        return self.result(observation=bound)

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
            if self.service.mode == "enroll" and result["status"] in {"enrollment_recorded", "insufficient_coverage"}:
                self.service.pause()
            return self.result(observation=result)
        self.service.pause()
        return self.result("invalid_command")
