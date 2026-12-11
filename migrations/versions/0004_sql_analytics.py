"""Создание SQL-отчётов и материализованных сводок за день."""

from migrations.sql_files import run_sql

revision = "0004_sql_analytics"
down_revision = "0003_database_logic"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql("0004_analytics.sql")


def downgrade() -> None:
    run_sql("0004_remove_analytics.sql")
