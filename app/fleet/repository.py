from datetime import date

from ..core.database import direction, load_sql, query
from ..core.pagination import Page
from ..core.types import Row, SortOrder


def available(
    start: date,
    end: date,
    branch_id: int | None,
    order: SortOrder,
    limit: int,
    offset: int,
) -> list[Row]:
    """Выбирает доступные машины и базовую стоимость за запрошенный период."""
    return query(
        load_sql("api/available.sql").format(order=direction(order)),
        {
            "end": end,
            "start": start,
            "branch_id": branch_id,
            "limit": limit,
            "offset": offset,
        },
    )


def branches(page: Page) -> list[Row]:
    """Выбирает страницу филиалов по части названия."""
    return query(
        f"""
        SELECT id, name, address
        FROM branches
        WHERE name ILIKE %s
        ORDER BY name {direction(page.order)}
        LIMIT %s OFFSET %s
        """,
        (f"%{page.search}%", page.limit, page.offset),
    )


def categories(page: Page) -> list[Row]:
    """Выбирает категории по названию в порядке суточной ставки."""
    return query(
        f"""
        SELECT id, name, daily_price
        FROM car_categories
        WHERE name ILIKE %s
        ORDER BY daily_price {direction(page.order)}, id
        LIMIT %s OFFSET %s
        """,
        (f"%{page.search}%", page.limit, page.offset),
    )


def employees(branch_id: int, page: Page) -> list[Row]:
    """Находит сотрудников филиала по части имени."""
    return query(
        f"""
        SELECT id, full_name, position
        FROM employees
        WHERE branch_id = %s AND full_name ILIKE %s
        ORDER BY id {direction(page.order)}
        LIMIT %s OFFSET %s
        """,
        (branch_id, f"%{page.search}%", page.limit, page.offset),
    )


def calendar(car_id: int, start: date, end: date) -> list[Row]:
    """Объединяет брони и обслуживание машины, пересекающие заданный период."""
    return query(load_sql("api/calendar.sql"), {"car_id": car_id, "end": end, "start": start})
