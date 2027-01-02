"""v0.4.0 independent QA: isolated Alembic 002 -> 003 -> 004 upgrade on a temporary database copy."""

from __future__ import annotations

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
    AnswerRecord, Document, ExtractionFailureRecord, ImportJob, Question, verify_application_schema,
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
    _upgrade(engine, "002")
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

        document = session.scalar(select(Document))
        assert document is not None and (document.question_count, document.failed_count) == (2, 1)
        assert session.scalar(select(ImportJob)) is None  # no fake job for historical documents

    verify_application_schema(engine)
    engine.dispose()


def test_full_chain_002_to_004_in_one_step_and_upgrade_is_idempotent(tmp_path: Path) -> None:
    engine = create_database_engine(f"sqlite:///{(tmp_path / 'chain.db').as_posix()}")
    _upgrade(engine, "002")

    upgrade_database(engine)
    assert _revision(engine) == "004"
    upgrade_database(engine)  # running init twice must be a no-op
    assert _revision(engine) == "004"
    verify_application_schema(engine)
    engine.dispose()


def test_004_constraints_behave_on_migrated_database(legacy_003: Engine) -> None:
    engine = legacy_003
    _upgrade(engine, "004")
    with create_session_factory(engine)() as session:
        session.add(ImportJob(job_id="job-1", document_id=1))
        session.flush()
        job = session.get(ImportJob, "job-1")
        assert job is not None
        assert (job.status, job.stage, job.total_chunks, job.created_questions_count) == ("queued", "queued", 0, 0)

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
        session.add(ImportJob(job_id="job-2", document_id=1))
        session.add(Question(
            document_id=1, order_index=20, type=QuestionType.SINGLE, stem="挂靠任务的题", answer="A",
            analysis="", import_job_id="job-2",
        ))
        session.commit()
        # Deleting a job keeps the question (ON DELETE SET NULL) ...
        session.delete(session.get(ImportJob, "job-2"))
        session.commit()
        kept = session.scalar(select(Question).where(Question.stem == "挂靠任务的题"))
        assert kept is not None and kept.import_job_id is None
        # ... while deleting the document cascades to its jobs.
        session.add(ImportJob(job_id="job-3", document_id=1))
        session.commit()
        session.delete(session.get(Document, 1))
        session.commit()
        assert session.scalar(select(ImportJob)) is None
    engine.dispose()


def test_004_downgrade_is_deliberately_unsupported(legacy_003: Engine) -> None:
    _upgrade(legacy_003, "004")
    config = _config()
    with pytest.raises(RuntimeError), legacy_003.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "003")
    assert _revision(legacy_003) == "004"
    legacy_003.dispose()
