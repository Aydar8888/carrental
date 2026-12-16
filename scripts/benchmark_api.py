"""Изолированный EXPLAIN ANALYZE в одноразовом PostgreSQL без сетевых подключений."""

import json
import re
import statistics
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any


def source(file: str) -> str:
    """Читает SQL-файл в кодировке UTF-8 относительно корня проекта."""
    return Path(file).read_text(encoding="utf-8")


def workload(folder: str, start: int = 0, days: int | None = None) -> dict[str, str]:
    """Подставляет фиксированные параметры в три запроса для сопоставимых измерений."""
    params = {
        "customer_id": 42,
        "status": "NULL",
        "limit": 50,
        "offset": 0,
        "car_id": 7,
        "start": f"(CURRENT_DATE + {start})",
        "branch_id": "NULL",
    }
    queries = {}
    for name in ("bookings", "calendar", "available"):
        path = "database/queries/api" if name == "bookings" else folder
        sql = source(f"{path}/{name}.sql").format(order="DESC").strip()
        duration = days or (1 if name == "available" else 7)
        params["end"] = f"(CURRENT_DATE + {start + duration})"
        queries[name] = sql % params
    return queries


def commands() -> Iterator[str]:
    """Формирует команды загрузки данных, измерения планов и сверки результатов."""
    yield "SET client_min_messages = warning; SET timezone = 'Europe/Moscow'; SET rental.rows = 120000;"
    for path in (
        "database/01_schema.sql",
        "database/02_issue_car.sql",
        "database/03_return_car.sql",
        "database/migrations/001_booking_channel.sql",
        "scripts/catalog.sql",
        "scripts/benchmark.sql",
        "database/04_operations.sql",
        "database/05_views.sql",
        "database/06_indexes.sql",
        "database/07_access.sql",
        "database/migrations/002_reschedule.sql",
        "database/migrations/003_auth.sql",
        "database/migrations/004_pricing.sql",
    ):
        yield source(path)
    yield """
        INSERT INTO maintenance (car_id, start_date, end_date, description, cost)
        SELECT id, CURRENT_DATE + 1600, CURRENT_DATE + 1601, 'Test', 0
        FROM cars;
    """
    yield "ANALYZE;"
    old = workload("scripts/baseline")
    new = workload("database/queries/api")
    for stage, queries in enumerate((old, new)):
        if stage:
            yield source("database/migrations/005_api_indexes.sql")
        yield "SET ROLE rental_app;"
        for name, sql in queries.items():
            yield f"""
                CREATE TEMP TABLE result{stage}_{name} AS
                SELECT ROW_NUMBER() OVER () AS pos, q.*
                FROM ({sql}) AS q;
            """
            for _ in range(8):
                yield "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql + ";"
        yield "RESET ROLE;"
    for name in old:
        a, b = f"result0_{name}", f"result1_{name}"
        yield f"""
            DO $$
            BEGIN
                IF EXISTS (
                    (TABLE {a} EXCEPT ALL TABLE {b})
                    UNION ALL
                    (TABLE {b} EXCEPT ALL TABLE {a})
                ) THEN
                    RAISE EXCEPTION 'Изменились результаты запроса {name}';
                END IF;
            END;
            $$;
        """
    for start, days in [(1499, 1), (1599, 1), (1600, 1), (1601, 1), (0, 366)]:
        original = workload("scripts/baseline", start, days)
        current = workload("database/queries/api", start, days)
        for name in ("calendar", "available"):
            yield f"""
                DO $$
                BEGIN
                    IF (SELECT jsonb_agg(q) FROM ({original[name]}) AS q)
                        IS DISTINCT FROM (SELECT jsonb_agg(q) FROM ({current[name]}) AS q)
                    THEN
                        RAISE EXCEPTION 'Расхождение в запросе {name} при смещении {start}';
                    END IF;
                END;
                $$;
            """
    yield "SELECT pg_relation_size('bookings_customer_id_order') AS bytes;"


def run() -> None:
    """Выполняет замеры во временном кластере и сохраняет времена и медианные планы."""
    sql = "".join(command.strip().replace("\n", " ") + "\n" for command in commands())
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run(
            ["initdb", "-A", "trust", "-E", "UTF8", "-D", folder + "/db"],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        result = subprocess.run(
            ["postgres", "--single", "-D", folder + "/db", "postgres"],
            input=sql,
            encoding="utf-8",
            capture_output=True,
            check=True,
        )
    if re.search(r"(ERROR|FATAL|PANIC):", result.stderr):
        raise RuntimeError(result.stderr[:2000])
    plans = [
        json.JSONDecoder().raw_decode(part)[0][0]
        for part in result.stdout.split('QUERY PLAN = "')[1:]
    ]
    if len(plans) != 48:
        raise RuntimeError("Ожидалось 48 планов")
    match = re.search(r'bytes = "(\d+)"', result.stdout)
    if not match:
        raise RuntimeError("Нет размера индекса")
    size = int(match[1])
    data: dict[str, Any] = {
        "index_bytes": size,
        "version": subprocess.check_output(["postgres", "-V"], text=True).strip(),
    }
    print("Размер индекса в байтах", size)
    for stage in ("before", "after"):
        data[stage] = {}
        for name in workload("database/queries/api"):
            batch, plans = plans[:8], plans[8:]
            measured = sorted(batch[1:], key=lambda x: x["Execution Time"])
            median = measured[3]
            times = [plan["Execution Time"] for plan in batch]
            data[stage][name] = {"times_ms": times, "median_plan": median}
            root = median["Plan"]
            print(
                stage,
                name,
                statistics.median(times[1:]),
                root["Shared Hit Blocks"],
                root["Actual Rows"],
                re.findall(r'"Index Name": "([^"]+)"', json.dumps(root)),
            )
    Path("docs/19-plans.json").write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    run()
