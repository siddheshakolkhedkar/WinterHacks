from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import Date, cast, func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import DoseRecord, MedicationSchedule, Medicine, MedicineImage, PatientProfile, User
from app.models.accounts import PatientStatus, UserRole
from app.models.doses import DoseStatus
from app.schemas.doses import (
    CalendarDayCounts, DoseActionResponse, DoseCalendarResponse, DoseHistoryResponse,
    DoseItem, DoseListResponse, ReferenceImageSummary, StockUpdateSummary,
)
from app.services.dose_generator import DEFAULT_SCHEDULING_TIMEZONE, generate_doses_for_date
from app.services.patient_access import accessible_profiles, require_patient_access
from app.services.reminder_policy import policy_for_care_mode

KOLKATA_TZ = ZoneInfo(DEFAULT_SCHEDULING_TIMEZONE)
DoseAction = Literal["confirm", "skip", "snooze"]
_MAX_HISTORY_SPAN_DAYS = 366


def validate_dose_transition(current_status: DoseStatus, action: DoseAction) -> None:
    """Centralized state-transition guard for patient dose actions."""
    if current_status == DoseStatus.CANCELLED:
        raise HTTPException(409, "A cancelled dose cannot be modified.")

    if action == "confirm":
        if current_status == DoseStatus.SKIPPED:
            raise HTTPException(409, "A skipped dose cannot be confirmed as taken.")
        return

    if action == "skip":
        if current_status == DoseStatus.TAKEN:
            raise HTTPException(409, "A taken dose cannot be marked as skipped.")
        return

    if action == "snooze":
        if current_status != DoseStatus.PENDING:
            raise HTTPException(409, f"Cannot snooze a dose with status '{current_status.value}'.")
        return


def _ist_date_bounds_utc(start_date: date, end_date: date) -> tuple[datetime, datetime]:
    start_utc = datetime.combine(start_date, time.min, tzinfo=KOLKATA_TZ).astimezone(UTC)
    end_utc = datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=KOLKATA_TZ).astimezone(UTC)
    return start_utc, end_utc


def _resolve_readable_patient(db: Session, user: User, patient_id: UUID | None = None) -> PatientProfile:
    if user.role == UserRole.PATIENT:
        patient = db.scalar(accessible_profiles(user).limit(1))
        if patient is None or (patient_id is not None and patient.id != patient_id):
            raise HTTPException(404, "Patient profile not found.")
        return patient

    if patient_id is not None:
        return require_patient_access(db, user, patient_id)

    patient = db.scalar(
        accessible_profiles(user).order_by(PatientProfile.created_at.desc(), PatientProfile.id).limit(1)
    )
    if patient is None:
        raise HTTPException(404, "Patient profile not found.")
    return patient


def _require_owning_patient(db: Session, user: User) -> PatientProfile:
    if user.role != UserRole.PATIENT:
        raise HTTPException(403, "Only the owning patient can update dose status.")
    patient = db.scalar(
        select(PatientProfile).where(
            PatientProfile.user_id == user.id,
            PatientProfile.status == PatientStatus.ACTIVE,
        )
    )
    if patient is None:
        raise HTTPException(404, "Patient profile not found.")
    return patient


def _load_reference_images(db: Session, medicine_ids: set[UUID]) -> dict[UUID, list[ReferenceImageSummary]]:
    if not medicine_ids:
        return {}
    images = db.scalars(
        select(MedicineImage)
        .where(MedicineImage.medicine_id.in_(medicine_ids))
        .order_by(MedicineImage.is_primary.desc(), MedicineImage.created_at.asc(), MedicineImage.id.asc())
    ).all()
    grouped: dict[UUID, list[ReferenceImageSummary]] = defaultdict(list)
    for image in images:
        grouped[image.medicine_id].append(
            ReferenceImageSummary(
                id=image.id,
                image_type=image.image_type,
                is_primary=image.is_primary,
                confirmed_at=image.confirmed_at,
            )
        )
    return grouped


def _snoozed_until(dose: DoseRecord) -> datetime | None:
    policy = policy_for_care_mode(dose.care_mode, demo_mode=get_settings().demo_mode)
    if dose.repeat_reminder_due_at == dose.scheduled_at + policy.repeat_delay:
        return None
    return dose.repeat_reminder_due_at


def _to_dose_item(
    dose: DoseRecord,
    patient_id: UUID,
    medicine_id: UUID | None,
    images_by_medicine: dict[UUID, list[ReferenceImageSummary]],
) -> DoseItem:
    return DoseItem(
        id=dose.id,
        schedule_id=dose.schedule_id,
        patient_id=patient_id,
        medicine_id=medicine_id,
        scheduled_at=dose.scheduled_at,
        local_date=dose.scheduled_at.astimezone(KOLKATA_TZ).date(),
        dose_quantity=dose.dose_quantity,
        dose_unit=dose.dose_unit,
        status=dose.status,
        care_mode=dose.care_mode,
        taken_at=dose.taken_at,
        confirmed_by=dose.confirmed_by,
        confirmed_at=dose.confirmed_at,
        notes=dose.notes,
        repeat_reminder_due_at=dose.repeat_reminder_due_at,
        snoozed_until=_snoozed_until(dose),
        medicine_identity_snapshot=dose.medicine_identity_snapshot,
        reference_images=images_by_medicine.get(medicine_id, []) if medicine_id is not None else [],
    )


def _is_low_stock(medicine: Medicine) -> bool:
    return (
        medicine.stock_quantity is not None
        and medicine.low_stock_threshold is not None
        and medicine.stock_quantity <= medicine.low_stock_threshold
    )


def _deduct_stock_for_dose(db: Session, medicine_id: UUID, dose: DoseRecord) -> StockUpdateSummary:
    # The caller already holds the medicine write lock.
    medicine = db.get(Medicine, medicine_id, populate_existing=True)
    if medicine is None or medicine.stock_quantity is None:
        return StockUpdateSummary(
            status="missing",
            remaining_stock=None,
            stock_unit=medicine.stock_unit if medicine else None,
            low_stock=False,
        )

    low_stock = _is_low_stock(medicine)
    if medicine.stock_unit is None or medicine.stock_unit.strip().lower() != dose.dose_unit.strip().lower():
        return StockUpdateSummary(
            status="incompatible_unit",
            remaining_stock=medicine.stock_quantity,
            stock_unit=medicine.stock_unit,
            low_stock=low_stock,
        )

    if medicine.stock_quantity < dose.dose_quantity:
        return StockUpdateSummary(
            status="insufficient",
            remaining_stock=medicine.stock_quantity,
            stock_unit=medicine.stock_unit,
            low_stock=low_stock,
        )

    medicine.stock_quantity = medicine.stock_quantity - dose.dose_quantity
    return StockUpdateSummary(
        status="deducted",
        deducted_quantity=dose.dose_quantity,
        remaining_stock=medicine.stock_quantity,
        stock_unit=medicine.stock_unit,
        low_stock=_is_low_stock(medicine),
    )


def get_today_doses(
    db: Session,
    user: User,
    *,
    patient_id: UUID | None = None,
    now_utc: datetime | None = None,
) -> DoseListResponse:
    patient = _resolve_readable_patient(db, user, patient_id)
    current_utc = now_utc if now_utc is not None else datetime.now(UTC)
    today_ist = current_utc.astimezone(KOLKATA_TZ).date()

    generate_doses_for_date(db, today_ist, patient_id=patient.id)

    start_utc, end_utc = _ist_date_bounds_utc(today_ist, today_ist)
    rows = db.execute(
        select(DoseRecord, Medicine.id)
        .join(MedicationSchedule, DoseRecord.schedule_id == MedicationSchedule.id)
        .join(Medicine, MedicationSchedule.medicine_id == Medicine.id)
        .where(
            Medicine.patient_id == patient.id,
            DoseRecord.scheduled_at >= start_utc,
            DoseRecord.scheduled_at < end_utc,
            DoseRecord.status != DoseStatus.CANCELLED,
        )
        .order_by(DoseRecord.scheduled_at.asc(), DoseRecord.id.asc())
    ).all()

    images = _load_reference_images(db, {med_id for _, med_id in rows})
    return DoseListResponse(
        patient_id=patient.id,
        local_date=today_ist,
        doses=[_to_dose_item(dose, patient.id, med_id, images) for dose, med_id in rows],
    )


def get_dose_detail(db: Session, user: User, dose_id: UUID) -> DoseItem:
    row = db.execute(
        select(DoseRecord, Medicine.patient_id, Medicine.id)
        .join(MedicationSchedule, DoseRecord.schedule_id == MedicationSchedule.id)
        .join(Medicine, MedicationSchedule.medicine_id == Medicine.id)
        .join(PatientProfile, Medicine.patient_id == PatientProfile.id)
        .where(
            DoseRecord.id == dose_id,
            PatientProfile.id.in_(select(accessible_profiles(user).subquery().c.id)),
        )
    ).first()
    if row is None:
        raise HTTPException(404, "Dose record not found.")

    dose, resolved_patient_id, med_id = row
    images = _load_reference_images(db, {med_id})
    return _to_dose_item(dose, resolved_patient_id, med_id, images)


def _lock_patient_dose(db: Session, user: User, dose_id: UUID) -> tuple[DoseRecord, UUID, UUID]:
    patient = _require_owning_patient(db, user)
    # Catalog writes lock the medicine before cancelling its doses. Use the same order for dose actions.
    med_id = db.scalar(select(Medicine.id).join(MedicationSchedule, MedicationSchedule.medicine_id == Medicine.id)
        .join(DoseRecord, DoseRecord.schedule_id == MedicationSchedule.id)
        .where(DoseRecord.id == dose_id, Medicine.patient_id == patient.id).with_for_update(of=Medicine, key_share=True))
    if med_id is None:
        raise HTTPException(404, "Dose record not found.")
    row = db.execute(
        select(DoseRecord, Medicine.id)
        .join(MedicationSchedule, DoseRecord.schedule_id == MedicationSchedule.id)
        .join(Medicine, MedicationSchedule.medicine_id == Medicine.id)
        .where(DoseRecord.id == dose_id, Medicine.patient_id == patient.id)
        .with_for_update(of=DoseRecord)
        .execution_options(populate_existing=True)
    ).first()
    if row is None:
        raise HTTPException(404, "Dose record not found.")
    dose, med_id = row
    return dose, patient.id, med_id


def confirm_dose(
    db: Session,
    user: User,
    dose_id: UUID,
    *,
    notes: str | None = None,
    now_utc: datetime | None = None,
) -> DoseActionResponse:
    dose, patient_id, med_id = _lock_patient_dose(db, user, dose_id)
    validate_dose_transition(dose.status, "confirm")

    images = _load_reference_images(db, {med_id})
    if dose.status == DoseStatus.TAKEN:
        return DoseActionResponse(
            dose=_to_dose_item(dose, patient_id, med_id, images),
            idempotent=True,
            stock_update=StockUpdateSummary(status="not_applicable"),
        )

    confirmed_at = now_utc if now_utc is not None else datetime.now(UTC)
    dose.status = DoseStatus.TAKEN
    dose.taken_at = confirmed_at
    dose.confirmed_by = user.id
    dose.confirmed_at = confirmed_at
    dose.repeat_reminder_due_at = None
    if notes is not None:
        dose.notes = notes

    stock_update = _deduct_stock_for_dose(db, med_id, dose)
    db.flush()

    return DoseActionResponse(
        dose=_to_dose_item(dose, patient_id, med_id, images),
        idempotent=False,
        stock_update=stock_update,
    )


def skip_dose(
    db: Session,
    user: User,
    dose_id: UUID,
    *,
    reason: str | None = None,
    now_utc: datetime | None = None,
) -> DoseActionResponse:
    dose, patient_id, med_id = _lock_patient_dose(db, user, dose_id)
    validate_dose_transition(dose.status, "skip")

    images = _load_reference_images(db, {med_id})
    if dose.status == DoseStatus.SKIPPED:
        return DoseActionResponse(
            dose=_to_dose_item(dose, patient_id, med_id, images),
            idempotent=True,
        )

    skipped_at = now_utc if now_utc is not None else datetime.now(UTC)
    dose.status = DoseStatus.SKIPPED
    dose.confirmed_by = user.id
    dose.confirmed_at = skipped_at
    dose.repeat_reminder_due_at = None
    if reason is not None:
        dose.notes = reason
    db.flush()

    return DoseActionResponse(
        dose=_to_dose_item(dose, patient_id, med_id, images),
        idempotent=False,
    )


def snooze_dose(
    db: Session,
    user: User,
    dose_id: UUID,
    *,
    duration_minutes: Literal[5, 10, 15],
    now_utc: datetime | None = None,
) -> DoseActionResponse:
    dose, patient_id, med_id = _lock_patient_dose(db, user, dose_id)
    validate_dose_transition(dose.status, "snooze")

    images = _load_reference_images(db, {med_id})
    current_utc = now_utc if now_utc is not None else datetime.now(UTC)

    # Prevent duplicate retries from extending an already active patient snooze,
    # while still allowing a first snooze to override the automatic policy repeat time.
    snoozed_until = _snoozed_until(dose)
    if snoozed_until is not None and snoozed_until > current_utc:
        return DoseActionResponse(
            dose=_to_dose_item(dose, patient_id, med_id, images),
            idempotent=True,
        )

    dose.repeat_reminder_due_at = current_utc + timedelta(minutes=duration_minutes)
    db.flush()

    return DoseActionResponse(
        dose=_to_dose_item(dose, patient_id, med_id, images),
        idempotent=False,
    )


def get_dose_history(
    db: Session,
    user: User,
    *,
    start_date: date,
    end_date: date,
    status: DoseStatus | None = None,
    patient_id: UUID | None = None,
    limit: int = 100,
    offset: int = 0,
) -> DoseHistoryResponse:
    if end_date < start_date:
        raise HTTPException(422, "end_date must be on or after start_date.")
    if (end_date - start_date).days > _MAX_HISTORY_SPAN_DAYS:
        raise HTTPException(422, f"Date range cannot exceed {_MAX_HISTORY_SPAN_DAYS} days.")

    patient = _resolve_readable_patient(db, user, patient_id)
    start_utc, end_utc = _ist_date_bounds_utc(start_date, end_date)

    filters = [
        Medicine.patient_id == patient.id,
        DoseRecord.scheduled_at >= start_utc,
        DoseRecord.scheduled_at < end_utc,
    ]
    if status is not None:
        filters.append(DoseRecord.status == status)

    total = db.scalar(
        select(func.count(DoseRecord.id))
        .join(MedicationSchedule, DoseRecord.schedule_id == MedicationSchedule.id)
        .join(Medicine, MedicationSchedule.medicine_id == Medicine.id)
        .where(*filters)
    ) or 0

    rows = db.execute(
        select(DoseRecord, Medicine.id)
        .join(MedicationSchedule, DoseRecord.schedule_id == MedicationSchedule.id)
        .join(Medicine, MedicationSchedule.medicine_id == Medicine.id)
        .where(*filters)
        .order_by(DoseRecord.scheduled_at.desc(), DoseRecord.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    images = _load_reference_images(db, {med_id for _, med_id in rows})
    return DoseHistoryResponse(
        patient_id=patient.id,
        start_date=start_date,
        end_date=end_date,
        total=total,
        limit=limit,
        offset=offset,
        doses=[_to_dose_item(dose, patient.id, med_id, images) for dose, med_id in rows],
    )


def get_dose_calendar(
    db: Session,
    user: User,
    *,
    year: int,
    month: int,
    patient_id: UUID | None = None,
) -> DoseCalendarResponse:
    patient = _resolve_readable_patient(db, user, patient_id)
    first_day = date(year, month, 1)
    last_day = date(year, month, calendar.monthrange(year, month)[1])
    start_utc, end_utc = _ist_date_bounds_utc(first_day, last_day)

    local_day_expr = cast(func.timezone(DEFAULT_SCHEDULING_TIMEZONE, DoseRecord.scheduled_at), Date)
    grouped_rows = db.execute(
        select(local_day_expr.label("local_day"), DoseRecord.status, func.count(DoseRecord.id))
        .join(MedicationSchedule, DoseRecord.schedule_id == MedicationSchedule.id)
        .join(Medicine, MedicationSchedule.medicine_id == Medicine.id)
        .where(
            Medicine.patient_id == patient.id,
            DoseRecord.scheduled_at >= start_utc,
            DoseRecord.scheduled_at < end_utc,
        )
        .group_by(local_day_expr, DoseRecord.status)
        .order_by(local_day_expr.asc())
    ).all()

    by_day: dict[date, dict[str, int]] = {}
    for local_day, status_val, count in grouped_rows:
        bucket = by_day.setdefault(
            local_day,
            {"pending": 0, "taken": 0, "skipped": 0, "unconfirmed": 0, "cancelled": 0},
        )
        bucket[status_val.value] = int(count)

    days = [CalendarDayCounts(date=day, **counts) for day, counts in sorted(by_day.items())]
    return DoseCalendarResponse(patient_id=patient.id, year=year, month=month, days=days)
