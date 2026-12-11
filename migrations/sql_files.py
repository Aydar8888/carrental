"""Выполнение SQL-файлов миграций PostgreSQL."""

from pathlib import Path

from alembic import op
from sqlalchemy import DDL

SQL_DIR = Path(__file__).with_name("sql")


def run_sql(filename: str, *, replace_functions: bool = False) -> None:
    source = (SQL_DIR / filename).read_text(encoding="utf-8")
    if replace_functions:
        source = source.replace("CREATE FUNCTION ", "CREATE OR REPLACE FUNCTION ")

    if op.get_context().as_sql:
        # SQLAlchemy форматирует знаки процента в DDL отдельно от PostgreSQL.
        sql = source.rstrip().removesuffix(";").replace("%", "%%")
        op.execute(DDL(sql))
        return

    op.get_bind().exec_driver_sql(source, execution_options={"no_parameters": True})
