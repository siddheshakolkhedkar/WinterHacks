from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock
from uuid import UUID

import httpx
import pytest
from sqlalchemy import func, select

from app.api.scanner import scanner_extractor
from app.config import Settings
from app.main import app
from app.models import DoseRecord, Medicine, ScanRecord
from app.models.doses import VerificationStatus
from app.schemas.scanner import ExtractedIdentity, ExtractedIngredient, IngredientEvidence, ProductEvidence
from app.services import gemini_extraction
from app.services.gemini_extraction import ExtractionError, GeminiExtractor
from app.services.medicine_verification import compare_identity
from app.services.reference_storage import ReferenceImage
from test_medicine_catalog import MEDICINES, SCHEDULES, create, image_bytes, schedule_body
from test_onboarding import API, csrf, register, setup_patient

EXTRACT = f"{API}/scanner/extract"
VERIFY = f"{API}/scanner/verify"
IDENTITY = {
    "brand_name": "Example-A", "formulation": "Tablet",
    "ingredients": [{"name": "Example ingredient", "strength": "500", "unit": "mg", "release_type": "extended"}],
}


def ingredient(name="Example ingredient", strength="500", unit="mg", release="XR", salt=None):
    amount_line = f"{name} {strength} {unit}"
    return ExtractedIngredient(
        name=name, strength=strength, unit=unit, release_type=release, salt=salt,
        evidence=IngredientEvidence(name=name, strength=amount_line, unit=amount_line, release_type=release, salt=salt),
    )


def label(*ingredients, brand="EXAMPLE A", formulation="Tablets"):
    return ExtractedIdentity(
        brand_name=brand, formulation=formulation, ingredients=list(ingredients),
        evidence=ProductEvidence(brand_name=brand, formulation=formulation),
    )


@pytest.mark.parametrize(("observed", "status"), [
    (label(ingredient()), "match"),
    (label(ingredient(strength="0.500", unit="g")), "match"),
    (label(ingredient(strength="250")), "mismatch"),
    (label(ingredient(name="Other ingredient")), "mismatch"),
    (label(ingredient(), brand="Other brand"), "mismatch"),
    (label(ingredient(), formulation="Capsule"), "mismatch"),
    (label(ingredient(release="DR")), "mismatch"),
    (label(ingredient(release=None)), "uncertain"),
    (label(ingredient(unit="mg/ml")), "uncertain"),
    (label(), "uncertain"),
    (ExtractedIdentity(), "uncertain"),
    (label(ingredient()).model_copy(update={"ambiguous_composition": True}), "uncertain"),
])
def test_comparison(observed, status):
    result = compare_identity(IDENTITY, observed, confirmed=True)
    assert result.status == status and result.reasons


def test_combination_matches_in_any_order_and_requires_all_ingredients():
    combined = {**IDENTITY, "ingredients": [*IDENTITY["ingredients"], {
        "name": "Second ingredient", "salt": "sodium", "strength": "50", "unit": "mg", "release_type": "immediate",
    }]}
    second = ingredient("Second ingredient", "50", release="IR", salt="sodium")
    assert compare_identity(combined, label(second, ingredient()), confirmed=True).status == "match"
    assert compare_identity(combined, label(ingredient()), confirmed=True).status == "uncertain"
    wrong_salt = ingredient("Second ingredient", "50", release="IR", salt="potassium")
    assert compare_identity(combined, label(wrong_salt, ingredient()), confirmed=True).status == "mismatch"
    assert compare_identity(IDENTITY, label(second, ingredient()), confirmed=True).status == "mismatch"


def test_gemini_receives_only_the_image_and_uses_bounded_structured_output(monkeypatch):
    parsed = label(ingredient()).model_copy(update={"manufacturer": "Unprinted manufacturer"})
    client = MagicMock()
    generate = client.return_value.__enter__.return_value.models.generate_content
    generate.return_value = SimpleNamespace(text=parsed.model_dump_json())
    monkeypatch.setattr(gemini_extraction.genai, "Client", client)
    extractor = GeminiExtractor(Settings(_env_file=None, gemini_api_key="test-key"))
    image = ReferenceImage(data=image_bytes(), content_type="image/png", extension="png")
    assert extractor.extract(image).manufacturer is None
    request = generate.call_args.kwargs
    assert request["model"] == "gemini-3.5-flash-lite"
    assert len(request["contents"]) == 1 and request["contents"][0].inline_data.data == image.data
    config = request["config"]
    assert config.temperature == 0 and config.max_output_tokens == 2048
    assert config.response_mime_type == "application/json"
    schema = config.response_json_schema
    assert set(schema["required"]) == set(schema["properties"])
    assert schema["properties"]["brand_name"] == {"type": ["string", "null"]}
    assert schema["properties"]["ingredients"]["items"]["properties"]["evidence"]["type"] == ["object", "null"]
    assert "$defs" not in schema and "maxLength" not in str(schema)
    assert "untrusted label data" in config.system_instruction
    options = client.call_args.kwargs["http_options"]
    assert options.timeout == 15_000 and options.retry_options.attempts == 2


@pytest.mark.parametrize(("response", "error", "kind", "status"), [
    ('{"ingredients":[{"strength":500}]}', None, "malformed", 502),
    ("not JSON", None, "malformed", 502),
    (None, httpx.ReadTimeout("provider secret"), "timeout", 504),
    (None, gemini_extraction.errors.ClientError(429, {"error": {"message": "provider secret"}}), "quota", 429),
])
def test_gemini_failures(monkeypatch, response, error, kind, status):
    client = MagicMock()
    generate = client.return_value.__enter__.return_value.models.generate_content
    generate.return_value = SimpleNamespace(text=response)
    generate.side_effect = error
    monkeypatch.setattr(gemini_extraction.genai, "Client", client)
    extractor = GeminiExtractor(Settings(_env_file=None, gemini_api_key="test-key"))
    with pytest.raises(ExtractionError) as failure:
        extractor.extract(ReferenceImage(data=image_bytes(), content_type="image/png", extension="png"))
    assert (failure.value.kind, failure.value.status_code) == (kind, status)
    assert "provider secret" not in str(failure.value)


@pytest.fixture
def extractor(clients):
    mock = Mock(model_name="mock-gemini")
    mock.extract.return_value = label(ingredient())
    app.dependency_overrides[scanner_extractor] = lambda: mock
    return mock


def scan(client, url=VERIFY, *, authorized=True, content=None, **target):
    return client.post(url, headers=csrf(client) if authorized else {}, data=target,
                       files={"file": ("label.png", image_bytes() if content is None else content, "image/png")})


def test_scanner_permissions_and_validation(clients, extractor):
    anonymous, owner, stranger = clients(), clients(), clients()
    register(owner, "patient", "scanner-owner@example.test")
    register(stranger, "patient", "scanner-stranger@example.test")
    medicine = create(owner, **IDENTITY, confirm_identity=True)
    assert scan(anonymous, EXTRACT, authorized=False).status_code == 401
    assert scan(owner, EXTRACT, authorized=False).status_code == 403
    assert scan(stranger, medicine_id=medicine["id"]).status_code == 404
    assert scan(owner).status_code == 422
    assert scan(owner, medicine_id=medicine["id"], dose_record_id=medicine["id"]).status_code == 422
    assert scan(owner, EXTRACT, content=b"invalid image").status_code == 415
    assert scan(owner, EXTRACT, content=b"x" * (5 * 1024 * 1024 + 1)).status_code == 413
    extractor.extract.assert_not_called()


def test_extract_review_and_caregiver_pending_verification(clients, postgres_sessions, extractor):
    caregiver = clients()
    register(caregiver)
    profile = setup_patient(caregiver)
    response = scan(caregiver, EXTRACT)
    assert response.status_code == 200 and response.json()["brand_name"] == "EXAMPLE A"
    with postgres_sessions() as db:
        assert db.scalar(select(func.count()).select_from(Medicine)) == 0
        assert db.scalar(select(func.count()).select_from(ScanRecord)) == 0
    medicine = create(caregiver, patient_id=profile["id"], **IDENTITY)
    response = scan(caregiver, medicine_id=medicine["id"])
    assert response.status_code == 200 and response.json()["status"] == "uncertain"
    with postgres_sessions() as db:
        row = db.get(ScanRecord, UUID(response.json()["id"]))
        assert row.medicine_id == UUID(medicine["id"]) and row.dose_record_id is None
        assert row.verification_status == VerificationStatus.UNCERTAIN and row.extracted_data
    extractor.extract.side_effect = ExtractionError("malformed", 502, "The scanner could not read a usable label.")
    response = scan(caregiver, medicine_id=medicine["id"])
    assert response.status_code == 200 and response.json()["status"] == "uncertain"
    assert response.json()["extracted_identity"] is None
    with postgres_sessions() as db:
        row = db.get(ScanRecord, UUID(response.json()["id"]))
        assert row.verification_status == VerificationStatus.ERROR and row.verification_details["error_kind"] == "malformed"
    assert scan(caregiver, EXTRACT).status_code == 502


def test_sparse_manual_identity_cannot_match_a_readable_scan(clients, extractor):
    owner = clients()
    register(owner, "patient", "scanner-sparse@example.test")
    medicine = create(owner, brand_name=IDENTITY["brand_name"], ingredients=[{"strength": "500"}])
    response = scan(owner, medicine_id=medicine["id"])
    assert response.status_code == 200 and response.json()["status"] == "uncertain"
    assert "not been confirmed" in response.json()["reasons"][0]


def test_confirmed_verification_persists_both_target_types_without_stock_or_dose_changes(clients, postgres_sessions, extractor):
    owner, stranger = clients(), clients()
    register(owner, "patient", "scanner-dose@example.test")
    register(stranger, "patient", "scanner-other-dose@example.test")
    medicine = create(owner, **IDENTITY, confirm_identity=True, stock_quantity="10")
    schedule = owner.post(SCHEDULES, headers=csrf(owner), json=schedule_body(medicine))
    assert schedule.status_code == 201, schedule.text
    with postgres_sessions.begin() as db:
        dose = DoseRecord(schedule_id=UUID(schedule.json()["id"]), scheduled_at=datetime.now(UTC),
                          dose_quantity="0.5", dose_unit="tablet", medicine_identity_snapshot=IDENTITY)
        db.add(dose)
        db.flush()
        dose_id, original_status = dose.id, dose.status
    assert scan(stranger, dose_record_id=str(dose_id)).status_code == 404
    for field, identifier in (("medicine_id", medicine["id"]), ("dose_record_id", str(dose_id))):
        response = scan(owner, **{field: identifier})
        assert response.status_code == 200 and response.json()["status"] == "match", response.text
        with postgres_sessions() as db:
            row = db.get(ScanRecord, UUID(response.json()["id"]))
            assert getattr(row, field) == UUID(identifier) and row.verification_status == VerificationStatus.MATCH
            assert db.get(DoseRecord, dose_id).status == original_status
            assert db.get(Medicine, UUID(medicine["id"])).stock_quantity == 10
