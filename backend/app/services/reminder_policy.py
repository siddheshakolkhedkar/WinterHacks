from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import ColdWaveEvent
from app.models.doses import CareMode


@dataclass(frozen=True, slots=True)
class ReminderPolicy:
    """Timing, care-mode, and stock-warning policy applied when a dose becomes due."""

    name: str
    care_mode: CareMode
    repeat_delay: timedelta
    escalation_delay: timedelta
    stock_warning_days: int = 1
    cold_wave_event_id: UUID | None = None
    is_demo: bool = False

    @property
    def repeat_minutes(self) -> int:
        return int(self.repeat_delay.total_seconds() // 60)

    @property
    def escalation_minutes(self) -> int:
        return int(self.escalation_delay.total_seconds() // 60)


NORMAL_REMINDER_POLICY = ReminderPolicy(
    name="normal",
    care_mode=CareMode.NORMAL,
    repeat_delay=timedelta(minutes=10),
    escalation_delay=timedelta(minutes=30),
    stock_warning_days=1,
)

COLD_WAVE_REMINDER_POLICY = ReminderPolicy(
    name="cold_wave",
    care_mode=CareMode.COLD_WAVE,
    repeat_delay=timedelta(minutes=5),
    escalation_delay=timedelta(minutes=15),
    stock_warning_days=3,
)

DEMO_REMINDER_POLICY = ReminderPolicy(
    name="demo",
    care_mode=CareMode.NORMAL,
    repeat_delay=timedelta(minutes=1),
    escalation_delay=timedelta(minutes=2),
    stock_warning_days=1,
    is_demo=True,
)


def policy_for_care_mode(care_mode: CareMode, *, demo_mode: bool = False) -> ReminderPolicy:
    """Return the timing policy corresponding to a persisted CareMode."""
    if care_mode == CareMode.COLD_WAVE:
        return COLD_WAVE_REMINDER_POLICY
    if demo_mode:
        return DEMO_REMINDER_POLICY
    return NORMAL_REMINDER_POLICY


def resolve_reminder_policy(
    db: Session,
    patient_id: UUID,
    at_utc: datetime,
    *,
    demo_mode: bool = False,
) -> ReminderPolicy:
    """Resolve the reminder policy in effect for a patient at at_utc."""
    active_cold_wave_id = db.scalar(
        select(ColdWaveEvent.id)
        .where(
            ColdWaveEvent.patient_id == patient_id,
            ColdWaveEvent.started_at <= at_utc,
            or_(ColdWaveEvent.ended_at.is_(None), ColdWaveEvent.ended_at > at_utc),
            or_(ColdWaveEvent.expires_at.is_(None), ColdWaveEvent.expires_at > at_utc),
        )
        .order_by(ColdWaveEvent.started_at.desc(), ColdWaveEvent.id.desc())
        .limit(1)
    )
    if active_cold_wave_id is not None:
        return ReminderPolicy(
            name=COLD_WAVE_REMINDER_POLICY.name,
            care_mode=CareMode.COLD_WAVE,
            repeat_delay=COLD_WAVE_REMINDER_POLICY.repeat_delay,
            escalation_delay=COLD_WAVE_REMINDER_POLICY.escalation_delay,
            stock_warning_days=COLD_WAVE_REMINDER_POLICY.stock_warning_days,
            cold_wave_event_id=active_cold_wave_id,
        )

    if demo_mode:
        return DEMO_REMINDER_POLICY

    return NORMAL_REMINDER_POLICY
