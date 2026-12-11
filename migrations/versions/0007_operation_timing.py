"""Фиксация времени под блокировкой и проверка пересечений фактических аренд."""

from migrations.sql_files import run_sql

revision = "0007_operation_timing"
down_revision = "0006_api_access"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql("0007_operation_timing.sql")


def downgrade() -> None:
    # Заменяем функции на месте, чтобы сохранить права EXECUTE.
    run_sql("0003_operations.sql", replace_functions=True)
    run_sql("0007_restore_operation_timing.sql")
