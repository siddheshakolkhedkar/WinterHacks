from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import delete, select

from app.api.dependencies import (
    AppSettings, Authenticated, Caregiver, CaregiverPatientWrite, CaregiverWrite, Db, OptionalActor,
    ProtectedWrite,
)
from app.core.security import clear_session, issue_session, jwt_key, require_csrf, require_json, require_trusted_origin, revoke_session
from app.models import AuthSession, CaregiverLink, PatientInvitation, PatientProfile, User
from app.models.accounts import LinkStatus, PatientStatus, UserRole
from app.schemas.onboarding import (
    Credentials, CredentialSetup, Identity, InvitationAcceptance, InvitationCreated, InvitationCredential, InvitationLookup,
    PatientCreate, PatientList, PatientPatch, Workspace,
)
from app.services.accounts import login, register, set_initial_credentials
from app.services.invitations import create_invitation, lookup_invitation, redeem_invitation
from app.services.patient_access import require_patient_access
from app.services.rate_limits import enforce_limits
from app.services.workspaces import caregiver_patients, identity, workspace

router = APIRouter(tags=["authentication and onboarding"])


@router.post("/sessions")
def create_session(
    body: Credentials, request: Request, response: Response, db: Db, settings: AppSettings, actor: OptionalActor,
) -> Workspace:
    require_trusted_origin(request, settings)
    require_json(request)
    jwt_key(settings)
    if actor is not None:
        require_csrf(request, settings, actor)
    enforce_limits(db, settings, request, "sessions", client_limit=30, window_seconds=300)
    user = register(db, body) if body.mode == "register" else login(db, body)
    if actor is not None:
        revoke_session(db, actor)
    issue_session(db, response, settings, user)
    result = workspace(db, user)
    db.commit()
    return result


@router.post("/sessions/sign-out")
def sign_out(request: Request, response: Response, db: Db, settings: AppSettings, actor: OptionalActor) -> Workspace:
    require_trusted_origin(request, settings)
    if actor is not None:
        require_csrf(request, settings, actor)
        revoke_session(db, actor)
        db.commit()
    clear_session(response, settings)
    return Workspace()


@router.get("/auth/me")
def me(actor: Authenticated) -> Identity:
    return identity(actor.user)


@router.post("/auth/credentials")
def setup_credentials(
    body: CredentialSetup, request: Request, response: Response, db: Db, settings: AppSettings, actor: ProtectedWrite,
) -> Workspace:
    require_json(request)
    if actor.user.role != UserRole.PATIENT:
        raise HTTPException(403, "Patient access required.")
    enforce_limits(db, settings, request, "credential-setup", client_limit=10, window_seconds=300)
    user_id = actor.user.id
    patient_id = db.scalar(select(PatientProfile.id).where(
        PatientProfile.user_id == user_id, PatientProfile.status == PatientStatus.ACTIVE,
    ).with_for_update())
    if patient_id is None:
        raise HTTPException(404, "Patient profile not found.")
    user = db.scalar(select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True))
    if db.scalar(select(AuthSession.id).where(
        AuthSession.id == actor.session_id, AuthSession.user_id == user_id,
        AuthSession.expires_at > datetime.now(UTC),
    ).with_for_update()) is None:
        raise HTTPException(401, "Sign in required.")
    set_initial_credentials(db, user, body)
    db.execute(delete(AuthSession).where(AuthSession.user_id == user_id))
    issue_session(db, response, settings, user)
    result = workspace(db, user, patient_id)
    db.commit()
    return result


@router.get("/workspace")
def get_workspace(db: Db, actor: OptionalActor, patient_id: UUID | None = None) -> Workspace:
    return workspace(db, actor.user if actor else None, patient_id)


@router.post("/caregiver/patients", status_code=201)
def create_patient(body: PatientCreate, db: Db, actor: CaregiverWrite) -> Workspace:
    patient = PatientProfile(
        full_name=body.name, city=body.city, preferred_language=body.language,
        created_by=actor.user.id, status=PatientStatus.PENDING,
    )
    db.add(patient)
    db.flush()
    result = workspace(db, actor.user, patient.id)
    db.commit()
    return result


@router.get("/caregiver/patients")
def list_patients(db: Db, actor: Caregiver) -> PatientList:
    return PatientList(patients=caregiver_patients(db, actor.user))


@router.patch("/caregiver/patients/{id}")
def update_patient(body: PatientPatch, db: Db, actor: CaregiverWrite, patient: CaregiverPatientWrite) -> Workspace:
    changes = body.model_dump(exclude_unset=True)
    if not changes or any(value is None for value in changes.values()):
        raise HTTPException(422, "Provide at least one non-empty profile field.")
    columns = {"name": "full_name", "city": "city", "language": "preferred_language"}
    for key, value in changes.items():
        setattr(patient, columns[key], value)
    db.flush()
    result = workspace(db, actor.user, patient.id)
    db.commit()
    return result


@router.post("/caregiver/patients/{id}/invite", status_code=201)
def invite_patient(
    db: Db, settings: AppSettings, actor: CaregiverWrite, patient: CaregiverPatientWrite,
) -> InvitationCreated:
    invite = create_invitation(db, settings, patient, actor.user)
    result = InvitationCreated(invitation=invite, workspace=workspace(db, actor.user, patient.id))
    db.commit()
    return result


@router.post("/invitations/lookup", response_model_exclude_none=True)
def lookup(body: InvitationCredential, request: Request, db: Db, settings: AppSettings) -> InvitationLookup:
    require_trusted_origin(request, settings)
    require_json(request)
    enforce_limits(db, settings, request, "invitation", client_limit=20, window_seconds=300, global_limit=600)
    return lookup_invitation(db, settings, body.token)


@router.post("/invitations/accept")
def accept(
    body: InvitationAcceptance, request: Request, response: Response, db: Db,
    settings: AppSettings, actor: OptionalActor,
) -> Workspace:
    require_trusted_origin(request, settings)
    require_json(request)
    if actor is not None:
        require_csrf(request, settings, actor)
    enforce_limits(db, settings, request, "invitation", client_limit=20, window_seconds=300, global_limit=600)
    user = redeem_invitation(db, settings, body, actor)
    issue_session(db, response, settings, user)
    result = workspace(db, user)
    db.commit()
    return result


@router.delete("/caregiver/invitations/{id}")
def revoke_invitation(id: UUID, db: Db, actor: CaregiverWrite) -> Workspace:
    invite = db.scalar(select(PatientInvitation).where(
        PatientInvitation.id == id, PatientInvitation.caregiver_id == actor.user.id,
    ))
    if invite is None:
        raise HTTPException(404, "Invitation not found.")
    patient = require_patient_access(db, actor.user, invite.patient_id, lock=True)
    db.refresh(invite, with_for_update=True)
    if invite.used_at is not None:
        raise HTTPException(409, "Invitation has already been used.")
    if invite.revoked_at is None:
        invite.revoked_at = datetime.now(UTC)
        db.flush()
    result = workspace(db, actor.user, patient.id)
    db.commit()
    return result


@router.delete("/caregiver/links/{id}")
def unlink_patient(id: UUID, db: Db, actor: ProtectedWrite) -> Workspace:
    query = select(CaregiverLink).join(PatientProfile, CaregiverLink.patient_id == PatientProfile.id).where(
        CaregiverLink.id == id,
    )
    if actor.user.role == UserRole.CAREGIVER:
        query = query.where(CaregiverLink.caregiver_id == actor.user.id)
    else:
        query = query.where(PatientProfile.user_id == actor.user.id)
    link = db.scalar(query)
    if link is None:
        raise HTTPException(404, "Caregiver link not found.")
    db.scalar(select(PatientProfile.id).where(PatientProfile.id == link.patient_id).with_for_update())
    db.refresh(link, with_for_update=True)
    if link.status == LinkStatus.ACTIVE:
        link.status = LinkStatus.REVOKED
        db.flush()
    result = workspace(db, actor.user)
    db.commit()
    return result
