"""Две независимые сессии PostgreSQL. Запуск через make test-concurrency."""

import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import psycopg

from app.core.config import database_settings


@dataclass(frozen=True)
class Race:
    name: str
    first: str
    second: str
    invariant: str
    error: str | None = None
    message: str = ""
    setup: tuple[str, ...] = ()
    rollback: bool = False


# Чётные машины из scripts/catalog.sql относятся к филиалу 1, ставка 2000.
def book(car: int, customer: int = 1) -> str:
    """Формирует запрос бронирования машины на двое суток."""
    return f"SELECT book_car({customer}, {car}, CURRENT_DATE, CURRENT_DATE + 2)"


def maintenance(car: int) -> str:
    """Формирует запрос на обслуживание с пересечением дат брони."""
    return f"""
        INSERT INTO maintenance (car_id, start_date, end_date, description, cost)
        VALUES ({car}, CURRENT_DATE + 1, CURRENT_DATE + 3, 'Test', 100)
    """


def booking(car: int) -> str:
    """Возвращает подзапрос для поиска единственной брони машины в сценарии."""
    return f"(SELECT id FROM bookings WHERE car_id = {car})"


def rental(car: int) -> str:
    """Возвращает подзапрос для поиска аренды по тестовой машине."""
    return f"(SELECT id FROM rentals WHERE booking_id = {booking(car)})"


def issue(car: int) -> str:
    """Формирует выдачу машины с залогом для тестового сотрудника."""
    return f"SELECT issue_with_deposit({booking(car)}, 1, 10000, NULL, 5000)"


def finish(car: int) -> str:
    """Формирует возврат автомобиля с увеличенным пробегом."""
    return f"SELECT return_car({rental(car)}, 1, 10100)"


def pay(car: int) -> str:
    """Формирует полную оплату двух суток аренды картой."""
    return f"SELECT pay_rental({rental(car)}, 4000, 'card')"


def refund(car: int) -> str:
    """Формирует запрос возврата залога за выбранную аренду."""
    return f"SELECT refund_deposit({rental(car)})"


def cases() -> Iterator[Race]:
    """Перечисляет пары конкурирующих операций и ожидаемые состояния базы."""
    yield Race(
        "Двойная бронь",
        book(2),
        book(2, 2),
        "(SELECT COUNT(*) = 1 AND MIN(customer_id) = 1 FROM bookings WHERE car_id = 2)",
        "23P01",
    )
    yield Race(
        "Бронь после отката",
        book(4),
        book(4, 2),
        "(SELECT COUNT(*) = 1 AND MIN(customer_id) = 2 FROM bookings WHERE car_id = 4)",
        rollback=True,
    )
    yield Race(
        "ТО после брони",
        book(6),
        maintenance(6),
        "NOT EXISTS (SELECT 1 FROM maintenance WHERE car_id = 6) "
        "AND EXISTS (SELECT 1 FROM bookings WHERE car_id = 6)",
        "P0001",
        "Обслуживание пересекается с бронью",
    )
    yield Race(
        "Бронь после ТО",
        maintenance(8),
        book(8),
        "NOT EXISTS (SELECT 1 FROM bookings WHERE car_id = 8) "
        "AND EXISTS (SELECT 1 FROM maintenance WHERE car_id = 8)",
        "P0001",
        "Машина занята обслуживанием",
    )
    yield Race(
        "Параллельный перенос",
        f"SELECT reschedule_booking({booking(10)}, CURRENT_DATE, CURRENT_DATE + 2, "
        "CURRENT_DATE + 3, CURRENT_DATE + 5)",
        f"SELECT reschedule_booking({booking(10)}, CURRENT_DATE, CURRENT_DATE + 2, "
        "CURRENT_DATE + 6, CURRENT_DATE + 8)",
        "(SELECT start_date = CURRENT_DATE + 3 AND end_date = CURRENT_DATE + 5 "
        "FROM bookings WHERE car_id = 10)",
        "P0001",
        "Даты уже изменены",
        (book(10),),
    )
    yield Race(
        "Двойная выдача",
        issue(12),
        issue(12),
        f"(SELECT COUNT(*) = 1 FROM inspections WHERE rental_id = {rental(12)} "
        "AND inspection_type = 'pickup')",
        "P0001",
        "Для выдачи нужна подтверждённая бронь",
        (book(12),),
    )
    yield Race(
        "Возврат после продления",
        f"SELECT extend_rental({rental(14)}, CURRENT_DATE + 2, CURRENT_DATE + 4)",
        finish(14),
        f"rental_total({rental(14)}) = 8000 "
        "AND (SELECT end_date = CURRENT_DATE + 4 FROM bookings WHERE car_id = 14)",
        setup=(book(14), issue(14)),
    )
    yield Race(
        "Двойной возврат",
        finish(16),
        finish(16),
        f"(SELECT COUNT(*) = 1 FROM inspections WHERE rental_id = {rental(16)} "
        "AND inspection_type = 'return')",
        "P0001",
        "Аренда не найдена или автомобиль уже возвращён",
        (book(16), issue(16)),
    )
    yield Race(
        "Повторная оплата",
        pay(18),
        pay(18),
        f"(SELECT COUNT(*) = 1 AND SUM(amount) = 4000 FROM payments WHERE rental_id = {rental(18)})",
        "23505",
        setup=(book(18), issue(18), finish(18)),
    )
    yield Race(
        "Повторный возврат залога",
        refund(20),
        refund(20),
        f"(SELECT deposit = 5000 AND refunded_at IS NOT NULL FROM rentals WHERE id = {rental(20)})",
        "P0001",
        "Нет оплаченной аренды",
        (book(20), issue(20), finish(20), pay(20)),
    )


def run_case(
    first: psycopg.Connection, second: psycopg.Connection, pool: ThreadPoolExecutor, case: Race
) -> None:
    """Проверяет ожидание блокировки, исход второй операции и состояние данных."""
    for sql in case.setup:
        first.execute(sql)
    first.execute("BEGIN ISOLATION LEVEL READ COMMITTED")
    try:
        first.execute(case.first)
        future = pool.submit(second.execute, case.second)
        deadline = time.monotonic() + 5
        while True:
            if future.done():
                future.result()
                raise AssertionError("Вторая операция завершилась без ожидания")
            waiting = first.execute(
                "SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))",
                (second.info.backend_pid,),
            ).fetchone()
            if waiting == (True,):
                break
            if time.monotonic() >= deadline:
                raise TimeoutError("Не подтверждена блокировка второй сессии")
            time.sleep(0.02)
        first.execute("ROLLBACK" if case.rollback else "COMMIT")
    finally:
        if first.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
            first.execute("ROLLBACK")
    try:
        future.result(timeout=15)
    except psycopg.Error as exc:
        if exc.sqlstate != case.error or case.message not in (exc.diag.message_primary or ""):
            raise
    else:
        if case.error:
            raise AssertionError(f"Ожидалась ошибка {case.error}")
    if first.execute("SELECT " + case.invariant).fetchone() != (True,):
        raise AssertionError("Нарушено итоговое состояние")
    print(f"OK: {case.name}, ожидание подтверждено, {case.error or 'успех'}")


def main() -> None:
    """Проверяет изоляцию тестовой базы и запускает сценарии в двух независимых сессиях."""
    settings = database_settings()
    if settings["dbname"] != "car_rental_test" or settings["host"] != "test-db":
        raise RuntimeError("Используйте make test-concurrency")
    with (
        psycopg.connect(
            **settings, autocommit=True, connect_timeout=5, options="-c statement_timeout=12000"
        ) as first,
        psycopg.connect(
            **settings, autocommit=True, connect_timeout=5, options="-c statement_timeout=12000"
        ) as second,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        for db in (first, second):
            db.execute(
                "SET SESSION CHARACTERISTICS AS TRANSACTION ISOLATION LEVEL READ COMMITTED"
            )
        if first.execute("SELECT EXISTS(SELECT 1 FROM bookings)").fetchone() != (False,):
            raise RuntimeError("Требуется чистая тестовая база")
        for case in cases():
            print("Проверка:", case.name)
            run_case(first, second, pool, case)


if __name__ == "__main__":
    main()
