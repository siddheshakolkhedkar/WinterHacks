from datetime import date
from uuid import UUID

from fastapi import APIRouter, Query

from app.api.dependencies import Authenticated, Db, ProtectedWrite
from app.models.doses import DoseStatus
from app.schemas.doses import (
    ConfirmDoseRequest, DoseActionResponse, DoseCalendarResponse, DoseHistoryResponse,
    DoseItem, DoseListResponse, SkipDoseRequest, SnoozeDoseRequest,
)
from app.services.dose_tracking import (
    confirm_dose, get_dose_calendar, get_dose_detail, get_dose_history, get_today_doses,
    skip_dose, snooze_dose,
)

router = APIRouter(prefix="/doses", tags=["doses"])


@router.get("/today")
def today_doses(db: Db, actor: Authenticated, patient_id: UUID | None = None) -> DoseListResponse:
    result = get_today_doses(db, actor.user, patient_id=patient_id)
    db.commit()
    return result


@router.get("/history")
def dose_history(
    db: Db,
    actor: Authenticated,
    start_date: date,
    end_date: date,
    status: DoseStatus | None = None,
    patient_id: UUID | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> DoseHistoryResponse:
    return get_dose_history(
        db,
        actor.user,
        start_date=start_date,
        end_date=end_date,
        status=status,
        patient_id=patient_id,
        limit=limit,
        offset=offset,
    )


@router.get("/calendar")
def dose_calendar(
    db: Db,
    actor: Authenticated,
    year: int = Query(ge=2000, le=2100),
    month: int = Query(ge=1, le=12),
    patient_id: UUID | None = None,
) -> DoseCalendarResponse:
    return get_dose_calendar(db, actor.user, year=year, month=month, patient_id=patient_id)


@router.get("/{dose_id}")
def dose_detail(dose_id: UUID, db: Db, actor: Authenticated) -> DoseItem:
    return get_dose_detail(db, actor.user, dose_id)


@router.post("/{dose_id}/confirm")
def confirm_dose_endpoint(
    dose_id: UUID,
    db: Db,
    actor: ProtectedWrite,
    body: ConfirmDoseRequest | None = None,
) -> DoseActionResponse:
    result = confirm_dose(db, actor.user, dose_id, notes=body.notes if body else None)
    db.commit()
    return result


@router.post("/{dose_id}/skip")
def skip_dose_endpoint(
    dose_id: UUID,
    db: Db,
    actor: ProtectedWrite,
    body: SkipDoseRequest | None = None,
) -> DoseActionResponse:
    result = skip_dose(db, actor.user, dose_id, reason=body.reason if body else None)
    db.commit()
    return result


@router.post("/{dose_id}/snooze")
def snooze_dose_endpoint(
    dose_id: UUID,
    body: SnoozeDoseRequest,
    db: Db,
    actor: ProtectedWrite,
) -> DoseActionResponse:
    result = snooze_dose(db, actor.user, dose_id, duration_minutes=body.duration_minutes)
    db.commit()
    return result
