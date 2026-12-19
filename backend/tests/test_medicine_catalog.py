from datetime import UTC, datetime, timedelta
from io import BytesIO
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from botocore.exceptions import ClientError
from fastapi import HTTPException
from PIL import Image
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings
from app.main import app
from app.models import DoseRecord, Medicine, MedicineImage, Prescription
from app.services import medicine_serialization
from app.services.reference_storage import (
    MAX_UPLOAD_BYTES, ReferenceStorage, get_reference_storage, read_reference_image,
)
from test_onboarding import API, accept, csrf, invite, register, setup_patient

MEDICINES = f"{API}/medicines"
SCHEDULES = f"{API}/schedules"
IDENTITY = {
    "brand_name": "Example packaging",
    "generic_label": "Example ingredient",
    "formulation": "Tablet",
    "ingredients": [{"name": "Example ingredient", "strength": "25", "unit": "mg", "release_type": "immediate"}],
}


def image_bytes(format_name="PNG"):
    output = BytesIO()
    Image.new("RGB", (8, 8), color="white").save(output, format_name)
    return output.getvalue()


@pytest.fixture
def s3(clients, monkeypatch):
    storage = ReferenceStorage(Settings(_env_file=None, aws_region="ap-south-1", s3_bucket_name="test-private"))
    mock = Mock()
    mock.generate_presigned_url.return_value = "https://s3.example.test/private-test"
    monkeypatch.setattr(ReferenceStorage, "client", property(lambda _: mock))
    monkeypatch.setattr(medicine_serialization, "get_reference_storage", lambda: storage)
    app.dependency_overrides[get_reference_storage] = lambda: storage
    return mock


def create(client, **data):
    response = client.post(MEDICINES, headers=csrf(client), json={"brand_name": "Incomplete label", "ingredients": [{"strength": "10"}], **data})
    assert response.status_code == 201, response.text
    return response.json()


def schedule_body(medicine, **fields):
    return {
        "medicine_id": medicine["id"], "scheduled_time": "08:30", "dose_quantity": "0.5",
        "dose_unit": "tablet", "start_date": "2026-01-01", **fields,
    }


def upload(client, medicine, *, primary=False, content=None, mime="image/png"):
    return client.post(f"{MEDICINES}/{medicine['id']}/images", headers=csrf(client),
                       data={"image_type": "front", "confirm_reference": "true", "is_primary": str(primary).lower()},
                       files={"file": ("packaging", image_bytes() if content is None else content, mime)})


def test_medicine_identity_stock_and_archive(clients):
    owner = clients()
    register(owner, "patient", "owner@example.test")
    incomplete = create(owner)
    assert incomplete["identity_status"] == "unconfirmed" and incomplete["ingredients"][0]["strength"] == "10"
    path = f"{MEDICINES}/{incomplete['id']}"
    assert owner.patch(path, headers=csrf(owner), json={"confirm_identity": True}).status_code == 422
    assert owner.patch(path, headers=csrf(owner), json={**IDENTITY, "confirm_identity": True}).json()["identity_status"] == "confirmed"
    changed = owner.patch(path, headers=csrf(owner), json={"manufacturer": "Example manufacturer"}).json()
    assert changed["identity_status"] == "unconfirmed" and changed["confirmed_at"] is None
    assert owner.patch(path + "/stock", headers=csrf(owner), json={"stock_quantity": "-1"}).status_code == 422
    assert owner.patch(path + "/stock", headers=csrf(owner), json={"stock_quantity": "10.00001"}).status_code == 422
    stock = owner.patch(path + "/stock", headers=csrf(owner), json={
        "stock_quantity": "15.25", "stock_unit": "tablet", "low_stock_threshold": "2",
    }).json()
    assert stock["stock_quantity"] == "15.25" and stock["low_stock_threshold"] == "2"
    read = owner.get(path).json()
    assert read["manufacturer"] == "Example manufacturer" and read["stock_quantity"] == stock["stock_quantity"]
    assert owner.delete(path, headers=csrf(owner)).json()["archived"]
    assert owner.get(MEDICINES, params={"include_archived": False}).json() == []
    assert owner.get(path).json()["is_active"] is False


def test_manual_minimum_is_editable_and_unknown_stock_survives_confirmation(clients, postgres_sessions):
    owner = clients()
    patient_id = register(owner, "patient", "manual-minimum@example.test").json()["patient"]["id"]
    headers = csrf(owner)
    assert owner.post(MEDICINES, headers=headers, json={"brand_name": "No strength"}).status_code == 422
    ingredients = [{"strength": "12 mg"}]
    assert owner.post(MEDICINES, headers=headers, json={"ingredients": ingredients}).status_code == 422
    medicine = create(owner, ingredients=ingredients, stock_quantity=None)
    path = f"{MEDICINES}/{medicine['id']}"
    assert medicine["identity_status"] == "unconfirmed"
    assert medicine["stock_quantity"] is None and medicine["stock_unit"] is None
    assert owner.patch(path, headers=headers, json={"confirm_identity": True}).status_code == 422
    assert owner.patch(path, headers=headers, json={"ingredients": []}).status_code == 422
    updated = owner.patch(path, headers=headers, json={"brand_name": "Edited pack", "manufacturer": "Example manufacturer"})
    assert updated.status_code == 200 and updated.json()["identity_status"] == "unconfirmed"
    assert updated.json()["ingredients"] == [{"name": None, "salt": None, "strength": "12 mg", "unit": None, "release_type": None}]

    with postgres_sessions.begin() as db:
        legacy = Medicine(patient_id=UUID(patient_id), brand_name="Existing name-only record")
        db.add(legacy)
        db.flush()
        legacy_path = f"{MEDICINES}/{legacy.id}"
    legacy_edit = owner.patch(legacy_path, headers=headers, json={"manufacturer": "Edited legacy record"})
    assert legacy_edit.status_code == 200 and legacy_edit.json()["identity_status"] == "unconfirmed"

    today = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
    assert owner.post(SCHEDULES, headers=headers, json=schedule_body(medicine, scheduled_time="00:00", start_date=today)).status_code == 201
    dose = owner.get(f"{API}/doses/today").json()["doses"][0]
    confirmed = owner.post(f"{API}/doses/{dose['id']}/confirm", headers=headers, json={})
    assert confirmed.status_code == 200 and confirmed.json()["stock_update"]["status"] == "missing"
    assert owner.get(path).json()["stock_quantity"] is None


def test_pending_and_linked_caregiver_authorization(clients, postgres_sessions, s3):
    caregiver, stranger, patient = clients(), clients(), clients()
    register(caregiver)
    stranger_profile = register(stranger, "patient", "stranger@example.test").json()["patient"]
    profile = setup_patient(caregiver)
    with postgres_sessions.begin() as db:
        rx = Prescription(patient_id=UUID(stranger_profile["id"]), title="Unrelated prescription")
        db.add(rx)
        db.flush()
        prescription_id = str(rx.id)
    assert caregiver.post(MEDICINES, headers=csrf(caregiver), json={
        "patient_id": profile["id"], "brand_name": "Example", "prescription_id": prescription_id,
    }).status_code == 404
    medicine = create(caregiver, patient_id=profile["id"], **IDENTITY)
    path = f"{MEDICINES}/{medicine['id']}"
    assert stranger.get(path).status_code == 404
    assert stranger.get(path + "/images").status_code == 404
    assert stranger.patch(path, headers=csrf(stranger), json={"brand_name": "Denied"}).status_code == 404
    assert stranger.get(SCHEDULES, params={"medicine_id": medicine["id"]}).status_code == 404
    schedule = caregiver.post(SCHEDULES, headers=csrf(caregiver), json=schedule_body(medicine)).json()
    denied = stranger.get(f"{SCHEDULES}/{schedule['id']}")
    missing = stranger.get(f"{SCHEDULES}/{uuid4()}")
    assert denied.status_code == missing.status_code == 404 and denied.json() == missing.json()
    assert s3.mock_calls == []
    token = invite(caregiver, profile)["token"]
    assert accept(patient, token).status_code == 200
    assert patient.get(path).status_code == 200
    assert patient.patch(path + "/stock", headers=csrf(patient), json={"stock_quantity": 2}).status_code == 200
    assert caregiver.patch(path + "/stock", headers=csrf(caregiver), json={"stock_quantity": 2}).status_code == 200
    assert patient.post(MEDICINES, json={"brand_name": "No CSRF", "ingredients": [{"strength": "10"}]}).status_code == 403
    assert patient.post(MEDICINES, headers=csrf(patient), json={
        "patient_id": stranger_profile["id"], "brand_name": "Cross patient", "ingredients": [{"strength": "10"}],
    }).status_code == 404
    patient_medicine = create(patient, patient_id=profile["id"])
    patient_path = f"{MEDICINES}/{patient_medicine['id']}"
    assert patient.patch(patient_path, headers=csrf(patient), json={"brand_name": "Patient edit"}).status_code == 200
    patient_schedule = patient.post(SCHEDULES, headers=csrf(patient), json=schedule_body(patient_medicine))
    assert patient_schedule.status_code == 201
    schedule_path = f"{SCHEDULES}/{patient_schedule.json()['id']}"
    assert stranger.patch(schedule_path, headers=csrf(stranger), json={"scheduled_time": "09:00"}).status_code == 404
    assert patient.patch(schedule_path, headers=csrf(patient), json={"scheduled_time": "09:00"}).status_code == 200
    assert upload(patient, patient_medicine).status_code == 201
    assert patient.delete(schedule_path, headers=csrf(patient)).json()["is_active"] is False
    assert patient.delete(patient_path, headers=csrf(patient)).json()["archived"] is True


def test_schedule_crud_and_preserved_dose_snapshot(clients, postgres_sessions):
    owner = clients()
    register(owner, "patient", "schedule@example.test")
    medicine = create(owner)
    body = schedule_body(medicine)
    for bad in ({"dose_quantity": "0"}, {"end_date": "2025-01-01"}, {"scheduled_time": "08:30+05:30"}):
        assert owner.post(SCHEDULES, headers=csrf(owner), json={**body, **bad}).status_code == 422
    created = owner.post(SCHEDULES, headers=csrf(owner), json=body)
    assert created.status_code == 201, created.text
    assert owner.post(SCHEDULES, headers=csrf(owner), json=body).status_code == 409
    schedule_id = created.json()["id"]
    path = f"{SCHEDULES}/{schedule_id}"
    assert owner.get(path).json()["scheduled_time"] == "08:30:00"
    assert owner.patch(path, headers=csrf(owner), json={"dose_quantity": "1.25"}).json()["dose_quantity"] == "1.25"
    assert owner.get(path).json()["dose_quantity"] == "1.25"
    snapshot = {"brand_name": medicine["brand_name"], "dose_quantity": "1.25"}
    with postgres_sessions.begin() as db:
        db.add(DoseRecord(schedule_id=UUID(schedule_id), scheduled_at=datetime.now(UTC) + timedelta(hours=2),
                          dose_quantity="1.25", dose_unit="tablet", medicine_identity_snapshot=snapshot))
    assert owner.patch(path, headers=csrf(owner), json={"scheduled_time": "09:00"}).status_code == 200
    assert owner.patch(f"{MEDICINES}/{medicine['id']}", headers=csrf(owner), json={"brand_name": "Replacement"}).status_code == 409
    assert owner.delete(path, headers=csrf(owner)).json()["is_active"] is False
    assert owner.get(SCHEDULES).json() == []
    assert owner.get(SCHEDULES, params={"include_inactive": True}).json()[0]["id"] == schedule_id
    replacement = owner.post(SCHEDULES, headers=csrf(owner), json={**body, "scheduled_time": "09:00"}).json()
    assert owner.delete(f"{MEDICINES}/{medicine['id']}", headers=csrf(owner)).json()["archived"]
    assert owner.get(f"{SCHEDULES}/{replacement['id']}").json()["is_active"] is False
    with postgres_sessions() as db:
        original = db.scalar(select(DoseRecord).where(DoseRecord.medicine_identity_snapshot == snapshot))
        assert original.medicine_identity_snapshot == snapshot and original.status == "cancelled"


@pytest.mark.parametrize(("format_name", "mime"), [("JPEG", "image/jpeg"), ("PNG", "image/png"), ("WEBP", "image/webp")])
def test_reference_byte_validation(format_name, mime):
    data = image_bytes(format_name)
    assert read_reference_image(BytesIO(data), mime).data == data
    with pytest.raises(HTTPException) as wrong_type:
        read_reference_image(BytesIO(data), "image/gif")
    assert wrong_type.value.status_code == 415
    with pytest.raises(HTTPException) as invalid:
        read_reference_image(BytesIO(b"not an image"), mime)
    assert invalid.value.status_code == 415
    with pytest.raises(HTTPException) as large:
        read_reference_image(BytesIO(b"x" * (MAX_UPLOAD_BYTES + 1)), mime)
    assert large.value.status_code == 413


def test_s3_client_uses_signature_v4(monkeypatch):
    factory = Mock()
    monkeypatch.setattr("app.services.reference_storage.boto3.client", factory)
    storage = ReferenceStorage(Settings(_env_file=None, aws_region="ap-south-1", s3_bucket_name="test-private",
                                        aws_access_key_id="test-access", aws_secret_access_key="test-secret"))
    assert storage.client is factory.return_value
    assert factory.call_args.kwargs["config"].signature_version == "s3v4"
    assert factory.call_args.kwargs["region_name"] == "ap-south-1"


def test_presigned_reference_url_uses_regional_bucket_host(monkeypatch):
    monkeypatch.setenv("AWS_ENDPOINT_URL_S3", "https://s3.amazonaws.com")
    storage = ReferenceStorage(Settings(
        _env_file=None, aws_region="ap-southeast-2", s3_bucket_name="test-private",
        aws_access_key_id="test-access", aws_secret_access_key="test-secret", aws_session_token="test-token",
    ))

    url = urlsplit(storage.presign("patients/reference.jpg"))
    query = parse_qs(url.query)
    assert url.scheme == "https"
    assert url.hostname == "test-private.s3.ap-southeast-2.amazonaws.com"
    assert url.path == "/patients/reference.jpg"
    assert query["X-Amz-Algorithm"] == ["AWS4-HMAC-SHA256"]
    assert query["X-Amz-Credential"][0].split("/")[2:] == ["ap-southeast-2", "s3", "aws4_request"]
    assert query["X-Amz-Expires"] == ["900"]
    assert query["X-Amz-Security-Token"] == ["test-token"]


def test_images_primary_authorized_urls_and_workspace(clients, postgres_sessions, s3):
    owner = clients()
    register(owner, "patient", "photos@example.test")
    medicine = create(owner, **IDENTITY)
    assert owner.post(SCHEDULES, headers=csrf(owner), json=schedule_body(medicine)).status_code == 201
    assert upload(owner, medicine, content=b"bad bytes").status_code == 415
    assert upload(owner, medicine, content=b"0" * (MAX_UPLOAD_BYTES + 1)).status_code == 413
    assert s3.mock_calls == []
    first = upload(owner, medicine, primary=True)
    second = upload(owner, medicine, primary=True)
    assert first.status_code == second.status_code == 201, second.text
    second_image = second.json()
    first_id = first.json()["id"]
    key = f"patients/{medicine['patient_id']}/medicines/{medicine['id']}/images/{second_image['id']}.png"
    assert s3.put_object.call_args.kwargs == {
        "Bucket": "test-private", "Key": key, "Body": image_bytes(), "ContentType": "image/png",
        "CacheControl": "private, no-store",
    }
    s3.generate_presigned_url.assert_called_with(
        "get_object", Params={"Bucket": "test-private", "Key": key}, ExpiresIn=900, HttpMethod="GET",
    )
    path = f"{MEDICINES}/{medicine['id']}"
    photos = owner.get(path + "/images").json()
    assert [photo["is_primary"] for photo in photos] == [True, False]
    assert owner.patch(path, headers=csrf(owner), json={"primary_image_id": first_id}).json()["images"][0]["id"] == first_id
    workspace_medicine = owner.get(API + "/workspace").json()["medicines"][0]
    assert workspace_medicine["times"] == ["08:30"] and workspace_medicine["daily_schedules"][0]["dose_unit"] == "tablet"
    assert workspace_medicine["display_strength"] == "25 mg" and workspace_medicine["schedules"] == []
    assert workspace_medicine["photo"] == "https://s3.example.test/private-test"
    assert "storage_key" not in str(workspace_medicine)
    assert owner.delete(path + "/images/" + second_image["id"], headers=csrf(owner)).status_code == 204
    s3.delete_object.assert_called_once_with(Bucket="test-private", Key=key)
    with postgres_sessions() as db:
        assert db.get(MedicineImage, UUID(first_id)).storage_key.endswith(".png")


def test_failed_image_commit_cleans_up_s3(clients, postgres_sessions, s3, monkeypatch):
    owner = clients()
    register(owner, "patient", "failure@example.test")
    medicine = create(owner)

    def fail(_session):
        raise SQLAlchemyError("test transaction failure")

    with monkeypatch.context() as patch:
        patch.setattr(Session, "commit", fail)
        assert upload(owner, medicine).status_code == 503
    s3.delete_object.assert_called_once_with(
        Bucket="test-private", Key=s3.put_object.call_args.kwargs["Key"],
    )
    with postgres_sessions() as db:
        assert db.scalar(select(MedicineImage)) is None


def test_s3_failure_returns_generic_error(clients, s3):
    owner = clients()
    register(owner, "patient", "storage-failure@example.test")
    medicine = create(owner)
    s3.put_object.side_effect = ClientError({"Error": {"Code": "AccessDenied", "Message": "sensitive details"}}, "PutObject")
    failure = upload(owner, medicine)
    assert failure.status_code == 503
    assert "sensitive details" not in failure.text
