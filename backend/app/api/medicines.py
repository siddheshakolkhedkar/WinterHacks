from datetime import UTC, datetime
import logging
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.api.dependencies import Authenticated, Db, ProtectedWrite
from app.models import Medicine, MedicineImage
from app.models.medicines import MedicineImageType
from app.schemas.medicines import ImageRead, MedicineCreate, MedicinePatch, MedicineRead, StockPatch
from app.services.medicine_catalog import (
    active_medicine, catalog_patient, discontinue_medicine, get_medicine, save_identity, select_primary_image,
)
from app.services.medicine_serialization import image_read, medicine_reads, patient_medicine_reads
from app.services.reference_storage import MAX_UPLOAD_BYTES, ReferenceStorage, get_reference_storage, read_reference_image

router = APIRouter(prefix="/medicines", tags=["medicines"])
Storage = Annotated[ReferenceStorage, Depends(get_reference_storage)]
logger = logging.getLogger(__name__)


@router.post("", status_code=201)
def create_medicine(body: MedicineCreate, db: Db, actor: ProtectedWrite) -> MedicineRead:
    patient = catalog_patient(db, actor.user, body.patient_id, write=True)
    medicine = Medicine(patient_id=patient.id)
    save_identity(db, medicine, body, actor.user)
    db.add(medicine)
    db.flush()
    result = medicine_reads(db, [medicine])[0]
    db.commit()
    return result


@router.get("")
def list_medicines(
    db: Db, actor: Authenticated, patient_id: UUID | None = None, include_archived: bool = True,
) -> list[MedicineRead]:
    patient = catalog_patient(db, actor.user, patient_id)
    return patient_medicine_reads(db, patient.id, include_archived=include_archived) if patient else []


@router.get("/{id}")
def read_medicine(id: UUID, db: Db, actor: Authenticated) -> MedicineRead:
    return medicine_reads(db, [get_medicine(db, actor.user, id)])[0]


@router.patch("/{id}")
def patch_medicine(id: UUID, body: MedicinePatch, db: Db, actor: ProtectedWrite) -> MedicineRead:
    medicine = get_medicine(db, actor.user, id, write=True)
    active_medicine(medicine)
    save_identity(db, medicine, body, actor.user)
    if "primary_image_id" in body.model_fields_set:
        select_primary_image(db, medicine, body.primary_image_id)
    db.flush()
    result = medicine_reads(db, [medicine])[0]
    db.commit()
    return result


@router.patch("/{id}/stock")
def patch_stock(id: UUID, body: StockPatch, db: Db, actor: ProtectedWrite) -> MedicineRead:
    medicine = get_medicine(db, actor.user, id, write=True)
    active_medicine(medicine)
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(medicine, key, value)
    db.flush()
    result = medicine_reads(db, [medicine])[0]
    db.commit()
    return result


@router.delete("/{id}")
def archive_medicine(id: UUID, db: Db, actor: ProtectedWrite) -> MedicineRead:
    medicine = get_medicine(db, actor.user, id, write=True)
    discontinue_medicine(db, medicine)
    db.flush()
    result = medicine_reads(db, [medicine])[0]
    db.commit()
    return result


@router.post("/{id}/images", status_code=201)
def upload_image(
    id: UUID, db: Db, actor: ProtectedWrite, storage: Storage,
    file: Annotated[UploadFile, File()], image_type: Annotated[MedicineImageType, Form()],
    confirm_reference: Annotated[bool, Form()], is_primary: Annotated[bool, Form()] = False,
) -> ImageRead:
    medicine = get_medicine(db, actor.user, id, write=True)
    active_medicine(medicine)
    if not confirm_reference:
        raise HTTPException(422, "Confirm that this photo depicts the medicine packaging.")
    if file.size is not None and file.size > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Reference photos must be 5 MB or smaller.")
    image = read_reference_image(file.file, file.content_type)
    image_id = uuid4()
    key = storage.key(medicine.patient_id, medicine.id, image_id, image.extension)
    storage.upload(key, image)
    try:
        if is_primary:
            select_primary_image(db, medicine, None)
        photo = MedicineImage(
            id=image_id, medicine_id=medicine.id, storage_key=key, image_type=image_type,
            uploaded_by=actor.user.id, confirmed_at=datetime.now(UTC), is_primary=is_primary,
        )
        db.add(photo)
        db.flush()
        result = image_read(photo, storage)
        db.commit()
    except Exception as exc:
        try:
            db.rollback()
        finally:
            try:
                storage.delete(key)
            except HTTPException:
                logger.error("Reference photo cleanup failed after an upload transaction error.")
        if isinstance(exc, SQLAlchemyError):
            raise HTTPException(503, "Could not save the reference photo.") from None
        raise
    return result


@router.get("/{id}/images")
def list_images(id: UUID, db: Db, actor: Authenticated, storage: Storage) -> list[ImageRead]:
    medicine = get_medicine(db, actor.user, id)
    photos = db.scalars(select(MedicineImage).where(MedicineImage.medicine_id == medicine.id)
                        .order_by(MedicineImage.is_primary.desc(), MedicineImage.created_at, MedicineImage.id))
    return [image_read(photo, storage) for photo in photos]


@router.delete("/{id}/images/{image_id}", status_code=204)
def delete_image(id: UUID, image_id: UUID, db: Db, actor: ProtectedWrite, storage: Storage) -> Response:
    medicine = get_medicine(db, actor.user, id, write=True)
    photo = db.scalar(select(MedicineImage).where(MedicineImage.id == image_id, MedicineImage.medicine_id == medicine.id))
    if photo is None:
        raise HTTPException(404, "Reference photo not found.")
    db.delete(photo)
    db.flush()
    storage.delete(photo.storage_key)
    db.commit()
    return Response(status_code=204)
