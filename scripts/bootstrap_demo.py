"""Подготовка пустой базы и демонстрационных учётных записей."""

import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from alembic import command
from alembic.config import Config
from psycopg import sql
from psycopg.rows import TupleRow
from sqlalchemy import make_url
from sqlalchemy.exc import SQLAlchemyError

from .provision_api import grant_runtime, set_account
from .seed_data import SeedError, load_dataset, lock_and_find_existing_data
from .seed_dataset import PROFILES, Dataset

ROOT = Path(__file__).resolve().parents[1]
APP_ROLE = "carrental_app"


def required(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise ValueError(f"Set {name}.")
    return value


def configure_runtime(connection: psycopg.Connection[TupleRow]) -> None:
    password = required("CARRENTAL_DB_APP_PASSWORD")
    exists = connection.execute(
        "SELECT 1 FROM pg_catalog.pg_roles WHERE rolname=%s", (APP_ROLE,)
    ).fetchone()
    if exists is None:
        connection.execute(
            sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(APP_ROLE),
                sql.Literal(password),
            )
        )
    grant_runtime(connection, APP_ROLE)


def initialize_demo(connection: psycopg.Connection[TupleRow]) -> None:
    mode = os.environ.get("CARRENTAL_SEED_DEMO", "true").lower()
    if mode not in {"true", "false", "1", "0"}:
        raise ValueError("CARRENTAL_SEED_DEMO must be true or false.")
    if mode in {"false", "0"}:
        return
    with connection.transaction():
        if lock_and_find_existing_data(connection):
            print("Demo initialization skipped: the database contains data.")
            return
        accounts = (
            ("demo_admin", required("CARRENTAL_DEMO_ADMIN_PASSWORD"), {"employee_id": 3}),
            ("demo_manager", required("CARRENTAL_DEMO_MANAGER_PASSWORD"), {"employee_id": 1}),
            ("demo_customer", required("CARRENTAL_DEMO_CUSTOMER_PASSWORD"), {"customer_id": 1}),
        )
        profile = PROFILES["demo"]
        load_dataset(
            connection, Dataset(profile, profile.bookings, 42, datetime.now(UTC).date()), 2000
        )
        for username, password, identity in accounts:
            set_account(connection, username, password, **identity)
        print("Demo data and accounts initialized.")


def main() -> int:
    try:
        url = make_url(required("DATABASE_URL")).set(drivername="postgresql")
        with psycopg.connect(
            url.render_as_string(hide_password=False), autocommit=True
        ) as connection:
            # Блокировка позволяет выполнять инициализацию только одному процессу одновременно.
            connection.execute("SELECT pg_advisory_lock(hashtext('carrental.compose.setup'))")
            command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
            with connection.transaction():
                configure_runtime(connection)
            initialize_demo(connection)
            with connection.transaction():
                connection.execute((ROOT / "analytics" / "refresh.sql").read_text(encoding="utf-8"))
    except (psycopg.Error, SQLAlchemyError, SeedError, ValueError) as error:
        database_error = getattr(error, "orig", error)
        if isinstance(database_error, psycopg.Error):
            detail = database_error.diag.message_primary or "PostgreSQL connection failed."
        elif isinstance(error, (SeedError, ValueError)):
            detail = str(error)
        else:
            detail = type(error).__name__
        print(f"CarRental setup failed: {detail}", file=sys.stderr)
        return 1
    print("CarRental database is ready.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
