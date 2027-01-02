"""Add study_memories, tutor_sessions, and tutor_messages tables without touching existing tables."""

import sqlalchemy as sa
from alembic import op

revision = "006"
down_revision = "005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "study_memories",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.String(length=64), nullable=False, server_default="default"),
        sa.Column("bank_id", sa.Integer(), sa.ForeignKey("banks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("knowledge_point", sa.String(length=120), nullable=False),
        sa.Column("mastery_score", sa.Float(), nullable=False, server_default=sa.text("0.5")),
        sa.Column(
            "mastery_level",
            sa.String(length=16),
            sa.CheckConstraint(
                "mastery_level IN ('weak', 'developing', 'proficient', 'mastered')",
                name="ck_study_memories_mastery_level",
            ),
            nullable=False,
            server_default="developing",
        ),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("wrong_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("consecutive_correct", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("weakness_summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("next_review_at", sa.DateTime(), nullable=True),
        sa.Column("last_practiced_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.UniqueConstraint("user_id", "bank_id", "knowledge_point", name="uq_study_memories_user_bank_kp"),
        sa.CheckConstraint(
            "mastery_score >= 0.0 AND mastery_score <= 1.0",
            name="ck_study_memories_mastery_score_range",
        ),
        sqlite_autoincrement=True,
    )
    op.create_index(
        "ix_study_memories_user_bank_score",
        "study_memories",
        ["user_id", "bank_id", "mastery_score"],
    )
    op.create_index(
        "ix_study_memories_user_next_review",
        "study_memories",
        ["user_id", "next_review_at"],
    )

    op.create_table(
        "tutor_sessions",
        sa.Column("session_id", sa.String(length=36), primary_key=True),
        sa.Column("user_id", sa.String(length=64), nullable=False, server_default="default"),
        sa.Column("bank_id", sa.Integer(), sa.ForeignKey("banks.id", ondelete="SET NULL"), nullable=True),
        sa.Column("title", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
    )
    op.create_index("ix_tutor_sessions_user_updated", "tutor_sessions", ["user_id", "updated_at"])
    op.create_index("ix_tutor_sessions_bank_id", "tutor_sessions", ["bank_id"])

    op.create_table(
        "tutor_messages",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "session_id",
            sa.String(length=36),
            sa.ForeignKey("tutor_sessions.session_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "role",
            sa.String(length=16),
            sa.CheckConstraint(
                "role IN ('system', 'user', 'assistant', 'tool')",
                name="ck_tutor_messages_role",
            ),
            nullable=False,
        ),
        sa.Column("content", sa.Text(), nullable=False, server_default=""),
        sa.Column("tool_calls_json", sa.JSON(), nullable=True),
        sa.Column("tool_call_id", sa.String(length=64), nullable=True),
        sa.Column("tool_name", sa.String(length=64), nullable=True),
        sa.Column("generated_questions_json", sa.JSON(), nullable=True),
        sa.Column("tool_trace_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sqlite_autoincrement=True,
    )
    op.create_index("ix_tutor_messages_session_id_id", "tutor_messages", ["session_id", "id"])


def downgrade() -> None:
    raise RuntimeError("请还原升级前的备份")
