"""initial database schema

Revision ID: 20261217_01
Revises: 
Create Date: 2026-12-17 16:38:39.181712
"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = '20261217_01'
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('users',
    sa.Column('full_name', sa.String(length=200), nullable=False),
    sa.Column('email', sa.String(length=320), nullable=True),
    sa.Column('password_hash', sa.Text(), nullable=True),
    sa.Column('role', sa.Enum('patient', 'caregiver', name='user_role'), nullable=False),
    sa.Column('id', sa.UUID(), server_default=sa.text('(gen_random_uuid())'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_users'))
    )
    op.create_index('uq_users_email_lower', 'users', [sa.text('lower(email)')], unique=True)
    op.create_table('patient_profiles',
    sa.Column('user_id', sa.UUID(), nullable=True),
    sa.Column('created_by', sa.UUID(), nullable=False),
    sa.Column('full_name', sa.String(length=200), nullable=False),
    sa.Column('preferred_language', sa.Enum('en', 'hi', 'mr', name='preferred_language'), server_default='en', nullable=False),
    sa.Column('city', sa.String(length=200), nullable=True),
    sa.Column('status', sa.Enum('pending', 'active', 'archived', name='patient_status'), server_default='pending', nullable=False),
    sa.Column('id', sa.UUID(), server_default=sa.text('(gen_random_uuid())'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], name=op.f('fk_patient_profiles_created_by_users'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_patient_profiles_user_id_users'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_patient_profiles')),
    sa.UniqueConstraint('user_id', name=op.f('uq_patient_profiles_user_id'))
    )
    op.create_index(op.f('ix_patient_profiles_created_by'), 'patient_profiles', ['created_by'], unique=False)
    op.create_table('push_subscriptions',
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('endpoint', sa.Text(), nullable=False),
    sa.Column('p256dh', sa.Text(), nullable=False),
    sa.Column('auth', sa.Text(), nullable=False),
    sa.Column('is_active', sa.Boolean(), server_default=sa.text('(true)'), nullable=False),
    sa.Column('last_used_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('(gen_random_uuid())'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_push_subscriptions_user_id_users'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_push_subscriptions')),
    sa.UniqueConstraint('endpoint', name=op.f('uq_push_subscriptions_endpoint'))
    )
    op.create_index(op.f('ix_push_subscriptions_user_id'), 'push_subscriptions', ['user_id'], unique=False)
    op.create_table('caregiver_links',
    sa.Column('patient_id', sa.UUID(), nullable=False),
    sa.Column('caregiver_id', sa.UUID(), nullable=False),
    sa.Column('status', sa.Enum('pending', 'active', 'revoked', name='caregiver_link_status'), server_default='pending', nullable=False),
    sa.Column('accepted_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('(gen_random_uuid())'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['caregiver_id'], ['users.id'], name=op.f('fk_caregiver_links_caregiver_id_users'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['patient_id'], ['patient_profiles.id'], name=op.f('fk_caregiver_links_patient_id_patient_profiles'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_caregiver_links'))
    )
    op.create_index(op.f('ix_caregiver_links_caregiver_id'), 'caregiver_links', ['caregiver_id'], unique=False)
    op.create_index(op.f('ix_caregiver_links_patient_id'), 'caregiver_links', ['patient_id'], unique=False)
    op.create_index('uq_caregiver_links_active_patient', 'caregiver_links', ['patient_id'], unique=True, postgresql_where=sa.text("status = 'active'"))
    op.create_table('cold_wave_events',
    sa.Column('patient_id', sa.UUID(), nullable=False),
    sa.Column('source', sa.Enum('weather', 'manual', 'simulation', name='cold_wave_source'), nullable=False),
    sa.Column('activated_by', sa.UUID(), nullable=True),
    sa.Column('temperature_c', sa.Numeric(precision=6, scale=2), nullable=True),
    sa.Column('apparent_temperature_c', sa.Numeric(precision=6, scale=2), nullable=True),
    sa.Column('location_label', sa.String(length=250), nullable=True),
    sa.Column('weather_observed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('started_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('ended_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('is_active', sa.Boolean(), server_default=sa.text('(true)'), nullable=False),
    sa.Column('id', sa.UUID(), server_default=sa.text('(gen_random_uuid())'), nullable=False),
    sa.CheckConstraint('ended_at IS NULL OR NOT is_active', name=op.f('ck_cold_wave_events_ended_event_inactive')),
    sa.CheckConstraint('ended_at IS NULL OR ended_at >= started_at', name=op.f('ck_cold_wave_events_end_at_or_after_start')),
    sa.CheckConstraint('expires_at IS NULL OR expires_at > started_at', name=op.f('ck_cold_wave_events_expiry_after_start')),
    sa.ForeignKeyConstraint(['activated_by'], ['users.id'], name=op.f('fk_cold_wave_events_activated_by_users'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['patient_id'], ['patient_profiles.id'], name=op.f('fk_cold_wave_events_patient_id_patient_profiles'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_cold_wave_events'))
    )
    op.create_index('ix_cold_wave_events_patient_started', 'cold_wave_events', ['patient_id', 'started_at'], unique=False)
    op.create_index('uq_cold_wave_events_active_patient', 'cold_wave_events', ['patient_id'], unique=True, postgresql_where=sa.text('is_active'))
    op.create_table('patient_invitations',
    sa.Column('patient_id', sa.UUID(), nullable=False),
    sa.Column('caregiver_id', sa.UUID(), nullable=False),
    sa.Column('token_hash', sa.String(length=255), nullable=False),
    sa.Column('pairing_code_hash', sa.String(length=255), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('failed_attempts', sa.Integer(), server_default='0', nullable=False),
    sa.Column('id', sa.UUID(), server_default=sa.text('(gen_random_uuid())'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.CheckConstraint('expires_at > created_at', name=op.f('ck_patient_invitations_expiry_after_creation')),
    sa.CheckConstraint('failed_attempts >= 0', name=op.f('ck_patient_invitations_nonnegative_failed_attempts')),
    sa.CheckConstraint('revoked_at IS NULL OR revoked_at >= created_at', name=op.f('ck_patient_invitations_revoked_after_creation')),
    sa.CheckConstraint('used_at IS NULL OR (used_at >= created_at AND used_at < expires_at)', name=op.f('ck_patient_invitations_used_during_validity')),
    sa.ForeignKeyConstraint(['caregiver_id'], ['users.id'], name=op.f('fk_patient_invitations_caregiver_id_users'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['patient_id'], ['patient_profiles.id'], name=op.f('fk_patient_invitations_patient_id_patient_profiles'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_patient_invitations')),
    sa.UniqueConstraint('token_hash', name=op.f('uq_patient_invitations_token_hash'))
    )
    op.create_index(op.f('ix_patient_invitations_caregiver_id'), 'patient_invitations', ['caregiver_id'], unique=False)
    op.create_index('ix_patient_invitations_open_expiry', 'patient_invitations', ['expires_at'], unique=False, postgresql_where=sa.text('used_at IS NULL AND revoked_at IS NULL'))
    op.create_index(op.f('ix_patient_invitations_pairing_code_hash'), 'patient_invitations', ['pairing_code_hash'], unique=False)
    op.create_index(op.f('ix_patient_invitations_patient_id'), 'patient_invitations', ['patient_id'], unique=False)
    op.create_table('prescriptions',
    sa.Column('patient_id', sa.UUID(), nullable=False),
    sa.Column('title', sa.String(length=250), nullable=False),
    sa.Column('doctor_name', sa.String(length=200), nullable=True),
    sa.Column('prescribed_date', sa.Date(), nullable=True),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('is_active', sa.Boolean(), server_default=sa.text('(true)'), nullable=False),
    sa.Column('id', sa.UUID(), server_default=sa.text('(gen_random_uuid())'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['patient_id'], ['patient_profiles.id'], name=op.f('fk_prescriptions_patient_id_patient_profiles'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_prescriptions')),
    sa.UniqueConstraint('id', 'patient_id', name=op.f('uq_prescriptions_id_patient_id'))
    )
    op.create_index(op.f('ix_prescriptions_patient_id'), 'prescriptions', ['patient_id'], unique=False)
    op.create_table('medicines',
    sa.Column('patient_id', sa.UUID(), nullable=False),
    sa.Column('prescription_id', sa.Uuid(), nullable=True),
    sa.Column('brand_name', sa.String(length=250), nullable=True),
    sa.Column('generic_label', sa.String(length=250), nullable=True),
    sa.Column('composition_text', sa.Text(), nullable=True),
    sa.Column('ingredients', postgresql.JSONB(none_as_null=True), nullable=True),
    sa.Column('formulation', sa.String(length=120), nullable=True),
    sa.Column('manufacturer', sa.String(length=250), nullable=True),
    sa.Column('stock_quantity', sa.Numeric(precision=14, scale=4), nullable=True),
    sa.Column('stock_unit', sa.String(length=60), nullable=True),
    sa.Column('low_stock_threshold', sa.Numeric(precision=14, scale=4), nullable=True),
    sa.Column('confirmed_by', sa.UUID(), nullable=True),
    sa.Column('confirmed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('is_active', sa.Boolean(), server_default=sa.text('(true)'), nullable=False),
    sa.Column('id', sa.UUID(), server_default=sa.text('(gen_random_uuid())'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.CheckConstraint("jsonb_typeof(ingredients) = 'array'", name=op.f('ck_medicines_ingredients_array')),
    sa.CheckConstraint('low_stock_threshold >= 0', name=op.f('ck_medicines_nonnegative_stock_threshold')),
    sa.CheckConstraint('stock_quantity >= 0', name=op.f('ck_medicines_nonnegative_stock')),
    sa.ForeignKeyConstraint(['confirmed_by'], ['users.id'], name=op.f('fk_medicines_confirmed_by_users'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['patient_id'], ['patient_profiles.id'], name=op.f('fk_medicines_patient_id_patient_profiles'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['prescription_id', 'patient_id'], ['prescriptions.id', 'prescriptions.patient_id'], name=op.f('fk_medicines_prescription_id_patient_id_prescriptions'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_medicines'))
    )
    op.create_index(op.f('ix_medicines_patient_id'), 'medicines', ['patient_id'], unique=False)
    op.create_index(op.f('ix_medicines_prescription_id'), 'medicines', ['prescription_id'], unique=False)
    op.create_table('medication_schedules',
    sa.Column('medicine_id', sa.UUID(), nullable=False),
    sa.Column('scheduled_time', sa.Time(), nullable=False, comment='Local wall-clock time in the application scheduling timezone.'),
    sa.Column('dose_quantity', sa.Numeric(precision=14, scale=4), nullable=False),
    sa.Column('dose_unit', sa.String(length=60), nullable=False),
    sa.Column('start_date', sa.Date(), nullable=False),
    sa.Column('end_date', sa.Date(), nullable=True),
    sa.Column('meal_instruction', sa.String(length=120), nullable=True),
    sa.Column('instructions', sa.Text(), nullable=True),
    sa.Column('is_active', sa.Boolean(), server_default=sa.text('(true)'), nullable=False),
    sa.Column('id', sa.UUID(), server_default=sa.text('(gen_random_uuid())'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.CheckConstraint('dose_quantity > 0', name=op.f('ck_medication_schedules_positive_dose_quantity')),
    sa.CheckConstraint('end_date IS NULL OR end_date >= start_date', name=op.f('ck_medication_schedules_valid_date_range')),
    sa.ForeignKeyConstraint(['medicine_id'], ['medicines.id'], name=op.f('fk_medication_schedules_medicine_id_medicines'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_medication_schedules'))
    )
    op.create_index('ix_medication_schedules_active_medicine_time', 'medication_schedules', ['medicine_id', 'scheduled_time'], unique=False, postgresql_where=sa.text('is_active'))
    op.create_index(op.f('ix_medication_schedules_medicine_id'), 'medication_schedules', ['medicine_id'], unique=False)
    op.create_table('medicine_images',
    sa.Column('medicine_id', sa.UUID(), nullable=False),
    sa.Column('storage_key', sa.String(length=1024), nullable=False),
    sa.Column('image_type', sa.Enum('front', 'back', 'other', name='medicine_image_type'), nullable=False),
    sa.Column('is_primary', sa.Boolean(), server_default=sa.text('(false)'), nullable=False),
    sa.Column('uploaded_by', sa.UUID(), nullable=False),
    sa.Column('confirmed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('(gen_random_uuid())'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['medicine_id'], ['medicines.id'], name=op.f('fk_medicine_images_medicine_id_medicines'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['uploaded_by'], ['users.id'], name=op.f('fk_medicine_images_uploaded_by_users'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_medicine_images'))
    )
    op.create_index(op.f('ix_medicine_images_medicine_id'), 'medicine_images', ['medicine_id'], unique=False)
    op.create_table('dose_records',
    sa.Column('schedule_id', sa.UUID(), nullable=False),
    sa.Column('scheduled_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('dose_quantity', sa.Numeric(precision=14, scale=4), nullable=False),
    sa.Column('dose_unit', sa.String(length=60), nullable=False),
    sa.Column('medicine_identity_snapshot', postgresql.JSONB(none_as_null=True), nullable=False),
    sa.Column('status', sa.Enum('pending', 'taken', 'skipped', 'unconfirmed', 'cancelled', name='dose_status'), server_default='pending', nullable=False),
    sa.Column('taken_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('confirmed_by', sa.UUID(), nullable=True),
    sa.Column('confirmed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('care_mode', sa.Enum('normal', 'cold_wave', name='dose_care_mode'), server_default='normal', nullable=False),
    sa.Column('cold_wave_event_id', sa.UUID(), nullable=True),
    sa.Column('repeat_reminder_due_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('escalation_due_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('escalated_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('(gen_random_uuid())'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.CheckConstraint("jsonb_typeof(medicine_identity_snapshot) = 'object'", name=op.f('ck_dose_records_identity_snapshot_object')),
    sa.CheckConstraint('dose_quantity > 0', name=op.f('ck_dose_records_positive_dose_quantity')),
    sa.ForeignKeyConstraint(['cold_wave_event_id'], ['cold_wave_events.id'], name=op.f('fk_dose_records_cold_wave_event_id_cold_wave_events'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['confirmed_by'], ['users.id'], name=op.f('fk_dose_records_confirmed_by_users'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['schedule_id'], ['medication_schedules.id'], name=op.f('fk_dose_records_schedule_id_medication_schedules'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_dose_records')),
    sa.UniqueConstraint('schedule_id', 'scheduled_at', name=op.f('uq_dose_records_schedule_id_scheduled_at'))
    )
    op.create_index(op.f('ix_dose_records_cold_wave_event_id'), 'dose_records', ['cold_wave_event_id'], unique=False)
    op.create_index('ix_dose_records_open_escalation', 'dose_records', ['escalation_due_at'], unique=False, postgresql_where=sa.text("status IN ('pending', 'unconfirmed') AND escalated_at IS NULL AND escalation_due_at IS NOT NULL"))
    op.create_index('ix_dose_records_pending_repeat', 'dose_records', ['repeat_reminder_due_at'], unique=False, postgresql_where=sa.text("status = 'pending' AND repeat_reminder_due_at IS NOT NULL"))
    op.create_index('ix_dose_records_pending_scheduled', 'dose_records', ['scheduled_at'], unique=False, postgresql_where=sa.text("status = 'pending'"))
    op.create_table('notifications',
    sa.Column('recipient_id', sa.UUID(), nullable=False),
    sa.Column('dose_record_id', sa.UUID(), nullable=True),
    sa.Column('medicine_id', sa.UUID(), nullable=True),
    sa.Column('type', sa.Enum('medication_reminder', 'repeat_reminder', 'snooze_reminder', 'unconfirmed_dose_alert', 'low_stock_alert', 'manual_reminder', 'cold_wave_activated', 'winter_low_stock_alert', 'keep_warm_reminder', name='notification_type'), nullable=False),
    sa.Column('title', sa.String(length=250), nullable=False),
    sa.Column('message', sa.Text(), nullable=False),
    sa.Column('scheduled_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('status', sa.Enum('pending', 'sent', 'failed', 'cancelled', name='notification_status'), server_default='pending', nullable=False),
    sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('read_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('retry_count', sa.Integer(), server_default='0', nullable=False),
    sa.Column('deduplication_key', sa.String(length=255), nullable=False),
    sa.Column('context', postgresql.JSONB(none_as_null=True), server_default=sa.text("('{}'::jsonb)"), nullable=False),
    sa.Column('id', sa.UUID(), server_default=sa.text('(gen_random_uuid())'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.CheckConstraint('retry_count >= 0', name=op.f('ck_notifications_nonnegative_retries')),
    sa.ForeignKeyConstraint(['dose_record_id'], ['dose_records.id'], name=op.f('fk_notifications_dose_record_id_dose_records'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['medicine_id'], ['medicines.id'], name=op.f('fk_notifications_medicine_id_medicines'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['recipient_id'], ['users.id'], name=op.f('fk_notifications_recipient_id_users'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_notifications')),
    sa.UniqueConstraint('deduplication_key', name=op.f('uq_notifications_deduplication_key'))
    )
    op.create_index(op.f('ix_notifications_dose_record_id'), 'notifications', ['dose_record_id'], unique=False)
    op.create_index(op.f('ix_notifications_medicine_id'), 'notifications', ['medicine_id'], unique=False)
    op.create_index('ix_notifications_pending_scheduled', 'notifications', ['scheduled_at'], unique=False, postgresql_where=sa.text("status = 'pending'"))
    op.create_index('ix_notifications_recipient_created', 'notifications', ['recipient_id', 'created_at'], unique=False)
    op.create_table('scan_records',
    sa.Column('dose_record_id', sa.UUID(), nullable=False),
    sa.Column('scanned_by', sa.UUID(), nullable=True),
    sa.Column('expected_identity', postgresql.JSONB(none_as_null=True), nullable=False),
    sa.Column('extracted_data', postgresql.JSONB(none_as_null=True), nullable=True),
    sa.Column('verification_status', sa.Enum('match', 'mismatch', 'uncertain', 'error', name='scan_verification_status'), nullable=False),
    sa.Column('verification_details', postgresql.JSONB(none_as_null=True), server_default=sa.text("('{}'::jsonb)"), nullable=False),
    sa.Column('model_name', sa.String(length=200), nullable=True),
    sa.Column('latency_ms', sa.Integer(), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('(gen_random_uuid())'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.CheckConstraint('latency_ms >= 0', name=op.f('ck_scan_records_nonnegative_latency')),
    sa.ForeignKeyConstraint(['dose_record_id'], ['dose_records.id'], name=op.f('fk_scan_records_dose_record_id_dose_records'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['scanned_by'], ['users.id'], name=op.f('fk_scan_records_scanned_by_users'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_scan_records'))
    )
    op.create_index(op.f('ix_scan_records_dose_record_id'), 'scan_records', ['dose_record_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_scan_records_dose_record_id'), table_name='scan_records')
    op.drop_table('scan_records')
    op.drop_index('ix_notifications_recipient_created', table_name='notifications')
    op.drop_index('ix_notifications_pending_scheduled', table_name='notifications', postgresql_where=sa.text("status = 'pending'"))
    op.drop_index(op.f('ix_notifications_medicine_id'), table_name='notifications')
    op.drop_index(op.f('ix_notifications_dose_record_id'), table_name='notifications')
    op.drop_table('notifications')
    op.drop_index('ix_dose_records_pending_scheduled', table_name='dose_records', postgresql_where=sa.text("status = 'pending'"))
    op.drop_index('ix_dose_records_pending_repeat', table_name='dose_records', postgresql_where=sa.text("status = 'pending' AND repeat_reminder_due_at IS NOT NULL"))
    op.drop_index('ix_dose_records_open_escalation', table_name='dose_records', postgresql_where=sa.text("status IN ('pending', 'unconfirmed') AND escalated_at IS NULL AND escalation_due_at IS NOT NULL"))
    op.drop_index(op.f('ix_dose_records_cold_wave_event_id'), table_name='dose_records')
    op.drop_table('dose_records')
    op.drop_index(op.f('ix_medicine_images_medicine_id'), table_name='medicine_images')
    op.drop_table('medicine_images')
    op.drop_index(op.f('ix_medication_schedules_medicine_id'), table_name='medication_schedules')
    op.drop_index('ix_medication_schedules_active_medicine_time', table_name='medication_schedules', postgresql_where=sa.text('is_active'))
    op.drop_table('medication_schedules')
    op.drop_index(op.f('ix_medicines_prescription_id'), table_name='medicines')
    op.drop_index(op.f('ix_medicines_patient_id'), table_name='medicines')
    op.drop_table('medicines')
    op.drop_index(op.f('ix_prescriptions_patient_id'), table_name='prescriptions')
    op.drop_table('prescriptions')
    op.drop_index(op.f('ix_patient_invitations_patient_id'), table_name='patient_invitations')
    op.drop_index(op.f('ix_patient_invitations_pairing_code_hash'), table_name='patient_invitations')
    op.drop_index('ix_patient_invitations_open_expiry', table_name='patient_invitations', postgresql_where=sa.text('used_at IS NULL AND revoked_at IS NULL'))
    op.drop_index(op.f('ix_patient_invitations_caregiver_id'), table_name='patient_invitations')
    op.drop_table('patient_invitations')
    op.drop_index('uq_cold_wave_events_active_patient', table_name='cold_wave_events', postgresql_where=sa.text('is_active'))
    op.drop_index('ix_cold_wave_events_patient_started', table_name='cold_wave_events')
    op.drop_table('cold_wave_events')
    op.drop_index('uq_caregiver_links_active_patient', table_name='caregiver_links', postgresql_where=sa.text("status = 'active'"))
    op.drop_index(op.f('ix_caregiver_links_patient_id'), table_name='caregiver_links')
    op.drop_index(op.f('ix_caregiver_links_caregiver_id'), table_name='caregiver_links')
    op.drop_table('caregiver_links')
    op.drop_index(op.f('ix_push_subscriptions_user_id'), table_name='push_subscriptions')
    op.drop_table('push_subscriptions')
    op.drop_index(op.f('ix_patient_profiles_created_by'), table_name='patient_profiles')
    op.drop_table('patient_profiles')
    op.drop_table('users')
    for name in (
        'scan_verification_status', 'notification_status', 'notification_type', 'dose_care_mode', 'dose_status',
        'medicine_image_type', 'cold_wave_source', 'caregiver_link_status', 'patient_status', 'preferred_language',
        'user_role',
    ):
        postgresql.ENUM(name=name).drop(op.get_bind(), checkfirst=False)
