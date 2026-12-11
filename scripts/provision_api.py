"""Настройка прав подключения API и создание учётных записей приложения."""

import argparse
import os
import sys
from getpass import getpass

import psycopg
from psycopg import sql
from psycopg.rows import TupleRow
from sqlalchemy import make_url
from sqlalchemy.exc import ArgumentError

from backend.auth import passwords
from backend.models import Login

GRANTS = (
    "GRANT USAGE ON SCHEMA public, api_security, rental_ops, analytics TO {}",
    """GRANT SELECT ON public.customers, public.branches, public.car_categories, public.cars,
           public.tariffs, public.services, public.bookings, public.booking_services, public.rentals,
           public.maintenance TO {}""",
    """GRANT SELECT (id, rental_id, kind, amount, posted_at, original_payment_id)
           ON public.payments TO {}""",
    "GRANT INSERT (code, name, city, address, time_zone) ON public.branches TO {}",
    "GRANT UPDATE (name, city, address, time_zone, is_active) ON public.branches TO {}",
    "GRANT INSERT (category_id, code, name, daily_rate, deposit_amount, late_daily_rate) ON public.tariffs TO {}",
    "GRANT UPDATE (name, daily_rate, deposit_amount, late_daily_rate, is_active) ON public.tariffs TO {}",
    "GRANT USAGE ON SEQUENCE public.branches_id_seq, public.tariffs_id_seq TO {}",
    """GRANT SELECT ON analytics.rental_activity, analytics.cash_movements, analytics.rental_balances,
           analytics.car_service_status, analytics.mv_branch_cash_daily, analytics.mv_car_result_daily TO {}""",
    """GRANT EXECUTE ON FUNCTION
           api_security.get_account(text),
           api_security.register_customer(text, text, text, text, text),
           api_security.update_customer(bigint, bigint, bigint, text, text, text, boolean, boolean),
           api_security.add_license(bigint, text, text, date, date),
           api_security.customer_licenses(bigint),
           api_security.save_car(bigint, bigint, bigint, bigint, text, text, text, text, integer, date, text)
         TO {}""",
    """GRANT EXECUTE ON FUNCTION
           rental_ops.create_booking(bigint, bigint, bigint, timestamptz, timestamptz, bigint[], numeric),
           rental_ops.change_booking(bigint, bigint, text, timestamptz),
           rental_ops.issue_rental(bigint, bigint, bigint, timestamptz, integer, text),
           rental_ops.return_rental(bigint, bigint, timestamptz, integer, text, numeric),
           rental_ops.register_payment(bigint, bigint, text, numeric, uuid, bigint),
           rental_ops.rental_balance(bigint),
           rental_ops.close_rental(bigint, bigint, timestamptz),
           rental_ops.plan_maintenance(bigint, bigint, text, timestamptz, timestamptz, text),
           rental_ops.change_maintenance(bigint, bigint, text, timestamptz, integer, numeric)
         TO {}""",
)


def grant_runtime(connection: psycopg.Connection[TupleRow], role: str) -> None:
    properties = connection.execute(
        """SELECT rolcanlogin, rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls
           FROM pg_catalog.pg_roles WHERE rolname=%s""",
        (role,),
    ).fetchone()
    owner, database = connection.execute("SELECT current_user,current_database()").fetchone()
    if properties is None or properties != (True, False) or role == owner:
        raise ValueError(
            "Supply an existing dedicated LOGIN role without administrative attributes."
        )
    if connection.execute("SELECT pg_has_role(%s,%s,'MEMBER')", (role, owner)).fetchone()[0]:
        raise ValueError("The runtime role must not inherit the migration owner's privileges.")
    grantee = sql.Identifier(role)
    connection.execute(
        sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(database), grantee)
    )
    for grant in GRANTS:
        connection.execute(sql.SQL(grant).format(grantee))


def set_account(
    connection: psycopg.Connection[TupleRow],
    username: str,
    password: str,
    *,
    customer_id: int | None = None,
    employee_id: int | None = None,
) -> None:
    if not 12 <= len(password) <= 128:
        raise ValueError("Choose a password of 12–128 characters.")
    username = Login(username=username, password=password).username
    if (customer_id is None) == (employee_id is None):
        raise ValueError("Supply exactly one customer or employee ID.")
    account = connection.execute(
        """
        INSERT INTO api_security.accounts AS a (username, password_hash, customer_id, employee_id)
        VALUES (%s,%s,%s,%s)
        ON CONFLICT (username) DO UPDATE SET password_hash=excluded.password_hash,
            token_version=a.token_version+1
        WHERE a.customer_id IS NOT DISTINCT FROM excluded.customer_id
          AND a.employee_id IS NOT DISTINCT FROM excluded.employee_id
        RETURNING username
        """,
        (username, passwords.hash(password), customer_id, employee_id),
    ).fetchone()
    if account is None:
        raise ValueError("The username is already linked to another identity.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    grant = commands.add_parser("grant")
    grant.add_argument("--role", required=True)
    account = commands.add_parser("account")
    account.add_argument("--username", required=True)
    subject = account.add_mutually_exclusive_group(required=True)
    subject.add_argument("--customer-id", type=int)
    subject.add_argument("--employee-id", type=int)
    args = parser.parse_args()
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        parser.error("set DATABASE_URL to the migration owner's PostgreSQL URL")
    try:
        url = make_url(database_url)
        if url.drivername not in {"postgresql", "postgresql+psycopg"}:
            parser.error("DATABASE_URL must use PostgreSQL")
        with psycopg.connect(
            url.set(drivername="postgresql").render_as_string(hide_password=False)
        ) as connection:
            if args.operation == "grant":
                grant_runtime(connection, args.role)
            else:
                password = getpass("Account password: ")
                if password != getpass("Confirm account password: "):
                    raise ValueError("Passwords do not match.")
                set_account(
                    connection,
                    args.username,
                    password,
                    customer_id=args.customer_id,
                    employee_id=args.employee_id,
                )
    except (ArgumentError, psycopg.Error, ValueError) as error:
        if isinstance(error, psycopg.Error):
            detail = (
                error.diag.constraint_name
                or error.diag.message_primary
                or "Database connection failed."
            )
        elif isinstance(error, ArgumentError):
            detail = "Invalid DATABASE_URL."
        else:
            detail = str(error)
        print(f"Provisioning failed: {detail}", file=sys.stderr)
        return 1
    print("API provisioning complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
