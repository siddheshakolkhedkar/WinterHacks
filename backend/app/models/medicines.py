from datetime import date, datetime, time
from decimal import Decimal
from enum import StrEnum
from typing import TypedDict
from uuid import UUID

from sqlalchemy import (
    Boolean, CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint, Index,
    Numeric, String, Text, Time, UniqueConstraint, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAt, Timestamps, UUIDPrimaryKey, pg_enum


class Ingredient(TypedDict, total=False):
    name: str | None
    salt: str | None
    strength: str | int | float | None
    unit: str | None
    release_type: str | None


class MedicineImageType(StrEnum):
    FRONT = "front"
    BACK = "back"
    OTHER = "other"


class Prescription(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "prescriptions"

    patient_id: Mapped[UUID] = mapped_column(ForeignKey("patient_profiles.id", ondelete="RESTRICT"), index=True)
    title: Mapped[str] = mapped_column(String(250))
    doctor_name: Mapped[str | None] = mapped_column(String(200))
    prescribed_date: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))

    __table_args__ = (UniqueConstraint("id", "patient_id"),)


class Medicine(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "medicines"

    patient_id: Mapped[UUID] = mapped_column(ForeignKey("patient_profiles.id", ondelete="RESTRICT"), index=True)
    prescription_id: Mapped[UUID | None] = mapped_column(index=True)
    brand_name: Mapped[str | None] = mapped_column(String(250))
    generic_label: Mapped[str | None] = mapped_column(String(250))
    composition_text: Mapped[str | None] = mapped_column(Text)
    ingredients: Mapped[list[Ingredient] | None] = mapped_column(JSONB(none_as_null=True))
    formulation: Mapped[str | None] = mapped_column(String(120))
    manufacturer: Mapped[str | None] = mapped_column(String(250))
    stock_quantity: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    stock_unit: Mapped[str | None] = mapped_column(String(60))
    low_stock_threshold: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    confirmed_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))

    __table_args__ = (
        ForeignKeyConstraint(
            ["prescription_id", "patient_id"], ["prescriptions.id", "prescriptions.patient_id"], ondelete="RESTRICT"
        ),
        CheckConstraint("stock_quantity >= 0", name="nonnegative_stock"),
        CheckConstraint("low_stock_threshold >= 0", name="nonnegative_stock_threshold"),
        CheckConstraint("jsonb_typeof(ingredients) = 'array'", name="ingredients_array"),
    )


class MedicineImage(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "medicine_images"

    medicine_id: Mapped[UUID] = mapped_column(ForeignKey("medicines.id", ondelete="RESTRICT"), index=True)
    storage_key: Mapped[str] = mapped_column(String(1024))
    image_type: Mapped[MedicineImageType] = mapped_column(pg_enum(MedicineImageType, "medicine_image_type"))
    is_primary: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    uploaded_by: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MedicationSchedule(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "medication_schedules"

    medicine_id: Mapped[UUID] = mapped_column(ForeignKey("medicines.id", ondelete="RESTRICT"), index=True)
    scheduled_time: Mapped[time] = mapped_column(
        Time(timezone=False), comment="Local wall-clock time in the application scheduling timezone."
    )
    dose_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    dose_unit: Mapped[str] = mapped_column(String(60))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    meal_instruction: Mapped[str | None] = mapped_column(String(120))
    instructions: Mapped[str | None] = mapped_column(Text)
    effective_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))

    __table_args__ = (
        CheckConstraint("dose_quantity > 0", name="positive_dose_quantity"),
        CheckConstraint("end_date IS NULL OR end_date >= start_date", name="valid_date_range"),
        Index(
            "ix_medication_schedules_active_medicine_time", "medicine_id", "scheduled_time",
            postgresql_where=text("is_active"),
        ),
    )
