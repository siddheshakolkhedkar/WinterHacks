from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, select

from app.api.dependencies import Authenticated, Db, ProtectedWrite
from app.models import Notification
from app.models.notifications import NotificationStatus
from app.schemas.notifications import NotificationItem, NotificationListResponse, NotificationReadResponse

router = APIRouter(prefix="/notifications", tags=["notifications"])


def _to_item(notification: Notification) -> NotificationItem:
    return NotificationItem(
        id=notification.id,
        type=notification.type,
        title=notification.title,
        message=notification.message,
        scheduled_at=notification.scheduled_at,
        created_at=notification.created_at,
        status=notification.status,
        read_at=notification.read_at,
        dose_record_id=notification.dose_record_id,
        medicine_id=notification.medicine_id,
        context=notification.context,
    )


@router.get("")
def list_notifications(
    db: Db,
    actor: Authenticated,
    unread_only: bool = False,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> NotificationListResponse:
    base_filters = [
        Notification.recipient_id == actor.user.id,
        Notification.status != NotificationStatus.CANCELLED,
    ]
    unread_count = (
        db.scalar(
            select(func.count(Notification.id)).where(*base_filters, Notification.read_at.is_(None))
        )
        or 0
    )

    query_filters = list(base_filters)
    if unread_only:
        query_filters.append(Notification.read_at.is_(None))

    total = db.scalar(select(func.count(Notification.id)).where(*query_filters)) or 0
    rows = db.scalars(
        select(Notification)
        .where(*query_filters)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    return NotificationListResponse(
        unread_count=unread_count,
        total=total,
        limit=limit,
        offset=offset,
        notifications=[_to_item(row) for row in rows],
    )


@router.patch("/{notification_id}/read")
def mark_notification_read(
    notification_id: UUID,
    db: Db,
    actor: ProtectedWrite,
) -> NotificationReadResponse:
    notification = db.scalar(
        select(Notification)
        .where(Notification.id == notification_id, Notification.recipient_id == actor.user.id)
        .with_for_update()
    )
    if notification is None:
        raise HTTPException(404, "Notification not found.")

    if notification.read_at is not None:
        return NotificationReadResponse(notification=_to_item(notification), idempotent=True)

    notification.read_at = datetime.now(UTC)
    db.commit()
    db.refresh(notification)
    return NotificationReadResponse(notification=_to_item(notification), idempotent=False)
