import json
import logging
import sqlite3
from contextlib import closing
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from quizforge.config import Settings
from quizforge.domain.enums import DocumentStatus, QuestionType, ReviewStatus
from quizforge.domain.schemas import QuestionPatch
from quizforge.errors import ERROR_STATUS_CODES, ErrorCode, QuizForgeError
from quizforge.init_db import create_data_directories
from quizforge.persistence.database import Base, create_database_engine, verify_database
from quizforge.persistence.models import AnswerRecord, Bank, Document, IssueFlag, Question
from quizforge.persistence.repositories import (
    AnswerRecordRepository,
    BankRepository,
    DocumentRepository,
    IssueFlagRepository,
    QuestionRepository,
    backup_database,
)
from tests.conftest import FakeLLMClient


def _seed_bank(session: Session, name: str = "计算机网络") -> tuple[Bank, Document, Question]:
    bank = BankRepository(session).create(Bank(name=name))
    document = DocumentRepository(session).create(
        Document(bank_id=bank.id, filename="review.docx", file_hash=f"{bank.id:064x}",
                 file_path=f"uploads/{bank.id}_review.docx")
    )
    question = QuestionRepository(session).create(
        Question(document_id=document.id, order_index=1, type=QuestionType.JUDGE, stem="这是判断题。")
    )
    return bank, document, question


def test_health(client: TestClient, test_settings: Settings) -> None:
    response = client.get("/health", headers={"Origin": "http://localhost:5173"})

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "0.6.0", "db": "ok"}
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "未配置模型密钥" in test_settings.log_file.read_text(encoding="utf-8")


def test_quizforge_error(client: TestClient, test_app: FastAPI) -> None:
    @test_app.get("/test-domain-error")
    def raise_domain_error() -> None:
        raise QuizForgeError(ErrorCode.QUESTION_VALIDATION_FAILED, "题目校验失败", ["V4"])

    response = client.get("/test-domain-error")

    assert response.status_code == 422
    assert response.json() == {
        "error": {"code": "QUESTION_VALIDATION_FAILED", "message": "题目校验失败", "detail": ["V4"]}
    }
    assert len(ERROR_STATUS_CODES) == len(ErrorCode) == 15


def test_request_validation_error(client: TestClient, test_app: FastAPI) -> None:
    @test_app.get("/test-validation")
    def require_integer(value: int) -> int:
        return value

    response = client.get("/test-validation", params={"value": "invalid"})

    assert response.status_code == 400
    assert response.json() == {
        "error": {
            "code": "INVALID_INPUT",
            "message": "请求参数无效",
            "detail": [{"loc": ["query", "value"], "type": "int_parsing"}],
        }
    }


def test_unexpected_error_is_redacted(
    client: TestClient, test_app: FastAPI, test_settings: Settings
) -> None:
    marker = "PRIVATE_TEST_VALUE"

    @test_app.get("/test-unexpected-error")
    def raise_unexpected_error() -> None:
        raise RuntimeError(marker)

    response = client.get("/test-unexpected-error", headers={"Origin": "http://localhost:5173"})

    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert response.json() == {
        "error": {"code": "INTERNAL_ERROR", "message": "服务器内部错误", "detail": None}
    }
    log_entry = test_settings.log_file.read_text(encoding="utf-8").splitlines()[-1]
    assert marker not in log_entry
    assert str(test_settings.data_dir) not in log_entry
    fields = json.loads(log_entry.split(" | ", 4)[-1])
    assert fields["code"] == "INTERNAL_ERROR"
    assert fields["stack"][-1]["function"] == "raise_unexpected_error"


def test_foreign_keys_on_every_connection(db_engine: Engine, db_session: Session) -> None:
    with db_engine.connect() as first, db_engine.connect() as second:
        assert first.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
        assert second.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1

    with pytest.raises(IntegrityError), db_session.begin_nested():
        DocumentRepository(db_session).create(
            Document(bank_id=999, filename="missing.docx", file_hash="a" * 64,
                     file_path="uploads/missing.docx")
        )


@pytest.mark.parametrize("parent", ["bank", "document"])
def test_cascade_counts_delete_and_rollback(db_session: Session, parent: str) -> None:
    bank, document, question = _seed_bank(db_session)
    AnswerRecordRepository(db_session).create(AnswerRecord(question_id=question.id, is_correct=False))
    IssueFlagRepository(db_session).create(IssueFlag(question_id=question.id))
    file_path = document.file_path
    db_session.commit()
    bank_id = bank.id
    child_models = (Document, Question, AnswerRecord, IssueFlag)

    def delete_parent() -> None:
        if parent == "bank":
            stats = BankRepository(db_session).delete(bank)
        else:
            stats = DocumentRepository(db_session).delete(document)
        assert stats.model_dump() == {
            "deleted_documents": 1, "deleted_questions": 1, "deleted_records": 1,
            "deleted_issues": 1, "file_paths": [file_path],
        }

    delete_parent()
    assert all(db_session.scalar(select(func.count()).select_from(model)) == 0 for model in child_models)
    db_session.rollback()

    assert all(db_session.scalar(select(func.count()).select_from(model)) == 1 for model in child_models)
    delete_parent()
    db_session.commit()
    assert all(db_session.scalar(select(func.count()).select_from(model)) == 0 for model in child_models)
    assert (db_session.get(Bank, bank_id) is None) == (parent == "bank")


def test_model_constraints_and_defaults(db_session: Session) -> None:
    bank, document, question = _seed_bank(db_session, "Computer Networks")
    assert document.status == DocumentStatus.PENDING
    assert question.options == []
    assert question.answer == question.source_excerpt == ""
    assert question.review_status == ReviewStatus.UNVERIFIED
    bank_id = bank.id
    document_id = document.id
    assert BankRepository(db_session).get_by_name("COMPUTER NETWORKS") == bank

    duplicates_and_invalid = [
        Bank(name="computer networks"),
        Document(
            bank_id=bank_id, filename="copy.docx", file_hash=document.file_hash, file_path="uploads/copy"
        ),
        Question(document_id=document_id, order_index=1, type=QuestionType.JUDGE, stem="重复顺序号"),
        Question(document_id=document_id, order_index=2, type=QuestionType.JUDGE,
                 stem="原文缺答案", review_status=ReviewStatus.CORRECTED),
    ]
    for value in duplicates_and_invalid:
        with pytest.raises(IntegrityError), db_session.begin_nested():
            db_session.add(value)
            db_session.flush()


def test_repository_pages_and_provenance(db_session: Session) -> None:
    bank, document, question = _seed_bank(db_session)
    questions = QuestionRepository(db_session)
    questions.create_many([
        Question(document_id=document.id, order_index=3, type=QuestionType.JUDGE, stem="第三题"),
        Question(document_id=document.id, order_index=2, type=QuestionType.JUDGE, stem="第二题"),
    ])
    question.source_excerpt = "1. 这是判断题。"
    questions.update(question)
    issues = IssueFlagRepository(db_session)
    issues.create(IssueFlag(question_id=question.id, note="核对原文"))

    banks, bank_total = BankRepository(db_session).list()
    assert bank_total == 1
    assert (banks[0].document_count, banks[0].question_count) == (1, 3)
    assert DocumentRepository(db_session).list(bank.id) == ([document], 1)
    page, total = questions.list(bank_id=bank.id, document_id=document.id, limit=2)
    assert total == 3
    assert [item.order_index for item in page] == [1, 2]
    assert page[0].source_excerpt == "1. 这是判断题。"
    assert page[0].source_filename == document.filename
    assert page[0].model_dump(mode="json")["created_at"].endswith("Z")
    assert questions.get_detail(question.id) == page[0]
    issue_page, issue_total = issues.list()
    assert issue_total == 1
    assert issue_page[0].stem_excerpt == question.stem
    assert issue_page[0].bank_name == bank.name


def test_latest_wrong_record_filters_after_ranking(db_session: Session) -> None:
    bank, _, fixed = _seed_bank(db_session)
    other_bank, document, still_wrong = _seed_bank(db_session, "高等数学")
    answered_at = datetime(2026, 1, 1)
    records = AnswerRecordRepository(db_session)
    records.create(AnswerRecord(question_id=fixed.id, is_correct=False, answered_at=answered_at))
    records.create(AnswerRecord(question_id=fixed.id, is_correct=True, answered_at=answered_at))
    records.create(AnswerRecord(question_id=still_wrong.id, is_correct=False, answered_at=answered_at))
    records.create(
        AnswerRecord(
            question_id=still_wrong.id, user_answer="false", is_correct=False, answered_at=answered_at
        )
    )
    later_wrong = QuestionRepository(db_session).create(
        Question(document_id=document.id, order_index=2, type=QuestionType.JUDGE, stem="第二题")
    )
    records.create(
        AnswerRecord(question_id=later_wrong.id, is_correct=False, answered_at=datetime(2026, 2, 1))
    )

    page, total = records.list_wrong(bank_id=other_bank.id, skip=1, limit=1)
    assert total == 2
    assert [(record.question_id, record.user_answer) for record in page] == [(still_wrong.id, "false")]
    assert records.list_wrong(bank_id=bank.id) == ([], 0)
    assert [record.question_id for record in records.list_wrong()[0]] == [later_wrong.id, still_wrong.id]


def test_online_backup_keeps_latest_ten(
    db_session: Session, db_engine: Engine, test_settings: Settings
) -> None:
    bank, _, _ = _seed_bank(db_session)
    db_session.commit()
    old_backups = [
        test_settings.backups_dir / f"quizforge-202001{day:02d}-000000.db" for day in range(1, 11)
    ]
    for path in old_backups:
        path.touch()
    manual = test_settings.backups_dir / "manual-20200101.db"
    manual.touch()

    backup_path = backup_database(db_engine, test_settings)

    assert backup_path.parent == test_settings.backups_dir
    assert set(test_settings.backups_dir.iterdir()) == {*old_backups[1:], manual, backup_path}
    with closing(sqlite3.connect(backup_path)) as snapshot:
        assert snapshot.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert snapshot.execute("SELECT name FROM banks").fetchone() == (bank.name,)


def test_settings_default_database_follows_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    settings = Settings(_env_file=None, data_dir=tmp_path)
    assert settings.database_url == f"sqlite:///{(tmp_path / 'quizforge.db').as_posix()}"
    assert len(Settings.model_fields) == 31
    assert settings.pipeline_strip_headers_footers is True
    assert settings.pipeline_stitch_broken_lines is True
    assert settings.pipeline_merge_detached_answers is True
    assert settings.pipeline_header_footer_min_repeat == 3


def test_question_patch_ignores_read_only_fields() -> None:
    patch = QuestionPatch.model_validate({"answer": "", "order_index": 88, "source_excerpt": "x"})
    assert patch.model_dump(exclude_unset=True) == {"answer": ""}


def test_fake_llm_default_and_scripted_responses(fake_llm_client: FakeLLMClient) -> None:
    default = json.loads(fake_llm_client.extract("输入"))
    assert [question["answer"] for question in default["questions"]] == ["A", ""]
    assert default["skipped"] == [{"question_no": "3", "reason": "简答题，不支持"}]

    fake_llm_client.responses.extend([
        "{", '{"questions":[],"skipped":[]}',
        QuizForgeError(ErrorCode.LLM_TIMEOUT, "模型超时"),
        QuizForgeError(ErrorCode.LLM_UPSTREAM_ERROR, "模型服务异常"),
    ])
    assert fake_llm_client.extract("输入") == "{"
    assert json.loads(fake_llm_client.extract("输入", "无效 JSON"))["questions"] == []
    assert fake_llm_client.calls[-1] == ("输入", "无效 JSON")
    for code, status in [(ErrorCode.LLM_TIMEOUT, 504), (ErrorCode.LLM_UPSTREAM_ERROR, 502)]:
        with pytest.raises(QuizForgeError) as error:
            fake_llm_client.extract("输入")
        assert (error.value.code, error.value.status_code) == (code, status)


def test_all_error_codes_map_to_contract_statuses() -> None:
    contract = {
        ErrorCode.INVALID_FILE_TYPE: 400,
        ErrorCode.FILE_TOO_LARGE: 400,
        ErrorCode.INVALID_INPUT: 400,
        ErrorCode.BANK_NOT_FOUND: 404,
        ErrorCode.DOCUMENT_NOT_FOUND: 404,
        ErrorCode.IMPORT_JOB_NOT_FOUND: 404,
        ErrorCode.QUESTION_NOT_FOUND: 404,
        ErrorCode.ISSUE_NOT_FOUND: 404,
        ErrorCode.DUPLICATE_BANK_NAME: 409,
        ErrorCode.DUPLICATE_DOCUMENT: 409,
        ErrorCode.QUESTION_VALIDATION_FAILED: 422,
        ErrorCode.EXTRACTION_FAILED: 422,
        ErrorCode.LLM_UPSTREAM_ERROR: 502,
        ErrorCode.LLM_TIMEOUT: 504,
        ErrorCode.INTERNAL_ERROR: 500,
    }

    assert set(ErrorCode) == set(contract)
    assert ERROR_STATUS_CODES == contract
    for code, status in contract.items():
        assert QuizForgeError(code, "独立 QA 契约校验").status_code == status


def test_duplicate_file_hash_rejected_across_banks(db_session: Session) -> None:
    _, document, _ = _seed_bank(db_session, "计算机网络")
    other_bank = BankRepository(db_session).create(Bank(name="高等数学"))

    with pytest.raises(IntegrityError), db_session.begin_nested():
        DocumentRepository(db_session).create(
            Document(
                bank_id=other_bank.id,
                filename="different.docx",
                file_hash=document.file_hash,
                file_path="uploads/different.docx",
            )
        )


def test_rotating_file_logger_config(client: TestClient, test_settings: Settings) -> None:
    rotating = [
        handler
        for handler in logging.getLogger("quizforge").handlers
        if isinstance(handler, RotatingFileHandler)
    ]
    assert rotating, "启动后未在 quizforge logger 上配置 RotatingFileHandler"

    handler = rotating[0]
    assert handler.maxBytes == 5 * 1024 * 1024
    assert handler.backupCount == 5
    assert Path(handler.baseFilename).resolve() == test_settings.log_file.resolve()


def test_init_db_is_idempotent(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{(tmp_path / 'quizforge.db').as_posix()}",
    )

    create_data_directories(settings)
    create_data_directories(settings)
    assert settings.uploads_dir.is_dir()
    assert settings.backups_dir.is_dir()
    assert settings.logs_dir.is_dir()

    database = create_database_engine(settings.database_url)
    Base.metadata.create_all(database)
    Base.metadata.create_all(database)
    verify_database(database)
    database.dispose()


def test_lifespan_rejects_v010_database_missing_v020_tables(tmp_path: Path) -> None:
    from alembic import command
    from alembic.config import Config

    from quizforge.main import create_app

    migrations = Path(__file__).resolve().parents[2] / "quizforge" / "persistence" / "migrations"
    db_path = tmp_path / "pending-migration.db"
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{db_path.as_posix()}",
        llm_api_key="",
        log_level="INFO",
        cors_origins="http://localhost:5173",
    )
    create_data_directories(settings)
    engine = create_database_engine(settings.database_url)
    config = Config()
    config.set_main_option("script_location", str(migrations).replace("%", "%%"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "001")
    engine.dispose()

    app = create_app(settings, create_database_engine(settings.database_url))
    with pytest.raises(RuntimeError, match=r"python -m quizforge\.init_db"):
        with TestClient(app):
            pass
