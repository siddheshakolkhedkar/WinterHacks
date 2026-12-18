from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models.doses import CareMode, DoseStatus
from app.models.medicines import MedicineImageType

NotesText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
StockUpdateStatus = Literal["deducted", "missing", "incompatible_unit", "insufficient", "not_applicable"]


class RequestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConfirmDoseRequest(RequestBody):
    notes: NotesText | None = None


class SkipDoseRequest(RequestBody):
    reason: NotesText | None = None


class SnoozeDoseRequest(RequestBody):
    duration_minutes: Literal[5, 10, 15]


class ReferenceImageSummary(BaseModel):
    id: UUID
    image_type: MedicineImageType
    is_primary: bool
    confirmed_at: datetime | None = None


class StockUpdateSummary(BaseModel):
    status: StockUpdateStatus
    deducted_quantity: Decimal | None = None
    remaining_stock: Decimal | None = None
    stock_unit: str | None = None
    low_stock: bool = False


class DoseItem(BaseModel):
    id: UUID
    schedule_id: UUID
    patient_id: UUID
    medicine_id: UUID | None = None
    scheduled_at: datetime
    local_date: date
    dose_quantity: Decimal
    dose_unit: str
    status: DoseStatus
    care_mode: CareMode
    taken_at: datetime | None = None
    confirmed_by: UUID | None = None
    confirmed_at: datetime | None = None
    notes: str | None = None
    repeat_reminder_due_at: datetime | None = None
    snoozed_until: datetime | None = None
    medicine_identity_snapshot: dict[str, Any]
    reference_images: list[ReferenceImageSummary] = Field(default_factory=list)


class DoseListResponse(BaseModel):
    patient_id: UUID
    local_date: date
    doses: list[DoseItem]


class DoseActionResponse(BaseModel):
    dose: DoseItem
    idempotent: bool = False
    stock_update: StockUpdateSummary | None = None


class DoseHistoryResponse(BaseModel):
    patient_id: UUID
    start_date: date
    end_date: date
    total: int
    limit: int
    offset: int
    doses: list[DoseItem]


class CalendarDayCounts(BaseModel):
    date: date
    pending: int = 0
    taken: int = 0
    skipped: int = 0
    unconfirmed: int = 0
    cancelled: int = 0


class DoseCalendarResponse(BaseModel):
    patient_id: UUID
    year: int
    month: int
    days: list[CalendarDayCounts]
