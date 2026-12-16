"""Проверка HTTP-контрактов без подключения к рабочей базе."""

import asyncio
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient

from app.auth.dependencies import current_user
from app.main import app


async def check() -> None:
    """Проверяет маршруты CRUD, валидацию параметров, перенос, продление и отчёты без базы."""
    app.dependency_overrides[current_user] = lambda: {"id": 1, "role": "admin"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        schema = (await client.get("/openapi.json")).json()
        for path in ("customers", "driver-licenses", "services", "maintenance", "cars"):
            assert {"get", "post"} <= schema["paths"]["/" + path].keys()
            assert {"get", "put", "delete"} <= schema["paths"]["/" + path + "/{item_id}"].keys()
        for url in [
            "/cars?limit=101",
            "/customers?order=bad",
            "/bookings?offset=-1",
            "/reports/unknown",
            "/cars/available?start=2026-12-20&end=2026-12-19",
        ]:
            assert (await client.get(url)).status_code == 422, url
        with (
            patch("app.bookings.service.transaction"),
            patch("app.bookings.repository.one", return_value={"booking_id": 7}) as transfer,
        ):
            dates = {
                "expected_start": "2030-01-01",
                "expected_end": "2030-01-03",
                "start_date": "2030-01-04",
                "end_date": "2030-01-06",
            }
            assert (await client.post("/bookings/7/reschedule", json=dates)).status_code == 200
            assert transfer.call_args.args[1][0] == 7
            dates["end_date"] = dates["start_date"]
            assert (await client.post("/bookings/7/reschedule", json=dates)).status_code == 422
            transfer.assert_called_once()
        with (
            patch("app.rentals.service.transaction"),
            patch(
                "app.rentals.repository.one", return_value={"additional_amount": 3600}
            ) as action,
        ):
            dates = {"expected_end": "2030-01-10", "new_end": "2030-01-12"}
            assert (await client.post("/rentals/2/extend", json=dates)).status_code == 200
            assert action.call_args.args[1][0] == 2
            dates["new_end"] = "2030-01-10"
            assert (await client.post("/rentals/2/extend", json=dates)).status_code == 422
            assert (
                await client.post(
                    "/bookings/2/issue",
                    json={"employee_id": 1, "mileage": 1, "deposit": -1},
                )
            ).status_code == 422
            action.assert_called_once()
        with patch("app.core.repository.one", return_value={"id": 1}) as one:
            data = {"full_name": "Анна Иванова", "phone": "+79990000000"}
            response = await client.post("/customers", json=data)
            assert response.status_code == 201
            assert one.call_args.args[1] == ("Анна Иванова", "+79990000000", None)
        with patch("app.analytics.repository.query", return_value=[]) as query:
            for name in ("monthly", "fleet", "channels", "debts"):
                assert (await client.get("/reports/" + name)).status_code == 200
                assert "SELECT" in query.call_args.args[0]

    app.dependency_overrides.pop(current_user)


if __name__ == "__main__":
    asyncio.run(check())
    print("API OK")
