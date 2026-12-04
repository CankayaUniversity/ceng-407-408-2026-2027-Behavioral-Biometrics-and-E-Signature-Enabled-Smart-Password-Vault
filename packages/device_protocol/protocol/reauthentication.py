
from dataclasses import dataclass
from datetime import datetime, timezone

from .challenge import AuthenticationChallenge


@dataclass(frozen=True)
class ReauthenticationAttempt:
    session_id: str
    challenge: AuthenticationChallenge

    def validate_for(
        self,
        *,
        session_id: str,
        user_id: str,
        device_id: str,
        active_challenge_id: str,
        active_request_id: str,
        now: datetime | None = None,
    ) -> None:

        if now is None:
            now = datetime.now(timezone.utc)

        if (
            type(self.challenge.version) is not int
            or self.challenge.version != 1
            or self.challenge.purpose != "reauthentication"
        ):
            raise ValueError("INVALID_CHALLENGE")

        if not all(
            isinstance(value, str) and value.strip()
            for value in (
                self.session_id,
                self.challenge.challenge_id,
                self.challenge.request_id,
                self.challenge.user_id,
                self.challenge.device_id,
                self.challenge.nonce,
            )
        ):
            raise ValueError("INVALID_CHALLENGE")

        if self.session_id != session_id:
            raise ValueError("SESSION_MISMATCH")

        if (
            self.challenge.user_id != user_id
            or self.challenge.device_id != device_id
        ):
            raise ValueError("CHALLENGE_CONTEXT_MISMATCH")

        if (
            self.challenge.challenge_id != active_challenge_id
            or self.challenge.request_id != active_request_id
        ):
            raise ValueError("STALE_ATTEMPT")

        try:
            expiry = datetime.fromisoformat(
                self.challenge.expires_at.replace("Z", "+00:00")
            )
        except (ValueError, TypeError, AttributeError):
            raise ValueError("INVALID_CHALLENGE") from None

        if expiry.tzinfo is None or now.tzinfo is None:
            raise ValueError("INVALID_CHALLENGE")

        if expiry <= now:
            raise ValueError("EXPIRED_CHALLENGE")

class ReauthenticationContext:
    def __init__(
        self,
        *,
        session_id: str,
        user_id: str,
        device_id: str,
    ):
        self.session_id = session_id
        self.user_id = user_id
        self.device_id = device_id
        self._active = None
        self._seen_challenges = set()
        self._seen_requests = set()

    @property
    def active(self):
        return self._active

    def invalidate(self):
        self._active = None

    def activate(
        self,
        attempt: ReauthenticationAttempt,
        *,
        now: datetime | None = None,
    ):
        self.invalidate()

        challenge = attempt.challenge

        attempt.validate_for(
            session_id=self.session_id,
            user_id=self.user_id,
            device_id=self.device_id,
            active_challenge_id=challenge.challenge_id,
            active_request_id=challenge.request_id,
            now=now,
        )

        if (
            challenge.challenge_id in self._seen_challenges
            or challenge.request_id in self._seen_requests
        ):
            raise ValueError("STALE_ATTEMPT")

        self._seen_challenges.add(challenge.challenge_id)
        self._seen_requests.add(challenge.request_id)
        self._active = attempt

    def consume(
        self,
        *,
        challenge_id: str,
        request_id: str,
        now: datetime | None = None,
    ) -> ReauthenticationAttempt:

        attempt = self._active

        if attempt is None:
            raise ValueError("NO_ACTIVE_ATTEMPT")

        if (
            challenge_id != attempt.challenge.challenge_id
            or request_id != attempt.challenge.request_id
        ):
            raise ValueError("STALE_ATTEMPT")

        self.invalidate()

        attempt.validate_for(
            session_id=self.session_id,
            user_id=self.user_id,
            device_id=self.device_id,
            active_challenge_id=challenge_id,
            active_request_id=request_id,
            now=now,
        )

        return attempt
