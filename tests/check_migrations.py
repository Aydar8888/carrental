"""Проверка сохранности данных и прав при миграциях CarRental."""

import os
import sys
import unittest
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import psycopg
from alembic import command
from alembic.config import Config
from check_analytics import load_reference
from check_transactions import OWNER, PORT, temporary_postgres
from psycopg import sql
from sqlalchemy import URL, create_engine, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
from scripts.provision_api import grant_runtime

ISSUE = "rental_ops.issue_rental(bigint,bigint,bigint,timestamp with time zone,integer,text)"


class MigrationChecks(unittest.TestCase):
    socket: str

    def database(self, name: str, initial: str) -> tuple[Config, URL]:
        with psycopg.connect(
            host=self.socket, port=PORT, dbname="postgres", user=OWNER, autocommit=True
        ) as root:
            root.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        url = URL.create(
            "postgresql+psycopg",
            username=OWNER,
            port=PORT,
            database=name,
            query={"host": self.socket},
        )
        config = Config(str(PROJECT / "alembic.ini"))
        with patch.dict(os.environ, {"DATABASE_URL": url.render_as_string(hide_password=False)}):
            command.upgrade(config, initial)
        return config, url

    def test_discount_round_trip_with_existing_booking(self) -> None:
        config, url = self.database("legacy_schema", "0001_initial_schema")
        engine = create_engine(url)
        self.addCleanup(engine.dispose)
        with patch.dict(os.environ, {"DATABASE_URL": url.render_as_string(hide_password=False)}):
            with engine.begin() as conn:
                conn.exec_driver_sql(
                    """
                    INSERT INTO public.customers (full_name,email) VALUES ('Test','test@example.test');
                    INSERT INTO public.branches (code,name,city,address,time_zone)
                        VALUES ('T','Test','Test','Street','Europe/Moscow');
                    INSERT INTO public.car_categories (code,name,service_interval_km,service_interval_days)
                        VALUES ('T','Test',10000,365);
                    INSERT INTO public.cars
                        (branch_id,category_id,vin,plate_number,make,model,mileage_km,commissioned_on,commissioned_mileage_km)
                        VALUES (1,1,'XTA00000000000001','TEST1','Test','Test',1000,'2025-01-01',1000);
                    INSERT INTO public.tariffs (category_id,code,name,daily_rate) VALUES (1,'T','Test',1000);
                    INSERT INTO public.bookings (customer_id,car_id,branch_id,tariff_id,starts_at,ends_at,status,
                                                daily_rate,deposit_amount,late_daily_rate,discount_bps)
                        VALUES (1,1,1,1,'2026-01-01 10:00Z','2026-01-02 10:00Z','confirmed',1000,0,0,1235);
                    """,
                    execution_options={"no_parameters": True},
                )
            command.upgrade(config, "head")
            with engine.connect() as conn:
                self.assertEqual(
                    conn.exec_driver_sql(
                        "SELECT id,customer_id,car_id,discount_pct FROM public.bookings"
                    ).one(),
                    (1, 1, 1, Decimal("12.35")),
                )
            command.downgrade(config, "0001_initial_schema")
            with engine.connect() as conn:
                self.assertEqual(
                    conn.exec_driver_sql(
                        "SELECT id,customer_id,car_id,discount_bps FROM public.bookings"
                    ).one(),
                    (1, 1, 1, 1235),
                )
            command.upgrade(config, "head")
            with engine.connect() as conn:
                self.assertEqual(
                    conn.exec_driver_sql("SELECT discount_pct FROM public.bookings").scalar_one(),
                    Decimal("12.35"),
                )

    def test_timing_migration_checks_history_and_preserves_runtime_grants(self) -> None:
        config, url = self.database("legacy_api", "0006_api_access")
        engine = create_engine(url)
        self.addCleanup(engine.dispose)
        with patch.dict(os.environ, {"DATABASE_URL": url.render_as_string(hide_password=False)}):
            with psycopg.connect(
                host=self.socket, port=PORT, dbname="legacy_api", user=OWNER
            ) as conn:
                conn.execute("CREATE ROLE legacy_runtime LOGIN")
                grant_runtime(conn, "legacy_runtime")
            with engine.begin() as conn:
                january, *_ = load_reference(conn)
                original_times = conn.exec_driver_sql(
                    "SELECT id, issued_at, returned_at, closed_at FROM public.rentals ORDER BY id"
                ).all()
                conn.execute(
                    text(
                        "UPDATE public.rentals SET returned_at=:time,closed_at=:time WHERE id=:id"
                    ),
                    {"id": january, "time": datetime.fromisoformat("2026-02-01T12:00:00Z")},
                )
            with self.assertRaises(DBAPIError) as failure:
                command.upgrade(config, "head")
            self.assertEqual(failure.exception.orig.sqlstate, "23P01")
            with engine.begin() as conn:
                self.verify_revision(conn, "0006_api_access", optimized=False)
                _, _, returned, closed = original_times[0]
                conn.execute(
                    text(
                        "UPDATE public.rentals SET returned_at=:returned,closed_at=:closed WHERE id=:id"
                    ),
                    {"id": january, "returned": returned, "closed": closed},
                )
            command.upgrade(config, "head")
            with engine.connect() as conn:
                self.verify_revision(conn, "0009_acyclic_schema", optimized=True)
                self.assertEqual(
                    conn.exec_driver_sql(
                        "SELECT id,issued_at,returned_at,closed_at FROM public.rentals ORDER BY id"
                    ).all(),
                    original_times,
                )
            command.downgrade(config, "0006_api_access")
            with engine.connect() as conn:
                self.verify_revision(conn, "0006_api_access", optimized=False)

    def test_acyclic_schema_keeps_history_and_checks_references(self) -> None:
        previous = "0008_readable_rental_rules"
        config, url = self.database("legacy_graph", previous)
        engine = create_engine(url)
        self.addCleanup(engine.dispose)
        with patch.dict(os.environ, {"DATABASE_URL": url.render_as_string(hide_password=False)}):
            with engine.begin() as conn:
                load_reference(conn)
                original = conn.exec_driver_sql(
                    "SELECT id, branch_id, car_id FROM public.bookings ORDER BY id"
                ).all()
                audit_count = conn.exec_driver_sql(
                    "SELECT count(*) FROM public.audit_log"
                ).scalar_one()
            command.upgrade(config, "head")
            with engine.begin() as conn:
                edges = conn.exec_driver_sql("""
                    SELECT conrelid::regclass::text, confrelid::regclass::text
                    FROM pg_constraint
                    WHERE contype = 'f' AND connamespace = 'public'::regnamespace
                """).all()
                components = {table: {table} for edge in edges for table in edge}
                self.assertEqual((len(components), len(edges)), (15, 14))
                for child, parent in edges:
                    self.assertNotIn(parent, components[child])
                    merged = components[child] | components[parent]
                    for table in merged:
                        components[table] = merged
                self.assertEqual(len(next(iter(components.values()))), 15)
                self.assertEqual(
                    conn.exec_driver_sql(
                        "SELECT id, branch_id, car_id FROM public.bookings ORDER BY id"
                    ).all(),
                    original,
                )
                self.assertEqual(
                    conn.exec_driver_sql("SELECT count(*) FROM public.audit_log").scalar_one(),
                    audit_count,
                )
                conn.exec_driver_sql("UPDATE public.branches SET name = 'Renamed' WHERE code = 'A'")
                self.assertEqual(
                    conn.exec_driver_sql("""
                        SELECT DISTINCT branch_name_snapshot
                        FROM public.bookings WHERE branch_code_snapshot = 'A'
                    """)
                    .scalars()
                    .all(),
                    ["North"],
                )
                conn.exec_driver_sql(
                    """
                    INSERT INTO public.car_categories (code, name, service_interval_km, service_interval_days)
                    VALUES ('REF','Reference',1,1);
                    INSERT INTO public.tariffs (category_id, code, name, daily_rate)
                    SELECT id, 'REF', 'Reference', 10 FROM public.car_categories WHERE code = 'REF';
                """,
                    execution_options={"no_parameters": True},
                )
                invalid_commands = (
                    "UPDATE public.tariffs SET category_id = -1 WHERE code = 'REF'",
                    "DELETE FROM public.car_categories WHERE code = 'REF'",
                    "UPDATE public.payments SET original_payment_id = -1 WHERE original_payment_id IS NOT NULL",
                    "UPDATE public.inspections SET employee_id = -1",
                    "TRUNCATE public.driver_licenses",
                )
                for statement in invalid_commands:
                    with self.subTest(statement=statement):
                        with self.assertRaises(DBAPIError) as failure, conn.begin_nested():
                            conn.exec_driver_sql(statement)
                        self.assertEqual(failure.exception.orig.sqlstate, "23503")
            command.downgrade(config, previous)
            with engine.connect() as conn:
                self.assertEqual(
                    conn.exec_driver_sql("""
                        SELECT count(*) FROM pg_constraint
                        WHERE contype = 'f' AND connamespace = 'public'::regnamespace
                    """).scalar_one(),
                    20,
                )

    def verify_revision(self, conn: Connection, revision: str, *, optimized: bool) -> None:
        self.assertEqual(
            conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one(), revision
        )
        current_index, previous_index = conn.exec_driver_sql("""
            SELECT to_regclass('public.ex_rentals_car_actual_period') IS NOT NULL,
                   to_regclass('public.ix_rentals_car_actual_period') IS NOT NULL
        """).one()
        self.assertEqual((current_index, previous_index), (optimized, not optimized))
        self.assertTrue(
            conn.execute(
                text("SELECT has_function_privilege('legacy_runtime', :operation, 'EXECUTE')"),
                {"operation": ISSUE},
            ).scalar_one()
        )


def main() -> int:
    with temporary_postgres() as socket_directory, patch.dict(os.environ):
        for name in ("PGHOSTADDR", "PGSERVICE", "PGOPTIONS"):
            os.environ.pop(name, None)
        MigrationChecks.socket = socket_directory
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(MigrationChecks)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
