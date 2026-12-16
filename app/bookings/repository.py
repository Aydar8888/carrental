from ..core.database import direction, load_sql, one, query
from ..core.pagination import Page
from ..core.types import DatabaseConnection, Row, SortOrder
from .schemas import Booking, Reschedule


def bookings(
    customer_id: int | None,
    status: str | None,
    order: SortOrder,
    limit: int,
    offset: int,
) -> list[Row]:
    """Выбирает страницу броней с необязательными фильтрами по клиенту и статусу."""
    return query(
        load_sql("api/bookings.sql").format(order=direction(order)),
        {
            "customer_id": customer_id,
            "status": status,
            "limit": limit,
            "offset": offset,
        },
    )


def book(db: DatabaseConnection, data: Booking) -> Row:
    """Вызывает функцию создания брони с фиксацией ставки и стоимости услуг."""
    return one(
        "SELECT book_with_tariff(%s, %s, %s, %s, %s::integer[], %s, %s) AS booking_id",
        (
            data.customer_id,
            data.car_id,
            data.start_date,
            data.end_date,
            data.service_ids,
            data.channel,
            data.tariff,
        ),
        db=db,
    )


def cancel(db: DatabaseConnection, booking_id: int) -> Row:
    """Вызывает отмену брони в текущей транзакции."""
    return one("SELECT cancel_booking(%s)", (booking_id,), db=db)


def detail(booking_id: int) -> Row:
    """Находит бронь в представлении с данными клиента и автомобиля."""
    return one("SELECT * FROM booking_details WHERE booking_id = %s", (booking_id,))


def reschedule(db: DatabaseConnection, booking_id: int, data: Reschedule) -> Row:
    """Передаёт функции переноса ожидаемые и новые границы брони."""
    return one(
        "SELECT reschedule_booking(%s, %s, %s, %s, %s) AS booking_id",
        (
            booking_id,
            data.expected_start,
            data.expected_end,
            data.start_date,
            data.end_date,
        ),
        db=db,
    )


def history(booking_id: int, page: Page) -> list[Row]:
    """Выбирает события брони с фильтром по типу операции."""
    return query(
        f"""
        SELECT *
        FROM booking_events
        WHERE booking_id = %s AND operation ILIKE %s
        ORDER BY id {direction(page.order)}
        LIMIT %s OFFSET %s
        """,
        (booking_id, f"%{page.search}%", page.limit, page.offset),
    )


def tariffs(page: Page) -> list[Row]:
    """Выбирает тарифы по коду и сортирует их по минимальному сроку."""
    return query(
        f"""
        SELECT code, min_days, discount_pct
        FROM tariffs
        WHERE code ILIKE %s
        ORDER BY min_days {direction(page.order)}, code
        LIMIT %s OFFSET %s
        """,
        (f"%{page.search}%", page.limit, page.offset),
    )


def quote(car_id: int, days: int) -> list[Row]:
    """Рассчитывает стоимость и экономию по всем подходящим тарифам машины."""
    return query(load_sql("api/quote.sql"), (days, car_id))


def price_history(booking_id: int, page: Page) -> list[Row]:
    """Выбирает изменения цены брони с фильтром по коду тарифа."""
    return query(
        f"""
        SELECT *
        FROM booking_prices
        WHERE booking_id = %s AND tariff ILIKE %s
        ORDER BY id {direction(page.order)}
        LIMIT %s OFFSET %s
        """,
        (booking_id, f"%{page.search}%", page.limit, page.offset),
    )
