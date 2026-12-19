from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select

from app.models import (
    CaregiverLink, ColdWaveEvent, DoseRecord, MedicationSchedule, Medicine, Notification, PatientProfile, User,
)
from app.models.accounts import LinkStatus, PatientStatus, UserRole
from app.models.care import ColdWaveSource
from app.models.doses import CareMode, DoseStatus
from app.models.notifications import NotificationStatus, NotificationType
from app.services.dose_generator import generate_doses_for_date
from app.services.dose_tracking import confirm_dose, snooze_dose
from app.services.reminder_scheduler import ReminderCycleSummary, run_reminder_cycle


def _setup_patient_with_dose(
    db,
    *,
    with_user: bool = True,
    with_caregiver: bool = True,
    scheduled_time: time = time(8, 0),
    dose_date: date = date(2026, 12, 17),
    stock_quantity: Decimal | None = Decimal("10.0000"),
) -> tuple[User | None, User | None, PatientProfile, Medicine, DoseRecord]:
    caregiver = None
    if with_caregiver:
        caregiver = User(full_name="Caregiver", email=f"cg-{uuid4().hex}@example.test", role=UserRole.CAREGIVER)
        db.add(caregiver)
        db.flush()

    patient_user = None
    if with_user:
        patient_user = User(full_name="Patient", email=f"pat-{uuid4().hex}@example.test", role=UserRole.PATIENT)
        db.add(patient_user)
        db.flush()

    creator_id = caregiver.id if caregiver is not None else patient_user.id
    patient = PatientProfile(
        user_id=patient_user.id if patient_user else None,
        created_by=creator_id,
        full_name="Patient Profile",
        status=PatientStatus.ACTIVE,
    )
    db.add(patient)
    db.flush()

    if caregiver is not None:
        db.add(
            CaregiverLink(
                patient_id=patient.id,
                caregiver_id=caregiver.id,
                status=LinkStatus.ACTIVE,
                accepted_at=datetime(2026, 12, 1, 0, 0, tzinfo=UTC),
            )
        )

    med = Medicine(
        patient_id=patient.id,
        brand_name="Dolo 650",
        generic_label="Paracetamol",
        stock_quantity=stock_quantity,
        stock_unit="tablet",
        is_active=True,
    )
    db.add(med)
    db.flush()

    sched = MedicationSchedule(
        medicine_id=med.id,
        scheduled_time=scheduled_time,
        dose_quantity=Decimal("1.0000"),
        dose_unit="tablet",
        start_date=date(2026, 12, 1),
        is_active=True,
    )
    db.add(sched)
    db.flush()

    generate_doses_for_date(db, dose_date, patient_id=patient.id)
    dose = db.scalar(select(DoseRecord).where(DoseRecord.schedule_id == sched.id))
    db.commit()
    return patient_user, caregiver, patient, med, dose


def test_reminder_summary_shape() -> None:
    summary = ReminderCycleSummary()
    assert set(summary.as_dict()) == {
        "doses_processed",
        "initial_reminders_created",
        "repeat_reminders_created",
        "snooze_reminders_created",
        "doses_marked_unconfirmed",
        "caregiver_alerts_created",
        "low_stock_alerts_created",
        "duplicates_prevented",
        "obsolete_notifications_cancelled",
        "errors",
    }


def test_normal_lifecycle_initial_repeat_escalation_and_no_duplicates(postgres_sessions) -> None:
    # 08:00 IST on 2026-12-17 == 02:30 UTC on 2026-12-17
    t0 = datetime(2026, 12, 17, 2, 30, tzinfo=UTC)

    with postgres_sessions() as db:
        patient_user, caregiver, _, med, dose = _setup_patient_with_dose(db, scheduled_time=time(8, 0))
        dose_id, med_id = dose.id, med.id

        # 1. Before scheduled time -> 0 reminders
        s_before = run_reminder_cycle(db, t0 - timedelta(minutes=1), generate_today_doses=False)
        db.commit()
        assert s_before.initial_reminders_created == 0

        # 2. At scheduled time -> 1 initial reminder, privacy-preserving text
        s_at = run_reminder_cycle(db, t0, generate_today_doses=False)
        db.commit()
        assert s_at.initial_reminders_created == 1
        assert s_at.repeat_reminders_created == 0

        # 3. Duplicate cycle at t0 -> 0 new notifications
        s_dup = run_reminder_cycle(db, t0, generate_today_doses=False)
        db.commit()
        assert s_dup.initial_reminders_created == 0
        assert s_dup.duplicates_prevented >= 1

        # 5. Premature repeat at +9m -> 0 repeat reminders
        s_premature = run_reminder_cycle(db, t0 + timedelta(minutes=9), generate_today_doses=False)
        db.commit()
        assert s_premature.repeat_reminders_created == 0

        # 4. Normal repeat at +10m -> 1 repeat reminder
        s_repeat = run_reminder_cycle(db, t0 + timedelta(minutes=10), generate_today_doses=False)
        db.commit()
        assert s_repeat.repeat_reminders_created == 1

        # 6. No duplicate repeat at +15m
        s_repeat_dup = run_reminder_cycle(db, t0 + timedelta(minutes=15), generate_today_doses=False)
        db.commit()
        assert s_repeat_dup.repeat_reminders_created == 0

        # 13, 14, 15. Escalation at +30m -> unconfirmed + 1 caregiver alert
        s_esc = run_reminder_cycle(db, t0 + timedelta(minutes=30), generate_today_doses=False)
        db.commit()
        assert s_esc.doses_marked_unconfirmed == 1
        assert s_esc.caregiver_alerts_created == 1

        # 25. No duplicate caregiver escalation at +35m
        s_esc_dup = run_reminder_cycle(db, t0 + timedelta(minutes=35), generate_today_doses=False)
        db.commit()
        assert s_esc_dup.caregiver_alerts_created == 0

        # 24. No stock deduction during reminder processing
        assert db.get(Medicine, med_id).stock_quantity == Decimal("10.0000")

        notifs = db.scalars(select(Notification).where(Notification.dose_record_id == dose_id)).all()
        by_type = {n.type: n for n in notifs}
        assert len(notifs) == 3
        assert by_type[NotificationType.MEDICATION_REMINDER].recipient_id == patient_user.id
        assert "Dolo" not in by_type[NotificationType.MEDICATION_REMINDER].message
        assert by_type[NotificationType.UNCONFIRMED_DOSE_ALERT].recipient_id == caregiver.id
        assert (
            by_type[NotificationType.UNCONFIRMED_DOSE_ALERT].message
            == "Today's medication has not been confirmed yet. Please check in."
        )
        assert db.get(DoseRecord, dose_id).status == DoseStatus.UNCONFIRMED


def test_snooze_suppression_expiry_and_repeated_snoozes(postgres_sessions) -> None:
    t0 = datetime(2026, 12, 17, 2, 30, tzinfo=UTC)
    with postgres_sessions() as db:
        patient_user, _, _, _, dose = _setup_patient_with_dose(db, scheduled_time=time(8, 0))
        dose_id = dose.id

        run_reminder_cycle(db, t0, generate_today_doses=False)
        db.commit()

        # Snooze at +2m for 10m -> due at +12m
        snooze_dose(db, patient_user, dose_id, duration_minutes=10, now_utc=t0 + timedelta(minutes=2))
        db.commit()

        # Active snooze suppresses +10m repeat
        s_10 = run_reminder_cycle(db, t0 + timedelta(minutes=10), generate_today_doses=False)
        db.commit()
        assert s_10.repeat_reminders_created == 0
        assert s_10.snooze_reminders_created == 0

        # At +12m snooze expires -> 1 snooze reminder
        s_12 = run_reminder_cycle(db, t0 + timedelta(minutes=12), generate_today_doses=False)
        db.commit()
        assert s_12.snooze_reminders_created == 1

        # Second valid snooze at +13m for 5m -> due at +18m
        snooze_dose(db, patient_user, dose_id, duration_minutes=5, now_utc=t0 + timedelta(minutes=13))
        db.commit()
        s_18 = run_reminder_cycle(db, t0 + timedelta(minutes=18), generate_today_doses=False)
        db.commit()
        assert s_18.snooze_reminders_created == 1


def test_stop_conditions_taken_skipped_cancelled_and_late_confirmation(postgres_sessions) -> None:
    t0 = datetime(2026, 12, 17, 2, 30, tzinfo=UTC)
    with postgres_sessions() as db:
        patient_user, _, _, med, d_taken = _setup_patient_with_dose(db, scheduled_time=time(8, 0))
        d_taken.status = DoseStatus.TAKEN
        _, _, _, _, d_skipped = _setup_patient_with_dose(db, scheduled_time=time(8, 0))
        d_skipped.status = DoseStatus.SKIPPED
        _, _, _, _, d_cancelled = _setup_patient_with_dose(db, scheduled_time=time(8, 0))
        d_cancelled.status = DoseStatus.CANCELLED
        db.commit()

        summary = run_reminder_cycle(db, t0 + timedelta(minutes=30), generate_today_doses=False)
        db.commit()
        assert summary.initial_reminders_created == 0
        assert summary.caregiver_alerts_created == 0

    # Late confirmation after escalation
    with postgres_sessions() as db:
        p_user, _, _, med, dose = _setup_patient_with_dose(db, scheduled_time=time(8, 0))
        run_reminder_cycle(db, t0 + timedelta(minutes=30), generate_today_doses=False)
        db.commit()
        assert db.get(DoseRecord, dose.id).status == DoseStatus.UNCONFIRMED

        res = confirm_dose(db, p_user, dose.id, now_utc=t0 + timedelta(minutes=45))
        db.commit()
        assert res.dose.status == DoseStatus.TAKEN
        assert res.stock_update.status == "deducted"
        assert db.get(Medicine, med.id).stock_quantity == Decimal("9.0000")


def test_missing_caregiver_missing_user_and_preferences(postgres_sessions) -> None:
    t0 = datetime(2026, 12, 17, 2, 30, tzinfo=UTC)
    with postgres_sessions() as db:
        # Patient without caregiver
        p_user_no_cg, _, _, _, d_no_cg = _setup_patient_with_dose(db, with_caregiver=False, scheduled_time=time(8, 0))
        # Patient without auth user
        _, cg_no_user, p_no_user, _, d_no_user = _setup_patient_with_dose(db, with_user=False, scheduled_time=time(8, 0))

        # Notification preference disabled for p_no_cg
        s0 = run_reminder_cycle(
            db,
            t0,
            generate_today_doses=False,
            notifications_enabled=lambda pid: pid == p_no_user.id,
        )
        db.commit()
        assert s0.initial_reminders_created == 0

        # Escalation at +30m handles both gracefully
        s30 = run_reminder_cycle(db, t0 + timedelta(minutes=30), generate_today_doses=False)
        db.commit()
        assert s30.doses_marked_unconfirmed == 2
        assert s30.caregiver_alerts_created == 1
        assert db.get(DoseRecord, d_no_cg.id).status == DoseStatus.UNCONFIRMED
        assert db.get(DoseRecord, d_no_user.id).status == DoseStatus.UNCONFIRMED


def test_delayed_execution_policy_persistence_and_ist_midnight(postgres_sessions) -> None:
    # 00:15 IST on Dec 17 == 18:45 UTC on Dec 16
    t_midnight_utc = datetime(2026, 12, 16, 18, 45, tzinfo=UTC)
    with postgres_sessions() as db:
        _, caregiver, patient, _, dose = _setup_patient_with_dose(
            db, scheduled_time=time(0, 15), dose_date=date(2026, 12, 17)
        )
        assert dose.scheduled_at == t_midnight_utc

        # First run at t0 sets normal policy (escalation_due_at = t0 + 30m)
        run_reminder_cycle(db, t_midnight_utc, generate_today_doses=False)
        db.commit()
        db.refresh(dose)
        assert dose.care_mode == CareMode.NORMAL
        assert dose.escalation_due_at == t_midnight_utc + timedelta(minutes=30)

        # Activate Cold Wave later -> must NOT silently change already-persisted policy for this dose
        db.add(
            ColdWaveEvent(
                patient_id=patient.id,
                source=ColdWaveSource.MANUAL,
                activated_by=caregiver.id,
                started_at=t_midnight_utc + timedelta(minutes=5),
                is_active=True,
            )
        )
        db.commit()

        # At +16m (past 15m cold wave deadline, before 30m normal deadline), dose remains PENDING
        run_reminder_cycle(db, t_midnight_utc + timedelta(minutes=16), generate_today_doses=False)
        db.commit()
        db.refresh(dose)
        assert dose.status == DoseStatus.PENDING
        assert dose.care_mode == CareMode.NORMAL

        # Delayed recovery on another dose at +35m suppresses obsolete repeat and escalates immediately
        _, _, _, _, d_late = _setup_patient_with_dose(db, scheduled_time=time(8, 0), dose_date=date(2026, 12, 17))
        t_8am = datetime(2026, 12, 17, 2, 30, tzinfo=UTC)
        s_late = run_reminder_cycle(db, t_8am + timedelta(minutes=35), generate_today_doses=False)
        db.commit()
        assert s_late.repeat_reminders_created == 0
        assert db.get(DoseRecord, d_late.id).status == DoseStatus.UNCONFIRMED


def test_scheduler_processes_prior_day_doses_after_ist_midnight(postgres_sessions) -> None:
    now = datetime(2026, 12, 19, 18, 35, tzinfo=UTC)  # 00:05 IST on Dec 20
    with postgres_sessions() as db:
        _, _, _, _, prior = _setup_patient_with_dose(db, scheduled_time=time(23, 55), dose_date=date(2026, 12, 19))
        summary = run_reminder_cycle(db, now)
        assert summary.initial_reminders_created == 1
        assert db.scalar(select(Notification.dose_record_id).where(
            Notification.type == NotificationType.MEDICATION_REMINDER
        )) == prior.id
        assert db.scalar(select(DoseRecord.id).where(
            DoseRecord.schedule_id == prior.schedule_id, DoseRecord.scheduled_at == prior.scheduled_at + timedelta(days=1)
        )) is not None


def test_concurrent_scheduler_and_confirmation_safety(postgres_sessions) -> None:
    t0 = datetime(2026, 12, 17, 2, 30, tzinfo=UTC)
    with postgres_sessions() as db:
        p_user, _, _, med, dose = _setup_patient_with_dose(db, scheduled_time=time(8, 0))
        dose_id, med_id, p_user_id = dose.id, med.id, p_user.id

    def run_sched() -> int:
        with postgres_sessions() as s:
            res = run_reminder_cycle(s, t0, generate_today_doses=False)
            s.commit()
            return res.initial_reminders_created

    with ThreadPoolExecutor(max_workers=2) as pool:
        created = list(pool.map(lambda _: run_sched(), range(2)))
    assert sum(created) == 1

    # Concurrent confirmation and escalation at +30m
    def run_confirm() -> str:
        with postgres_sessions() as s:
            user = s.get(User, p_user_id)
            res = confirm_dose(s, user, dose_id, now_utc=t0 + timedelta(minutes=30))
            s.commit()
            return res.dose.status.value

    def run_esc() -> int:
        with postgres_sessions() as s:
            res = run_reminder_cycle(s, t0 + timedelta(minutes=30), generate_today_doses=False)
            s.commit()
            return res.caregiver_alerts_created

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_conf = pool.submit(run_confirm)
        f_esc = pool.submit(run_esc)
        assert f_conf.result() == "taken"
        _ = f_esc.result()

    with postgres_sessions() as db:
        assert db.get(DoseRecord, dose_id).status == DoseStatus.TAKEN
        assert db.get(Medicine, med_id).stock_quantity == Decimal("9.0000")
