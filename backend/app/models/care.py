from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Numeric, String, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPrimaryKey, pg_enum


class ColdWaveSource(StrEnum):
    WEATHER = "weather"
    MANUAL = "manual"
    SIMULATION = "simulation"


class ColdWaveEvent(UUIDPrimaryKey, Base):
    __tablename__ = "cold_wave_events"

    patient_id: Mapped[UUID] = mapped_column(ForeignKey("patient_profiles.id", ondelete="RESTRICT"))
    source: Mapped[ColdWaveSource] = mapped_column(pg_enum(ColdWaveSource, "cold_wave_source"))
    activated_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    temperature_c: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    apparent_temperature_c: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    location_label: Mapped[str | None] = mapped_column(String(250))
    weather_observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))

    __table_args__ = (
        CheckConstraint("expires_at IS NULL OR expires_at > started_at", name="expiry_after_start"),
        CheckConstraint("ended_at IS NULL OR ended_at >= started_at", name="end_at_or_after_start"),
        CheckConstraint("ended_at IS NULL OR NOT is_active", name="ended_event_inactive"),
        Index("ix_cold_wave_events_patient_started", "patient_id", "started_at"),
        Index("uq_cold_wave_events_active_patient", "patient_id", unique=True, postgresql_where=text("is_active")),
    )
