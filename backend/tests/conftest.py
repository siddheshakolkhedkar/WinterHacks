from contextlib import ExitStack
import os
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.config import Settings, get_settings
from app.database import get_db, set_transaction_timezone
from app.main import app
from sqlalchemy import event


@pytest.fixture
def postgres_sessions():
    raw_url = os.getenv("TEST_DATABASE_URL")
    if not raw_url:
        pytest.skip("Set TEST_DATABASE_URL to a dedicated loopback PostgreSQL test database.")
    url = make_url(raw_url)
    if (
        url.drivername not in {"postgresql", "postgresql+psycopg2"}
        or url.host not in {"localhost", "127.0.0.1", "::1"}
        or url.database != "medicine_auth_test" or url.query
    ):
        pytest.fail("TEST_DATABASE_URL must target the dedicated loopback medicine_auth_test database.")
    url = url.set(drivername="postgresql+psycopg2")
    schema = "auth_test_" + uuid4().hex
    admin = create_engine(url)
    engine = create_engine(url, connect_args={"options": f"-c search_path={schema}"}, hide_parameters=True)
    event.listen(engine, "begin", set_transaction_timezone)
    with admin.begin() as connection:
        connection.exec_driver_sql(f"CREATE SCHEMA {schema}")
    try:
        with engine.begin() as connection:
            config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
            command.check(config)
        yield sessionmaker(bind=engine)
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
        admin.dispose()


@pytest.fixture
def clients(postgres_sessions):
    settings = Settings(
        _env_file=None, app_env="production", frontend_url="https://testserver",
        jwt_secret_key="isolated-test-signing-key-that-is-at-least-32-bytes",
        invitation_hash_key="isolated-test-invitation-key-at-least-32-bytes",
    )

    def db_override():
        with postgres_sessions() as session:
            yield session

    app.dependency_overrides.update({get_db: db_override, get_settings: lambda: settings})
    try:
        with ExitStack() as stack:
            def new_client():
                return stack.enter_context(TestClient(app, base_url="https://testserver"))
            yield new_client
    finally:
        app.dependency_overrides.clear()
