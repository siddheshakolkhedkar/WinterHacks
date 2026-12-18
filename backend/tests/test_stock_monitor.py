from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select

from app.models import CaregiverLink, MedicationSchedule, Medicine, Notification, PatientProfile, User
from app.models.accounts import LinkStatus, PatientStatus, UserRole
from app.models.notifications import NotificationStatus, NotificationType
from app.services.cold_wave import activate_simulated_cold_wave
from app.services.stock_monitor import estimate_medicine_stock, evaluate_and_notify_low_stock, evaluate_patient_stock


def _med(
    *,
    stock_quantity: Decimal | None,
    stock_unit: str | None = "tablet",
    is_active: bool = True,
) -> Medicine:
    return Medicine(
        id=uuid4(),
        patient_id=uuid4(),
        brand_name="Test Med",
        stock_quantity=stock_quantity,
        stock_unit=stock_unit,
        is_active=is_active,
    )


def _sched(
    med: Medicine,
    *,
    dose_quantity: Decimal = Decimal("1.0000"),
    dose_unit: str = "tablet",
    start_date: date = date(2026, 12, 1),
    end_date: date | None = None,
    is_active: bool = True,
) -> MedicationSchedule:
    return MedicationSchedule(
        id=uuid4(),
        medicine_id=med.id,
        scheduled_time=time(8, 0),
        dose_quantity=dose_quantity,
        dose_unit=dose_unit,
        start_date=start_date,
        end_date=end_date,
        is_active=is_active,
    )


# --- Pure unit tests (no database required) ---


def test_stock_calculation_normal_and_cold_wave_thresholds() -> None:
    med = _med(stock_quantity=Decimal("6.0000"), stock_unit="tablet")
    schedules = [_sched(med, dose_quantity=Decimal("1")), _sched(med, dose_quantity=Decimal("1"))]
    today = date(2026, 12, 18)

    normal_est = estimate_medicine_stock(med, schedules, threshold_days=1, local_date_ist=today)
    assert normal_est.daily_consumption == Decimal("2")
    assert normal_est.estimated_days_remaining == Decimal("3")
    assert normal_est.is_low is False
    assert normal_est.status == "ok"

    cw_est = estimate_medicine_stock(med, schedules, threshold_days=3, local_date_ist=today)
    assert cw_est.estimated_days_remaining == Decimal("3")
    assert cw_est.is_low is True
    assert cw_est.status == "low"


def test_stock_edge_cases_zero_missing_incompatible_fractional_and_expired() -> None:
    today = date(2026, 12, 18)

    # Zero stock
    med_zero = _med(stock_quantity=Decimal("0"), stock_unit="tablet")
    est_zero = estimate_medicine_stock(med_zero, [_sched(med_zero)], threshold_days=1, local_date_ist=today)
    assert est_zero.estimated_days_remaining == Decimal("0")
    assert est_zero.is_low is True

    # Missing stock
    med_none = _med(stock_quantity=None, stock_unit="tablet")
    est_none = estimate_medicine_stock(med_none, [_sched(med_none)], threshold_days=1, local_date_ist=today)
    assert est_none.status == "missing_stock"
    assert est_none.is_low is False

    # Incompatible units (tablet vs ml)
    med_inc = _med(stock_quantity=Decimal("10"), stock_unit="ml")
    est_inc = estimate_medicine_stock(med_inc, [_sched(med_inc, dose_unit="tablet")], threshold_days=3, local_date_ist=today)
    assert est_inc.status == "incompatible_units"
    assert est_inc.estimated_days_remaining is None
    assert est_inc.is_low is False

    # Fractional quantities (0.5 tablet twice daily = 1.0/day; 1.5 remaining = 1.5 days)
    med_frac = _med(stock_quantity=Decimal("1.5"), stock_unit="tablet")
    est_frac = estimate_medicine_stock(
        med_frac,
        [_sched(med_frac, dose_quantity=Decimal("0.5")), _sched(med_frac, dose_quantity=Decimal("0.5"))],
        threshold_days=1,
        local_date_ist=today,
    )
    assert est_frac.daily_consumption == Decimal("1.0")
    assert est_frac.estimated_days_remaining == Decimal("1.5")
    assert est_frac.is_low is False

    # Expired schedule does not warn
    med_exp = _med(stock_quantity=Decimal("0"), stock_unit="tablet")
    est_exp = estimate_medicine_stock(
        med_exp,
        [_sched(med_exp, end_date=date(2026, 12, 17))],
        threshold_days=3,
        local_date_ist=today,
    )
    assert est_exp.status == "no_active_schedule"
    assert est_exp.is_low is False


# --- PostgreSQL integration tests ---


def test_low_stock_notifications_dedup_cold_wave_and_replenishment(postgres_sessions) -> None:
    t0 = datetime(2026, 12, 18, 3, 0, tzinfo=UTC)
    with postgres_sessions() as db:
        cg = User(full_name="CG", email=f"cg-{uuid4().hex}@example.test", role=UserRole.CAREGIVER)
        p_user = User(full_name="Pat", email=f"pat-{uuid4().hex}@example.test", role=UserRole.PATIENT)
        db.add_all([cg, p_user])
        db.flush()
        patient = PatientProfile(user_id=p_user.id, created_by=cg.id, full_name="Pat", status=PatientStatus.ACTIVE)
        db.add(patient)
        db.flush()
        db.add(
            CaregiverLink(
                patient_id=patient.id,
                caregiver_id=cg.id,
                status=LinkStatus.ACTIVE,
                accepted_at=t0 - timedelta(days=1),
            )
        )
        med = Medicine(
            patient_id=patient.id,
            brand_name="Metformin",
            stock_quantity=Decimal("2.0000"),
            stock_unit="tablet",
            is_active=True,
        )
        db.add(med)
        db.flush()
        db.add(
            MedicationSchedule(
                medicine_id=med.id,
                scheduled_time=time(8, 0),
                dose_quantity=Decimal("1.0000"),
                dose_unit="tablet",
                start_date=date(2026, 12, 1),
                is_active=True,
            )
        )
        db.commit()

        # Normal mode: 2 days remaining > 1 day threshold -> no alert
        s_norm = evaluate_and_notify_low_stock(db, now_utc=t0)
        db.commit()
        assert s_norm.alerts_created == 0

        # Cold Wave mode: 2 days remaining <= 3 days threshold -> alerts for patient + caregiver
        activate_simulated_cold_wave(db, patient.id, activated_by=cg.id, now_utc=t0)
        db.commit()
        s_cw1 = evaluate_and_notify_low_stock(db, now_utc=t0 + timedelta(minutes=1))
        db.commit()
        assert s_cw1.alerts_created == 2

        # Duplicate run prevents extra alerts
        s_cw2 = evaluate_and_notify_low_stock(db, now_utc=t0 + timedelta(minutes=2))
        db.commit()
        assert s_cw2.alerts_created == 0
        assert s_cw2.duplicates_prevented == 2

        # Replenish stock to 20 -> obsolete pending alerts cancelled, no new alerts
        med.stock_quantity = Decimal("20.0000")
        db.commit()
        s_rep = evaluate_and_notify_low_stock(db, now_utc=t0 + timedelta(minutes=5))
        db.commit()
        assert s_rep.alerts_created == 0
        assert s_rep.obsolete_alerts_cancelled == 2

        # Drop stock again to 1 -> new episode creates new alerts!
        med.stock_quantity = Decimal("1.0000")
        db.commit()
        s_low_again = evaluate_and_notify_low_stock(db, now_utc=t0 + timedelta(minutes=10))
        db.commit()
        assert s_low_again.alerts_created == 2

        # Verify stock was never modified by monitoring
        assert db.get(Medicine, med.id).stock_quantity == Decimal("1.0000")
        assert len(evaluate_patient_stock(db, patient.id, now_utc=t0 + timedelta(minutes=10))) == 1
        notifs = db.scalars(select(Notification).where(Notification.medicine_id == med.id)).all()
        assert len(notifs) == 4
        assert all(n.type == NotificationType.WINTER_LOW_STOCK_ALERT for n in notifs)
        assert sum(1 for n in notifs if n.status == NotificationStatus.CANCELLED) == 2
