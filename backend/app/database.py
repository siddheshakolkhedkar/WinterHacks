from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import create_engine, event
from sqlalchemy.engine import URL, Connection, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings


def get_database_url() -> URL:
    database_url = get_settings().database_url
    if database_url is None:
        raise RuntimeError("DATABASE_URL must be configured for database access.")

    try:
        url = make_url(database_url.get_secret_value())
    except (ArgumentError, ValueError):
        raise RuntimeError("DATABASE_URL has an invalid format.") from None
    if url.drivername in {"postgres", "postgresql"}:
        return url.set(drivername="postgresql+psycopg2")
    return url


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    engine = create_engine(get_database_url(), pool_pre_ping=True, hide_parameters=True)
    if engine.dialect.name == "postgresql":
        event.listen(engine, "begin", set_transaction_timezone)
    return sessionmaker(bind=engine)


def set_transaction_timezone(connection: Connection) -> None:
    # A transaction-local setting also works when Neon pools by transaction.
    connection.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")


def get_db() -> Iterator[Session]:
    session_factory = get_session_factory()
    with session_factory() as session:
        yield session
