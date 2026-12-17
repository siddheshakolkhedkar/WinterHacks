from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, time
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app.models import DoseRecord, MedicationSchedule, Medicine, PatientProfile, Prescription, User
from app.models.accounts import PatientStatus, UserRole
from app.models.doses import DoseStatus
from app.services.dose_generator import (
    build_medicine_identity_snapshot,
    generate_daily_doses_for_all_patients,
    generate_doses_for_date,
    generate_doses_for_date_range,
    generate_doses_for_patient,
    iter_date_range,
    local_time_to_utc,
)

KOLKATA = ZoneInfo("Asia/Kolkata")


def _seed_patient(session, *, name: str = "Asha Devi", status: PatientStatus = PatientStatus.ACTIVE) -> tuple[User, PatientProfile]:
    caregiver = User(
        full_name=f"Caregiver for {name}",
        email=f"caregiver-{uuid4().hex}@example.test",
        role=UserRole.CAREGIVER,
    )
    session.add(caregiver)
    session.flush()

    patient = PatientProfile(
        created_by=caregiver.id,
        full_name=name,
        status=status,
    )
    session.add(patient)
    session.flush()
    return caregiver, patient


def _seed_medicine(
    session,
    patient: PatientProfile,
    *,
    brand_name: str = "Dolo 650",
    generic_label: str = "Paracetamol",
    composition_text: str = "Paracetamol IP 650 mg",
    ingredients: list[dict] | None = None,
    formulation: str = "Tablet",
    manufacturer: str = "Micro Labs",
    is_active: bool = True,
    prescription_id=None,
) -> Medicine:
    medicine = Medicine(
        patient_id=patient.id,
        prescription_id=prescription_id,
        brand_name=brand_name,
        generic_label=generic_label,
        composition_text=composition_text,
        ingredients=ingredients
        if ingredients is not None
        else [{"name": "Paracetamol", "strength": 650, "unit": "mg"}],
        formulation=formulation,
        manufacturer=manufacturer,
        is_active=is_active,
    )
    session.add(medicine)
    session.flush()
    return medicine


def _seed_schedule(
    session,
    medicine: Medicine,
    *,
    scheduled_time: time = time(8, 0),
    dose_quantity: Decimal = Decimal("1.0000"),
    dose_unit: str = "tablet",
    start_date: date = date(2026, 12, 1),
    end_date: date | None = None,
    meal_instruction: str | None = "after food",
    instructions: str | None = "Take with water",
    is_active: bool = True,
) -> MedicationSchedule:
    schedule = MedicationSchedule(
        medicine_id=medicine.id,
        scheduled_time=scheduled_time,
        dose_quantity=dose_quantity,
        dose_unit=dose_unit,
        start_date=start_date,
        end_date=end_date,
        meal_instruction=meal_instruction,
        instructions=instructions,
        is_active=is_active,
    )
    session.add(schedule)
    session.flush()
    return schedule


# --- Pure unit tests (no database required) ---


def test_local_time_to_utc_handles_kolkata_offset_and_midnight_boundary() -> None:
    # 00:00 IST on Dec 17 -> 18:30 UTC on Dec 16 (previous UTC calendar date)
    midnight_utc = local_time_to_utc(date(2026, 12, 17), time(0, 0), KOLKATA)
    assert midnight_utc == datetime(2026, 12, 16, 18, 30, tzinfo=UTC)
    assert midnight_utc.tzinfo == UTC

    # 05:30 IST on Dec 17 -> 00:00 UTC on Dec 17
    morning_utc = local_time_to_utc(date(2026, 12, 17), time(5, 30), KOLKATA)
    assert morning_utc == datetime(2026, 12, 17, 0, 0, tzinfo=UTC)


def test_iter_date_range_inclusive_and_validates_order() -> None:
    assert iter_date_range(date(2026, 12, 17), date(2026, 12, 19)) == [
        date(2026, 12, 17),
        date(2026, 12, 18),
        date(2026, 12, 19),
    ]
    with pytest.raises(ValueError, match="end_date"):
        iter_date_range(date(2026, 12, 19), date(2026, 12, 17))


def test_build_medicine_identity_snapshot_captures_fields() -> None:
    patient_id = uuid4()
    med_id = uuid4()
    sched_id = uuid4()
    medicine = Medicine(
        id=med_id,
        patient_id=patient_id,
        brand_name="Metformin SR",
        generic_label="Metformin",
        composition_text="Metformin 500mg",
        ingredients=[{"name": "Metformin", "strength": 500, "unit": "mg", "release_type": "SR"}],
        formulation="Tablet",
        manufacturer="Sun Pharma",
    )
    schedule = MedicationSchedule(
        id=sched_id,
        medicine_id=med_id,
        scheduled_time=time(21, 0),
        dose_quantity=Decimal("2.0000"),
        dose_unit="tablet",
        start_date=date(2026, 12, 1),
        meal_instruction="after dinner",
        instructions="Swallow whole",
    )
    snapshot = build_medicine_identity_snapshot(medicine, schedule)
    assert snapshot["medicine_id"] == str(med_id)
    assert snapshot["patient_id"] == str(patient_id)
    assert snapshot["brand_name"] == "Metformin SR"
    assert snapshot["generic_label"] == "Metformin"
    assert snapshot["dose_quantity"] == "2.0000"
    assert snapshot["dose_unit"] == "tablet"
    assert snapshot["meal_instruction"] == "after dinner"
    assert snapshot["instructions"] == "Swallow whole"


# --- PostgreSQL integration tests (isolated schema via postgres_sessions) ---


def test_one_active_medicine_with_one_daily_schedule(postgres_sessions) -> None:
    with postgres_sessions() as session:
        _, patient = _seed_patient(session)
        med = _seed_medicine(session, patient)
        sched = _seed_schedule(session, med, scheduled_time=time(8, 0))
        session.commit()

        summary = generate_doses_for_date(session, date(2026, 12, 17), patient_id=patient.id)
        session.commit()

        assert summary.created_count == 1
        assert summary.ignored_count == 0
        doses = session.scalars(select(DoseRecord).where(DoseRecord.schedule_id == sched.id)).all()
        assert len(doses) == 1
        assert doses[0].id is not None
        assert doses[0].status == DoseStatus.PENDING
        assert doses[0].scheduled_at == datetime(2026, 12, 17, 2, 30, tzinfo=UTC)


def test_one_medicine_with_multiple_daily_timings(postgres_sessions) -> None:
    with postgres_sessions() as session:
        _, patient = _seed_patient(session)
        med = _seed_medicine(session, patient)
        s_morning = _seed_schedule(session, med, scheduled_time=time(8, 0))
        s_afternoon = _seed_schedule(session, med, scheduled_time=time(14, 0))
        s_night = _seed_schedule(session, med, scheduled_time=time(21, 30))
        session.commit()

        summary = generate_doses_for_patient(session, patient.id, date(2026, 12, 17))
        session.commit()

        assert summary.created_count == 3
        doses = session.scalars(
            select(DoseRecord).where(DoseRecord.schedule_id.in_([s_morning.id, s_afternoon.id, s_night.id]))
        ).all()
        assert {d.scheduled_at for d in doses} == {
            datetime(2026, 12, 17, 2, 30, tzinfo=UTC),
            datetime(2026, 12, 17, 8, 30, tzinfo=UTC),
            datetime(2026, 12, 17, 16, 0, tzinfo=UTC),
        }


def test_multiple_medicines_belonging_to_one_patient(postgres_sessions) -> None:
    with postgres_sessions() as session:
        _, patient = _seed_patient(session)
        med_a = _seed_medicine(session, patient, brand_name="Med A")
        med_b = _seed_medicine(session, patient, brand_name="Med B")
        sched_a = _seed_schedule(session, med_a, scheduled_time=time(9, 0))
        sched_b = _seed_schedule(session, med_b, scheduled_time=time(10, 0))
        session.commit()

        summary = generate_doses_for_patient(session, patient.id, date(2026, 12, 17))
        session.commit()

        assert summary.created_count == 2
        doses = session.scalars(select(DoseRecord).where(DoseRecord.schedule_id.in_([sched_a.id, sched_b.id]))).all()
        assert {d.medicine_identity_snapshot["brand_name"] for d in doses} == {"Med A", "Med B"}


def test_multiple_patients_with_data_isolation(postgres_sessions) -> None:
    with postgres_sessions() as session:
        _, patient_1 = _seed_patient(session, name="Patient One")
        _, patient_2 = _seed_patient(session, name="Patient Two")
        med_1 = _seed_medicine(session, patient_1, brand_name="P1 Med")
        med_2 = _seed_medicine(session, patient_2, brand_name="P2 Med")
        sched_1 = _seed_schedule(session, med_1, scheduled_time=time(8, 0))
        sched_2 = _seed_schedule(session, med_2, scheduled_time=time(8, 0))
        session.commit()

        summary_p1 = generate_doses_for_patient(session, patient_1.id, date(2026, 12, 17))
        session.commit()

        assert summary_p1.created_count == 1
        assert session.scalars(select(DoseRecord).where(DoseRecord.schedule_id == sched_1.id)).all()
        assert session.scalars(select(DoseRecord).where(DoseRecord.schedule_id == sched_2.id)).all() == []

        summary_all = generate_daily_doses_for_all_patients(session, date(2026, 12, 17))
        session.commit()
        assert summary_all.created_count == 1
        assert summary_all.ignored_count == 1
        assert len(session.scalars(select(DoseRecord)).all()) == 2


def test_repeated_generation_without_duplicates(postgres_sessions) -> None:
    with postgres_sessions() as session:
        _, patient = _seed_patient(session)
        med = _seed_medicine(session, patient)
        _seed_schedule(session, med, scheduled_time=time(8, 0))
        session.commit()

        first = generate_doses_for_date(session, date(2026, 12, 17), patient_id=patient.id)
        session.commit()
        second = generate_doses_for_date(session, date(2026, 12, 17), patient_id=patient.id)
        session.commit()

        assert first.created_count == 1
        assert first.ignored_count == 0
        assert second.created_count == 0
        assert second.ignored_count == 1
        assert len(session.scalars(select(DoseRecord)).all()) == 1


def test_overlapping_concurrent_generation_requests(postgres_sessions) -> None:
    with postgres_sessions() as session:
        _, patient = _seed_patient(session)
        med = _seed_medicine(session, patient)
        _seed_schedule(session, med, scheduled_time=time(8, 0))
        _seed_schedule(session, med, scheduled_time=time(20, 0))
        session.commit()
        patient_id = patient.id

    def run_worker() -> int:
        with postgres_sessions() as worker_session:
            summary = generate_doses_for_date(worker_session, date(2026, 12, 17), patient_id=patient_id)
            worker_session.commit()
            return summary.created_count

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: run_worker(), range(2)))

    assert sum(results) == 2
    with postgres_sessions() as verify_session:
        assert len(verify_session.scalars(select(DoseRecord)).all()) == 2


def test_future_schedule_start_date(postgres_sessions) -> None:
    with postgres_sessions() as session:
        _, patient = _seed_patient(session)
        med = _seed_medicine(session, patient)
        _seed_schedule(session, med, start_date=date(2026, 12, 20))
        session.commit()

        summary = generate_doses_for_date(session, date(2026, 12, 17), patient_id=patient.id)
        session.commit()

        assert summary.created_count == 0
        assert session.scalars(select(DoseRecord)).all() == []


def test_expired_schedule_end_date(postgres_sessions) -> None:
    with postgres_sessions() as session:
        _, patient = _seed_patient(session)
        med = _seed_medicine(session, patient)
        _seed_schedule(session, med, start_date=date(2026, 12, 1), end_date=date(2026, 12, 16))
        session.commit()

        summary = generate_doses_for_date(session, date(2026, 12, 17), patient_id=patient.id)
        session.commit()

        assert summary.created_count == 0
        assert session.scalars(select(DoseRecord)).all() == []


def test_schedule_start_and_end_date_boundaries(postgres_sessions) -> None:
    with postgres_sessions() as session:
        _, patient = _seed_patient(session)
        med = _seed_medicine(session, patient)
        _seed_schedule(session, med, start_date=date(2026, 12, 17), end_date=date(2026, 12, 18))
        session.commit()

        summary = generate_doses_for_date_range(
            session, date(2026, 12, 16), date(2026, 12, 19), patient_id=patient.id
        )
        session.commit()

        assert summary.created_count == 2
        doses = session.scalars(select(DoseRecord).order_by(DoseRecord.scheduled_at)).all()
        assert [d.scheduled_at for d in doses] == [
            datetime(2026, 12, 17, 2, 30, tzinfo=UTC),
            datetime(2026, 12, 18, 2, 30, tzinfo=UTC),
        ]


def test_inactive_medication_schedule(postgres_sessions) -> None:
    with postgres_sessions() as session:
        _, patient = _seed_patient(session)
        med = _seed_medicine(session, patient)
        _seed_schedule(session, med, is_active=False)
        session.commit()

        summary = generate_doses_for_date(session, date(2026, 12, 17), patient_id=patient.id)
        session.commit()

        assert summary.created_count == 0


def test_discontinued_medicine_and_inactive_prescription(postgres_sessions) -> None:
    with postgres_sessions() as session:
        _, patient = _seed_patient(session)
        discontinued = _seed_medicine(session, patient, brand_name="Stopped Med", is_active=False)
        _seed_schedule(session, discontinued)

        inactive_rx = Prescription(patient_id=patient.id, title="Old Rx", is_active=False)
        session.add(inactive_rx)
        session.flush()
        rx_med = _seed_medicine(session, patient, brand_name="Old Rx Med", prescription_id=inactive_rx.id, is_active=True)
        _seed_schedule(session, rx_med)
        session.commit()

        summary = generate_doses_for_date(session, date(2026, 12, 17), patient_id=patient.id)
        session.commit()

        assert summary.created_count == 0


def test_kolkata_to_utc_conversion_and_midnight_boundary(postgres_sessions) -> None:
    with postgres_sessions() as session:
        _, patient = _seed_patient(session)
        med = _seed_medicine(session, patient)
        # 00:15 IST on Dec 17 -> 18:45 UTC on Dec 16
        s_midnight = _seed_schedule(session, med, scheduled_time=time(0, 15))
        # 23:45 IST on Dec 17 -> 18:15 UTC on Dec 17
        s_late = _seed_schedule(session, med, scheduled_time=time(23, 45))
        session.commit()

        summary = generate_doses_for_date(session, date(2026, 12, 17), patient_id=patient.id)
        session.commit()

        assert summary.created_count == 2
        d_midnight = session.scalar(select(DoseRecord).where(DoseRecord.schedule_id == s_midnight.id))
        d_late = session.scalar(select(DoseRecord).where(DoseRecord.schedule_id == s_late.id))
        assert d_midnight.scheduled_at == datetime(2026, 12, 16, 18, 45, tzinfo=UTC)
        assert d_late.scheduled_at == datetime(2026, 12, 17, 18, 15, tzinfo=UTC)


def test_medicine_and_dosage_snapshots(postgres_sessions) -> None:
    with postgres_sessions() as session:
        _, patient = _seed_patient(session)
        med = _seed_medicine(
            session,
            patient,
            brand_name="Amlokind 5",
            generic_label="Amlodipine",
            composition_text="Amlodipine Besilate 5 mg",
            ingredients=[{"name": "Amlodipine", "strength": 5, "unit": "mg"}],
            formulation="Tablet",
            manufacturer="Mankind",
        )
        sched = _seed_schedule(
            session,
            med,
            scheduled_time=time(7, 30),
            dose_quantity=Decimal("1.5000"),
            dose_unit="tablet",
            meal_instruction="before breakfast",
            instructions="Check BP first",
        )
        session.commit()

        generate_doses_for_date(session, date(2026, 12, 17), patient_id=patient.id)
        session.commit()

        dose = session.scalar(select(DoseRecord).where(DoseRecord.schedule_id == sched.id))
        assert dose.dose_quantity == Decimal("1.5000")
        assert dose.dose_unit == "tablet"
        assert dose.medicine_identity_snapshot == {
            "medicine_id": str(med.id),
            "patient_id": str(patient.id),
            "prescription_id": None,
            "brand_name": "Amlokind 5",
            "generic_label": "Amlodipine",
            "composition_text": "Amlodipine Besilate 5 mg",
            "ingredients": [{"name": "Amlodipine", "strength": 5, "unit": "mg"}],
            "formulation": "Tablet",
            "manufacturer": "Mankind",
            "schedule_id": str(sched.id),
            "scheduled_time": "07:30:00",
            "dose_quantity": "1.5000",
            "dose_unit": "tablet",
            "meal_instruction": "before breakfast",
            "instructions": "Check BP first",
        }


def test_existing_taken_and_skipped_doses_remain_unchanged(postgres_sessions) -> None:
    with postgres_sessions() as session:
        caregiver, patient = _seed_patient(session)
        med = _seed_medicine(session, patient)
        s_taken = _seed_schedule(session, med, scheduled_time=time(8, 0))
        s_skipped = _seed_schedule(session, med, scheduled_time=time(20, 0))
        session.commit()

        generate_doses_for_date(session, date(2026, 12, 17), patient_id=patient.id)
        session.commit()

        taken_dose = session.scalar(select(DoseRecord).where(DoseRecord.schedule_id == s_taken.id))
        skipped_dose = session.scalar(select(DoseRecord).where(DoseRecord.schedule_id == s_skipped.id))
        taken_at = datetime(2026, 12, 17, 2, 35, tzinfo=UTC)
        taken_dose.status = DoseStatus.TAKEN
        taken_dose.taken_at = taken_at
        taken_dose.confirmed_by = caregiver.id
        skipped_dose.status = DoseStatus.SKIPPED
        skipped_dose.notes = "Fasting"
        session.commit()

        summary = generate_doses_for_date(session, date(2026, 12, 17), patient_id=patient.id)
        session.commit()

        assert summary.created_count == 0
        assert summary.ignored_count == 2
        session.expire_all()
        reloaded_taken = session.scalar(select(DoseRecord).where(DoseRecord.schedule_id == s_taken.id))
        reloaded_skipped = session.scalar(select(DoseRecord).where(DoseRecord.schedule_id == s_skipped.id))
        assert reloaded_taken.status == DoseStatus.TAKEN
        assert reloaded_taken.taken_at == taken_at
        assert reloaded_skipped.status == DoseStatus.SKIPPED
        assert reloaded_skipped.notes == "Fasting"


def test_existing_historical_snapshots_unchanged_after_medicine_edits(postgres_sessions) -> None:
    with postgres_sessions() as session:
        _, patient = _seed_patient(session)
        med = _seed_medicine(session, patient, brand_name="Original Brand")
        sched = _seed_schedule(session, med, scheduled_time=time(8, 0), dose_quantity=Decimal("1.0000"))
        session.commit()

        generate_doses_for_date(session, date(2026, 12, 17), patient_id=patient.id)
        session.commit()

        med.brand_name = "Updated Brand"
        sched.dose_quantity = Decimal("2.0000")
        session.commit()

        generate_doses_for_date_range(session, date(2026, 12, 17), date(2026, 12, 18), patient_id=patient.id)
        session.commit()

        dec17 = session.scalar(
            select(DoseRecord).where(
                DoseRecord.schedule_id == sched.id,
                DoseRecord.scheduled_at == datetime(2026, 12, 17, 2, 30, tzinfo=UTC),
            )
        )
        dec18 = session.scalar(
            select(DoseRecord).where(
                DoseRecord.schedule_id == sched.id,
                DoseRecord.scheduled_at == datetime(2026, 12, 18, 2, 30, tzinfo=UTC),
            )
        )
        assert dec17.dose_quantity == Decimal("1.0000")
        assert dec17.medicine_identity_snapshot["brand_name"] == "Original Brand"
        assert dec18.dose_quantity == Decimal("2.0000")
        assert dec18.medicine_identity_snapshot["brand_name"] == "Updated Brand"


def test_patient_with_no_medicines(postgres_sessions) -> None:
    with postgres_sessions() as session:
        _, patient = _seed_patient(session)
        session.commit()

        summary = generate_doses_for_patient(session, patient.id, date(2026, 12, 17))
        session.commit()

        assert summary.created_count == 0
        assert summary.ignored_count == 0
        assert summary.total_candidates == 0


def test_generation_across_multiple_calendar_dates(postgres_sessions) -> None:
    with postgres_sessions() as session:
        _, patient = _seed_patient(session)
        med = _seed_medicine(session, patient)
        sched = _seed_schedule(session, med, scheduled_time=time(8, 0), start_date=date(2026, 12, 15))
        session.commit()

        summary = generate_doses_for_date_range(
            session, date(2026, 12, 17), date(2026, 12, 19), patient_id=patient.id
        )
        session.commit()

        assert summary.created_count == 3
        doses = session.scalars(
            select(DoseRecord).where(DoseRecord.schedule_id == sched.id).order_by(DoseRecord.scheduled_at)
        ).all()
        assert [d.scheduled_at for d in doses] == [
            datetime(2026, 12, 17, 2, 30, tzinfo=UTC),
            datetime(2026, 12, 18, 2, 30, tzinfo=UTC),
            datetime(2026, 12, 19, 2, 30, tzinfo=UTC),
        ]
