from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import re
from threading import Barrier
from uuid import UUID

import pytest
from fastapi import Response
from sqlalchemy import func, select

from app.config import get_settings
from app.core.security import issue_session
from app.main import app
from app.models import AuthSession, CaregiverLink, DoseRecord, PatientInvitation, PatientProfile, User
from app.models.accounts import PatientStatus, UserRole

API = "/api/v1"
SESSION_COOKIE = "__Host-medicine_session"
CSRF_COOKIE = "__Host-medicine_csrf"
PASSWORD = "test-only strong password"
INVITED_EMAIL = "invited@example.test"
NEW_CREDENTIALS = {"email": INVITED_EMAIL, "password": PASSWORD, "password_confirmation": PASSWORD}
PROFILE = {"name": "Patient Example", "city": "Pune", "language": "mr"}


def csrf(client):
    return {"X-CSRF-Token": client.cookies[CSRF_COOKIE]}


def register(client, role="caregiver", email="caregiver@example.test"):
    response = client.post(API + "/sessions", json={
        "mode": "register", "role": role, "email": email, "name": "Account Example", "password": PASSWORD,
    })
    assert response.status_code == 200, response.text
    return response


def setup_patient(client, body=PROFILE):
    response = client.post(API + "/caregiver/patients", json=body, headers=csrf(client))
    assert response.status_code == 201, response.text
    return response.json()["patient"]


def invite(client, patient):
    response = client.post(f"{API}/caregiver/patients/{patient['id']}/invite", headers=csrf(client))
    assert response.status_code == 201, response.text
    data = response.json()
    assert data["workspace"]["invitations"][-1].keys() == {"id", "expires", "status", "used"}
    return data["invitation"]


def lookup(client, credential):
    return client.post(API + "/invitations/lookup", json={"token": credential})


def accept(client, credential, headers=None, **credentials):
    return client.post(API + "/invitations/accept", json={"token": credential, **NEW_CREDENTIALS, **credentials}, headers=headers)


def test_registration_and_secret_free_workspace(clients, postgres_sessions):
    patient = clients()
    response = register(patient, "patient", "  Patient@EXAMPLE.test ")
    data = response.json()
    assert data.keys() == {
        "session", "patient", "caregiver", "preferences", "medicines", "records", "invitations", "alerts", "updated",
    }
    assert data["patient"]["status"] == "active" and data["caregiver"] is None
    assert data["medicines"] == data["invitations"] == data["alerts"] == []
    assert data["records"] == {} and data["preferences"]["language"] == "en"
    assert patient.get(API + "/workspace").json() == data
    assert patient.get(API + "/auth/me").json() == data["session"]
    cookies = response.headers.get_list("set-cookie")
    auth_cookie = next(cookie for cookie in cookies if cookie.startswith(SESSION_COOKIE + "="))
    assert all(flag in auth_cookie for flag in ("HttpOnly", "Secure", "SameSite=lax", "Max-Age=", "Path=/"))
    assert PASSWORD not in response.text and "password_hash" not in response.text
    assert response.headers["cache-control"] == "no-store"
    with postgres_sessions() as db:
        user = db.scalar(select(User))
        assert user.email == "patient@example.test" and user.password_hash.startswith("$argon2id$")
        assert user.id == db.scalar(select(PatientProfile.user_id))

    caregiver = clients()
    data = register(caregiver).json()
    assert data["session"]["role"] == "caregiver" and data["patient"] is None


def test_login_duplicate_logout_and_csrf(clients, postgres_sessions):
    first = clients()
    register(first)
    client = clients()
    credentials = {"mode": "login", "role": "caregiver", "email": "CAREGIVER@example.test", "password": PASSWORD}
    assert client.post(API + "/sessions", json={**credentials, "mode": "register", "name": "Duplicate"}).status_code == 409
    for invalid in ({"password": "wrong"}, {"role": "patient"}, {"email": "unknown@example.test"}):
        assert client.post(API + "/sessions", json={**credentials, **invalid}).status_code == 401
    assert client.post(API + "/sessions", json=credentials, headers={"Origin": "https://untrusted.example"}).status_code == 403
    assert client.post(API + "/sessions", json=credentials).status_code == 200
    assert client.post(API + "/sessions/sign-out").status_code == 403
    assert client.post(API + "/sessions/sign-out", headers={**csrf(client), "Origin": "https://untrusted.example"}).status_code == 403
    old_jwt = client.cookies[SESSION_COOKIE]
    response = client.post(API + "/sessions/sign-out", headers=csrf(client))
    assert response.status_code == 200 and response.json()["session"] is None
    assert SESSION_COOKIE not in client.cookies
    assert client.get(API + "/auth/me", headers={"Cookie": f"{SESSION_COOKIE}={old_jwt}"}).status_code == 401
    with postgres_sessions() as db:
        assert db.scalar(select(func.count()).select_from(AuthSession)) == 1


def test_anonymous_access_and_validation_does_not_echo_credentials(clients):
    client = clients()
    assert client.get(API + "/workspace").json()["session"] is None
    assert client.get(API + "/auth/me").status_code == 401
    assert client.get(API + "/caregiver/patients").status_code == 401
    assert client.post(API + "/caregiver/patients", json=PROFILE).status_code == 401
    password = "private-value" * 20
    response = client.post(API + "/sessions", json={
        "role": "patient", "mode": "login", "email": "test@example.test", "password": password,
    })
    assert response.status_code == 422 and password not in response.text


def test_pending_setup_selection_and_cross_patient_authorization(clients):
    owner, outsider, independent = clients(), clients(), clients()
    register(owner)
    register(outsider, email="outsider@example.test")
    independent_id = register(independent, "patient", "independent@example.test").json()["patient"]["id"]
    one = setup_patient(owner)
    two = setup_patient(owner, {**PROFILE, "name": "Second Patient"})
    assert {patient["id"] for patient in owner.get(API + "/caregiver/patients").json()["patients"]} == {one["id"], two["id"]}
    assert one["status"] == "pending" and one["linked"] is False
    selected = owner.get(API + "/workspace", params={"patient_id": one["id"]})
    assert selected.json()["patient"]["id"] == one["id"]
    assert owner.patch(f"{API}/caregiver/patients/{one['id']}", json={"city": "Mumbai"}, headers=csrf(owner)).json()["patient"]["city"] == "Mumbai"
    assert outsider.patch(f"{API}/caregiver/patients/{one['id']}", json={"city": "Mumbai"}, headers=csrf(outsider)).status_code == 404
    assert outsider.post(f"{API}/caregiver/patients/{one['id']}/invite", headers=csrf(outsider)).status_code == 404
    assert owner.post(f"{API}/caregiver/patients/{independent_id}/invite", headers=csrf(owner)).status_code == 404
    assert independent.get(API + "/workspace", params={"patient_id": one["id"]}).status_code == 404
    assert independent.get(API + "/caregiver/patients").status_code == 403


@pytest.mark.parametrize("method", ["token", "code"])
def test_accept_once_and_unlink(clients, postgres_sessions, method):
    caregiver, patient, outsider = clients(), clients(), clients()
    register(caregiver)
    register(outsider, email="outsider@example.test")
    pending = setup_patient(caregiver)
    secret = invite(caregiver, pending)
    assert re.fullmatch(r"[0-9]{6}", secret["code"]) and len(secret["token"]) == 43
    with postgres_sessions() as db:
        row = db.get(PatientInvitation, UUID(secret["id"]))
        assert row.token_hash != secret["token"] and row.pairing_code_hash != secret["code"]
        assert row.expires_at - row.created_at == timedelta(hours=24)
    assert lookup(patient, secret[method]).json() == {"status": "valid", "caregiver": "Account Example"}
    response = accept(patient, secret[method])
    assert response.status_code == 200, response.text
    linked = response.json()["patient"]
    assert linked["id"] == pending["id"] and linked["status"] == "active" and linked["linked"]
    assert response.json()["invitations"] == []
    assert lookup(outsider, secret[method]).json() == {"status": "used"}
    assert accept(clients(), secret[method]).json()["detail"]["status"] == "used"
    assert caregiver.get(API + "/workspace").json()["patient"]["linkId"] == linked["linkId"]
    with postgres_sessions() as db:
        user = db.get(User, UUID(response.json()["session"]["id"]))
        assert user.email == INVITED_EMAIL and user.password_hash.startswith("$argon2id$")
    path = f"{API}/caregiver/links/{linked['linkId']}"
    assert outsider.delete(path, headers=csrf(outsider)).status_code == 404
    unlinker = caregiver if method == "token" else patient
    assert unlinker.delete(path, headers=csrf(unlinker)).status_code == 200
    assert caregiver.get(API + "/workspace", params={"patient_id": pending["id"]}).status_code == 404
    assert caregiver.get(API + "/caregiver/patients").json() == {"patients": []}
    own = patient.get(API + "/workspace").json()["patient"]
    assert own["id"] == pending["id"] and own["unlinked"] and not own["linked"]


def test_invited_patient_can_log_back_into_the_preconfigured_profile(clients, postgres_sessions):
    caregiver, patient = clients(), clients()
    register(caregiver)
    profile = setup_patient(caregiver)
    medicine = caregiver.post(f"{API}/medicines", headers=csrf(caregiver), json={
        "patient_id": profile["id"], "brand_name": "Fixture", "ingredients": [{"strength": "20 mg"}],
    }).json()
    schedule = caregiver.post(f"{API}/schedules", headers=csrf(caregiver), json={
        "medicine_id": medicine["id"], "scheduled_time": "08:00", "dose_quantity": "1",
        "dose_unit": "tablet", "start_date": "2026-12-01",
    }).json()
    with postgres_sessions.begin() as db:
        dose = DoseRecord(schedule_id=UUID(schedule["id"]), scheduled_at=datetime(2026, 12, 15, 2, 30, tzinfo=UTC),
                          dose_quantity=1, dose_unit="tablet", medicine_identity_snapshot={"brand_name": "Historical fixture"})
        db.add(dose)
        db.flush()
        dose_id = str(dose.id)
    accepted = accept(patient, invite(caregiver, profile)["token"], email="  INVITED@Example.test  ")
    assert accepted.status_code == 200 and not accepted.json()["session"]["needs_credentials"]
    assert PASSWORD not in accepted.text and INVITED_EMAIL not in accepted.text
    assert patient.post(f"{API}/sessions/sign-out", headers=csrf(patient)).status_code == 200
    login = {"mode": "login", "role": "patient", "email": INVITED_EMAIL, "password": PASSWORD}
    assert patient.post(f"{API}/sessions", json={**login, "role": "caregiver"}).status_code == 401
    assert patient.post(f"{API}/sessions", json={**login, "password": "wrong password"}).status_code == 401
    restored = patient.post(f"{API}/sessions", json=login).json()
    assert restored["session"] == accepted.json()["session"]
    assert restored["patient"] == accepted.json()["patient"] and restored["patient"]["id"] == profile["id"]
    assert restored["medicines"][0]["id"] == medicine["id"]
    assert restored["medicines"][0]["daily_schedules"][0]["id"] == schedule["id"]
    history = patient.get(f"{API}/doses/history", params={"start_date": "2026-12-15", "end_date": "2026-12-15"}).json()
    assert history["doses"][0]["id"] == dose_id
    assert history["doses"][0]["medicine_identity_snapshot"]["brand_name"] == "Historical fixture"


def test_failed_invitation_credentials_do_not_consume_or_link_the_profile(clients, postgres_sessions):
    caregiver, patient = clients(), clients()
    register(caregiver)
    profile = setup_patient(caregiver)
    token = invite(caregiver, profile)["token"]
    assert patient.post(f"{API}/invitations/accept", json={"token": token}).status_code == 422
    assert accept(patient, token, email="not-an-email").status_code == 422
    assert accept(patient, token, password="short", password_confirmation="short").status_code == 422
    assert accept(patient, token, password_confirmation="different password").status_code == 422
    assert accept(patient, token, email=" CAREGIVER@EXAMPLE.TEST ").status_code == 409
    assert accept(caregiver, token, headers=csrf(caregiver)).status_code == 409
    assert accept(patient, token, headers={"Origin": "https://untrusted.example"}).status_code == 403
    assert lookup(patient, token).json()["status"] == "valid"
    with postgres_sessions() as db:
        assert db.get(PatientProfile, UUID(profile["id"])).user_id is None
        assert db.scalar(select(func.count()).select_from(CaregiverLink)) == 0
    assert accept(patient, token).status_code == 200


def test_only_authenticated_credential_less_patients_can_set_credentials(clients, postgres_sessions):
    caregiver, legacy, stale = clients(), clients(), clients()
    register(caregiver)
    endpoint = f"{API}/auth/credentials"
    assert stale.post(endpoint, json=NEW_CREDENTIALS).status_code == 401
    assert caregiver.post(endpoint, headers=csrf(caregiver), json=NEW_CREDENTIALS).status_code == 403
    with postgres_sessions.begin() as db:
        user = User(full_name="Legacy patient", role=UserRole.PATIENT)
        db.add(user)
        db.flush()
        profile = PatientProfile(user_id=user.id, created_by=user.id, full_name=user.full_name, status=PatientStatus.ACTIVE)
        db.add(profile)
        db.flush()
        profile_id = str(profile.id)
        settings = app.dependency_overrides[get_settings]()
        for client in (legacy, stale):
            response = Response()
            issue_session(db, response, settings, user)
            for cookie in response.headers.getlist("set-cookie"):
                name, value = cookie.split(";", 1)[0].split("=", 1)
                client.cookies.set(name, value, domain="testserver.local", path="/")
    assert legacy.get(f"{API}/auth/me").json()["needs_credentials"]
    assert legacy.post(endpoint, json=NEW_CREDENTIALS).status_code == 403
    assert legacy.post(endpoint, headers={**csrf(legacy), "Origin": "https://untrusted.example"}, json=NEW_CREDENTIALS).status_code == 403
    assert legacy.post(endpoint, headers=csrf(legacy), json={**NEW_CREDENTIALS, "email": "caregiver@example.test"}).status_code == 409
    updated = legacy.post(endpoint, headers=csrf(legacy), json=NEW_CREDENTIALS)
    assert updated.status_code == 200 and updated.json()["patient"]["id"] == profile_id
    assert not updated.json()["session"]["needs_credentials"]
    assert stale.get(f"{API}/auth/me").status_code == 401
    assert legacy.post(endpoint, headers=csrf(legacy), json=NEW_CREDENTIALS).status_code == 409
    assert legacy.post(f"{API}/sessions/sign-out", headers=csrf(legacy)).status_code == 200
    signed_in = legacy.post(f"{API}/sessions", json={"mode": "login", "role": "patient", "email": INVITED_EMAIL, "password": PASSWORD})
    assert signed_in.status_code == 200 and signed_in.json()["patient"]["id"] == profile_id


def test_expiry_revocation_regeneration_and_independent_account(clients, postgres_sessions):
    caregiver, independent, anonymous = clients(), clients(), clients()
    register(caregiver)
    profile = setup_patient(caregiver)
    first = invite(caregiver, profile)
    with postgres_sessions.begin() as db:
        row = db.get(PatientInvitation, UUID(first["id"]))
        row.created_at = datetime.now(UTC) - timedelta(days=2)
        row.expires_at = row.created_at + timedelta(days=1)
    assert lookup(anonymous, first["code"]).json() == {"status": "expired"}
    assert accept(anonymous, first["token"]).status_code == 410
    second = invite(caregiver, profile)
    third = invite(caregiver, profile)
    assert lookup(anonymous, second["token"]).json() == {"status": "invalid"}
    assert accept(anonymous, second["token"]).status_code == 404
    independent_id = register(independent, "patient", "independent@example.test").json()["patient"]["id"]
    assert accept(independent, third["token"], headers=csrf(independent)).status_code == 409
    assert independent.get(API + "/workspace").json()["patient"]["id"] == independent_id
    assert lookup(anonymous, third["token"]).json()["status"] == "valid"
    assert caregiver.delete(f"{API}/caregiver/invitations/{third['id']}", headers=csrf(caregiver)).status_code == 200
    assert lookup(anonymous, third["code"]).json() == {"status": "invalid"}


def test_invalid_lookup_and_acceptance_share_rate_limit(clients):
    client = clients()
    for _ in range(10):
        assert lookup(client, "not-a-code").json() == {"status": "invalid"}
        assert accept(client, "000000").status_code == 404
    response = lookup(client, "123456")
    assert response.status_code == 429 and response.headers["Retry-After"]


def test_concurrent_redemption_has_one_winner(clients, postgres_sessions):
    caregiver, first, second = clients(), clients(), clients()
    register(caregiver)
    secret = invite(caregiver, setup_patient(caregiver))
    barrier = Barrier(2)

    def redeem(client, method):
        barrier.wait(timeout=5)
        return accept(client, secret[method]).status_code

    with ThreadPoolExecutor(2) as executor:
        requests = [executor.submit(redeem, client, method) for client, method in ((first, "token"), (second, "code"))]
        assert sorted(request.result(timeout=15) for request in requests) == [200, 409]
    with postgres_sessions() as db:
        assert db.scalar(select(func.count()).select_from(CaregiverLink)) == 1
        assert db.scalar(select(func.count()).select_from(User)) == 2
