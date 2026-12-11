"""Сверка результатов SQL-отчётов с известными итогами."""

import argparse
import csv
import os
import subprocess
import sys
import unittest
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from io import StringIO
from pathlib import Path
from typing import Any
from unittest.mock import patch
from uuid import UUID

import psycopg
from alembic import command
from alembic.config import Config
from check_transactions import OWNER, PORT, temporary_postgres
from sqlalchemy import URL, create_engine, text
from sqlalchemy.engine import Connection, CursorResult, RowMapping

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "scripts"))

from run_query import refresh_reports, run_report
from seed_dataset import HISTORY_COLUMNS

FEBRUARY = date(2026, 2, 1)
MAY = date(2026, 5, 1)
AS_OF = datetime.fromisoformat("2026-02-05T00:00:00Z")


def sql(connection: Connection, statement: str, **params: object) -> CursorResult[Any]:
    return connection.execute(text(statement), params)


def load_reference(connection: Connection) -> tuple[int, int, int, int]:
    connection.exec_driver_sql(
        """
        INSERT INTO public.branches (code, name, city, address, time_zone) VALUES
            ('A','North','Test','1','Europe/Moscow'), ('B','South','Test','2','Asia/Yekaterinburg'),
            ('C','Reserve','Test','3','Europe/Moscow');
        INSERT INTO public.customers (full_name, email) VALUES
            ('Client One','client-1@example.test'), ('Client Two','client-2@example.test');
        INSERT INTO public.employees (branch_id, full_name, email, role)
            VALUES (1,'Admin','admin@example.test','admin');
        INSERT INTO public.driver_licenses (customer_id, issuing_country, license_number, issued_on, expires_on)
            VALUES (1,'RU','TEST1','2024-01-01','2032-01-01'), (2,'RU','TEST2','2024-01-01','2032-01-01');
        INSERT INTO public.car_categories (code, name, service_interval_km, service_interval_days)
            VALUES ('SMALL','Small',200,365), ('LARGE','Large',200,365);
        INSERT INTO public.cars
            (branch_id, category_id, vin, plate_number, make, model, mileage_km, commissioned_on, commissioned_mileage_km)
        VALUES
            (1,1,'1HGCM82633A004352','TEST1','Test','One',1000,'2025-01-01',1000),
            (1,2,'1HGCM82633A004353','TEST2','Test','Two',1000,'2025-01-01',1000),
            (2,1,'1HGCM82633A004354','TEST3','Test','Three',1000,'2025-01-01',1000),
            (2,1,'1HGCM82633A004355','TEST4','Test','Four',1000,'2026-02-04',1000);
        INSERT INTO public.tariffs (category_id, code, name, daily_rate, deposit_amount, late_daily_rate)
            VALUES (1,'DAILY','Daily small',1000,500,300),(2,'DAILY','Daily large',1500,500,500);
        INSERT INTO public.services (code, name, daily_rate) VALUES ('S','Test service',200);
        """,
        execution_options={"no_parameters": True},
    )

    def book(
        customer: int,
        car: int,
        tariff: int,
        starts: str,
        ends: str,
        created: str,
        *,
        service: bool = False,
        discount: int = 0,
    ) -> int:
        identifier = sql(
            connection,
            """
            SELECT rental_ops.create_booking(:customer,:car,:tariff,:starts,:ends,CAST(:services AS bigint[]),:discount)
        """,
            customer=customer,
            car=car,
            tariff=tariff,
            starts=starts,
            ends=ends,
            services=[1] if service else [],
            discount=discount,
        ).scalar_one()
        sql(
            connection,
            "UPDATE public.bookings SET created_at=:created WHERE id=:id",
            created=created,
            id=identifier,
        )
        return identifier

    def issue(booking: int, license_id: int, time: str, mileage: int) -> int:
        return sql(
            connection,
            "SELECT rental_ops.issue_rental(:booking,:license,1,:time,:mileage)",
            booking=booking,
            license=license_id,
            time=time,
            mileage=mileage,
        ).scalar_one()

    def accept(rental: int, time: str, mileage: int, damage: int = 0) -> None:
        sql(
            connection,
            "SELECT rental_ops.return_rental(:rental,1,:time,:mileage,'Fixture inspection',:damage)",
            rental=rental,
            time=time,
            mileage=mileage,
            damage=damage,
        )

    def deposit_id(rental: int) -> int:
        return sql(
            connection,
            """
            SELECT id FROM public.payments WHERE rental_id=:rental AND kind='deposit_received'
        """,
            rental=rental,
        ).scalar_one()

    def payment(
        rental: int, kind: str, amount: int, key: int, time: str, original: int | None = None
    ) -> int:
        identifier = sql(
            connection,
            """
            SELECT rental_ops.register_payment(:rental,1,:kind,:amount,:key,:original)
        """,
            rental=rental,
            kind=kind,
            amount=amount,
            key=UUID(int=key),
            original=original,
        ).scalar_one()
        sql(
            connection,
            "UPDATE public.payments SET posted_at=:time WHERE id=:id",
            time=time,
            id=identifier,
        )
        return identifier

    def close(rental: int, time: str) -> None:
        sql(connection, "SELECT rental_ops.close_rental(:rental,1,:time)", rental=rental, time=time)

    def maintenance(
        car: int,
        kind: str,
        start: str,
        end: str,
        *,
        completed: str | None = None,
        mileage: int | None = None,
        cost: int | None = None,
    ) -> None:
        identifier = sql(
            connection,
            """
            SELECT rental_ops.plan_maintenance(:car,1,:kind,:start,:end)
        """,
            car=car,
            kind=kind,
            start=start,
            end=end,
        ).scalar_one()
        if completed is not None:
            sql(
                connection,
                "SELECT rental_ops.change_maintenance(:id,1,'start',:start)",
                id=identifier,
                start=start,
            )
            sql(
                connection,
                "SELECT rental_ops.change_maintenance(:id,1,'complete',:end,:mileage,:cost)",
                id=identifier,
                end=completed,
                mileage=mileage,
                cost=cost,
            )

    january = book(1, 1, 1, "2026-01-20T00:00Z", "2026-01-21T00:00Z", "2026-01-19T00:00Z")
    jan_rental = issue(january, 1, "2026-01-20T00:00Z", 1000)
    accept(jan_rental, "2026-01-21T00:00Z", 1020)
    payment(jan_rental, "rental_payment", 1000, 1, "2026-01-21T00:30Z")
    payment(jan_rental, "deposit_refund", 500, 2, "2026-01-21T00:40Z", deposit_id(jan_rental))
    close(jan_rental, "2026-01-21T01:00Z")

    feb = book(
        1,
        1,
        1,
        "2026-02-01T00:00Z",
        "2026-02-02T00:00Z",
        "2026-02-01T00:00Z",
        service=True,
        discount=10,
    )
    feb_rental = issue(feb, 1, "2026-02-01T00:00Z", 1020)
    accept(feb_rental, "2026-02-02T00:00Z", 1110)
    initial_payment = payment(feb_rental, "rental_payment", 1200, 3, "2026-02-02T00:30Z")
    payment(feb_rental, "deposit_refund", 500, 4, "2026-02-02T00:40Z", deposit_id(feb_rental))
    payment(feb_rental, "rental_refund", 120, 5, "2026-03-01T00:00Z", initial_payment)
    close(feb_rental, "2026-03-01T01:00Z")

    late = book(2, 2, 2, "2026-02-02T12:00Z", "2026-02-03T12:00Z", "2026-02-01T00:00Z")
    late_rental = issue(late, 2, "2026-02-02T12:00Z", 1000)
    accept(late_rental, "2026-02-04T00:00Z", 1300, damage=200)
    payment(late_rental, "rental_payment", 300, 6, "2026-02-04T00:30Z")

    open_booking = book(1, 3, 1, "2026-02-03T00:00Z", "2026-02-04T00:00Z", "2026-02-02T00:00Z")
    open_rental = issue(open_booking, 1, "2026-02-03T00:00Z", 1000)
    cancelled = book(1, 1, 1, "2026-02-05T00:00Z", "2026-02-06T00:00Z", "2026-02-02T00:00Z")
    expired = book(2, 2, 2, "2026-02-01T00:00Z", "2026-02-02T00:00Z", "2026-02-01T00:00Z")
    sql(connection, "SELECT rental_ops.change_booking(:booking,1,'cancel')", booking=cancelled)
    sql(connection, "SELECT rental_ops.change_booking(:booking,NULL,'expire')", booking=expired)

    maintenance(
        1,
        "scheduled_service",
        "2026-02-03T08:00Z",
        "2026-02-03T12:00Z",
        completed="2026-02-03T12:00Z",
        mileage=1200,
        cost=300,
    )
    maintenance(
        1,
        "repair",
        "2026-02-04T06:00Z",
        "2026-02-04T08:00Z",
        completed="2026-02-04T08:00Z",
        mileage=1250,
        cost=50,
    )
    maintenance(2, "scheduled_service", "2026-02-05T00:00Z", "2026-02-06T00:00Z")
    return jan_rental, feb_rental, late_rental, open_rental


def parameters(**overrides: object) -> dict[str, object]:
    return {
        "date_from": FEBRUARY,
        "date_to": MAY,
        "as_of": AS_OF,
        "as_of_date": AS_OF.date(),
        "branch_id": None,
        "category_id": None,
        "customer_id": 1,
        "row_limit": 20,
        "row_offset": 0,
        "starts_at": AS_OF,
        "ends_at": datetime.fromisoformat("2026-02-06T00:00:00Z"),
    } | overrides


class AnalyticsChecks(unittest.TestCase):
    engine = None
    rental_ids = ()
    stale = ()

    def report(self, number: int, **overrides: object) -> Sequence[RowMapping]:
        with self.engine.connect() as conn:
            return run_report(conn, number, parameters(**overrides)).mappings().all()

    def test_availability_and_history(self) -> None:
        self.assertEqual([row["car_id"] for row in self.report(1)], [1, 4])
        starts = datetime.fromisoformat("2026-02-06T00:00:00Z")
        ends = datetime.fromisoformat("2026-02-07T00:00:00Z")
        self.assertEqual(
            [row["car_id"] for row in self.report(1, starts_at=starts, ends_at=ends)], [1, 2, 4]
        )
        self.assertEqual(self.report(1, category_id=2), [])
        jan, feb, _, current = self.rental_ids
        self.assertEqual(
            [(r["rental_id"], r["rental_due"]) for r in self.report(2)],
            [(current, 1000), (feb, 0), (jan, 0)],
        )
        self.assertEqual(self.report(2, row_limit=1, row_offset=1)[0]["rental_id"], feb)

    def test_cash_and_refresh(self) -> None:
        self.assertEqual(self.stale, (4, 0, 0))
        self.assertEqual(
            [(r["branch_id"], r["net_cash"]) for r in self.report(3)], [(1, 1380), (2, 0), (3, 0)]
        )
        actual = [
            (r["month"].month, r["net_cash"]) for r in self.report(4, date_from=date(2026, 1, 1))
        ]
        self.assertEqual(actual, [(1, 1000), (2, 1500), (3, -120), (4, 0)])
        march = self.report(4, date_from=date(2026, 3, 1), date_to=date(2026, 3, 2))
        self.assertEqual([r["net_cash"] for r in march], [-120])
        growth = [
            (r["change_amount"], r["change_pct"]) for r in self.report(10, date_to=date(2026, 6, 1))
        ]
        self.assertEqual(growth, [(500, 50), (-1620, -108), (120, 100), (0, None)])

    def test_popularity_duration_and_check(self) -> None:
        popularity = self.report(5)
        self.assertEqual(
            [(r["car_id"], r["popularity_rank"]) for r in popularity], [(1, 1), (2, 1), (3, 1)]
        )
        durations = self.report(7)
        self.assertEqual(
            [(r["branch_id"], r["returned_rentals"], r["average_hours"]) for r in durations],
            [(1, 2, 30)],
        )
        checks = self.report(8)
        self.assertEqual([(r["category_id"], r["average_check"]) for r in checks], [(1, 1080)])
        spend = self.report(9)
        self.assertEqual([(r["customer_id"], r["net_spend"]) for r in spend], [(1, 1080), (2, 300)])

    def test_utilization_clips_cross_boundary_and_open_rentals(self) -> None:
        actual = self.report(6, date_to=date(2026, 2, 8))
        self.assertEqual(
            [
                (r["branch_id"], r["fleet_hours"], r["rented_hours"], r["utilization_pct"])
                for r in actual
            ],
            [(None, 312, 108, Decimal("34.62")), (1, 192, 60, Decimal("31.25")), (2, 120, 48, 40)],
        )
        clipped = self.report(6, date_from=date(2026, 2, 3), date_to=date(2026, 2, 4))
        self.assertEqual((clipped[0]["fleet_hours"], clipped[0]["rented_hours"]), (72, 48))

    def test_service_cancellations_profit_and_debts(self) -> None:
        service = {r["car_id"]: r for r in self.report(11)}
        self.assertNotIn(1, service)
        self.assertTrue(service[2]["due_by_mileage"] and service[2]["service_scheduled"])
        due_by_date = {r["car_id"]: r for r in self.report(11, as_of_date=date(2027, 2, 3))}
        self.assertEqual(due_by_date[1]["next_service_on"], date(2027, 2, 3))
        self.assertEqual(due_by_date[1]["next_service_km"], 1400)
        canc = self.report(12)
        self.assertEqual(
            [(r["cancelled"], r["expired"], r["cancellation_pct"]) for r in canc],
            [(1, 1, 25), (0, 0, 0), (0, 0, None)],
        )
        profit = self.report(13)
        self.assertEqual(
            [
                (r["car_id"], r["maintenance_cost"], r["operating_result"], r["margin_pct"])
                for r in profit
            ],
            [(1, 350, 730, Decimal("67.59")), (2, 0, 300, 100), (3, 0, 0, None), (4, 0, 0, None)],
        )
        _, _, late, current = self.rental_ids
        debts = self.report(14)
        self.assertEqual(
            [(r["rental_id"], r["rental_due"], r["deposit_balance"]) for r in debts],
            [(late, 1900, 500), (current, 1000, 500)],
        )

    def test_branch_performance_includes_empty_branch(self) -> None:
        report = self.report(15)
        self.assertEqual(
            [
                (
                    r["branch_id"],
                    r["net_cash"],
                    r["rentals_issued"],
                    r["rentals_returned"],
                    r["rentals_closed"],
                    r["average_check"],
                    r["cash_rank"],
                )
                for r in report
            ],
            [(1, 1380, 2, 2, 1, 1080, 1), (2, 0, 1, 0, 0, None, 2), (3, 0, 0, 0, 0, None, 2)],
        )

    def test_cli_returns_csv(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                str(PROJECT / "scripts" / "run_query.py"),
                "--query",
                "3",
                "--from",
                FEBRUARY.isoformat(),
                "--to",
                MAY.isoformat(),
            ],
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = list(csv.DictReader(StringIO(result.stdout)))
        self.assertEqual(Decimal(rows[0]["net_cash"]), Decimal(1380))


def check_workload(socket_directory: str) -> None:
    with psycopg.connect(
        host=socket_directory, port=PORT, dbname="postgres", user=OWNER, autocommit=True
    ) as conn:
        conn.execute("CREATE DATABASE analytics_load")
    url = URL.create(
        "postgresql+psycopg",
        username=OWNER,
        port=PORT,
        database="analytics_load",
        query={"host": socket_directory},
    )
    with patch.dict(os.environ, {"DATABASE_URL": url.render_as_string(hide_password=False)}):
        command.upgrade(Config(str(PROJECT / "alembic.ini")), "head")
        subprocess.run(
            [sys.executable, str(PROJECT / "scripts" / "seed_data.py"), "--profile", "load"],
            check=True,
            timeout=300,
        )
    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            refresh_reports(connection)
        start = date(2026, 10, 1)
        end = date(2026, 12, 1)
        reference = datetime.fromisoformat("2026-12-08T09:00:00Z")
        with engine.connect() as connection:
            operational_rows = sum(
                connection.exec_driver_sql(f"SELECT count(*) FROM public.{table}").scalar_one()
                for table in HISTORY_COLUMNS
            )
            if operational_rows < 500_000:
                raise AssertionError(
                    f"Expected at least 500,000 operational rows, got {operational_rows}"
                )
            for number in range(1, 16):
                result = run_report(
                    connection,
                    number,
                    parameters(
                        date_from=start,
                        date_to=end,
                        as_of=reference,
                        as_of_date=reference.date(),
                        starts_at=datetime.fromisoformat("2026-12-12T09:00:00Z"),
                        ends_at=datetime.fromisoformat("2026-12-13T09:00:00Z"),
                    ),
                )
                rows = len(result.fetchall())
                print(f"Load profile: report {number:02d}, {rows} rows", flush=True)
    finally:
        engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--load", action="store_true", help="also run all reports against the full load profile"
    )
    args = parser.parse_args()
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
        command.upgrade(config, "0004_sql_analytics")
        engine = create_engine(url)
        try:
            with engine.begin() as connection:
                AnalyticsChecks.rental_ids = load_reference(connection)
                AnalyticsChecks.stale = tuple(
                    connection.exec_driver_sql("""
                    SELECT (SELECT count(*) FROM analytics.cash_movements),
                           (SELECT count(*) FROM analytics.mv_branch_cash_daily),
                           (SELECT count(*) FROM analytics.mv_car_result_daily)
                """).one()
                )
            with engine.begin() as connection:
                refresh_reports(connection)
            AnalyticsChecks.engine = engine
            suite = unittest.defaultTestLoader.loadTestsFromTestCase(AnalyticsChecks)
            result = unittest.TextTestRunner(verbosity=2).run(suite)
            if not result.wasSuccessful():
                return 1
            command.downgrade(config, "0003_database_logic")
            with engine.connect() as connection:
                if (
                    connection.exec_driver_sql("SELECT to_regnamespace('analytics')").scalar_one()
                    is not None
                ):
                    raise AssertionError("The analytics schema remains after downgrade.")
                if (
                    connection.exec_driver_sql("SELECT count(*) FROM public.rentals").scalar_one()
                    != 4
                ):
                    raise AssertionError("Downgrade changed rental data.")
            command.upgrade(config, "0004_sql_analytics")
            with engine.connect() as connection:
                total = connection.exec_driver_sql(
                    "SELECT sum(net_cash) FROM analytics.mv_branch_cash_daily"
                ).scalar_one()
                if total != 2380:
                    raise AssertionError(f"Unexpected cash balance after upgrade: {total}")
        finally:
            engine.dispose()
        if args.load:
            check_workload(socket_directory)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
