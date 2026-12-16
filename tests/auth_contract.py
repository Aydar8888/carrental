"""HTTP-проверки с настоящими JWT и подменой запросов к PostgreSQL."""

import asyncio
import os
import secrets
from typing import Any
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient, Response

from app.auth import service
from app.core.actor import actor_id
from app.main import app


async def check() -> None:
    """Проверяет выдачу токена, доступ по ролям и отзыв токена при изменении учётной записи."""
    password = secrets.token_urlsafe(24)
    account = {
        "id": 7,
        "password_hash": service.hasher.hash(password),
        "version": 1,
        "active": True,
    }
    user = {
        "id": 7,
        "role": "manager",
        "employee_id": 3,
        "username": "test",
        "branch_id": 1,
    }

    def identity(uid: int, version: int) -> dict[str, Any] | None:
        """Имитирует выборку активной учётной записи с подходящей версией."""
        return (
            user if uid == 7 and version == account["version"] and account["active"] else None
        )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        paths = app.openapi()["paths"]
        assert all(
            operation.get("security")
            for name, routes in paths.items()
            if name != "/auth/token"
            for operation in routes.values()
        )
        assert (await client.get("/cars")).status_code == 401
        with (
            patch.dict(os.environ, JWT_SECRET=secrets.token_hex(32)),
            patch.object(service.repository, "credentials", return_value=account),
            patch.object(service.repository, "identity", side_effect=identity),
        ):

            async def login(value: str) -> Response:
                """Отправляет пароль тестового пользователя и возвращает ответ сервера."""
                return await client.post(
                    "/auth/token", data={"username": "test", "password": value}
                )

            assert (await login("wrong")).status_code == 401
            token = (await login(password)).json()["access_token"]
            client.headers["Authorization"] = "Bearer " + token
            assert (await client.get("/auth/me")).json() == user
            assert (await client.get("/admin/accounts")).status_code == 403
            assert (await client.get("/reports/debts")).status_code == 403
            with patch(
                "app.bookings.repository.bookings",
                side_effect=lambda *args: [{"actor_id": actor_id.get()}],
            ):
                assert (await client.get("/bookings")).json() == [{"actor_id": 7}]
            assert actor_id.get() is None
            user["role"] = "mechanic"
            assert (await client.get("/customers")).status_code == 403
            user["role"] = "analyst"
            with patch("app.analytics.repository.report", return_value=[]):
                assert (await client.get("/reports/debts")).status_code == 200
            assert (await client.get("/cars")).status_code == 403
            user["role"] = "admin"
            assert (
                await client.patch("/admin/accounts/7", json={"active": False})
            ).status_code == 403
            account["active"] = False
            assert (await client.get("/auth/me")).status_code == 401
            account.update(active=True, version=2)
            assert (await client.get("/auth/me")).status_code == 401
            client.headers["Authorization"] = "Bearer invalid"
            assert (await client.get("/auth/me")).status_code == 401


if __name__ == "__main__":
    asyncio.run(check())
    print("Auth OK")
