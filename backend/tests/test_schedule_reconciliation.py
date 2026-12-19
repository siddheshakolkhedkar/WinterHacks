from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, time, timedelta
from threading import Barrier
from unittest.mock import Mock
from uuid import UUID

import pytest
from sqlalchemy import select

from app.models import DoseRecord, MedicationSchedule, Notification
from app.models.doses import DoseStatus
from app.models.notifications import NotificationStatus, NotificationType
from app.services import dose_tracking, medicine_catalog
from app.services.dose_generator import generate_doses_for_date_range
from app.services.reminder_scheduler import run_reminder_cycle
from app.services.schedule_reconciliation import RepairSummary, repair_obsolete_pending
from test_medicine_catalog import MEDICINES, SCHEDULES, create, schedule_body
from test_onboarding import API, csrf, register

NOW = datetime(2026, 12, 20, 4, tzinfo=UTC)
TODAY = NOW.date()
TOMORROW = TODAY + timedelta(days=1)


@pytest.fixture
def plan(clients, monkeypatch):
    monkeypatch.setattr(medicine_catalog, "datetime", Mock(now=lambda tz: NOW.astimezone(tz)))
    monkeypatch.setattr(dose_tracking, "datetime", Mock(now=lambda tz: NOW.astimezone(tz), combine=datetime.combine))
    owner = clients()
    workspace = register(owner, "patient", "schedule-reconcile@example.test").json()
    medicine = create(owner, stock_quantity="10", stock_unit="tablet")
    schedule = owner.post(SCHEDULES, headers=csrf(owner), json=schedule_body(medicine, scheduled_time="10:00")).json()
    return owner, medicine, UUID(schedule["id"]), UUID(workspace["session"]["id"])


def schedule_rows(db, schedule_id):
    return db.scalars(select(DoseRecord).where(DoseRecord.schedule_id == schedule_id).order_by(DoseRecord.scheduled_at)).all()


def queue_reminder(db, dose, recipient, key):
    row = Notification(dose_record_id=dose.id, recipient_id=recipient, scheduled_at=dose.scheduled_at,
                       type=NotificationType.MEDICATION_REMINDER, title="Reminder", message="Reminder",
                       deduplication_key=key)
    db.add(row)
    db.flush()
    return row.id


def test_same_day_edit_revert_and_identical_retry_keep_audit_rows(plan, postgres_sessions):
    owner, _, schedule_id, recipient = plan
    path = f"{SCHEDULES}/{schedule_id}"
    with postgres_sessions.begin() as db:
        generate_doses_for_date_range(db, TODAY, TOMORROW, schedule_id=schedule_id)
        original = schedule_rows(db, schedule_id)[0]
        original_id, snapshot, scheduled_at = original.id, original.medicine_identity_snapshot, original.scheduled_at
        queued = queue_reminder(db, original, recipient, "old-plan")

    edited = owner.patch(path, headers=csrf(owner), json={"scheduled_time": "11:00", "dose_quantity": "2"})
    assert edited.status_code == 200 and edited.json()["id"] == str(schedule_id)
    reverted = owner.patch(path, headers=csrf(owner), json={"scheduled_time": "10:00"})
    assert reverted.status_code == 200
    assert owner.patch(path, headers=csrf(owner), json={"scheduled_time": "10:00"}).status_code == 200
    assert owner.post(f"{API}/doses/{original_id}/confirm", headers=csrf(owner), json={}).status_code == 409
    today = owner.get(f"{API}/doses/today").json()["doses"]
    assert len(today) == 1 and today[0]["id"] != str(original_id)
    history = owner.get(f"{API}/doses/history", params={"start_date": TODAY, "end_date": TODAY, "status": "cancelled"}).json()
    assert {row["status"] for row in history["doses"]} == {"cancelled"}

    with postgres_sessions.begin() as db:
        assert generate_doses_for_date_range(db, TODAY, TOMORROW, schedule_id=schedule_id).created_count == 0
        rows = schedule_rows(db, schedule_id)
        assert len(rows) == 6 and sum(row.status == DoseStatus.PENDING for row in rows) == 2
        original = db.get(DoseRecord, original_id)
        assert original.status == DoseStatus.CANCELLED and original.scheduled_at == scheduled_at
        assert original.medicine_identity_snapshot == snapshot
        assert db.get(Notification, queued).status == NotificationStatus.CANCELLED
        new_dose = next(row for row in rows if row.status == DoseStatus.PENDING)
        assert new_dose.scheduled_at == scheduled_at and new_dose.dose_quantity == 2
        run_reminder_cycle(db, new_dose.scheduled_at)
        run_reminder_cycle(db, new_dose.scheduled_at)
        notices = db.scalars(select(Notification).where(Notification.status == NotificationStatus.PENDING,
                            Notification.type == NotificationType.MEDICATION_REMINDER)).all()
        assert [row.dose_record_id for row in notices] == [new_dose.id]


@pytest.mark.parametrize("archive_medicine", [False, True])
def test_archive_preserves_taken_skipped_and_unconfirmed_doses(plan, postgres_sessions, archive_medicine):
    owner, medicine, schedule_id, recipient = plan
    with postgres_sessions.begin() as db:
        generate_doses_for_date_range(db, TODAY - timedelta(days=1), TOMORROW + timedelta(days=1), schedule_id=schedule_id)
        rows = schedule_rows(db, schedule_id)
        rows[0].status, rows[1].status, rows[2].status = DoseStatus.UNCONFIRMED, DoseStatus.TAKEN, DoseStatus.SKIPPED
        rows[1].taken_at = NOW - timedelta(minutes=5)
        preserved = [(row.id, row.status, row.scheduled_at, row.taken_at, row.medicine_identity_snapshot) for row in rows[:3]]
        queued = queue_reminder(db, rows[3], recipient, "future-stock-plan")

    assert owner.patch(f"{SCHEDULES}/{schedule_id}", headers=csrf(owner), json={"scheduled_time": "11:00"}).status_code == 200
    path = f"{MEDICINES}/{medicine['id']}" if archive_medicine else f"{SCHEDULES}/{schedule_id}"
    assert owner.delete(path, headers=csrf(owner)).status_code == 200
    assert owner.delete(path, headers=csrf(owner)).status_code == 200
    with postgres_sessions.begin() as db:
        rows = schedule_rows(db, schedule_id)
        assert len(rows) == 5  # No replacement on the taken or skipped dates.
        assert all(row.status != DoseStatus.PENDING for row in rows)
        for pk, status, scheduled_at, taken_at, snapshot in preserved:
            row = db.get(DoseRecord, pk)
            assert (row.status, row.scheduled_at, row.taken_at, row.medicine_identity_snapshot) == (status, scheduled_at, taken_at, snapshot)
        assert db.get(Notification, queued).status == NotificationStatus.CANCELLED
        assert run_reminder_cycle(db, NOW + timedelta(days=2)).initial_reminders_created == 0


def test_concurrent_confirm_and_edit_cannot_leave_two_medication_obligations(plan, clients, postgres_sessions):
    owner, medicine, schedule_id, _ = plan
    second = clients()
    assert second.post(f"{API}/sessions", json={"mode": "login", "role": "patient",
        "email": "schedule-reconcile@example.test", "password": "test-only strong password"}).status_code == 200
    with postgres_sessions.begin() as db:
        generate_doses_for_date_range(db, TODAY, TODAY, schedule_id=schedule_id)
        original_id = schedule_rows(db, schedule_id)[0].id
    barrier = Barrier(2)

    def change():
        barrier.wait(timeout=5)
        return owner.patch(f"{SCHEDULES}/{schedule_id}", headers=csrf(owner), json={"scheduled_time": "11:00"}).status_code

    def confirm():
        barrier.wait(timeout=5)
        return second.post(f"{API}/doses/{original_id}/confirm", headers=csrf(second), json={}).status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        edit_result, confirmation_result = executor.submit(change), executor.submit(confirm)
        assert edit_result.result(timeout=10) == 200
        confirmed = confirmation_result.result(timeout=10)
        assert confirmed in (200, 409)
    with postgres_sessions.begin() as db:
        generate_doses_for_date_range(db, TODAY, TODAY, schedule_id=schedule_id)
        live = [row for row in schedule_rows(db, schedule_id) if row.status != DoseStatus.CANCELLED]
        assert len(live) == 1 and live[0].status == (DoseStatus.TAKEN if confirmed == 200 else DoseStatus.PENDING)
    assert owner.get(f"{MEDICINES}/{medicine['id']}").json()["stock_quantity"] == ("9.5" if confirmed == 200 else "10")


def test_repair_is_scoped_dry_run_and_idempotent(plan, clients, postgres_sessions):
    _, medicine, schedule_id, recipient = plan
    outsider = clients()
    other = register(outsider, "patient", "schedule-outsider@example.test").json()["patient"]
    with postgres_sessions.begin() as db:
        generate_doses_for_date_range(db, TODAY, TODAY, schedule_id=schedule_id)
        row = schedule_rows(db, schedule_id)[0]
        original_id = row.id
        queued = queue_reminder(db, row, recipient, "legacy-plan")
        db.get(MedicationSchedule, schedule_id).is_active = False

    with postgres_sessions.begin() as db:
        assert repair_obsolete_pending(db, UUID(other["id"]), NOW, apply=True) == RepairSummary()
        assert repair_obsolete_pending(db, UUID(medicine["patient_id"]), NOW, apply=False) == RepairSummary(1, 1)
        assert db.get(DoseRecord, original_id).status == DoseStatus.PENDING
    with postgres_sessions.begin() as db:
        assert repair_obsolete_pending(db, UUID(medicine["patient_id"]), NOW, apply=True) == RepairSummary(1, 1)
    with postgres_sessions.begin() as db:
        assert repair_obsolete_pending(db, UUID(medicine["patient_id"]), NOW, apply=True) == RepairSummary()
        assert db.get(DoseRecord, original_id).status == DoseStatus.CANCELLED
        assert db.get(Notification, queued).status == NotificationStatus.CANCELLED


def test_repair_replaces_future_dose_for_legacy_active_edit(plan, postgres_sessions):
    _, medicine, schedule_id, _ = plan
    patient_id = UUID(medicine["patient_id"])
    with postgres_sessions.begin() as db:
        generate_doses_for_date_range(db, TODAY, TODAY, schedule_id=schedule_id)
        db.get(MedicationSchedule, schedule_id).dose_quantity = "2"
    with postgres_sessions.begin() as db:
        assert repair_obsolete_pending(db, patient_id, NOW, apply=True) == RepairSummary(1, 0)
        cancelled, replacement = sorted(schedule_rows(db, schedule_id), key=lambda row: row.dose_quantity)
        assert cancelled.status == DoseStatus.CANCELLED
        assert replacement.status == DoseStatus.PENDING and replacement.dose_quantity == 2
        assert replacement.scheduled_at == cancelled.scheduled_at
        assert repair_obsolete_pending(db, patient_id, NOW, apply=True) == RepairSummary()


def test_repair_does_not_backfill_an_elapsed_replacement_on_later_runs(plan, postgres_sessions):
    _, medicine, schedule_id, _ = plan
    with postgres_sessions.begin() as db:
        generate_doses_for_date_range(db, TODAY, TODAY, schedule_id=schedule_id)
        db.get(MedicationSchedule, schedule_id).scheduled_time = time(9)
    with postgres_sessions.begin() as db:
        assert repair_obsolete_pending(db, UUID(medicine["patient_id"]), NOW, apply=True) == RepairSummary(1, 0)
    with postgres_sessions.begin() as db:
        assert generate_doses_for_date_range(db, TODAY, TODAY, schedule_id=schedule_id).created_count == 0
        assert [row.status for row in schedule_rows(db, schedule_id)] == [DoseStatus.CANCELLED]


def test_concurrent_generation_and_edit_leave_only_the_new_plan(plan, postgres_sessions):
    owner, _, schedule_id, _ = plan
    barrier = Barrier(2)

    def generate():
        with postgres_sessions.begin() as db:
            barrier.wait(timeout=5)
            generate_doses_for_date_range(db, TODAY, TOMORROW, schedule_id=schedule_id)

    with ThreadPoolExecutor(max_workers=1) as executor:
        generation = executor.submit(generate)
        barrier.wait(timeout=5)
        assert owner.patch(f"{SCHEDULES}/{schedule_id}", headers=csrf(owner), json={"scheduled_time": "11:00"}).status_code == 200
        generation.result(timeout=10)

    with postgres_sessions.begin() as db:
        live = [row for row in schedule_rows(db, schedule_id) if row.status == DoseStatus.PENDING]
        assert [row.scheduled_at for row in live] == [
            NOW + timedelta(hours=1, minutes=30), NOW + timedelta(days=1, hours=1, minutes=30)
        ]


def test_edit_to_an_elapsed_time_does_not_backfill_today(plan, postgres_sessions):
    owner, _, schedule_id, _ = plan
    with postgres_sessions.begin() as db:
        generate_doses_for_date_range(db, TODAY, TOMORROW, schedule_id=schedule_id)
    path = f"{SCHEDULES}/{schedule_id}"
    assert owner.patch(path, headers=csrf(owner), json={"scheduled_time": "09:00"}).status_code == 200
    with postgres_sessions.begin() as db:
        assert generate_doses_for_date_range(db, TODAY, TOMORROW, schedule_id=schedule_id).created_count == 0
        assert [row.scheduled_at for row in schedule_rows(db, schedule_id) if row.status == DoseStatus.PENDING] == [
            NOW + timedelta(days=1, minutes=-30)
        ]
    assert owner.patch(path, headers=csrf(owner), json={"end_date": TODAY.isoformat()}).status_code == 200
    with postgres_sessions.begin() as db:
        assert all(row.status == DoseStatus.CANCELLED for row in schedule_rows(db, schedule_id))
