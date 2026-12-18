from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.models.care import ColdWaveSource

StockEstimateStatus = Literal[
    "ok",
    "low",
    "missing_stock",
    "missing_stock_unit",
    "no_active_schedule",
    "incompatible_units",
    "no_daily_consumption",
]


class ColdWaveStatusResponse(BaseModel):
    patient_id: UUID
    active: bool
    source: ColdWaveSource | None = None
    activated_at: datetime | None = None
    expires_at: datetime | None = None
    repeat_minutes: int
    escalation_minutes: int
    stock_warning_days: int
    demo_mode: bool = False


class MedicineStockEstimate(BaseModel):
    medicine_id: UUID
    patient_id: UUID
    brand_name: str | None = None
    generic_label: str | None = None
    stock_quantity: Decimal | None = None
    stock_unit: str | None = None
    daily_consumption: Decimal | None = None
    estimated_days_remaining: Decimal | None = None
    threshold_days: int
    is_low: bool
    status: StockEstimateStatus
