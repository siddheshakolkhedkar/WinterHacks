from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.security import Actor, read_actor, require_csrf
from app.database import get_db
from app.models import PatientProfile
from app.models.accounts import UserRole
from app.services.patient_access import require_patient_access

Db = Annotated[Session, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_settings)]


def optional_actor(request: Request, db: Db, settings: AppSettings) -> Actor | None:
    return read_actor(request, db, settings)


OptionalActor = Annotated[Actor | None, Depends(optional_actor)]


def authenticated(actor: OptionalActor) -> Actor:
    if actor is None:
        raise HTTPException(401, "Sign in required.")
    return actor


Authenticated = Annotated[Actor, Depends(authenticated)]


def protected_write(request: Request, settings: AppSettings, actor: Authenticated) -> Actor:
    require_csrf(request, settings, actor)
    return actor


def caregiver(actor: Authenticated) -> Actor:
    if actor.user.role != UserRole.CAREGIVER:
        raise HTTPException(403, "Caregiver access required.")
    return actor


Caregiver = Annotated[Actor, Depends(caregiver)]


def caregiver_write(request: Request, settings: AppSettings, actor: Caregiver) -> Actor:
    require_csrf(request, settings, actor)
    return actor


CaregiverWrite = Annotated[Actor, Depends(caregiver_write)]
ProtectedWrite = Annotated[Actor, Depends(protected_write)]


def caregiver_patient_write(id: UUID, db: Db, actor: CaregiverWrite) -> PatientProfile:
    return require_patient_access(db, actor.user, id, lock=True)


CaregiverPatientWrite = Annotated[PatientProfile, Depends(caregiver_patient_write)]
