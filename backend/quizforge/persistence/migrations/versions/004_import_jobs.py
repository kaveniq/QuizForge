"""Add asynchronous imports without rebuilding or updating existing rows."""

import sqlalchemy as sa
from alembic import op

revision = "004"
down_revision = "003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    counters = ("total_chunks", "completed_chunks", "rule_extracted_count", "llm_extracted_count",
                "created_questions_count", "failed_items_count")
    op.create_table(
        "import_jobs",
        sa.Column("job_id", sa.String(36), primary_key=True),
        sa.Column("document_id", sa.Integer(), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("stage", sa.String(16), nullable=False, server_default="queued"),
        *(sa.Column(name, sa.Integer(), nullable=False, server_default="0") for name in counters),
        sa.Column("error_message", sa.Text()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_import_jobs_document_created", "import_jobs", ["document_id", "created_at"])
    op.add_column("questions", sa.Column("extraction_source", sa.String(8)))
    op.add_column("questions", sa.Column("content_hash", sa.String(64)))
    # SQLite supports an inline nullable reference in ADD COLUMN.
    op.execute(
        "ALTER TABLE questions ADD COLUMN import_job_id VARCHAR(36) "
        "REFERENCES import_jobs(job_id) ON DELETE SET NULL"
    )
    op.create_index("ix_questions_document_hash", "questions", ["document_id", "content_hash"], unique=True)


def downgrade() -> None:
    raise RuntimeError("请还原升级前的备份")
