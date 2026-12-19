from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
import logging
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import and_, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import (
    CaregiverLink, DoseRecord, MedicationSchedule, Medicine, MedicineImage, Notification, PatientProfile,
)
from app.models.accounts import LinkStatus, PatientStatus
from app.models.doses import DoseStatus
from app.models.notifications import NotificationStatus, NotificationType
from app.services.dose_generator import DEFAULT_SCHEDULING_TIMEZONE, generate_doses_for_date
from app.services.reminder_policy import policy_for_care_mode, resolve_reminder_policy
from app.services.stock_monitor import evaluate_and_notify_low_stock

logger = logging.getLogger(__name__)
KOLKATA_TZ = ZoneInfo(DEFAULT_SCHEDULING_TIMEZONE)

_PATIENT_REMINDER_TYPES = (
    NotificationType.MEDICATION_REMINDER,
    NotificationType.REPEAT_REMINDER,
    NotificationType.SNOOZE_REMINDER,
)


@dataclass(slots=True)
class ReminderCycleSummary:
    """Counts produced by a single database-backed reminder scheduler cycle."""

    doses_processed: int = 0
    initial_reminders_created: int = 0
    repeat_reminders_created: int = 0
    snooze_reminders_created: int = 0
    doses_marked_unconfirmed: int = 0
    caregiver_alerts_created: int = 0
    low_stock_alerts_created: int = 0
    duplicates_prevented: int = 0
    obsolete_notifications_cancelled: int = 0
    errors: int = 0

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


def _insert_notification_idempotent(
    db: Session,
    *,
    recipient_id: UUID,
    dose_record_id: UUID,
    medicine_id: UUID,
    notification_type: NotificationType,
    title: str,
    message: str,
    scheduled_at: datetime,
    deduplication_key: str,
    context: dict[str, Any],
) -> bool:
    stmt = (
        pg_insert(Notification)
        .values(
            recipient_id=recipient_id,
            dose_record_id=dose_record_id,
            medicine_id=medicine_id,
            type=notification_type,
            title=title,
            message=message,
            scheduled_at=scheduled_at,
            status=NotificationStatus.PENDING,
            deduplication_key=deduplication_key,
            context=context,
        )
        .on_conflict_do_nothing(index_elements=["deduplication_key"])
        .returning(Notification.id)
    )
    return db.scalar(stmt) is not None


def _cancel_obsolete_patient_reminders(db: Session, dose_id: UUID | None = None) -> int:
    stmt = update(Notification).where(
        Notification.status == NotificationStatus.PENDING,
        Notification.type.in_(_PATIENT_REMINDER_TYPES),
    )
    if dose_id is not None:
        stmt = stmt.where(Notification.dose_record_id == dose_id)
    else:
        stmt = stmt.where(
            Notification.dose_record_id.in_(
                select(DoseRecord.id).where(
                    DoseRecord.status.in_([DoseStatus.TAKEN, DoseStatus.SKIPPED, DoseStatus.CANCELLED])
                )
            )
        )
    result = db.execute(stmt.values(status=NotificationStatus.CANCELLED))
    return int(result.rowcount or 0)


def _build_notification_context(
    dose: DoseRecord,
    medicine: Medicine,
    patient: PatientProfile,
    has_reference_image: bool,
    policy_name: str,
) -> dict[str, Any]:
    return {
        "patient_id": str(patient.id),
        "dose_record_id": str(dose.id),
        "medicine_id": str(medicine.id),
        "schedule_id": str(dose.schedule_id),
        "preferred_language": patient.preferred_language.value,
        "has_reference_image": has_reference_image,
        "care_mode": dose.care_mode.value,
        "policy_mode": policy_name,
        "scheduled_at": dose.scheduled_at.isoformat(),
    }


def _notifications_allowed(
    notifications_enabled: bool | Callable[[UUID], bool],
    patient_id: UUID,
) -> bool:
    if callable(notifications_enabled):
        return bool(notifications_enabled(patient_id))
    return bool(notifications_enabled)


def _process_single_dose(
    db: Session,
    dose_id: UUID,
    current_utc: datetime,
    *,
    demo_mode: bool,
    notifications_enabled: bool | Callable[[UUID], bool],
    summary: ReminderCycleSummary,
) -> None:
    row = db.execute(
        select(DoseRecord, Medicine, PatientProfile)
        .join(MedicationSchedule, DoseRecord.schedule_id == MedicationSchedule.id)
        .join(Medicine, MedicationSchedule.medicine_id == Medicine.id)
        .join(PatientProfile, Medicine.patient_id == PatientProfile.id)
        .where(DoseRecord.id == dose_id, MedicationSchedule.is_active.is_(True), Medicine.is_active.is_(True))
        .with_for_update(of=DoseRecord, skip_locked=True, key_share=True)
    ).first()
    if row is None:
        return

    dose, medicine, patient = row
    if patient.status == PatientStatus.ARCHIVED:
        return
    if dose.status in {DoseStatus.TAKEN, DoseStatus.SKIPPED, DoseStatus.CANCELLED}:
        summary.obsolete_notifications_cancelled += _cancel_obsolete_patient_reminders(db, dose.id)
        return
    if dose.status == DoseStatus.UNCONFIRMED and dose.escalated_at is not None:
        return

    summary.doses_processed += 1

    if dose.escalation_due_at is None:
        policy = resolve_reminder_policy(db, patient.id, dose.scheduled_at, demo_mode=demo_mode)
        dose.care_mode = policy.care_mode
        dose.cold_wave_event_id = policy.cold_wave_event_id
        dose.escalation_due_at = dose.scheduled_at + policy.escalation_delay
        if dose.repeat_reminder_due_at is None:
            dose.repeat_reminder_due_at = dose.scheduled_at + policy.repeat_delay
    else:
        policy = policy_for_care_mode(dose.care_mode, demo_mode=demo_mode)

    has_reference_image = (
        db.scalar(select(MedicineImage.id).where(MedicineImage.medicine_id == medicine.id).limit(1)) is not None
    )
    context = _build_notification_context(dose, medicine, patient, has_reference_image, policy.name)

    # Escalation deadline reached: transition pending -> unconfirmed and alert active caregivers.
    if current_utc >= dose.escalation_due_at:
        if dose.status == DoseStatus.PENDING:
            dose.status = DoseStatus.UNCONFIRMED
            summary.doses_marked_unconfirmed += 1

        dose.repeat_reminder_due_at = None
        summary.obsolete_notifications_cancelled += _cancel_obsolete_patient_reminders(db, dose.id)

        if dose.escalated_at is None:
            caregiver_ids = db.scalars(
                select(CaregiverLink.caregiver_id).where(
                    CaregiverLink.patient_id == patient.id,
                    CaregiverLink.status == LinkStatus.ACTIVE,
                )
            ).all()
            for caregiver_id in caregiver_ids:
                inserted = _insert_notification_idempotent(
                    db,
                    recipient_id=caregiver_id,
                    dose_record_id=dose.id,
                    medicine_id=medicine.id,
                    notification_type=NotificationType.UNCONFIRMED_DOSE_ALERT,
                    title="Medication check-in",
                    message="Today's medication has not been confirmed yet. Please check in.",
                    scheduled_at=current_utc,
                    deduplication_key=f"dose:{dose.id}:escalation:{caregiver_id}",
                    context=context,
                )
                if inserted:
                    summary.caregiver_alerts_created += 1
                else:
                    summary.duplicates_prevented += 1
            dose.escalated_at = current_utc
        return

    # Patient reminders (only while dose is pending and before escalation deadline).
    if dose.status != DoseStatus.PENDING or patient.user_id is None:
        return
    if not _notifications_allowed(notifications_enabled, patient.id):
        return

    initial_inserted = _insert_notification_idempotent(
        db,
        recipient_id=patient.user_id,
        dose_record_id=dose.id,
        medicine_id=medicine.id,
        notification_type=NotificationType.MEDICATION_REMINDER,
        title="Medication reminder",
        message="It is time for your scheduled medication.",
        scheduled_at=dose.scheduled_at,
        deduplication_key=f"dose:{dose.id}:initial:{patient.user_id}",
        context=context,
    )
    if initial_inserted:
        summary.initial_reminders_created += 1
    else:
        summary.duplicates_prevented += 1

    if dose.repeat_reminder_due_at is not None and current_utc >= dose.repeat_reminder_due_at:
        automatic_repeat_at = dose.scheduled_at + policy.repeat_delay
        repeat_dedup_key = f"dose:{dose.id}:repeat:{patient.user_id}"
        repeat_exists = (
            db.scalar(select(Notification.id).where(Notification.deduplication_key == repeat_dedup_key)) is not None
        )

        if not repeat_exists and dose.repeat_reminder_due_at == automatic_repeat_at:
            inserted = _insert_notification_idempotent(
                db,
                recipient_id=patient.user_id,
                dose_record_id=dose.id,
                medicine_id=medicine.id,
                notification_type=NotificationType.REPEAT_REMINDER,
                title="Medication reminder",
                message="Reminder: please confirm your scheduled medication.",
                scheduled_at=dose.repeat_reminder_due_at,
                deduplication_key=repeat_dedup_key,
                context=context,
            )
            if inserted:
                summary.repeat_reminders_created += 1
            else:
                summary.duplicates_prevented += 1
        else:
            snooze_ts = int(dose.repeat_reminder_due_at.timestamp())
            inserted = _insert_notification_idempotent(
                db,
                recipient_id=patient.user_id,
                dose_record_id=dose.id,
                medicine_id=medicine.id,
                notification_type=NotificationType.SNOOZE_REMINDER,
                title="Snoozed medication reminder",
                message="Your snoozed medication reminder is due now.",
                scheduled_at=dose.repeat_reminder_due_at,
                deduplication_key=f"dose:{dose.id}:snooze:{snooze_ts}:{patient.user_id}",
                context=context,
            )
            if inserted:
                summary.snooze_reminders_created += 1
            else:
                summary.duplicates_prevented += 1

        dose.repeat_reminder_due_at = None


def run_reminder_cycle(
    db: Session,
    now_utc: datetime | None = None,
    *,
    generate_today_doses: bool = True,
    batch_size: int = 100,
    demo_mode: bool | None = None,
    notifications_enabled: bool | Callable[[UUID], bool] = True,
) -> ReminderCycleSummary:
    """Execute one idempotent reminder scheduling and escalation cycle."""
    if batch_size < 1:
        raise ValueError("batch_size must be at least 1.")

    resolved_demo_mode = get_settings().demo_mode if demo_mode is None else demo_mode
    current_utc = (now_utc if now_utc is not None else datetime.now(UTC)).astimezone(UTC)
    summary = ReminderCycleSummary()

    if generate_today_doses:
        today_ist = current_utc.astimezone(KOLKATA_TZ).date()
        generate_doses_for_date(db, today_ist)

    summary.obsolete_notifications_cancelled += _cancel_obsolete_patient_reminders(db)

    eligible_ids = db.scalars(
        select(DoseRecord.id)
        .join(MedicationSchedule, DoseRecord.schedule_id == MedicationSchedule.id)
        .join(Medicine, MedicationSchedule.medicine_id == Medicine.id)
        .join(PatientProfile, Medicine.patient_id == PatientProfile.id)
        .where(
            PatientProfile.status != PatientStatus.ARCHIVED,
            MedicationSchedule.is_active.is_(True),
            Medicine.is_active.is_(True),
            DoseRecord.scheduled_at <= current_utc,
            or_(
                DoseRecord.status == DoseStatus.PENDING,
                and_(
                    DoseRecord.status == DoseStatus.UNCONFIRMED,
                    DoseRecord.escalated_at.is_(None),
                    DoseRecord.escalation_due_at.is_not(None),
                    DoseRecord.escalation_due_at <= current_utc,
                ),
            ),
        )
        .order_by(DoseRecord.scheduled_at.asc(), DoseRecord.id.asc())
    ).all()

    for offset in range(0, len(eligible_ids), batch_size):
        batch = eligible_ids[offset : offset + batch_size]
        for dose_id in batch:
            try:
                with db.begin_nested():
                    _process_single_dose(
                        db,
                        dose_id,
                        current_utc,
                        demo_mode=resolved_demo_mode,
                        notifications_enabled=notifications_enabled,
                        summary=summary,
                    )
            except Exception:
                summary.errors += 1
                logger.exception("Failed processing reminder for dose_id=%s", dose_id)

    stock_summary = evaluate_and_notify_low_stock(
        db,
        now_utc=current_utc,
        demo_mode=resolved_demo_mode,
        notifications_enabled=notifications_enabled,
    )
    summary.low_stock_alerts_created += stock_summary.alerts_created
    summary.duplicates_prevented += stock_summary.duplicates_prevented
    summary.obsolete_notifications_cancelled += stock_summary.obsolete_alerts_cancelled

    db.flush()
    logger.info(
        "Reminder cycle complete: processed=%d initial=%d repeat=%d snooze=%d unconfirmed=%d caregiver_alerts=%d duplicates=%d errors=%d",
        summary.doses_processed,
        summary.initial_reminders_created,
        summary.repeat_reminders_created,
        summary.snooze_reminders_created,
        summary.doses_marked_unconfirmed,
        summary.caregiver_alerts_created,
        summary.duplicates_prevented,
        summary.errors,
    )
    return summary
