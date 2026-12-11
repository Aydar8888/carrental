"""Добавление индексов для отчётов CarRental."""

from migrations.sql_files import run_sql

revision = "0005_reporting_indexes"
down_revision = "0004_sql_analytics"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql("0005_reporting_indexes.sql")


def downgrade() -> None:
    run_sql("0005_remove_reporting_indexes.sql")
