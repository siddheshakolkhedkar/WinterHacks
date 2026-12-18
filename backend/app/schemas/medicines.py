from datetime import date, datetime, time
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, field_serializer, field_validator

from app.models.medicines import MedicineImageType

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=250)]
Formulation = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Notes = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
StockAmount = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=4)]
DoseAmount = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=4)]


def decimal_text(value: Decimal) -> str:
    return format(value.normalize(), "f") if value else "0"


class RequestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IngredientInput(RequestBody):
    name: Label | None = None
    salt: Label | None = None
    strength: ShortText | DoseAmount | None = None
    unit: ShortText | None = None
    release_type: Formulation | None = None


class StockPatch(RequestBody):
    stock_quantity: StockAmount | None = None
    stock_unit: ShortText | None = None
    low_stock_threshold: StockAmount | None = None


class MedicineFields(StockPatch):
    brand_name: Label | None = None
    generic_label: Label | None = None
    composition_text: Notes | None = None
    ingredients: Annotated[list[IngredientInput], Field(max_length=40)] | None = None
    formulation: Formulation | None = None
    manufacturer: Label | None = None
    prescription_id: UUID | None = None
    confirm_identity: StrictBool = False


class MedicineCreate(MedicineFields):
    patient_id: UUID | None = None


class MedicinePatch(MedicineFields):
    primary_image_id: UUID | None = None


class ScheduleFields(RequestBody):
    scheduled_time: time
    dose_quantity: DoseAmount
    dose_unit: ShortText
    start_date: date
    end_date: date | None = None
    meal_instruction: Formulation | None = None
    instructions: Notes | None = None

    @field_validator("scheduled_time")
    @classmethod
    def local_minute(cls, value: time) -> time:
        if value.tzinfo is not None or value.second or value.microsecond:
            raise ValueError("Use a local time at minute precision.")
        return value


class ScheduleCreate(ScheduleFields):
    medicine_id: UUID


class SchedulePatch(ScheduleFields):
    scheduled_time: time | None = None
    dose_quantity: DoseAmount | None = None
    dose_unit: ShortText | None = None
    start_date: date | None = None

    @field_validator("scheduled_time")
    @classmethod
    def local_minute(cls, value: time | None) -> time | None:
        return None if value is None else ScheduleFields.local_minute(value)


class ScheduleRead(ScheduleFields):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    medicine_id: UUID
    is_active: bool

    @field_serializer("dose_quantity", when_used="json")
    def serialize_dose_quantity(self, value: Decimal) -> str:
        return decimal_text(value)


class ImageRead(BaseModel):
    id: UUID
    medicine_id: UUID
    image_type: MedicineImageType
    is_primary: bool
    confirmed_at: datetime | None
    created_at: datetime
    url: str | None


class MedicineRead(BaseModel):
    id: UUID
    patient_id: UUID
    prescription_id: UUID | None
    brand_name: str | None
    generic_label: str | None
    composition_text: str | None
    ingredients: list[IngredientInput]
    formulation: str | None
    manufacturer: str | None
    stock_quantity: Decimal | None
    stock_unit: str | None
    low_stock_threshold: Decimal | None
    identity_status: Literal["unconfirmed", "confirmed"]
    confirmed_by: UUID | None
    confirmed_at: datetime | None
    is_active: bool
    images: list[ImageRead]
    daily_schedules: list[ScheduleRead]
    name: str
    form: str
    release: str
    display_strength: str
    stock: str
    times: list[str]
    quantity: str
    archived: bool
    photo: str
    # API mode must not synthesize client-side doses from catalog schedules.
    schedules: list[dict] = Field(default_factory=list)

    @field_serializer("stock_quantity", "low_stock_threshold", when_used="json-unless-none")
    def serialize_stock(self, value: Decimal) -> str:
        return decimal_text(value)
