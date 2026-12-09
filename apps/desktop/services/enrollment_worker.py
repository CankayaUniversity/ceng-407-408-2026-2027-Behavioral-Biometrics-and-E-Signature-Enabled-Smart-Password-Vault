"""Private, line-delimited JSON bridge for the local Electron enrollment UI.

One worker owns one enrollment attempt. Keys and pairing credentials never leave
this process. Devices are intentionally memory-only until the application exits.
"""

import json
import math
import os
import sys
import signal
from base64 import urlsafe_b64encode
from datetime import datetime, timezone
from pathlib import Path

import httpx

from packages.behavioral_ai.features import FEATURE_VERSION
from packages.device_protocol.fingerprint.models import FingerSlot
from packages.device_protocol.simulator.enrollment_service import FingerprintEnrollmentService
from packages.device_protocol.simulator.mock_device import MockFingerprintDevice

from packages.device_protocol.protocol.challenge import AuthenticationChallenge
from packages.device_protocol.protocol.response import AuthenticationResponse
from dataclasses import asdict
from apps.desktop.services.live_behavior import LiveBehaviorSession
from apps.desktop.services.desktop_session import DesktopSession
from packages.device_protocol.protocol.reauthentication import ReauthenticationAttempt


class EnrollmentWorker:
    def __init__(self, client):
        self.client = client
        self.device = None
        self.registration = None
        self.slot = None
        self.enrolled = False
        self.paired = False
        self.uncertain = False
        self.started = False

    def snapshot(self):
        user = self.registration
        return {
            "userId": user["user_id"] if user else None,
            "deviceId": self.device.device_id if self.device else None,
            "fingerSlot": self.slot.value if self.slot else None,
            "registered": user is not None,
            "enrolled": self.enrolled,
            "paired": self.paired,
            "pairingStatus": "PENDING" if self.paired else None,
            "uncertain": self.uncertain,
        }

    def result(self, code=None, retryable=False):
        return {"snapshot": self.snapshot(), "error": code, "retryable": retryable}

    def post(self, path, payload, headers=None):
        try:
            response = self.client.post(path, json=payload, headers=headers)
        except httpx.ConnectError:
            return None, self.result("DISCONNECTED", retryable=self.registration is not None)
        except httpx.RequestError:
            # A timed-out write may already have committed. Never repeat it blindly.
            self.uncertain = True
            return None, self.result("OUTCOME_UNKNOWN")
        if response.status_code != 201:
            codes = {401: "PAIRING_EXPIRED", 409: "DEVICE_ALREADY_REGISTERED", 422: "VALIDATION_ERROR"}
            code = codes.get(response.status_code, "OUTCOME_UNKNOWN")
            if code == "OUTCOME_UNKNOWN":
                self.uncertain = True
            return None, self.result(code)
        try:
            data = response.json()
            if path == "/v1/users":
                for key in ("user_id", "pairing_code", "pairing_code_expires_at"):
                    if not isinstance(data[key], str) or not data[key]:
                        raise ValueError()
                expiry = datetime.fromisoformat(data["pairing_code_expires_at"].replace("Z", "+00:00"))
                if expiry.tzinfo is None:
                    raise ValueError()
            elif data["user_id"] != self.registration["user_id"] or data["device_id"] != self.device.device_id or data["pairing_status"] != "PENDING":
                raise ValueError()
        except (ValueError, KeyError, TypeError):
            self.uncertain = True
            return None, self.result("OUTCOME_UNKNOWN")
        return data, None

    def register(self, data):
        if self.started:
            return self.result("ALREADY_STARTED")
        name = data.get("displayName", "")
        device_id = data.get("deviceId", "")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
            return self.result("VALIDATION_ERROR")
        if not isinstance(device_id, str) or not 1 <= len(device_id.strip()) <= 36:
            return self.result("VALIDATION_ERROR")
        try:
            self.slot = FingerSlot(data.get("fingerSlot"))
        except (ValueError, TypeError):
            return self.result("VALIDATION_ERROR")
        self.device = MockFingerprintDevice(device_id.strip())
        self.started = True
        user, error = self.post("/v1/users", {"display_name": name.strip()})
        if error:
            return error
        self.registration = user
        return self.result()

    def complete(self):
        if not self.registration or self.uncertain:
            return self.result("OUTCOME_UNKNOWN" if self.uncertain else "NOT_REGISTERED")
        if self.paired:
            return self.result()
        expiry = datetime.fromisoformat(self.registration["pairing_code_expires_at"].replace("Z", "+00:00"))
        if expiry <= datetime.now(timezone.utc):
            return self.result("PAIRING_EXPIRED")
        if not self.enrolled:
            self.enrolled = FingerprintEnrollmentService(self.device).enroll_finger(
                self.registration["user_id"], self.slot.value
            )
            if not self.enrolled:
                return self.result("DEVICE_REJECTED", retryable=True)
        public_key = urlsafe_b64encode(self.device.export_public_key()).decode("ascii").rstrip("=")
        _, error = self.post("/v1/devices/pair", {
            "user_id": self.registration["user_id"],
            "device_id": self.device.device_id,
            "public_key": public_key,
        }, {"Authorization": f"Bearer {self.registration['pairing_code']}"})
        if error:
            return error
        self.paired = True
        self.registration.pop("pairing_code", None)
        return self.result()


    def sign_login_challenge(
        self,
        challenge: AuthenticationChallenge,
        *,
        scan_success: bool,
    ) -> AuthenticationResponse:

        if self.uncertain:
            raise ValueError("OUTCOME_UNKNOWN")

        if (
            not self.paired
            or not self.enrolled
            or self.device is None
            or self.registration is None
            or self.slot is None
        ):
            raise ValueError("RE_ENROLLMENT_REQUIRED")

        if (
            challenge.user_id != self.registration["user_id"]
            or challenge.device_id != self.device.device_id
        ):
            raise ValueError("CHALLENGE_CONTEXT_MISMATCH")

        if challenge.version != 1 or challenge.purpose != "login":
            raise ValueError("INVALID_CHALLENGE")

        expiry = datetime.fromisoformat(
            challenge.expires_at.replace("Z", "+00:00")
        )

        if expiry.tzinfo is None:
            raise ValueError("INVALID_CHALLENGE")

        if expiry <= datetime.now(timezone.utc):
            raise ValueError("EXPIRED_CHALLENGE")

        if type(scan_success) is not bool:
            raise ValueError("VALIDATION_ERROR")

        return self.device.respond_to_challenge(
            challenge,
            self.slot,
            scan_success=scan_success,
        )


    def sign_reauthentication_challenge(
        self,
        attempt: ReauthenticationAttempt,
        *,
        session_id: str,
        active_challenge_id: str,
        active_request_id: str,
        scan_success: bool,
    ) -> AuthenticationResponse:

        if self.uncertain:
            raise ValueError("OUTCOME_UNKNOWN")

        if (
            not self.paired
            or not self.enrolled
            or self.device is None
            or self.registration is None
            or self.slot is None
        ):
            raise ValueError("RE_ENROLLMENT_REQUIRED")

        if type(scan_success) is not bool:
            raise ValueError("VALIDATION_ERROR")

        attempt.validate_for(
            session_id=session_id,
            user_id=self.registration["user_id"],
            device_id=self.device.device_id,
            active_challenge_id=active_challenge_id,
            active_request_id=active_request_id,
        )

        return self.device.respond_to_challenge(
            attempt.challenge,
            self.slot,
            scan_success=scan_success,
        )

    
    def sign_login_request(self, data):
        if not isinstance(data, dict):
            return self.result("VALIDATION_ERROR")

        challenge_data = data.get("challenge")

        if not isinstance(challenge_data, dict):
            return self.result("INVALID_CHALLENGE")

        if type(challenge_data.get("version")) is not int:
            return self.result("INVALID_CHALLENGE")

        required_fields = (
            "challenge_id",
            "request_id",
            "user_id",
            "device_id",
            "purpose",
            "nonce",
            "expires_at",
        )

        for field in required_fields:
            value = challenge_data.get(field)

            if not isinstance(value, str) or not value.strip():
                return self.result("INVALID_CHALLENGE")

        try:
            challenge = AuthenticationChallenge(**challenge_data)
        except (ValueError, TypeError):
            return self.result("INVALID_CHALLENGE")

        try:
            response = self.sign_login_challenge(
                challenge,
                scan_success=data.get("scanSuccess"),
            )
        except ValueError as exc:
            allowed_errors = {
                "OUTCOME_UNKNOWN",
                "RE_ENROLLMENT_REQUIRED",
                "CHALLENGE_CONTEXT_MISMATCH",
                "INVALID_CHALLENGE",
                "EXPIRED_CHALLENGE",
                "VALIDATION_ERROR",
            }

            code = str(exc)

            if code not in allowed_errors:
                code = "INVALID_CHALLENGE"

            return self.result(code)

        return {
            **self.result(),
            "response": asdict(response),
        }




def load_risk_threshold() -> float | None:
    report_path = os.environ.get("BEHAVIORAL_CALIBRATION_REPORT")
    if not report_path:
        return None

    try:
        report = json.loads(Path(report_path).read_text(encoding="utf-8"))
        if (
            type(report["report_version"]) is not int
            or report["report_version"] != 1
            or report["feature_version"] != FEATURE_VERSION
            or report["model"]["name"] != "standardized-rms-baseline-v1"
            or report["protocol"]["acceptance_rule"] != "distance <= threshold"
        ):
            raise ValueError("Incompatible calibration report")

        threshold = report["calibration"]["threshold"]
        if (
            isinstance(threshold, bool)
            or not isinstance(threshold, (int, float))
            or not math.isfinite(threshold)
            or threshold < 0
        ):
            raise ValueError("Invalid calibration threshold")
        return float(threshold)
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        print(
            "Behavioral risk reporting disabled: invalid calibration report.",
            file=sys.stderr,
        )
        return None


def main():
    def terminate(_signal, _frame):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, terminate)
    with httpx.Client(base_url="http://127.0.0.1:8000", timeout=5.0, trust_env=False, follow_redirects=False) as client:
        worker = EnrollmentWorker(client)
        authority = DesktopSession(worker, client)
        live = None
        if len(sys.argv) == 2:
            live = LiveBehaviorSession(
                worker,
                client,
                sys.argv[1],
                authority=authority,
                risk_threshold=load_risk_threshold(),
            )
        try:
            for line in sys.stdin:
                request = {}
                try:
                    if len(line) > 32000:
                        raise ValueError()
                    request = json.loads(line)
                    command = request.get("command")
                    if command == "register":
                        result = worker.register(request.get("data", {}))
                    elif command == "complete":
                        result = worker.complete()
                    elif command == "sign_login_challenge":
                        result = worker.sign_login_request(request.get("data", {}))
                    elif command == "vault_binding":
                        # Private native host request. Never forwarded to renderer IPC.
                        result = {}
                        if authority.authorized():
                            result = {"binding": {
                                "version": 1,
                                "session_id": authority.session["session_id"],
                                "user_id": authority.session["user_id"],
                                "bearer_token": authority.token,
                            }}
                    elif isinstance(command, str) and command.startswith("auth_"):
                        result = authority.handle(command[5:], request.get("data"))
                    elif isinstance(command, str) and command.startswith("live_") and live:
                        result = live.handle(command[5:], request.get("data"))
                    else:
                        result = worker.result("INVALID_COMMAND")
                except Exception:
                    # Never serialize exception strings: HTTP errors can contain secrets.
                    if live:
                        live.service.pause()
                    result = {"status": "worker_error", "capture_active": False}
                    if isinstance(request, dict) and str(request.get("command", "")).startswith("auth_"):
                        authority.clear("FAILED", "WORKER_ERROR")
                        result = authority.snapshot()
                    elif not isinstance(request, dict) or not isinstance(request.get("command"), str) or not request["command"].startswith("live_"):
                        worker.uncertain = True
                        result = worker.result("OUTCOME_UNKNOWN")
                print(json.dumps(result, allow_nan=False), flush=True)
        finally:
            authority.logout()


if __name__ == "__main__":
    main()
