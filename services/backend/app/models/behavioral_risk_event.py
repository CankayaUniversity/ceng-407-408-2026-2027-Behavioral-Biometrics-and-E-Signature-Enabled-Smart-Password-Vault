from datetime import datetime

from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..database.base import Base
from ..database.types import UTCDateTime


class BehavioralRiskEvent(Base):
    """Validated reports for backend session policy to consume in sequence order."""

    __tablename__ = "behavioral_risk_events"
    __table_args__ = (UniqueConstraint("session_id", "window_id"),)

    session_id: Mapped[str] = mapped_column(
        ForeignKey("sessions.session_id"), primary_key=True
    )
    sequence: Mapped[int] = mapped_column(primary_key=True)
    window_id: Mapped[str] = mapped_column(String(36))
    profile_id: Mapped[str | None] = mapped_column(String(36))
    schema_version: Mapped[int]
    observed_at: Mapped[datetime] = mapped_column(UTCDateTime())
    received_at: Mapped[datetime] = mapped_column(UTCDateTime())
    source: Mapped[str] = mapped_column(String(24))
    quality: Mapped[str] = mapped_column(String(24))
    risk_level: Mapped[str | None] = mapped_column(String(12))
