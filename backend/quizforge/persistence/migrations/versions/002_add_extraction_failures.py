"""Store extraction failures and import available legacy report entries."""

import json
from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "002"
down_revision = "001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    failures = op.create_table(
        "extraction_failures",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "document_id", sa.Integer(), sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("excerpt", sa.Text(), nullable=False),
        sa.Column("source_excerpt", sa.Text()),
        sa.Column("recognized", sa.JSON(none_as_null=True)),
        sa.Column(
            "recovered_question_id", sa.Integer(), sa.ForeignKey("questions.id", ondelete="CASCADE"),
            unique=True,
        ),
        sqlite_autoincrement=True,
    )
    op.create_index("ix_extraction_failures_document_id_id", failures.name, ["document_id", "id"])
    connection = op.get_bind()
    documents = connection.exec_driver_sql(
        "SELECT id, extraction_report FROM documents WHERE extraction_report IS NOT NULL ORDER BY id"
    )
    for document_id, raw_report in documents:
        entries = _legacy_entries(document_id, raw_report)
        if entries:
            connection.execute(failures.insert(), entries)


def _legacy_entries(document_id: int, raw_report: object) -> list[dict[str, Any]]:
    if not isinstance(raw_report, str):
        return []
    try:
        report = json.loads(raw_report)
    except ValueError:
        return []
    if not isinstance(report, list):
        return []
    return [
        {"document_id": document_id, "reason": entry["reason"], "excerpt": entry["excerpt"]}
        for entry in report
        if isinstance(entry, dict)
        and isinstance(entry.get("reason"), str)
        and entry["reason"].strip()
        and isinstance(entry.get("excerpt"), str)
    ]


def downgrade() -> None:
    raise RuntimeError("补录与首次导入的计数口径不同，请还原升级前的备份")
