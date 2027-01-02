"""Extend question types and store grading state without losing SQLite child rows."""

import sqlalchemy as sa
from alembic import op

revision = "003"
down_revision = "002"
branch_labels = None
depends_on = None

_CHILDREN = ("answer_records", "issue_flags", "extraction_failures")


def upgrade() -> None:
    connection = op.get_bind()
    sequences: dict[str, int] = {
        name: sequence for name, sequence in connection.exec_driver_sql("SELECT name, seq FROM sqlite_sequence")
    }
    saved_ddl: list[str] = []
    # A SQLite batch rebuild drops questions. Detach and restore child tables in
    # the same transaction so ON DELETE CASCADE cannot erase their rows.
    for table in _CHILDREN:
        saved_ddl.extend(connection.exec_driver_sql(
            "SELECT sql FROM sqlite_master WHERE tbl_name = ? AND sql IS NOT NULL "
            "ORDER BY type = 'table' DESC, name",
            (table,),
        ).scalars())
        connection.exec_driver_sql(f"CREATE TEMP TABLE saved_{table} AS SELECT * FROM {table}")
        op.drop_table(table)

    with op.batch_alter_table(
        "questions", recreate="always", table_kwargs={"sqlite_autoincrement": True},
    ) as batch:
        batch.drop_constraint("questiontype", type_="check")
        batch.create_check_constraint(
            "questiontype",
            "type IN ('single', 'multiple', 'judge', 'fill_blank', 'term_definition', 'short_answer')",
        )
        batch.add_column(sa.Column("key_points", sa.JSON(none_as_null=True)))

    for statement in saved_ddl:
        connection.exec_driver_sql(statement)
    for table in _CHILDREN:
        connection.exec_driver_sql(f"INSERT INTO {table} SELECT * FROM temp.saved_{table}")
        connection.exec_driver_sql(f"DROP TABLE temp.saved_{table}")

    with op.batch_alter_table(
        "answer_records", recreate="always", table_kwargs={"sqlite_autoincrement": True},
    ) as batch:
        batch.alter_column("is_correct", existing_type=sa.Boolean(), nullable=True)
        batch.add_column(sa.Column("judge_mode", sa.String(16)))
        batch.add_column(sa.Column("judge_status", sa.String(17)))
        batch.add_column(sa.Column("judge_feedback", sa.Text()))
        batch.add_column(sa.Column("judge_detail_json", sa.JSON(none_as_null=True)))
    op.add_column("extraction_failures", sa.Column("retry_question_ids", sa.JSON(none_as_null=True)))

    for table in ("questions", *_CHILDREN):
        if table in sequences:
            connection.exec_driver_sql("DELETE FROM sqlite_sequence WHERE name = ?", (table,))
            connection.exec_driver_sql(
                "INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", (table, sequences[table]),
            )
    if connection.exec_driver_sql("PRAGMA foreign_key_check").first() is not None:
        raise RuntimeError("v0.3.0 升级后外键校验失败")


def downgrade() -> None:
    raise RuntimeError("请还原升级前的备份")
