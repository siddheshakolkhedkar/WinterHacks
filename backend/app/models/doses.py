from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Numeric, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAt, Timestamps, UUIDPrimaryKey, pg_enum


class DoseStatus(StrEnum):
    PENDING = "pending"
    TAKEN = "taken"
    SKIPPED = "skipped"
    UNCONFIRMED = "unconfirmed"
    CANCELLED = "cancelled"


class CareMode(StrEnum):
    NORMAL = "normal"
    COLD_WAVE = "cold_wave"


class VerificationStatus(StrEnum):
    MATCH = "match"
    MISMATCH = "mismatch"
    UNCERTAIN = "uncertain"
    ERROR = "error"


class DoseRecord(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "dose_records"

    schedule_id: Mapped[UUID] = mapped_column(ForeignKey("medication_schedules.id", ondelete="RESTRICT"))
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    dose_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    dose_unit: Mapped[str] = mapped_column(String(60))
    medicine_identity_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB(none_as_null=True))
    status: Mapped[DoseStatus] = mapped_column(pg_enum(DoseStatus, "dose_status"), server_default="pending")
    taken_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)
    care_mode: Mapped[CareMode] = mapped_column(pg_enum(CareMode, "dose_care_mode"), server_default="normal")
    cold_wave_event_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("cold_wave_events.id", ondelete="RESTRICT"), index=True
    )
    repeat_reminder_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    escalation_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    escalated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("uq_dose_records_live_schedule_slot", "schedule_id", "scheduled_at", unique=True,
              postgresql_where=text("status <> 'cancelled'")),
        CheckConstraint("dose_quantity > 0", name="positive_dose_quantity"),
        CheckConstraint("jsonb_typeof(medicine_identity_snapshot) = 'object'", name="identity_snapshot_object"),
        Index("ix_dose_records_pending_scheduled", "scheduled_at", postgresql_where=text("status = 'pending'")),
        Index("ix_dose_records_pending_repeat", "repeat_reminder_due_at",
              postgresql_where=text("status = 'pending' AND repeat_reminder_due_at IS NOT NULL")),
        Index("ix_dose_records_open_escalation", "escalation_due_at",
              postgresql_where=text("status IN ('pending', 'unconfirmed') AND escalated_at IS NULL AND escalation_due_at IS NOT NULL")),
    )


class ScanRecord(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "scan_records"

    dose_record_id: Mapped[UUID | None] = mapped_column(ForeignKey("dose_records.id", ondelete="RESTRICT"), index=True)
    medicine_id: Mapped[UUID | None] = mapped_column(ForeignKey("medicines.id", ondelete="RESTRICT"), index=True)
    scanned_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    expected_identity: Mapped[dict[str, Any]] = mapped_column(JSONB(none_as_null=True))
    extracted_data: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    verification_status: Mapped[VerificationStatus] = mapped_column(pg_enum(VerificationStatus, "scan_verification_status"))
    verification_details: Mapped[dict[str, Any]] = mapped_column(JSONB(none_as_null=True), server_default=text("'{}'::jsonb"))
    model_name: Mapped[str | None] = mapped_column(String(200))
    latency_ms: Mapped[int | None]

    __table_args__ = (
        CheckConstraint("latency_ms >= 0", name="nonnegative_latency"),
        CheckConstraint("(dose_record_id IS NULL) <> (medicine_id IS NULL)", name="exactly_one_target"),
    )
