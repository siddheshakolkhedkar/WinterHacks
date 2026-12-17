from datetime import UTC, date, datetime, time
from decimal import Decimal

from sqlalchemy import select

from app.models import CaregiverLink, DoseRecord, MedicationSchedule, Medicine
from app.models.accounts import LinkStatus
from app.models.doses import DoseStatus
from app.services.dose_generator import generate_doses_for_date_range

API = "/api/v1"
PASSWORD = "test-only strong password"


def _register(client, role: str, email: str, name: str = "User") -> dict:
    resp = client.post(
        f"{API}/sessions",
        json={"mode": "register", "role": role, "email": email, "name": name, "password": PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_history_filtering_and_snapshot_preservation(clients, postgres_sessions) -> None:
    p_client = clients()
    ws = _register(p_client, "patient", "hist@example.test", "History Patient")
    patient_id = ws["patient"]["id"]

    with postgres_sessions() as db:
        med = Medicine(
            patient_id=patient_id,
            brand_name="Original Name",
            generic_label="Metformin",
            is_active=True,
        )
        db.add(med)
        db.flush()
        sched = MedicationSchedule(
            medicine_id=med.id,
            scheduled_time=time(8, 0),
            dose_quantity=Decimal("1.0000"),
            dose_unit="tablet",
            start_date=date(2026, 12, 1),
            is_active=True,
        )
        db.add(sched)
        db.commit()

        generate_doses_for_date_range(db, date(2026, 12, 10), date(2026, 12, 12), patient_id=patient_id)
        db.commit()

        # Edit medicine after historical doses were generated
        med.brand_name = "Renamed Med"
        dec10 = db.scalar(
            select(DoseRecord).where(
                DoseRecord.schedule_id == sched.id,
                DoseRecord.scheduled_at == datetime(2026, 12, 10, 2, 30, tzinfo=UTC),
            )
        )
        dec10.status = DoseStatus.TAKEN
        db.commit()

    # Invalid date range
    assert p_client.get(f"{API}/doses/history?start_date=2026-12-15&end_date=2026-12-10").status_code == 422

    # Filtered by date range and status
    resp = p_client.get(f"{API}/doses/history?start_date=2026-12-10&end_date=2026-12-12&status=taken")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["total"] == 1
    assert len(data["doses"]) == 1
    assert data["doses"][0]["medicine_identity_snapshot"]["brand_name"] == "Original Name"
    assert data["doses"][0]["local_date"] == "2026-12-10"


def test_calendar_aggregation_and_cross_patient_isolation(clients, postgres_sessions) -> None:
    p1 = clients()
    p1_ws = _register(p1, "patient", "cal1@example.test", "Cal Patient 1")
    p2 = clients()
    p2_ws = _register(p2, "patient", "cal2@example.test", "Cal Patient 2")
    cg = clients()
    cg_ws = _register(cg, "caregiver", "cal-cg@example.test", "Caregiver")

    with postgres_sessions() as db:
        m1 = Medicine(patient_id=p1_ws["patient"]["id"], brand_name="M1", is_active=True)
        m2 = Medicine(patient_id=p2_ws["patient"]["id"], brand_name="M2", is_active=True)
        db.add_all([m1, m2])
        db.flush()

        s_early = MedicationSchedule(
            medicine_id=m1.id,
            scheduled_time=time(0, 15),  # 00:15 IST Dec 11 -> 18:45 UTC Dec 10
            dose_quantity=Decimal("1.0000"),
            dose_unit="tablet",
            start_date=date(2026, 12, 1),
            is_active=True,
        )
        s_day = MedicationSchedule(
            medicine_id=m1.id,
            scheduled_time=time(9, 0),
            dose_quantity=Decimal("1.0000"),
            dose_unit="tablet",
            start_date=date(2026, 12, 1),
            is_active=True,
        )
        s_other = MedicationSchedule(
            medicine_id=m2.id,
            scheduled_time=time(9, 0),
            dose_quantity=Decimal("1.0000"),
            dose_unit="tablet",
            start_date=date(2026, 12, 1),
            is_active=True,
        )
        db.add_all([s_early, s_day, s_other])
        db.flush()

        db.add(
            CaregiverLink(
                patient_id=p1_ws["patient"]["id"],
                caregiver_id=cg_ws["session"]["id"],
                status=LinkStatus.ACTIVE,
                accepted_at=datetime.now(UTC),
            )
        )
        db.commit()

        generate_doses_for_date_range(db, date(2026, 12, 11), date(2026, 12, 12))
        db.commit()

        doses_p1 = db.scalars(
            select(DoseRecord).where(DoseRecord.schedule_id.in_([s_early.id, s_day.id])).order_by(DoseRecord.scheduled_at)
        ).all()
        doses_p1[0].status = DoseStatus.UNCONFIRMED
        doses_p1[1].status = DoseStatus.CANCELLED
        doses_p1[2].status = DoseStatus.TAKEN
        doses_p1[3].status = DoseStatus.SKIPPED
        db.commit()

    cal_resp = cg.get(f"{API}/doses/calendar?year=2026&month=12&patient_id={p1_ws['patient']['id']}")
    assert cal_resp.status_code == 200, cal_resp.text
    days = {d["date"]: d for d in cal_resp.json()["days"]}

    assert days["2026-12-11"] == {
        "date": "2026-12-11",
        "pending": 0,
        "taken": 0,
        "skipped": 0,
        "unconfirmed": 1,
        "cancelled": 1,
    }
    assert days["2026-12-12"] == {
        "date": "2026-12-12",
        "pending": 0,
        "taken": 1,
        "skipped": 1,
        "unconfirmed": 0,
        "cancelled": 0,
    }

    # Cross-patient isolation on history and calendar
    assert p2.get(f"{API}/doses/calendar?year=2026&month=12&patient_id={p1_ws['patient']['id']}").status_code == 404
    assert (
        p2.get(
            f"{API}/doses/history?start_date=2026-12-11&end_date=2026-12-12&patient_id={p1_ws['patient']['id']}"
        ).status_code
        == 404
    )
