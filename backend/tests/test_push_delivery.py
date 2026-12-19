from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import event, select

from app.config import Settings
from app.models import DoseRecord, MedicationSchedule, Medicine, Notification, PatientProfile, PushSubscription, User
from app.models.accounts import PatientStatus, UserRole
from app.models.doses import DoseStatus
from app.models.notifications import NotificationStatus, NotificationType
from app.services.dose_generator import generate_doses_for_date
from app.services.notification_dispatcher import dispatch_pending_notifications
from app.services.schedule_reconciliation import discontinue_schedule
from app.services.web_push import PushSendResult, generate_vapid_keypair


def _vapid_settings() -> Settings:
    pub, priv = generate_vapid_keypair()
    return Settings(
        _env_file=None,
        vapid_public_key=pub,
        vapid_private_key=priv,
        vapid_subject="mailto:test@example.com",
    )


def _seed_user_with_notif(
    db,
    *,
    notif_type: NotificationType = NotificationType.MEDICATION_REMINDER,
    dose_status: DoseStatus | None = None,
    sub_count: int = 1,
) -> tuple[User, PatientProfile, Notification, list[PushSubscription]]:
    user = User(full_name="User", email=f"u-{uuid4().hex}@example.test", role=UserRole.PATIENT)
    db.add(user)
    db.flush()
    patient = PatientProfile(user_id=user.id, created_by=user.id, full_name="Patient", status=PatientStatus.ACTIVE)
    db.add(patient)
    db.flush()

    dose_id = None
    med_id = None
    if dose_status is not None:
        med = Medicine(patient_id=patient.id, brand_name="Dolo", is_active=True)
        db.add(med)
        db.flush()
        med_id = med.id
        sched = MedicationSchedule(
            medicine_id=med.id,
            scheduled_time=time(8, 0),
            dose_quantity=Decimal("1"),
            dose_unit="tablet",
            start_date=date(2026, 12, 1),
            is_active=True,
        )
        db.add(sched)
        db.flush()
        generate_doses_for_date(db, date(2026, 12, 18), patient_id=patient.id)
        dose = db.scalar(select(DoseRecord).where(DoseRecord.schedule_id == sched.id))
        dose.status = dose_status
        dose_id = dose.id

    subs = []
    for i in range(sub_count):
        sub = PushSubscription(
            user_id=user.id,
            endpoint=f"https://fcm.googleapis.com/fcm/send/{uuid4().hex}-{i}",
            p256dh="B" * 87,
            auth="A" * 22,
            is_active=True,
        )
        db.add(sub)
        subs.append(sub)

    notif = Notification(
        recipient_id=user.id,
        dose_record_id=dose_id,
        medicine_id=med_id,
        type=notif_type,
        title="Medicine reminder",
        message="Open app",
        scheduled_at=datetime(2026, 12, 18, 2, 30, tzinfo=UTC),
        deduplication_key=f"disp-{uuid4().hex}",
        context={"patient_id": str(patient.id), "preferred_language": "en"},
    )
    db.add(notif)
    db.commit()
    return user, patient, notif, subs


def test_dispatch_success_expired_transient_rate_limit_and_partial_success(postgres_sessions) -> None:
    t0 = datetime(2026, 12, 18, 3, 0, tzinfo=UTC)
    settings = _vapid_settings()

    # 1. Missing VAPID config
    with postgres_sessions() as db:
        s_unconf = dispatch_pending_notifications(db, t0, settings=Settings(_env_file=None))
        assert s_unconf.skipped_unconfigured == 1

    # 2. Partial success across 2 devices (one sent, one 410 expired)
    with postgres_sessions() as db:
        _, _, notif, subs = _seed_user_with_notif(db, sub_count=2)
        sub0_id, sub1_id, notif_id = subs[0].id, subs[1].id, notif.id

        def send_partial(sub: PushSubscription, payload, cfg) -> PushSendResult:
            if sub.id == sub0_id:
                return PushSendResult(outcome="sent", status_code=201)
            return PushSendResult(outcome="expired", status_code=410)

        res = dispatch_pending_notifications(db, t0, settings=settings, send_fn=send_partial)
        assert res.notifications_sent == 1
        assert res.subscriptions_deactivated == 1
        assert db.get(Notification, notif_id).status == NotificationStatus.SENT
        assert db.get(PushSubscription, sub1_id).is_active is False

        # Duplicate dispatch sends nothing
        res_dup = dispatch_pending_notifications(db, t0 + timedelta(seconds=10), settings=settings, send_fn=send_partial)
        assert res_dup.notifications_sent == 0

    # 3. Rate limit (429) & transient error retry with backoff
    with postgres_sessions() as db:
        _, _, notif, _ = _seed_user_with_notif(db, sub_count=1)
        notif_id = notif.id

        res_rl = dispatch_pending_notifications(
            db,
            t0,
            settings=settings,
            send_fn=lambda *_: PushSendResult(outcome="rate_limited", status_code=429, retry_after_seconds=120),
        )
        assert res_rl.notifications_retried == 1
        reloaded = db.get(Notification, notif_id)
        assert reloaded.status == NotificationStatus.PENDING
        assert reloaded.retry_count == 1
        assert reloaded.scheduled_at == t0 + timedelta(seconds=120)


def test_dispatch_suppression_no_subs_prefs_and_concurrency(postgres_sessions) -> None:
    t0 = datetime(2026, 12, 18, 3, 0, tzinfo=UTC)
    settings = _vapid_settings()

    with postgres_sessions() as db:
        # Obsolete reminder for taken dose is suppressed
        _, _, notif_taken, _ = _seed_user_with_notif(db, dose_status=DoseStatus.TAKEN, sub_count=1)
        # User without push subscriptions is handled gracefully
        _, _, notif_nosub, _ = _seed_user_with_notif(db, sub_count=0)
        taken_id, nosub_id = notif_taken.id, notif_nosub.id

        res = dispatch_pending_notifications(
            db, t0, settings=settings, send_fn=lambda *_: PushSendResult(outcome="sent", status_code=201)
        )
        assert res.notifications_suppressed == 1
        assert res.skipped_no_subscriptions == 1
        assert db.get(Notification, taken_id).status == NotificationStatus.CANCELLED
        assert db.get(Notification, nosub_id).status == NotificationStatus.PENDING

    # Concurrent dispatcher execution sends exactly once
    with postgres_sessions() as db:
        _, _, notif_conc, _ = _seed_user_with_notif(db, sub_count=1)
        conc_id = notif_conc.id

    def worker() -> int:
        with postgres_sessions() as s:
            r = dispatch_pending_notifications(
                s, t0, settings=settings, send_fn=lambda *_: PushSendResult(outcome="sent", status_code=201)
            )
            return r.notifications_sent

    with ThreadPoolExecutor(max_workers=2) as pool:
        sent_counts = list(pool.map(lambda _: worker(), range(2)))
    assert sum(sent_counts) == 1
    with postgres_sessions() as db:
        assert db.get(Notification, conc_id).status == NotificationStatus.SENT


def test_dispatch_rechecks_claim_after_schedule_discontinuation(postgres_sessions) -> None:
    t0 = datetime(2026, 12, 18, 3, 0, tzinfo=UTC)
    with postgres_sessions() as db:
        _, _, notice, _ = _seed_user_with_notif(db, dose_status=DoseStatus.PENDING)
        notice_id = notice.id
        schedule_id = db.get(DoseRecord, notice.dose_record_id).schedule_id

        def cancel_after_claim(_):
            with postgres_sessions.begin() as writer:
                discontinue_schedule(writer, writer.get(MedicationSchedule, schedule_id, with_for_update=True))

        def unexpected_send(*_):
            raise AssertionError("The cancelled reminder was dispatched.")

        event.listen(db, "after_commit", cancel_after_claim, once=True)
        result = dispatch_pending_notifications(db, t0, settings=_vapid_settings(), send_fn=unexpected_send)
        assert result.notifications_suppressed == 1
        assert db.get(Notification, notice_id).status == NotificationStatus.CANCELLED
