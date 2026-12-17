from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAt, Timestamps, UUIDPrimaryKey, pg_enum


class UserRole(StrEnum):
    PATIENT = "patient"
    CAREGIVER = "caregiver"


class PreferredLanguage(StrEnum):
    ENGLISH = "en"
    HINDI = "hi"
    MARATHI = "mr"


class PatientStatus(StrEnum):
    PENDING = "pending"
    ACTIVE = "active"
    ARCHIVED = "archived"


class LinkStatus(StrEnum):
    PENDING = "pending"
    ACTIVE = "active"
    REVOKED = "revoked"


class User(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "users"

    full_name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(320))
    password_hash: Mapped[str | None] = mapped_column(Text)
    role: Mapped[UserRole] = mapped_column(pg_enum(UserRole, "user_role"))

    __table_args__ = (Index("uq_users_email_lower", func.lower(email), unique=True),)


class PatientProfile(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "patient_profiles"

    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), unique=True)
    created_by: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    full_name: Mapped[str] = mapped_column(String(200))
    preferred_language: Mapped[PreferredLanguage] = mapped_column(
        pg_enum(PreferredLanguage, "preferred_language"), server_default="en"
    )
    city: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[PatientStatus] = mapped_column(pg_enum(PatientStatus, "patient_status"), server_default="pending")


class CaregiverLink(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "caregiver_links"

    patient_id: Mapped[UUID] = mapped_column(ForeignKey("patient_profiles.id", ondelete="RESTRICT"), index=True)
    caregiver_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    status: Mapped[LinkStatus] = mapped_column(pg_enum(LinkStatus, "caregiver_link_status"), server_default="pending")
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("uq_caregiver_links_active_patient", "patient_id", unique=True, postgresql_where=text("status = 'active'")),
    )


class PatientInvitation(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "patient_invitations"

    patient_id: Mapped[UUID] = mapped_column(ForeignKey("patient_profiles.id", ondelete="RESTRICT"), index=True)
    caregiver_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    token_hash: Mapped[str] = mapped_column(String(255), unique=True)
    pairing_code_hash: Mapped[str] = mapped_column(String(255), index=True, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failed_attempts: Mapped[int] = mapped_column(server_default="0")

    __table_args__ = (
        CheckConstraint("failed_attempts >= 0", name="nonnegative_failed_attempts"),
        CheckConstraint("expires_at > created_at", name="expiry_after_creation"),
        CheckConstraint("used_at IS NULL OR (used_at >= created_at AND used_at < expires_at)", name="used_during_validity"),
        CheckConstraint("revoked_at IS NULL OR revoked_at >= created_at", name="revoked_after_creation"),
        Index("ix_patient_invitations_open_expiry", "expires_at", postgresql_where=text("used_at IS NULL AND revoked_at IS NULL")),
    )
