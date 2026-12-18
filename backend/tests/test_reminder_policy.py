from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.models import ColdWaveEvent, PatientProfile, User
from app.models.accounts import PatientStatus, UserRole
from app.models.care import ColdWaveSource
from app.models.doses import CareMode
from app.services.reminder_policy import (
    COLD_WAVE_REMINDER_POLICY,
    DEMO_REMINDER_POLICY,
    NORMAL_REMINDER_POLICY,
    policy_for_care_mode,
    resolve_reminder_policy,
)


def test_default_policy_timings_and_demo_disabled_by_default() -> None:
    assert NORMAL_REMINDER_POLICY.care_mode == CareMode.NORMAL
    assert NORMAL_REMINDER_POLICY.repeat_delay == timedelta(minutes=10)
    assert NORMAL_REMINDER_POLICY.escalation_delay == timedelta(minutes=30)
    assert NORMAL_REMINDER_POLICY.is_demo is False

    assert COLD_WAVE_REMINDER_POLICY.care_mode == CareMode.COLD_WAVE
    assert COLD_WAVE_REMINDER_POLICY.repeat_delay == timedelta(minutes=5)
    assert COLD_WAVE_REMINDER_POLICY.escalation_delay == timedelta(minutes=15)

    assert DEMO_REMINDER_POLICY.is_demo is True
    assert DEMO_REMINDER_POLICY.escalation_delay == timedelta(minutes=2)
    assert DEMO_REMINDER_POLICY.repeat_delay < DEMO_REMINDER_POLICY.escalation_delay

    assert policy_for_care_mode(CareMode.NORMAL) == NORMAL_REMINDER_POLICY
    assert policy_for_care_mode(CareMode.COLD_WAVE) == COLD_WAVE_REMINDER_POLICY
    assert policy_for_care_mode(CareMode.NORMAL, demo_mode=True) == DEMO_REMINDER_POLICY


def test_resolve_reminder_policy_respects_active_cold_wave_and_expiry(postgres_sessions) -> None:
    now = datetime(2026, 12, 17, 6, 0, tzinfo=UTC)
    with postgres_sessions() as db:
        caregiver = User(full_name="CG", email=f"cg-{uuid4().hex}@example.test", role=UserRole.CAREGIVER)
        db.add(caregiver)
        db.flush()
        patient = PatientProfile(created_by=caregiver.id, full_name="Patient", status=PatientStatus.ACTIVE)
        db.add(patient)
        db.flush()

        # Default resolves to normal (demo disabled)
        assert resolve_reminder_policy(db, patient.id, now) == NORMAL_REMINDER_POLICY
        assert resolve_reminder_policy(db, patient.id, now, demo_mode=True) == DEMO_REMINDER_POLICY

        # Active Cold Wave event overrides normal/demo
        event = ColdWaveEvent(
            patient_id=patient.id,
            source=ColdWaveSource.MANUAL,
            activated_by=caregiver.id,
            started_at=now - timedelta(hours=1),
            expires_at=now + timedelta(hours=5),
            is_active=True,
        )
        db.add(event)
        db.flush()

        resolved = resolve_reminder_policy(db, patient.id, now)
        assert resolved.care_mode == CareMode.COLD_WAVE
        assert resolved.cold_wave_event_id == event.id
        assert resolved.repeat_delay == timedelta(minutes=5)
        assert resolved.escalation_delay == timedelta(minutes=15)

        # Expired Cold Wave event falls back to normal
        assert resolve_reminder_policy(db, patient.id, now + timedelta(hours=6)) == NORMAL_REMINDER_POLICY
