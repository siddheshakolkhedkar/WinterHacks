"""Store revocable auth sessions and shared request rate limits."""

from alembic import op
import sqlalchemy as sa

revision = "20261217_02"
down_revision = "20261217_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "auth_sessions",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("expires_at > created_at", name=op.f("ck_auth_sessions_valid_expiry")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_auth_sessions_user_id_users"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_auth_sessions")),
    )
    op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["user_id"])
    op.create_index("ix_auth_sessions_expires_at", "auth_sessions", ["expires_at"])
    op.create_table(
        "auth_rate_limits",
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.CheckConstraint("attempts > 0", name=op.f("ck_auth_rate_limits_positive_attempts")),
        sa.PrimaryKeyConstraint("key", "window_end", name=op.f("pk_auth_rate_limits")),
    )
    op.create_index("ix_auth_rate_limits_window_end", "auth_rate_limits", ["window_end"])
    op.drop_index("ix_patient_invitations_pairing_code_hash", table_name="patient_invitations")
    op.create_index("ix_patient_invitations_pairing_code_hash", "patient_invitations", ["pairing_code_hash"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_patient_invitations_pairing_code_hash", table_name="patient_invitations")
    op.create_index("ix_patient_invitations_pairing_code_hash", "patient_invitations", ["pairing_code_hash"])
    op.drop_table("auth_rate_limits")
    op.drop_table("auth_sessions")
