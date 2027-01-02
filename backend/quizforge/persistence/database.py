import sqlite3
from collections.abc import Collection, Mapping

from sqlalchemy import create_engine, event, inspect
from sqlalchemy.engine import Connection, Engine, make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import ConnectionPoolEntry

from quizforge.config import load_settings


class Base(DeclarativeBase):
    pass


def create_database_engine(database_url: str) -> Engine:
    url = make_url(database_url)
    if url.get_backend_name() != "sqlite":
        raise ValueError("DATABASE_URL 必须使用 SQLite")

    database_engine = create_engine(url, connect_args={"check_same_thread": False})
    event.listen(database_engine, "connect", _configure_sqlite)
    event.listen(database_engine, "begin", _begin_transaction)
    return database_engine


def _configure_sqlite(
    dbapi_connection: sqlite3.Connection, connection_record: ConnectionPoolEntry
) -> None:
    # Explicit BEGIN gives SQLite transactional reads on Python 3.11.
    dbapi_connection.isolation_level = None
    cursor = dbapi_connection.execute("PRAGMA foreign_keys=ON")
    cursor.close()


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


engine = create_database_engine(load_settings().database_url)
SessionLocal = create_session_factory(engine)
