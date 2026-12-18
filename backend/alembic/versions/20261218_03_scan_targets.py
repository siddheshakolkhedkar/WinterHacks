"""Allow verification records for a medicine without a generated dose."""

from alembic import op
import sqlalchemy as sa

revision = "20261218_03"
down_revision = "20261217_02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("scan_records", sa.Column("medicine_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_scan_records_medicine_id_medicines"), "scan_records", "medicines",
        ["medicine_id"], ["id"], ondelete="RESTRICT",
    )
    op.create_index(op.f("ix_scan_records_medicine_id"), "scan_records", ["medicine_id"])
    op.alter_column("scan_records", "dose_record_id", existing_type=sa.UUID(), nullable=True)
    op.create_check_constraint(
        op.f("ck_scan_records_exactly_one_target"), "scan_records",
        "(dose_record_id IS NULL) <> (medicine_id IS NULL)",
    )


def downgrade() -> None:
    # A database with medicine-only scans must retain this revision to preserve the records.
    op.alter_column("scan_records", "dose_record_id", existing_type=sa.UUID(), nullable=False)
    op.drop_constraint(op.f("ck_scan_records_exactly_one_target"), "scan_records", type_="check")
    op.drop_index(op.f("ix_scan_records_medicine_id"), table_name="scan_records")
    op.drop_constraint(op.f("fk_scan_records_medicine_id_medicines"), "scan_records", type_="foreignkey")
    op.drop_column("scan_records", "medicine_id")
