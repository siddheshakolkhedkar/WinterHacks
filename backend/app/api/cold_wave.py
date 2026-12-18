from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import AppSettings, Authenticated, Db, ProtectedWrite
from app.models import CaregiverLink, PatientProfile, User
from app.models.accounts import LinkStatus, PatientStatus, UserRole
from app.schemas.cold_wave import ColdWaveStatusResponse
from app.services.cold_wave import (
    activate_simulated_cold_wave, deactivate_simulated_cold_wave, get_cold_wave_status,
)
from app.services.patient_access import accessible_profiles, require_patient_access

router = APIRouter(prefix="/cold-wave", tags=["cold wave care"])


def _resolve_patient_for_read(db: Session, user: User, patient_id: UUID | None) -> PatientProfile:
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


def _resolve_patient_for_manage(db: Session, user: User, patient_id: UUID | None) -> PatientProfile:
    if user.role == UserRole.PATIENT:
        patient = db.scalar(
            select(PatientProfile).where(
                PatientProfile.user_id == user.id,
                PatientProfile.status == PatientStatus.ACTIVE,
            )
        )
        if patient is None or (patient_id is not None and patient.id != patient_id):
            raise HTTPException(404, "Patient profile not found.")
        return patient

    patient = _resolve_patient_for_read(db, user, patient_id)
    active_link = db.scalar(
        select(CaregiverLink.id).where(
            CaregiverLink.patient_id == patient.id,
            CaregiverLink.caregiver_id == user.id,
            CaregiverLink.status == LinkStatus.ACTIVE,
        )
    )
    if active_link is None:
        raise HTTPException(403, "An active caregiver link is required to manage Cold Wave Care.")
    return patient


@router.get("/status")
def cold_wave_status(
    db: Db,
    actor: Authenticated,
    settings: AppSettings,
    patient_id: UUID | None = None,
) -> ColdWaveStatusResponse:
    patient = _resolve_patient_for_read(db, actor.user, patient_id)
    return get_cold_wave_status(db, patient.id, demo_mode=settings.demo_mode)


@router.post("/simulate")
def simulate_cold_wave(
    db: Db,
    actor: ProtectedWrite,
    settings: AppSettings,
    patient_id: UUID | None = None,
) -> ColdWaveStatusResponse:
    patient = _resolve_patient_for_manage(db, actor.user, patient_id)
    result = activate_simulated_cold_wave(
        db,
        patient.id,
        activated_by=actor.user.id,
        demo_mode=settings.demo_mode,
    )
    db.commit()
    return result


@router.post("/deactivate")
def deactivate_cold_wave(
    db: Db,
    actor: ProtectedWrite,
    settings: AppSettings,
    patient_id: UUID | None = None,
) -> ColdWaveStatusResponse:
    patient = _resolve_patient_for_manage(db, actor.user, patient_id)
    result = deactivate_simulated_cold_wave(db, patient.id, demo_mode=settings.demo_mode)
    db.commit()
    return result
