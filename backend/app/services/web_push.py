from __future__ import annotations

import base64
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
import ipaddress
import json
import logging
from typing import Any, Literal
from urllib.parse import urlparse

from cryptography.hazmat.primitives import serialization
from fastapi import HTTPException
from py_vapid import Vapid02
from py_vapid.utils import b64urlencode
from pywebpush import WebPushException, webpush
import requests

from app.config import Settings
from app.models import Notification, PushSubscription
from app.models.accounts import PreferredLanguage
from app.models.notifications import NotificationType

logger = logging.getLogger(__name__)

PushOutcome = Literal["sent", "expired", "rate_limited", "transient_error", "permanent_error"]

_TRUSTED_PUSH_EXACT_HOSTS = frozenset(
    {
        "fcm.googleapis.com",
        "android.googleapis.com",
        "updates.push.services.mozilla.com",
    }
)
_TRUSTED_PUSH_SUFFIXES = (
    ".push.services.mozilla.com",
    ".notify.windows.com",
    ".push.apple.com",
    ".push.samsung.com",
    ".autopush.prod.mozaws.net",
)

_LOCALIZED_MESSAGES: dict[str, dict[NotificationType, tuple[str, str]]] = {
    "en": {
        NotificationType.MEDICATION_REMINDER: (
            "Medicine reminder",
            "Please open the app to check your scheduled medicine.",
        ),
        NotificationType.REPEAT_REMINDER: (
            "Friendly reminder",
            "You have a medicine awaiting confirmation.",
        ),
        NotificationType.SNOOZE_REMINDER: (
            "Medicine reminder",
            "Your snoozed medicine reminder is ready.",
        ),
        NotificationType.UNCONFIRMED_DOSE_ALERT: (
            "Family care update",
            "A scheduled medicine has not been confirmed yet.",
        ),
        NotificationType.LOW_STOCK_ALERT: (
            "Medicine supply reminder",
            "Please review your available medicine supplies.",
        ),
        NotificationType.WINTER_LOW_STOCK_ALERT: (
            "Medicine supply reminder",
            "Please review your available medicine supplies.",
        ),
    },
    "hi": {
        NotificationType.MEDICATION_REMINDER: (
            "दवा की याद दिलाना",
            "अपनी निर्धारित दवा देखने के लिए ऐप खोलें।",
        ),
        NotificationType.REPEAT_REMINDER: (
            "दवा की याद",
            "आपकी एक दवा की पुष्टि अभी बाकी है।",
        ),
        NotificationType.SNOOZE_REMINDER: (
            "दवा की याद दिलाना",
            "आपकी स्थगित दवा का समय हो गया है।",
        ),
        NotificationType.UNCONFIRMED_DOSE_ALERT: (
            "देखभाल अपडेट",
            "एक निर्धारित दवा की अभी तक पुष्टि नहीं हुई है।",
        ),
        NotificationType.LOW_STOCK_ALERT: (
            "दवा स्टॉक सूचना",
            "कृपया अपनी उपलब्ध दवाओं की मात्रा जांचें।",
        ),
        NotificationType.WINTER_LOW_STOCK_ALERT: (
            "दवा स्टॉक सूचना",
            "कृपया अपनी उपलब्ध दवाओं की मात्रा जांचें।",
        ),
    },
    "mr": {
        NotificationType.MEDICATION_REMINDER: (
            "औषधाची आठवण",
            "तुमचे नियोजित औषध पाहण्यासाठी अ‍ॅप उघडा.",
        ),
        NotificationType.REPEAT_REMINDER: (
            "औषधाची आठवण",
            "तुमच्या एका औषधाची नोंद अद्याप बाकी आहे.",
        ),
        NotificationType.SNOOZE_REMINDER: (
            "औषधाची आठवण",
            "तुमच्या पुढे ढकललेल्या औषधाची वेळ झाली आहे.",
        ),
        NotificationType.UNCONFIRMED_DOSE_ALERT: (
            "काळजी अपडेट",
            "नियोजित औषधाची अद्याप खात्री झालेली नाही.",
        ),
        NotificationType.LOW_STOCK_ALERT: (
            "औषध साठा सूचना",
            "कृपया तुमच्या उपलब्ध औषधांचा साठा तपासा.",
        ),
        NotificationType.WINTER_LOW_STOCK_ALERT: (
            "औषध साठा सूचना",
            "कृपया तुमच्या उपलब्ध औषधांचा साठा तपासा.",
        ),
    },
}


@dataclass(frozen=True, slots=True)
class PushSendResult:
    outcome: PushOutcome
    status_code: int | None = None
    retry_after_seconds: int | None = None


def is_vapid_configured(settings: Settings) -> bool:
    return bool(
        settings.vapid_public_key
        and settings.vapid_public_key.strip()
        and settings.vapid_private_key
        and settings.vapid_private_key.get_secret_value().strip()
        and settings.vapid_subject
        and settings.vapid_subject.strip()
    )


def validate_push_endpoint(endpoint: str) -> str:
    parsed = urlparse(endpoint.strip())
    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
        raise HTTPException(422, "Push endpoint must be a valid HTTPS URL.")
    if parsed.port not in (None, 443):
        raise HTTPException(422, "Push endpoint port is not supported.")

    host = (parsed.hostname or "").lower().rstrip(".")
    if not host or host in {"localhost", "127.0.0.1", "::1"} or host.endswith((".local", ".internal")):
        raise HTTPException(422, "Push endpoint host is not allowed.")

    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise HTTPException(422, "IP-literal push endpoints are not allowed.")

    if host not in _TRUSTED_PUSH_EXACT_HOSTS and not any(host.endswith(suffix) for suffix in _TRUSTED_PUSH_SUFFIXES):
        raise HTTPException(422, "Unsupported push service endpoint.")

    return endpoint.strip()


def _decode_base64url(value: str, *, field_name: str) -> bytes:
    cleaned = value.strip()
    padding = "=" * (-len(cleaned) % 4)
    try:
        return base64.urlsafe_b64decode(cleaned + padding)
    except Exception:
        raise HTTPException(422, f"Invalid push subscription {field_name} key.") from None


def validate_push_keys(p256dh: str, auth: str) -> tuple[str, str]:
    p256dh_bytes = _decode_base64url(p256dh, field_name="p256dh")
    auth_bytes = _decode_base64url(auth, field_name="auth")
    if len(p256dh_bytes) != 65 or p256dh_bytes[0] != 0x04:
        raise HTTPException(422, "Invalid push subscription p256dh key.")
    if len(auth_bytes) != 16:
        raise HTTPException(422, "Invalid push subscription auth key.")
    return p256dh.strip(), auth.strip()


def build_push_payload(notification: Notification) -> dict[str, Any]:
    """Build a privacy-preserving, localized lock-screen push payload."""
    lang = str(notification.context.get("preferred_language") or PreferredLanguage.ENGLISH.value)
    messages = _LOCALIZED_MESSAGES.get(lang, _LOCALIZED_MESSAGES["en"])
    title, body = messages.get(
        notification.type,
        ("Medicine reminder", "Please open the app to check your scheduled medicine."),
    )

    if notification.type == NotificationType.UNCONFIRMED_DOSE_ALERT:
        target_url = "/#/caregiver"
    elif notification.type in {NotificationType.LOW_STOCK_ALERT, NotificationType.WINTER_LOW_STOCK_ALERT}:
        target_url = "/#/patient"
    else:
        target_url = "/#/patient"

    tag = (
        f"dose-{notification.dose_record_id}-{notification.type.value}"
        if notification.dose_record_id is not None
        else f"notif-{notification.id}"
    )

    return {
        "title": title,
        "body": body,
        "tag": tag,
        "data": {
            "notification_id": str(notification.id),
            "type": notification.type.value,
            "url": target_url,
        },
    }


def _parse_retry_after(header_value: str | None) -> int | None:
    if not header_value:
        return None
    stripped = header_value.strip()
    if stripped.isdigit():
        return max(1, min(int(stripped), 3600))
    try:
        target = parsedate_to_datetime(stripped)
        from datetime import UTC, datetime

        delta = int((target.astimezone(UTC) - datetime.now(UTC)).total_seconds())
        return max(1, min(delta, 3600))
    except Exception:
        return None


def send_web_push(
    subscription: PushSubscription,
    payload: dict[str, Any],
    settings: Settings,
    *,
    timeout_seconds: float = 10.0,
) -> PushSendResult:
    if not is_vapid_configured(settings):
        raise RuntimeError("VAPID keys are not configured.")

    host = urlparse(subscription.endpoint).hostname or "unknown"
    try:
        webpush(
            subscription_info={
                "endpoint": subscription.endpoint,
                "keys": {"p256dh": subscription.p256dh, "auth": subscription.auth},
            },
            data=json.dumps(payload),
            vapid_private_key=settings.vapid_private_key.get_secret_value(),
            vapid_claims={"sub": settings.vapid_subject},
            timeout=timeout_seconds,
        )
        return PushSendResult(outcome="sent", status_code=201)
    except WebPushException as exc:
        resp = exc.response
        status_code = getattr(resp, "status_code", None)
        if status_code in {404, 410}:
            outcome: PushOutcome = "expired"
            result = PushSendResult(outcome=outcome, status_code=status_code)
        elif status_code == 429:
            outcome = "rate_limited"
            retry_after = _parse_retry_after(resp.headers.get("Retry-After") if resp is not None else None)
            result = PushSendResult(outcome=outcome, status_code=429, retry_after_seconds=retry_after)
        elif status_code is not None and status_code >= 500:
            outcome = "transient_error"
            result = PushSendResult(outcome=outcome, status_code=status_code)
        elif status_code is not None and 400 <= status_code < 500:
            outcome = "permanent_error"
            result = PushSendResult(outcome=outcome, status_code=status_code)
        else:
            outcome = "transient_error"
            result = PushSendResult(outcome=outcome)
        logger.warning("Web Push delivery error: host=%s status=%s outcome=%s", host, status_code, outcome)
        return result
    except (requests.RequestException, TimeoutError, OSError) as exc:
        logger.warning("Web Push network error: host=%s error_type=%s", host, type(exc).__name__)
        return PushSendResult(outcome="transient_error")
    except ValueError:
        logger.warning("Web Push malformed subscription: host=%s", host)
        return PushSendResult(outcome="permanent_error")


def generate_vapid_keypair() -> tuple[str, str]:
    """Generate a URL-safe base64 VAPID (public_key, private_key) pair."""
    vapid = Vapid02()
    vapid.generate_keys()
    public_key = b64urlencode(
        vapid.public_key.public_bytes(
            serialization.Encoding.X962,
            serialization.PublicFormat.UncompressedPoint,
        )
    )
    private_key = b64urlencode(
        vapid.private_key.private_numbers().private_value.to_bytes(32, "big")
    )
    return public_key, private_key


if __name__ == "__main__":
    pub, priv = generate_vapid_keypair()
    print(f"VAPID_PUBLIC_KEY={pub}")
    print(f"VAPID_PRIVATE_KEY={priv}")
    print("VAPID_SUBJECT=mailto:admin@example.com")
