"""Проверка транзакций CarRental в изолированном экземпляре PostgreSQL."""

import asyncio
import os
import shlex
import subprocess
import tempfile
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import psycopg
from alembic import command
from alembic.config import Config
from psycopg.rows import TupleRow
from sqlalchemy import URL

PROJECT_DIR = Path(__file__).resolve().parents[1]
PORT = 5432
OWNER = "carrental_test"
BOOKING_START = "2030-01-10 10:00+03"
BOOKING_END = "2030-01-11 10:00+03"
RETURN_A = "2030-01-11 11:00+03"
RETURN_B = "2030-01-11 12:00+03"
CLOSE_A = "2030-01-11 13:00+03"
CLOSE_B = "2030-01-11 14:00+03"


@dataclass(frozen=True)
class Request:
    sql: str
    params: tuple[object, ...] = ()


@dataclass(frozen=True)
class Outcome:
    value: int | None = None
    sqlstate: str | None = None
    condition: str | None = None


@contextmanager
def temporary_postgres() -> Iterator[str]:
    with tempfile.TemporaryDirectory(prefix="carrental-pg-") as directory:
        root = Path(directory)
        data = root / "data"
        log = root / "postgres.log"
        subprocess.run(
            [
                "initdb",
                "-D",
                str(data),
                "--auth=trust",
                "--no-locale",
                "--encoding=UTF8",
                f"--username={OWNER}",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        options = f"-h '' -k {shlex.quote(directory)} -p {PORT} -c logging_collector=off"
        try:
            result = subprocess.run(
                [
                    "pg_ctl",
                    "-D",
                    str(data),
                    "-l",
                    str(log),
                    "-o",
                    options,
                    "-w",
                    "-t",
                    "15",
                    "start",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode:
                details = log.read_text(errors="replace") if log.exists() else result.stderr
                raise RuntimeError(f"Could not start the test PostgreSQL instance:\n{details}")
            yield directory
        finally:
            if (data / "postmaster.pid").exists():
                subprocess.run(
                    ["pg_ctl", "-D", str(data), "-m", "fast", "-w", "-t", "15", "stop"],
                    check=True,
                    stdout=subprocess.DEVNULL,
                )


def booking(customer: int) -> Request:
    return Request(
        "SELECT rental_ops.create_booking(%s, 1, 1, %s, %s, ARRAY[1]::bigint[])",
        (customer, BOOKING_START, BOOKING_END),
    )


def maintenance() -> Request:
    return Request(
        "SELECT rental_ops.plan_maintenance(1, 1, 'repair', %s, %s)",
        (BOOKING_START, BOOKING_END),
    )


def return_request(rental: int, employee: int, time: str, mileage: int, damage: int) -> Request:
    return Request(
        "SELECT rental_ops.return_rental(%s, %s, %s, %s, 'Inspection note', %s)",
        (rental, employee, time, mileage, damage),
    )


async def fetchone(
    conn: psycopg.AsyncConnection[TupleRow], sql: str, params: tuple[object, ...] = ()
) -> TupleRow:
    cursor = await conn.execute(sql, params)
    row = await cursor.fetchone()
    if row is None:
        raise AssertionError("Запрос должен вернуть строку.")
    return row


async def invoke(conn: psycopg.AsyncConnection[TupleRow], request: Request) -> int:
    return (await fetchone(conn, request.sql, request.params))[0]


async def configure_transaction(conn: psycopg.AsyncConnection[TupleRow]) -> None:
    await conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
    await conn.execute("SET LOCAL statement_timeout = '12s'")


async def run_transaction(conn: psycopg.AsyncConnection[TupleRow], request: Request) -> Outcome:
    try:
        async with conn.transaction():
            await configure_transaction(conn)
            value = await invoke(conn, request)
        return Outcome(value=value)
    except psycopg.Error as error:
        condition = error.diag.constraint_name or error.diag.message_primary
        return Outcome(sqlstate=error.sqlstate, condition=condition)


class TransactionChecks(unittest.IsolatedAsyncioTestCase):
    socket_directory: str

    async def connect(self) -> psycopg.AsyncConnection[TupleRow]:
        return await psycopg.AsyncConnection.connect(
            host=self.socket_directory,
            port=PORT,
            dbname="postgres",
            user=OWNER,
            autocommit=True,
            connect_timeout=5,
        )

    async def asyncSetUp(self) -> None:
        async with await self.connect() as conn, conn.transaction():
            await conn.execute(
                """
                TRUNCATE public.customers, public.branches, public.car_categories,
                         public.tariffs, public.services, public.audit_log RESTART IDENTITY CASCADE;
                INSERT INTO public.customers (full_name, email) VALUES
                    ('Client A', 'client-a@example.test'), ('Client B', 'client-b@example.test');
                INSERT INTO public.branches (code, name, city, address, time_zone)
                    VALUES ('T', 'Test branch', 'Test city', 'Test address', 'Europe/Moscow');
                INSERT INTO public.employees (branch_id, full_name, email, role) VALUES
                    (1, 'Manager A', 'staff-a@example.test', 'manager'),
                    (1, 'Manager B', 'staff-b@example.test', 'manager');
                INSERT INTO public.driver_licenses
                    (customer_id, issuing_country, license_number, issued_on, expires_on)
                    VALUES (1, 'RU', 'TEST001', '2029-01-01', '2035-01-01');
                INSERT INTO public.car_categories (code, name, service_interval_km, service_interval_days)
                    VALUES ('T', 'Test category', 10000, 365);
                INSERT INTO public.cars
                    (branch_id, category_id, vin, plate_number, make, model, mileage_km,
                     commissioned_on, commissioned_mileage_km)
                    VALUES (1, 1, '1HGCM82633A004352', 'TEST1', 'Test', 'Test', 8000, '2029-01-01', 0);
                INSERT INTO public.tariffs (category_id, code, name, daily_rate, deposit_amount, late_daily_rate)
                    VALUES (1, 'T', 'Test tariff', 1000, 500, 100);
                INSERT INTO public.services (code, name, daily_rate) VALUES ('CH', 'Child seat', 50);
                """
            )

    async def wait_for_block(
        self,
        first: psycopg.AsyncConnection[TupleRow],
        second: psycopg.AsyncConnection[TupleRow],
        task: asyncio.Task[Outcome],
    ) -> None:
        blocker, waiter = first.info.backend_pid, second.info.backend_pid
        self.assertNotEqual(blocker, waiter)
        deadline = asyncio.get_running_loop().time() + 5
        while asyncio.get_running_loop().time() < deadline:
            if task.done():
                self.fail(f"Session B finished before the lock was observed: {task.result()}")
            (blockers,) = await fetchone(first, "SELECT pg_blocking_pids(%s)", (waiter,))
            if blocker in blockers:
                return
            await asyncio.sleep(0.02)
        self.fail(f"PostgreSQL did not report that session {blocker} blocked session {waiter}")

    async def race(
        self,
        a: Request,
        b: Request,
        *,
        rollback_first: bool = False,
        observe: tuple[str, tuple[object, ...], tuple[object, ...]] | None = None,
        after_wait: Request | None = None,
    ) -> tuple[int, Outcome]:
        async with await self.connect() as first, await self.connect() as second:
            task = None
            try:
                async with first.transaction(force_rollback=rollback_first):
                    await configure_transaction(first)
                    first_value = await invoke(first, a)
                    if observe is not None:
                        sql, params, expected = observe
                        self.assertEqual(await fetchone(second, sql, params), expected)
                    task = asyncio.create_task(run_transaction(second, b))
                    await self.wait_for_block(first, second, task)
                    if after_wait is not None:
                        await invoke(first, after_wait)
            finally:
                if task is not None:
                    second_outcome = await task
            self.assertEqual(await fetchone(second, "SELECT 1"), (1,))
            return first_value, second_outcome

    async def assert_booking_winner(self, booking_id: int, customer: int) -> None:
        async with await self.connect() as conn:
            self.assertEqual(
                await fetchone(
                    conn, "SELECT array_agg(id), array_agg(customer_id) FROM public.bookings"
                ),
                ([booking_id], [customer]),
            )
            self.assertEqual(
                await fetchone(conn, "SELECT array_agg(booking_id) FROM public.booking_services"),
                ([booking_id],),
            )
            self.assertEqual(
                await fetchone(
                    conn,
                    "SELECT array_agg(actor_id) FROM public.audit_log WHERE table_name = 'bookings'",
                ),
                ([customer],),
            )

    async def test_booking_commit_excludes_competitor(self) -> None:
        winner, second = await self.race(
            booking(1),
            booking(2),
            observe=("SELECT count(*) FROM public.bookings WHERE car_id = 1", (), (0,)),
        )
        self.assertEqual(second, Outcome(sqlstate="23P01", condition="ex_bookings_car_period"))
        await self.assert_booking_winner(winner, 1)

    async def test_booking_rollback_allows_competitor(self) -> None:
        rolled_back, second = await self.race(booking(1), booking(2), rollback_first=True)
        self.assertIsNotNone(second.value)
        self.assertNotEqual(rolled_back, second.value)
        await self.assert_booking_winner(second.value, 2)

    async def test_booking_first_blocks_maintenance(self) -> None:
        winner, second = await self.race(
            booking(1),
            maintenance(),
            observe=("SELECT count(*) FROM public.bookings WHERE car_id = 1", (), (0,)),
        )
        self.assertEqual(
            second, Outcome(sqlstate="P0001", condition="maintenance_schedule_conflict")
        )
        await self.assert_booking_winner(winner, 1)
        async with await self.connect() as conn:
            self.assertEqual(await fetchone(conn, "SELECT count(*) FROM public.maintenance"), (0,))

    async def test_maintenance_first_blocks_booking(self) -> None:
        winner, second = await self.race(
            maintenance(),
            booking(2),
            observe=("SELECT count(*) FROM public.maintenance WHERE car_id = 1", (), (0,)),
        )
        self.assertEqual(
            second, Outcome(sqlstate="P0001", condition="booking_conflicts_with_maintenance")
        )
        async with await self.connect() as conn:
            self.assertEqual(
                await fetchone(conn, "SELECT array_agg(id) FROM public.maintenance"), ([winner],)
            )
            self.assertEqual(await fetchone(conn, "SELECT count(*) FROM public.bookings"), (0,))
            self.assertEqual(
                await fetchone(conn, "SELECT count(*) FROM public.booking_services"), (0,)
            )
            self.assertEqual(
                await fetchone(
                    conn, "SELECT count(*) FROM public.audit_log WHERE table_name='bookings'"
                ),
                (0,),
            )

    async def open_rental(self) -> int:
        async with await self.connect() as conn, conn.transaction():
            booking_id = await invoke(conn, booking(1))
            return await invoke(
                conn,
                Request(
                    "SELECT rental_ops.issue_rental(%s, 1, 1, %s, 8001)",
                    (booking_id, BOOKING_START),
                ),
            )

    async def open_current_rental(self, *, next_booking: bool = False) -> tuple[int, int | None]:
        async with await self.connect() as conn, conn.transaction():
            await conn.execute(
                "UPDATE public.driver_licenses SET issued_on=current_date-365, expires_on=current_date+365"
            )
            (now,) = await fetchone(conn, "SELECT clock_timestamp()")
            start = now - timedelta(hours=3)
            end = now + timedelta(hours=-1 if next_booking else 1)
            create = "SELECT rental_ops.create_booking(1,1,1,%s,%s)"
            first = await invoke(conn, Request(create, (start, end)))
            rental = await invoke(
                conn, Request("SELECT rental_ops.issue_rental(%s,1,1,%s,8001)", (first, start))
            )
            following = (
                await invoke(conn, Request(create, (end, now + timedelta(hours=2))))
                if next_booking
                else None
            )
            return rental, following

    async def test_waiting_issue_cannot_predate_the_previous_return(self) -> None:
        rental, following = await self.open_current_rental(next_booking=True)
        _, issued = await self.race(
            Request("SELECT id FROM public.cars WHERE id=1 FOR UPDATE"),
            Request("SELECT rental_ops.issue_rental(%s,1,1,NULL,8002)", (following,)),
            after_wait=Request("SELECT rental_ops.return_rental(%s,1,NULL,8002)", (rental,)),
        )
        self.assertIsNone(issued.sqlstate, issued)
        async with await self.connect() as conn:
            self.assertEqual(
                await fetchone(
                    conn,
                    """SELECT successor.issued_at >= predecessor.returned_at
                         FROM public.rentals AS successor, public.rentals AS predecessor
                         WHERE successor.id=%s AND predecessor.id=%s""",
                    (issued.value, rental),
                ),
                (True,),
            )

    async def test_waiting_deposit_refund_is_posted_after_the_return(self) -> None:
        rental, _ = await self.open_current_rental()
        async with await self.connect() as conn:
            (deposit,) = await fetchone(
                conn,
                """
                SELECT id FROM public.payments WHERE rental_id=%s AND kind='deposit_received'
            """,
                (rental,),
            )
        _, refunded = await self.race(
            Request("SELECT id FROM public.rentals WHERE id=%s FOR UPDATE", (rental,)),
            Request(
                """SELECT rental_ops.register_payment(
                           %s,1,'deposit_refund',500,'10000000-0000-0000-0000-000000000003',%s
                       )""",
                (rental, deposit),
            ),
            after_wait=Request("SELECT rental_ops.return_rental(%s,1,NULL,8002)", (rental,)),
        )
        self.assertIsNone(refunded.sqlstate, refunded)
        async with await self.connect() as conn:
            self.assertEqual(
                await fetchone(
                    conn,
                    """SELECT p.posted_at >= r.returned_at
                         FROM public.payments AS p JOIN public.rentals AS r ON r.id=p.rental_id
                         WHERE p.id=%s""",
                    (refunded.value,),
                ),
                (True,),
            )

    async def test_waiting_close_follows_the_final_payment(self) -> None:
        rental, _ = await self.open_current_rental()
        async with await self.connect() as conn:
            await invoke(
                conn, Request("SELECT rental_ops.return_rental(%s,1,NULL,8002)", (rental,))
            )
            (deposit,) = await fetchone(
                conn,
                """
                SELECT id FROM public.payments WHERE rental_id=%s AND kind='deposit_received'
            """,
                (rental,),
            )
            await conn.execute(
                """SELECT rental_ops.register_payment(
                %s,1,'deposit_refund',500,'10000000-0000-0000-0000-000000000004',%s
            )""",
                (rental, deposit),
            )
        _, closed = await self.race(
            Request("SELECT id FROM public.rentals WHERE id=%s FOR UPDATE", (rental,)),
            Request("SELECT rental_ops.close_rental(%s,1,NULL)", (rental,)),
            after_wait=Request(
                """SELECT rental_ops.register_payment(
                %s,1,'rental_payment',1000,'10000000-0000-0000-0000-000000000005'
            )""",
                (rental,),
            ),
        )
        self.assertEqual(closed, Outcome(value=rental))
        async with await self.connect() as conn:
            self.assertEqual(
                await fetchone(
                    conn,
                    """SELECT r.closed_at >= (SELECT max(p.posted_at) FROM public.payments AS p WHERE p.rental_id=r.id)
                         FROM public.rentals AS r WHERE r.id=%s""",
                    (rental,),
                ),
                (True,),
            )

    async def test_database_rejects_backdated_overlapping_issue(self) -> None:
        rental, following = await self.open_current_rental(next_booking=True)
        async with await self.connect() as conn:
            await invoke(
                conn, Request("SELECT rental_ops.return_rental(%s,1,NULL,8002)", (rental,))
            )
            (return_time,) = await fetchone(
                conn, "SELECT returned_at FROM public.rentals WHERE id=%s", (rental,)
            )
            outcome = await run_transaction(
                conn,
                Request(
                    "SELECT rental_ops.issue_rental(%s,1,1,%s,8002)",
                    (following, return_time - timedelta(seconds=1)),
                ),
            )
            self.assertEqual(
                outcome, Outcome(sqlstate="23P01", condition="ex_rentals_car_actual_period")
            )
            self.assertEqual(await fetchone(conn, "SELECT count(*) FROM public.rentals"), (1,))
            self.assertEqual(
                await fetchone(
                    conn, "SELECT status FROM public.bookings WHERE id=%s", (following,)
                ),
                ("confirmed",),
            )

    async def assert_return_winner(
        self, rental: int, employee: int, time: str, mileage: int, damage: int
    ) -> None:
        async with await self.connect() as conn:
            self.assertEqual(
                await fetchone(
                    conn,
                    "SELECT returned_at = %s::timestamptz FROM public.rentals WHERE id=%s",
                    (time, rental),
                ),
                (True,),
            )
            self.assertEqual(
                await fetchone(conn, "SELECT mileage_km FROM public.cars WHERE id=1"), (mileage,)
            )
            self.assertEqual(
                await fetchone(
                    conn,
                    "SELECT array_agg(employee_id) FROM public.inspections WHERE rental_id=%s AND kind='return'",
                    (rental,),
                ),
                ([employee],),
            )
            self.assertEqual(
                await fetchone(
                    conn,
                    "SELECT array_agg(amount ORDER BY kind) FROM public.rental_charges WHERE rental_id=%s AND kind IN ('damage','late_fee')",
                    (rental,),
                ),
                ([Decimal(damage), Decimal(100)],),
            )
            self.assertEqual(
                await fetchone(
                    conn,
                    """
                    SELECT array_agg(actor_id) FROM public.audit_log
                    WHERE table_name='rentals' AND record_id=%s AND operation='UPDATE'
                      AND old_data->>'returned_at' IS NULL AND new_data->>'returned_at' IS NOT NULL
                """,
                    (rental,),
                ),
                ([employee],),
            )

    async def test_double_return_has_one_effect(self) -> None:
        rental = await self.open_rental()
        first, second = await self.race(
            return_request(rental, 1, RETURN_A, 8200, 300),
            return_request(rental, 2, RETURN_B, 8250, 900),
        )
        self.assertEqual(first, rental)
        self.assertEqual(second, Outcome(value=rental))
        await self.assert_return_winner(rental, 1, RETURN_A, 8200, 300)

    async def test_rolled_back_return_allows_second_employee(self) -> None:
        rental = await self.open_rental()
        first, second = await self.race(
            return_request(rental, 1, RETURN_A, 8200, 300),
            return_request(rental, 2, RETURN_B, 8250, 900),
            rollback_first=True,
        )
        self.assertEqual(first, rental)
        self.assertEqual(second, Outcome(value=rental))
        await self.assert_return_winner(rental, 2, RETURN_B, 8250, 900)

    async def test_double_close_has_one_effect(self) -> None:
        rental = await self.open_rental()
        async with await self.connect() as conn, conn.transaction():
            await invoke(conn, return_request(rental, 1, RETURN_A, 8200, 300))
            due, deposit_due = await fetchone(
                conn,
                """
                SELECT rental_due, deposit_due FROM rental_ops.rental_balance(%s)
            """,
                (rental,),
            )
            self.assertEqual((due, deposit_due), (Decimal(1450), Decimal(500)))
            (deposit,) = await fetchone(
                conn,
                """
                SELECT id FROM public.payments WHERE rental_id=%s AND kind='deposit_received'
            """,
                (rental,),
            )
            await conn.execute(
                """
                SELECT rental_ops.register_payment(%s, 1, 'rental_payment', %s, '10000000-0000-0000-0000-000000000001')
            """,
                (rental, due),
            )
            await conn.execute(
                """
                SELECT rental_ops.register_payment(%s, 1, 'deposit_refund', %s, '10000000-0000-0000-0000-000000000002', %s)
            """,
                (rental, deposit_due, deposit),
            )

        first, second = await self.race(
            Request("SELECT rental_ops.close_rental(%s, 1, %s)", (rental, CLOSE_A)),
            Request("SELECT rental_ops.close_rental(%s, 2, %s)", (rental, CLOSE_B)),
        )
        self.assertEqual(first, rental)
        self.assertEqual(second, Outcome(value=rental))
        async with await self.connect() as conn:
            self.assertEqual(
                await fetchone(
                    conn,
                    "SELECT closed_at = %s::timestamptz FROM public.rentals WHERE id=%s",
                    (CLOSE_A, rental),
                ),
                (True,),
            )
            self.assertEqual(
                await fetchone(
                    conn,
                    """
                    SELECT array_agg(actor_id) FROM public.audit_log
                    WHERE table_name='rentals' AND record_id=%s AND operation='UPDATE'
                      AND old_data->>'closed_at' IS NULL AND new_data->>'closed_at' IS NOT NULL
                """,
                    (rental,),
                ),
                ([1],),
            )

    async def test_failed_damage_charge_rolls_back_return(self) -> None:
        rental = await self.open_rental()
        async with await self.connect() as conn:
            (audit_before,) = await fetchone(conn, "SELECT count(*) FROM public.audit_log")
            failure = await run_transaction(
                conn,
                Request(
                    "SELECT rental_ops.return_rental(%s, 1, %s, 8200, NULL, 300)",
                    (rental, RETURN_A),
                ),
            )
            self.assertEqual(
                failure, Outcome(sqlstate="23514", condition="ck_rental_charges_damage_note")
            )
            self.assertEqual(
                await fetchone(conn, "SELECT mileage_km FROM public.cars WHERE id=1"), (8001,)
            )
            self.assertEqual(
                await fetchone(
                    conn, "SELECT returned_at FROM public.rentals WHERE id=%s", (rental,)
                ),
                (None,),
            )
            self.assertEqual(
                await fetchone(
                    conn,
                    "SELECT count(*) FROM public.inspections WHERE rental_id=%s AND kind='return'",
                    (rental,),
                ),
                (0,),
            )
            self.assertEqual(
                await fetchone(
                    conn,
                    "SELECT count(*) FROM public.rental_charges WHERE rental_id=%s AND kind IN ('damage','late_fee')",
                    (rental,),
                ),
                (0,),
            )
            self.assertEqual(
                await fetchone(conn, "SELECT count(*) FROM public.audit_log"), (audit_before,)
            )
            self.assertEqual(
                await invoke(conn, return_request(rental, 1, RETURN_A, 8200, 300)), rental
            )
        await self.assert_return_winner(rental, 1, RETURN_A, 8200, 300)


def main() -> int:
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
        config = Config(str(PROJECT_DIR / "alembic.ini"))
        os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)
        command.upgrade(config, "head")

        TransactionChecks.socket_directory = socket_directory
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(TransactionChecks)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
