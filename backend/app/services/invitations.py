from datetime import UTC, datetime, timedelta
import re
import secrets

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.security import Actor, keyed_digest
from app.models import CaregiverLink, PatientInvitation, PatientProfile, User
from app.models.accounts import LinkStatus, PatientStatus, UserRole
from app.schemas.onboarding import InvitationAcceptance, InvitationLookup, InvitationSecret
from app.services.accounts import set_initial_credentials
from app.services.workspaces import invitation_status, invitation_summary


def invitation_account(db: Session, patient: PatientProfile) -> User | None:
    if patient.user_id is None:
        return None
    user = db.get(User, patient.user_id)
    if user is None or user.role != UserRole.PATIENT or user.email is not None or user.password_hash is not None:
        raise HTTPException(409, "Existing patient accounts require an authorized linking flow.")
    return user


def create_invitation(db: Session, settings: Settings, patient: PatientProfile, caregiver: User) -> InvitationSecret:
    if patient.status != PatientStatus.PENDING or patient.created_by != caregiver.id:
        raise HTTPException(409, "Only a pending profile you created can be invited.")
    invitation_account(db, patient)
    now = datetime.now(UTC)
    db.execute(update(PatientInvitation).where(
        PatientInvitation.patient_id == patient.id, PatientInvitation.used_at.is_(None),
        PatientInvitation.revoked_at.is_(None),
    ).values(revoked_at=now))
    for _ in range(32):
        token, code = secrets.token_urlsafe(32), f"{secrets.randbelow(1_000_000):06d}"
        statement = insert(PatientInvitation).values(
            patient_id=patient.id, caregiver_id=caregiver.id, created_at=now, expires_at=now + timedelta(hours=24),
            token_hash=keyed_digest(settings, "invitation:token", token),
            pairing_code_hash=keyed_digest(settings, "invitation:code", code),
        )
        invite = db.scalar(statement.on_conflict_do_nothing().returning(PatientInvitation))
        if invite is not None:
            return InvitationSecret(**invitation_summary(invite, now).model_dump(), token=token, code=code)
    raise HTTPException(503, "Could not allocate a pairing code. Try again.")


def find_invitation(db: Session, settings: Settings, token: str) -> PatientInvitation | None:
    if re.fullmatch(r"[0-9]{6}", token):
        column, key = PatientInvitation.pairing_code_hash, keyed_digest(settings, "invitation:code", token)
    elif re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        column, key = PatientInvitation.token_hash, keyed_digest(settings, "invitation:token", token)
    else:
        return None
    return db.scalar(select(PatientInvitation).where(column == key))


def lookup_invitation(db: Session, settings: Settings, token: str) -> InvitationLookup:
    invite = find_invitation(db, settings, token)
    status = invitation_status(invite, datetime.now(UTC))
    if status != "valid" or invite is None:
        return InvitationLookup(status=status)
    patient = db.get(PatientProfile, invite.patient_id)
    if patient is None or patient.status != PatientStatus.PENDING or patient.created_by != invite.caregiver_id:
        return InvitationLookup(status="invalid")
    return InvitationLookup(status="valid", caregiver=db.get(User, invite.caregiver_id).full_name)


def redeem_invitation(db: Session, settings: Settings, body: InvitationAcceptance, actor: Actor | None) -> User:
    invite = find_invitation(db, settings, body.token)
    if invite is None:
        raise HTTPException(404, {"status": "invalid"})

    # Invitation creation, revocation, and acceptance all lock the profile before changing an invitation.
    patient = db.scalar(
        select(PatientProfile).where(PatientProfile.id == invite.patient_id).with_for_update()
    )
    db.refresh(invite, with_for_update=True)
    now = datetime.now(UTC)
    status = invitation_status(invite, now)
    if status != "valid":
        raise HTTPException({"expired": 410, "used": 409, "invalid": 404}[status], {"status": status})
    if patient.status != PatientStatus.PENDING or patient.created_by != invite.caregiver_id:
        raise HTTPException(404, {"status": "invalid"})
    if actor is not None:
        raise HTTPException(409, "Sign out before joining as a new patient. Existing accounts require an authorized linking flow.")
    user = invitation_account(db, patient)
    if user is None:
        user = User(full_name=patient.full_name, role=UserRole.PATIENT)
        db.add(user)
    set_initial_credentials(db, user, body)
    if patient.user_id is None:
        patient.user_id = user.id
    patient.status = PatientStatus.ACTIVE
    invite.used_at = now
    db.add(CaregiverLink(
        patient_id=patient.id, caregiver_id=invite.caregiver_id, status=LinkStatus.ACTIVE, accepted_at=now,
    ))
    db.execute(update(PatientInvitation).where(
        PatientInvitation.patient_id == patient.id, PatientInvitation.id != invite.id,
        PatientInvitation.used_at.is_(None), PatientInvitation.revoked_at.is_(None),
    ).values(revoked_at=now))
    db.flush()
    return user
