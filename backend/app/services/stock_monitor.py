from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import and_, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models import CaregiverLink, MedicationSchedule, Medicine, Notification, PatientProfile, Prescription
from app.models.accounts import LinkStatus, PatientStatus
from app.models.doses import CareMode
from app.models.notifications import NotificationStatus, NotificationType
from app.schemas.cold_wave import MedicineStockEstimate
from app.services.dose_generator import DEFAULT_SCHEDULING_TIMEZONE
from app.services.reminder_policy import resolve_reminder_policy

KOLKATA_TZ = ZoneInfo(DEFAULT_SCHEDULING_TIMEZONE)
_LOW_STOCK_TYPES = (NotificationType.LOW_STOCK_ALERT, NotificationType.WINTER_LOW_STOCK_ALERT)


@dataclass(slots=True)
class StockMonitorSummary:
    medicines_checked: int = 0
    low_stock_found: int = 0
    alerts_created: int = 0
    duplicates_prevented: int = 0
    obsolete_alerts_cancelled: int = 0


def estimate_medicine_stock(
    medicine: Medicine,
    schedules: Sequence[MedicationSchedule],
    *,
    threshold_days: int,
    local_date_ist: date,
) -> MedicineStockEstimate:
    """Compute estimated days of remaining stock using exact Decimal arithmetic."""
    if medicine.stock_quantity is None:
        return MedicineStockEstimate(
            medicine_id=medicine.id,
            patient_id=medicine.patient_id,
            brand_name=medicine.brand_name,
            generic_label=medicine.generic_label,
            stock_quantity=None,
            stock_unit=medicine.stock_unit,
            threshold_days=threshold_days,
            is_low=False,
            status="missing_stock",
        )

    if medicine.stock_unit is None or not medicine.stock_unit.strip():
        return MedicineStockEstimate(
            medicine_id=medicine.id,
            patient_id=medicine.patient_id,
            brand_name=medicine.brand_name,
            generic_label=medicine.generic_label,
            stock_quantity=medicine.stock_quantity,
            stock_unit=medicine.stock_unit,
            threshold_days=threshold_days,
            is_low=False,
            status="missing_stock_unit",
        )

    active_schedules = [
        sched
        for sched in schedules
        if sched.is_active
        and sched.start_date <= local_date_ist
        and (sched.end_date is None or sched.end_date >= local_date_ist)
    ]
    if not active_schedules:
        return MedicineStockEstimate(
            medicine_id=medicine.id,
            patient_id=medicine.patient_id,
            brand_name=medicine.brand_name,
            generic_label=medicine.generic_label,
            stock_quantity=medicine.stock_quantity,
            stock_unit=medicine.stock_unit,
            threshold_days=threshold_days,
            is_low=False,
            status="no_active_schedule",
        )

    normalized_stock_unit = medicine.stock_unit.strip().lower()
    compatible_quantities = [
        sched.dose_quantity
        for sched in active_schedules
        if sched.dose_unit.strip().lower() == normalized_stock_unit
    ]
    if not compatible_quantities:
        return MedicineStockEstimate(
            medicine_id=medicine.id,
            patient_id=medicine.patient_id,
            brand_name=medicine.brand_name,
            generic_label=medicine.generic_label,
            stock_quantity=medicine.stock_quantity,
            stock_unit=medicine.stock_unit,
            threshold_days=threshold_days,
            is_low=False,
            status="incompatible_units",
        )

    daily_consumption = sum(compatible_quantities, Decimal("0"))
    if daily_consumption <= Decimal("0"):
        return MedicineStockEstimate(
            medicine_id=medicine.id,
            patient_id=medicine.patient_id,
            brand_name=medicine.brand_name,
            generic_label=medicine.generic_label,
            stock_quantity=medicine.stock_quantity,
            stock_unit=medicine.stock_unit,
            daily_consumption=daily_consumption,
            threshold_days=threshold_days,
            is_low=False,
            status="no_daily_consumption",
        )

    estimated_days = medicine.stock_quantity / daily_consumption
    is_low = estimated_days <= Decimal(threshold_days)
    return MedicineStockEstimate(
        medicine_id=medicine.id,
        patient_id=medicine.patient_id,
        brand_name=medicine.brand_name,
        generic_label=medicine.generic_label,
        stock_quantity=medicine.stock_quantity,
        stock_unit=medicine.stock_unit,
        daily_consumption=daily_consumption,
        estimated_days_remaining=estimated_days,
        threshold_days=threshold_days,
        is_low=is_low,
        status="low" if is_low else "ok",
    )


def _load_active_medicines_and_schedules(
    db: Session,
    *,
    patient_id: UUID | None = None,
) -> tuple[list[tuple[Medicine, PatientProfile]], dict[UUID, list[MedicationSchedule]]]:
    med_query = (
        select(Medicine, PatientProfile)
        .join(PatientProfile, Medicine.patient_id == PatientProfile.id)
        .outerjoin(
            Prescription,
            and_(Prescription.id == Medicine.prescription_id, Prescription.patient_id == Medicine.patient_id),
        )
        .where(
            PatientProfile.status != PatientStatus.ARCHIVED,
            Medicine.is_active.is_(True),
            or_(Medicine.prescription_id.is_(None), Prescription.is_active.is_(True)),
        )
        .order_by(Medicine.patient_id, Medicine.id)
    )
    if patient_id is not None:
        med_query = med_query.where(Medicine.patient_id == patient_id)

    med_rows = db.execute(med_query).all()
    if not med_rows:
        return [], {}

    med_ids = [med.id for med, _ in med_rows]
    schedules = db.scalars(
        select(MedicationSchedule).where(
            MedicationSchedule.medicine_id.in_(med_ids),
            MedicationSchedule.is_active.is_(True),
        )
    ).all()
    by_med: dict[UUID, list[MedicationSchedule]] = defaultdict(list)
    for sched in schedules:
        by_med[sched.medicine_id].append(sched)
    return [(med, patient) for med, patient in med_rows], by_med


def evaluate_patient_stock(
    db: Session,
    patient_id: UUID,
    *,
    now_utc: datetime | None = None,
    demo_mode: bool = False,
) -> list[MedicineStockEstimate]:
    current_utc = (now_utc if now_utc is not None else datetime.now(UTC)).astimezone(UTC)
    local_date_ist = current_utc.astimezone(KOLKATA_TZ).date()
    policy = resolve_reminder_policy(db, patient_id, current_utc, demo_mode=demo_mode)

    med_rows, schedules_by_med = _load_active_medicines_and_schedules(db, patient_id=patient_id)
    return [
        estimate_medicine_stock(
            med,
            schedules_by_med.get(med.id, []),
            threshold_days=policy.stock_warning_days,
            local_date_ist=local_date_ist,
        )
        for med, _ in med_rows
    ]


def _notifications_allowed(
    notifications_enabled: bool | Callable[[UUID], bool],
    patient_id: UUID,
) -> bool:
    if callable(notifications_enabled):
        return bool(notifications_enabled(patient_id))
    return bool(notifications_enabled)


def evaluate_and_notify_low_stock(
    db: Session,
    *,
    now_utc: datetime | None = None,
    demo_mode: bool = False,
    notifications_enabled: bool | Callable[[UUID], bool] = True,
) -> StockMonitorSummary:
    current_utc = (now_utc if now_utc is not None else datetime.now(UTC)).astimezone(UTC)
    local_date_ist = current_utc.astimezone(KOLKATA_TZ).date()
    summary = StockMonitorSummary()

    med_rows, schedules_by_med = _load_active_medicines_and_schedules(db)
    if not med_rows:
        return summary

    patient_ids = {patient.id for _, patient in med_rows}
    policies = {pid: resolve_reminder_policy(db, pid, current_utc, demo_mode=demo_mode) for pid in patient_ids}

    caregiver_rows = db.execute(
        select(CaregiverLink.patient_id, CaregiverLink.caregiver_id).where(
            CaregiverLink.patient_id.in_(patient_ids),
            CaregiverLink.status == LinkStatus.ACTIVE,
        )
    ).all()
    caregivers_by_patient: dict[UUID, list[UUID]] = defaultdict(list)
    for pid, cg_id in caregiver_rows:
        caregivers_by_patient[pid].append(cg_id)

    for med, patient in med_rows:
        summary.medicines_checked += 1
        policy = policies[patient.id]
        estimate = estimate_medicine_stock(
            med,
            schedules_by_med.get(med.id, []),
            threshold_days=policy.stock_warning_days,
            local_date_ist=local_date_ist,
        )

        if not estimate.is_low:
            if estimate.status == "ok":
                cancelled = db.execute(
                    update(Notification)
                    .where(
                        Notification.medicine_id == med.id,
                        Notification.status == NotificationStatus.PENDING,
                        Notification.type.in_(_LOW_STOCK_TYPES),
                    )
                    .values(status=NotificationStatus.CANCELLED)
                )
                summary.obsolete_alerts_cancelled += int(cancelled.rowcount or 0)
            continue

        summary.low_stock_found += 1
        alert_type = (
            NotificationType.WINTER_LOW_STOCK_ALERT
            if policy.care_mode == CareMode.COLD_WAVE
            else NotificationType.LOW_STOCK_ALERT
        )

        recipients: list[UUID] = []
        if patient.user_id is not None and _notifications_allowed(notifications_enabled, patient.id):
            recipients.append(patient.user_id)
        recipients.extend(caregivers_by_patient.get(patient.id, []))

        for recipient_id in recipients:
            prior_alerts = db.scalars(
                select(Notification)
                .where(
                    Notification.medicine_id == med.id,
                    Notification.recipient_id == recipient_id,
                    Notification.type.in_(_LOW_STOCK_TYPES),
                )
                .order_by(Notification.created_at.desc(), Notification.id.desc())
            ).all()

            active_alerts = [a for a in prior_alerts if a.status != NotificationStatus.CANCELLED]
            if active_alerts:
                latest_qty_raw = active_alerts[0].context.get("stock_quantity")
                if latest_qty_raw is not None and Decimal(str(latest_qty_raw)) >= estimate.stock_quantity:
                    summary.duplicates_prevented += 1
                    continue

            episode = len(prior_alerts) + 1
            dedup_key = f"low_stock:{med.id}:{recipient_id}:{alert_type.value}:{episode}"
            stmt = (
                pg_insert(Notification)
                .values(
                    recipient_id=recipient_id,
                    medicine_id=med.id,
                    type=alert_type,
                    title="Low medication stock",
                    message="Medicine supplies are running low. Please review your available stock.",
                    scheduled_at=current_utc,
                    status=NotificationStatus.PENDING,
                    deduplication_key=dedup_key,
                    context={
                        "patient_id": str(patient.id),
                        "medicine_id": str(med.id),
                        "stock_quantity": str(estimate.stock_quantity),
                        "stock_unit": estimate.stock_unit,
                        "estimated_days_remaining": str(estimate.estimated_days_remaining),
                        "threshold_days": estimate.threshold_days,
                        "care_mode": policy.care_mode.value,
                    },
                )
                .on_conflict_do_nothing(index_elements=["deduplication_key"])
                .returning(Notification.id)
            )
            if db.scalar(stmt) is not None:
                summary.alerts_created += 1
            else:
                summary.duplicates_prevented += 1

    return summary
