import re
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, field_validator

from app.models.accounts import PatientStatus, PreferredLanguage, UserRole
from app.models.care import ColdWaveSource
from app.schemas.medicines import MedicineRead

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
InviteStatus = Literal["valid", "invalid", "expired", "used"]


class RequestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EmailPassword(RequestBody):
    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=254)]
    password: SecretStr = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        local, separator, domain = value.rpartition("@")
        labels = domain.split(".")
        if (
            not separator or not 1 <= len(local) <= 64
            or not re.fullmatch(r"[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+", local)
            or local.startswith(".") or local.endswith(".") or ".." in local
            or len(labels) < 2
            or any(not re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", part) for part in labels)
        ):
            raise ValueError("Invalid email address.")
        return value.lower()


class Credentials(EmailPassword):
    role: UserRole
    mode: Literal["register", "login"]
    name: Name | None = None


class CredentialSetup(EmailPassword):
    password_confirmation: SecretStr = Field(min_length=1, max_length=128)


class PatientCreate(RequestBody):
    name: Name
    city: Name
    language: PreferredLanguage


class PatientPatch(RequestBody):
    name: Name | None = None
    city: Name | None = None
    language: PreferredLanguage | None = None


class InvitationCredential(RequestBody):
    token: Annotated[str, StringConstraints(strip_whitespace=True, max_length=128)]


class InvitationAcceptance(InvitationCredential, CredentialSetup):
    pass


class Identity(BaseModel):
    id: UUID
    name: str
    role: UserRole
    needs_credentials: bool = False


class CaregiverSummary(BaseModel):
    id: UUID
    name: str


class PatientSummary(BaseModel):
    id: UUID
    name: str
    city: str
    language: PreferredLanguage
    status: PatientStatus
    linked: bool
    unlinked: bool
    linkId: UUID | None = None


class Preferences(BaseModel):
    language: PreferredLanguage = PreferredLanguage.ENGLISH
    mode: Literal["normal", "cold_wave"] = "normal"
    warm: bool = True
    stock: bool = True
    speech: bool = False
    notifications: bool = False
    demo_mode: bool = False
    repeat_minutes: int = 10
    escalation_minutes: int = 30
    stock_warning_days: int = 1
    cold_wave_source: ColdWaveSource | None = None
    cold_wave_activated_at: datetime | None = None


class InvitationSummary(BaseModel):
    id: UUID
    expires: int
    status: InviteStatus
    used: bool


class Workspace(BaseModel):
    session: Identity | None = None
    patient: PatientSummary | None = None
    caregiver: CaregiverSummary | None = None
    preferences: Preferences = Field(default_factory=Preferences)
    medicines: list[MedicineRead] = Field(default_factory=list)
    records: dict[str, dict] = Field(default_factory=dict)
    invitations: list[InvitationSummary] = Field(default_factory=list)
    alerts: list[dict] = Field(default_factory=list)
    updated: datetime | None = None


class PatientList(BaseModel):
    patients: list[PatientSummary]


class InvitationLookup(BaseModel):
    status: InviteStatus
    caregiver: str | None = None


class InvitationSecret(InvitationSummary):
    token: str
    code: str


class InvitationCreated(BaseModel):
    invitation: InvitationSecret
    workspace: Workspace
