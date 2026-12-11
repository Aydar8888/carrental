"""Проверка сценариев HTTP API с ограниченными правами доступа к PostgreSQL."""

import os
import sys
import unittest
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from secrets import token_urlsafe
from time import sleep
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import psycopg
from alembic import command
from alembic.config import Config
from check_transactions import OWNER, PORT, temporary_postgres
from fastapi.testclient import TestClient
from sqlalchemy import URL, create_engine
from sqlalchemy.exc import DBAPIError

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from backend.db import Settings
from backend.main import create_app
from scripts.provision_api import grant_runtime, set_account
from scripts.run_query import refresh_reports

API = "/api/v1"
RUNTIME = "carrental_app_test"


class BackendChecks(unittest.TestCase):
    client: TestClient
    socket: str
    owner_url: URL
    passwords: dict

    def request(
        self, method: str, path: str, expected: int = 200, token: str | None = None, **kwargs: Any
    ) -> Any:
        headers = {"Authorization": f"Bearer {token}"} if token else None
        response = self.client.request(method, API + path, headers=headers, **kwargs)
        self.assertEqual(response.status_code, expected, response.text)
        return response.json() if response.content else None

    def token(self, username: str, password: str | None = None) -> str:
        body = {"username": username, "password": password or self.passwords[username]}
        return self.request("POST", "/auth/token", json=body)["access_token"]

    def customer(self, name: str) -> tuple[int, str]:
        password = token_urlsafe(24)
        customer = self.request(
            "POST",
            "/auth/register",
            201,
            json={
                "username": name,
                "password": password,
                "full_name": "Fixture " + name,
                "email": f"{name}@example.com",
            },
        )["id"]
        return customer, self.token(name, password)

    def car(self, admin: str, plate: str, branch: int = 1) -> int:
        return self.request(
            "POST",
            "/cars",
            201,
            admin,
            json={
                "branch_id": branch,
                "category_id": 1,
                "vin": "XTA" + f"{int(plate):014d}",
                "plate_number": "TEST" + plate,
                "make": "CarRental",
                "model": "Fixture",
                "mileage_km": 100,
                "commissioned_on": "2025-01-01",
            },
        )["id"]

    def test_authentication_profile_and_revocation(self) -> None:
        self.assertEqual(self.client.get("/health").json(), {"status": "ok"})
        self.request("GET", "/cars", 401)
        self.request("GET", "/cars", 401, "bad-token")
        self.request(
            "POST", "/auth/token", 401, json={"username": "unknown", "password": token_urlsafe(20)}
        )
        self.request(
            "POST", "/auth/token", 401, json={"username": "admin", "password": token_urlsafe(20)}
        )
        invalid_password = token_urlsafe(120)
        rejected = self.client.post(
            API + "/auth/register",
            json={
                "username": "invalid",
                "password": invalid_password,
                "full_name": "Fixture",
                "email": "invalid@example.com",
            },
        )
        self.assertEqual(rejected.status_code, 422)
        self.assertNotIn(invalid_password, rejected.text)

        customer_id, token = self.customer("profile")
        self.assertEqual(self.request("GET", "/auth/me", token=token)["role"], "customer")
        self.request(
            "PATCH",
            "/customers/me",
            token=token,
            json={"full_name": "Updated", "phone": "+70000000000"},
        )
        self.assertEqual(self.request("GET", "/customers/me", token=token)["full_name"], "Updated")
        self.request("PATCH", "/customers/me", token=token, json={"phone": None})
        self.assertIsNone(self.request("GET", "/customers/me", token=token)["phone"])
        self.request("GET", "/customers", 403, token)
        self.request("DELETE", f"/customers/{customer_id}", 204, self.token("admin"))
        self.request("GET", "/customers/me", 401, token)

        old_token = self.token("manager2")
        new_password = token_urlsafe(24)
        with psycopg.connect(host=self.socket, port=PORT, dbname="postgres", user=OWNER) as conn:
            set_account(conn, "manager2", new_password, employee_id=3)
        self.passwords["manager2"] = new_password
        self.request("GET", "/auth/me", 401, old_token)
        self.assertEqual(
            self.request("GET", "/auth/me", token=self.token("manager2"))["branch_id"], 2
        )

    def test_catalog_filters_sorting_and_archive(self) -> None:
        admin = self.token("admin")
        _, client = self.customer("catalog")
        self.request("POST", "/cars", 403, client, json={})
        car_id = self.car(admin, "901")
        self.request("PATCH", f"/cars/{car_id}", token=admin, json={"model": "Test Deluxe"})
        page = self.request(
            "GET",
            "/cars",
            token=client,
            params={
                "q": "Deluxe",
                "branch_id": 1,
                "sort": "-mileage",
                "limit": 1,
                "offset": 0,
            },
        )
        self.assertEqual([car["id"] for car in page["items"]], [car_id])
        self.assertFalse(page["has_more"])
        self.request("GET", "/cars", 422, client, params={"sort": "unknown"})
        self.request("PATCH", f"/cars/{car_id}", 422, admin, json={"model": None})
        start = datetime.now(UTC) + timedelta(days=2)
        booking = self.request(
            "POST",
            "/bookings",
            201,
            client,
            json={
                "car_id": car_id,
                "tariff_id": 1,
                "starts_at": start.isoformat(),
                "ends_at": (start + timedelta(hours=4)).isoformat(),
            },
        )["id"]
        self.request("POST", f"/bookings/{booking}/cancel", token=client)
        self.assertEqual(
            self.request("GET", f"/bookings/{booking}", token=client)["status"], "cancelled"
        )
        self.request("DELETE", f"/cars/{car_id}", 204, admin)
        self.request("GET", f"/cars/{car_id}", 404, client)
        self.assertEqual(self.request("GET", f"/cars/{car_id}", token=admin)["status"], "retired")

        branch = self.request(
            "POST",
            "/branches",
            201,
            admin,
            json={
                "code": "DEMO3",
                "name": "Temporary",
                "city": "Test",
                "address": "Street 1",
                "time_zone": "Europe/Moscow",
            },
        )["id"]
        self.request("PATCH", f"/branches/{branch}", 422, admin, json={"time_zone": "Invalid/Zone"})
        self.request("PATCH", f"/branches/{branch}", token=admin, json={"name": "Renamed"})
        self.assertEqual(
            self.request("GET", f"/branches/{branch}", token=client)["name"], "Renamed"
        )
        self.request("DELETE", f"/branches/{branch}", 204, admin)
        self.request("GET", f"/branches/{branch}", 404, client)

        tariff = self.request(
            "POST",
            "/tariffs",
            201,
            admin,
            json={
                "category_id": 1,
                "code": "ALT",
                "name": "Alternative",
                "daily_rate": "2500.10",
            },
        )["id"]
        self.request("PATCH", f"/tariffs/{tariff}", token=admin, json={"daily_rate": "2500.15"})
        self.assertEqual(
            self.request("GET", f"/tariffs/{tariff}", token=client)["daily_rate"], "2500.15"
        )
        self.request("DELETE", f"/tariffs/{tariff}", 204, admin)
        self.request("GET", f"/tariffs/{tariff}", 404, client)

    def test_full_rental_workflow_from_availability_to_report(self) -> None:
        admin, manager, manager2 = (self.token(name) for name in ("admin", "manager1", "manager2"))
        customer_id, customer = self.customer("renter")
        _, other = self.customer("other")
        car_id = self.car(admin, "902")
        today = datetime.now(UTC).date()
        license_id = self.request(
            "POST",
            "/customers/me/licenses",
            201,
            customer,
            json={
                "issuing_country": "RU",
                "license_number": "TESTABC1",
                "issued_on": (today - timedelta(days=1)).isoformat(),
                "expires_on": (today + timedelta(days=700)).isoformat(),
            },
        )["id"]
        start = datetime.now(UTC) + timedelta(seconds=3)
        end = start + timedelta(hours=12)
        window = {"starts_at": start.isoformat(), "ends_at": end.isoformat()}
        available = self.request("GET", "/cars/available", token=customer, params=window)
        self.assertIn(car_id, [row["car_id"] for row in available])

        body = window | {"car_id": car_id, "tariff_id": 1, "service_ids": [1]}
        rejected = self.request(
            "POST", "/bookings", 422, customer, json=body | {"service_ids": [1, 1]}
        )
        self.assertEqual(rejected["detail"]["code"], "invalid_service_selection")
        self.assertEqual(self.request("GET", "/bookings", token=customer)["items"], [])
        booking = self.request("POST", "/bookings", 201, customer, json=body)["id"]
        self.assertEqual(
            self.request("GET", f"/bookings/{booking}", token=customer)["services"][0][
                "daily_rate"
            ],
            "200.00",
        )
        self.request("GET", f"/bookings/{booking}", 404, other)
        self.request("GET", f"/bookings/{booking}", 404, manager2)
        self.assertEqual(self.request("GET", "/bookings", token=manager2)["items"], [])
        conflict = self.request("POST", "/bookings", 409, other, json=body)
        self.assertEqual(conflict["detail"]["code"], "booking_period_conflict")
        self.request(
            "POST", "/maintenance", 409, manager, json=window | {"car_id": car_id, "kind": "repair"}
        )
        self.request(
            "POST",
            f"/bookings/{booking}/extend",
            token=customer,
            json={"ends_at": (end + timedelta(hours=1)).isoformat()},
        )
        self.assertEqual(
            self.request("GET", f"/bookings/{booking}/licenses", token=manager)[0]["id"], license_id
        )

        sleep(max(0, (start - datetime.now(UTC)).total_seconds()) + 0.05)
        issue = {"driver_license_id": license_id, "mileage_km": 100}
        self.request("POST", f"/bookings/{booking}/issue", 403, customer, json=issue)
        self.request("POST", f"/bookings/{booking}/issue", 404, manager2, json=issue)
        rental = self.request("POST", f"/bookings/{booking}/issue", 201, manager, json=issue)["id"]
        self.request("GET", f"/rentals/{rental}", 404, other)
        self.request("POST", f"/rentals/{rental}/return", 409, manager, json={"mileage_km": 99})
        self.assertIsNone(self.request("GET", f"/rentals/{rental}", token=customer)["returned_at"])
        self.request(
            "POST",
            f"/rentals/{rental}/return",
            token=manager,
            json={"mileage_km": 135, "notes": "Test scratch", "damage_amount": "100.00"},
        )
        self.request("POST", f"/rentals/{rental}/close", 409, manager)
        balance = self.request("GET", f"/rentals/{rental}", token=customer)["balance"]
        self.assertEqual(Decimal(balance["rental_due"]), Decimal(1300))
        self.assertEqual(Decimal(balance["deposit_due"]), Decimal(500))
        pay = {"kind": "rental_payment", "amount": "1300.00", "operation_key": str(uuid4())}
        first = self.request("POST", f"/rentals/{rental}/payments", 201, manager, json=pay)
        self.assertEqual(
            self.request("POST", f"/rentals/{rental}/payments", 201, manager, json=pay), first
        )
        payment_conflict = self.request(
            "POST", f"/rentals/{rental}/payments", 409, manager, json=pay | {"amount": "1200.00"}
        )
        self.assertEqual(payment_conflict["detail"]["code"], "payment_key_conflict")
        movements = self.request("GET", f"/rentals/{rental}/payments", token=customer)
        deposit = next(row for row in movements if row["kind"] == "deposit_received")
        self.request(
            "POST",
            f"/rentals/{rental}/payments",
            201,
            manager,
            json={
                "kind": "deposit_refund",
                "amount": "500.00",
                "operation_key": str(uuid4()),
                "original_payment_id": deposit["id"],
            },
        )
        self.request("POST", f"/rentals/{rental}/close", token=manager)
        self.assertEqual(
            self.request("GET", f"/rentals/{rental}", token=customer)["state"], "closed"
        )
        self.request("GET", "/reports/02", 403, customer, params={"customer_id": customer_id})
        history = self.request(
            "GET", "/reports/2", token=admin, params={"customer_id": customer_id}
        )
        self.assertEqual(history[0]["rental_id"], rental)
        engine = create_engine(self.owner_url)
        try:
            with engine.begin() as connection:
                refresh_reports(connection)
        finally:
            engine.dispose()
        performance = self.request(
            "GET",
            "/reports/15",
            token=admin,
            params={
                "date_from": (today - timedelta(days=1)).isoformat(),
                "date_to": (today + timedelta(days=2)).isoformat(),
            },
        )
        self.assertEqual(Decimal(performance[0]["net_cash"]), Decimal(1300))

    def test_maintenance_and_privileges(self) -> None:
        admin, manager, manager2 = (self.token(name) for name in ("admin", "manager1", "manager2"))
        car = self.car(admin, "903")
        now = datetime.now(UTC)
        work = self.request(
            "POST",
            "/maintenance",
            201,
            manager,
            json={
                "car_id": car,
                "kind": "scheduled_service",
                "starts_at": (now - timedelta(minutes=1)).isoformat(),
                "ends_at": (now + timedelta(hours=1)).isoformat(),
            },
        )["id"]
        self.request(
            "POST", f"/maintenance/{work}/actions", 403, manager2, json={"action": "start"}
        )
        self.request(
            "POST", f"/maintenance/{work}/actions", token=manager, json={"action": "start"}
        )
        self.request(
            "POST",
            f"/maintenance/{work}/actions",
            token=manager,
            json={"action": "complete", "mileage_km": 140, "cost": "150.00"},
        )
        self.assertEqual(self.request("GET", f"/cars/{car}", token=admin)["mileage_km"], 140)
        self.assertEqual(
            self.request("GET", "/maintenance", token=manager, params={"car_id": car})["items"][0][
                "status"
            ],
            "completed",
        )
        self.assertEqual(self.request("GET", "/maintenance", token=manager2)["items"], [])
        engine = self.client.app.state.engine
        for statement in (
            "UPDATE public.bookings SET status='cancelled'",
            "DELETE FROM public.payments",
            "UPDATE public.cars SET mileage_km=0",
            "SELECT * FROM public.audit_log",
            "SELECT * FROM api_security.accounts",
        ):
            with self.assertRaises(DBAPIError) as error, engine.begin() as connection:
                connection.exec_driver_sql(statement)
            self.assertEqual(error.exception.orig.sqlstate, "42501")


def main() -> int:
    with temporary_postgres() as socket, patch.dict(os.environ):
        for variable in ("PGHOSTADDR", "PGSERVICE", "PGOPTIONS"):
            os.environ.pop(variable, None)
        owner_url = URL.create(
            "postgresql+psycopg",
            username=OWNER,
            port=PORT,
            database="postgres",
            query={"host": socket},
        )
        os.environ["DATABASE_URL"] = owner_url.render_as_string(hide_password=False)
        config = Config(str(PROJECT / "alembic.ini"))
        command.upgrade(config, "head")
        credentials = {name: token_urlsafe(22) for name in ("admin", "manager1", "manager2")}
        with psycopg.connect(host=socket, port=PORT, dbname="postgres", user=OWNER) as conn:
            conn.execute("CREATE ROLE carrental_app_test LOGIN")
            grant_runtime(conn, RUNTIME)
            conn.execute("""
                INSERT INTO public.branches (code,name,city,address,time_zone) VALUES
                    ('T1','Test One','Test','Street 1','Europe/Moscow'),
                    ('T2','Test Two','Test','Street 2','Asia/Yekaterinburg');
                INSERT INTO public.employees (branch_id,full_name,email,role) VALUES
                    (1,'Admin','admin@example.test','admin'),
                    (1,'Manager 1','manager1@example.test','manager'),
                    (2,'Manager 2','manager2@example.test','manager');
                INSERT INTO public.car_categories (code,name,service_interval_km,service_interval_days)
                    VALUES ('T','Test',10000,365);
                INSERT INTO public.tariffs (category_id,code,name,daily_rate,deposit_amount,late_daily_rate)
                    VALUES (1,'BASIC','Basic',1000,500,100);
                INSERT INTO public.services (code,name,daily_rate) VALUES ('SEAT','Seat',200);
            """)
            for index, (username, password) in enumerate(credentials.items(), 1):
                set_account(conn, username, password, employee_id=index)
        runtime_url = owner_url.set(username=RUNTIME)
        settings = Settings(runtime_url.render_as_string(hide_password=False), token_urlsafe(48))
        with TestClient(create_app(settings)) as client:
            BackendChecks.client = client
            BackendChecks.socket = socket
            BackendChecks.owner_url = owner_url
            BackendChecks.passwords = credentials
            suite = unittest.defaultTestLoader.loadTestsFromTestCase(BackendChecks)
            result = unittest.TextTestRunner(verbosity=2).run(suite)
        if not result.wasSuccessful():
            return 1
        command.downgrade(config, "0005_reporting_indexes")
        with psycopg.connect(host=socket, port=PORT, dbname="postgres", user=OWNER) as conn:
            assert conn.execute("SELECT to_regnamespace('api_security')").fetchone() == (None,)
            assert conn.execute("SELECT count(*) FROM public.rentals").fetchone() == (1,)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
