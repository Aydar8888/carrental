from fastapi import APIRouter, Query
from pydantic import PositiveInt

from ..core.crud import register
from ..core.pagination import DescendingQuery, PageQuery
from ..core.types import Row, SortOrder
from . import repository, service
from .schemas import Booking, Reschedule, Service

router = APIRouter()
register(router, "services", Service, "name")


@router.get("/bookings")
def bookings(
    customer_id: PositiveInt | None = None,
    status: str | None = None,
    order: SortOrder = "desc",
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> list[Row]:
    """Показывает брони с фильтрами по клиенту и статусу."""
    return repository.bookings(customer_id, status, order, limit, offset)


@router.post("/bookings", status_code=201)
def book(data: Booking) -> Row:
    """Оформляет бронь с выбранным тарифом и дополнительными услугами."""
    return service.book(data)


@router.post("/bookings/{booking_id}/cancel")
def cancel(booking_id: PositiveInt) -> Row:
    """Отменяет подтверждённую бронь до выдачи автомобиля."""
    return service.cancel(booking_id)


@router.get("/bookings/{booking_id}")
def detail(booking_id: PositiveInt) -> Row:
    """Возвращает карточку брони с данными клиента, машины и тарифа."""
    return repository.detail(booking_id)


@router.post("/bookings/{booking_id}/reschedule")
def reschedule(booking_id: PositiveInt, data: Reschedule) -> Row:
    """Переносит бронь при совпадении исходных дат с текущими датами в базе."""
    return service.reschedule(booking_id, data)


@router.get("/bookings/{booking_id}/history")
def history(booking_id: PositiveInt, page: DescendingQuery) -> list[Row]:
    """Показывает историю изменения статуса и дат брони."""
    return repository.history(booking_id, page)


@router.get("/tariffs")
def tariffs(page: PageQuery) -> list[Row]:
    """Возвращает тарифы, скидки и минимальные сроки аренды."""
    return repository.tariffs(page)


@router.get("/tariffs/quote")
def quote(car_id: PositiveInt, days: PositiveInt) -> list[Row]:
    """Сравнивает тарифы для заданного срока без учёта услуг и занятости машины."""
    return repository.quote(car_id, days)


@router.get("/bookings/{booking_id}/prices")
def price_history(booking_id: PositiveInt, page: PageQuery) -> list[Row]:
    """Показывает историю ставок и базовой стоимости брони."""
    return repository.price_history(booking_id, page)
