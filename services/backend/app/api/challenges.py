from dataclasses import asdict
from uuid import uuid4

from fastapi import APIRouter, status
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from packages.device_protocol.protocol.challenge import AuthenticationChallenge

from ..database.connection import SessionLocal
from ..models import AuthChallenge, Device
from ..session_service import (
    ReauthenticationStart,
    begin_reauthentication_attempt,
    create_pending_session,
)
from ..schemas.auth import (
    AuthChallengeCreateRequest,
    AuthChallengeCreateResponse,
    AuthChallengeResponse,
)

from sqlalchemy import select

from .sessions import BearerCredentials, authorized_session, unauthorized


router = APIRouter(prefix="/v1/auth", tags=["authentication"])



def error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message}},
    )


@router.post(
    "/challenges",
    response_model=AuthChallengeCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_challenge(request: AuthChallengeCreateRequest, credentials: BearerCredentials):
    try:
        with SessionLocal.begin() as db:
            session = None
            if request.session_id is not None:
                session = authorized_session(db, request.session_id, credentials)
                if session is None or session.user_id != request.user_id:
                    return unauthorized(db)

            device = db.get(Device, request.device_id)
            if (
                device is None
                or device.user_id != request.user_id
                or device.revoked_at is not None
                or device.pairing_status != "PENDING"
            ):
                return error_response(
                    403, "FORBIDDEN", "A challenge cannot be issued for this device."
                )

            if session is None:
                session = create_pending_session(db, user_id=request.user_id)
            else:
                # Bind recovery to the device used to sign in to this session.
                login_challenge = db.scalar(
                    select(AuthChallenge.challenge_id).where(
                        AuthChallenge.session_id == session.session_id,
                        AuthChallenge.user_id == session.user_id,
                        AuthChallenge.device_id == device.device_id,
                        AuthChallenge.purpose == "login",
                        AuthChallenge.consumed_at.is_not(None),
                    )
                )
                if login_challenge is None:
                    return error_response(
                        403, "FORBIDDEN", "Device does not match this session."
                    )

                decision = begin_reauthentication_attempt(
                    db, session_id=session.session_id, owner_id=session.user_id
                )
                if decision is ReauthenticationStart.LIMIT_REACHED:
                    return error_response(
                        429,
                        "REAUTH_ATTEMPT_LIMIT_REACHED",
                        "Reauthentication attempts exhausted. Start a fresh sign-in.",
                    )
                if decision is ReauthenticationStart.INELIGIBLE:
                    return error_response(
                        409,
                        "SESSION_STATE_CONFLICT",
                        "Session is not eligible for reauthentication.",
                    )

            challenge = AuthChallengeResponse.model_validate(
                asdict(
                    AuthenticationChallenge.create(
                        request_id=str(uuid4()),
                        user_id=request.user_id,
                        device_id=request.device_id,
                        purpose=request.purpose,
                    )
                )
            )
            if request.purpose == "reauthentication":
                challenge.expires_at = min(challenge.expires_at, session.expires_at)

            db.add(
                AuthChallenge(
                    challenge_id=challenge.challenge_id,
                    protocol_version=challenge.version,
                    request_id=challenge.request_id,
                    user_id=challenge.user_id,
                    device_id=challenge.device_id,
                    session_id=session.session_id,
                    purpose=challenge.purpose,
                    nonce=challenge.nonce,
                    expires_at=challenge.expires_at,
                )
            )
            result = AuthChallengeCreateResponse(
                session_id=session.session_id,
                challenge=challenge,
            )
    except SQLAlchemyError:
        return error_response(
            500, "INTERNAL_ERROR", "Unable to create authentication challenge."
        )

    return result