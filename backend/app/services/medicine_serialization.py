from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import MedicationSchedule, Medicine, MedicineImage
from app.schemas.medicines import ImageRead, MedicineRead, ScheduleRead, decimal_text
from app.services.reference_storage import ReferenceStorage, get_reference_storage


def image_read(image: MedicineImage, storage: ReferenceStorage, *, tolerate_storage_failure: bool = False) -> ImageRead:
    url = None
    if image.confirmed_at is not None:
        try:
            url = storage.presign(image.storage_key)
        except HTTPException as exc:
            if not tolerate_storage_failure or exc.status_code != 503:
                raise
    return ImageRead(
        id=image.id, medicine_id=image.medicine_id, image_type=image.image_type, is_primary=image.is_primary,
        confirmed_at=image.confirmed_at, created_at=image.created_at, url=url,
    )


def medicine_reads(db: Session, medicines: Sequence[Medicine]) -> list[MedicineRead]:
    if not medicines:
        return []
    ids = [medicine.id for medicine in medicines]
    schedules = defaultdict(list)
    for schedule in db.scalars(select(MedicationSchedule).where(MedicationSchedule.medicine_id.in_(ids))
                               .order_by(MedicationSchedule.scheduled_time, MedicationSchedule.start_date, MedicationSchedule.id)):
        schedules[schedule.medicine_id].append(ScheduleRead.model_validate(schedule))
    photos = defaultdict(list)
    storage = get_reference_storage()
    for photo in db.scalars(select(MedicineImage).where(MedicineImage.medicine_id.in_(ids))
                            .order_by(MedicineImage.is_primary.desc(), MedicineImage.created_at, MedicineImage.id)):
        photos[photo.medicine_id].append(image_read(photo, storage, tolerate_storage_failure=True))
    today = datetime.now(ZoneInfo(get_settings().app_timezone)).date()
    result = []
    for medicine in medicines:
        ingredients = medicine.ingredients or []
        strength = " + ".join(
            " ".join(str(value) for value in (entry.get("strength"), entry.get("unit")) if value is not None)
            for entry in ingredients if entry.get("strength") is not None
        )
        release = " / ".join(dict.fromkeys(entry["release_type"] for entry in ingredients if entry.get("release_type")))
        rows = schedules[medicine.id]
        daily = [row for row in rows if medicine.is_active and row.is_active and row.start_date <= today
                 and (row.end_date is None or row.end_date >= today)]
        images = photos[medicine.id]
        result.append(MedicineRead(
            id=medicine.id, patient_id=medicine.patient_id, prescription_id=medicine.prescription_id,
            brand_name=medicine.brand_name, generic_label=medicine.generic_label, composition_text=medicine.composition_text,
            ingredients=ingredients, formulation=medicine.formulation, manufacturer=medicine.manufacturer,
            stock_quantity=medicine.stock_quantity, stock_unit=medicine.stock_unit, low_stock_threshold=medicine.low_stock_threshold,
            confirmed_by=medicine.confirmed_by, confirmed_at=medicine.confirmed_at,
            identity_status="confirmed" if medicine.confirmed_at else "unconfirmed",
            is_active=medicine.is_active, images=images, daily_schedules=rows,
            name=medicine.brand_name or medicine.generic_label or next(
                (entry.get("name") or entry["salt"] for entry in ingredients if entry.get("name") or entry.get("salt")),
                medicine.composition_text or "Unnamed medicine",
            ),
            form=medicine.formulation or "", release=release, display_strength=strength,
            stock=decimal_text(medicine.stock_quantity) if medicine.stock_quantity is not None else "",
            times=[row.scheduled_time.strftime("%H:%M") for row in daily],
            quantity=decimal_text(daily[0].dose_quantity) if daily else "",
            archived=not medicine.is_active, photo=next((photo.url for photo in images if photo.url), ""),
        ))
    return result


def patient_medicine_reads(db: Session, patient_id: UUID, *, include_archived: bool = True) -> list[MedicineRead]:
    query = select(Medicine).where(Medicine.patient_id == patient_id)
    if not include_archived:
        query = query.where(Medicine.is_active.is_(True))
    return medicine_reads(db, db.scalars(query.order_by(Medicine.created_at, Medicine.id)).all())
