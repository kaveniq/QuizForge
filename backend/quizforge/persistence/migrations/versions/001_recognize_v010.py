"""Recognize a QuizForge v0.1.0 database or initialize an empty one."""

from alembic import op

revision = "001"
down_revision = None
branch_labels = None
depends_on = None

# Frozen v0.1.0 SQLite definitions, independent of the current ORM metadata.
_BASELINE = (
    """CREATE TABLE banks (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    name VARCHAR(50) COLLATE "NOCASE" NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    UNIQUE (name)
)""",
    """CREATE TABLE documents (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    bank_id INTEGER NOT NULL,
    filename VARCHAR(255) NOT NULL,
    file_hash CHAR(64) NOT NULL,
    file_path VARCHAR(512) NOT NULL,
    status VARCHAR(16) DEFAULT 'pending' NOT NULL,
    question_count INTEGER DEFAULT 0 NOT NULL,
    failed_count INTEGER DEFAULT 0 NOT NULL,
    extraction_report JSON,
    error_message TEXT,
    created_at DATETIME NOT NULL,
    FOREIGN KEY(bank_id) REFERENCES banks (id) ON DELETE CASCADE,
    UNIQUE (file_hash),
    CONSTRAINT documentstatus CHECK (status IN ('pending', 'success', 'partial', 'failed'))
)""",
    "CREATE INDEX ix_documents_bank_id_created_at ON documents (bank_id, created_at)",
    """CREATE TABLE questions (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL,
    order_index INTEGER NOT NULL,
    question_no VARCHAR(32) DEFAULT '' NOT NULL,
    type VARCHAR(16) NOT NULL,
    stem TEXT NOT NULL,
    options JSON DEFAULT '[]' NOT NULL,
    answer VARCHAR(64) DEFAULT '' NOT NULL,
    analysis TEXT DEFAULT '' NOT NULL,
    review_status VARCHAR(16) DEFAULT 'unverified' NOT NULL,
    source_excerpt TEXT DEFAULT '' NOT NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    UNIQUE (document_id, order_index),
    CONSTRAINT ck_questions_missing_answer_unverified CHECK (answer <> '' OR review_status = 'unverified'),
    FOREIGN KEY(document_id) REFERENCES documents (id) ON DELETE CASCADE,
    CONSTRAINT questiontype CHECK (type IN ('single', 'multiple', 'judge')),
    CONSTRAINT reviewstatus CHECK (review_status IN ('unverified', 'corrected'))
)""",
    "CREATE INDEX ix_questions_type ON questions (type)",
    """CREATE TABLE answer_records (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    question_id INTEGER NOT NULL,
    user_answer VARCHAR(64) DEFAULT '' NOT NULL,
    is_correct BOOLEAN NOT NULL,
    answered_at DATETIME NOT NULL,
    FOREIGN KEY(question_id) REFERENCES questions (id) ON DELETE CASCADE
)""",
    "CREATE INDEX ix_answer_records_question_id_answered_at ON answer_records (question_id, answered_at)",
    """CREATE TABLE issue_flags (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    question_id INTEGER NOT NULL,
    note VARCHAR(200) DEFAULT '' NOT NULL,
    created_at DATETIME NOT NULL,
    FOREIGN KEY(question_id) REFERENCES questions (id) ON DELETE CASCADE
)""",
    "CREATE INDEX ix_issue_flags_created_at ON issue_flags (created_at)",
    "CREATE INDEX ix_issue_flags_question_id ON issue_flags (question_id)",
)


def _normalize_ddl(statement: str) -> str:
    return " ".join(statement.split())


def upgrade() -> None:
    connection = op.get_bind()
    existing = set(connection.exec_driver_sql(
        "SELECT sql FROM sqlite_master "
        "WHERE name NOT GLOB 'sqlite_*' AND name <> 'alembic_version' AND sql IS NOT NULL"
    ).scalars())
    if not existing:
        for statement in _BASELINE:
            connection.exec_driver_sql(statement)
        return
    if {_normalize_ddl(sql) for sql in existing} != {_normalize_ddl(sql) for sql in _BASELINE}:
        raise RuntimeError("数据库结构与 QuizForge v0.1.0 基线不符，升级已中止")
    if connection.exec_driver_sql("PRAGMA foreign_key_check").first() is not None:
        raise RuntimeError("旧数据库存在外键错误，升级已中止")


def downgrade() -> None:
    raise RuntimeError("请还原升级前的备份")
