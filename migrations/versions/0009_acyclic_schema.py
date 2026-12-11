"""Разрыв циклов внешних ключей с сохранением существующих данных."""

from migrations.sql_files import run_sql

revision = "0009_acyclic_schema"
down_revision = "0008_readable_rental_rules"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql("0009_acyclic_schema.sql")


def downgrade() -> None:
    run_sql("0009_restore_foreign_keys.sql")
