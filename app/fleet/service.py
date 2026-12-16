from datetime import date

from ..core.exceptions import InvalidInput
from ..core.types import Row, SortOrder
from . import repository


def available(
    start: date,
    end: date,
    branch_id: int | None,
    order: SortOrder,
    limit: int,
    offset: int,
) -> list[Row]:
    """Проверяет границы периода перед поиском доступных машин."""
    if end <= start:
        raise InvalidInput("Проверьте даты аренды")
    return repository.available(start, end, branch_id, order, limit, offset)


def calendar(car_id: int, start: date, end: date) -> list[Row]:
    """Ограничивает интервал календаря сроком от одного до 366 дней."""
    if not 0 < (end - start).days <= 366:
        raise InvalidInput("Выберите период от 1 до 366 дней")
    return repository.calendar(car_id, start, end)
