"""Allow replacement doses while preserving cancelled slots and schedule cutoffs."""

import sqlalchemy as sa
from alembic import op

revision = "20261220_04"
down_revision = "20261218_03"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("medication_schedules", sa.Column("effective_from", sa.DateTime(timezone=True)))
    op.create_index("uq_dose_records_live_schedule_slot", "dose_records", ["schedule_id", "scheduled_at"],
                    unique=True, postgresql_where=sa.text("status <> 'cancelled'"))
    op.drop_constraint(op.f("uq_dose_records_schedule_id_scheduled_at"), "dose_records", type_="unique")


def downgrade() -> None:
    # This fails safely if historical cancelled rows share a slot with their replacements.
    op.create_unique_constraint(op.f("uq_dose_records_schedule_id_scheduled_at"), "dose_records", ["schedule_id", "scheduled_at"])
    op.drop_index("uq_dose_records_live_schedule_slot", table_name="dose_records")
    op.drop_column("medication_schedules", "effective_from")
