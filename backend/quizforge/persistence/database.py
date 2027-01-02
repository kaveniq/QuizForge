import logging
import random
import sqlite3
from collections.abc import Callable, Collection, Mapping
from time import sleep
from typing import TypeVar

from sqlalchemy import create_engine, event, inspect
from sqlalchemy.engine import Connection, Engine, make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import ConnectionPoolEntry

from quizforge.config import load_settings

logger = logging.getLogger(__name__)
T = TypeVar("T")

_SQLITE_LOCK_MAX_RETRIES = 8
_SQLITE_LOCK_BASE_DELAY_SECONDS = 0.01
_SQLITE_LOCK_MAX_DELAY_SECONDS = 0.2


class Base(DeclarativeBase):
    pass


def is_sqlite_busy_error(error: BaseException) -> bool:
    if not isinstance(error, OperationalError):
        return False
    message = str(getattr(error, "orig", error)).lower()
    return (
        "database is locked" in message
        or "database table is locked" in message
        or "database is busy" in message
    )


def run_with_sqlite_retry(
    action: Callable[[], T],
    *,
    session: Session | None = None,
    max_retries: int = _SQLITE_LOCK_MAX_RETRIES,
    base_delay: float = _SQLITE_LOCK_BASE_DELAY_SECONDS,
) -> T:
    """Retry a short SQLite transaction on transient lock/busy OperationalError."""
    for attempt in range(max_retries + 1):
        try:
            return action()
        except OperationalError as error:
            if not is_sqlite_busy_error(error) or attempt >= max_retries:
                raise
            if session is not None:
                session.rollback()
            delay = min(base_delay * (2 ** attempt), _SQLITE_LOCK_MAX_DELAY_SECONDS)
            jitter = random.uniform(0.0, base_delay)
            logger.warning(
                "SQLite 写锁冲突，退避重试",
                extra={"fields": {"attempt": attempt + 1, "delay_ms": round((delay + jitter) * 1000, 2)}},
            )
            sleep(delay + jitter)
    raise AssertionError("重试次数必须非负")


def create_database_engine(database_url: str, *, busy_timeout_ms: int | None = None) -> Engine:
    url = make_url(database_url)
    if url.get_backend_name() != "sqlite":
        raise ValueError("DATABASE_URL 必须使用 SQLite")

    timeout_ms = load_settings().db_busy_timeout_ms if busy_timeout_ms is None else busy_timeout_ms
    is_file_db = url.database not in (None, "", ":memory:") and url.query.get("mode") != "memory"

    database_engine = create_engine(
        url,
        connect_args={"check_same_thread": False, "timeout": timeout_ms / 1000},
    )

    def _configure_sqlite(
        dbapi_connection: sqlite3.Connection, connection_record: ConnectionPoolEntry
    ) -> None:
        # Explicit BEGIN gives SQLite transactional reads on Python 3.11.
        dbapi_connection.isolation_level = None
        cursor = dbapi_connection.execute("PRAGMA foreign_keys=ON")
        cursor.close()
        cursor = dbapi_connection.execute(f"PRAGMA busy_timeout={timeout_ms}")
        cursor.close()
        if is_file_db:
            cursor = dbapi_connection.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    event.listen(database_engine, "connect", _configure_sqlite)
    event.listen(database_engine, "begin", _begin_transaction)
    return database_engine


def _begin_transaction(connection: Connection) -> None:
    connection.exec_driver_sql("BEGIN")


def create_session_factory(database_engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=database_engine, expire_on_commit=False)


def verify_database(
    database_engine: Engine, *, required_tables: Collection[str] = (),
    required_columns: Mapping[str, Collection[str]] | None = None,
) -> None:
    with database_engine.connect() as connection:
        if connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() != 1:
            raise RuntimeError("SQLite 未启用外键约束")
        inspector = inspect(connection)
        tables = set(inspector.get_table_names()) if required_tables or required_columns else set()
        if not set(required_tables).issubset(tables) or any(
            table not in tables
            or not set(columns).issubset(column["name"] for column in inspector.get_columns(table))
            for table, columns in (required_columns or {}).items()
        ):
            raise RuntimeError(
                "数据库尚未初始化或需要迁移。请按 README 备份后在 backend 目录运行 "
                "python -m quizforge.init_db"
            )


_default_settings = load_settings()
engine = create_database_engine(
    _default_settings.database_url,
    busy_timeout_ms=_default_settings.db_busy_timeout_ms,
)
SessionLocal = create_session_factory(engine)
