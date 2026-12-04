from datetime import datetime, timedelta, timezone
from enum import Enum

from sqlalchemy import select, update
from sqlalchemy.orm import Session as DatabaseSession

from .audit_service import record_security_event
from .models import BehavioralRiskEvent, Session
from .schemas.behavioral_risk import BehavioralRiskEventRequest


MAX_REPORT_AGE = timedelta(minutes=2)
MAX_CLOCK_SKEW = timedelta(seconds=5)
REPORTING_STATES = ("TRUSTED", "SUSPICIOUS", "REAUTH_REQUIRED")


class RiskIngestResult(Enum):
    ACCEPTED = "ACCEPTED"
    UNAUTHORIZED = "UNAUTHORIZED"
    STALE_TIMESTAMP = "STALE_TIMESTAMP"
    OUT_OF_ORDER = "OUT_OF_ORDER"
    DUPLICATE_WINDOW = "DUPLICATE_WINDOW"


def ingest_behavioral_risk(
    db: DatabaseSession, session: Session, report: BehavioralRiskEventRequest
) -> RiskIngestResult:
    if (
        str(report.claimed_user_id) != session.user_id
        or session.state not in REPORTING_STATES
    ):
        return RiskIngestResult.UNAUTHORIZED

    # Serialize reports and session mutations. A conditional write also takes
    # the writer lock on SQLite, where SELECT FOR UPDATE is unsupported.
    locked = db.execute(
        update(Session)
        .where(
            Session.session_id == session.session_id,
            Session.user_id == session.user_id,
            Session.access_token_hash == session.access_token_hash,
            Session.state.in_(REPORTING_STATES),
            Session.revoked_at.is_(None),
        )
        .values(state=Session.state)
        .execution_options(synchronize_session=False)
    )
    if locked.rowcount != 1:
        return RiskIngestResult.UNAUTHORIZED
    db.refresh(session, attribute_names=["created_at", "expires_at"])
    now = datetime.now(timezone.utc)
    if session.expires_at <= now:
        return RiskIngestResult.UNAUTHORIZED
    earliest = max(now - MAX_REPORT_AGE, session.created_at)
    if not earliest <= report.observed_at <= now + MAX_CLOCK_SKEW:
        return RiskIngestResult.STALE_TIMESTAMP

    latest = db.execute(
        select(BehavioralRiskEvent.sequence, BehavioralRiskEvent.observed_at)
        .where(BehavioralRiskEvent.session_id == session.session_id)
        .order_by(BehavioralRiskEvent.sequence.desc())
        .limit(1)
    ).first()
    if latest is not None and (
        report.sequence <= latest.sequence or report.observed_at < latest.observed_at
    ):
        return RiskIngestResult.OUT_OF_ORDER

    window_id = str(report.window_id)
    duplicate = db.scalar(
        select(BehavioralRiskEvent.sequence).where(
            BehavioralRiskEvent.session_id == session.session_id,
            BehavioralRiskEvent.window_id == window_id,
        )
    )
    if duplicate is not None:
        return RiskIngestResult.DUPLICATE_WINDOW

    db.add(
        BehavioralRiskEvent(
            session_id=session.session_id,
            sequence=report.sequence,
            window_id=window_id,
            profile_id=str(report.profile_id) if report.profile_id is not None else None,
            schema_version=report.schema_version,
            observed_at=report.observed_at,
            received_at=now,
            source=report.source,
            quality=report.quality,
            risk_level=report.risk_level,
        )
    )
    record_security_event(
        db,
        event_type="BEHAVIORAL_RISK_EVENT_ACCEPTED",
        severity="INFO",
        reason_code=(
            "BEHAVIORAL_REPORT_SCORED"
            if report.quality == "scored"
            else "BEHAVIORAL_REPORT_UNSCORED"
        ),
        session_id=session.session_id,
    )
    return RiskIngestResult.ACCEPTED
