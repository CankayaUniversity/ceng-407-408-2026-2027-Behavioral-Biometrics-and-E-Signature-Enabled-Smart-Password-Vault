from datetime import datetime, timedelta, timezone
from enum import Enum

from sqlalchemy import select, update
from sqlalchemy.orm import Session as DatabaseSession

from packages.behavioral_ai.realtime.suspicious_activity import (
    EvidencePolicy,
    RiskWindow,
    detect_sustained_risk,
)

from .audit_service import record_security_event
from .models import AuthChallenge, BehavioralRiskEvent, Session
from .models.security_event import SecurityEvent
from .schemas.behavioral_risk import BehavioralRiskEventRequest


MAX_REPORT_AGE = timedelta(minutes=2)
MAX_CLOCK_SKEW = timedelta(seconds=5)
REPORTING_STATES = ("TRUSTED", "SUSPICIOUS", "REAUTH_REQUIRED")
EVIDENCE_POLICY = EvidencePolicy.from_environment()


class RiskIngestResult(Enum):
    ACCEPTED = "ACCEPTED"
    UNAUTHORIZED = "UNAUTHORIZED"
    STALE_TIMESTAMP = "STALE_TIMESTAMP"
    OUT_OF_ORDER = "OUT_OF_ORDER"
    DUPLICATE_WINDOW = "DUPLICATE_WINDOW"


def _restriction_evidence(
    db: DatabaseSession,
    session: Session,
    report: BehavioralRiskEventRequest,
    now: datetime,
    policy: EvidencePolicy | None,
) -> dict[str, str | int] | None:
    if policy is None:
        return {"reason_code": "ELEVATED_BEHAVIORAL_RISK"}
    if session.state != "TRUSTED":
        return None
    last_detection = db.scalar(
        select(SecurityEvent.timestamp)
        .where(
            SecurityEvent.session_id == session.session_id,
            SecurityEvent.event_type == "SESSION_MARKED_SUSPICIOUS",
        )
        .order_by(SecurityEvent.timestamp.desc())
        .limit(1)
    )
    if report.attention:
        # After a long idle gap one scored mismatch is enough. The normal
        # cooldown still applies so a reported window cannot repeat the alarm.
        if last_detection is not None and now < last_detection + timedelta(seconds=policy.cooldown_seconds):
            return None
        if report.profile_id is None:
            return None
        return {
            "reason_code": "ATTENTION_MODE_BEHAVIORAL_MISMATCH",
            "valid_windows": 1,
            "sequence": report.sequence,
            "evidence_elapsed_ms": 0,
        }
    event = BehavioralRiskEvent
    preceding = db.execute(
        select(
            event.sequence, event.window_id, event.profile_id, event.observed_at,
            event.source, event.quality, event.risk_level,
        )
        .where(event.session_id == session.session_id)
        .order_by(event.sequence.desc())
        .limit(policy.required_windows - 1)
    )
    current = RiskWindow(
        report.sequence, str(report.window_id), str(report.profile_id),
        report.observed_at, report.source, report.quality, report.risk_level,
    )
    detection = detect_sustained_risk(
        [current, *(RiskWindow(*row) for row in preceding)],
        policy,
        not_before=max(session.last_reauth_at or session.created_at, now - MAX_REPORT_AGE),
        now=now,
        last_detection=last_detection,
    )
    if detection is None:
        return None
    return {
        "reason_code": "SUSTAINED_BEHAVIORAL_RISK",
        "valid_windows": detection.valid_windows,
        "sequence": detection.sequence,
        "evidence_elapsed_ms": detection.evidence_elapsed_ms,
    }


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
    db.refresh(session, attribute_names=["created_at", "expires_at", "state", "last_reauth_at"])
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

    if (
        report.source == "scoped-input"
        and report.quality == "scored"
        and report.risk_level == "elevated"
    ):
        decision_time = datetime.now(timezone.utc)
        evidence = _restriction_evidence(db, session, report, decision_time, EVIDENCE_POLICY)
        if evidence is not None:
            restricted = db.execute(
                update(Session)
                .where(
                    Session.session_id == session.session_id,
                    Session.user_id == session.user_id,
                    Session.state == "TRUSTED",
                    Session.revoked_at.is_(None),
                    Session.expires_at > decision_time,
                    report.observed_at >= decision_time - MAX_REPORT_AGE,
                )
                .values(state="SUSPICIOUS")
                .execution_options(synchronize_session=False)
            )
            if restricted.rowcount == 1:
                db.add(SecurityEvent(
                    event_type="SESSION_MARKED_SUSPICIOUS",
                    severity="WARNING",
                    source="backend",
                    session_id=session.session_id,
                    timestamp=decision_time,
                    sanitized_metadata=evidence,
                ))
        # Preserve BE-12's immediate invalidation of outstanding recovery proofs.
        if report.observed_at >= decision_time - MAX_REPORT_AGE:
            db.execute(
                update(AuthChallenge)
                .where(
                    AuthChallenge.session_id == session.session_id,
                    AuthChallenge.purpose == "reauthentication",
                    AuthChallenge.consumed_at.is_(None),
                )
                .values(consumed_at=decision_time)
            )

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
