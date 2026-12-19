from io import StringIO
from pathlib import Path
import re

from alembic import command
from alembic.config import Config
from sqlalchemy import CheckConstraint, DateTime, Enum, Numeric, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import URL
from sqlalchemy.orm import configure_mappers

import app.database
from app.models import Base


TABLES = {
    "users", "patient_profiles", "caregiver_links", "patient_invitations", "prescriptions",
    "medicines", "medicine_images", "medication_schedules", "dose_records", "scan_records",
    "notifications", "push_subscriptions", "cold_wave_events",
}


def test_postgresql_models_register_and_preserve_history() -> None:
    configure_mappers()

    expected = TABLES | {"auth_sessions", "auth_rate_limits"}
    assert set(Base.metadata.tables) == expected
    assert {mapper.local_table.name for mapper in Base.registry.mappers} == expected
    for name in TABLES | {"auth_sessions"}:
        table = Base.metadata.tables[name]
        assert tuple(table.primary_key.columns.keys()) == ("id",)
        assert isinstance(table.c.id.type, Uuid) and table.c.id.type.as_uuid
        for column in table.columns:
            if isinstance(column.type, DateTime):
                assert column.type.timezone
        assert all(foreign_key.ondelete == "RESTRICT" for foreign_key in table.foreign_keys)

    assert Base.metadata.tables["patient_profiles"].c.user_id.nullable
    assert Base.metadata.tables["medicines"].c.ingredients.nullable
    assert isinstance(Base.metadata.tables["medicines"].c.ingredients.type, JSONB)


def test_dose_snapshots_and_database_guards() -> None:
    tables = Base.metadata.tables
    doses = tables["dose_records"]
    assert isinstance(doses.c.medicine_identity_snapshot.type, JSONB)
    assert not doses.c.medicine_identity_snapshot.nullable
    assert isinstance(doses.c.dose_quantity.type, Numeric) and doses.c.dose_quantity.type.asdecimal
    live_slot = next(index for index in doses.indexes if index.name == "uq_dose_records_live_schedule_slot")
    assert tuple(live_slot.columns.keys()) == ("schedule_id", "scheduled_at")
    assert live_slot.unique and str(live_slot.dialect_options["postgresql"]["where"]) == "status <> 'cancelled'"
    for name, index_name, condition in (
        ("caregiver_links", "uq_caregiver_links_active_patient", "status = 'active'"),
        ("cold_wave_events", "uq_cold_wave_events_active_patient", "is_active"),
    ):
        index = next(index for index in tables[name].indexes if index.name == index_name)
        assert index.unique and str(index.dialect_options["postgresql"]["where"]) == condition

    for name, condition in (
        ("dose_records", "dose_quantity > 0"),
        ("medicines", "stock_quantity >= 0"),
        ("medication_schedules", "end_date IS NULL OR end_date >= start_date"),
    ):
        assert condition in {
            str(constraint.sqltext) for constraint in tables[name].constraints if isinstance(constraint, CheckConstraint)
        }


def test_initial_migration_renders_postgresql_schema(monkeypatch) -> None:
    monkeypatch.setattr(app.database, "get_database_url", lambda: URL.create("postgresql+psycopg2"))
    output = StringIO()
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"), output_buffer=output)
    command.upgrade(config, "20261217_01", sql=True)
    upgrade = output.getvalue()

    assert set(re.findall(r"CREATE TABLE (\w+) \(", upgrade)) == TABLES | {"alembic_version"}
    enum_names = {
        column.type.name for table in Base.metadata.tables.values()
        for column in table.columns if isinstance(column.type, Enum)
    }
    assert set(re.findall(r"CREATE TYPE (\w+) AS ENUM", upgrade)) == enum_names
    assert "CREATE UNIQUE INDEX uq_users_email_lower ON users (lower(email))" in upgrade
    assert "DROP " not in upgrade

    output.seek(0)
    output.truncate()
    command.downgrade(config, "20261217_01:base", sql=True)
    assert set(re.findall(r"DROP TYPE (\w+)", output.getvalue())) == enum_names
