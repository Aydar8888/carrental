"""Сравнение планов запросов на одних данных до и после миграции 0005."""

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Iterator, Mapping, Sequence
from datetime import date, datetime
from pathlib import Path
from statistics import median
from typing import Any
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from check_transactions import OWNER, PORT, temporary_postgres
from sqlalchemy import URL, create_engine, text
from sqlalchemy.engine import Connection, Engine, Row

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "scripts"))

from run_query import refresh_reports, report_query, run_report

PlanData = dict[str, Any]

BASELINE = "0004_sql_analytics"
OPTIMIZED = "0005_reporting_indexes"
MEASURED_QUERIES = {
    2: "ix_bookings_customer",
    6: "ix_rentals_car_actual_period",
    9: "ix_payments_rental_cash_posted",
    11: "ix_maintenance_last_scheduled",
    12: "ix_bookings_branch_created",
}
PARAMETERS = {
    "customer_id": 1,
    "date_from": date(2026, 10, 5),
    "date_to": date(2026, 10, 12),
    "as_of": datetime.fromisoformat("2026-12-08T09:00:00Z"),
    "as_of_date": date(2026, 12, 8),
    "row_limit": 20,
    "row_offset": 0,
}
EXPLAIN = "EXPLAIN (ANALYZE, BUFFERS, WAL, TIMING OFF, FORMAT JSON)\n"
WRITE_PROBES = {
    "create_32_bookings": """
        SELECT rental_ops.create_booking(
            1, c.id, c.category_id, '2027-01-10 09:00:00+00', '2027-01-11 09:00:00+00'
        )
        FROM (
            SELECT id, category_id FROM public.cars WHERE status = 'active' ORDER BY id LIMIT 32
        ) AS c
    """,
    "post_32_rental_payments": """
        SELECT rental_ops.register_payment(
            target.id, employee.id, 'rental_payment', 100,
            md5('carrental-stage08-payment-' || target.id)::uuid
        )
        FROM (
            SELECT id, booking_id FROM public.rentals
            WHERE returned_at IS NOT NULL AND closed_at IS NULL
            ORDER BY id DESC LIMIT 32
        ) AS target
        JOIN public.bookings AS b ON b.id = target.booking_id
        CROSS JOIN LATERAL (
            SELECT id FROM public.employees
            WHERE branch_id = b.branch_id AND is_active AND role = 'manager'
            ORDER BY id LIMIT 1
        ) AS employee
    """,
}


def walk_plan(node: PlanData) -> Iterator[PlanData]:
    yield node
    for child in node.get("Plans", ()):
        yield from walk_plan(child)


def explain(connection: Connection, statement: str, parameters: Mapping[str, object]) -> PlanData:
    (plan,) = connection.execute(text(EXPLAIN + statement), parameters).scalar_one()
    return plan


def summarize(plans: Sequence[PlanData]) -> PlanData:
    elapsed = median(plan["Execution Time"] for plan in plans)
    representative = min(plans, key=lambda plan: abs(plan["Execution Time"] - elapsed))
    roots = [plan["Plan"] for plan in plans]
    return {
        "execution_ms": [plan["Execution Time"] for plan in plans],
        "median_execution_ms": elapsed,
        "median_shared_blocks": median(
            node.get("Shared Hit Blocks", 0) + node.get("Shared Read Blocks", 0) for node in roots
        ),
        "median_wal_bytes": median(node.get("WAL Bytes", 0) for node in roots),
        "median_wal_full_page_images": median(node.get("WAL FPI", 0) for node in roots),
        "indexes_in_representative_plan": sorted(
            {
                node["Index Name"]
                for node in walk_plan(representative["Plan"])
                if "Index Name" in node
            }
        ),
        "representative_plan": representative,
    }


def measure_reads(
    engine: Engine, repetitions: int, warmups: int
) -> dict[int, tuple[PlanData, Sequence[Row[Any]]]]:
    output = {}
    with engine.connect() as connection:
        for number in MEASURED_QUERIES:
            statement = report_query(number).text
            for _ in range(warmups):
                explain(connection, statement, PARAMETERS)
            plans = [explain(connection, statement, PARAMETERS) for _ in range(repetitions)]
            rows = run_report(connection, number, PARAMETERS).all()
            output[number] = (summarize(plans), rows)
    return output


def measure_writes(engine: Engine, repetitions: int, warmups: int) -> dict[str, PlanData]:
    output = {}
    with engine.connect() as connection:
        for label, statement in WRITE_PROBES.items():
            plans = []
            for attempt in range(warmups + repetitions):
                transaction = connection.begin()
                try:
                    plan = explain(connection, statement, {})
                    if plan["Plan"]["Actual Rows"] != 32:
                        raise AssertionError(
                            f"{label}: expected 32 operations, got {plan['Plan']['Actual Rows']}"
                        )
                    if attempt >= warmups:
                        plans.append(plan)
                finally:
                    transaction.rollback()
            output[label] = summarize(plans)
    return output


def write_table_counts(engine: Engine) -> tuple[int, ...]:
    with engine.connect() as connection:
        return tuple(
            connection.exec_driver_sql("""
            SELECT (SELECT count(*) FROM public.bookings), (SELECT count(*) FROM public.payments),
                   (SELECT count(*) FROM public.audit_log)
        """).one()
        )


def benchmark(config: Config, engine: Engine, repetitions: int, warmups: int) -> PlanData:
    command.upgrade(config, BASELINE)
    loaded = subprocess.run(
        [sys.executable, str(PROJECT / "scripts" / "seed_data.py"), "--profile", "load"],
        text=True,
        capture_output=True,
        timeout=300,
        check=False,
    )
    if loaded.returncode:
        raise RuntimeError(loaded.stderr)
    print(loaded.stdout, file=sys.stderr, end="", flush=True)

    with engine.begin() as connection:
        refresh_reports(connection)
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.exec_driver_sql("VACUUM (ANALYZE)")

    with engine.connect() as connection:
        settings = {
            row.name: {"value": row.setting, "unit": row.unit}
            for row in connection.exec_driver_sql("""
                SELECT name, setting, unit FROM pg_settings
                WHERE name IN ('server_version', 'shared_buffers', 'block_size', 'jit',
                               'max_parallel_workers_per_gather', 'random_page_cost', 'work_mem')
                ORDER BY name
            """)
        }
    counts = write_table_counts(engine)
    baseline_reads = measure_reads(engine, repetitions, warmups)
    baseline_writes = measure_writes(engine, repetitions, warmups)
    if write_table_counts(engine) != counts:
        raise AssertionError("A write probe left data in the baseline.")

    command.upgrade(config, OPTIMIZED)
    indexed_reads = measure_reads(engine, repetitions, warmups)
    indexed_writes = measure_writes(engine, repetitions, warmups)
    if write_table_counts(engine) != counts:
        raise AssertionError("A write probe left data in the optimized database.")

    reports = {}
    for number, index in MEASURED_QUERIES.items():
        before, before_rows = baseline_reads[number]
        after, after_rows = indexed_reads[number]
        if before_rows != after_rows:
            raise AssertionError(
                f"Report {number:02d} returned different rows after adding indexes."
            )
        reports[f"{number:02d}"] = {
            "target_index": index,
            "rows": len(after_rows),
            "before": before,
            "after": after,
        }

    with engine.connect() as connection:
        sizes = {
            name: connection.execute(
                text("SELECT pg_relation_size(to_regclass(:name))"), {"name": f"public.{name}"}
            ).scalar_one()
            for name in MEASURED_QUERIES.values()
        }
    command.downgrade(config, BASELINE)
    with engine.connect() as connection:
        for name in sizes:
            if (
                connection.execute(
                    text("SELECT to_regclass(:name)"), {"name": f"public.{name}"}
                ).scalar_one()
                is not None
            ):
                raise AssertionError(f"Index {name} remained after downgrade.")
    if write_table_counts(engine) != counts:
        raise AssertionError("Index downgrade changed source data.")

    return {
        "baseline_revision": BASELINE,
        "optimized_revision": OPTIMIZED,
        "postgres_settings": settings,
        "seed_summary": loaded.stdout.splitlines(),
        "parameters": PARAMETERS,
        "warmups_per_phase": warmups,
        "repetitions_per_phase": repetitions,
        "reports": reports,
        "index_sizes_bytes": sizes,
        "write_probes": {
            label: {"before": baseline_writes[label], "after": indexed_writes[label]}
            for label in WRITE_PROBES
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repetitions", type=int, default=7)
    parser.add_argument("--warmups", type=int, default=2)
    args = parser.parse_args()
    if args.repetitions < 1 or args.warmups < 0:
        parser.error("use positive repetitions and nonnegative warmups")

    with temporary_postgres() as socket_directory, patch.dict(os.environ):
        for name in ("PGHOSTADDR", "PGSERVICE", "PGOPTIONS"):
            os.environ.pop(name, None)
        url = URL.create(
            "postgresql+psycopg",
            username=OWNER,
            port=PORT,
            database="postgres",
            query={"host": socket_directory},
        )
        os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)
        config = Config(str(PROJECT / "alembic.ini"))
        engine = create_engine(url, connect_args={"prepare_threshold": None})
        try:
            results = benchmark(config, engine, args.repetitions, args.warmups)
        finally:
            engine.dispose()
    print(json.dumps(results, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
