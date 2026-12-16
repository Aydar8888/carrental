"""Запускается только через make test-integration на чистом каталоге."""

import asyncio
import secrets
from datetime import timedelta
from decimal import Decimal
from typing import Any

from httpx import ASGITransport, AsyncClient

from app.auth import repository, service
from app.core.config import database_settings
from app.core.database import query
from app.main import app


async def check() -> None:
    """Проводит сквозную проверку API с реальной базой от регистрации до возврата залога."""
    settings = database_settings()
    if settings["dbname"] != "car_rental_test" or settings["host"] != "test-db":
        raise RuntimeError("Нужна изолированная база из compose.test.yaml")
    if not __debug__ or app.dependency_overrides:
        raise RuntimeError("Проверки должны выполняться без подмен и оптимизации")
    state = query(
        "SELECT current_database() AS name, current_user AS actor, CURRENT_DATE AS day"
    )[0]
    assert state["name"] == "car_rental_test" and state["actor"] == "rental_app"
    assert not query("SELECT id FROM accounts LIMIT 1")
    password = secrets.token_urlsafe(24)
    assert repository.bootstrap(service.hasher.hash(password))

    def day(offset: int) -> str:
        """Возвращает дату со смещением от текущего дня базы в формате ISO."""
        return (state["day"] + timedelta(days=offset)).isoformat()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:

        async def request(
            method: str, path: str, expected: int = 200, token: str | None = None, **kwargs: Any
        ) -> Any:
            """Отправляет запрос, сверяет код ответа и возвращает разобранный JSON."""
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            response = await client.request(method, path, headers=headers, **kwargs)
            if response.status_code != expected:
                raise AssertionError(
                    f"{method} {path}: {response.status_code}, ожидался {expected}"
                )
            return response.json()

        async def login(name: str) -> str:
            """Получает токен для выбранного участника тестового сценария."""
            data = await request(
                "POST", "/auth/token", data={"username": name, "password": password}
            )
            return data["access_token"]

        await request("GET", "/cars", 401)
        admin = await login("admin")
        tokens = {}
        ids = {}
        for role in ("manager", "mechanic", "analyst"):
            staff = await request(
                "POST",
                "/admin/employees",
                201,
                admin,
                json={
                    "full_name": "Test " + role,
                    "phone": "+70000000001",
                    "position": role,
                    "branch_id": 1,
                },
            )
            account = await request(
                "POST",
                "/admin/accounts",
                201,
                admin,
                json={
                    "employee_id": staff["id"],
                    "username": role,
                    "password": password,
                    "role": role,
                },
            )
            ids[role] = account["id"]
            tokens[role] = await login(role)
        for path, search in [
            ("/admin/accounts", "manager"),
            ("/branches", "Центр"),
            ("/categories", "Эконом"),
            ("/branches/1/employees", "mechanic"),
            ("/tariffs", "week"),
            ("/admin/audit", "INSERT"),
        ]:
            page = await request(
                "GET", path, token=admin, params={"search": search, "limit": 1, "order": "desc"}
            )
            assert len(page) == 1, path
            await request("GET", path, 422, admin, params={"limit": 101})
        assert await request("GET", "/admin/accounts", token=admin, params={"offset": 4}) == []
        manager = tokens["manager"]
        mechanic = tokens["mechanic"]
        analyst = tokens["analyst"]
        me = await request("GET", "/auth/me", token=manager)
        await request("GET", "/reports/debts", 403, manager)
        await request("GET", "/customers", 403, mechanic)
        await request("GET", "/admin/accounts", 403, analyst)
        print("OK: вход и права четырёх ролей")

        registration = {
            "customer": {"full_name": "Integration Driver", "phone": "+78880000000"},
            "license": {
                "license_number": "IT-001",
                "issue_date": day(-10),
                "expiry_date": day(365),
            },
        }
        person = await request("POST", "/registrations", 201, manager, json=registration)
        registration["customer"].update(full_name="Rollback Driver", phone="+78880000001")
        await request("POST", "/registrations", 409, manager, json=registration)
        assert await request("GET", "/customers?search=Rollback", token=manager) == []
        print("OK: откат регистрации при повторном номере прав")

        booking = {
            "customer_id": person["customer_id"],
            "car_id": 1,
            "tariff": "week",
            "start_date": day(0),
            "end_date": day(7),
            "service_ids": [1],
        }
        await request("POST", "/bookings", 403, manager, json=booking)
        booking["car_id"] = 2
        bid = (await request("POST", "/bookings", 201, manager, json=booking))["booking_id"]
        await request("POST", "/bookings", 409, manager, json=booking)
        available = await request(
            "GET",
            "/cars/available",
            token=manager,
            params={"start": day(0), "end": day(7), "branch_id": 1},
        )
        assert available and all(car["id"] != 2 for car in available)
        assert len(await request("GET", "/bookings", token=manager)) == 1
        print("OK: запрет чужого филиала, двойной брони и проверка доступности")

        for suffix in ("prices", "history"):
            rows = await request(
                "GET", f"/bookings/{bid}/{suffix}", token=manager, params={"limit": 1}
            )
            assert len(rows) == 1
        pickup = {"employee_id": me["employee_id"], "mileage": 10000, "deposit": 5000}
        rid = (await request("POST", f"/bookings/{bid}/issue", 201, manager, json=pickup))[
            "rental_id"
        ]
        rental = f"/rentals/{rid}"
        maintenance = {
            "car_id": 2,
            "description": "Проверка",
            "cost": 100,
            "start_date": day(9),
            "end_date": day(11),
        }
        await request("POST", "/maintenance", 201, mechanic, json=maintenance)
        await request(
            "POST",
            rental + "/extend",
            409,
            manager,
            json={"expected_end": day(7), "new_end": day(10)},
        )
        extra = await request(
            "POST",
            rental + "/extend",
            200,
            manager,
            json={"expected_end": day(7), "new_end": day(9)},
        )
        assert Decimal(str(extra["additional_amount"])) == 3600
        print("OK: конфликт с ТО и продление до границы интервала")

        inspection = {
            "employee_id": me["employee_id"],
            "mileage": 10100,
            "damage_fee": 300,
        }
        result = await request("POST", rental + "/return", 200, manager, json=inspection)
        # 9 суток по 1800, кресло 500 и ущерб 300. Залог не входит в счёт.
        assert Decimal(str(result["amount_due"])) == 17000
        debts = await request("GET", "/reports/debts", token=analyst)
        assert len(debts) == 1 and Decimal(str(debts[0]["total_due"])) == 17000
        await request("POST", rental + "/deposit/refund", 409, manager)
        await request(
            "POST",
            rental + "/payments",
            409,
            manager,
            json={"amount": 1, "method": "card"},
        )
        await request(
            "POST",
            rental + "/payments",
            201,
            manager,
            json={"amount": 17000, "method": "card"},
        )
        refund = await request("POST", rental + "/deposit/refund", 200, manager)
        assert Decimal(str(refund["refunded_amount"])) == 5000
        await request("POST", rental + "/deposit/refund", 409, manager)
        assert await request("GET", "/reports/debts", token=analyst) == []
        invoice = await request("GET", rental + "/invoice", token=manager)
        assert (
            invoice["paid"]
            and invoice["refunded_at"]
            and Decimal(str(invoice["savings"])) == 1800
        )
        print("OK: расчёт, долг, оплата и однократный возврат залога")

        audit = await request("GET", "/admin/audit", token=admin)
        assert any(
            row["actor_id"] == ids["manager"] and row["entity"] == "payments" for row in audit
        )
        await request(
            "PATCH",
            f"/admin/accounts/{ids['manager']}",
            200,
            admin,
            json={"active": False},
        )
        await request("GET", "/auth/me", 401, manager)
        print("OK: аудит платежа и отзыв действующего токена")


if __name__ == "__main__":
    asyncio.run(check())
