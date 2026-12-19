from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import DoseRecord, MedicationSchedule, Medicine, MedicineImage, Notification, PatientProfile, Prescription, User
from app.models.notifications import NotificationStatus, NotificationType
from app.schemas.medicines import MedicineCreate, MedicineFields
from app.services.patient_access import accessible_profiles, require_patient_access
from app.services.schedule_reconciliation import discontinue_schedule, reconcile_edited_schedule

IDENTITY_FIELDS = {"brand_name", "generic_label", "composition_text", "ingredients", "formulation", "manufacturer"}
REQUIRED_SCHEDULE_FIELDS = {"scheduled_time", "dose_quantity", "dose_unit", "start_date"}


def catalog_patient(db: Session, user: User, patient_id: UUID | None, *, write: bool = False) -> PatientProfile | None:
    if patient_id is None:
        patient_id = db.scalar(accessible_profiles(user).with_only_columns(PatientProfile.id)
                               .order_by(PatientProfile.created_at.desc(), PatientProfile.id).limit(1))
    if patient_id is None:
        if write:
            raise HTTPException(404, "Patient profile not found.")
        return None
    return require_patient_access(db, user, patient_id, lock=write)


def get_medicine(db: Session, user: User, medicine_id: UUID, *, write: bool = False) -> Medicine:
    patient_id = db.scalar(select(Medicine.patient_id).where(
        Medicine.id == medicine_id, Medicine.patient_id.in_(accessible_profiles(user).with_only_columns(PatientProfile.id)),
    ))
    if patient_id is None:
        raise HTTPException(404, "Medicine not found.")
    catalog_patient(db, user, patient_id, write=write)
    # Keep write serialization while allowing the scheduler's foreign-key checks.
    return db.get(Medicine, medicine_id, with_for_update={"key_share": True} if write else None, populate_existing=write)


def active_medicine(medicine: Medicine) -> None:
    if not medicine.is_active:
        raise HTTPException(409, "This medicine has been discontinued.")


def select_primary_image(db: Session, medicine: Medicine, image_id: UUID | None) -> None:
    if image_id is not None:
        photo = db.scalar(select(MedicineImage).where(
            MedicineImage.id == image_id, MedicineImage.medicine_id == medicine.id,
            MedicineImage.confirmed_at.is_not(None),
        ))
        if not photo:
            raise HTTPException(404, "Confirmed reference photo not found.")
    db.execute(update(MedicineImage).where(
        MedicineImage.medicine_id == medicine.id, MedicineImage.is_primary.is_(True),
    ).values(is_primary=False))
    if image_id is not None:
        photo.is_primary = True


def has_manual_identity(medicine: Medicine) -> bool:
    return bool((medicine.brand_name or medicine.generic_label) and
                any(item.get("strength") for item in medicine.ingredients or []))


def save_identity(db: Session, medicine: Medicine, body: MedicineFields, user: User) -> None:
    require_minimum = isinstance(body, MedicineCreate) or has_manual_identity(medicine)
    changes = body.model_dump(exclude_unset=True, exclude={"patient_id", "confirm_identity", "primary_image_id"})
    if body.ingredients is not None:
        changes["ingredients"] = [ingredient.model_dump(mode="json", exclude_none=True) for ingredient in body.ingredients]
    prescription_id = changes.get("prescription_id")
    if prescription_id is not None and db.scalar(select(Prescription.id).where(
        Prescription.id == prescription_id, Prescription.patient_id == medicine.patient_id,
    )) is None:
        raise HTTPException(404, "Prescription not found.")
    changed_identity = any(
        key in IDENTITY_FIELDS and getattr(medicine, key) != value for key, value in changes.items()
    )
    if changed_identity and medicine.id is not None and db.scalar(
        select(DoseRecord.id).join(MedicationSchedule, MedicationSchedule.id == DoseRecord.schedule_id)
        .where(MedicationSchedule.medicine_id == medicine.id).limit(1)
    ) is not None:
        raise HTTPException(409, "This medicine has recorded doses. Register a replacement to change its identity.")
    for key, value in changes.items():
        setattr(medicine, key, value)
    ingredients = medicine.ingredients or []
    if require_minimum and not has_manual_identity(medicine):
        raise HTTPException(422, "Enter a medicine name and strength.")
    if not (medicine.brand_name or medicine.generic_label or medicine.composition_text
            or any(item.get("name") or item.get("salt") for item in ingredients)):
        raise HTTPException(422, "Provide a medicine name, composition, or named ingredient.")
    if changed_identity:
        medicine.confirmed_at = medicine.confirmed_by = None
    if body.confirm_identity:
        if not ((medicine.brand_name or medicine.generic_label) and medicine.formulation and ingredients
                and all((item.get("name") or item.get("salt")) and item.get("strength") and item.get("unit")
                        for item in ingredients)):
            raise HTTPException(422, "To confirm identity, provide a name, formulation, and ingredient strengths and units.")
        medicine.confirmed_by = user.id
        medicine.confirmed_at = datetime.now(UTC)


def discontinue_medicine(db: Session, medicine: Medicine) -> None:
    medicine.is_active = False
    schedules = db.scalars(select(MedicationSchedule).where(MedicationSchedule.medicine_id == medicine.id)
                           .order_by(MedicationSchedule.id).with_for_update()).all()
    for schedule in schedules:
        discontinue_schedule(db, schedule)
    db.execute(update(Notification).where(Notification.medicine_id == medicine.id,
        Notification.status == NotificationStatus.PENDING,
        Notification.type.in_((NotificationType.LOW_STOCK_ALERT, NotificationType.WINTER_LOW_STOCK_ALERT)),
    ).values(status=NotificationStatus.CANCELLED))


def get_schedule(db: Session, user: User, schedule_id: UUID, *, write: bool = False) -> MedicationSchedule:
    medicine_id = db.scalar(
        select(MedicationSchedule.medicine_id).join(Medicine).where(
            MedicationSchedule.id == schedule_id,
            Medicine.patient_id.in_(accessible_profiles(user).with_only_columns(PatientProfile.id)),
        )
    )
    if medicine_id is None:
        raise HTTPException(404, "Schedule not found.")
    get_medicine(db, user, medicine_id, write=write)
    return db.get(MedicationSchedule, schedule_id, with_for_update=write, populate_existing=write)


def save_schedule(db: Session, schedule: MedicationSchedule, changes: dict) -> None:
    if any(key in REQUIRED_SCHEDULE_FIELDS and value is None for key, value in changes.items()):
        raise HTTPException(422, "Schedule time, quantity, unit and start date are required.")
    changed = {key for key, value in changes.items() if getattr(schedule, key) != value}
    for key, value in changes.items():
        setattr(schedule, key, value)
    if schedule.end_date is not None and schedule.end_date < schedule.start_date:
        raise HTTPException(422, "Schedule end date must be on or after the start date.")
    duplicate = select(MedicationSchedule.id).where(
        MedicationSchedule.medicine_id == schedule.medicine_id, MedicationSchedule.is_active.is_(True),
        MedicationSchedule.scheduled_time == schedule.scheduled_time,
        (MedicationSchedule.end_date.is_(None) | (MedicationSchedule.end_date >= schedule.start_date)),
    )
    if schedule.end_date is not None:
        duplicate = duplicate.where(MedicationSchedule.start_date <= schedule.end_date)
    if schedule.id is not None:
        duplicate = duplicate.where(MedicationSchedule.id != schedule.id)
    if db.scalar(duplicate.limit(1)) is not None:
        raise HTTPException(409, "An active schedule already uses this time during the selected dates.")
    if schedule.id is not None and changed:
        now = datetime.now(UTC)
        schedule.effective_from = now
        db.flush()
        reconcile_edited_schedule(db, schedule, changed, now)
