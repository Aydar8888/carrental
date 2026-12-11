"""Хранение скидок в процентах с двумя знаками после запятой."""

from migrations.sql_files import run_sql

revision = "0002_booking_discount_percent"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql("0002_booking_discount_percent.sql")


def downgrade() -> None:
    run_sql("0002_restore_discount_bps.sql")
