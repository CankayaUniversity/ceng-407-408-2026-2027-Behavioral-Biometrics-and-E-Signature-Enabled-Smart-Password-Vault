from datetime import datetime, timedelta, timezone
from enum import Enum

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session as DatabaseSession

from .models import AuthChallenge, Session
from .audit_service import record_security_event


INITIAL_SESSION_TTL = timedelta(minutes=15)
REAUTHENTICATION_ATTEMPT_LIMIT = 3

NONTERMINAL_STATES = (
    "LOCKED",
    "AUTH_PENDING",
    "TRUSTED",
    "SUSPICIOUS",
    "REAUTH_REQUIRED",
)


class ReauthenticationStart(Enum):
    ALLOWED = "allowed"
    INELIGIBLE = "ineligible"
    LIMIT_REACHED = "limit_reached"


def create_pending_session(db: DatabaseSession, *, user_id: str) -> Session:
    session = Session(
        user_id=user_id,
        state="AUTH_PENDING",
        expires_at=datetime.now(timezone.utc) + INITIAL_SESSION_TTL,
    )
    db.add(session)
    db.flush()
    return session


def _invalidate_challenges(
    db: DatabaseSession, *, session_id: str, now: datetime
) -> None:
    db.execute(
        update(AuthChallenge)
        .where(
            AuthChallenge.session_id == session_id,
            AuthChallenge.consumed_at.is_(None),
        )
        .values(consumed_at=now)
    )


def _expire_session(
    db: DatabaseSession, *, session_id: str, owner_id: str, now: datetime
) -> None:
    result = db.execute(
        update(Session)
        .where(
            Session.session_id == session_id,
            Session.user_id == owner_id,
            Session.state.in_(NONTERMINAL_STATES),
            Session.expires_at <= now,
        )
        .values(state="EXPIRED")
    )
    if result.rowcount == 1:
        _invalidate_challenges(db, session_id=session_id, now=now)
        record_security_event(
            db,
            event_type="SESSION_EXPIRED",
            severity="INFO",
            reason_code="SESSION_DEADLINE_REACHED",
            session_id=session_id,
        )


def _load_session(
    db: DatabaseSession, *, session_id: str, owner_id: str
) -> Session | None:
    return db.scalar(
        select(Session)
        .where(
            Session.session_id == session_id,
            Session.user_id == owner_id,
        )
        .execution_options(populate_existing=True)
    )


def get_session_for_user(
    db: DatabaseSession, *, session_id: str, owner_id: str
) -> Session | None:
    now = datetime.now(timezone.utc)
    _expire_session(db, session_id=session_id, owner_id=owner_id, now=now)
    return _load_session(db, session_id=session_id, owner_id=owner_id)


def revoke_session_for_user(
    db: DatabaseSession, *, session_id: str, owner_id: str
) -> Session | None:
    now = datetime.now(timezone.utc)
    _expire_session(db, session_id=session_id, owner_id=owner_id, now=now)

    result = db.execute(
        update(Session)
        .where(
            Session.session_id == session_id,
            Session.user_id == owner_id,
            Session.state.in_(NONTERMINAL_STATES),
            Session.expires_at > now,
        )
        .values(state="REVOKED", revoked_at=now)
    )
    if result.rowcount == 1:
        _invalidate_challenges(db, session_id=session_id, now=now)
        record_security_event(
            db,
            event_type="SESSION_REVOKED",
            severity="INFO",
            reason_code="OWNER_REVOKED_SESSION",
            session_id=session_id,
            actor_user_id=owner_id,
        )

    return _load_session(db, session_id=session_id, owner_id=owner_id)


def require_step_up(
    db: DatabaseSession, *, session_id: str, owner_id: str
) -> Session | None:
    """Ask for a fresh fingerprint by moving a trusted session to SUSPICIOUS.

    This only ever makes the session stricter: the recovery path that follows is
    the same BE-12 reauthentication used after a behavioral restriction. A
    session that is already restricted is returned unchanged.
    """
    now = datetime.now(timezone.utc)
    _expire_session(db, session_id=session_id, owner_id=owner_id, now=now)

    result = db.execute(
        update(Session)
        .where(
            Session.session_id == session_id,
            Session.user_id == owner_id,
            Session.state == "TRUSTED",
            Session.revoked_at.is_(None),
            Session.expires_at > now,
        )
        .values(state="SUSPICIOUS")
        .execution_options(synchronize_session=False)
    )
    if result.rowcount == 1:
        _invalidate_challenges(db, session_id=session_id, now=now)
        record_security_event(
            db,
            event_type="SESSION_STEP_UP_REQUIRED",
            severity="WARNING",
            reason_code="STEP_UP_REQUESTED",
            session_id=session_id,
            actor_user_id=owner_id,
        )

    return _load_session(db, session_id=session_id, owner_id=owner_id)


def begin_reauthentication_attempt(
    db: DatabaseSession, *, session_id: str, owner_id: str
) -> ReauthenticationStart:
    """Reserve issuance under the same session lock used by proof verification."""
    locked = db.execute(
        update(Session)
        .where(
            Session.session_id == session_id,
            Session.user_id == owner_id,
            Session.state.in_(("SUSPICIOUS", "REAUTH_REQUIRED")),
            Session.revoked_at.is_(None),
        )
        .values(state=Session.state)
        .execution_options(synchronize_session=False)
    )
    if locked.rowcount != 1:
        return ReauthenticationStart.INELIGIBLE

    now = datetime.now(timezone.utc)
    session = _load_session(db, session_id=session_id, owner_id=owner_id)
    if session is None or session.expires_at <= now:
        return ReauthenticationStart.INELIGIBLE

    attempts = select(func.count()).select_from(AuthChallenge).where(
        AuthChallenge.session_id == session_id,
        AuthChallenge.purpose == "reauthentication",
    )
    if session.last_reauth_at is not None:
        # Successful proof consumes its challenge at exactly last_reauth_at.
        attempts = attempts.where(
            or_(
                AuthChallenge.consumed_at.is_(None),
                AuthChallenge.consumed_at > session.last_reauth_at,
            )
        )
    if db.scalar(attempts) >= REAUTHENTICATION_ATTEMPT_LIMIT:
        return ReauthenticationStart.LIMIT_REACHED

    session.state = "REAUTH_REQUIRED"
    _invalidate_challenges(db, session_id=session_id, now=now)
    return ReauthenticationStart.ALLOWED
