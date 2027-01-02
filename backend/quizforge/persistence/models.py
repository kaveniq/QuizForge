from datetime import UTC, datetime

from pydantic import JsonValue
from sqlalchemy import (
    CHAR,
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Mapped, mapped_column

from quizforge.domain.enums import (
    DocumentStatus,
    JudgeMode,
    JudgeStatus,
    MasteryLevel,
    QuestionType,
    ReviewStatus,
    TutorMessageRole,
)
from quizforge.persistence.database import Base, verify_database


def utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Bank(Base):
    __tablename__ = "banks"
    __table_args__ = ({"sqlite_autoincrement": True},)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(50, collation="NOCASE"), unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, server_default=func.current_timestamp(), onupdate=utc_now
    )


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        Index("ix_documents_bank_id_created_at", "bank_id", "created_at"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bank_id: Mapped[int] = mapped_column(ForeignKey("banks.id", ondelete="CASCADE"))
    filename: Mapped[str] = mapped_column(String(255))
    file_hash: Mapped[str] = mapped_column(CHAR(64), unique=True)
    file_path: Mapped[str] = mapped_column(String(512))
    status: Mapped[DocumentStatus] = mapped_column(
        Enum(
            DocumentStatus,
            values_callable=lambda members: [member.value for member in members],
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            length=16,
        ),
        default=DocumentStatus.PENDING,
        server_default=DocumentStatus.PENDING.value,
    )
    question_count: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    failed_count: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    duplicate_skipped_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    canonical_text: Mapped[str | None] = mapped_column(Text)
    cleaned_at: Mapped[datetime | None] = mapped_column(DateTime)
    cleaning_summary: Mapped[dict[str, int] | None] = mapped_column(JSON(none_as_null=True))
    extraction_report: Mapped[list[dict[str, str]] | None] = mapped_column(JSON(none_as_null=True))
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)

    @property
    def skipped_duplicate_count(self) -> int:
        return self.duplicate_skipped_count

    @property
    def has_canonical_text(self) -> bool:
        return bool(self.canonical_text and self.canonical_text.strip())


class ImportJob(Base):
    __tablename__ = "import_jobs"
    __table_args__ = (Index("ix_import_jobs_document_created", "document_id", "created_at"),)

    job_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(16), server_default="queued")
    stage: Mapped[str] = mapped_column(String(16), server_default="queued")
    total_chunks: Mapped[int] = mapped_column(server_default=text("0"))
    completed_chunks: Mapped[int] = mapped_column(server_default=text("0"))
    rule_extracted_count: Mapped[int] = mapped_column(server_default=text("0"))
    llm_extracted_count: Mapped[int] = mapped_column(server_default=text("0"))
    created_questions_count: Mapped[int] = mapped_column(server_default=text("0"))
    failed_items_count: Mapped[int] = mapped_column(server_default=text("0"))
    skipped_duplicate_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class Question(Base):
    __tablename__ = "questions"
    __table_args__ = (
        UniqueConstraint("document_id", "order_index"),
        Index("ix_questions_type", "type"),
        Index("ix_questions_document_hash", "document_id", "content_hash", unique=True),
        CheckConstraint(
            f"answer <> '' OR review_status = '{ReviewStatus.UNVERIFIED.value}'",
            name="ck_questions_missing_answer_unverified",
        ),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    extraction_source: Mapped[str | None] = mapped_column(String(8))
    content_hash: Mapped[str | None] = mapped_column(String(64))
    import_job_id: Mapped[str | None] = mapped_column(ForeignKey("import_jobs.job_id", ondelete="SET NULL"))
    order_index: Mapped[int]
    question_no: Mapped[str] = mapped_column(String(32), default="", server_default="")
    type: Mapped[QuestionType] = mapped_column(
        Enum(
            QuestionType,
            values_callable=lambda members: [member.value for member in members],
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            length=16,
        )
    )
    stem: Mapped[str] = mapped_column(Text)
    options: Mapped[list[dict[str, str]]] = mapped_column(
        JSON, default=list, server_default=text("'[]'")
    )
    answer: Mapped[str] = mapped_column(String(64), default="", server_default="")
    key_points: Mapped[list[str] | None] = mapped_column(JSON(none_as_null=True))
    analysis: Mapped[str] = mapped_column(Text, default="", server_default="")
    review_status: Mapped[ReviewStatus] = mapped_column(
        Enum(
            ReviewStatus,
            values_callable=lambda members: [member.value for member in members],
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            length=16,
        ),
        default=ReviewStatus.UNVERIFIED,
        server_default=ReviewStatus.UNVERIFIED.value,
    )
    source_excerpt: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class ExtractionFailureRecord(Base):
    __tablename__ = "extraction_failures"
    __table_args__ = (
        Index("ix_extraction_failures_document_id_id", "document_id", "id"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    reason: Mapped[str] = mapped_column(Text)
    excerpt: Mapped[str] = mapped_column(Text)
    source_excerpt: Mapped[str | None] = mapped_column(Text)
    recognized: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON(none_as_null=True))
    recovered_question_id: Mapped[int | None] = mapped_column(
        ForeignKey("questions.id", ondelete="CASCADE"), unique=True,
    )
    retry_question_ids: Mapped[list[int] | None] = mapped_column(JSON(none_as_null=True))


class AnswerRecord(Base):
    __tablename__ = "answer_records"
    __table_args__ = (
        Index("ix_answer_records_question_id_answered_at", "question_id", "answered_at"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"))
    user_answer: Mapped[str] = mapped_column(String(64), default="", server_default="")
    is_correct: Mapped[bool | None] = mapped_column(Boolean)
    answered_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    judge_mode: Mapped[JudgeMode | None] = mapped_column(String(16))
    judge_status: Mapped[JudgeStatus | None] = mapped_column(String(17))
    judge_feedback: Mapped[str | None] = mapped_column(Text)
    judge_detail_json: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON(none_as_null=True))


class IssueFlag(Base):
    __tablename__ = "issue_flags"
    __table_args__ = (
        Index("ix_issue_flags_question_id", "question_id"),
        Index("ix_issue_flags_created_at", "created_at"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"))
    note: Mapped[str] = mapped_column(String(200), default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class StudyMemory(Base):
    __tablename__ = "study_memories"
    __table_args__ = (
        UniqueConstraint("user_id", "bank_id", "knowledge_point", name="uq_study_memories_user_bank_kp"),
        Index("ix_study_memories_user_bank_score", "user_id", "bank_id", "mastery_score"),
        Index("ix_study_memories_user_next_review", "user_id", "next_review_at"),
        CheckConstraint(
            "mastery_score >= 0.0 AND mastery_score <= 1.0",
            name="ck_study_memories_mastery_score_range",
        ),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64), default="default", server_default="default")
    bank_id: Mapped[int] = mapped_column(ForeignKey("banks.id", ondelete="CASCADE"))
    knowledge_point: Mapped[str] = mapped_column(String(120))
    mastery_score: Mapped[float] = mapped_column(Float, default=0.5, server_default=text("0.5"))
    mastery_level: Mapped[MasteryLevel] = mapped_column(
        Enum(
            MasteryLevel,
            values_callable=lambda members: [member.value for member in members],
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            length=16,
        ),
        default=MasteryLevel.DEVELOPING,
        server_default=MasteryLevel.DEVELOPING.value,
    )
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    wrong_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    consecutive_correct: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    weakness_summary: Mapped[str] = mapped_column(Text, default="", server_default="")
    next_review_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_practiced_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, server_default=func.current_timestamp(), onupdate=utc_now
    )


class TutorSession(Base):
    __tablename__ = "tutor_sessions"
    __table_args__ = (
        Index("ix_tutor_sessions_user_updated", "user_id", "updated_at"),
        Index("ix_tutor_sessions_bank_id", "bank_id"),
    )

    session_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64), default="default", server_default="default")
    bank_id: Mapped[int | None] = mapped_column(ForeignKey("banks.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(120), default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, server_default=func.current_timestamp(), onupdate=utc_now
    )


class TutorMessage(Base):
    __tablename__ = "tutor_messages"
    __table_args__ = (
        Index("ix_tutor_messages_session_id_id", "session_id", "id"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("tutor_sessions.session_id", ondelete="CASCADE"))
    role: Mapped[TutorMessageRole] = mapped_column(
        Enum(
            TutorMessageRole,
            values_callable=lambda members: [member.value for member in members],
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            length=16,
        )
    )
    content: Mapped[str] = mapped_column(Text, default="", server_default="")
    tool_calls_json: Mapped[list[dict[str, JsonValue]] | None] = mapped_column(JSON(none_as_null=True))
    tool_call_id: Mapped[str | None] = mapped_column(String(64))
    tool_name: Mapped[str | None] = mapped_column(String(64))
    generated_questions_json: Mapped[list[dict[str, JsonValue]] | None] = mapped_column(
        JSON(none_as_null=True)
    )
    tool_trace_json: Mapped[list[dict[str, JsonValue]] | None] = mapped_column(JSON(none_as_null=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, server_default=func.current_timestamp()
    )


def verify_application_schema(database_engine: Engine) -> None:
    verify_database(database_engine, required_columns={
        table.name: table.columns.keys() for table in Base.metadata.sorted_tables
    })
