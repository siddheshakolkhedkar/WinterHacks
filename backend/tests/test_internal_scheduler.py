from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from unittest.mock import Mock
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from sqlalchemy import select

import app.api.internal as internal_api
from app.config import Settings, get_settings
from app.main import app
from app.models import (
    CaregiverLink, ColdWaveEvent, DoseRecord, MedicationSchedule, Medicine, Notification, PatientProfile,
    PushSubscription, User,
)
from app.models.accounts import LinkStatus, PatientStatus, UserRole
from app.models.care import ColdWaveSource
from app.models.doses import DoseStatus
from app.models.notifications import NotificationStatus, NotificationType
from app.services.notification_dispatcher import DispatchSummary
from app.services.reminder_scheduler import ReminderCycleSummary
from app.services.web_push import PushSendResult, generate_vapid_keypair

API = "/api/v1"
ENDPOINT = f"{API}/internal/reminders/run"
TEST_SCHEDULER_SECRET = "test-only-scheduler-secret-value-at-least-32-bytes"
KOLKATA = ZoneInfo("Asia/Kolkata")
RUN_AT = datetime(2026, 12, 19, 2, 30, tzinfo=UTC)


def _settings_with_secret(secret: str | None, *, with_vapid: bool = False) -> Settings:
    if with_vapid:
        pub, priv = generate_vapid_keypair()
        return Settings(
            _env_file=None,
            app_env="production",
            frontend_url="https://testserver",
            jwt_secret_key="isolated-test-signing-key-that-is-at-least-32-bytes",
            scheduler_secret=secret,
            vapid_public_key=pub,
            vapid_private_key=priv,
            vapid_subject="mailto:test@example.com",
        )
    return Settings(
        _env_file=None,
        app_env="production",
        frontend_url="https://testserver",
        jwt_secret_key="isolated-test-signing-key-that-is-at-least-32-bytes",
        scheduler_secret=secret,
    )


def test_internal_endpoint_excluded_from_openapi_and_auth_guards(monkeypatch) -> None:
    # 22. Excluded from public OpenAPI schema
    schema_paths = app.openapi()["paths"]
    assert "/api/v1/internal/reminders/run" not in schema_paths

    called = False

    def spy_cycle(*args, **kwargs):
        nonlocal called
        called = True
        return ReminderCycleSummary()

    monkeypatch.setattr(internal_api, "run_reminder_cycle", spy_cycle)

    # 1, 2. Missing or whitespace server secret -> 503
    for server_secret in (None, "", "   "):
        app.dependency_overrides[get_settings] = lambda s=server_secret: _settings_with_secret(s)
        try:
            with TestClient(app, base_url="https://testserver") as c:
                r = c.post(ENDPOINT, headers={"X-Scheduler-Secret": TEST_SCHEDULER_SECRET})
                assert r.status_code == 503
                assert called is False
        finally:
            app.dependency_overrides.clear()

    # 3, 4, 5, 10. Missing, empty, or wrong header -> 403 and scheduler not invoked
    app.dependency_overrides[get_settings] = lambda: _settings_with_secret(TEST_SCHEDULER_SECRET)
    try:
        with TestClient(app, base_url="https://testserver") as c:
            assert c.post(ENDPOINT).status_code == 403
            assert c.post(ENDPOINT, headers={"X-Scheduler-Secret": ""}).status_code == 403
            assert c.post(ENDPOINT, headers={"X-Scheduler-Secret": "wrong-secret"}).status_code == 403
            assert called is False
    finally:
        app.dependency_overrides.clear()


def test_execution_order_commit_before_dispatch_and_rollback_on_db_error(monkeypatch) -> None:
    events: list[str] = []

    class FakeDb:
        def commit(self):
            events.append("commit")

        def rollback(self):
            events.append("rollback")

    def fake_cycle(db, *, now_utc):
        events.append("run_reminder_cycle")
        return ReminderCycleSummary(doses_processed=2, initial_reminders_created=1)

    def fake_dispatch(db, *, now_utc, settings, commit_phases):
        assert commit_phases is True
        events.append("dispatch_pending_notifications")
        return DispatchSummary(notifications_sent=1, notifications_failed=0)

    monkeypatch.setattr(internal_api, "run_reminder_cycle", fake_cycle)
    monkeypatch.setattr(internal_api, "dispatch_pending_notifications", fake_dispatch)

    from app.database import get_db

    app.dependency_overrides[get_db] = lambda: FakeDb()
    app.dependency_overrides[get_settings] = lambda: _settings_with_secret(TEST_SCHEDULER_SECRET)
    try:
        with TestClient(app, base_url="https://testserver") as c:
            # 6, 7, 8, 11, 12. Valid secret, no cookie, no CSRF, exact execution order
            resp = c.post(ENDPOINT, headers={"X-Scheduler-Secret": TEST_SCHEDULER_SECRET})
            assert resp.status_code == 200
            assert events == ["run_reminder_cycle", "commit", "dispatch_pending_notifications"]
            assert resp.json()["status"] == "success"
            assert resp.json()["push_sent"] == 1

            # 20. DB failure triggers rollback and 500 without leaking raw error details
            events.clear()

            def failing_cycle(db, *, now_utc):
                raise RuntimeError("sensitive db password leak")

            monkeypatch.setattr(internal_api, "run_reminder_cycle", failing_cycle)
            err_resp = c.post(ENDPOINT, headers={"X-Scheduler-Secret": TEST_SCHEDULER_SECRET})
            assert err_resp.status_code == 500
            assert "rollback" in events
            assert "sensitive db password leak" not in err_resp.text
    finally:
        app.dependency_overrides.clear()


def test_internal_scheduler_end_to_end_idempotency_cold_wave_stock_and_partial_push(
    clients, postgres_sessions, monkeypatch
) -> None:
    # 9. Existing browser authentication cannot bypass scheduler auth
    browser_client = clients()
    reg = browser_client.post(
        f"{API}/sessions",
        json={
            "mode": "register",
            "role": "patient",
            "email": "bypass@example.test",
            "name": "Patient Bypass",
            "password": "test-only strong password",
        },
    )
    assert reg.status_code == 200
    csrf_header = {"X-CSRF-Token": browser_client.cookies["__Host-medicine_csrf"]}

    settings = _settings_with_secret(TEST_SCHEDULER_SECRET, with_vapid=True)
    app.dependency_overrides[get_settings] = lambda: settings

    assert browser_client.post(ENDPOINT, headers=csrf_header).status_code == 403

    # Seed fictional patient, caregiver, Cold Wave event, low-stock medicine, due schedule, and push subscription
    now_utc = RUN_AT
    monkeypatch.setattr(internal_api, "datetime", Mock(now=lambda tz: now_utc.astimezone(tz)))
    now_ist = now_utc.astimezone(KOLKATA)
    due_time = (now_ist - timedelta(minutes=20)).time().replace(microsecond=0)
    due_date = (now_ist - timedelta(minutes=20)).date()

    with postgres_sessions() as db:
        cg = User(full_name="Caregiver", email=f"cg-{uuid4().hex}@example.test", role=UserRole.CAREGIVER)
        p_user = User(full_name="Patient", email=f"pat-{uuid4().hex}@example.test", role=UserRole.PATIENT)
        db.add_all([cg, p_user])
        db.flush()
        patient = PatientProfile(user_id=p_user.id, created_by=cg.id, full_name="Meera", status=PatientStatus.ACTIVE)
        db.add(patient)
        db.flush()
        db.add(
            CaregiverLink(
                patient_id=patient.id,
                caregiver_id=cg.id,
                status=LinkStatus.ACTIVE,
                accepted_at=now_utc - timedelta(days=1),
            )
        )
        db.add(
            ColdWaveEvent(
                patient_id=patient.id,
                source=ColdWaveSource.SIMULATION,
                activated_by=cg.id,
                started_at=now_utc - timedelta(hours=1),
                is_active=True,
            )
        )
        med = Medicine(
            patient_id=patient.id,
            brand_name="SecretMed 500",
            stock_quantity=Decimal("2.0000"),
            stock_unit="tablet",
            is_active=True,
        )
        db.add(med)
        db.flush()
        db.add(
            MedicationSchedule(
                medicine_id=med.id,
                scheduled_time=due_time,
                dose_quantity=Decimal("1.0000"),
                dose_unit="tablet",
                start_date=due_date - timedelta(days=1),
                is_active=True,
            )
        )
        db.add(
            PushSubscription(
                user_id=cg.id,
                endpoint="https://fcm.googleapis.com/fcm/send/cg-secret-endpoint",
                p256dh="B" * 87,
                auth="A" * 22,
                is_active=True,
            )
        )
        db.commit()
        patient_id = patient.id

    # Mock external Web Push network call
    push_calls: list[str] = []

    def mocked_send(sub, payload, cfg):
        push_calls.append(sub.endpoint)
        return PushSendResult(outcome="sent", status_code=201)

    monkeypatch.setattr("app.services.notification_dispatcher.send_web_push", mocked_send)

    # 13, 17, 18, 19, 22. Run internal scheduler endpoint
    lambda_client = clients()
    r1 = lambda_client.post(ENDPOINT, headers={"X-Scheduler-Secret": TEST_SCHEDULER_SECRET})
    assert r1.status_code == 200, r1.text
    body1 = r1.json()
    assert body1["status"] == "success"
    assert body1["caregiver_alerts"] >= 1
    assert body1["stock_alerts"] >= 1
    assert body1["push_sent"] >= 1
    assert len(push_calls) >= 1
    for sensitive in ("SecretMed", "Meera", "cg-secret-endpoint", TEST_SCHEDULER_SECRET):
        assert sensitive not in r1.text

    # 14, 15. Duplicate invocation prevents duplicate doses and notifications
    r2 = lambda_client.post(ENDPOINT, headers={"X-Scheduler-Secret": TEST_SCHEDULER_SECRET})
    assert r2.status_code == 200
    body2 = r2.json()
    assert body2["caregiver_alerts"] == 0
    assert body2["stock_alerts"] == 0
    assert body2["push_sent"] == 0

    with postgres_sessions() as db:
        doses = db.scalars(select(DoseRecord)).all()
        assert any(d.status == DoseStatus.UNCONFIRMED for d in doses)
        notifs = db.scalars(select(Notification)).all()
        assert any(n.type == NotificationType.WINTER_LOW_STOCK_ALERT for n in notifs)
        assert any(n.status == NotificationStatus.SENT for n in notifs)

    # 21. Partial push failure marks status="partial_failure" while preserving committed notifications
    with postgres_sessions() as db:
        p_user = db.scalar(select(User).where(User.email.like("pat-%")))
        db.add(
            PushSubscription(
                user_id=p_user.id,
                endpoint="https://fcm.googleapis.com/fcm/send/pat-fail",
                p256dh="B" * 87,
                auth="A" * 22,
                is_active=True,
            )
        )
        db.add(
            Notification(
                recipient_id=p_user.id,
                type=NotificationType.MEDICATION_REMINDER,
                title="Medicine reminder",
                message="Open app",
                scheduled_at=now_utc - timedelta(seconds=5),
                deduplication_key=f"partial-{uuid4().hex}",
                context={"patient_id": str(patient_id), "preferred_language": "en"},
            )
        )
        db.commit()

    monkeypatch.setattr(
        "app.services.notification_dispatcher.send_web_push",
        lambda sub, payload, cfg: PushSendResult(outcome="permanent_error", status_code=400),
    )
    r_fail = lambda_client.post(ENDPOINT, headers={"X-Scheduler-Secret": TEST_SCHEDULER_SECRET})
    assert r_fail.status_code == 200
    assert r_fail.json()["status"] == "partial_failure"
    assert r_fail.json()["push_failed"] >= 1


def test_concurrent_internal_scheduler_invocations(clients, postgres_sessions, monkeypatch) -> None:
    settings = _settings_with_secret(TEST_SCHEDULER_SECRET, with_vapid=True)
    app.dependency_overrides[get_settings] = lambda: settings

    now_utc = RUN_AT
    monkeypatch.setattr(internal_api, "datetime", Mock(now=lambda tz: now_utc.astimezone(tz)))
    now_ist = now_utc.astimezone(KOLKATA)
    due_time = now_ist.time().replace(microsecond=0)
    due_date = now_ist.date()

    with postgres_sessions() as db:
        p_user = User(full_name="Concurrent", email=f"conc-{uuid4().hex}@example.test", role=UserRole.PATIENT)
        db.add(p_user)
        db.flush()
        patient = PatientProfile(user_id=p_user.id, created_by=p_user.id, full_name="Conc", status=PatientStatus.ACTIVE)
        db.add(patient)
        db.flush()
        med = Medicine(patient_id=patient.id, brand_name="ConcMed", is_active=True)
        db.add(med)
        db.flush()
        db.add(
            MedicationSchedule(
                medicine_id=med.id,
                scheduled_time=due_time,
                dose_quantity=Decimal("1.0000"),
                dose_unit="tablet",
                start_date=due_date - timedelta(days=1),
                is_active=True,
            )
        )
        db.commit()

    monkeypatch.setattr(
        "app.services.notification_dispatcher.send_web_push",
        lambda sub, payload, cfg: PushSendResult(outcome="sent", status_code=201),
    )

    def invoke() -> int:
        c = clients()
        r = c.post(ENDPOINT, headers={"X-Scheduler-Secret": TEST_SCHEDULER_SECRET})
        assert r.status_code == 200, r.text
        return r.json()["initial_reminders"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        counts = list(pool.map(lambda _: invoke(), range(2)))

    assert sum(counts) == 1
    with postgres_sessions() as db:
        assert len(db.scalars(select(DoseRecord)).all()) == 1
        assert len(db.scalars(select(Notification)).all()) == 1
