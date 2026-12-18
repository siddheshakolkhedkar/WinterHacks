from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import ValidationError
import pytest
from sqlalchemy import select

from app.main import app
from app.models import (
    CaregiverLink, DoseRecord, MedicationSchedule, Medicine, MedicineImage, PatientProfile, User,
)
from app.models.accounts import LinkStatus, PatientStatus, UserRole
from app.models.doses import DoseStatus
from app.models.medicines import MedicineImageType
from app.schemas.doses import SnoozeDoseRequest
from app.services.dose_generator import generate_doses_for_date
from app.services.dose_tracking import validate_dose_transition

API = "/api/v1"
CSRF_COOKIE = "__Host-medicine_csrf"
PASSWORD = "test-only strong password"
KOLKATA = ZoneInfo("Asia/Kolkata")


def _csrf(client) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies[CSRF_COOKIE]}


def _register(client, role: str, email: str, name: str = "Test User") -> dict:
    resp = client.post(
        f"{API}/sessions",
        json={"mode": "register", "role": role, "email": email, "name": name, "password": PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _seed_med_and_schedule(
    session,
    patient_id,
    *,
    brand_name: str = "Dolo 650",
    scheduled_time: time = time(8, 0),
    dose_quantity: Decimal = Decimal("1.0000"),
    dose_unit: str = "tablet",
    stock_quantity: Decimal | None = Decimal("10.0000"),
    stock_unit: str | None = "tablet",
    low_stock_threshold: Decimal | None = Decimal("2.0000"),
    add_image: bool = False,
    uploader_id=None,
) -> tuple[Medicine, MedicationSchedule]:
    med = Medicine(
        patient_id=patient_id,
        brand_name=brand_name,
        generic_label="Paracetamol",
        composition_text="Paracetamol 650 mg",
        ingredients=[{"name": "Paracetamol", "strength": 650, "unit": "mg"}],
        formulation="Tablet",
        manufacturer="Micro Labs",
        stock_quantity=stock_quantity,
        stock_unit=stock_unit,
        low_stock_threshold=low_stock_threshold,
        is_active=True,
    )
    session.add(med)
    session.flush()

    if add_image and uploader_id is not None:
        session.add(
            MedicineImage(
                medicine_id=med.id,
                storage_key="private/s3/secret-key.jpg",
                image_type=MedicineImageType.FRONT,
                is_primary=True,
                uploaded_by=uploader_id,
            )
        )

    sched = MedicationSchedule(
        medicine_id=med.id,
        scheduled_time=scheduled_time,
        dose_quantity=dose_quantity,
        dose_unit=dose_unit,
        start_date=date(2026, 1, 1),
        is_active=True,
    )
    session.add(sched)
    session.flush()
    return med, sched


# --- Pure unit tests (no database required) ---


def test_validate_dose_transition_rules() -> None:
    validate_dose_transition(DoseStatus.PENDING, "confirm")
    validate_dose_transition(DoseStatus.PENDING, "skip")
    validate_dose_transition(DoseStatus.PENDING, "snooze")
    validate_dose_transition(DoseStatus.UNCONFIRMED, "confirm")
    validate_dose_transition(DoseStatus.TAKEN, "confirm")
    validate_dose_transition(DoseStatus.SKIPPED, "skip")

    for invalid_status, action in (
        (DoseStatus.TAKEN, "skip"),
        (DoseStatus.SKIPPED, "confirm"),
        (DoseStatus.CANCELLED, "confirm"),
        (DoseStatus.CANCELLED, "skip"),
        (DoseStatus.CANCELLED, "snooze"),
        (DoseStatus.TAKEN, "snooze"),
        (DoseStatus.SKIPPED, "snooze"),
        (DoseStatus.UNCONFIRMED, "snooze"),
    ):
        with pytest.raises(HTTPException) as exc_info:
            validate_dose_transition(invalid_status, action)
        assert exc_info.value.status_code == 409


def test_snooze_request_duration_validation() -> None:
    assert SnoozeDoseRequest(duration_minutes=5).duration_minutes == 5
    assert SnoozeDoseRequest(duration_minutes=10).duration_minutes == 10
    assert SnoozeDoseRequest(duration_minutes=15).duration_minutes == 15
    with pytest.raises(ValidationError):
        SnoozeDoseRequest(duration_minutes=7)


def test_static_dose_routes_registered_before_dynamic_route() -> None:
    from app.api.doses import router as doses_router

    paths = [route.path for route in doses_router.routes if hasattr(route, "path")]
    assert paths.index("/doses/today") < paths.index("/doses/{dose_id}")
    assert paths.index("/doses/history") < paths.index("/doses/{dose_id}")
    assert paths.index("/doses/calendar") < paths.index("/doses/{dose_id}")


# --- PostgreSQL API integration tests ---


def test_today_doses_chronological_ist_and_safe_reference_image(clients, postgres_sessions) -> None:
    client = clients()
    ws = _register(client, "patient", "p1@example.test", "Patient One")
    patient_id = ws["patient"]["id"]
    user_id = ws["session"]["id"]

    with postgres_sessions() as db:
        _seed_med_and_schedule(db, patient_id, brand_name="Late Med", scheduled_time=time(23, 45))
        _seed_med_and_schedule(
            db, patient_id, brand_name="Early Med", scheduled_time=time(0, 15), add_image=True, uploader_id=user_id
        )
        db.commit()

    resp = client.get(f"{API}/doses/today")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert len(data["doses"]) == 2
    assert [d["medicine_identity_snapshot"]["brand_name"] for d in data["doses"]] == ["Early Med", "Late Med"]
    assert data["doses"][0]["scheduled_at"] < data["doses"][1]["scheduled_at"]
    assert len(data["doses"][0]["reference_images"]) == 1
    assert "storage_key" not in resp.text
    assert "private/s3" not in resp.text


def test_confirm_dose_stock_deduction_and_idempotency(clients, postgres_sessions) -> None:
    client = clients()
    ws = _register(client, "patient", "p2@example.test")
    patient_id = ws["patient"]["id"]

    with postgres_sessions() as db:
        med, _ = _seed_med_and_schedule(
            db, patient_id, dose_quantity=Decimal("2.0000"), stock_quantity=Decimal("10.0000"), stock_unit="tablet"
        )
        med_id = med.id
        db.commit()

    dose_id = client.get(f"{API}/doses/today").json()["doses"][0]["id"]

    first = client.post(f"{API}/doses/{dose_id}/confirm", json={"notes": "Taken with water"}, headers=_csrf(client))
    assert first.status_code == 200, first.text
    body1 = first.json()
    assert body1["idempotent"] is False
    assert body1["dose"]["status"] == "taken"
    assert body1["dose"]["taken_at"] is not None
    assert body1["stock_update"]["status"] == "deducted"
    assert Decimal(body1["stock_update"]["remaining_stock"]) == Decimal("8.0000")

    second = client.post(f"{API}/doses/{dose_id}/confirm", json={}, headers=_csrf(client))
    assert second.status_code == 200, second.text
    body2 = second.json()
    assert body2["idempotent"] is True
    assert body2["stock_update"]["status"] == "not_applicable"

    with postgres_sessions() as db:
        refreshed = db.get(Medicine, med_id)
        assert refreshed.stock_quantity == Decimal("8.0000")


def test_concurrent_confirm_requests_deduct_stock_once(clients, postgres_sessions) -> None:
    client = clients()
    ws = _register(client, "patient", "p3@example.test")
    patient_id = ws["patient"]["id"]

    with postgres_sessions() as db:
        med, _ = _seed_med_and_schedule(
            db, patient_id, dose_quantity=Decimal("1.0000"), stock_quantity=Decimal("5.0000"), stock_unit="tablet"
        )
        med_id = med.id
        db.commit()

    dose_id = client.get(f"{API}/doses/today").json()["doses"][0]["id"]
    cookies = dict(client.cookies)
    headers = _csrf(client)

    def send_confirm() -> int:
        c = clients()
        c.cookies.update(cookies)
        r = c.post(f"{API}/doses/{dose_id}/confirm", json={}, headers=headers)
        return r.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: send_confirm(), range(2)))

    assert statuses == [200, 200]
    with postgres_sessions() as db:
        assert db.get(Medicine, med_id).stock_quantity == Decimal("4.0000")


def test_missing_and_insufficient_stock_do_not_block_confirmation(clients, postgres_sessions) -> None:
    client = clients()
    ws = _register(client, "patient", "p4@example.test")
    patient_id = ws["patient"]["id"]

    with postgres_sessions() as db:
        med_missing, _ = _seed_med_and_schedule(
            db, patient_id, brand_name="Missing Stock", scheduled_time=time(8, 0), stock_quantity=None, stock_unit=None
        )
        med_low, _ = _seed_med_and_schedule(
            db,
            patient_id,
            brand_name="Low Stock",
            scheduled_time=time(9, 0),
            dose_quantity=Decimal("2.0000"),
            stock_quantity=Decimal("1.0000"),
            stock_unit="tablet",
        )
        low_id = med_low.id
        db.commit()

    doses = client.get(f"{API}/doses/today").json()["doses"]
    r_missing = client.post(f"{API}/doses/{doses[0]['id']}/confirm", json={}, headers=_csrf(client))
    assert r_missing.status_code == 200
    assert r_missing.json()["dose"]["status"] == "taken"
    assert r_missing.json()["stock_update"]["status"] == "missing"

    r_low = client.post(f"{API}/doses/{doses[1]['id']}/confirm", json={}, headers=_csrf(client))
    assert r_low.status_code == 200
    assert r_low.json()["dose"]["status"] == "taken"
    assert r_low.json()["stock_update"]["status"] == "insufficient"

    with postgres_sessions() as db:
        assert db.get(Medicine, low_id).stock_quantity == Decimal("1.0000")


def test_skip_and_snooze_behavior_and_invalid_transitions(clients, postgres_sessions) -> None:
    client = clients()
    ws = _register(client, "patient", "p5@example.test")
    patient_id = ws["patient"]["id"]

    with postgres_sessions() as db:
        med, _ = _seed_med_and_schedule(
            db, patient_id, scheduled_time=time(8, 0), stock_quantity=Decimal("10.0000"), stock_unit="tablet"
        )
        _seed_med_and_schedule(db, patient_id, brand_name="Med 2", scheduled_time=time(9, 0))
        med_id = med.id
        db.commit()

    doses = client.get(f"{API}/doses/today").json()["doses"]
    d1, d2 = doses[0], doses[1]

    # Snooze d1 for 10 minutes
    sn1 = client.post(f"{API}/doses/{d1['id']}/snooze", json={"duration_minutes": 10}, headers=_csrf(client))
    assert sn1.status_code == 200
    assert sn1.json()["dose"]["status"] == "pending"
    assert sn1.json()["dose"]["scheduled_at"] == d1["scheduled_at"]
    first_due = sn1.json()["dose"]["repeat_reminder_due_at"]
    assert first_due is not None
    assert sn1.json()["dose"]["snoozed_until"] == first_due

    # Duplicate snooze retry does not extend
    sn2 = client.post(f"{API}/doses/{d1['id']}/snooze", json={"duration_minutes": 15}, headers=_csrf(client))
    assert sn2.status_code == 200
    assert sn2.json()["idempotent"] is True
    assert sn2.json()["dose"]["repeat_reminder_due_at"] == first_due

    # Invalid snooze duration
    bad_sn = client.post(f"{API}/doses/{d1['id']}/snooze", json={"duration_minutes": 7}, headers=_csrf(client))
    assert bad_sn.status_code == 422

    # Skip d2 without stock deduction
    sk1 = client.post(f"{API}/doses/{d2['id']}/skip", json={"reason": "Fasting"}, headers=_csrf(client))
    assert sk1.status_code == 200
    assert sk1.json()["dose"]["status"] == "skipped"
    assert sk1.json()["dose"]["notes"] == "Fasting"

    sk2 = client.post(f"{API}/doses/{d2['id']}/skip", json={}, headers=_csrf(client))
    assert sk2.status_code == 200
    assert sk2.json()["idempotent"] is True

    # Invalid transitions: skipped -> confirm, skipped -> snooze
    assert client.post(f"{API}/doses/{d2['id']}/confirm", json={}, headers=_csrf(client)).status_code == 409
    assert (
        client.post(f"{API}/doses/{d2['id']}/snooze", json={"duration_minutes": 5}, headers=_csrf(client)).status_code
        == 409
    )

    with postgres_sessions() as db:
        assert db.get(Medicine, med_id).stock_quantity == Decimal("10.0000")


def test_cancelled_dose_and_late_unconfirmed_confirmation(clients, postgres_sessions) -> None:
    client = clients()
    ws = _register(client, "patient", "p6@example.test")
    patient_id = ws["patient"]["id"]

    with postgres_sessions() as db:
        med, sched = _seed_med_and_schedule(
            db, patient_id, scheduled_time=time(8, 0), stock_quantity=Decimal("6.0000"), stock_unit="tablet"
        )
        _, sched2 = _seed_med_and_schedule(db, patient_id, brand_name="Med 2", scheduled_time=time(9, 0))
        db.commit()
        generate_doses_for_date(db, datetime.now(KOLKATA_TZ := KOLKATA).date(), patient_id=patient_id)
        d_unconfirmed = db.scalar(select(DoseRecord).where(DoseRecord.schedule_id == sched.id))
        d_cancelled = db.scalar(select(DoseRecord).where(DoseRecord.schedule_id == sched2.id))
        d_unconfirmed.status = DoseStatus.UNCONFIRMED
        d_cancelled.status = DoseStatus.CANCELLED
        db.commit()
        u_id, c_id, med_id = d_unconfirmed.id, d_cancelled.id, med.id

    for action, body in (("confirm", {}), ("skip", {}), ("snooze", {"duration_minutes": 5})):
        assert client.post(f"{API}/doses/{c_id}/{action}", json=body, headers=_csrf(client)).status_code == 409

    late = client.post(f"{API}/doses/{u_id}/confirm", json={}, headers=_csrf(client))
    assert late.status_code == 200
    assert late.json()["dose"]["status"] == "taken"
    assert late.json()["stock_update"]["status"] == "deducted"
    with postgres_sessions() as db:
        assert db.get(Medicine, med_id).stock_quantity == Decimal("5.0000")


def test_auth_csrf_caregiver_and_cross_patient_isolation(clients, postgres_sessions) -> None:
    anon = clients()
    assert anon.get(f"{API}/doses/today").status_code == 401

    p1 = clients()
    p1_ws = _register(p1, "patient", "pat1@example.test", "Patient One")
    p2 = clients()
    _register(p2, "patient", "pat2@example.test", "Patient Two")
    cg = clients()
    cg_ws = _register(cg, "caregiver", "cg@example.test", "Caregiver")

    with postgres_sessions() as db:
        _seed_med_and_schedule(db, p1_ws["patient"]["id"])
        db.add(
            CaregiverLink(
                patient_id=p1_ws["patient"]["id"],
                caregiver_id=cg_ws["session"]["id"],
                status=LinkStatus.ACTIVE,
                accepted_at=datetime.now(UTC),
            )
        )
        db.commit()

    dose_id = p1.get(f"{API}/doses/today").json()["doses"][0]["id"]

    # Missing CSRF rejected
    assert p1.post(f"{API}/doses/{dose_id}/confirm", json={}).status_code == 403

    # Cross-patient access rejected
    assert p2.get(f"{API}/doses/{dose_id}").status_code == 404
    assert p2.post(f"{API}/doses/{dose_id}/confirm", json={}, headers=_csrf(p2)).status_code == 404

    # Caregiver can read, cannot mutate
    assert cg.get(f"{API}/doses/today?patient_id={p1_ws['patient']['id']}").status_code == 200
    assert cg.get(f"{API}/doses/{dose_id}").status_code == 200
    assert cg.post(f"{API}/doses/{dose_id}/confirm", json={}, headers=_csrf(cg)).status_code == 403
    assert cg.post(f"{API}/doses/{dose_id}/skip", json={}, headers=_csrf(cg)).status_code == 403
    assert (
        cg.post(f"{API}/doses/{dose_id}/snooze", json={"duration_minutes": 5}, headers=_csrf(cg)).status_code == 403
    )
