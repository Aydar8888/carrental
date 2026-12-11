"""Хранение учётных записей и управление доступом API."""

from migrations.sql_files import run_sql

revision = "0006_api_access"
down_revision = "0005_reporting_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql("0006_api_access.sql")


def downgrade() -> None:
    run_sql("0006_remove_api_access.sql")
