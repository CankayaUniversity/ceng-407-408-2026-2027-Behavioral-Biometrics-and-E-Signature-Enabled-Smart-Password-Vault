import re
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

RFC3339_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]+)?(?:[Zz]|[+-][0-9]{2}:[0-9]{2})"
)


class BehavioralRiskEventRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Annotated[int, Field(strict=True, ge=1, le=1)]
    claimed_user_id: UUID
    window_id: UUID
    profile_id: UUID | None = None
    sequence: Annotated[int, Field(strict=True, ge=1, le=2_147_483_647)]
    observed_at: AwareDatetime
    source: Literal["scoped-input", "deterministic-playback"]
    quality: Literal["scored", "insufficient_data", "collector_error", "profile_unavailable"]
    risk_level: Literal["low", "elevated"] | None = None
    # Set by the desktop after a long idle gap. It can only make detection
    # stricter (one elevated window instead of several), never looser.
    attention: Annotated[bool, Field(strict=True)] = False

    @field_validator("observed_at", mode="before")
    @classmethod
    def require_timestamp_string(cls, value: object) -> str:
        if not isinstance(value, str) or RFC3339_TIMESTAMP.fullmatch(value) is None:
            raise ValueError("observed_at must be an RFC 3339 timestamp")
        return value

    @model_validator(mode="after")
    def validate_quality(self):
        if self.quality == "scored":
            if self.profile_id is None or self.risk_level is None:
                raise ValueError("Scored reports require a profile and risk level")
        elif self.risk_level is not None:
            raise ValueError("Only scored reports may declare a risk level")
        if self.attention and self.source != "scoped-input":
            raise ValueError("Only scoped input may request attention mode")
        return self


class BehavioralRiskEventResponse(BaseModel):
    status: Literal["accepted"] = "accepted"
    sequence: int
