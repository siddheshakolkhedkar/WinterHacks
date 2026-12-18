from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.api.dependencies import AppSettings, Db, ProtectedWrite
from app.models import PushSubscription
from app.schemas.push import (
    PushSubscribeRequest, PushSubscriptionResponse, PushUnsubscribeRequest,
    PushUnsubscribeResponse, VapidPublicKeyResponse,
)
from app.services.web_push import is_vapid_configured, validate_push_endpoint, validate_push_keys

router = APIRouter(prefix="/push", tags=["web push"])


@router.get("/public-key")
def get_vapid_public_key(settings: AppSettings) -> VapidPublicKeyResponse:
    if not is_vapid_configured(settings):
        return VapidPublicKeyResponse(configured=False, public_key=None)
    return VapidPublicKeyResponse(configured=True, public_key=settings.vapid_public_key)


@router.post("/subscribe", status_code=201)
def subscribe_push(
    body: PushSubscribeRequest,
    db: Db,
    actor: ProtectedWrite,
) -> PushSubscriptionResponse:
    endpoint = validate_push_endpoint(body.endpoint)
    p256dh, auth = validate_push_keys(body.keys.p256dh, body.keys.auth)

    existing = db.scalar(
        select(PushSubscription).where(PushSubscription.endpoint == endpoint).with_for_update()
    )
    if existing is not None:
        if existing.user_id != actor.user.id:
            if existing.is_active:
                raise HTTPException(409, "This push subscription endpoint is registered to another account.")
            # Safe reassignment only after the previous account deactivated/unsubscribed this device.
            existing.user_id = actor.user.id
        existing.p256dh = p256dh
        existing.auth = auth
        existing.is_active = True
        db.commit()
        db.refresh(existing)
        return PushSubscriptionResponse(
            id=existing.id,
            endpoint=existing.endpoint,
            is_active=existing.is_active,
            created_at=existing.created_at,
        )

    subscription = PushSubscription(
        user_id=actor.user.id,
        endpoint=endpoint,
        p256dh=p256dh,
        auth=auth,
        is_active=True,
    )
    db.add(subscription)
    db.commit()
    db.refresh(subscription)
    return PushSubscriptionResponse(
        id=subscription.id,
        endpoint=subscription.endpoint,
        is_active=subscription.is_active,
        created_at=subscription.created_at,
    )


@router.post("/unsubscribe")
def unsubscribe_push(
    body: PushUnsubscribeRequest,
    db: Db,
    actor: ProtectedWrite,
) -> PushUnsubscribeResponse:
    existing = db.scalar(
        select(PushSubscription)
        .where(
            PushSubscription.endpoint == body.endpoint.strip(),
            PushSubscription.user_id == actor.user.id,
        )
        .with_for_update()
    )
    if existing is None or not existing.is_active:
        return PushUnsubscribeResponse(deactivated=False, idempotent=True)

    existing.is_active = False
    db.commit()
    return PushUnsubscribeResponse(deactivated=True, idempotent=False)
