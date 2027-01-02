"""Isolated Alembic 003 upgrade preserves legacy rows (NFR-03)."""

from __future__ import annotations

from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select, text
from quizforge.domain.enums import QuestionType
from quizforge.persistence.database import create_database_engine, create_session_factory
from quizforge.persistence.models import AnswerRecord, ExtractionFailureRecord, Question

MIGRATIONS = (
    Path(__file__).resolve().parents[2] / "quizforge" / "persistence" / "migrations"
)


def _config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS).replace("%", "%%"))
    return config


def test_migration_003_preserves_questions_answers_and_blank_excerpt_failures(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "pre-003.db"
    url = f"sqlite:///{db_path.as_posix()}"
    engine = create_database_engine(url)
    config = _config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "002")

    now = datetime.now(UTC).replace(tzinfo=None).isoformat(sep=" ")
    file_hash = sha256(b"legacy-v030").hexdigest()
    with engine.begin() as connection:
        connection.execute(
            text("INSERT INTO banks (name, created_at, updated_at) VALUES ('迁移', :now, :now)"),
            {"now": now},
        )
        connection.execute(
            text(
                """
                INSERT INTO documents (
                    bank_id, filename, file_hash, file_path, status,
                    question_count, failed_count, created_at
                ) VALUES (1, 'old.docx', :hash, 'uploads/1.docx', 'success', 1, 1, :now)
                """
            ),
            {"hash": file_hash, "now": now},
        )
        connection.execute(
            text(
                """
                INSERT INTO questions (
                    document_id, order_index, question_no, type, stem, answer,
                    analysis, review_status, created_at, updated_at
                ) VALUES (1, 1, '1', 'single', '旧题', 'A', '', 'unverified', :now, :now)
                """
            ),
            {"now": now},
        )
        connection.execute(
            text(
                """
                INSERT INTO answer_records (
                    question_id, user_answer, is_correct, answered_at
                ) VALUES (1, 'B', 0, :now)
                """
            ),
            {"now": now},
        )
        connection.execute(
            text(
                """
                INSERT INTO extraction_failures (document_id, reason, excerpt)
                VALUES (1, '无原文失败', '摘要')
                """
            ),
        )

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "003")

    with create_session_factory(engine)() as session:
        question = session.scalar(select(Question).where(Question.id == 1))
        assert question is not None
        assert question.type is QuestionType.SINGLE
        assert question.stem == "旧题"
        assert question.key_points is None

        record = session.scalar(select(AnswerRecord).where(AnswerRecord.id == 1))
        assert record is not None
        assert record.user_answer == "B"
        assert record.is_correct is False
        assert record.judge_mode is None

        failure = session.scalar(select(ExtractionFailureRecord))
        assert failure is not None
        assert failure.source_excerpt is None
        assert failure.retry_question_ids is None

    engine.dispose()