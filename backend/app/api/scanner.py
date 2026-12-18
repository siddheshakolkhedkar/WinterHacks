from time import monotonic
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.api.dependencies import AppSettings, Db, ProtectedWrite
from app.models import ScanRecord
from app.models.doses import VerificationStatus
from app.schemas.scanner import ExtractedIdentity, ScanResult
from app.services.gemini_extraction import ExtractionError, GeminiExtractor
from app.services.medicine_verification import Comparison, compare_identity
from app.services.reference_storage import MAX_UPLOAD_BYTES, ReferenceImage, read_reference_image
from app.services.scan_targets import resolve_target

router = APIRouter(prefix="/scanner", tags=["scanner"])
ScanFile = Annotated[UploadFile, File()]


def scanner_extractor(settings: AppSettings) -> GeminiExtractor:
    return GeminiExtractor(settings)


Extractor = Annotated[GeminiExtractor, Depends(scanner_extractor)]


def scan_image(file: UploadFile) -> ReferenceImage:
    if file.size is not None and file.size > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Scanner images must be 5 MB or smaller.")
    return read_reference_image(file.file, file.content_type)


@router.post("/extract")
def extract_medicine(file: ScanFile, actor: ProtectedWrite, db: Db, extractor: Extractor) -> ExtractedIdentity:
    image = scan_image(file)
    db.rollback()  # Release the connection before the external request.
    try:
        return extractor.extract(image)
    except ExtractionError as exc:
        raise HTTPException(exc.status_code, str(exc)) from None


@router.post("/verify")
def verify_medicine(
    file: ScanFile, db: Db, actor: ProtectedWrite, extractor: Extractor,
    medicine_id: Annotated[UUID | None, Form()] = None,
    dose_record_id: Annotated[UUID | None, Form()] = None,
) -> ScanResult:
    resolve_target(db, actor.user, medicine_id, dose_record_id)
    image = scan_image(file)
    user_id = actor.user.id
    db.rollback()
    extracted = None
    failure = None
    started = monotonic()
    try:
        extracted = extractor.extract(image)
    except ExtractionError as exc:
        failure = exc
    latency_ms = round((monotonic() - started) * 1000)

    target = resolve_target(db, actor.user, medicine_id, dose_record_id, lock=True)
    if failure:
        comparison = Comparison("uncertain", [str(failure)])
        persisted_status = VerificationStatus.ERROR
    else:
        comparison = compare_identity(target.identity, extracted, confirmed=target.confirmed)
        persisted_status = VerificationStatus(comparison.status)
    details = {"status": comparison.status, "reasons": comparison.reasons}
    if failure:
        details["error_kind"] = failure.kind
    record = ScanRecord(
        medicine_id=medicine_id, dose_record_id=dose_record_id, scanned_by=user_id,
        expected_identity=target.identity,
        extracted_data=extracted.model_dump(mode="json") if extracted else None,
        verification_status=persisted_status, verification_details=details,
        model_name=extractor.model_name, latency_ms=latency_ms,
    )
    db.add(record)
    db.flush()
    result = ScanResult(id=record.id, status=comparison.status, extracted_identity=extracted, reasons=comparison.reasons)
    db.commit()
    return result
