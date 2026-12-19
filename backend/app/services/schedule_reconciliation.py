from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models import DoseRecord, MedicationSchedule, Medicine, Notification, PatientProfile, Prescription
from app.models.doses import DoseStatus
from app.models.notifications import NotificationStatus
from app.services.dose_generator import DEFAULT_SCHEDULING_TIMEZONE, generate_doses_for_date, local_time_to_utc

SCHEDULING_TZ = ZoneInfo(DEFAULT_SCHEDULING_TIMEZONE)


@dataclass(frozen=True)
class RepairSummary:
    obsolete_doses: int = 0
    queued_reminders: int = 0


def pending_reminders(dose_ids):
    return (Notification.dose_record_id.in_(dose_ids), Notification.status == NotificationStatus.PENDING)


def cancel_pending_doses(db: Session, *conditions) -> list[datetime]:
    cancelled = db.execute(update(DoseRecord).where(DoseRecord.status == DoseStatus.PENDING, *conditions)
        .values(status=DoseStatus.CANCELLED).returning(DoseRecord.id, DoseRecord.scheduled_at)).all()
    if cancelled:
        db.execute(update(Notification).where(*pending_reminders([row.id for row in cancelled]))
                   .values(status=NotificationStatus.CANCELLED))
    return [row.scheduled_at for row in cancelled]


def reconcile_edited_schedule(db: Session, schedule: MedicationSchedule, changed: set[str], now: datetime) -> None:
    scope = [DoseRecord.schedule_id == schedule.id, DoseRecord.scheduled_at >= now]
    if changed <= {"start_date", "end_date"}:
        outside = DoseRecord.scheduled_at < local_time_to_utc(schedule.start_date, time.min, SCHEDULING_TZ)
        if schedule.end_date is not None and schedule.end_date < date.max:
            outside |= DoseRecord.scheduled_at >= local_time_to_utc(schedule.end_date + timedelta(days=1), time.min, SCHEDULING_TZ)
        scope.append(outside)
    cancelled = cancel_pending_doses(db, *scope)
    today = now.astimezone(SCHEDULING_TZ).date()
    for day in sorted({today, *(stamp.astimezone(SCHEDULING_TZ).date() for stamp in cancelled)}):
        generate_doses_for_date(db, day, schedule_id=schedule.id)


def discontinue_schedule(db: Session, schedule: MedicationSchedule) -> None:
    schedule.is_active = False
    cancel_pending_doses(db, DoseRecord.schedule_id == schedule.id)
    db.execute(update(Notification).where(*schedule_reminders(schedule.id)).values(status=NotificationStatus.CANCELLED))


def schedule_reminders(schedule_id: UUID):
    return pending_reminders(select(DoseRecord.id).where(DoseRecord.schedule_id == schedule_id))


def repair_obsolete_pending(db: Session, patient_id: UUID, now: datetime, *, apply: bool) -> RepairSummary:
    patient_query = select(PatientProfile.id).where(PatientProfile.id == patient_id)
    if db.scalar(patient_query.with_for_update() if apply else patient_query) is None:
        raise ValueError("Patient profile not found.")
    query = (select(MedicationSchedule, Medicine, Prescription.is_active)
             .join(Medicine, Medicine.id == MedicationSchedule.medicine_id)
             .outerjoin(Prescription, Prescription.id == Medicine.prescription_id)
             .where(Medicine.patient_id == patient_id).order_by(MedicationSchedule.id))
    if apply:
        query = query.with_for_update(of=MedicationSchedule)

    obsolete = 0
    reminders = 0
    for schedule, medicine, prescription_active in db.execute(query).all():
        active = schedule.is_active and medicine.is_active and (medicine.prescription_id is None or prescription_active)
        pending = select(DoseRecord).where(DoseRecord.schedule_id == schedule.id, DoseRecord.status == DoseStatus.PENDING)
        if active:
            pending = pending.where(DoseRecord.scheduled_at >= now)
        if apply:
            pending = pending.with_for_update()
        invalid = []
        for row in db.scalars(pending):
            day = row.scheduled_at.astimezone(SCHEDULING_TZ).date()
            if (not active or day < schedule.start_date or (schedule.end_date is not None and day > schedule.end_date)
                or row.scheduled_at != local_time_to_utc(day, schedule.scheduled_time, SCHEDULING_TZ)
                or row.dose_quantity != schedule.dose_quantity or row.dose_unit != schedule.dose_unit
                or any(key in row.medicine_identity_snapshot and row.medicine_identity_snapshot[key] != getattr(schedule, key)
                       for key in ("meal_instruction", "instructions"))):
                invalid.append(row.id)
        obsolete += len(invalid)
        if not active or invalid:
            scope = pending_reminders(invalid) if active else schedule_reminders(schedule.id)
            reminders += db.scalar(select(func.count()).select_from(Notification).where(*scope))
        if apply and not active:
            db.execute(update(Notification).where(*scope).values(status=NotificationStatus.CANCELLED))
        if apply and invalid:
            cancelled = cancel_pending_doses(db, DoseRecord.id.in_(invalid))
            if active:
                if schedule.effective_from is None or schedule.effective_from < now:
                    schedule.effective_from = now
                for day in sorted({stamp.astimezone(SCHEDULING_TZ).date() for stamp in cancelled}):
                    generate_doses_for_date(db, day, schedule_id=schedule.id)
    return RepairSummary(obsolete, reminders)
