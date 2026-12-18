from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from app.models.notifications import NotificationStatus, NotificationType


class NotificationItem(BaseModel):
    id: UUID
    type: NotificationType
    title: str
    message: str
    scheduled_at: datetime
    created_at: datetime
    status: NotificationStatus
    read_at: datetime | None = None
    dose_record_id: UUID | None = None
    medicine_id: UUID | None = None
    context: dict[str, Any]


class NotificationListResponse(BaseModel):
    unread_count: int
    total: int
    limit: int
    offset: int
    notifications: list[NotificationItem]


class NotificationReadResponse(BaseModel):
    notification: NotificationItem
    idempotent: bool = False
