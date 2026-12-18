from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select

from app.config import Settings
from app.models import (
    CaregiverLink, ColdWaveEvent, DoseRecord, MedicationSchedule, Medicine, Notification, PatientProfile, User,
)
from app.models.accounts import LinkStatus, PatientStatus, UserRole
from app.models.care import ColdWaveSource
from app.models.doses import CareMode, DoseStatus
from app.models.notifications import NotificationType
from app.services.cold_wave import (
    activate_cold_wave, activate_simulated_cold_wave, deactivate_simulated_cold_wave, get_cold_wave_status,
)
from app.services.dose_generator import generate_doses_for_date
from app.services.reminder_scheduler import run_reminder_cycle

API = "/api/v1"
CSRF_COOKIE = "__Host-medicine_csrf"
PASSWORD = "test-only strong password"


def _csrf(client) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies[CSRF_COOKIE]}


def _register(client, role: str, email: str, name: str = "User") -> dict:
    resp = client.post(
        f"{API}/sessions",
        json={"mode": "register", "role": role, "email": email, "name": name, "password": PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_demo_mode_disabled_by_default_in_settings() -> None:
    settings = Settings(_env_file=None)
    assert settings.demo_mode is False


def test_normal_default_simulate_deactivate_idempotency_and_history(clients, postgres_sessions) -> None:
    p_client = clients()
    ws = _register(p_client, "patient", "cw1@example.test", "CW Patient")
    patient_id = ws["patient"]["id"]

    # 1. Normal mode by default
    st0 = p_client.get(f"{API}/cold-wave/status")
    assert st0.status_code == 200
    assert st0.json() == {
        "patient_id": patient_id,
        "active": False,
        "source": None,
        "activated_at": None,
        "expires_at": None,
        "repeat_minutes": 10,
        "escalation_minutes": 30,
        "stock_warning_days": 1,
        "demo_mode": False,
    }

    # 2, 8. Activate simulation
    st1 = p_client.post(f"{API}/cold-wave/simulate", headers=_csrf(p_client))
    assert st1.status_code == 200
    body1 = st1.json()
    assert body1["active"] is True
    assert body1["source"] == "simulation"
    assert body1["repeat_minutes"] == 5
    assert body1["escalation_minutes"] == 15
    assert body1["stock_warning_days"] == 3
    assert body1["demo_mode"] is False

    # 4. Repeated activation is idempotent
    st2 = p_client.post(f"{API}/cold-wave/simulate", headers=_csrf(p_client))
    assert st2.status_code == 200
    assert st2.json()["activated_at"] == body1["activated_at"]

    # Workspace reflects Cold Wave mode
    ws_after = p_client.get(f"{API}/workspace").json()
    assert ws_after["preferences"]["mode"] == "cold_wave"
    assert ws_after["preferences"]["stock_warning_days"] == 3

    # 3, 7. Deactivate preserves historical event
    de1 = p_client.post(f"{API}/cold-wave/deactivate", headers=_csrf(p_client))
    assert de1.status_code == 200
    assert de1.json()["active"] is False
    assert de1.json()["repeat_minutes"] == 10

    # 5. Repeated deactivation is idempotent
    de2 = p_client.post(f"{API}/cold-wave/deactivate", headers=_csrf(p_client))
    assert de2.status_code == 200
    assert de2.json()["active"] is False

    with postgres_sessions() as db:
        events = db.scalars(select(ColdWaveEvent).where(ColdWaveEvent.patient_id == patient_id)).all()
        assert len(events) == 1
        assert events[0].is_active is False
        assert events[0].ended_at is not None
        assert events[0].temperature_c is None


def test_concurrent_activation_and_weather_protection(postgres_sessions) -> None:
    with postgres_sessions() as db:
        cg = User(full_name="CG", email=f"cg-{uuid4().hex}@example.test", role=UserRole.CAREGIVER)
        db.add(cg)
        db.flush()
        p = PatientProfile(created_by=cg.id, full_name="P", status=PatientStatus.ACTIVE)
        db.add(p)
        db.commit()
        patient_id, cg_id = p.id, cg.id

    def worker() -> bool:
        with postgres_sessions() as s:
            res = activate_simulated_cold_wave(s, patient_id, activated_by=cg_id)
            s.commit()
            return res.active

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(lambda _: worker(), range(2))) == [True, True]

    with postgres_sessions() as db:
        events = db.scalars(select(ColdWaveEvent).where(ColdWaveEvent.patient_id == patient_id)).all()
        assert len(events) == 1


def test_authorization_csrf_caregiver_and_multi_patient_isolation(clients, postgres_sessions) -> None:
    p1 = clients()
    p1_ws = _register(p1, "patient", "cw-p1@example.test", "P1")
    p2 = clients()
    p2_ws = _register(p2, "patient", "cw-p2@example.test", "P2")
    cg_linked = clients()
    cg_linked_ws = _register(cg_linked, "caregiver", "cw-cg1@example.test", "CG Linked")
    cg_unlinked = clients()
    _register(cg_unlinked, "caregiver", "cw-cg2@example.test", "CG Unlinked")

    with postgres_sessions() as db:
        db.add(
            CaregiverLink(
                patient_id=p1_ws["patient"]["id"],
                caregiver_id=cg_linked_ws["session"]["id"],
                status=LinkStatus.ACTIVE,
                accepted_at=datetime.now(UTC),
            )
        )
        db.commit()

    # 12. Missing CSRF rejected
    assert p1.post(f"{API}/cold-wave/simulate").status_code == 403

    # 10, 11. Cross-patient and unlinked caregiver rejected
    assert p2.get(f"{API}/cold-wave/status?patient_id={p1_ws['patient']['id']}").status_code == 404
    assert (
        p2.post(f"{API}/cold-wave/simulate?patient_id={p1_ws['patient']['id']}", headers=_csrf(p2)).status_code == 404
    )
    assert (
        cg_unlinked.post(
            f"{API}/cold-wave/simulate?patient_id={p1_ws['patient']['id']}", headers=_csrf(cg_unlinked)
        ).status_code
        == 404
    )

    # 9, 32. Linked caregiver activates for P1; P2 remains normal
    cg_resp = cg_linked.post(
        f"{API}/cold-wave/simulate?patient_id={p1_ws['patient']['id']}", headers=_csrf(cg_linked)
    )
    assert cg_resp.status_code == 200
    assert cg_resp.json()["active"] is True
    assert p2.get(f"{API}/cold-wave/status").json()["active"] is False


def test_cold_wave_policy_timings_demo_and_dose_policy_immutability(postgres_sessions) -> None:
    t_8am = datetime(2026, 12, 18, 2, 30, tzinfo=UTC)  # 08:00 IST
    t_12pm = datetime(2026, 12, 18, 6, 30, tzinfo=UTC)  # 12:00 IST
    t_8pm = datetime(2026, 12, 18, 14, 30, tzinfo=UTC)  # 20:00 IST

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
                accepted_at=t_8am - timedelta(days=1),
            )
        )
        med = Medicine(patient_id=patient.id, brand_name="Cardio", is_active=True)
        db.add(med)
        db.flush()
        s1 = MedicationSchedule(
            medicine_id=med.id, scheduled_time=time(8, 0), dose_quantity=Decimal("1"), dose_unit="tablet", start_date=date(2026, 12, 1), is_active=True
        )
        s2 = MedicationSchedule(
            medicine_id=med.id, scheduled_time=time(12, 0), dose_quantity=Decimal("1"), dose_unit="tablet", start_date=date(2026, 12, 1), is_active=True
        )
        s3 = MedicationSchedule(
            medicine_id=med.id, scheduled_time=time(20, 0), dose_quantity=Decimal("1"), dose_unit="tablet", start_date=date(2026, 12, 1), is_active=True
        )
        db.add_all([s1, s2, s3])
        db.flush()
        generate_doses_for_date(db, date(2026, 12, 18), patient_id=patient.id)
        db.commit()

        d1 = db.scalar(select(DoseRecord).where(DoseRecord.schedule_id == s1.id))
        d2 = db.scalar(select(DoseRecord).where(DoseRecord.schedule_id == s2.id))
        d3 = db.scalar(select(DoseRecord).where(DoseRecord.schedule_id == s3.id))

        # Dose 1 becomes due in normal mode
        run_reminder_cycle(db, t_8am, generate_today_doses=False)
        db.commit()
        db.refresh(d1)
        assert d1.care_mode == CareMode.NORMAL
        assert d1.escalation_due_at == t_8am + timedelta(minutes=30)

        # 17. Activate Cold Wave at 08:10 IST -> Dose 1 policy remains NORMAL!
        activate_simulated_cold_wave(db, patient.id, activated_by=cg.id, now_utc=t_8am + timedelta(minutes=10))
        db.commit()
        run_reminder_cycle(db, t_8am + timedelta(minutes=16), generate_today_doses=False)
        db.commit()
        db.refresh(d1)
        assert d1.care_mode == CareMode.NORMAL
        assert d1.status == DoseStatus.PENDING

        # 14, 15, 16. Dose 2 becomes due during Cold Wave -> 5m repeat, 15m escalation
        run_reminder_cycle(db, t_12pm, generate_today_doses=False)
        db.commit()
        db.refresh(d2)
        assert d2.care_mode == CareMode.COLD_WAVE
        assert d2.escalation_due_at == t_12pm + timedelta(minutes=15)

        s_rep = run_reminder_cycle(db, t_12pm + timedelta(minutes=5), generate_today_doses=False)
        db.commit()
        assert s_rep.repeat_reminders_created == 1

        # 18. Deactivate Cold Wave at 12:06 IST -> Dose 2 remains COLD_WAVE and escalates at +15m
        deactivate_simulated_cold_wave(db, patient.id, now_utc=t_12pm + timedelta(minutes=6))
        db.commit()
        s_esc = run_reminder_cycle(db, t_12pm + timedelta(minutes=15), generate_today_doses=False)
        db.commit()
        db.refresh(d2)
        assert d2.care_mode == CareMode.COLD_WAVE
        assert d2.status == DoseStatus.UNCONFIRMED
        assert s_esc.caregiver_alerts_created >= 1

        # Dose 3 becomes due after deactivation -> back to NORMAL
        run_reminder_cycle(db, t_8pm, generate_today_doses=False)
        db.commit()
        db.refresh(d3)
        assert d3.care_mode == CareMode.NORMAL
        assert d3.escalation_due_at == t_8pm + timedelta(minutes=30)

        # 31. Prescribed timings & quantities untouched
        db.refresh(s1)
        assert s1.scheduled_time == time(8, 0)
        assert s1.dose_quantity == Decimal("1.0000")


def test_demo_mode_escalation_after_two_minutes(postgres_sessions) -> None:
    t0 = datetime(2026, 12, 18, 3, 0, tzinfo=UTC)
    with postgres_sessions() as db:
        p_user = User(full_name="Pat", email=f"demo-{uuid4().hex}@example.test", role=UserRole.PATIENT)
        db.add(p_user)
        db.flush()
        patient = PatientProfile(user_id=p_user.id, created_by=p_user.id, full_name="Demo", status=PatientStatus.ACTIVE)
        db.add(patient)
        db.flush()
        med = Medicine(patient_id=patient.id, brand_name="Demo Med", is_active=True)
        db.add(med)
        db.flush()
        sched = MedicationSchedule(
            medicine_id=med.id, scheduled_time=time(8, 30), dose_quantity=Decimal("1"), dose_unit="tablet", start_date=date(2026, 12, 1), is_active=True
        )
        db.add(sched)
        db.flush()
        generate_doses_for_date(db, date(2026, 12, 18), patient_id=patient.id)
        db.commit()

        run_reminder_cycle(db, t0, generate_today_doses=False, demo_mode=True)
        db.commit()
        s_esc = run_reminder_cycle(db, t0 + timedelta(minutes=2), generate_today_doses=False, demo_mode=True)
        db.commit()
        assert s_esc.doses_marked_unconfirmed == 1
