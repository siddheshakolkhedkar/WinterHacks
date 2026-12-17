from datetime import UTC, datetime
import secrets

from fastapi import HTTPException, Request
from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.security import keyed_digest
from app.models import AuthRateLimit, AuthSession


def enforce_limits(
    db: Session, settings: Settings, request: Request, scope: str,
    *, client_limit: int, window_seconds: int, global_limit: int | None = None,
) -> None:
    # Use the ASGI peer supplied by the server, never a raw forwarded header.
    peer = request.client.host if request.client else "unknown"
    now = datetime.now(UTC)
    timestamp = int(now.timestamp())
    end = (timestamp // window_seconds + 1) * window_seconds
    window_end = datetime.fromtimestamp(end, UTC)
    if secrets.randbelow(128) == 0:
        db.execute(delete(AuthRateLimit).where(AuthRateLimit.window_end <= now))
        db.execute(delete(AuthSession).where(AuthSession.expires_at <= now))
    limits = [(f"{scope}:peer:{peer}", client_limit)]
    if global_limit is not None:
        limits.append((f"{scope}:global", global_limit))
    blocked = False
    for value, maximum in limits:
        statement = insert(AuthRateLimit).values(
            key=keyed_digest(settings, "rate-limit", value), window_end=window_end, attempts=1,
        )
        attempt = db.scalar(statement.on_conflict_do_update(
            index_elements=[AuthRateLimit.key, AuthRateLimit.window_end],
            set_={"attempts": AuthRateLimit.attempts + 1},
            where=AuthRateLimit.attempts < maximum,
        ).returning(AuthRateLimit.attempts))
        if attempt is None:
            blocked = True
            break
    db.commit()
    if blocked:
        raise HTTPException(429, "Too many requests. Try again later.", headers={"Retry-After": str(end - timestamp)})
