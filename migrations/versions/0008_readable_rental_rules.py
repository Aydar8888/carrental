"""Упрощение проверок, аудита и расчёта по договору аренды."""

from migrations.sql_files import run_sql

revision = "0008_readable_rental_rules"
down_revision = "0007_operation_timing"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql("0008_readable_rental_rules.sql")


def downgrade() -> None:
    run_sql("0008_restore_rental_rules.sql")
