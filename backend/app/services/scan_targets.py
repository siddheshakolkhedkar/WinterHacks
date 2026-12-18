from dataclasses import dataclass
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import DoseRecord, MedicationSchedule, Medicine, PatientProfile, User
from app.services.patient_access import accessible_profiles, require_patient_access

IDENTITY_FIELDS = ("brand_name", "generic_label", "composition_text", "ingredients", "formulation", "manufacturer")


@dataclass(frozen=True)
class ScanTarget:
    identity: dict
    confirmed: bool


def resolve_target(
    db: Session, user: User, medicine_id: UUID | None, dose_id: UUID | None, *, lock: bool = False,
) -> ScanTarget:
    if (medicine_id is None) == (dose_id is None):
        raise HTTPException(422, "Supply exactly one medicine_id or dose_record_id.")
    allowed_patients = accessible_profiles(user).with_only_columns(PatientProfile.id)
    dose = None
    if dose_id is not None:
        result = db.execute(
            select(DoseRecord, Medicine)
            .join(MedicationSchedule, MedicationSchedule.id == DoseRecord.schedule_id)
            .join(Medicine, Medicine.id == MedicationSchedule.medicine_id)
            .where(DoseRecord.id == dose_id, Medicine.patient_id.in_(allowed_patients))
        ).one_or_none()
        if result is None:
            raise HTTPException(404, "Scan target not found.")
        dose, medicine = result
    else:
        medicine = db.scalar(select(Medicine).where(Medicine.id == medicine_id, Medicine.patient_id.in_(allowed_patients)))
        if medicine is None:
            raise HTTPException(404, "Scan target not found.")

    if lock:
        require_patient_access(db, user, medicine.patient_id, lock=True)
        db.refresh(medicine, with_for_update=True)
    registered = {field: getattr(medicine, field) for field in IDENTITY_FIELDS}
    confirmed = medicine.confirmed_at is not None and medicine.confirmed_by is not None
    if dose is None:
        return ScanTarget(registered, confirmed)

    snapshot = {field: dose.medicine_identity_snapshot.get(field) for field in IDENTITY_FIELDS}
    # Existing snapshots do not store confirmation provenance. Only reuse current confirmation for identical identity.
    return ScanTarget(snapshot, confirmed and snapshot == registered)
