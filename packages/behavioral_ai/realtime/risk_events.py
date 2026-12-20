"""Convert local verification results into BE-11 version 1 events."""

from datetime import datetime, timezone
from uuid import UUID, uuid4


QUALITY_BY_STATUS = {
    "insufficient_data": "insufficient_data",
    "insufficient_coverage": "insufficient_data",
    "collector_error": "collector_error",
    "invalid_samples": "collector_error",
    "invalid_features": "collector_error",
    "invalid_score": "collector_error",
    "model_not_ready": "profile_unavailable",
    "profile_unavailable": "profile_unavailable",
}

RISK_BY_REASON = {
    "match": "low",
    "behavior_mismatch": "elevated",
}

QUALITY_BY_REASON = {
    "unknown_user": "profile_unavailable",
    "incompatible_feature_version": "profile_unavailable",
    "insufficient_coverage": "insufficient_data",
}


class RiskEventBuilder:
    """Build ordered risk events for one authenticated session."""

    def __init__(self, session_id: str, claimed_user_id: str, *, source: str):
        if source not in {"scoped-input", "deterministic-playback"}:
            raise ValueError("Unsupported risk event source")

        self.session_id = str(UUID(session_id))
        self.claimed_user_id = str(UUID(claimed_user_id))
        self.source = source
        self._sequence = 0
        self._last_observed_at: datetime | None = None

    def build(
        self,
        result: dict,
        *,
        observed_at: datetime,
        profile_id: str | None = None,
        attention: bool = False,
    ) -> dict | None:
        """Build an event for a completed observation or collector failure."""
        status = result["status"]
        risk_level = None

        if status == "verified":
            reason = result["verification"]["reason"]
            risk_level = RISK_BY_REASON.get(reason)
            if risk_level is not None:
                if profile_id is None:
                    raise ValueError("Scored observations require a profile ID")
                quality = "scored"
            else:
                quality = QUALITY_BY_REASON.get(reason, "collector_error")
        else:
            quality = QUALITY_BY_STATUS.get(status)
            if quality is None:
                return None

        if observed_at.utcoffset() is None:
            raise ValueError("Observation time must have a timezone")

        timestamp = observed_at.astimezone(timezone.utc)
        if self._last_observed_at is not None and timestamp < self._last_observed_at:
            raise ValueError("Observation time cannot move backwards")

        event = {
            "schema_version": 1,
            "claimed_user_id": self.claimed_user_id,
            "window_id": str(uuid4()),
            "sequence": self._sequence + 1,
            "observed_at": timestamp.isoformat(),
            "source": self.source,
            "quality": quality,
        }

        if profile_id is not None:
            event["profile_id"] = str(UUID(profile_id))
        if risk_level is not None:
            event["risk_level"] = risk_level
        if attention:
            event["attention"] = True

        self._sequence += 1
        self._last_observed_at = timestamp
        return event