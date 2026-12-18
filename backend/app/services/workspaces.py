from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CaregiverLink, PatientInvitation, PatientProfile, User
from app.models.accounts import LinkStatus, PatientStatus, UserRole
from app.schemas.onboarding import (
    CaregiverSummary, Identity, InvitationSummary, InviteStatus, PatientSummary, Preferences, Workspace,
)
from app.services.patient_access import accessible_profiles, require_patient_access
from app.services.medicine_serialization import patient_medicine_reads


def identity(user: User) -> Identity:
    return Identity(id=user.id, name=user.full_name, role=user.role)


def invitation_status(invite: PatientInvitation | None, now: datetime) -> InviteStatus:
    if invite is None or invite.revoked_at is not None:
        return "invalid"
    if invite.used_at is not None:
        return "used"
    if invite.expires_at <= now:
        return "expired"
    return "valid"


def invitation_summary(invite: PatientInvitation, now: datetime) -> InvitationSummary:
    return InvitationSummary(
        id=invite.id, expires=int(invite.expires_at.timestamp() * 1000),
        used=invite.used_at is not None or invite.revoked_at is not None,
        status=invitation_status(invite, now),
    )


def patient_summary(patient: PatientProfile, link: CaregiverLink | None, unlinked: bool = False) -> PatientSummary:
    return PatientSummary(
        id=patient.id, name=patient.full_name, city=patient.city or "", language=patient.preferred_language,
        status=patient.status, linked=link is not None, linkId=link.id if link else None, unlinked=unlinked,
    )


def caregiver_patients(db: Session, user: User) -> list[PatientSummary]:
    profiles = db.scalars(accessible_profiles(user).order_by(PatientProfile.created_at.desc(), PatientProfile.id)).all()
    if not profiles:
        return []
    links = db.scalars(select(CaregiverLink).where(
        CaregiverLink.patient_id.in_([patient.id for patient in profiles]),
        CaregiverLink.caregiver_id == user.id, CaregiverLink.status == LinkStatus.ACTIVE,
    ))
    by_patient = {link.patient_id: link for link in links}
    return [patient_summary(patient, by_patient.get(patient.id)) for patient in profiles]


def workspace(db: Session, user: User | None = None, patient_id: UUID | None = None) -> Workspace:
    if user is None:
        if patient_id is not None:
            raise HTTPException(401, "Sign in required.")
        return Workspace()

    result = Workspace(session=identity(user))
    patient = (
        require_patient_access(db, user, patient_id) if patient_id is not None else
        db.scalar(accessible_profiles(user).order_by(PatientProfile.created_at.desc(), PatientProfile.id).limit(1))
    )
    if user.role == UserRole.CAREGIVER:
        result.caregiver = CaregiverSummary(id=user.id, name=user.full_name)
    if patient is None:
        return result

    link = db.scalar(select(CaregiverLink).where(
        CaregiverLink.patient_id == patient.id, CaregiverLink.status == LinkStatus.ACTIVE,
    ))
    pending_setup = patient.status == PatientStatus.PENDING and patient.created_by == user.id
    if user.role == UserRole.CAREGIVER and (link.caregiver_id != user.id if link else not pending_setup):
        if patient_id is not None:
            raise HTTPException(404, "Patient profile not found.")
        return result
    unlinked = link is None and db.scalar(select(CaregiverLink.id).where(
        CaregiverLink.patient_id == patient.id, CaregiverLink.status == LinkStatus.REVOKED,
    ).limit(1)) is not None
    result.patient = patient_summary(patient, link, unlinked)
    result.medicines = patient_medicine_reads(db, patient.id)
    result.preferences = Preferences(language=patient.preferred_language)
    result.updated = patient.updated_at
    if user.role == UserRole.PATIENT and link:
        linked_caregiver = db.get(User, link.caregiver_id)
        result.caregiver = CaregiverSummary(id=linked_caregiver.id, name=linked_caregiver.full_name)
    if user.role == UserRole.CAREGIVER:
        now = datetime.now(UTC)
        invites = db.scalars(select(PatientInvitation).where(
            PatientInvitation.patient_id == patient.id, PatientInvitation.caregiver_id == user.id,
        ).order_by(PatientInvitation.created_at, PatientInvitation.id))
        result.invitations = [invitation_summary(invite, now) for invite in invites]
    return result
