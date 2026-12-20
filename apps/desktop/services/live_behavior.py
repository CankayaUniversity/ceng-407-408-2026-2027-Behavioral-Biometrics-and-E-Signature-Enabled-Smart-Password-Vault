"""Scoped timing verification bound to a privately authenticated device session.

Credentials, signing and profile identity stay in this process. AI output is
never used to grant a session or vault permission.
"""
from datetime import datetime, timezone

import httpx

from packages.behavioral_ai.realtime.risk_events import RiskEventBuilder
from uuid import uuid4

from apps.desktop.services.desktop_session import DesktopSession
from packages.behavioral_ai.realtime.service import MonitoringService, ProfileStore


class LiveBehaviorSession:
    def __init__(
        self, enrollment, client, directory, authority=None, *, risk_threshold=None
    ):
        self.enrollment = enrollment
        self.client = client
        self.service = MonitoringService(
            ProfileStore(directory),
            threshold=3.0 if risk_threshold is None else risk_threshold,
        )
        self.authority = authority or DesktopSession(enrollment, client)
        self.risk_reporting_enabled = risk_threshold is not None
        self.risk_events = None
        self.authority.on_clear = self.clear_monitoring

    def clear_monitoring(self):
        if self.authority.session is None:
            self.risk_events = None
        self.service.logout()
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
    def report_observation(self, observation, attention=False):
        if not self.risk_reporting_enabled or not self.session or not self.token:
            return False

        session_id = self.session["session_id"]
        user_id = self.session["user_id"]
        if self.risk_events is None or self.risk_events.session_id != session_id:
            self.risk_events = RiskEventBuilder(
                session_id, user_id, source="scoped-input"
            )

        profile_id = self.service.profile_id
        if observation["status"] == "verified" and profile_id is None:
            observation = {"status": "profile_unavailable"}

        event = self.risk_events.build(
            observation,
            observed_at=datetime.now(timezone.utc),
            profile_id=profile_id,
            attention=attention is True,
        )
        if event is None:
            return False

        try:
            response = self.client.post(
                f"/v1/sessions/{session_id}/behavioral-risk-events",
                json=event,
                headers={"Authorization": f"Bearer {self.token}"},
            )
            if response.status_code != 202:
                return False

            receipt = response.json()
            return (
                isinstance(receipt, dict)
                and receipt.get("status") == "accepted"
                and receipt.get("sequence") == event["sequence"]
            )
        except (httpx.RequestError, ValueError):
            return False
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
            verifying = self.service.mode == "verify"
            # The desktop sets this after a long idle gap. Only the strictness of
            # the backend decision changes, never what a window must match.
            attention = data.get("attention") is True
            result = self.service.ingest(data.get("samples"))

            if verifying and result["status"] in {
                "verified",
                "insufficient_coverage",
                "invalid_samples",
                "invalid_features",
                "invalid_score",
            }:
                self.report_observation(result, attention=attention)

            if self.service.mode == "enroll" and result["status"] in {
                "enrollment_recorded",
                "insufficient_coverage",
            }:
                self.service.pause()

            return self.result(observation=result)
        self.service.pause()
        return self.result("invalid_command")
