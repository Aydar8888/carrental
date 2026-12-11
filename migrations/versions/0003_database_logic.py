"""Добавление операций, проверок целостности и аудита."""

from migrations.sql_files import run_sql

revision = "0003_database_logic"
down_revision = "0002_booking_discount_percent"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql("0003_integrity.sql")
    run_sql("0003_operations.sql")


def downgrade() -> None:
    run_sql("0003_remove_logic.sql")
