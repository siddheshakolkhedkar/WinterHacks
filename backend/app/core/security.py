from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import hashlib
import hmac
import secrets
from uuid import UUID

import jwt
from fastapi import HTTPException, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import AuthSession, User

ISSUER = "medicine-assistant"
AUDIENCE = "medicine-assistant-web"


@dataclass(frozen=True)
class Actor:
    user: User
    session_id: UUID
    csrf: str


def jwt_key(settings: Settings) -> bytes:
    key = settings.jwt_secret_key.get_secret_value().encode() if settings.jwt_secret_key else b""
    if len(key) < 32:
        raise HTTPException(503, "Authentication is not configured.")
    return key


def keyed_digest(settings: Settings, purpose: str, value: str) -> str:
    if settings.invitation_hash_key and purpose.startswith("invitation:"):
        key = settings.invitation_hash_key.get_secret_value().encode()
        if len(key) < 32:
            raise HTTPException(503, "Invitations are not configured.")
    else:
        key = jwt_key(settings)
    return hmac.new(key, (purpose + "\0" + value).encode(), hashlib.sha256).hexdigest()


def cookie_names(settings: Settings) -> tuple[str, str]:
    prefix = "__Host-" if settings.app_env == "production" else ""
    return (prefix + "medicine_session", prefix + "medicine_csrf")


def require_trusted_origin(request: Request, settings: Settings) -> None:
    origin = request.headers.get("origin")
    if origin is not None:
        if origin not in settings.cors_origins and origin != str(request.base_url).rstrip("/"):
            raise HTTPException(403, "Origin is not allowed.")
    elif request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "Origin is not allowed.")


def require_json(request: Request) -> None:
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise HTTPException(415, "Use application/json.")


def require_csrf(request: Request, settings: Settings, actor: Actor) -> None:
    require_trusted_origin(request, settings)
    _, csrf_cookie = cookie_names(settings)
    expected = actor.csrf.encode()
    value = request.headers.get("x-csrf-token", "").encode()
    cookie = request.cookies.get(csrf_cookie, "").encode()
    if not hmac.compare_digest(expected, value) or not hmac.compare_digest(expected, cookie):
        raise HTTPException(403, "CSRF validation failed.")


def read_actor(request: Request, db: Session, settings: Settings) -> Actor | None:
    session_cookie, _ = cookie_names(settings)
    token = request.cookies.get(session_cookie)
    if not token:
        return None
    try:
        claims = jwt.decode(
            token, jwt_key(settings), algorithms=["HS256"], issuer=ISSUER, audience=AUDIENCE,
            options={"require": ["exp", "iat", "jti", "sub", "csrf", "iss", "aud"]},
        )
        session_id, user_id = UUID(claims["jti"]), UUID(claims["sub"])
    except (jwt.InvalidTokenError, TypeError, ValueError, AttributeError):
        return None
    if not isinstance(claims["csrf"], str) or not claims["csrf"]:
        return None
    user = db.scalar(
        select(User).join(AuthSession, AuthSession.user_id == User.id)
        .where(AuthSession.id == session_id, User.id == user_id, AuthSession.expires_at > datetime.now(UTC))
    )
    return Actor(user, session_id, claims["csrf"]) if user else None


def revoke_session(db: Session, actor: Actor) -> None:
    db.execute(delete(AuthSession).where(AuthSession.id == actor.session_id, AuthSession.user_id == actor.user.id))


def issue_session(db: Session, response: Response, settings: Settings, user: User) -> None:
    now = datetime.now(UTC)
    lifetime = timedelta(minutes=settings.auth_session_minutes)
    expires = now + lifetime
    session = AuthSession(user_id=user.id, expires_at=expires)
    db.add(session)
    db.flush()
    csrf = secrets.token_urlsafe(32)
    token = jwt.encode(
        {"sub": str(user.id), "jti": str(session.id), "iss": ISSUER, "aud": AUDIENCE,
         "iat": now, "exp": expires, "csrf": csrf},
        jwt_key(settings), algorithm="HS256",
    )
    session_cookie, csrf_cookie = cookie_names(settings)
    for name, value, http_only in ((session_cookie, token, True), (csrf_cookie, csrf, False)):
        response.set_cookie(
            name, value, max_age=int(lifetime.total_seconds()), expires=expires,
            secure=settings.app_env == "production", httponly=http_only, samesite=settings.auth_cookie_samesite,
            path="/",
        )


def clear_session(response: Response, settings: Settings) -> None:
    session_cookie, csrf_cookie = cookie_names(settings)
    for name, http_only in ((session_cookie, True), (csrf_cookie, False)):
        response.delete_cookie(
            name, path="/", secure=settings.app_env == "production",
            httponly=http_only, samesite=settings.auth_cookie_samesite,
        )
