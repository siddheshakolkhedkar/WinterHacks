from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAt, UUIDPrimaryKey, pg_enum


class NotificationType(StrEnum):
    MEDICATION_REMINDER = "medication_reminder"
    REPEAT_REMINDER = "repeat_reminder"
    SNOOZE_REMINDER = "snooze_reminder"
    UNCONFIRMED_DOSE_ALERT = "unconfirmed_dose_alert"
    LOW_STOCK_ALERT = "low_stock_alert"
    MANUAL_REMINDER = "manual_reminder"
    COLD_WAVE_ACTIVATED = "cold_wave_activated"
    WINTER_LOW_STOCK_ALERT = "winter_low_stock_alert"
    KEEP_WARM_REMINDER = "keep_warm_reminder"


class NotificationStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Notification(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "notifications"

    recipient_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    dose_record_id: Mapped[UUID | None] = mapped_column(ForeignKey("dose_records.id", ondelete="RESTRICT"), index=True)
    medicine_id: Mapped[UUID | None] = mapped_column(ForeignKey("medicines.id", ondelete="RESTRICT"), index=True)
    type: Mapped[NotificationType] = mapped_column(pg_enum(NotificationType, "notification_type"))
    title: Mapped[str] = mapped_column(String(250))
    message: Mapped[str] = mapped_column(Text)
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[NotificationStatus] = mapped_column(
        pg_enum(NotificationStatus, "notification_status"), server_default="pending"
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retry_count: Mapped[int] = mapped_column(server_default="0")
    deduplication_key: Mapped[str] = mapped_column(String(255), unique=True)
    context: Mapped[dict[str, Any]] = mapped_column(JSONB(none_as_null=True), server_default=text("'{}'::jsonb"))

    __table_args__ = (
        CheckConstraint("retry_count >= 0", name="nonnegative_retries"),
        Index("ix_notifications_recipient_created", "recipient_id", "created_at"),
        Index("ix_notifications_pending_scheduled", "scheduled_at", postgresql_where=text("status = 'pending'")),
    )


class PushSubscription(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "push_subscriptions"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    endpoint: Mapped[str] = mapped_column(Text, unique=True)
    p256dh: Mapped[str] = mapped_column(Text)
    auth: Mapped[str] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
