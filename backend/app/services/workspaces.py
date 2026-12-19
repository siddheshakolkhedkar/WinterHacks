from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import CaregiverLink, Notification, PatientInvitation, PatientProfile, User
from app.models.accounts import LinkStatus, PatientStatus, UserRole
from app.models.notifications import NotificationStatus, NotificationType
from app.schemas.onboarding import (
    CaregiverSummary, Identity, InvitationSummary, InviteStatus, PatientSummary, Preferences, Workspace,
)
from app.services.cold_wave import get_cold_wave_status
from app.services.medicine_serialization import patient_medicine_reads
from app.services.patient_access import accessible_profiles, require_patient_access
from app.services.stock_monitor import evaluate_patient_stock


def identity(user: User) -> Identity:
    return Identity(id=user.id, name=user.full_name, role=user.role,
                    needs_credentials=user.role == UserRole.PATIENT and user.email is None and user.password_hash is None)


def invitation_status(invite: PatientInvitation | None, now: datetime) -> InviteStatus:
    if invite is None or invite.revoked_at is not None:
        return "invalid"
    if invite.used_at is not None:
        return "used"
    if invite.expires_at <= now:
        return "expired"
    return "valid"


def invitation_summary(invite: PatientInvitation, now: datetime) -> InvitationSummary:
    return InvitationSummary(
        id=invite.id, expires=int(invite.expires_at.timestamp() * 1000),
        used=invite.used_at is not None or invite.revoked_at is not None,
        status=invitation_status(invite, now),
    )


def patient_summary(patient: PatientProfile, link: CaregiverLink | None, unlinked: bool = False) -> PatientSummary:
    return PatientSummary(
        id=patient.id, name=patient.full_name, city=patient.city or "", language=patient.preferred_language,
        status=patient.status, linked=link is not None, linkId=link.id if link else None, unlinked=unlinked,
    )


def caregiver_patients(db: Session, user: User) -> list[PatientSummary]:
    profiles = db.scalars(accessible_profiles(user).order_by(PatientProfile.created_at.desc(), PatientProfile.id)).all()
    if not profiles:
        return []
    links = db.scalars(select(CaregiverLink).where(
        CaregiverLink.patient_id.in_([patient.id for patient in profiles]),
        CaregiverLink.caregiver_id == user.id, CaregiverLink.status == LinkStatus.ACTIVE,
    ))
    by_patient = {link.patient_id: link for link in links}
    return [patient_summary(patient, by_patient.get(patient.id)) for patient in profiles]


def workspace(db: Session, user: User | None = None, patient_id: UUID | None = None) -> Workspace:
    if user is None:
        if patient_id is not None:
            raise HTTPException(401, "Sign in required.")
        return Workspace()

    result = Workspace(session=identity(user))
    patient = (
        require_patient_access(db, user, patient_id) if patient_id is not None else
        db.scalar(accessible_profiles(user).order_by(PatientProfile.created_at.desc(), PatientProfile.id).limit(1))
    )
    if user.role == UserRole.CAREGIVER:
        result.caregiver = CaregiverSummary(id=user.id, name=user.full_name)
    if patient is None:
        return result

    link = db.scalar(select(CaregiverLink).where(
        CaregiverLink.patient_id == patient.id, CaregiverLink.status == LinkStatus.ACTIVE,
    ))
    pending_setup = patient.status == PatientStatus.PENDING and patient.created_by == user.id
    if user.role == UserRole.CAREGIVER and (link.caregiver_id != user.id if link else not pending_setup):
        if patient_id is not None:
            raise HTTPException(404, "Patient profile not found.")
        return result
    unlinked = link is None and db.scalar(select(CaregiverLink.id).where(
        CaregiverLink.patient_id == patient.id, CaregiverLink.status == LinkStatus.REVOKED,
    ).limit(1)) is not None
    result.patient = patient_summary(patient, link, unlinked)
    result.medicines = patient_medicine_reads(db, patient.id)
    demo_mode = get_settings().demo_mode
    cw_status = get_cold_wave_status(db, patient.id, demo_mode=demo_mode)
    result.preferences = Preferences(
        language=patient.preferred_language,
        mode="cold_wave" if cw_status.active else "normal",
        demo_mode=cw_status.demo_mode,
        repeat_minutes=cw_status.repeat_minutes,
        escalation_minutes=cw_status.escalation_minutes,
        stock_warning_days=cw_status.stock_warning_days,
        cold_wave_source=cw_status.source,
        cold_wave_activated_at=cw_status.activated_at,
    )
    low_stock_estimates = [
        est for est in evaluate_patient_stock(db, patient.id, demo_mode=demo_mode) if est.is_low
    ]
    db_alerts = db.scalars(
        select(Notification)
        .where(
            Notification.recipient_id == user.id,
            Notification.status != NotificationStatus.CANCELLED,
            Notification.type.in_([
                NotificationType.LOW_STOCK_ALERT,
                NotificationType.WINTER_LOW_STOCK_ALERT,
                NotificationType.UNCONFIRMED_DOSE_ALERT,
                NotificationType.COLD_WAVE_ACTIVATED,
            ]),
        )
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(20)
    ).all()
    alerts: list[dict] = [
        {
            "kind": "low_stock",
            "medicine_id": str(est.medicine_id),
            "brand_name": est.brand_name,
            "stock_quantity": str(est.stock_quantity),
            "stock_unit": est.stock_unit,
            "estimated_days_remaining": str(est.estimated_days_remaining),
            "threshold_days": est.threshold_days,
        }
        for est in low_stock_estimates
    ]
    for notif in db_alerts:
        if notif.context.get("patient_id") == str(patient.id):
            alerts.append(
                {
                    "id": str(notif.id),
                    "kind": notif.type.value,
                    "title": notif.title,
                    "message": notif.message,
                    "created_at": notif.created_at.isoformat() if notif.created_at else None,
                    "context": notif.context,
                }
            )
    result.alerts = alerts
    result.updated = patient.updated_at
    if user.role == UserRole.PATIENT and link:
        linked_caregiver = db.get(User, link.caregiver_id)
        result.caregiver = CaregiverSummary(id=linked_caregiver.id, name=linked_caregiver.full_name)
    if user.role == UserRole.CAREGIVER:
        now = datetime.now(UTC)
        invites = db.scalars(select(PatientInvitation).where(
            PatientInvitation.patient_id == patient.id, PatientInvitation.caregiver_id == user.id,
        ).order_by(PatientInvitation.created_at, PatientInvitation.id))
        result.invitations = [invitation_summary(invite, now) for invite in invites]
    return result
