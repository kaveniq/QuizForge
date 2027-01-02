"""Add canonical clean text storage and duplicate skip counters without rebuilding tables."""

import sqlalchemy as sa
from alembic import op

revision = "005"
down_revision = "004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("canonical_text", sa.Text(), nullable=True))
    op.add_column("documents", sa.Column("cleaned_at", sa.DateTime(), nullable=True))
    op.add_column("documents", sa.Column("cleaning_summary", sa.JSON(), nullable=True))
    op.add_column(
        "documents",
        sa.Column("duplicate_skipped_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "import_jobs",
        sa.Column("skipped_duplicate_count", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    raise RuntimeError("请还原升级前的备份")
