"""Создание таблиц CarRental и журнала аудита."""

from migrations.sql_files import run_sql

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql("0001_initial_schema.sql")


def downgrade() -> None:
    run_sql("0001_remove_schema.sql")
