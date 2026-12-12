"""One opaque snapshot per authenticated owner, with atomic version checks."""
from datetime import datetime, timezone

from fastapi import APIRouter, Header, Request, Response
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from ..database.connection import SessionLocal
from ..models import Session, VaultSnapshot
from .devices import error_response
from .sessions import BearerCredentials, authorized_session, internal_error, unauthorized

router = APIRouter(prefix="/v1/sessions/{session_id}/vault", tags=["vault sync"])
LIMIT = 1024 * 1024


def conflict():
    return error_response(409, "VERSION_CONFLICT", "Reload and reconcile before saving.")


@router.get("")
def download(session_id: str, credentials: BearerCredentials):
    try:
        with SessionLocal.begin() as db:
            owner = authorized_session(db, session_id, credentials, required_state="TRUSTED")
            if owner is None:
                return unauthorized(db)
            row = db.get(VaultSnapshot, owner.user_id)
            headers = {"Cache-Control": "no-store"}
            if row is None:
                return Response(status_code=204, headers=headers)
            headers["X-Vault-Version"] = str(row.revision)
            return Response(row.ciphertext, media_type="application/octet-stream", headers=headers)
    except SQLAlchemyError:
        return internal_error()


def store(session_id, credentials, expected, blob):
    try:
        with SessionLocal.begin() as db:
            owner = authorized_session(db, session_id, credentials, required_state="TRUSTED")
            if owner is None:
                return unauthorized(db)
            # Serialize with revocation and risk transitions before committing a write.
            guard = db.execute(update(Session).where(
                Session.session_id == session_id, Session.state == "TRUSTED",
                Session.revoked_at.is_(None), Session.expires_at > datetime.now(timezone.utc),
            ).values(state="TRUSTED").execution_options(synchronize_session=False))
            if guard.rowcount != 1:
                return unauthorized(db)
            if expected == 0:
                db.add(VaultSnapshot(user_id=owner.user_id, revision=1, ciphertext=blob))
                db.flush()
            else:
                result = db.execute(update(VaultSnapshot).where(
                    VaultSnapshot.user_id == owner.user_id,
                    VaultSnapshot.revision == expected,
                ).values(revision=expected + 1, ciphertext=blob))
                if result.rowcount != 1:
                    return conflict()
            return {"revision": expected + 1}
    except IntegrityError:
        return conflict()
    except SQLAlchemyError:
        return internal_error()


@router.put("")
async def upload(session_id: str, request: Request, credentials: BearerCredentials,
                 x_vault_version: int = Header(ge=0, lt=2**53 - 1)):
    if request.headers.get("content-type") != "application/octet-stream":
        return error_response(415, "MEDIA_TYPE", "Expected binary snapshot.")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > LIMIT:
            return error_response(413, "TOO_LARGE", "Snapshot exceeds 1 MiB.")
        data.extend(chunk)
    if not data.startswith(b"AV01") or len(data) < 34:
        return error_response(422, "INVALID_FORMAT", "Invalid snapshot framing.")
    return await run_in_threadpool(store, session_id, credentials, x_vault_version, bytes(data))
