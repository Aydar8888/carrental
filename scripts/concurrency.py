"""Два независимых подключения пытаются забронировать одну машину."""

import subprocess
import time
import uuid
from pathlib import Path

PSQL = [
    "docker",
    "compose",
    "exec",
    "-T",
    "db",
    "psql",
    "-XqAt",
    "-U",
    "rental_owner",
    "-d",
    "car_rental",
    "-v",
    "ON_ERROR_STOP=1",
]
booking = "SELECT book_car(1, 1, CURRENT_DATE, CURRENT_DATE + 2);\n"


def execute(sql: str) -> str:
    """Запускает SQL в отдельной сессии psql и возвращает текст результата."""
    return subprocess.run(
        PSQL, encoding="utf-8", input=sql, capture_output=True, check=True, timeout=35
    ).stdout.strip()


def main() -> None:
    """Воспроизводит конфликт двух броней и удаляет созданную схему после проверки."""
    schema = "race_" + uuid.uuid4().hex
    prefix = f"SET search_path TO {schema}, public; SET statement_timeout = '20s';\n"
    files = [
        "database/01_schema.sql",
        "database/migrations/001_booking_channel.sql",
        "database/04_operations.sql",
        "scripts/catalog.sql",
    ]
    setup = "\n".join(Path(file).read_text(encoding="utf-8") for file in files)
    execute(f"BEGIN; CREATE SCHEMA {schema};\n" + prefix + setup + "\nCOMMIT;")
    first = second = None
    try:
        first = subprocess.Popen(
            PSQL, stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8"
        )
        assert first.stdin is not None and first.stdout is not None
        first.stdin.write(prefix + "BEGIN;\n" + booking)
        first.stdin.flush()
        if first.stdout.readline().strip() != "1":
            raise RuntimeError("Первая бронь не создана")
        second = subprocess.Popen(
            PSQL,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
        )
        assert second.stdin is not None
        second.stdin.write(
            prefix
            + f"SET application_name = '{schema}';\n"
            + "\\set VERBOSITY verbose\n"
            + booking
        )
        second.stdin.flush()
        # Подтверждаем реальное ожидание блокировки до COMMIT первого подключения.
        for _attempt in range(12):
            if (
                execute(
                    "SELECT COUNT(*) FROM pg_stat_activity WHERE application_name = "
                    f"'{schema}' AND cardinality(pg_blocking_pids(pid)) > 0;"
                )
                == "1"
            ):
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("Ожидание блокировки не обнаружено")
        first.communicate("COMMIT;\n", timeout=15)
        _, error = second.communicate(timeout=20)
        if first.returncode or not second.returncode or "23P01" not in error:
            raise RuntimeError(error or "Не получен ожидаемый конфликт")
        if execute(prefix + "SELECT COUNT(*) FROM bookings;") != "1":
            raise RuntimeError("Ожидалась ровно одна бронь")
        print("Первая бронь сохранена. Вторая ждала блокировку и получила 23P01.")
    finally:
        for process in (first, second):
            if process and process.poll() is None:
                process.kill()
                process.wait()
        execute(f"DROP SCHEMA {schema} CASCADE;")


if __name__ == "__main__":
    main()
