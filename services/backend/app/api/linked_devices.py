"""Account-scoped approval, inventory and revocation for additional devices."""

from base64 import urlsafe_b64decode
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from ..audit_service import record_security_event
from ..database.connection import SessionLocal
from ..models import AuthChallenge, Device, Session
from ..session_service import NONTERMINAL_STATES, revoke_session_for_user
from .devices import error_response, valid_public_key
from .sessions import BearerCredentials, authorized_session, internal_error, unauthorized

router = APIRouter(prefix="/v1/sessions/{session_id}/devices", tags=["devices"])


class PhoneKey(BaseModel):
    model_config = ConfigDict(extra="forbid")
    public_key: str = Field(min_length=43, max_length=43)


def phone_id(key):
    raw = urlsafe_b64decode(key + "=")
    return str(UUID(bytes=sha256(raw).digest()[:16]))


def trusted_owner(db, session_id, credentials):
    owner = authorized_session(db, session_id, credentials, required_state="TRUSTED")
    if owner is None:
        return None
    # Only a primary enrollment may grant or remove sign-in factors.
    source_id = db.scalar(login_devices(session_id))
    source = db.get(Device, source_id) if source_id else None
    if (source is None or source.user_id != owner.user_id or source.revoked_at is not None
            or not valid_public_key(source.public_key)
            or source.device_id == phone_id(source.public_key)):
        return None
    # Serialize mutations with session restrictions and logout on SQLite too.
    accepted = db.execute(
        update(Session).where(
            Session.session_id == session_id,
            Session.state == "TRUSTED",
            Session.revoked_at.is_(None),
            Session.expires_at > datetime.now(timezone.utc),
        ).values(state="TRUSTED").execution_options(synchronize_session=False)
    )
    return owner if accepted.rowcount == 1 else None


def login_devices(session_id):
    return select(AuthChallenge.device_id).where(
        AuthChallenge.session_id == session_id,
        AuthChallenge.purpose == "login",
        AuthChallenge.consumed_at.is_not(None),
    )


@router.get("")
def inventory(session_id: str, credentials: BearerCredentials):
    try:
        with SessionLocal.begin() as db:
            owner = authorized_session(db, session_id, credentials, required_state="TRUSTED")
            if owner is None:
                return unauthorized(db)
            current = db.scalar(login_devices(session_id))
            devices = db.scalars(select(Device).where(
                Device.user_id == owner.user_id
            ).order_by(Device.device_id))
            return JSONResponse({
                "user_id": owner.user_id,
                "devices": [
                    {"device_id": d.device_id, "current": d.device_id == current,
                     "revoked": d.revoked_at is not None}
                    for d in devices
                ],
            }, headers={"Cache-Control": "no-store"})
    except SQLAlchemyError:
        return internal_error()


@router.post("", status_code=201)
def approve_phone(session_id: str, request: PhoneKey, credentials: BearerCredentials):
    try:
        with SessionLocal.begin() as db:
            owner = trusted_owner(db, session_id, credentials)
            if owner is None:
                return unauthorized(db)
            if not valid_public_key(request.public_key):
                return error_response(422, "INVALID_KEY", "Invalid Ed25519 public key.")
            # A random key has one stable device ID. Replaying it cannot create
            # another record or restore an already revoked registration.
            device_id = phone_id(request.public_key)
            db.add(Device(device_id=device_id, user_id=owner.user_id,
                          public_key=request.public_key, pairing_status="PENDING"))
            db.flush()
            record_security_event(
                db, event_type="DEVICE_LINKED", severity="INFO",
                reason_code="OWNER_APPROVED_KEY", session_id=session_id,
                actor_user_id=owner.user_id, device_id=device_id,
            )
            return {"user_id": owner.user_id, "device_id": device_id}
    except IntegrityError:
        return error_response(409, "DEVICE_CONFLICT", "Device unavailable.")
    except SQLAlchemyError:
        return internal_error()


@router.post("/{device_id}/revoke")
def revoke_device(session_id: str, device_id: UUID, credentials: BearerCredentials):
    target = str(device_id)
    try:
        with SessionLocal.begin() as db:
            owner = trusted_owner(db, session_id, credentials)
            if owner is None:
                return unauthorized(db)
            if db.scalar(login_devices(session_id)) == target:
                return error_response(409, "CURRENT_DEVICE", "Use a different trusted device.")
            changed = db.execute(update(Device).where(
                Device.user_id == owner.user_id,
                Device.device_id == target,
                Device.revoked_at.is_(None),
            ).values(revoked_at=datetime.now(timezone.utc), pairing_status="REVOKED"))
            if changed.rowcount != 1:
                return error_response(404, "NOT_FOUND", "Active device not found.")
            affected = db.scalars(select(Session.session_id).where(
                Session.user_id == owner.user_id,
                Session.state.in_(NONTERMINAL_STATES),
                Session.session_id.in_(select(AuthChallenge.session_id).where(
                    AuthChallenge.device_id == target, AuthChallenge.purpose == "login",
                )),
            )).all()
            for sid in affected:
                revoke_session_for_user(db, session_id=sid, owner_id=owner.user_id)
            record_security_event(
                db, event_type="DEVICE_REVOKED", severity="INFO",
                reason_code="OWNER_REVOKED_DEVICE", session_id=session_id,
                actor_user_id=owner.user_id, device_id=target,
            )
            return {"device_id": target, "revoked": True}
    except SQLAlchemyError:
        return internal_error()


def phone_assets():
    directory = Path(__file__).resolve().parents[4] / "apps/mobile/link"

    class PhoneAssets(StaticFiles):
        async def get_response(self, path, scope):
            response = await super().get_response(path, scope)
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; script-src 'self'; connect-src 'self'; "
                "style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
            )
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
            return response

    return PhoneAssets(directory=directory, html=True)
