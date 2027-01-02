"""v0.7.0 independent QA: Alembic revision 006 on isolated temporary databases."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from quizforge.init_db import upgrade_database
from quizforge.persistence.database import create_database_engine
from quizforge.persistence.models import verify_application_schema

MIGRATIONS = Path(__file__).resolve().parents[2] / "quizforge" / "persistence" / "migrations"


def _config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS).replace("%", "%%"))
    return config


def _upgrade(engine: Engine, revision: str) -> None:
    config = _config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, revision)


def _revision(engine: Engine) -> str | None:
    with engine.connect() as connection:
        return connection.execute(text("SELECT version_num FROM alembic_version")).scalar()


def test_upgrade_005_to_head_creates_tutor_tables(tmp_path: Path) -> None:
    engine = create_database_engine(f"sqlite:///{(tmp_path / 'v070.db').as_posix()}")
    _upgrade(engine, "005")
    assert _revision(engine) == "005"

    _upgrade(engine, "head")
    assert _revision(engine) == "006"
    inspector = inspect(engine)
    for table in ("study_memories", "tutor_sessions", "tutor_messages"):
        assert table in inspector.get_table_names()

    verify_application_schema(engine)
    engine.dispose()


def test_upgrade_head_via_init_matches_revision_006(tmp_path: Path) -> None:
    engine = create_database_engine(f"sqlite:///{(tmp_path / 'init-head.db').as_posix()}")
    _upgrade(engine, "002")
    upgrade_database(engine)
    assert _revision(engine) == "006"
    engine.dispose()


def test_downgrade_from_006_is_deliberately_unsupported(tmp_path: Path) -> None:
    engine = create_database_engine(f"sqlite:///{(tmp_path / 'no-downgrade.db').as_posix()}")
    _upgrade(engine, "006")
    config = _config()
    with pytest.raises(RuntimeError, match="备份"), engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "005")
    assert _revision(engine) == "006"
    engine.dispose()