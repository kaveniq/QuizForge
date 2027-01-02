"""v0.4.0 independent QA: isolated Alembic 002 -> 003 -> 004 upgrade on a temporary database copy."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from quizforge.domain.enums import QuestionType
from quizforge.init_db import upgrade_database
from quizforge.persistence.database import create_database_engine, create_session_factory
from quizforge.persistence.models import (
    AnswerRecord, ExtractionFailureRecord, Question, verify_application_schema,
)

MIGRATIONS = Path(__file__).resolve().parents[2] / "quizforge" / "persistence" / "migrations"
NOW = datetime.now(UTC).replace(tzinfo=None).isoformat(sep=" ")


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


@pytest.fixture
def legacy_003(tmp_path: Path) -> Engine:
    """A database at revision 003 holding v0.3.0-era rows, including a no-excerpt failure."""
    engine = create_database_engine(f"sqlite:///{(tmp_path / 'legacy-003.db').as_posix()}")
    _upgrade(engine, "001")
    assert _revision(engine) == "001"
    _upgrade(engine, "002")
    assert _revision(engine) == "002"
    file_hash = sha256(b"legacy-v030").hexdigest()
    with engine.begin() as c:
        c.execute(text("INSERT INTO banks (name, created_at, updated_at) VALUES ('旧库', :n, :n)"), {"n": NOW})
        c.execute(text(
            "INSERT INTO documents (bank_id, filename, file_hash, file_path, status, question_count, "
            "failed_count, created_at) VALUES (1, 'old.docx', :h, 'uploads/1_old.docx', 'partial', 2, 1, :n)"
        ), {"h": file_hash, "n": NOW})
        for order, stem in ((1, "旧题一"), (2, "旧题二")):
            c.execute(text(
                "INSERT INTO questions (document_id, order_index, question_no, type, stem, answer, analysis, "
                "review_status, created_at, updated_at) VALUES (1, :o, :o, 'single', :s, 'A', '解析', "
                "'unverified', :n, :n)"
            ), {"o": order, "s": stem, "n": NOW})
        c.execute(text(
            "INSERT INTO answer_records (question_id, user_answer, is_correct, answered_at) "
            "VALUES (1, 'B', 0, :n)"
        ), {"n": NOW})
        c.execute(text(
            "INSERT INTO extraction_failures (document_id, reason, excerpt) VALUES (1, '无原文失败', '摘要')"
        ))
    _upgrade(engine, "003")
    assert _revision(engine) == "003"
    return engine


def test_upgrade_003_to_004_keeps_legacy_rows_readable_and_adds_new_schema(legacy_003: Engine) -> None:
    engine = legacy_003
    with engine.connect() as c:
        before = c.execute(text(
            "SELECT id, document_id, order_index, question_no, type, stem, answer, analysis, review_status, "
            "source_excerpt, created_at, updated_at FROM questions ORDER BY id"
        )).all()

    _upgrade(engine, "004")

    assert _revision(engine) == "004"
    inspector = inspect(engine)
    assert "import_jobs" in inspector.get_table_names()
    job_columns = {col["name"]: col for col in inspector.get_columns("import_jobs")}
    assert set(job_columns) == {
        "job_id", "document_id", "status", "stage", "total_chunks", "completed_chunks",
        "rule_extracted_count", "llm_extracted_count", "created_questions_count", "failed_items_count",
        "error_message", "created_at",
    }
    assert not job_columns["document_id"]["nullable"] and job_columns["error_message"]["nullable"]
    question_columns = {col["name"]: col for col in inspector.get_columns("questions")}
    for name in ("extraction_source", "content_hash", "import_job_id"):
        assert name in question_columns and question_columns[name]["nullable"]
    index_names = {ix["name"] for ix in inspector.get_indexes("questions")}
    assert "ix_questions_document_hash" in index_names
    assert "ix_import_jobs_document_created" in {ix["name"] for ix in inspector.get_indexes("import_jobs")}

    with engine.connect() as c:  # legacy rows are byte-for-byte unchanged
        after = c.execute(text(
            "SELECT id, document_id, order_index, question_no, type, stem, answer, analysis, review_status, "
            "source_excerpt, created_at, updated_at FROM questions ORDER BY id"
        )).all()
    assert after == before

    with create_session_factory(engine)() as session:
        questions = session.scalars(select(Question).order_by(Question.id)).all()
        assert [q.stem for q in questions] == ["旧题一", "旧题二"]
        assert all(q.type is QuestionType.SINGLE for q in questions)
        assert all(
            (q.extraction_source, q.content_hash, q.import_job_id) == (None, None, None) for q in questions
        ), "history must not be back-filled with invented provenance"

        record = session.scalar(select(AnswerRecord))
        assert record is not None and (record.user_answer, record.is_correct) == ("B", False)

        failure = session.scalar(select(ExtractionFailureRecord))
        assert failure is not None
        assert (failure.reason, failure.excerpt, failure.source_excerpt) == ("无原文失败", "摘要", None)

        assert session.execute(text("SELECT question_count, failed_count FROM documents")).one() == (2, 1)
        assert session.scalar(text("SELECT count(*) FROM import_jobs")) == 0

    engine.dispose()


def test_full_chain_002_to_head_in_one_step_and_upgrade_is_idempotent(tmp_path: Path) -> None:
    engine = create_database_engine(f"sqlite:///{(tmp_path / 'chain.db').as_posix()}")
    _upgrade(engine, "002")

    upgrade_database(engine)
    assert _revision(engine) == "005"
    upgrade_database(engine)  # running init twice must be a no-op
    assert _revision(engine) == "005"
    verify_application_schema(engine)
    engine.dispose()


def test_004_constraints_behave_on_migrated_database(legacy_003: Engine) -> None:
    engine = legacy_003
    _upgrade(engine, "004")
    with create_session_factory(engine)() as session:
        insert_job = text("INSERT INTO import_jobs(job_id, document_id, created_at) VALUES (:id, 1, CURRENT_TIMESTAMP)")
        session.execute(insert_job, {"id": "job-1"})
        job = session.execute(text("SELECT status, stage, total_chunks, created_questions_count FROM import_jobs")).one()
        assert job == ("queued", "queued", 0, 0)

        def question(order: int, digest: str | None) -> Question:
            return Question(
                document_id=1, order_index=order, type=QuestionType.SINGLE, stem=f"新题{order}", answer="A",
                analysis="", content_hash=digest, extraction_source="rule", import_job_id="job-1",
            )

        # Many NULL hashes (legacy rows) are fine; duplicate non-NULL hashes are not.
        session.add_all([question(10, None), question(11, None), question(12, "d" * 64)])
        session.flush()
        session.add(question(13, "d" * 64))
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

    with create_session_factory(engine)() as session:
        session.execute(insert_job, {"id": "job-2"})
        session.add(Question(
            document_id=1, order_index=20, type=QuestionType.SINGLE, stem="挂靠任务的题", answer="A",
            analysis="", import_job_id="job-2",
        ))
        session.commit()
        # Deleting a job keeps the question (ON DELETE SET NULL) ...
        session.execute(text("DELETE FROM import_jobs WHERE job_id='job-2'"))
        session.commit()
        kept = session.scalar(select(Question).where(Question.stem == "挂靠任务的题"))
        assert kept is not None and kept.import_job_id is None
        # ... while deleting the document cascades to its jobs.
        session.execute(insert_job, {"id": "job-3"})
        session.commit()
        session.execute(text("DELETE FROM documents WHERE id=1"))
        session.commit()
        assert session.scalar(text("SELECT count(*) FROM import_jobs")) == 0
    engine.dispose()


def test_004_downgrade_is_deliberately_unsupported(legacy_003: Engine) -> None:
    _upgrade(legacy_003, "004")
    config = _config()
    with pytest.raises(RuntimeError), legacy_003.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "003")
    assert _revision(legacy_003) == "004"
    legacy_003.dispose()


def test_005_on_sqlite_backup_preserves_every_v040_column_and_row(legacy_003: Engine, tmp_path: Path) -> None:
    """NFR-03/08: fixture upgrades from base via 001–003; snapshot a populated 004."""
    _upgrade(legacy_003, "004")
    with legacy_003.begin() as conn:
        conn.execute(text(
            "INSERT INTO import_jobs(job_id,document_id,created_at,status,stage,total_chunks,completed_chunks,"
            "created_questions_count,rule_extracted_count,failed_items_count) "
            "VALUES ('historical',1,:now,'partial','finished',2,2,2,2,1)"
        ), {"now": NOW})
        conn.execute(text(
            "UPDATE questions SET import_job_id='historical', extraction_source='rule', content_hash=:digest "
            "WHERE id=1"
        ), {"digest": "c" * 64})
    assert legacy_003.url.database
    copy_path = tmp_path / "isolated-004-backup.db"
    with closing(sqlite3.connect(legacy_003.url.database)) as old, closing(sqlite3.connect(copy_path)) as snapshot:
        old.backup(snapshot)
    migrated = create_database_engine(f"sqlite:///{copy_path.as_posix()}")
    try:
        upgrade_database(migrated)
        assert _revision(migrated) == "005" and _revision(legacy_003) == "004"
        verify_application_schema(migrated)
        with legacy_003.connect() as old, migrated.connect() as new:
            tables = set(inspect(legacy_003).get_table_names()) - {"alembic_version"}
            for table in sorted(tables):
                before = old.exec_driver_sql(f'SELECT * FROM "{table}" ORDER BY rowid')
                columns = ", ".join(f'"{name}"' for name in before.keys())
                assert new.exec_driver_sql(f'SELECT {columns} FROM "{table}" ORDER BY rowid').all() == before.all()
            assert new.exec_driver_sql(
                "SELECT canonical_text,cleaned_at,cleaning_summary,duplicate_skipped_count FROM documents"
            ).one() == (None, None, None, 0)
            assert new.exec_driver_sql("SELECT skipped_duplicate_count FROM import_jobs").scalar_one() == 0
            assert new.exec_driver_sql("PRAGMA integrity_check").scalar_one() == "ok"
            assert new.exec_driver_sql("PRAGMA foreign_key_check").all() == []
        added = {}
        for table in tables:
            old_columns = {col["name"] for col in inspect(legacy_003).get_columns(table)}
            for col in inspect(migrated).get_columns(table):
                if col["name"] not in old_columns:
                    added[table, col["name"]] = col
        assert set(added) == {
            ("documents", "canonical_text"), ("documents", "cleaned_at"), ("documents", "cleaning_summary"),
            ("documents", "duplicate_skipped_count"), ("import_jobs", "skipped_duplicate_count"),
        }
        assert all(col["nullable"] or col["default"] is not None for col in added.values())
    finally:
        migrated.dispose()
        legacy_003.dispose()
