from datetime import UTC, datetime
import logging
import secrets
import time
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from app.api.dependencies import AppSettings, Db
from app.services.notification_dispatcher import dispatch_pending_notifications
from app.services.reminder_scheduler import run_reminder_cycle

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/internal", tags=["internal"])


class InternalReminderRunResponse(BaseModel):
    status: Literal["success", "partial_failure"]
    doses_processed: int
    initial_reminders: int
    repeat_reminders: int
    snooze_reminders: int
    doses_marked_unconfirmed: int
    caregiver_alerts: int
    stock_alerts: int
    duplicates_prevented: int
    reminder_errors: int
    push_sent: int
    push_retried: int
    push_failed: int
    push_suppressed: int
    subscriptions_deactivated: int
    duration_ms: int


def require_scheduler_secret(
    settings: AppSettings,
    x_scheduler_secret: str | None = Header(default=None, alias="X-Scheduler-Secret"),
) -> None:
    configured = settings.scheduler_secret.get_secret_value().strip() if settings.scheduler_secret else ""
    if not configured:
        raise HTTPException(503, "Scheduler endpoint is not configured.")
    if not x_scheduler_secret or not x_scheduler_secret.strip():
        raise HTTPException(403, "Scheduler authentication failed.")
    if not secrets.compare_digest(configured.encode("utf-8"), x_scheduler_secret.encode("utf-8")):
        raise HTTPException(403, "Scheduler authentication failed.")


@router.post("/reminders/run", include_in_schema=False)
def run_internal_reminders(
    db: Db,
    settings: AppSettings,
    _: None = Depends(require_scheduler_secret),
) -> InternalReminderRunResponse:
    started = time.monotonic()
    now_utc = datetime.now(UTC)

    try:
        reminder_summary = run_reminder_cycle(db, now_utc=now_utc)
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("Internal reminder cycle failed.")
        raise HTTPException(500, "Reminder cycle failed.") from None

    try:
        dispatch_summary = dispatch_pending_notifications(
            db,
            now_utc=now_utc,
            settings=settings,
            commit_phases=True,
        )
    except Exception:
        db.rollback()
        logger.exception("Internal notification dispatch failed after reminder commit.")
        raise HTTPException(500, "Notification dispatch failed.") from None

    duration_ms = max(0, int((time.monotonic() - started) * 1000))
    has_partial_failure = reminder_summary.errors > 0 or dispatch_summary.notifications_failed > 0

    return InternalReminderRunResponse(
        status="partial_failure" if has_partial_failure else "success",
        doses_processed=reminder_summary.doses_processed,
        initial_reminders=reminder_summary.initial_reminders_created,
        repeat_reminders=reminder_summary.repeat_reminders_created,
        snooze_reminders=reminder_summary.snooze_reminders_created,
        doses_marked_unconfirmed=reminder_summary.doses_marked_unconfirmed,
        caregiver_alerts=reminder_summary.caregiver_alerts_created,
        stock_alerts=reminder_summary.low_stock_alerts_created,
        duplicates_prevented=reminder_summary.duplicates_prevented,
        reminder_errors=reminder_summary.errors,
        push_sent=dispatch_summary.notifications_sent,
        push_retried=dispatch_summary.notifications_retried,
        push_failed=dispatch_summary.notifications_failed,
        push_suppressed=dispatch_summary.notifications_suppressed,
        subscriptions_deactivated=dispatch_summary.subscriptions_deactivated,
        duration_ms=duration_ms,
    )
