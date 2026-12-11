"""Проверка воспроизводимости и атомарности загрузки данных."""

import argparse
import os
import subprocess
import sys
import unittest
from collections.abc import Iterator
from datetime import date
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import psycopg
from alembic import command
from alembic.config import Config
from check_transactions import OWNER, PORT, temporary_postgres
from psycopg import sql
from psycopg.rows import TupleRow
from sqlalchemy import URL

PROJECT = Path(__file__).resolve().parents[1]
SCRIPTS = PROJECT / "scripts"
sys.path.insert(0, str(SCRIPTS))

from seed_data import SeedError, load_dataset
from seed_dataset import COLUMNS, HISTORY_COLUMNS, PROFILES, Dataset, SeedBatch


class InvalidPaymentDataset(Dataset):
    def history(self, batch_size: int) -> Iterator[SeedBatch]:
        for number, batch in enumerate(super().history(batch_size), 1):
            if number == 2:
                rows = batch["payments"]
                rows[0] = (*rows[0][:4], -100, *rows[0][5:])
            yield batch


class SeedChecks(unittest.TestCase):
    socket_directory: str
    include_load: bool

    def connect(self, database: str) -> psycopg.Connection[TupleRow]:
        return psycopg.connect(
            host=self.socket_directory,
            port=PORT,
            user=OWNER,
            dbname=database,
            autocommit=True,
        )

    def migrate(self, database: str) -> str:
        with self.connect("postgres") as conn:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
        url = URL.create(
            "postgresql+psycopg",
            username=OWNER,
            port=PORT,
            database=database,
            query={"host": self.socket_directory},
        ).render_as_string(hide_password=False)
        with patch.dict(os.environ, {"DATABASE_URL": url}):
            command.upgrade(Config(str(PROJECT / "alembic.ini")), "0003_database_logic")
        return url

    def cli(
        self, url: str, profile: str = "demo", batch_size: int = 2000
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                str(SCRIPTS / "seed_data.py"),
                "--profile",
                profile,
                "--batch-size",
                str(batch_size),
            ],
            env=dict(os.environ, DATABASE_URL=url),
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )

    def fingerprint(self, database: str) -> str:
        digest = sha256()
        with self.connect(database) as conn:
            conn.execute("SET TIME ZONE 'UTC'")
            for table, columns in COLUMNS.items():
                keys = ("id",) if columns[0] == "id" else ("booking_id", "service_id")
                query = sql.SQL("COPY (SELECT * FROM public.{} ORDER BY {}) TO STDOUT").format(
                    sql.Identifier(table),
                    sql.SQL(", ").join(map(sql.Identifier, keys)),
                )
                with conn.cursor() as cursor, cursor.copy(query) as copy:
                    for block in copy:
                        digest.update(block)
        return digest.hexdigest()

    def test_demo_is_repeatable_and_preserves_existing_tables(self) -> None:
        first_url = self.migrate("seed_first")
        second_url = self.migrate("seed_second")
        first = self.cli(first_url)
        second = self.cli(second_url, batch_size=37)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(second.returncode, 0, second.stderr)
        first_hash = self.fingerprint("seed_first")
        self.assertEqual(first_hash, self.fingerprint("seed_second"))
        attempted_reload = self.cli(first_url)
        self.assertEqual(attempted_reload.returncode, 1)
        self.assertIn("Data exists in", attempted_reload.stderr)
        self.assertEqual(first_hash, self.fingerprint("seed_first"))

        with self.connect("seed_first") as conn:
            (next_id,) = conn.execute(
                "INSERT INTO public.customers (full_name, email) VALUES ('Extra', 'extra@example.test') RETURNING id"
            ).fetchone()
            self.assertEqual(next_id, PROFILES["demo"].customers + 1)
            self.assertGreaterEqual(self.count_operational_rows(conn), 1000)

    def test_second_batch_error_rolls_back_and_can_be_retried(self) -> None:
        url = self.migrate("seed_retry")
        profile = PROFILES["demo"]
        broken = InvalidPaymentDataset(profile, profile.bookings, 42, date(2026, 12, 8))
        with self.connect("seed_retry") as conn:
            with self.assertRaisesRegex(SeedError, r"payments, batch rows .*: ck_payments_amount"):
                load_dataset(conn, broken, batch_size=37)
            for table in (*COLUMNS, "audit_log"):
                query = sql.SQL("SELECT count(*) FROM public.{}").format(sql.Identifier(table))
                self.assertEqual(conn.execute(query).fetchone(), (0,), table)
            self.assertEqual(
                conn.execute(
                    "SELECT last_value, is_called FROM public.customers_id_seq"
                ).fetchone(),
                (1, False),
            )
        retry = self.cli(url, batch_size=37)
        self.assertEqual(retry.returncode, 0, retry.stderr)
        with self.connect("seed_retry") as conn:
            self.assertGreaterEqual(self.count_operational_rows(conn), 1000)

    def test_load_profile_meets_target(self) -> None:
        if not self.include_load:
            self.skipTest("Run with --load to check the full workload.")
        url = self.migrate("seed_load")
        result = self.cli(url, profile="load")
        self.assertEqual(result.returncode, 0, result.stderr)
        print("\n" + result.stdout, flush=True)
        with self.connect("seed_load") as conn:
            self.assertEqual(
                conn.execute("SELECT count(*) FROM public.bookings").fetchone(), (100_000,)
            )
            self.assertGreaterEqual(self.count_operational_rows(conn), 500_000)

    @staticmethod
    def count_operational_rows(conn: psycopg.Connection[TupleRow]) -> int:
        return sum(
            conn.execute(
                sql.SQL("SELECT count(*) FROM public.{}").format(sql.Identifier(table))
            ).fetchone()[0]
            for table in HISTORY_COLUMNS
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--load", action="store_true", help="also verify the full load profile")
    args = parser.parse_args()
    with temporary_postgres() as socket_directory, patch.dict(os.environ):
        for name in ("PGHOSTADDR", "PGSERVICE", "PGOPTIONS"):
            os.environ.pop(name, None)
        SeedChecks.socket_directory = socket_directory
        SeedChecks.include_load = args.load
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(SeedChecks)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
