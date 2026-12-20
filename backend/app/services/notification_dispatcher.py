from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
import logging
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.models import DoseRecord, MedicationSchedule, Medicine, Notification, PushSubscription
from app.models.doses import DoseStatus
from app.models.notifications import NotificationStatus
from app.services.web_push import PushSendResult, build_push_payload, is_vapid_configured, send_web_push

logger = logging.getLogger(__name__)

_CLAIM_LEASE = timedelta(minutes=2)
_DEFAULT_MAX_RETRIES = 5
_OBSOLETE_DOSE_STATUSES = (DoseStatus.TAKEN, DoseStatus.SKIPPED, DoseStatus.CANCELLED)


@dataclass(slots=True)
class DispatchSummary:
    notifications_checked: int = 0
    notifications_sent: int = 0
    notifications_suppressed: int = 0
    notifications_retried: int = 0
    notifications_failed: int = 0
    subscriptions_deactivated: int = 0
    skipped_no_subscriptions: int = 0
    skipped_unconfigured: int = 0

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


def _backoff_seconds(retry_count: int, retry_after_seconds: int | None) -> int:
    base = min(60 * (2 ** max(0, retry_count - 1)), 3600)
    if retry_after_seconds is not None:
        return max(base, retry_after_seconds)
    return base


def dispatch_pending_notifications(
    db: Session,
    now_utc: datetime | None = None,
    *,
    batch_size: int = 50,
    max_retries: int = _DEFAULT_MAX_RETRIES,
    settings: Settings | None = None,
    send_fn: Callable[[PushSubscription, dict[str, Any], Settings], PushSendResult] | None = None,
    notifications_enabled: bool | Callable[[UUID], bool] = True,
    commit_phases: bool = True,
) -> DispatchSummary:
    """Claim, send via Web Push outside DB locks, and record delivery outcomes."""
    active_send_fn = send_fn if send_fn is not None else send_web_push
    resolved_settings = settings if settings is not None else get_settings()
    current_utc = (now_utc if now_utc is not None else datetime.now(UTC)).astimezone(UTC)
    summary = DispatchSummary()

    if not is_vapid_configured(resolved_settings):
        logger.warning("Push dispatch skipped: vapid_configured=False")
        summary.skipped_unconfigured = 1
        return summary

    # Phase 1: Claim eligible notifications in a short transaction and release locks before network I/O.
    notifications = db.scalars(
        select(Notification)
        .where(
            Notification.status == NotificationStatus.PENDING,
            Notification.scheduled_at <= current_utc,
            Notification.retry_count < max_retries,
        )
        .order_by(Notification.scheduled_at.asc(), Notification.id.asc())
        .limit(batch_size)
        .with_for_update(skip_locked=True)
    ).all()

    if not notifications:
        return summary

    dose_ids = {n.dose_record_id for n in notifications if n.dose_record_id is not None}
    obsolete_doses = set()
    if dose_ids:
        obsolete_doses = set(db.scalars(select(DoseRecord.id)
            .join(MedicationSchedule, MedicationSchedule.id == DoseRecord.schedule_id)
            .join(Medicine, Medicine.id == MedicationSchedule.medicine_id)
            .where(DoseRecord.id.in_(dose_ids), or_(DoseRecord.status.in_(_OBSOLETE_DOSE_STATUSES),
                MedicationSchedule.is_active.is_(False), Medicine.is_active.is_(False)))))

    recipient_ids = {n.recipient_id for n in notifications}
    subs = db.scalars(
        select(PushSubscription).where(
            PushSubscription.user_id.in_(recipient_ids),
            PushSubscription.is_active.is_(True),
        )
    ).all()
    subs_by_user: dict[UUID, list[PushSubscription]] = {}
    for sub in subs:
        subs_by_user.setdefault(sub.user_id, []).append(sub)

    claimed: list[tuple[UUID, list[tuple[UUID, PushSubscription]], dict[str, Any]]] = []

    for notif in notifications:
        summary.notifications_checked += 1

        if notif.dose_record_id in obsolete_doses:
            notif.status = NotificationStatus.CANCELLED
            summary.notifications_suppressed += 1
            continue

        patient_id_raw = notif.context.get("patient_id")
        if callable(notifications_enabled) and patient_id_raw:
            if not notifications_enabled(UUID(str(patient_id_raw))):
                continue
        elif not callable(notifications_enabled) and not notifications_enabled:
            continue

        user_subs = subs_by_user.get(notif.recipient_id, [])
        if not user_subs:
            summary.skipped_no_subscriptions += 1
            continue

        # Short lease prevents concurrent workers from claiming the same notification during HTTP calls.
        notif.scheduled_at = current_utc + _CLAIM_LEASE
        payload = build_push_payload(notif)
        claimed.append((notif.id, [(sub.id, sub) for sub in user_subs], payload))

    if commit_phases:
        db.commit()
    else:
        db.flush()

    if not claimed:
        return summary

    # Phase 2: Perform external Web Push HTTP requests with NO database locks held.
    delivery_results: list[tuple[UUID, list[tuple[UUID, PushSendResult]]]] = []
    for notif_id, sub_pairs, payload in claimed:
        # Recheck the lease after claiming. A schedule edit may have cancelled this notification.
        deliverable = db.scalar(select(Notification.id).outerjoin(DoseRecord, DoseRecord.id == Notification.dose_record_id)
            .outerjoin(MedicationSchedule, MedicationSchedule.id == DoseRecord.schedule_id)
            .outerjoin(Medicine, Medicine.id == MedicationSchedule.medicine_id)
            .where(Notification.id == notif_id, Notification.status == NotificationStatus.PENDING,
                   Notification.scheduled_at == current_utc + _CLAIM_LEASE,
                   or_(DoseRecord.id.is_(None), DoseRecord.status.not_in(_OBSOLETE_DOSE_STATUSES)
                       & MedicationSchedule.is_active.is_(True) & Medicine.is_active.is_(True))))
        if commit_phases:
            db.commit()
        if deliverable is None:
            summary.notifications_suppressed += 1
            continue
        per_device: list[tuple[UUID, PushSendResult]] = []
        for sub_id, sub in sub_pairs:
            result = active_send_fn(sub, payload, resolved_settings)
            per_device.append((sub_id, result))
        delivery_results.append((notif_id, per_device))

    # Phase 3: Persist delivery outcomes in a short transaction.
    for notif_id, per_device in delivery_results:
        notif = db.get(Notification, notif_id, with_for_update=True, populate_existing=True)
        if notif is None or notif.status != NotificationStatus.PENDING or notif.scheduled_at != current_utc + _CLAIM_LEASE:
            continue

        any_sent = False
        any_transient = False
        max_retry_after: int | None = None

        for sub_id, res in per_device:
            sub = db.get(PushSubscription, sub_id)
            if res.outcome == "sent":
                any_sent = True
                if sub is not None:
                    sub.last_used_at = current_utc
            elif res.outcome == "expired":
                if sub is not None and sub.is_active:
                    sub.is_active = False
                    summary.subscriptions_deactivated += 1
                    sub_host = urlparse(sub.endpoint).hostname or "unknown"
                    logger.info(
                        "Deactivated push subscription: host=%s reason=http_%s",
                        sub_host,
                        res.status_code,
                    )
            elif res.outcome in {"transient_error", "rate_limited"}:
                any_transient = True
                if res.retry_after_seconds is not None:
                    max_retry_after = max(max_retry_after or 0, res.retry_after_seconds)

        if any_sent:
            notif.status = NotificationStatus.SENT
            notif.sent_at = current_utc
            summary.notifications_sent += 1
        elif any_transient and (notif.retry_count + 1) < max_retries:
            notif.retry_count += 1
            delay = _backoff_seconds(notif.retry_count, max_retry_after)
            notif.scheduled_at = current_utc + timedelta(seconds=delay)
            summary.notifications_retried += 1
            logger.info(
                "Retry scheduled for push notification: retry_count=%d delay_seconds=%d",
                notif.retry_count,
                delay,
            )
        else:
            notif.retry_count += 1
            notif.status = NotificationStatus.FAILED
            summary.notifications_failed += 1
            logger.warning(
                "Push notification failed permanently: retry_count=%d any_transient=%s",
                notif.retry_count,
                any_transient,
            )

    if commit_phases:
        db.commit()
    else:
        db.flush()

    logger.info(
        "Push dispatch complete: checked=%d sent=%d suppressed=%d retried=%d failed=%d deactivated=%d",
        summary.notifications_checked,
        summary.notifications_sent,
        summary.notifications_suppressed,
        summary.notifications_retried,
        summary.notifications_failed,
        summary.subscriptions_deactivated,
    )
    return summary
