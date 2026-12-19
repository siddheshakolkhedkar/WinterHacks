from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import and_, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models import DoseRecord, MedicationSchedule, Medicine, PatientProfile, Prescription
from app.models.accounts import PatientStatus
from app.models.doses import CareMode, DoseStatus

DEFAULT_SCHEDULING_TIMEZONE = "Asia/Kolkata"
_INSERT_BATCH_SIZE = 500


@dataclass(frozen=True, slots=True)
class DoseGenerationSummary:
    """Summary of an idempotent dose generation run."""

    created_count: int
    ignored_count: int
    total_candidates: int
    start_date: date
    end_date: date
    patient_id: UUID | None = None
    created_dose_ids: tuple[UUID, ...] = ()


def local_time_to_utc(target_date: date, scheduled_time: time, tz: ZoneInfo) -> datetime:
    """Interpret a local wall-clock time on target_date in tz and convert to UTC."""
    return datetime.combine(target_date, scheduled_time, tzinfo=tz).astimezone(UTC)


def iter_date_range(start_date: date, end_date: date) -> list[date]:
    """Return an inclusive list of calendar dates from start_date to end_date."""
    if end_date < start_date:
        raise ValueError("end_date must be on or after start_date.")
    day_count = (end_date - start_date).days + 1
    return [start_date + timedelta(days=offset) for offset in range(day_count)]


def build_medicine_identity_snapshot(medicine: Medicine, schedule: MedicationSchedule) -> dict[str, Any]:
    """Capture immutable historical medicine and schedule details for a generated dose."""
    return {
        "medicine_id": str(medicine.id),
        "patient_id": str(medicine.patient_id),
        "prescription_id": str(medicine.prescription_id) if medicine.prescription_id is not None else None,
        "brand_name": medicine.brand_name,
        "generic_label": medicine.generic_label,
        "composition_text": medicine.composition_text,
        "ingredients": copy.deepcopy(medicine.ingredients) if medicine.ingredients is not None else None,
        "formulation": medicine.formulation,
        "manufacturer": medicine.manufacturer,
        "schedule_id": str(schedule.id),
        "scheduled_time": schedule.scheduled_time.isoformat(),
        "dose_quantity": str(schedule.dose_quantity),
        "dose_unit": schedule.dose_unit,
        "meal_instruction": schedule.meal_instruction,
        "instructions": schedule.instructions,
    }


def _eligible_schedules_query(start_date: date, end_date: date, patient_id: UUID | None, schedule_id: UUID | None):
    query = (
        select(MedicationSchedule, Medicine)
        .join(Medicine, MedicationSchedule.medicine_id == Medicine.id)
        .join(PatientProfile, Medicine.patient_id == PatientProfile.id)
        .outerjoin(
            Prescription,
            and_(Prescription.id == Medicine.prescription_id, Prescription.patient_id == Medicine.patient_id),
        )
        .where(
            PatientProfile.status != PatientStatus.ARCHIVED,
            Medicine.is_active.is_(True),
            MedicationSchedule.is_active.is_(True),
            or_(Medicine.prescription_id.is_(None), Prescription.is_active.is_(True)),
            MedicationSchedule.start_date <= end_date,
            or_(MedicationSchedule.end_date.is_(None), MedicationSchedule.end_date >= start_date),
        )
        .order_by(Medicine.patient_id, MedicationSchedule.id)
        .with_for_update(of=MedicationSchedule)
        .execution_options(populate_existing=True)
    )
    if patient_id is not None:
        query = query.where(Medicine.patient_id == patient_id)
    if schedule_id is not None:
        query = query.where(MedicationSchedule.id == schedule_id)
    return query


def generate_doses_for_date_range(
    db: Session,
    start_date: date,
    end_date: date,
    *,
    patient_id: UUID | None = None,
    timezone_name: str = DEFAULT_SCHEDULING_TIMEZONE,
    schedule_id: UUID | None = None,
) -> DoseGenerationSummary:
    """Idempotently generate pending UTC dose records for active schedules across a date range."""
    dates = iter_date_range(start_date, end_date)
    tz = ZoneInfo(timezone_name)

    schedule_rows = db.execute(_eligible_schedules_query(start_date, end_date, patient_id, schedule_id)).all()
    occupied_days = {}
    occupied_slots = set()
    if schedule_rows:
        medicine_ids = {medicine.id for _, medicine in schedule_rows}
        existing = db.execute(select(DoseRecord.schedule_id, DoseRecord.scheduled_at, MedicationSchedule.medicine_id)
            .join(MedicationSchedule, MedicationSchedule.id == DoseRecord.schedule_id)
            .where(MedicationSchedule.medicine_id.in_(medicine_ids), DoseRecord.status != DoseStatus.CANCELLED,
                   DoseRecord.scheduled_at >= local_time_to_utc(start_date, time.min, tz),
                   DoseRecord.scheduled_at <= local_time_to_utc(end_date, time.max, tz)))
        for existing_schedule, scheduled_at, medicine_id in existing:
            occupied_days.setdefault(existing_schedule, set()).add(scheduled_at.astimezone(tz).date())
            occupied_slots.add((medicine_id, scheduled_at))
    candidate_rows: list[dict[str, Any]] = []
    ignored_existing = 0

    for schedule, medicine in schedule_rows:
        snapshot = build_medicine_identity_snapshot(medicine, schedule)
        for day in dates:
            if schedule.start_date <= day and (schedule.end_date is None or schedule.end_date >= day):
                scheduled_at = local_time_to_utc(day, schedule.scheduled_time, tz)
                if schedule.effective_from is not None and scheduled_at < schedule.effective_from:
                    continue
                if day in occupied_days.get(schedule.id, ()) or (medicine.id, scheduled_at) in occupied_slots:
                    ignored_existing += 1
                    continue
                occupied_slots.add((medicine.id, scheduled_at))
                candidate_rows.append(
                    {
                        "schedule_id": schedule.id,
                        "scheduled_at": scheduled_at,
                        "dose_quantity": schedule.dose_quantity,
                        "dose_unit": schedule.dose_unit,
                        "medicine_identity_snapshot": snapshot,
                        "status": DoseStatus.PENDING,
                        "care_mode": CareMode.NORMAL,
                    }
                )

    if not candidate_rows:
        return DoseGenerationSummary(
            created_count=0,
            ignored_count=ignored_existing,
            total_candidates=ignored_existing,
            start_date=start_date,
            end_date=end_date,
            patient_id=patient_id,
        )

    inserted_ids: list[UUID] = []
    for offset in range(0, len(candidate_rows), _INSERT_BATCH_SIZE):
        batch = candidate_rows[offset : offset + _INSERT_BATCH_SIZE]
        stmt = (
            pg_insert(DoseRecord)
            .values(batch)
            .on_conflict_do_nothing(index_elements=["schedule_id", "scheduled_at"], index_where=text("status <> 'cancelled'"))
            .returning(DoseRecord.id)
        )
        inserted_ids.extend(db.scalars(stmt).all())

    return DoseGenerationSummary(
        created_count=len(inserted_ids),
        ignored_count=len(candidate_rows) + ignored_existing - len(inserted_ids),
        total_candidates=len(candidate_rows) + ignored_existing,
        start_date=start_date,
        end_date=end_date,
        patient_id=patient_id,
        created_dose_ids=tuple(inserted_ids),
    )


def generate_doses_for_date(
    db: Session,
    target_date: date,
    *,
    patient_id: UUID | None = None,
    timezone_name: str = DEFAULT_SCHEDULING_TIMEZONE,
    schedule_id: UUID | None = None,
) -> DoseGenerationSummary:
    """Idempotently generate pending UTC dose records for a single local calendar date."""
    return generate_doses_for_date_range(
        db,
        target_date,
        target_date,
        patient_id=patient_id,
        timezone_name=timezone_name,
        schedule_id=schedule_id,
    )


def generate_doses_for_patient(
    db: Session,
    patient_id: UUID,
    start_date: date,
    end_date: date | None = None,
    *,
    timezone_name: str = DEFAULT_SCHEDULING_TIMEZONE,
) -> DoseGenerationSummary:
    """Idempotently generate pending UTC dose records for one patient over a date or range."""
    return generate_doses_for_date_range(
        db,
        start_date,
        end_date if end_date is not None else start_date,
        patient_id=patient_id,
        timezone_name=timezone_name,
    )


def generate_daily_doses_for_all_patients(
    db: Session,
    target_date: date | None = None,
    *,
    timezone_name: str = DEFAULT_SCHEDULING_TIMEZONE,
) -> DoseGenerationSummary:
    """Generate daily doses for all eligible patients (intended for scheduled/Lambda triggers)."""
    resolved_date = target_date if target_date is not None else datetime.now(ZoneInfo(timezone_name)).date()
    return generate_doses_for_date_range(
        db,
        resolved_date,
        resolved_date,
        patient_id=None,
        timezone_name=timezone_name,
    )
