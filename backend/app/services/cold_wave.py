from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ColdWaveEvent, PatientProfile
from app.models.care import ColdWaveSource
from app.schemas.cold_wave import ColdWaveStatusResponse
from app.services.reminder_policy import (
    COLD_WAVE_REMINDER_POLICY, DEMO_REMINDER_POLICY, NORMAL_REMINDER_POLICY,
)


def _active_event(db: Session, patient_id: UUID, now_utc: datetime) -> ColdWaveEvent | None:
    event = db.scalar(
        select(ColdWaveEvent).where(
            ColdWaveEvent.patient_id == patient_id,
            ColdWaveEvent.is_active.is_(True),
        )
    )
    if event is not None and event.expires_at is not None and event.expires_at <= now_utc:
        return None
    return event


def _build_status(
    patient_id: UUID,
    event: ColdWaveEvent | None,
    *,
    demo_mode: bool = False,
) -> ColdWaveStatusResponse:
    if event is not None:
        policy = COLD_WAVE_REMINDER_POLICY
        return ColdWaveStatusResponse(
            patient_id=patient_id,
            active=True,
            source=event.source,
            activated_at=event.started_at,
            expires_at=event.expires_at,
            repeat_minutes=policy.repeat_minutes,
            escalation_minutes=policy.escalation_minutes,
            stock_warning_days=policy.stock_warning_days,
            demo_mode=demo_mode,
        )

    policy = DEMO_REMINDER_POLICY if demo_mode else NORMAL_REMINDER_POLICY
    return ColdWaveStatusResponse(
        patient_id=patient_id,
        active=False,
        source=None,
        activated_at=None,
        expires_at=None,
        repeat_minutes=policy.repeat_minutes,
        escalation_minutes=policy.escalation_minutes,
        stock_warning_days=policy.stock_warning_days,
        demo_mode=demo_mode,
    )


def get_cold_wave_status(
    db: Session,
    patient_id: UUID,
    *,
    now_utc: datetime | None = None,
    demo_mode: bool = False,
) -> ColdWaveStatusResponse:
    current_utc = (now_utc if now_utc is not None else datetime.now(UTC)).astimezone(UTC)
    event = _active_event(db, patient_id, current_utc)
    return _build_status(patient_id, event, demo_mode=demo_mode)


def activate_cold_wave(
    db: Session,
    patient_id: UUID,
    *,
    source: ColdWaveSource,
    activated_by: UUID | None = None,
    now_utc: datetime | None = None,
    expires_at: datetime | None = None,
    temperature_c: Decimal | None = None,
    apparent_temperature_c: Decimal | None = None,
    location_label: str | None = None,
    weather_observed_at: datetime | None = None,
    demo_mode: bool = False,
) -> ColdWaveStatusResponse:
    current_utc = (now_utc if now_utc is not None else datetime.now(UTC)).astimezone(UTC)

    # Lock patient row to serialize concurrent activation/deactivation requests.
    db.scalar(select(PatientProfile.id).where(PatientProfile.id == patient_id).with_for_update())

    existing = db.scalar(
        select(ColdWaveEvent).where(
            ColdWaveEvent.patient_id == patient_id,
            ColdWaveEvent.is_active.is_(True),
        )
    )
    if existing is not None:
        if existing.expires_at is None or existing.expires_at > current_utc:
            return _build_status(patient_id, existing, demo_mode=demo_mode)
        existing.is_active = False
        existing.ended_at = current_utc
        db.flush()

    event = ColdWaveEvent(
        patient_id=patient_id,
        source=source,
        activated_by=activated_by,
        temperature_c=temperature_c,
        apparent_temperature_c=apparent_temperature_c,
        location_label=location_label,
        weather_observed_at=weather_observed_at,
        started_at=current_utc,
        expires_at=expires_at,
        is_active=True,
    )
    db.add(event)
    db.flush()
    return _build_status(patient_id, event, demo_mode=demo_mode)


def activate_simulated_cold_wave(
    db: Session,
    patient_id: UUID,
    *,
    activated_by: UUID | None = None,
    now_utc: datetime | None = None,
    demo_mode: bool = False,
) -> ColdWaveStatusResponse:
    return activate_cold_wave(
        db,
        patient_id,
        source=ColdWaveSource.SIMULATION,
        activated_by=activated_by,
        now_utc=now_utc,
        demo_mode=demo_mode,
    )


def deactivate_simulated_cold_wave(
    db: Session,
    patient_id: UUID,
    *,
    now_utc: datetime | None = None,
    demo_mode: bool = False,
) -> ColdWaveStatusResponse:
    current_utc = (now_utc if now_utc is not None else datetime.now(UTC)).astimezone(UTC)

    db.scalar(select(PatientProfile.id).where(PatientProfile.id == patient_id).with_for_update())

    existing = db.scalar(
        select(ColdWaveEvent).where(
            ColdWaveEvent.patient_id == patient_id,
            ColdWaveEvent.is_active.is_(True),
        )
    )
    if existing is None:
        return _build_status(patient_id, None, demo_mode=demo_mode)

    if existing.source == ColdWaveSource.WEATHER:
        raise HTTPException(409, "Weather-triggered Cold Wave events cannot be deactivated via simulation.")

    existing.is_active = False
    existing.ended_at = current_utc if current_utc >= existing.started_at else existing.started_at
    db.flush()
    return _build_status(patient_id, None, demo_mode=demo_mode)
