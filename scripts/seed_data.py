"""Загрузка набора данных в пустую базу CarRental одной транзакцией."""

import argparse
import os
import sys
from collections import Counter
from collections.abc import Sequence
from datetime import date, datetime
from itertools import islice
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.rows import TupleRow
from sqlalchemy import make_url
from sqlalchemy.exc import ArgumentError

if __package__:
    from .seed_dataset import COLUMNS, HISTORY_COLUMNS, PROFILES, Dataset, SeedRow
else:
    from seed_dataset import COLUMNS, HISTORY_COLUMNS, PROFILES, Dataset, SeedRow


DEFAULT_DATE = date(2026, 12, 8)
VALIDATION_SQL = Path(__file__).with_name("validate_seed.sql")


class SeedError(Exception):
    """Некорректные данные или база, в которую нельзя выполнить начальную загрузку."""


def table_name(table: str) -> sql.Identifier:
    return sql.Identifier("public", table)


def load_batch(
    conn: psycopg.Connection[TupleRow],
    table: str,
    rows: Sequence[SeedRow],
    counts: Counter[str],
    *,
    target: sql.Identifier | None = None,
) -> None:
    columns = COLUMNS[table]
    first = counts[table] + 1
    statement = sql.SQL("COPY {} ({}) FROM STDIN").format(
        target if target is not None else table_name(table),
        sql.SQL(", ").join(map(sql.Identifier, columns)),
    )
    try:
        with conn.cursor() as cursor, cursor.copy(statement) as source:
            for number, row in enumerate(rows, first):
                if len(row) != len(columns):
                    raise SeedError(f"{table}, row {number}: expected {len(columns)} columns.")
                source.write_row(row)
    except psycopg.Error as error:
        detail = error.diag.constraint_name or error.diag.message_primary or error.sqlstate
        raise SeedError(
            f"{table}, batch rows {first}–{first + len(rows) - 1}: {detail}."
        ) from error
    counts[table] += len(rows)


def lock_and_find_existing_data(conn: psycopg.Connection[TupleRow]) -> list[str]:
    if conn.execute("SELECT to_regnamespace('rental_ops')").fetchone()[0] is None:
        raise SeedError("Apply the CarRental migrations before seeding.")
    tables = (*COLUMNS, "audit_log")
    table_list = sql.SQL(", ").join(map(table_name, tables))
    conn.execute(sql.SQL("LOCK TABLE {} IN SHARE ROW EXCLUSIVE MODE").format(table_list))
    return [
        table
        for table in tables
        if conn.execute(
            sql.SQL("SELECT EXISTS (SELECT FROM {})").format(table_name(table))
        ).fetchone()[0]
    ]


def ensure_empty(conn: psycopg.Connection[TupleRow]) -> None:
    occupied = lock_and_find_existing_data(conn)
    if occupied:
        raise SeedError(
            f"Initial load requires empty CarRental tables. Data exists in: {', '.join(occupied)}."
        )


def validate(conn: psycopg.Connection[TupleRow], as_of: datetime) -> None:
    results = conn.execute(VALIDATION_SQL.read_text(encoding="utf-8"), (as_of,))
    issues = [result[0] for result in results]
    if issues:
        raise SeedError("Consistency checks failed: " + ", ".join(issues))


def load_dataset(
    conn: psycopg.Connection[TupleRow], dataset: Dataset, batch_size: int
) -> Counter[str]:
    counts: Counter[str] = Counter()
    with conn.transaction():
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        conn.execute("SET LOCAL lock_timeout = '10s'")
        conn.execute("SELECT set_config('carrental.actor_id', '', true)")
        ensure_empty(conn)
        conn.execute(
            "CREATE TEMP TABLE seed_maintenance (LIKE public.maintenance INCLUDING CONSTRAINTS) ON COMMIT DROP"
        )

        for table, rows in dataset.dimensions():
            while True:
                chunk = list(islice(rows, batch_size))
                if not chunk:
                    break
                load_batch(conn, table, chunk, counts)

        for batch in dataset.history(batch_size):
            for table, rows in batch.items():
                if rows:
                    target = (
                        sql.Identifier("pg_temp", "seed_maintenance")
                        if table == "maintenance"
                        else None
                    )
                    load_batch(conn, table, rows, counts, target=target)

        columns = sql.SQL(", ").join(map(sql.Identifier, COLUMNS["maintenance"]))
        try:
            conn.execute(
                sql.SQL(
                    "INSERT INTO public.maintenance ({0}) SELECT {0} FROM pg_temp.seed_maintenance ORDER BY id"
                ).format(columns)
            )
        except psycopg.Error as error:
            detail = error.diag.constraint_name or error.diag.message_primary or error.sqlstate
            raise SeedError(f"maintenance, staged rows: {detail}.") from error

        conn.execute(
            """
            UPDATE public.cars AS c SET mileage_km = seeded.mileage
            FROM unnest(%s::bigint[], %s::integer[]) AS seeded(id, mileage)
            WHERE c.id = seeded.id AND c.mileage_km IS DISTINCT FROM seeded.mileage
            """,
            ([car.id for car in dataset.cars], [car.mileage for car in dataset.cars]),
        )
        validate(conn, dataset.anchor)
        for table, columns in COLUMNS.items():
            if columns[0] == "id":
                conn.execute(
                    sql.SQL("ALTER TABLE {} ALTER COLUMN id RESTART WITH {}").format(
                        table_name(table),
                        sql.Literal(counts[table] + 1),
                    ),
                )
        all_tables = sql.SQL(", ").join(map(table_name, (*COLUMNS, "audit_log")))
        conn.execute(sql.SQL("ANALYZE {}").format(all_tables))
        (counts["audit_log"],) = conn.execute("SELECT count(*) FROM public.audit_log").fetchone()
    return counts


def positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("use a positive integer")
    return value


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=tuple(PROFILES), default="demo")
    parser.add_argument("--bookings", type=positive_int, help="override the profile booking count")
    parser.add_argument(
        "--batch-size", type=positive_int, default=2000, help="maximum bookings generated per batch"
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--as-of", type=date.fromisoformat, default=DEFAULT_DATE, metavar="YYYY-MM-DD"
    )
    args = parser.parse_args()

    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        parser.error("set DATABASE_URL to your migrated PostgreSQL test database")
    try:
        url = make_url(database_url)
        if url.drivername not in {"postgresql", "postgresql+psycopg"}:
            parser.error("DATABASE_URL must use postgresql or postgresql+psycopg")
        profile = PROFILES[args.profile]
        dataset = Dataset(profile, args.bookings or profile.bookings, args.seed, args.as_of)
        with psycopg.connect(
            url.set(drivername="postgresql").render_as_string(hide_password=False)
        ) as conn:
            counts = load_dataset(conn, dataset, args.batch_size)
    except (SeedError, psycopg.Error, ArgumentError, OverflowError, ValueError) as error:
        if isinstance(error, psycopg.Error):
            message = error.diag.message_primary or "PostgreSQL connection failed."
        elif isinstance(error, ArgumentError):
            message = "Invalid DATABASE_URL."
        else:
            message = str(error)
        print(f"Seed failed: {message}", file=sys.stderr)
        return 1

    operational = sum(counts[table] for table in HISTORY_COLUMNS)
    print(f"Loaded profile={args.profile} seed={args.seed} as_of={args.as_of}")
    for table in (*COLUMNS, "audit_log"):
        print(f"  {table:<17} {counts[table]:>8,}")
    print(f"Operational rows: {operational:,}")
    print(f"Domain rows: {sum(counts[t] for t in COLUMNS):,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
