"""Проверка Streamlit с FastAPI и временной базой данных."""

import os
import socket
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryFile
from time import monotonic, sleep
from typing import Any
from unittest.mock import patch

import httpx2
import psycopg
from alembic import command
from alembic.config import Config
from check_transactions import OWNER, PORT, temporary_postgres
from sqlalchemy import URL, create_engine
from streamlit.testing.v1 import AppTest

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from scripts.provision_api import grant_runtime, set_account
from scripts.run_query import refresh_reports


@contextmanager
def server(arguments: list[str], check_path: str, environment: dict[str, str]) -> Iterator[str]:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    address = f"http://127.0.0.1:{port}"
    with TemporaryFile(mode="w+t") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", *arguments, str(port)],
            cwd=PROJECT,
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = monotonic() + 20
            while monotonic() < deadline and process.poll() is None:
                try:
                    response = httpx2.get(address + check_path, timeout=2, trust_env=False)
                    if response.status_code == 200:
                        break
                except httpx2.HTTPError:
                    pass
                sleep(0.1)
            else:
                log.seek(0)
                raise RuntimeError(f"Server did not start: {arguments[0]}\n{log.read()}")
            yield address
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def check(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def field(app: AppTest, kind: str, label: str) -> Any:
    return next(element for element in getattr(app, kind) if element.label == label)


def run(app: AppTest) -> None:
    app.run()
    check(not app.exception and not app.error, f"Streamlit error: {app.exception or app.error}")


def click(app: AppTest, label: str) -> None:
    field(app, "button", label).click()
    run(app)


def go(app: AppTest, label: str) -> None:
    app.sidebar.radio[0].set_value(label)
    run(app)


def login(username: str, password: str) -> AppTest:
    app = AppTest.from_file(str(PROJECT / "frontend/app.py"), default_timeout=15)
    run(app)
    field(app, "text_input", "Логин").set_value(username)
    field(app, "text_input", "Пароль").set_value(password)
    click(app, "Войти")
    return app


def fixture(pg_socket: str, credentials: dict[str, str]) -> None:
    with psycopg.connect(host=pg_socket, port=PORT, dbname="postgres", user=OWNER) as connection:
        connection.execute("CREATE ROLE demo_runtime LOGIN")
        grant_runtime(connection, "demo_runtime")
        connection.execute("""
            INSERT INTO public.branches (code,name,city,address,time_zone)
                VALUES ('MSK','Тестовый филиал','Москва','Тестовый адрес','Europe/Moscow');
            INSERT INTO public.employees (branch_id,full_name,email,role) VALUES
                (1,'Manager','manager@example.test','manager'), (1,'Admin','admin@example.test','admin');
            INSERT INTO public.car_categories (code,name,service_interval_km,service_interval_days)
                VALUES ('ECONOMY','Эконом',10000,365);
            INSERT INTO public.cars (branch_id,category_id,vin,plate_number,make,model,mileage_km,
                                     commissioned_on,commissioned_mileage_km)
                VALUES (1,1,'XTA00000000000001','TEST1','Lada','Vesta',1000,'2025-01-01',1000);
            INSERT INTO public.tariffs (category_id,code,name,daily_rate,deposit_amount,late_daily_rate)
                VALUES (1,'BASIC','Базовый',1000,500,100);
        """)
        for index, (name, password) in enumerate(credentials.items(), 1):
            set_account(connection, name, password, employee_id=index)


def demo(pg_socket: str, owner_url: URL, credentials: dict[str, str]) -> None:
    customer = AppTest.from_file(str(PROJECT / "frontend/app.py"), default_timeout=15)
    run(customer)
    field(customer, "radio", "Действие").set_value("Регистрация")
    run(customer)
    for label, value in {
        "Логин": "democlient",
        "Пароль": token_urlsafe(24),
        "Имя и фамилия": "Анна Тест",
        "Электронная почта": "democlient@example.com",
    }.items():
        field(customer, "text_input", label).set_value(value)
    click(customer, "Зарегистрироваться")
    check(
        customer.sidebar.radio[0].options == ["Автомобили", "Мои брони", "Удостоверение"],
        "Incorrect client menu",
    )

    go(customer, "Удостоверение")
    field(customer, "text_input", "Номер удостоверения").set_value("DEMO12345")
    click(customer, "Добавить удостоверение")
    check(customer.success[0].value == "Удостоверение добавлено.", "License was not added")

    go(customer, "Автомобили")
    field(customer, "toggle", "Ближайшая выдача").set_value(False)
    run(customer)
    click(customer, "Найти автомобили")
    field(customer, "selectbox", "Автомобиль")
    field(customer, "toggle", "Ближайшая выдача").set_value(True)
    run(customer)
    click(customer, "Найти автомобили")
    click(customer, "Забронировать")
    check("Бронь № 1 оформлена" in customer.success[0].value, "Booking was not created")

    go(customer, "Мои брони")
    check(
        customer.dataframe[0].value.iloc[0]["Статус"] == "Подтверждена",
        "Booking missing from customer history",
    )
    click(customer, "Выйти")
    field(customer, "text_input", "Логин")

    manager = login("manager", credentials["manager"])
    check(manager.sidebar.radio[0].options == ["Выдача", "Договоры"], "Incorrect manager menu")
    with psycopg.connect(host=pg_socket, port=PORT, dbname="postgres", user=OWNER) as connection:
        (begins,) = connection.execute(
            "SELECT starts_at FROM public.bookings WHERE id=1"
        ).fetchone()
    sleep(max(0, (begins - datetime.now(UTC)).total_seconds()) + 0.15)
    click(manager, "Выдать автомобиль")
    go(manager, "Договоры")
    field(manager, "number_input", "Пробег при возврате, км").set_value(1050)
    click(manager, "Принять автомобиль")
    click(manager, "Зарегистрировать оплату")
    click(manager, "Вернуть 500,00 ₽ из залога")
    click(manager, "Закрыть договор")
    check(manager.success[0].value == "Договор № 1 закрыт.", "Rental was not closed")

    engine = create_engine(owner_url)
    try:
        with engine.begin() as connection:
            refresh_reports(connection)
    finally:
        engine.dispose()
    admin = login("admin", credentials["admin"])
    check(admin.sidebar.radio[0].options[0] == "Отчёт", "Admin report missing")
    check(field(admin, "metric", "Чистая выручка").value == "1 000,00 ₽", "Incorrect cash total")
    with psycopg.connect(host=pg_socket, port=PORT, dbname="postgres", user=OWNER) as connection:
        check(
            connection.execute("SELECT count(*) FROM public.payments").fetchone() == (3,),
            "Unexpected payments",
        )
        check(
            connection.execute("SELECT closed_at IS NOT NULL FROM public.rentals").fetchone()
            == (True,),
            "Rental remains open",
        )
    print(
        "Streamlit: registration, license, search, booking, issue, return, settlement and report passed."
    )


def main() -> None:
    with temporary_postgres() as pg_socket, patch.dict(os.environ):
        for name in ("PGHOSTADDR", "PGSERVICE", "PGOPTIONS"):
            os.environ.pop(name, None)
        owner_url = URL.create(
            "postgresql+psycopg",
            username=OWNER,
            database="postgres",
            port=PORT,
            query={"host": pg_socket},
        )
        os.environ["DATABASE_URL"] = owner_url.render_as_string(hide_password=False)
        command.upgrade(Config(str(PROJECT / "alembic.ini")), "head")
        credentials = {key: token_urlsafe(24) for key in ("manager", "admin")}
        fixture(pg_socket, credentials)
        environment = dict(
            os.environ,
            CARRENTAL_JWT_SECRET=token_urlsafe(48),
            DATABASE_URL=owner_url.set(username="demo_runtime").render_as_string(
                hide_password=False
            ),
        )
        with server(
            ["uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port"], "/health", environment
        ) as backend:
            os.environ["CARRENTAL_API_URL"] = backend + "/api/v1"
            demo(pg_socket, owner_url, credentials)
            frontend_args = [
                "streamlit",
                "run",
                "frontend/app.py",
                "--server.headless",
                "true",
                "--server.address",
                "127.0.0.1",
                "--server.port",
            ]
            with server(frontend_args, "/_stcore/health", dict(os.environ)) as address:
                response = httpx2.get(address, timeout=5, trust_env=False)
                check(
                    response.status_code == 200 and "<title>Streamlit</title>" in response.text,
                    "Streamlit did not serve its web page",
                )
                print("Streamlit HTTP server and health endpoint passed.")


if __name__ == "__main__":
    main()
