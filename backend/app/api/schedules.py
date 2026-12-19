from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.api.dependencies import Authenticated, Db, ProtectedWrite
from app.models import MedicationSchedule, Medicine
from app.schemas.medicines import ScheduleCreate, SchedulePatch, ScheduleRead
from app.services.medicine_catalog import active_medicine, catalog_patient, get_medicine, get_schedule, save_schedule
from app.services.schedule_reconciliation import discontinue_schedule

router = APIRouter(prefix="/schedules", tags=["medication schedules"])


@router.post("", status_code=201)
def create_schedule(body: ScheduleCreate, db: Db, actor: ProtectedWrite) -> ScheduleRead:
    medicine = get_medicine(db, actor.user, body.medicine_id, write=True)
    active_medicine(medicine)
    schedule = MedicationSchedule(medicine_id=medicine.id)
    save_schedule(db, schedule, body.model_dump(exclude={"medicine_id"}))
    db.add(schedule)
    db.flush()
    result = ScheduleRead.model_validate(schedule)
    db.commit()
    return result


@router.get("")
def list_schedules(
    db: Db, actor: Authenticated, patient_id: UUID | None = None, medicine_id: UUID | None = None,
    include_inactive: bool = False,
) -> list[ScheduleRead]:
    if medicine_id is not None:
        medicine = get_medicine(db, actor.user, medicine_id)
        if patient_id is not None and patient_id != medicine.patient_id:
            raise HTTPException(404, "Medicine not found for this patient.")
        query = select(MedicationSchedule).where(MedicationSchedule.medicine_id == medicine.id)
    else:
        patient = catalog_patient(db, actor.user, patient_id)
        if patient is None:
            return []
        query = select(MedicationSchedule).join(Medicine).where(Medicine.patient_id == patient.id)
    if not include_inactive:
        query = query.where(MedicationSchedule.is_active.is_(True))
    return [ScheduleRead.model_validate(row) for row in db.scalars(
        query.order_by(MedicationSchedule.scheduled_time, MedicationSchedule.start_date, MedicationSchedule.id)
    )]


@router.get("/{id}")
def read_schedule(id: UUID, db: Db, actor: Authenticated) -> ScheduleRead:
    return ScheduleRead.model_validate(get_schedule(db, actor.user, id))


@router.patch("/{id}")
def patch_schedule(id: UUID, body: SchedulePatch, db: Db, actor: ProtectedWrite) -> ScheduleRead:
    schedule = get_schedule(db, actor.user, id, write=True)
    if not schedule.is_active:
        raise HTTPException(409, "This schedule has been discontinued.")
    save_schedule(db, schedule, body.model_dump(exclude_unset=True))
    db.flush()
    result = ScheduleRead.model_validate(schedule)
    db.commit()
    return result


@router.delete("/{id}")
def archive_schedule(id: UUID, db: Db, actor: ProtectedWrite) -> ScheduleRead:
    schedule = get_schedule(db, actor.user, id, write=True)
    discontinue_schedule(db, schedule)
    db.flush()
    result = ScheduleRead.model_validate(schedule)
    db.commit()
    return result
