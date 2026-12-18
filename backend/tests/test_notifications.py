import base64
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi import HTTPException
import pytest
from sqlalchemy import select

from app.config import Settings
from app.models import Notification, PushSubscription, User
from app.models.accounts import UserRole
from app.models.notifications import NotificationStatus, NotificationType
from app.services.web_push import (
    build_push_payload, generate_vapid_keypair, is_vapid_configured, validate_push_endpoint, validate_push_keys,
)

API = "/api/v1"
CSRF_COOKIE = "__Host-medicine_csrf"
PASSWORD = "test-only strong password"


def _csrf(client) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies[CSRF_COOKIE]}


def _register(client, role: str, email: str, name: str = "User") -> dict:
    resp = client.post(
        f"{API}/sessions",
        json={"mode": "register", "role": role, "email": email, "name": name, "password": PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _valid_keys() -> dict[str, str]:
    p256dh = base64.urlsafe_b64encode(b"\x04" + b"\x01" * 64).decode().rstrip("=")
    auth = base64.urlsafe_b64encode(b"\x02" * 16).decode().rstrip("=")
    return {"p256dh": p256dh, "auth": auth}


# --- Pure unit tests (no database required) ---


def test_vapid_generation_and_endpoint_validation() -> None:
    pub, priv = generate_vapid_keypair()
    assert len(pub) >= 80
    assert len(priv) >= 40
    assert pub != priv

    unconfigured = Settings(_env_file=None)
    assert is_vapid_configured(unconfigured) is False

    configured = Settings(
        _env_file=None,
        vapid_public_key=pub,
        vapid_private_key=priv,
        vapid_subject="mailto:test@example.com",
    )
    assert is_vapid_configured(configured) is True

    assert validate_push_endpoint("https://fcm.googleapis.com/fcm/send/abc") == "https://fcm.googleapis.com/fcm/send/abc"
    for bad in (
        "http://fcm.googleapis.com/fcm/send/abc",
        "https://localhost/push",
        "https://127.0.0.1/push",
        "https://169.254.169.254/latest/meta-data",
        "https://evil.internal/push",
        "https://untrusted.example.com/push",
    ):
        with pytest.raises(HTTPException) as exc:
            validate_push_endpoint(bad)
        assert exc.value.status_code == 422

    keys = _valid_keys()
    assert validate_push_keys(keys["p256dh"], keys["auth"]) == (keys["p256dh"], keys["auth"])
    with pytest.raises(HTTPException):
        validate_push_keys("bad", "bad")


def test_privacy_preserving_push_payload_has_no_sensitive_data() -> None:
    notif = Notification(
        id=uuid4(),
        recipient_id=uuid4(),
        dose_record_id=uuid4(),
        medicine_id=uuid4(),
        type=NotificationType.MEDICATION_REMINDER,
        title="Dolo 650 for Meera",
        message="Take Dolo 650",
        scheduled_at=datetime(2026, 12, 18, 3, 0, tzinfo=UTC),
        deduplication_key="k1",
        context={"preferred_language": "en", "patient_id": str(uuid4())},
    )
    payload = build_push_payload(notif)
    assert payload["title"] == "Medicine reminder"
    assert "Dolo" not in payload["title"] and "Dolo" not in payload["body"]
    assert "Meera" not in payload["title"] and "Meera" not in payload["body"]
    assert payload["data"]["url"] == "/#/patient"


# --- PostgreSQL API integration tests ---


def test_notifications_inbox_isolation_and_idempotent_read(clients, postgres_sessions) -> None:
    u1 = clients()
    u1_ws = _register(u1, "patient", "n1@example.test", "User 1")
    u2 = clients()
    u2_ws = _register(u2, "patient", "n2@example.test", "User 2")

    with postgres_sessions() as db:
        n1 = Notification(
            recipient_id=u1_ws["session"]["id"],
            type=NotificationType.MEDICATION_REMINDER,
            title="Medicine reminder",
            message="Please open the app.",
            scheduled_at=datetime.now(UTC) - timedelta(minutes=2),
            deduplication_key=f"test-{uuid4().hex}",
            context={},
        )
        n2 = Notification(
            recipient_id=u2_ws["session"]["id"],
            type=NotificationType.CAREGIVER_ALERT if hasattr(NotificationType, "CAREGIVER_ALERT") else NotificationType.UNCONFIRMED_DOSE_ALERT,
            title="Family care update",
            message="Check in.",
            scheduled_at=datetime.now(UTC),
            deduplication_key=f"test-{uuid4().hex}",
            context={},
        )
        db.add_all([n1, n2])
        db.commit()
        n1_id, n2_id = n1.id, n2.id

    list1 = u1.get(f"{API}/notifications").json()
    assert list1["unread_count"] == 1
    assert len(list1["notifications"]) == 1
    assert list1["notifications"][0]["id"] == str(n1_id)

    # Cross-user isolation
    assert u1.patch(f"{API}/notifications/{n2_id}/read", headers=_csrf(u1)).status_code == 404

    # Missing CSRF rejected
    assert u1.patch(f"{API}/notifications/{n1_id}/read").status_code == 403

    # Mark read + idempotent repeat
    r1 = u1.patch(f"{API}/notifications/{n1_id}/read", headers=_csrf(u1))
    assert r1.status_code == 200
    assert r1.json()["idempotent"] is False
    r2 = u1.patch(f"{API}/notifications/{n1_id}/read", headers=_csrf(u1))
    assert r2.status_code == 200
    assert r2.json()["idempotent"] is True
    assert u1.get(f"{API}/notifications?unread_only=true").json()["notifications"] == []


def test_push_public_key_subscribe_multiple_devices_and_account_isolation(clients, postgres_sessions) -> None:
    u1 = clients()
    _register(u1, "patient", "sub1@example.test", "Sub 1")
    u2 = clients()
    _register(u2, "patient", "sub2@example.test", "Sub 2")

    # Missing VAPID config in test fixture
    pk = u1.get(f"{API}/push/public-key")
    assert pk.status_code == 200
    assert pk.json() == {"configured": False, "public_key": None}
    assert "vapid_private_key" not in pk.text

    keys = _valid_keys()
    ep1 = f"https://fcm.googleapis.com/fcm/send/{uuid4().hex}"
    ep2 = f"https://updates.push.services.mozilla.com/wpush/v2/{uuid4().hex}"

    # Missing CSRF rejected
    assert u1.post(f"{API}/push/subscribe", json={"endpoint": ep1, "keys": keys}).status_code == 403

    # Invalid / unsafe endpoints rejected
    assert u1.post(f"{API}/push/subscribe", json={"endpoint": "http://localhost/x", "keys": keys}, headers=_csrf(u1)).status_code == 422

    # Subscribe two devices for u1 (and duplicate subscribe updates idempotently)
    assert u1.post(f"{API}/push/subscribe", json={"endpoint": ep1, "keys": keys}, headers=_csrf(u1)).status_code == 201
    assert u1.post(f"{API}/push/subscribe", json={"endpoint": ep1, "keys": keys}, headers=_csrf(u1)).status_code == 201
    assert u1.post(f"{API}/push/subscribe", json={"endpoint": ep2, "keys": keys}, headers=_csrf(u1)).status_code == 201

    # u2 cannot hijack active ep1 or unsubscribe u1's ep1
    assert u2.post(f"{API}/push/subscribe", json={"endpoint": ep1, "keys": keys}, headers=_csrf(u2)).status_code == 409
    unsub_other = u2.post(f"{API}/push/unsubscribe", json={"endpoint": ep1}, headers=_csrf(u2))
    assert unsub_other.status_code == 200
    assert unsub_other.json()["deactivated"] is False

    # u1 unsubscribes ep1 -> now u2 can safely claim shared device ep1
    unsub_own = u1.post(f"{API}/push/unsubscribe", json={"endpoint": ep1}, headers=_csrf(u1))
    assert unsub_own.status_code == 200
    assert unsub_own.json() == {"deactivated": True, "idempotent": False}
    assert u2.post(f"{API}/push/subscribe", json={"endpoint": ep1, "keys": keys}, headers=_csrf(u2)).status_code == 201

    with postgres_sessions() as db:
        subs = db.scalars(select(PushSubscription)).all()
        assert len(subs) == 2
