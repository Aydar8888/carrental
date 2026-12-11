"""Запуск SQL-отчёта по номеру или обновление дневных сводок."""

import argparse
import csv
import os
import sys
from collections.abc import Mapping
from datetime import UTC, date, datetime
from functools import cache
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, make_url, text
from sqlalchemy.engine import Connection, CursorResult
from sqlalchemy.exc import ArgumentError, SQLAlchemyError
from sqlalchemy.sql.elements import TextClause

ANALYTICS = Path(__file__).resolve().parents[1] / "analytics"
PERIOD_REPORTS = {3, 4, 5, 6, 7, 8, 9, 10, 12, 13, 15}


@cache
def report_query(number: int) -> TextClause:
    (path,) = (ANALYTICS / "queries").glob(f"{number:02d}_*.sql")
    return text(path.read_text(encoding="utf-8"))


def run_report(
    connection: Connection, number: int, parameters: Mapping[str, object]
) -> CursorResult[Any]:
    return connection.execute(report_query(number), parameters)


def refresh_reports(connection: Connection) -> None:
    source = (ANALYTICS / "refresh.sql").read_text(encoding="utf-8")
    connection.exec_driver_sql(source, execution_options={"no_parameters": True})


def timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        raise argparse.ArgumentTypeError("include a UTC offset or Z")
    return parsed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--query", type=int, choices=range(1, 16))
    mode.add_argument("--refresh", action="store_true")
    parser.add_argument("--from", dest="date_from", type=date.fromisoformat, metavar="YYYY-MM-DD")
    parser.add_argument("--to", dest="date_to", type=date.fromisoformat, metavar="YYYY-MM-DD")
    parser.add_argument("--starts-at", type=timestamp)
    parser.add_argument("--ends-at", type=timestamp)
    parser.add_argument(
        "--as-of", type=timestamp, help="reference timestamp for availability and utilization"
    )
    parser.add_argument(
        "--as-of-date", type=date.fromisoformat, help="reference date for service due dates"
    )
    parser.add_argument("--branch-id", type=int)
    parser.add_argument("--category-id", type=int)
    parser.add_argument("--customer-id", type=int)
    parser.add_argument("--limit", dest="row_limit", type=int, default=20)
    parser.add_argument("--offset", dest="row_offset", type=int, default=0)
    args = parser.parse_args()

    number = args.query
    now = datetime.now(UTC)
    as_of = args.as_of or now
    if args.row_limit < 1 or args.row_offset < 0:
        parser.error("--limit must be positive and --offset must be nonnegative")
    for field in ("customer_id", "branch_id", "category_id"):
        if getattr(args, field) is not None and getattr(args, field) < 1:
            parser.error(f"--{field.replace('_', '-')} must be positive")
    if number in PERIOD_REPORTS:
        if args.date_from is None or args.date_to is None or args.date_from >= args.date_to:
            parser.error("supply --from and --to with --from earlier than --to")
        if number == 10 and (args.date_from.day != 1 or args.date_to.day != 1):
            parser.error("query 10 takes first-of-month boundaries")
    if number == 1 and (
        args.starts_at is None or args.ends_at is None or not as_of <= args.starts_at < args.ends_at
    ):
        parser.error("query 1 needs --as-of <= --starts-at < --ends-at")
    if number == 2 and args.customer_id is None:
        parser.error("query 2 needs --customer-id")

    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        parser.error("set DATABASE_URL to your migrated CarRental database")
    try:
        url = make_url(database_url)
    except ArgumentError:
        parser.error("invalid DATABASE_URL")
    if url.drivername not in {"postgresql", "postgresql+psycopg"}:
        parser.error("DATABASE_URL must use postgresql or postgresql+psycopg")

    engine = create_engine(url.set(drivername="postgresql+psycopg"))
    try:
        if args.refresh:
            with engine.begin() as connection:
                refresh_reports(connection)
            print("Refreshed both analytics materialized views.")
        else:
            parameters = vars(args) | {"as_of": as_of, "as_of_date": args.as_of_date or now.date()}
            with engine.connect() as connection:
                rows = run_report(connection, number, parameters)
                writer = csv.writer(sys.stdout)
                writer.writerow(rows.keys())
                writer.writerows(rows)
    except SQLAlchemyError as error:
        driver_error = getattr(error, "orig", None)
        detail = getattr(getattr(driver_error, "diag", None), "message_primary", None)
        print(f"Analytics failed: {detail or type(error).__name__}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
