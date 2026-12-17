from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import Select, and_, exists, or_, select
from sqlalchemy.orm import Session

from app.models import CaregiverLink, PatientProfile, User
from app.models.accounts import LinkStatus, PatientStatus, UserRole


def accessible_profiles(user: User) -> Select[tuple[PatientProfile]]:
    if user.role == UserRole.PATIENT:
        return select(PatientProfile).where(
            PatientProfile.user_id == user.id, PatientProfile.status == PatientStatus.ACTIVE,
        )
    active_link = exists().where(
        CaregiverLink.patient_id == PatientProfile.id, CaregiverLink.caregiver_id == user.id,
        CaregiverLink.status == LinkStatus.ACTIVE,
    )
    invited_account = exists().where(
        User.id == PatientProfile.user_id, User.role == UserRole.PATIENT,
        User.email.is_(None), User.password_hash.is_(None),
    )
    pending_setup = and_(
        PatientProfile.created_by == user.id, PatientProfile.status == PatientStatus.PENDING,
        or_(PatientProfile.user_id.is_(None), invited_account),
    )
    return select(PatientProfile).where(
        PatientProfile.status != PatientStatus.ARCHIVED, or_(pending_setup, active_link),
    )


def require_patient_access(db: Session, user: User, patient_id: UUID, *, lock: bool = False) -> PatientProfile:
    query = accessible_profiles(user).where(PatientProfile.id == patient_id)
    patient = db.scalar(query)
    if patient is None:
        raise HTTPException(404, "Patient profile not found.")
    if lock:
        # Serialize ownership changes and re-evaluate access in a fresh statement after the lock.
        db.scalar(select(PatientProfile.id).where(PatientProfile.id == patient_id).with_for_update())
        patient = db.scalar(query.execution_options(populate_existing=True))
        if patient is None:
            raise HTTPException(404, "Patient profile not found.")
    return patient
